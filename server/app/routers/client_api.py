from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import UUID, uuid4

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, validator

from ..auth import ProjectApiKeySubject, get_project_api_subject
from ..db import get_db
from ..models.companion import CompanionConfig, CompanionCreate, CompanionDetail, CompanionUpdate
from ..models.memory import MemoryCreate
from ..models.project import KnowledgeIngestionJob, ProjectProfileSchema
from ..repositories.companion import CompanionRepository
from ..repositories.conversation import (
    add_message_returning,
    create_conversation_for_companion,
    get_conversation_by_id,
    get_conversation_messages,
)
from ..repositories.project import (
    KnowledgeIngestionJobRepository,
    ProjectProfileSchemaRepository,
    ProjectRepository,
)
from ..services.context_assembly import build_effective_system_prompt, build_transient_memory_block
from ..services.llm import generate_llm_response_direct
from ..services.llm_resolver import resolve_llm_client
from ..services.memory_service import MemoryService


router = APIRouter(prefix="/v1", tags=["client-api"])
logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────────────
# Pydantic models
# ──────────────────────────────────────────────────────────────────────────────

_ASSET_ROOT = (Path(__file__).resolve().parents[1] / "data" / "knowledge").resolve()
_KNOWN_INGESTION_KEYS: dict[str, tuple[str, Optional[str]]] = {
    "pm1_luteal_data_v1": ("pm1_luteal_data_v1.json", "PM1 Luteal Reference v1"),
}


def _is_scalar(value: Any) -> bool:
    return isinstance(value, (str, int, float, bool)) or value is None


def _render_json(value: Any, lines: list[str], indent: int = 0) -> None:
    prefix = "  " * indent
    if isinstance(value, dict):
        for key, child in value.items():
            if _is_scalar(child):
                lines.append(f"{prefix}- {key}: {child}")
            else:
                lines.append(f"{prefix}- {key}:")
                _render_json(child, lines, indent + 1)
    elif isinstance(value, list):
        for child in value:
            if _is_scalar(child):
                lines.append(f"{prefix}- {child}")
            else:
                _render_json(child, lines, indent + 1)
    else:
        lines.append(f"{prefix}{value}")


def _json_payload_to_text(payload: Any, label: Optional[str]) -> str:
    lines: list[str] = []
    if label:
        lines.append(f"# {label}")
        lines.append("")
    _render_json(payload, lines)
    return "\n".join(line for line in lines if line).strip()


def _load_ingestion_asset(key: str) -> Optional[str]:
    entry = _KNOWN_INGESTION_KEYS.get(key)
    if not entry:
        return None

    filename, label = entry
    asset_path = _ASSET_ROOT / filename
    try:
        raw = asset_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        logger.warning("Ingestion asset %s missing at %s", key, asset_path)
        return None

    if asset_path.suffix.lower() == ".json":
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            logger.warning("Ingestion asset %s contains invalid JSON", key)
            return None
        return _json_payload_to_text(payload, label)

    return raw.strip()


class CompanionListItem(BaseModel):
    id: UUID
    name: str
    last_updated: str


class CompanionResource(BaseModel):
    id: UUID
    name: str
    description: Optional[str] = None
    config: CompanionConfig
    created_at: datetime
    project_id: UUID


class CompanionCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    description: Optional[str] = Field(default=None, max_length=500)
    config: Optional[CompanionConfig] = None

    def to_model(self) -> CompanionCreate:
        return CompanionCreate(
            name=self.name,
            description=self.description,
            config=self.config,
        )


class CompanionUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    description: Optional[str] = Field(default=None, max_length=500)
    config: Optional[CompanionConfig] = None

    def to_model(self) -> CompanionUpdate:
        return CompanionUpdate(
            name=self.name,
            description=self.description,
            config=self.config,
        )


