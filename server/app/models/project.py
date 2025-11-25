from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, Field


class Project(BaseModel):
    id: UUID
    owner_id: UUID
    name: str
    slug: Optional[str] = None
    is_default: bool = False
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class ProjectSummary(Project):
    companion_count: int = 0


class ProjectApiKey(BaseModel):
    id: UUID
    project_id: UUID
    created_by: Optional[UUID] = None
    name: Optional[str] = None
    prefix: str
    status: str
    scopes: List[str] = Field(default_factory=lambda: ["read", "write"])
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    last_used_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class ProjectApiKeyWithSecret(ProjectApiKey):
    """Response payload when creating a new API key."""

    secret: str


class ProjectCompanionLink(BaseModel):
    project_id: UUID
    companion_id: UUID
    linked_at: datetime

    class Config:
        from_attributes = True


class ProjectProfileSchema(BaseModel):
    companion_id: UUID
    project_id: UUID
    schema: Dict[str, Any]
    updated_at: datetime
    updated_by: Optional[UUID] = None

    class Config:
        from_attributes = True


class KnowledgeIngestionJob(BaseModel):
    id: UUID
    project_id: UUID
    companion_id: UUID
    submitted_by_user: Optional[UUID] = None
    submitted_by_key: Optional[UUID] = None
    source_type: str
    payload_ref: Optional[str] = None
    status: str
    error: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None

    class Config:
        from_attributes = True
