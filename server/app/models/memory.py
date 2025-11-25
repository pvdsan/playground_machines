from __future__ import annotations

from datetime import datetime
from typing import List, Optional
from uuid import UUID

from pydantic import BaseModel, Field, confloat, conint


class MemoryItem(BaseModel):
    id: UUID
    companion_id: UUID
    content: str
    created_at: datetime
    importance: float = Field(ge=0.0, le=1.0)
    weight_user: float = Field(default=1.0)
    modality: str = Field(default="text")
    last_accessed_at: datetime
    commentary: Optional[str] = None
    conversation_id: Optional[UUID] = None
    sender_type: str = Field(default="user")
    external_user_id: Optional[str] = None
    message_id: Optional[UUID] = None
    is_core: bool = False

    # Optional ranking fields (populated by search)
    similarity: Optional[float] = None
    score: Optional[float] = None


class MemoryCreate(BaseModel):
    content: Optional[str] = None
    message_id: Optional[UUID] = None
    importance: Optional[confloat(ge=0.0, le=1.0)] = None
    weight_user: Optional[float] = 1.0
    modality: Optional[str] = "text"
    commentary: Optional[str] = None
    conversation_id: Optional[UUID] = None
    sender_type: Optional[str] = "user"
    external_user_id: Optional[str] = None
    is_core: Optional[bool] = False


class MemoryUpdate(BaseModel):
    importance: Optional[confloat(ge=0.0, le=1.0)] = None
    commentary: Optional[str] = None
    content: Optional[str] = None


class MemoryQuery(BaseModel):
    query: str
    top_k: Optional[conint(ge=1, le=1000)] = None
    min_saliency: Optional[float] = None
    conversation_id: Optional[UUID] = None
    external_user_id: Optional[str] = None
    sender_type: Optional[str] = None
    modality: Optional[str] = None


class MemorySearchResponse(BaseModel):
    items: List[MemoryItem]


class MemoryListResponse(BaseModel):
    items: List[MemoryItem]
    total_count: int


class MemoryStats(BaseModel):
    total: int
    avg_importance: Optional[float] = None
    avg_weight_user: Optional[float] = None
    by_sender_type: dict[str, int] = Field(default_factory=dict)
    by_modality: dict[str, int] = Field(default_factory=dict)
