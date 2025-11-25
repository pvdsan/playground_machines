from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence
from uuid import UUID

import asyncpg

from ..models.project import (
    KnowledgeIngestionJob,
    Project,
    ProjectApiKey,
    ProjectCompanionLink,
    ProjectProfileSchema,
    ProjectSummary,
)

logger = logging.getLogger(__name__)


def _normalize_metadata(record: Dict[str, Any]) -> Dict[str, Any]:
    metadata = record.get("metadata")
    if isinstance(metadata, str):
        try:
            record["metadata"] = json.loads(metadata)
        except json.JSONDecodeError:
            record["metadata"] = {}
    elif metadata is None:
        record["metadata"] = {}
    return record


class ProjectRepository:
    """Data access helpers for project entities."""

    @staticmethod
    async def get_project_by_id(conn: asyncpg.Connection, project_id: UUID) -> Optional[Project]:
        row = await conn.fetchrow(
            """
            SELECT id, owner_id, name, slug, is_default, metadata, created_at, updated_at
            FROM projects
            WHERE id = $1
            """,
            project_id,
        )
        if not row:
            return None

        return Project(**_normalize_metadata(dict(row)))

    @staticmethod
    async def get_project_for_owner(
        conn: asyncpg.Connection,
        project_id: UUID,
        owner_id: UUID,
    ) -> Optional[Project]:
        row = await conn.fetchrow(
            """
            SELECT id, owner_id, name, slug, is_default, metadata, created_at, updated_at
            FROM projects
            WHERE id = $1 AND owner_id = $2
            """,
            project_id,
            owner_id,
        )
        return Project(**_normalize_metadata(dict(row))) if row else None

    @staticmethod
    async def get_default_project_for_owner(conn: asyncpg.Connection, owner_id: UUID) -> Optional[Project]:
        row = await conn.fetchrow(
            """
            SELECT id, owner_id, name, slug, is_default, metadata, created_at, updated_at
            FROM projects
            WHERE owner_id = $1
            ORDER BY is_default DESC, created_at ASC
            LIMIT 1
            """,
            owner_id,
        )
        return Project(**_normalize_metadata(dict(row))) if row else None

    @staticmethod
    async def list_projects_for_owner(conn: asyncpg.Connection, owner_id: UUID) -> List[ProjectSummary]:
        rows = await conn.fetch(
            """
            SELECT
                p.id,
                p.owner_id,
                p.name,
                p.slug,
                p.is_default,
                p.metadata,
                p.created_at,
                p.updated_at,
                COUNT(pc.companion_id)::INT AS companion_count
            FROM projects p
            LEFT JOIN project_companions pc ON pc.project_id = p.id
            WHERE p.owner_id = $1
            GROUP BY p.id
            ORDER BY p.is_default DESC, p.created_at ASC
            """,
            owner_id,
        )
        return [ProjectSummary(**_normalize_metadata(dict(row))) for row in rows]

    @staticmethod
    async def is_companion_linked(
        conn: asyncpg.Connection,
        project_id: UUID,
        companion_id: UUID,
    ) -> bool:
        row = await conn.fetchrow(
            """
            SELECT 1
            FROM project_companions
            WHERE project_id = $1 AND companion_id = $2
            """,
            project_id,
            companion_id,
        )
        return row is not None

    @staticmethod
    async def list_companion_links(conn: asyncpg.Connection, project_id: UUID) -> List[ProjectCompanionLink]:
        rows = await conn.fetch(
            """
            SELECT project_id, companion_id, linked_at
            FROM project_companions
            WHERE project_id = $1
            ORDER BY linked_at DESC
            """,
            project_id,
        )
        return [ProjectCompanionLink(**dict(row)) for row in rows]

    @staticmethod
    async def link_companion(
        conn: asyncpg.Connection,
        project_id: UUID,
        companion_id: UUID,
    ) -> None:
        await conn.execute(
            """
            INSERT INTO project_companions (project_id, companion_id)
            VALUES ($1, $2)
            ON CONFLICT (project_id, companion_id) DO NOTHING
            """,
            project_id,
            companion_id,
        )

    @staticmethod
    async def unlink_companion(
        conn: asyncpg.Connection,
        project_id: UUID,
        companion_id: UUID,
    ) -> bool:
        res = await conn.execute(
            """
            DELETE FROM project_companions
            WHERE project_id = $1 AND companion_id = $2
            """,
            project_id,
            companion_id,
        )
        return res == "DELETE 1"


