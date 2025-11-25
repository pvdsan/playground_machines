from __future__ import annotations

from typing import Tuple, Optional, Dict, Tuple as Tup, List
from uuid import UUID

import asyncpg

from ..repositories.memory import MemoryRepository
from ..repositories.companion import CompanionRepository
from .memory_runtime import (
    should_retrieve_memories,
    retrieve_regular_memories,
    format_memory_block,
)
from .cache_manager import cache, ttl_from_env


CORE_GUIDANCE = (
    "You have access to the companion's core memories. Use them as subtle background knowledge to personalize responses.\n"
    "Do not restate, quote, or force-inject core memories. Only apply them when clearly relevant to the user's intent.\n"
    "Avoid fabricating details and prioritize the user's current request over generic facts."
)


# TTL for effective prompt cache (seconds)
_PROMPT_TTL_S = ttl_from_env("MEMORY_PROMPT_CACHE_TTL_S", 30.0)


async def build_effective_system_prompt(
    conn: asyncpg.Connection, *, companion_id: UUID
) -> Tuple[str, str]:
    """
    Compose the effective system prompt used at runtime.
    Returns (effective_prompt, builder_prompt).
    - builder_prompt is the raw prompt from the latest config JSON.
    - effective_prompt prepends a '# CORE MEMORIES' section when memory is enabled.
    """
    # Fast path: return cached prompt if present
    cached = cache.get("eff_prompt", str(companion_id))
    if cached is not None:
        eff, builder = cached  # type: ignore[assignment]
        return eff, builder

    comp = await CompanionRepository.get_companion_by_id_no_auth(conn, companion_id)
    if not comp:
        raise ValueError("Companion not found")

    builder_prompt = comp.config.system_prompt.full_system_prompt or ""
    mem_cfg = comp.config.memory
    if not mem_cfg or not getattr(mem_cfg, "enabled", False):
        return builder_prompt or "You are a helpful and friendly companion.", builder_prompt

    # Fetch core memories from DB (authoritative list)
    core_rows = await MemoryRepository.list_core_memories(conn, companion_id=companion_id, limit=100)
    core_texts = [r.get("content") for r in core_rows if (r.get("content") or "").strip()]

    if not core_texts:
        eff = builder_prompt or "You are a helpful and friendly companion."
        cache.set("eff_prompt", str(companion_id), (eff, builder_prompt), _PROMPT_TTL_S)
        return eff, builder_prompt

    # Compose effective prompt
    lines = ["# CORE MEMORIES", CORE_GUIDANCE]
    for t in core_texts:
        lines.append(f"- {t.strip()}")
    lines.append("")
    if builder_prompt:
        lines.append(builder_prompt)

    effective = "\n".join(lines).strip()
    cache.set("eff_prompt", str(companion_id), (effective, builder_prompt), _PROMPT_TTL_S)
    return effective, builder_prompt


async def build_effective_system_prompt_for_config(
    conn: asyncpg.Connection, *, companion_id: UUID, builder_prompt: str
) -> str:
    """Compose an effective prompt from a provided builder_prompt and DB core memories."""
    if not (builder_prompt or "").strip():
        builder_prompt = "You are a helpful and friendly companion."
    core_rows = await MemoryRepository.list_core_memories(conn, companion_id=companion_id, limit=100)
    core_texts = [r.get("content") for r in core_rows if (r.get("content") or "").strip()]
    if not core_texts:
        return builder_prompt
    lines = ["# CORE MEMORIES", CORE_GUIDANCE]
    for t in core_texts:
        lines.append(f"- {t.strip()}")
    lines.append("")
    lines.append(builder_prompt)
    return "\n".join(lines).strip()


async def build_transient_memory_block(
    conn: asyncpg.Connection,
    *,
    companion_id: UUID,
    user_text: Optional[str],
    external_user_id: Optional[str],
    conversation_id: Optional[UUID],
    memory_enabled: bool = True,
    timings: Optional[dict] = None,
    recent_messages: Optional[List[Dict]] = None,
    last_n: int = 6,
) -> str:
    """
    Compute the per-turn transient memory block for personalization.
    This applies identical heuristics for both text and voice routes.

    Returns a formatted system message block or an empty string if none.
    """
    try:
        import os as _os
        if not memory_enabled:
            return ""
        if _os.getenv("MEMORY_RETRIEVAL_ENABLED", "true").lower() not in ("1","true","yes","on"):
            return ""
        if not (user_text or "").strip():
            return ""
        import time as _t
        t0 = _t.perf_counter()
        # Gate based on configured strategy; include short context window if available
        gate = await should_retrieve_memories(user_text, recent_messages=(recent_messages[-last_n:] if recent_messages else None))
        if timings is not None:
            timings['heuristic_ms'] = ( _t.perf_counter() - t0 ) * 1000
        if not gate:
            return ""
        t1 = _t.perf_counter()
        import asyncio as _aio
        try:
            timeout_ms = float(_os.getenv("MEMORY_RETRIEVAL_TIMEOUT_MS", "2500"))
        except Exception:
            timeout_ms = 2500.0
        try:
            items = await _aio.wait_for(
                retrieve_regular_memories(
                    conn,
                    companion_id=companion_id,
                    query_text=user_text,
                    external_user_id=external_user_id,
                    conversation_id=conversation_id,
                    timings=timings,
                ),
                timeout=timeout_ms / 1000.0,
            )
        except Exception:
            if timings is not None:
                timings['retrieval_timeout_ms'] = ( _t.perf_counter() - t1 ) * 1000
            items = []
        block = format_memory_block(items) or ""
        if timings is not None:
            timings['retrieval_ms'] = ( _t.perf_counter() - t1 ) * 1000
            # If underlying service filled detailed timings via global state in future, add; otherwise, count items
            timings['retrieval_items'] = len(items)
        return block
    except Exception:
        # Non-fatal; simply return empty when retrieval fails
        return ""
