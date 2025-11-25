"""Shared helpers for calling text LLM providers."""

from __future__ import annotations

import time
from typing import List

from .llm_resolver import resolve_llm_client


async def generate_llm_response_direct(
    provider_string: str,
    messages: List[dict],
    temperature: float = 0.7,
    *,
    timings: dict | None = None,
) -> str:
    """Generate an LLM response using the configured provider string."""

    import os

    t0 = time.perf_counter()
    api_messages = []
    for msg in messages:
        if msg.get("role") in {"system", "user", "assistant"}:
            api_messages.append({
                "role": msg["role"],
                "content": msg.get("content", ""),
            })
    if timings is not None:
        timings["llm_convert_ms"] = (time.perf_counter() - t0) * 1000

    if not api_messages:
        return "I didn't receive any context to respond to."

    t1 = time.perf_counter()
    client, model, _ = resolve_llm_client(provider_string)
    if timings is not None:
        timings["llm_client_select_ms"] = (time.perf_counter() - t1) * 1000

    raw_max_tokens = int(os.getenv("TEXT_LLM_MAX_TOKENS", "180") or 180)
    max_toks = max(1, min(raw_max_tokens, 180))
    t2 = time.perf_counter()
    response = await client.chat.completions.create(
        model=model,
        messages=api_messages,
        temperature=temperature,
        max_tokens=max_toks,
    )
    if timings is not None:
        timings["llm_api_ms"] = (time.perf_counter() - t2) * 1000

    t3 = time.perf_counter()
    out_text = ""
    if response.choices and response.choices[0].message:
        out_text = (response.choices[0].message.content or "").strip()
    else:
        out_text = "I apologize, but I couldn't generate a response."

    if timings is not None:
        timings["llm_extract_ms"] = (time.perf_counter() - t3) * 1000
        try:
            usage = getattr(response, "usage", None) or {}
            if hasattr(usage, "model_dump"):
                usage = usage.model_dump()
            timings["llm_usage"] = {
                "prompt_tokens": getattr(usage, "prompt_tokens", usage.get("prompt_tokens")),
                "completion_tokens": getattr(usage, "completion_tokens", usage.get("completion_tokens")),
                "total_tokens": getattr(usage, "total_tokens", usage.get("total_tokens")),
            }
        except Exception:
            pass

    return out_text or "I apologize, but I'm having trouble generating a response right now."