class ProjectApiKeyRepository:
    """Data access helpers for project API keys."""

    @staticmethod
    async def fetch_by_prefix(conn: asyncpg.Connection, prefix: str) -> Optional[asyncpg.Record]:
        return await conn.fetchrow(
            """
            SELECT *
            FROM project_api_keys
            WHERE prefix = $1
            """,
            prefix,
        )

    @staticmethod
    async def get_key(
        conn: asyncpg.Connection,
        key_id: UUID,
        project_id: UUID,
    ) -> Optional[ProjectApiKey]:
        row = await conn.fetchrow(
            """
            SELECT id, project_id, created_by, name, prefix, status, scopes,
                   metadata, created_at, last_used_at, expires_at
            FROM project_api_keys
            WHERE id = $1 AND project_id = $2
            """,
            key_id,
            project_id,
        )
        return ProjectApiKey(**_normalize_metadata(dict(row))) if row else None

    @staticmethod
    async def list_keys(conn: asyncpg.Connection, project_id: UUID) -> List[ProjectApiKey]:
        rows = await conn.fetch(
            """
            SELECT id, project_id, created_by, name, prefix, status, scopes,
                   metadata, created_at, last_used_at, expires_at
            FROM project_api_keys
            WHERE project_id = $1
            ORDER BY created_at DESC
            """,
            project_id,
        )
        return [ProjectApiKey(**_normalize_metadata(dict(row))) for row in rows]

    @staticmethod
    async def create_key(
        conn: asyncpg.Connection,
        *,
        project_id: UUID,
        created_by: Optional[UUID],
        name: Optional[str],
        prefix: str,
        secret_hash: bytes,
        salt: bytes,
        scopes: Sequence[str],
        metadata: Optional[Dict] = None,
        expires_at: Optional[datetime] = None,
    ) -> ProjectApiKey:
        row = await conn.fetchrow(
            """
            INSERT INTO project_api_keys (
                project_id,
                created_by,
                name,
                prefix,
                secret_hash,
                salt,
                scopes,
                metadata,
                expires_at
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, COALESCE($8, '{}'::jsonb), $9)
            RETURNING id, project_id, created_by, name, prefix, status, scopes,
                      metadata, created_at, last_used_at, expires_at
            """,
            project_id,
            created_by,
            name,
            prefix,
            secret_hash,
            salt,
            list(scopes),
            json.dumps(metadata) if isinstance(metadata, dict) else metadata,
            expires_at,
        )
        return ProjectApiKey(**_normalize_metadata(dict(row)))

    @staticmethod
    async def mark_used(conn: asyncpg.Connection, key_id: UUID) -> None:
        await conn.execute(
            """
            UPDATE project_api_keys
            SET last_used_at = now()
            WHERE id = $1
            """,
            key_id,
        )

    @staticmethod
    async def set_status(conn: asyncpg.Connection, key_id: UUID, status: str) -> bool:
        res = await conn.execute(
            """
            UPDATE project_api_keys
            SET status = $2, last_used_at = CASE WHEN $2 = 'revoked' THEN last_used_at ELSE last_used_at END
            WHERE id = $1
            """,
            key_id,
            status,
        )
        return res == "UPDATE 1"


class ProjectProfileSchemaRepository:
    """Helpers for companion profile schema storage."""

    @staticmethod
    async def upsert_schema(
        conn: asyncpg.Connection,
        *,
        project_id: UUID,
        companion_id: UUID,
        schema: Dict,
        updated_by: Optional[UUID],
    ) -> ProjectProfileSchema:
        row = await conn.fetchrow(
            """
            INSERT INTO companion_user_profile_schemas (companion_id, project_id, schema, updated_by)
            VALUES ($1, $2, $3::jsonb, $4)
            ON CONFLICT (companion_id)
            DO UPDATE SET
                project_id = EXCLUDED.project_id,
                schema = EXCLUDED.schema,
                updated_by = EXCLUDED.updated_by,
                updated_at = now()
            RETURNING companion_id, project_id, schema, updated_at, updated_by
            """,
            companion_id,
            project_id,
            json.dumps(schema) if isinstance(schema, dict) else schema,
            updated_by,
        )
        result = dict(row)
        schema = result.get("schema")
        if isinstance(schema, str):
            try:
                result["schema"] = json.loads(schema)
            except json.JSONDecodeError:
                result["schema"] = {}
        return ProjectProfileSchema(**result)

    @staticmethod
    async def get_schema(conn: asyncpg.Connection, companion_id: UUID) -> Optional[ProjectProfileSchema]:
        row = await conn.fetchrow(
            """
            SELECT companion_id, project_id, schema, updated_at, updated_by
            FROM companion_user_profile_schemas
            WHERE companion_id = $1
            """,
            companion_id,
        )
        if not row:
            return None
        result = dict(row)
        schema = result.get("schema")
        if isinstance(schema, str):
            try:
                result["schema"] = json.loads(schema)
            except json.JSONDecodeError:
                result["schema"] = {}
        return ProjectProfileSchema(**result)