class ProfileSchemaRequest(BaseModel):
    schema: Dict[str, Any]

    @validator("schema")
    def validate_object(cls, value: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(value, dict):
            raise ValueError("schema must be a JSON object")
        return value


class ProfileSchemaResponse(BaseModel):
    companion_id: UUID
    project_id: UUID
    schema: Dict[str, Any]
    updated_at: datetime
    updated_by: Optional[UUID] = None

    @classmethod
    def from_model(cls, model: ProjectProfileSchema) -> "ProfileSchemaResponse":
        return cls(
            companion_id=model.companion_id,
            project_id=model.project_id,
            schema=model.schema,
            updated_at=model.updated_at,
            updated_by=model.updated_by,
        )


class KnowledgeIngestionRequest(BaseModel):
    type: str = Field(..., description="Payload type: text | markdown | json")
    content: Optional[str] = Field(default=None, description="Inline content for ingestion")
    key: Optional[str] = Field(default=None, description="Reference key for pre-uploaded asset")


class KnowledgeJobResponse(BaseModel):
    id: UUID
    status: str
    error: Optional[str] = None
    metadata: Dict[str, Any]
    created_at: datetime
    updated_at: datetime
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None

    @classmethod
    def from_model(cls, job: KnowledgeIngestionJob) -> "KnowledgeJobResponse":
        return cls(
            id=job.id,
            status=job.status,
            error=job.error,
            metadata=job.metadata,
            created_at=job.created_at,
            updated_at=job.updated_at,
            started_at=job.started_at,
            completed_at=job.completed_at,
        )


class ChatRequest(BaseModel):
    external_user_id: str = Field(..., max_length=255)
    message: str = Field(..., min_length=1, max_length=4000)
    conversation_id: Optional[UUID] = None
    profile: Optional[Dict[str, Any]] = None
    model: Optional[str] = Field(default="openai-gpt4o-mini")
    temperature: Optional[float] = Field(default=0.7, ge=0.0, le=2.0)


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatChoice(BaseModel):
    index: int = 0
    message: ChatMessage
    finish_reason: str = "stop"
    emotion_machine: Dict[str, Any] = Field(default_factory=dict)


class ChatUsage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class ChatCompletionResponse(BaseModel):
    id: str
    object: str = "chat.completion"
    created: int
    model: str
    choices: List[ChatChoice]
    usage: ChatUsage


class ConversationMessage(BaseModel):
    id: UUID
    role: str
    content: str
    created_at: datetime


class ConversationResponse(BaseModel):
    id: UUID
    companion_id: UUID
    external_user_id: Optional[str]
    started_at: datetime
    messages: List[ConversationMessage]


# ──────────────────────────────────────────────────────────────────────────────
# Helper functions
# ──────────────────────────────────────────────────────────────────────────────


async def _ensure_companion_in_project(
    conn: asyncpg.Connection,
    companion_id: UUID,
    project_id: UUID,
    project_owner_id: UUID,
) -> CompanionDetail:
    companion = await CompanionRepository.get_companion_by_id_no_auth(conn, companion_id)
    if not companion or companion.owner_id != project_owner_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Companion not found")

    allowed = await CompanionRepository.is_companion_in_project(conn, companion_id, project_id)
    if not allowed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Companion not found")

    return companion


def _companion_to_resource(companion, project_id: UUID) -> CompanionResource:
    return CompanionResource(
        id=companion.id,
        name=companion.name,
        description=companion.description,
        config=companion.config or CompanionConfig(),
        created_at=companion.created_at,
        project_id=project_id,
    )


def _chat_response_payload(
    *,
    model: str,
    content: str,
    conversation_id: UUID,
    project_id: UUID,
) -> ChatCompletionResponse:
    response_id = f"chatcmpl-{uuid4()}"
    created_ts = int(time.time())
    return ChatCompletionResponse(
        id=response_id,
        created=created_ts,
        model=model,
        choices=[
            ChatChoice(
                message=ChatMessage(role="assistant", content=content),
                emotion_machine={
                    "metadata": {
                        "conversation_id": str(conversation_id),
                        "project_id": str(project_id),
                    }
                },
            )
        ],
        usage=ChatUsage(),
    )


async def _record_job_metadata(conn: asyncpg.Connection, job_id: UUID, payload: Dict[str, Any]) -> None:
    await conn.execute(
        """
        UPDATE knowledge_ingestion_jobs
        SET metadata = metadata || $2::jsonb
        WHERE id = $1
        """,
        job_id,
        json.dumps(payload),
    )


# ──────────────────────────────────────────────────────────────────────────────
# Companion endpoints
# ──────────────────────────────────────────────────────────────────────────────


@router.get("/companions", response_model=List[CompanionListItem])
async def list_companions(
    subject: ProjectApiKeySubject = Depends(get_project_api_subject),
    conn: asyncpg.Connection = Depends(get_db),
):
    summaries = await CompanionRepository.list_companions_for_project(conn, subject.project.id)
    return summaries


@router.post("/companions", response_model=CompanionResource, status_code=status.HTTP_201_CREATED)
async def create_companion(
    payload: CompanionCreateRequest,
    subject: ProjectApiKeySubject = Depends(get_project_api_subject),
    conn: asyncpg.Connection = Depends(get_db),
):
    companion = await CompanionRepository.create_companion(conn, subject.project.owner_id, payload.to_model())
    await ProjectRepository.link_companion(conn, subject.project.id, companion.id)
    return _companion_to_resource(companion, subject.project.id)


@router.get("/companions/{companion_id}", response_model=CompanionResource)
async def get_companion(
    companion_id: UUID,
    subject: ProjectApiKeySubject = Depends(get_project_api_subject),
    conn: asyncpg.Connection = Depends(get_db),
):
    companion = await _ensure_companion_in_project(
        conn,
        companion_id,
        subject.project.id,
        subject.project.owner_id,
    )
    return _companion_to_resource(companion, subject.project.id)


@router.patch("/companions/{companion_id}", response_model=CompanionResource)
async def update_companion(
    companion_id: UUID,
    payload: CompanionUpdateRequest,
    subject: ProjectApiKeySubject = Depends(get_project_api_subject),
    conn: asyncpg.Connection = Depends(get_db),
):
    await _ensure_companion_in_project(
        conn,
        companion_id,
        subject.project.id,
        subject.project.owner_id,
    )
    updated = await CompanionRepository.update_companion(
        conn,
        companion_id,
        subject.project.owner_id,
        payload.to_model(),
    )
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Companion not found")
    return _companion_to_resource(updated, subject.project.id)


# ──────────────────────────────────────────────────────────────────────────────
# Profile schema endpoints
# ──────────────────────────────────────────────────────────────────────────────


@router.put("/companions/{companion_id}/profile-schema", response_model=ProfileSchemaResponse)
async def upsert_profile_schema(
    companion_id: UUID,
    payload: ProfileSchemaRequest,
    subject: ProjectApiKeySubject = Depends(get_project_api_subject),
    conn: asyncpg.Connection = Depends(get_db),
):
    await _ensure_companion_in_project(
        conn,
        companion_id,
        subject.project.id,
        subject.project.owner_id,
    )
    result = await ProjectProfileSchemaRepository.upsert_schema(
        conn,
        project_id=subject.project.id,
        companion_id=companion_id,
        schema=payload.schema,
        updated_by=subject.project.owner_id,
    )
    return ProfileSchemaResponse.from_model(result)


@router.get("/companions/{companion_id}/profile-schema", response_model=ProfileSchemaResponse)
async def get_profile_schema(
    companion_id: UUID,
    subject: ProjectApiKeySubject = Depends(get_project_api_subject),
    conn: asyncpg.Connection = Depends(get_db),
):
    await _ensure_companion_in_project(
        conn,
        companion_id,
        subject.project.id,
        subject.project.owner_id,
    )
    result = await ProjectProfileSchemaRepository.get_schema(conn, companion_id)
    if not result:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Profile schema not found")
    return ProfileSchemaResponse.from_model(result)


# ──────────────────────────────────────────────────────────────────────────────
# Knowledge ingestion
# ──────────────────────────────────────────────────────────────────────────────


@router.post(
    "/companions/{companion_id}/knowledge",
    response_model=KnowledgeJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def ingest_knowledge(
    companion_id: UUID,
    payload: KnowledgeIngestionRequest,
    subject: ProjectApiKeySubject = Depends(get_project_api_subject),
    conn: asyncpg.Connection = Depends(get_db),
):
    _ = await _ensure_companion_in_project(
        conn,
        companion_id,
        subject.project.id,
        subject.project.owner_id,
    )

    job = await KnowledgeIngestionJobRepository.create_job(
        conn,
        project_id=subject.project.id,
        companion_id=companion_id,
        source_type=payload.type,
        payload_ref=payload.key,
        submitted_by_user=None,
        submitted_by_key=subject.api_key.id,
        metadata={
            "ingested_via": "api",
            "payload_type": payload.type,
            "payload_key": payload.key,
        },
    )

    ingest_text: Optional[str] = payload.content.strip() if payload.content else None

    if payload.key:
        asset_text = _load_ingestion_asset(payload.key)
        if asset_text is None:
            await KnowledgeIngestionJobRepository.update_status(
                conn,
                job.id,
                "failed",
                error="Unknown ingestion key",
                mark_started=True,
                mark_completed=True,
            )
            job = await KnowledgeIngestionJobRepository.get_job_by_id(conn, job.id)
            return KnowledgeJobResponse.from_model(job)  # type: ignore[arg-type]

        if ingest_text:
            ingest_text = f"{ingest_text}\n\n{asset_text}"
        else:
            ingest_text = asset_text

    if not ingest_text:
        await KnowledgeIngestionJobRepository.update_status(
            conn,
            job.id,
            "failed",
            error="No content provided",
            mark_started=True,
            mark_completed=True,
        )
        job = await KnowledgeIngestionJobRepository.get_job_by_id(conn, job.id)
        return KnowledgeJobResponse.from_model(job)  # type: ignore[arg-type]

    try:
        await KnowledgeIngestionJobRepository.update_status(
            conn,
            job.id,
            "running",
            mark_started=True,
        )
        assert ingest_text is not None  # Defensive: ensured by guard above
        mem_payload = MemoryCreate(
            content=ingest_text,
            sender_type="developer",
            modality="text",
            external_user_id=None,
        )
        memory_id = await MemoryService.create(
            conn,
            companion_id=companion_id,
            payload=mem_payload,
            importance_guidance=None,
        )
        metadata_payload = {"memory_id": memory_id}
        if payload.key:
            metadata_payload["resolved_from_key"] = payload.key
        await _record_job_metadata(conn, job.id, metadata_payload)
        job = await KnowledgeIngestionJobRepository.update_status(
            conn,
            job.id,
            "succeeded",
            mark_completed=True,
        )
        assert job is not None
        return KnowledgeJobResponse.from_model(job)
    except Exception as exc:
        await KnowledgeIngestionJobRepository.update_status(
            conn,
            job.id,
            "failed",
            error=str(exc),
            mark_completed=True,
        )
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to ingest knowledge")


@router.get("/knowledge-jobs/{job_id}", response_model=KnowledgeJobResponse)
async def get_knowledge_job(
    job_id: UUID,
    subject: ProjectApiKeySubject = Depends(get_project_api_subject),
    conn: asyncpg.Connection = Depends(get_db),
):
    job = await KnowledgeIngestionJobRepository.get_job_by_id(conn, job_id)
    if not job or job.project_id != subject.project.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return KnowledgeJobResponse.from_model(job)


# ──────────────────────────────────────────────────────────────────────────────
# Chat endpoints
# ──────────────────────────────────────────────────────────────────────────────


@router.post(
    "/companions/{companion_id}/chat",
    response_model=ChatCompletionResponse,
)
async def chat_with_companion(
    companion_id: UUID,
    payload: ChatRequest,
    subject: ProjectApiKeySubject = Depends(get_project_api_subject),
    conn: asyncpg.Connection = Depends(get_db),
):
    companion = await _ensure_companion_in_project(
        conn,
        companion_id,
        subject.project.id,
        subject.project.owner_id,
    )

    conversation_id = payload.conversation_id
    if conversation_id:
        conversation = await get_conversation_by_id(conn, conversation_id)
        if (
            not conversation
            or conversation["companion_id"] != companion_id
            or not await CompanionRepository.is_companion_in_project(
                conn,
                companion_id,
                subject.project.id,
            )
        ):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    else:
        conversation_id = await create_conversation_for_companion(
            conn,
            companion_id,
            payload.external_user_id,
        )

    await add_message_returning(
        conn,
        conversation_id,
        "user",
        payload.message,
        input_modality="text",
    )

    history_rows = await get_conversation_messages(conn, conversation_id)
    try:
        effective_prompt, _ = await build_effective_system_prompt(conn, companion_id=companion_id)
    except Exception:
        effective_prompt = companion.config.system_prompt.full_system_prompt or "You are a helpful and friendly companion."

    llm_messages: List[Dict[str, str]] = []
    if effective_prompt:
        llm_messages.append({"role": "system", "content": effective_prompt})
    for row in history_rows:
        llm_messages.append({"role": row["role"], "content": row["content"]})

    timings: Dict[str, Any] = {}
    assistant_text = await generate_llm_response_direct(
        payload.model or "openai-gpt4o-mini",
        llm_messages,
        temperature=payload.temperature or 0.7,
        timings=timings,
    )

    await add_message_returning(
        conn,
        conversation_id,
        "assistant",
        assistant_text,
        input_modality="text",
    )

    return _chat_response_payload(
        model=payload.model or "openai-gpt4o-mini",
        content=assistant_text,
        conversation_id=conversation_id,
        project_id=subject.project.id,
    )


@router.post("/companions/{companion_id}/chat/stream")
async def stream_chat_with_companion(
    companion_id: UUID,
    payload: ChatRequest,
    subject: ProjectApiKeySubject = Depends(get_project_api_subject),
    conn: asyncpg.Connection = Depends(get_db),
):
    companion = await _ensure_companion_in_project(
        conn,
        companion_id,
        subject.project.id,
        subject.project.owner_id,
    )

    provider = payload.model or "openai-gpt4o-mini"
    client, resolved_model, _ = resolve_llm_client(provider)
    temperature = payload.temperature or 0.7

    conversation_id = payload.conversation_id
    if conversation_id:
        conversation = await get_conversation_by_id(conn, conversation_id)
        if (
            not conversation
            or conversation["companion_id"] != companion_id
            or not await CompanionRepository.is_companion_in_project(
                conn,
                companion_id,
                subject.project.id,
            )
        ):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    else:
        conversation_id = await create_conversation_for_companion(
            conn,
            companion_id,
            payload.external_user_id,
        )

    user_row = await add_message_returning(
        conn,
        conversation_id,
        "user",
        payload.message,
        input_modality="text",
    )

    history_rows = await get_conversation_messages(conn, conversation_id)
    recent_messages = [{"role": row["role"], "content": row["content"]} for row in history_rows]

    try:
        effective_prompt, _ = await build_effective_system_prompt(conn, companion_id=companion_id)
    except Exception:
        effective_prompt = companion.config.system_prompt.full_system_prompt or "You are a helpful and friendly companion."

    memory_enabled = bool(companion.config.memory.enabled)
    response_id = f"chatcmpl-{uuid4()}"
    created_ts = int(time.time())

    async def event_stream():
        seq = 0

        def sse(event: str, data: Dict[str, Any] | None = None) -> str:
            nonlocal seq
            seq += 1
            payload_str = json.dumps(data or {})
            return f"event: {event}\nid: {seq}\ndata: {payload_str}\n\n"

        timings: Dict[str, Any] = {}

        try:
            yield sse(
                "ack",
                {
                    "conversation_id": str(conversation_id),
                    "message": {
                        "id": str(user_row["id"]),
                        "role": user_row["role"],
                        "content": user_row["content"],
                        "created_at": user_row["created_at"].isoformat(),
                    },
                },
            )

            memory_block = ""
            if memory_enabled:
                yield sse("status", {"stage": "retrieving", "phase": "start"})
                memory_block = await build_transient_memory_block(
                    conn,
                    companion_id=companion_id,
                    user_text=payload.message,
                    external_user_id=payload.external_user_id,
                    conversation_id=conversation_id,
                    memory_enabled=True,
                    timings=timings,
                    recent_messages=recent_messages,
                )
                retrieval_meta = {}
                if "retrieval_items" in timings:
                    retrieval_meta["retrieval_items"] = int(timings["retrieval_items"])
                if "retrieval_ms" in timings:
                    retrieval_meta["retrieval_ms"] = float(timings["retrieval_ms"])
                yield sse(
                    "status",
                    {"stage": "retrieving", "phase": "end", "meta": retrieval_meta},
                )

            llm_messages: List[Dict[str, str]] = []
            if effective_prompt:
                llm_messages.append({"role": "system", "content": effective_prompt})
            if payload.profile:
                llm_messages.append(
                    {
                        "role": "system",
                        "content": f"# USER PROFILE\n{json.dumps(payload.profile, ensure_ascii=False)}",
                    }
                )
            if memory_block:
                llm_messages.append({"role": "system", "content": memory_block})
            for row in history_rows:
                llm_messages.append({"role": row["role"], "content": row["content"]})

            yield sse(
                "status",
                {"stage": "thinking", "phase": "start", "meta": {"model": resolved_model}},
            )

            assistant_parts: List[str] = []
            env_max = int(os.getenv("TEXT_LLM_MAX_TOKENS", "180") or 180)
            max_tokens = max(1, min(env_max, 180))
            HEARTBEAT_SEC = 15.0
            last_beat = asyncio.get_event_loop().time()

            try:
                stream = await client.chat.completions.create(
                    model=resolved_model,
                    messages=llm_messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    stream=True,
                )
                async for chunk in stream:  # type: ignore[attr-defined]
                    delta_text = _extract_delta_content(chunk)
                    if delta_text:
                        assistant_parts.append(delta_text)
                        yield sse(
                            "delta",
                            _format_delta_chunk(
                                response_id=response_id,
                                created_ts=created_ts,
                                model=resolved_model,
                                content=delta_text,
                            ),
                        )
                    finish_reason = _extract_finish_reason(chunk)
                    if finish_reason and finish_reason != "stop":
                        yield sse("status", {"stage": "thinking", "phase": "end"})
                        raise HTTPException(
                            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                            detail=f"Streaming interrupted ({finish_reason})",
                        )
                    now = asyncio.get_event_loop().time()
                    if (now - last_beat) >= HEARTBEAT_SEC:
                        yield ": keep-alive\n\n"
                        last_beat = now
            finally:
                yield sse("status", {"stage": "thinking", "phase": "end"})

            assistant_text = "".join(assistant_parts).strip()
            assistant_row = await add_message_returning(
                conn,
                conversation_id,
                "assistant",
                assistant_text,
                input_modality="text",
            )

            final_payload = _format_final_completion(
                response_id=response_id,
                created_ts=created_ts,
                model=resolved_model,
                content=assistant_text,
                conversation_id=conversation_id,
                project_id=subject.project.id,
            )
            yield sse("message", final_payload)
            yield sse(
                "done",
                {
                    "conversation_id": str(conversation_id),
                    "assistant_message_id": str(assistant_row["id"]),
                },
            )
        except HTTPException as exc:
            yield sse("error", {"detail": exc.detail})
        except Exception as exc:  # pragma: no cover - defensive
            yield sse("error", {"detail": str(exc)})

    return StreamingResponse(event_stream(), media_type="text/event-stream")


# ──────────────────────────────────────────────────────────────────────────────
# Conversation retrieval
# ──────────────────────────────────────────────────────────────────────────────


@router.get("/conversations/{conversation_id}", response_model=ConversationResponse)
async def get_conversation(
    conversation_id: UUID,
    subject: ProjectApiKeySubject = Depends(get_project_api_subject),
    conn: asyncpg.Connection = Depends(get_db),
):
    conversation = await get_conversation_by_id(conn, conversation_id)
    if not conversation:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    companion_id = conversation["companion_id"]
    await _ensure_companion_in_project(
        conn,
        companion_id,
        subject.project.id,
        subject.project.owner_id,
    )

    messages = await get_conversation_messages(conn, conversation_id)
    return ConversationResponse(
        id=conversation_id,
        companion_id=companion_id,
        external_user_id=conversation.get("external_user_id"),
        started_at=conversation["started_at"],
        messages=[
            ConversationMessage(
                id=row["id"],
                role=row["role"],
                content=row["content"],
                created_at=row["created_at"],
            )
            for row in messages
        ],
    )


# ──────────────────────────────────────────────────────────────────────────────
# Voice session placeholder
# ──────────────────────────────────────────────────────────────────────────────


@router.post("/companions/{companion_id}/voice/sessions")
async def create_voice_session(
    companion_id: UUID,
    subject: ProjectApiKeySubject = Depends(get_project_api_subject),
):
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Voice sessions will be available in a future update.",
    )


# ──────────────────────────────────────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────────────────────────────────────


def _extract_delta_content(chunk: Any) -> Optional[str]:
    try:
        choices = getattr(chunk, "choices", None)
        if not choices:
            return None
        delta = getattr(choices[0], "delta", None)
        if not delta:
            return None
        content = getattr(delta, "content", None)
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return "".join(part for part in content if isinstance(part, str))
    except Exception:
        return None
    return None


def _extract_finish_reason(chunk: Any) -> Optional[str]:
    try:
        choices = getattr(chunk, "choices", None)
        if not choices:
            return None
        return getattr(choices[0], "finish_reason", None)
    except Exception:
        return None


def _format_delta_chunk(
    *,
    response_id: str,
    created_ts: int,
    model: str,
    content: str,
) -> Dict[str, Any]:
    return {
        "id": response_id,
        "object": "chat.completion.chunk",
        "created": created_ts,
        "model": model,
        "choices": [
            {
                "index": 0,
                "delta": {"role": "assistant", "content": content},
                "finish_reason": None,
            }
        ],
    }


def _format_final_completion(
    *,
    response_id: str,
    created_ts: int,
    model: str,
    content: str,
    conversation_id: UUID,
    project_id: UUID,
) -> Dict[str, Any]:
    return {
        "id": response_id,
        "object": "chat.completion",
        "created": created_ts,
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
                "emotion_machine": {
                    "metadata": {
                        "conversation_id": str(conversation_id),
                        "project_id": str(project_id),
                    }
                },
            }
        ],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    }
