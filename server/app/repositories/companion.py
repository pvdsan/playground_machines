import json
import logging
from datetime import datetime, timezone
import os
from typing import List, Optional
from uuid import UUID

import asyncpg
from fastapi import HTTPException, status

from ..models.companion import (
    CompanionCreate, CompanionUpdate, CompanionSummary,
    CompanionDetail, CompanionConfig, CompanionVersion,
    CompanionVersionSummary, parse_companion_config_payload,
)
from .share import CompanionShareRepository

logger = logging.getLogger(__name__)

class CompanionRepository:
    """Repository for companion data operations"""

    @staticmethod
    def _format_relative_time(dt: datetime) -> str:
        """Format datetime as relative time (e.g., '2 days ago')"""
        now = datetime.now(timezone.utc)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        
        diff = now - dt
        days = diff.days
        hours = diff.seconds // 3600
        minutes = (diff.seconds // 60) % 60

        if days > 0:
            return f"{days} day{'s' if days != 1 else ''} ago"
        elif hours > 0:
            return f"{hours} hour{'s' if hours != 1 else ''} ago"
        elif minutes > 0:
            return f"{minutes} minute{'s' if minutes != 1 else ''} ago"
        else:
            return "Just now"

    @staticmethod
    async def get_companions_by_user(conn: asyncpg.Connection, user_id: UUID) -> List[CompanionSummary]:
        """Get all companions belonging to a user"""
        query = """
            SELECT c.id, c.name, 
                   COALESCE(MAX(cv.created_at), c.created_at) as last_updated
            FROM companions c
            LEFT JOIN companion_versions cv ON c.id = cv.companion_id
            WHERE c.owner_id = $1
            GROUP BY c.id, c.name, c.created_at
            ORDER BY last_updated DESC
        """
        
        rows = await conn.fetch(query, user_id)
        return [
            CompanionSummary(
                id=row['id'],
                name=row['name'],
                last_updated=CompanionRepository._format_relative_time(row['last_updated'])
            )
            for row in rows
        ]

    @staticmethod
    async def get_companion_by_id_no_auth(conn: asyncpg.Connection, companion_id: UUID) -> Optional[CompanionDetail]:
        """Get companion with full configuration (no user authorization check)"""
        # Get basic companion info
        companion_query = """
            SELECT id, owner_id, name, description, created_at
            FROM companions 
            WHERE id = $1
        """
        companion_row = await conn.fetchrow(companion_query, companion_id)
        
        if not companion_row:
            return None

        # Get latest version with configuration
        version_query = """
            SELECT id, companion_id, version_number, system_prompt, voice_id, 
                   memory_enabled, status, created_at
            FROM companion_versions 
            WHERE companion_id = $1 
            ORDER BY version_number DESC, created_at DESC
            LIMIT 1
        """
        version_row = await conn.fetchrow(version_query, companion_id)
        
        # Parse system prompt as JSON to get configuration (handles double-encoded JSON)
        config = parse_companion_config_payload(
            version_row['system_prompt'] if version_row else None
        )

        companion = CompanionDetail(
            id=companion_row['id'],
            owner_id=companion_row['owner_id'],
            name=companion_row['name'],
            description=companion_row['description'],
            created_at=companion_row['created_at'],
            config=config,
            current_version=CompanionVersion(**dict(version_row)) if version_row else None
        )

        return companion

    @staticmethod
    async def exists_companion_owned(conn: asyncpg.Connection, companion_id: UUID, user_id: UUID) -> bool:
        row = await conn.fetchrow(
            "SELECT 1 FROM companions WHERE id = $1 AND owner_id = $2",
            companion_id, user_id,
        )
        return bool(row)

    @staticmethod
    async def list_companion_versions(
        conn: asyncpg.Connection,
        companion_id: UUID,
        user_id: UUID,
    ) -> Optional[List[CompanionVersionSummary]]:
        """Return companion version summaries for a user-owned companion."""

        query = """
            SELECT cv.id, cv.version_number, cv.system_prompt, cv.created_at
            FROM companion_versions cv
            INNER JOIN companions c ON c.id = cv.companion_id
            WHERE cv.companion_id = $1 AND c.owner_id = $2
            ORDER BY cv.version_number DESC, cv.created_at DESC
        """

        rows = await conn.fetch(query, companion_id, user_id)

        if not rows:
            # Distinguish between "no versions" and "no access"
            owns = await CompanionRepository.exists_companion_owned(conn, companion_id, user_id)
            if not owns:
                return None
            return []

        summaries: List[CompanionVersionSummary] = []
        for row in rows:
            summaries.append(
                CompanionVersionSummary(
                    id=row['id'],
                    version_number=row['version_number'],
                    created_at=row['created_at'],
                    config=parse_companion_config_payload(row['system_prompt'])
                )
            )
        return summaries

    @staticmethod
    async def get_companion_version_config(
        conn: asyncpg.Connection,
        companion_id: UUID,
        version_id: UUID,
        user_id: UUID,
    ) -> Optional[CompanionConfig]:
        """Return a sanitized configuration snapshot for a specific version."""

        query = """
            SELECT cv.system_prompt
            FROM companion_versions cv
            INNER JOIN companions c ON c.id = cv.companion_id
            WHERE cv.companion_id = $1 AND cv.id = $2 AND c.owner_id = $3
        """

        row = await conn.fetchrow(query, companion_id, version_id, user_id)
        if not row:
            return None

        return parse_companion_config_payload(row['system_prompt'])

    @staticmethod
    async def get_companion_by_id(conn: asyncpg.Connection, companion_id: UUID, user_id: UUID) -> Optional[CompanionDetail]:
        """Get companion with full configuration"""
        # Get basic companion info
        companion_query = """
            SELECT id, owner_id, name, description, created_at
            FROM companions 
            WHERE id = $1 AND owner_id = $2
        """
        companion_row = await conn.fetchrow(companion_query, companion_id, user_id)
        
        if not companion_row:
            return None

        # Get latest version with configuration
        version_query = """
            SELECT id, companion_id, version_number, system_prompt, voice_id, 
                   memory_enabled, status, created_at
            FROM companion_versions 
            WHERE companion_id = $1 
            ORDER BY version_number DESC, created_at DESC
            LIMIT 1
        """
        version_row = await conn.fetchrow(version_query, companion_id)
        
        if os.getenv("COMPANION_VERBOSE_DEBUG", "false").lower() in ("1","true","yes","on"):
            all_versions = await conn.fetch(
                "SELECT version_number, status, created_at FROM companion_versions WHERE companion_id = $1 ORDER BY version_number DESC",
                companion_id
            )
            logger.info(f"[DEBUG] All versions for companion {companion_id}: {[(v['version_number'], v['status'], v['created_at']) for v in all_versions]}")
            logger.info(f"[DEBUG] Retrieved companion {companion_id} - latest version: {version_row['version_number'] if version_row else 'None'}, status: {version_row['status'] if version_row else 'None'}")
            if version_row and version_row['system_prompt']:
                try:
                    parsed = json.loads(version_row['system_prompt'])
                    if 'system_prompt' in parsed and 'full_system_prompt' in parsed['system_prompt']:
                        logger.info(f"[DEBUG] System prompt preview: {parsed['system_prompt']['full_system_prompt'][:100]}...")
                except json.JSONDecodeError:
                    logger.info(f"[DEBUG] Legacy system prompt preview: {version_row['system_prompt'][:100]}...")
        
        config = parse_companion_config_payload(
            version_row['system_prompt'] if version_row else None
        )

        companion = CompanionDetail(
            id=companion_row['id'],
            owner_id=companion_row['owner_id'],
            name=companion_row['name'],
            description=companion_row['description'],
            created_at=companion_row['created_at'],
            config=config,
            current_version=CompanionVersion(**dict(version_row)) if version_row else None
        )

        return companion

    @staticmethod
    async def create_companion(conn: asyncpg.Connection, user_id: UUID, companion_data: CompanionCreate) -> CompanionDetail:
        """Create a new companion with initial version and deployment"""
        async with conn.transaction():
            # Create companion
            companion_query = """
                INSERT INTO companions (owner_id, name, description)
                VALUES ($1, $2, $3)
                RETURNING id, owner_id, name, description, created_at
            """
            
            try:
                companion_row = await conn.fetchrow(
                    companion_query,
                    user_id,
                    companion_data.name,
                    companion_data.description
                )
                
                companion_id = companion_row['id']
                
                # Create initial version with configuration
                config_json = companion_data.config.model_dump() if companion_data.config else {}
                
                version_query = """
                    INSERT INTO companion_versions (companion_id, system_prompt, memory_enabled, status)
                    VALUES ($1, $2, $3, 'DRAFT')
                    RETURNING id, companion_id, version_number, system_prompt, voice_id, 
                              memory_enabled, status, created_at
                """
                
                version_row = await conn.fetchrow(
                    version_query,
                    companion_id,
                    json.dumps(config_json),
                    companion_data.config.memory.enabled if companion_data.config else False
                )

                return CompanionDetail(
                    id=companion_row['id'],
                    owner_id=companion_row['owner_id'],
                    name=companion_row['name'],
                    description=companion_row['description'],
                    created_at=companion_row['created_at'],
                    config=companion_data.config or CompanionConfig(),
                    current_version=CompanionVersion(**dict(version_row))
                )
                
            except Exception as e:
                logger.exception("Companion creation failed")
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="Failed to create companion"
                )

    @staticmethod
    async def update_companion(
        conn: asyncpg.Connection, 
        companion_id: UUID, 
        user_id: UUID, 
        updates: CompanionUpdate
    ) -> Optional[CompanionDetail]:
        """Update companion (creates new version if config changes)"""
        async with conn.transaction():
            # Check if companion exists and belongs to user
            existing = await CompanionRepository.get_companion_by_id(conn, companion_id, user_id)
            if not existing:
                return None

            previous_name: Optional[str] = existing.name if updates.name is not None else None

            # Update basic companion info if provided
            if updates.name is not None or updates.description is not None:
                update_fields = []
                values = []
                param_count = 1
                
                if updates.name is not None:
                    update_fields.append(f"name = ${param_count}")
                    values.append(updates.name)
                    param_count += 1
                
                if updates.description is not None:
                    update_fields.append(f"description = ${param_count}")
                    values.append(updates.description)
                    param_count += 1
                
                update_query = f"""
                    UPDATE companions 
                    SET {', '.join(update_fields)}
                    WHERE id = ${param_count} AND owner_id = ${param_count + 1}
                """
                values.extend([companion_id, user_id])
                
                await conn.execute(update_query, *values)

            # Keep the share display name aligned with the companion unless a manual override exists.
            if updates.name is not None:
                share = await CompanionShareRepository.get_for_companion(conn, companion_id)
                if share:
                    should_overwrite = (
                        share.display_name is None
                        or (previous_name is not None and share.display_name == previous_name)
                    )
                    if should_overwrite and updates.name != share.display_name:
                        await CompanionShareRepository.update(
                            conn,
                            share.id,
                            display_name=updates.name,
                        )

            # Create new version if config is provided
            if updates.config is not None:
                config_json = updates.config.model_dump()

                # Compute effective system prompt for the new config using current core memories
                try:
                    from ..services.context_assembly import build_effective_system_prompt_for_config
                    builder_prompt = updates.config.system_prompt.full_system_prompt if updates.config and updates.config.system_prompt else ""
                    effective_prompt = await build_effective_system_prompt_for_config(
                        conn, companion_id=companion_id, builder_prompt=builder_prompt or ""
                    )
                except Exception:
                    effective_prompt = None

                # Create new version via helper to populate effective_system_prompt
                from .companion import CompanionConfig as _Cfg
                cfg_obj = _Cfg(**config_json)
                version_id = await CompanionRepository.create_companion_version_from_config(
                    conn,
                    companion_id,
                    cfg_obj,
                    status='DEPLOYED',
                    effective_system_prompt=effective_prompt,
                )
                
                # Deactivate old deployments
                await conn.execute(
                    "UPDATE deployments SET is_active = false WHERE companion_id = $1",
                    companion_id
                )
                
                # Create new deployment for updated version
                import uuid
                deployment_slug = f"companion-{companion_id}-v{version_id}"
                await conn.execute(
                    """
                    INSERT INTO deployments (companion_id, version_id, slug, is_active)
                    VALUES ($1, $2, $3, true)
                    """,
                    companion_id,
                    version_id,
                    deployment_slug
                )
                
                logger.info(f"Created new deployment for companion {companion_id} version {version_id}")

            # Return updated companion
            return await CompanionRepository.get_companion_by_id(conn, companion_id, user_id)

    @staticmethod
    async def create_companion_version_from_config(
        conn: asyncpg.Connection, 
        companion_id: UUID, 
        config: CompanionConfig,
        status: str = 'SESSION',
        effective_system_prompt: Optional[str] = None,
    ) -> UUID:
        """
        Create a new companion version from a configuration object.
        Used when system prompt changes and we need to version it.
        
        Args:
            conn: Database connection
            companion_id: ID of the companion
            config: CompanionConfig object with the current configuration
            status: Version status ('SESSION' for testing, 'DEPLOYED' for saved)
            
        Returns:
            UUID of the created version
        """
        config_json = config.model_dump()
        
        if effective_system_prompt is None:
            version_query = """
                INSERT INTO companion_versions (companion_id, system_prompt, memory_enabled, status)
                VALUES ($1, $2, $3, $4)
                RETURNING id, version_number
            """
            version_row = await conn.fetchrow(
                version_query,
                companion_id,
                json.dumps(config_json),
                config.memory.enabled,
                status
            )
        else:
            version_query = """
                INSERT INTO companion_versions (companion_id, system_prompt, memory_enabled, status, effective_system_prompt)
                VALUES ($1, $2, $3, $4, $5)
                RETURNING id, version_number
            """
            version_row = await conn.fetchrow(
                version_query,
                companion_id,
                json.dumps(config_json),
                config.memory.enabled,
                status,
                effective_system_prompt,
            )
        
        logger.info(f"[DEBUG] Created companion version {version_row['id']} v{version_row['version_number']} for companion {companion_id} with status {status}")
        logger.info(f"[DEBUG] New version system prompt preview: {config_json.get('system_prompt', {}).get('full_system_prompt', '')[:100]}...")
        return version_row['id']

    @staticmethod
    async def delete_companion(conn: asyncpg.Connection, companion_id: UUID, user_id: UUID) -> bool:
        """Delete companion (cascades to versions)"""
        query = "DELETE FROM companions WHERE id = $1 AND owner_id = $2"
        try:
            result = await conn.execute(query, companion_id, user_id)
            return result == "DELETE 1"
        except Exception as e:
            logger.exception("Companion deletion failed")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to delete companion"
            )

    @staticmethod
    async def is_companion_in_project(
        conn: asyncpg.Connection,
        companion_id: UUID,
        project_id: UUID,
    ) -> bool:
        row = await conn.fetchrow(
            """
            SELECT 1
            FROM project_companions pc
            JOIN companions c ON c.id = pc.companion_id
            JOIN projects p ON p.id = pc.project_id
            WHERE pc.companion_id = $1
              AND pc.project_id = $2
              AND c.owner_id = p.owner_id
            """,
            companion_id,
            project_id,
        )
        return row is not None

    @staticmethod
    async def list_companions_for_project(
        conn: asyncpg.Connection,
        project_id: UUID,
    ) -> List[CompanionSummary]:
        rows = await conn.fetch(
            """
            SELECT c.id, c.name,
                   COALESCE(MAX(cv.created_at), c.created_at) AS last_updated
            FROM companions c
            JOIN project_companions pc ON pc.companion_id = c.id
            LEFT JOIN companion_versions cv ON cv.companion_id = c.id
            WHERE pc.project_id = $1
            GROUP BY c.id, c.name, c.created_at
            ORDER BY last_updated DESC
            """,
            project_id,
        )
        return [
            CompanionSummary(
                id=row["id"],
                name=row["name"],
                last_updated=CompanionRepository._format_relative_time(row["last_updated"]),
            )
            for row in rows
        ]