class KnowledgeIngestionJobRepository:
    """Data access layer for ingestion job lifecycle."""

    @staticmethod
    async def create_job(
        conn: asyncpg.Connection,
        *,
        project_id: UUID,
        companion_id: UUID,
        source_type: str,
        payload_ref: Optional[str],
        submitted_by_user: Optional[UUID],
        submitted_by_key: Optional[UUID],
        metadata: Optional[Dict] = None,
    ) -> KnowledgeIngestionJob:
        row = await conn.fetchrow(
            """
            INSERT INTO knowledge_ingestion_jobs (
                project_id,
                companion_id,
                submitted_by_user,
                submitted_by_key,
                source_type,
                payload_ref,
                metadata
            )
            VALUES ($1, $2, $3, $4, $5, $6, COALESCE($7, '{}'::jsonb))
            RETURNING *
            """,
            project_id,
            companion_id,
            submitted_by_user,
            submitted_by_key,
            source_type,
            payload_ref,
            json.dumps(metadata) if isinstance(metadata, dict) else metadata,
        )
        result = dict(row)
        meta = result.get("metadata")
        if isinstance(meta, str):
            try:
                result["metadata"] = json.loads(meta)
            except json.JSONDecodeError:
                result["metadata"] = {}
        return KnowledgeIngestionJob(**result)

    @staticmethod
    async def update_status(
        conn: asyncpg.Connection,
        job_id: UUID,
        status: str,
        *,
        error: Optional[str] = None,
        mark_started: bool = False,
        mark_completed: bool = False,
    ) -> Optional[KnowledgeIngestionJob]:
        set_started = ", started_at = COALESCE(started_at, now())" if mark_started else ""
        set_completed = ", completed_at = COALESCE(completed_at, now())" if mark_completed else ""
        row = await conn.fetchrow(
            f"""
            UPDATE knowledge_ingestion_jobs
            SET status = $2,
                error = $3
                {set_started}
                {set_completed}
            WHERE id = $1
            RETURNING *
            """,
            job_id,
            status,
            error,
        )
        if not row:
            return None
        result = dict(row)
        meta = result.get("metadata")
        if isinstance(meta, str):
            try:
                result["metadata"] = json.loads(meta)
            except json.JSONDecodeError:
                result["metadata"] = {}
        return KnowledgeIngestionJob(**result)

    @staticmethod
    async def get_job_by_id(conn: asyncpg.Connection, job_id: UUID) -> Optional[KnowledgeIngestionJob]:
        row = await conn.fetchrow(
            """
            SELECT *
            FROM knowledge_ingestion_jobs
            WHERE id = $1
            """,
            job_id,
        )
        if not row:
            return None
        result = dict(row)
        meta = result.get("metadata")
        if isinstance(meta, str):
            try:
                result["metadata"] = json.loads(meta)
            except json.JSONDecodeError:
                result["metadata"] = {}
        return KnowledgeIngestionJob(**result)

    @staticmethod
    async def list_jobs_for_companion(
        conn: asyncpg.Connection,
        companion_id: UUID,
        limit: int = 50,
    ) -> List[KnowledgeIngestionJob]:
        rows = await conn.fetch(
            """
            SELECT *
            FROM knowledge_ingestion_jobs
            WHERE companion_id = $1
            ORDER BY created_at DESC
            LIMIT $2
            """,
            companion_id,
            limit,
        )
        return [KnowledgeIngestionJob(**dict(row)) for row in rows]
