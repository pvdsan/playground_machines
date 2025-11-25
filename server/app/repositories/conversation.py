"""
Repository for conversation and message operations following the CONVERSATION_PERSISTENCE_PLAN.

This module provides database operations for:
- Creating and managing conversations tied to WebSocket sessions
- Storing and retrieving conversation messages
- Supporting the session-based testing workflow where each "Press to Speak" creates a new conversation
"""

from uuid import UUID, uuid4
from typing import List, Optional, Dict, Any
from datetime import datetime
import asyncpg
import logging

logger = logging.getLogger(__name__)


async def create_conversation(
    conn: asyncpg.Connection,
    deployment_id: UUID,
    external_user_id: str,
    *,
    share_id: Optional[UUID] = None,
    share_token_hash: Optional[bytes] = None,
) -> UUID:
    """
    Create new conversation and return its ID.
    
    Args:
        conn: Database connection
        deployment_id: ID of the deployment (companion version being tested)
        external_user_id: Session ID or user identifier for tracking
        
    Returns:
        UUID of the created conversation
    """
    # Get companion_id from deployment
    companion_row = await conn.fetchrow(
        "SELECT companion_id FROM deployments WHERE id = $1",
        deployment_id
    )
    if not companion_row:
        raise ValueError(f"Deployment {deployment_id} not found")
    
    companion_id = companion_row['companion_id']
    conversation_id = uuid4()
    await conn.execute(
        """
        INSERT INTO conversations (
            id, deployment_id, external_user_id, companion_id, share_id, share_token_hash
        ) VALUES ($1, $2, $3, $4, $5, $6)
        """,
        conversation_id,
        deployment_id,
        external_user_id,
        companion_id,
        share_id,
        share_token_hash,
    )
    logger.info(f"Created conversation {conversation_id} for deployment {deployment_id} (companion {companion_id})")
    return conversation_id


async def create_conversation_for_companion(
    conn: asyncpg.Connection,
    companion_id: UUID,
    external_user_id: str,
    *,
    share_id: Optional[UUID] = None,
    share_token_hash: Optional[bytes] = None,
) -> UUID:
    """
    Create conversation directly linked to companion (for development/testing).
    No deployment required.
    
    Args:
        conn: Database connection
        companion_id: ID of the companion
        external_user_id: Session ID or user identifier for tracking
        
    Returns:
        UUID of the created conversation
    """
    conversation_id = uuid4()
    await conn.execute(
        """
        INSERT INTO conversations (
            id, external_user_id, companion_id, share_id, share_token_hash
        ) VALUES ($1, $2, $3, $4, $5)
        """,
        conversation_id,
        external_user_id,
        companion_id,
        share_id,
        share_token_hash,
    )
    logger.info(f"Created conversation {conversation_id} directly for companion {companion_id}")
    return conversation_id


async def create_conversation_for_companion_version(
    conn: asyncpg.Connection,
    companion_id: UUID,
    version_id: UUID,
    external_user_id: str,
    *,
    share_id: Optional[UUID] = None,
    share_token_hash: Optional[bytes] = None,
) -> UUID:
    """
    Create conversation linked to a specific companion version.
    This ensures analytics can retrieve the exact system prompt used.
    
    Args:
        conn: Database connection
        companion_id: ID of the companion
        version_id: ID of the specific companion version used
        external_user_id: Session ID or user identifier for tracking
        
    Returns:
        UUID of the created conversation
    """
    # Create a temporary deployment for this version to maintain the existing schema
    # This allows us to link the conversation to the specific version
    deployment_id = uuid4()
    conversation_id = uuid4()
    
    # Create temporary deployment with a slug that stays unique even when truncated
    # Keep room for a hyphen and an 8-char suffix derived from conversation_id
    suffix = str(conversation_id)[:8]
    prefix = "session-"
    max_len = 50
    room_for_user = max_len - len(prefix) - 1 - len(suffix)
    user_part = (external_user_id or "user")[: max(room_for_user, 0)]
    slug = f"{prefix}{user_part}-{suffix}"
    await conn.execute(
        """
        INSERT INTO deployments (id, companion_id, version_id, slug, is_active)
        VALUES ($1, $2, $3, $4, false)
        """,
        deployment_id,
        companion_id,
        version_id,
        slug,
    )
    
    # Create conversation linked to the deployment (and thus the version)
    await conn.execute(
        """
        INSERT INTO conversations (
            id, deployment_id, external_user_id, companion_id, share_id, share_token_hash
        ) VALUES ($1, $2, $3, $4, $5, $6)
        """,
        conversation_id,
        deployment_id,
        external_user_id,
        companion_id,
        share_id,
        share_token_hash,
    )
    
    logger.info(f"Created conversation {conversation_id} for companion {companion_id} version {version_id}")
    return conversation_id


async def add_message(
    conn: asyncpg.Connection,
    conversation_id: UUID,
    role: str,
    content: str,
    *,
    input_modality: Optional[str] = None,
) -> UUID:
    """
    Add message to conversation.
    
    Args:
        conn: Database connection
        conversation_id: ID of the conversation
        role: Message role ('system', 'user', 'assistant')
        content: Message content
        
    Returns:
        UUID of the created message
    """
    message_id = uuid4()
    await conn.execute(
        """
        INSERT INTO messages (id, conversation_id, role, content, input_modality)
        VALUES ($1, $2, $3, $4, $5)
        """,
        message_id,
        conversation_id,
        role,
        content,
        input_modality,
    )
    logger.debug(f"Added {role} message to conversation {conversation_id}")
    return message_id


async def add_message_returning(
    conn: asyncpg.Connection,
    conversation_id: UUID,
    role: str,
    content: str,
    *,
    input_modality: Optional[str] = None,
) -> Dict[str, Any]:
    """Insert a message and return its row fields (id, role, content, created_at)."""
    from uuid import uuid4
    message_id = uuid4()
    row = await conn.fetchrow(
        """
        INSERT INTO messages (id, conversation_id, role, content, input_modality)
        VALUES ($1, $2, $3, $4, $5)
        RETURNING id, role, content, created_at, input_modality
        """,
        message_id,
        conversation_id,
        role,
        content,
        input_modality,
    )
    return dict(row)


async def get_conversation_messages(
    conn: asyncpg.Connection, 
    conversation_id: UUID
) -> List[Dict[str, Any]]:
    """
    Get all messages for a conversation ordered by creation time.
    
    Args:
        conn: Database connection
        conversation_id: ID of the conversation
        
    Returns:
        List of message dictionaries with id, role, content, created_at
    """
    rows = await conn.fetch(
        """
        SELECT id, role, content, created_at, input_modality
        FROM messages
        WHERE conversation_id = $1
        ORDER BY created_at
        """,
        conversation_id
    )
    return [dict(row) for row in rows]


async def get_conversation_by_session(
    conn: asyncpg.Connection, 
    session_id: str
) -> Optional[Dict[str, Any]]:
    """
    Get the most recent conversation by session ID (external_user_id).
    
    Args:
        conn: Database connection
        session_id: Session identifier used as external_user_id
        
    Returns:
        Conversation dictionary or None if not found
    """
    row = await conn.fetchrow(
        """
        SELECT
            id,
            deployment_id,
            external_user_id,
            companion_id,
            started_at,
            share_id,
            share_token_hash
        FROM conversations
        WHERE external_user_id = $1
        ORDER BY started_at DESC
        LIMIT 1
        """,
        session_id
    )
    return dict(row) if row else None


async def get_conversation_by_id(
    conn: asyncpg.Connection, 
    conversation_id: UUID
) -> Optional[Dict[str, Any]]:
    """
    Get conversation by ID.
    
    Args:
        conn: Database connection
        conversation_id: ID of the conversation
        
    Returns:
        Conversation dictionary or None if not found
    """
    row = await conn.fetchrow(
        """
        SELECT
            id,
            deployment_id,
            external_user_id,
            companion_id,
            started_at,
            share_id,
            share_token_hash
        FROM conversations
        WHERE id = $1
        """,
        conversation_id
    )
    return dict(row) if row else None


async def add_messages_batch(
    conn: asyncpg.Connection, 
    messages: List[Dict[str, Any]]
) -> None:
    """
    Batch insert messages for performance optimization.
    
    Args:
        conn: Database connection
        messages: List of message dictionaries with id, conversation_id, role, content
    """
    if not messages:
        return
    
    values = [
        (
            msg['id'],
            msg['conversation_id'],
            msg['role'],
            msg['content'],
            msg.get('input_modality'),
        )
        for msg in messages
    ]
    await conn.executemany(
        """
        INSERT INTO messages (id, conversation_id, role, content, input_modality)
        VALUES ($1, $2, $3, $4, $5)
        """,
        values
    )


async def get_latest_conversation_for_companion(
    conn: asyncpg.Connection,
    companion_id: UUID,
    owner_id: UUID,
    *,
    external_user_id: Optional[str] = None,
    external_user_prefix: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Fetch the latest conversation for a companion scoped to the owner and optional builder id."""

    filters = ["c.companion_id = $1", "comp.owner_id = $2"]
    params: List[Any] = [companion_id, owner_id]

    if external_user_id and external_user_prefix:
        params.extend([external_user_id, f"{external_user_prefix}%"])
        filters.append(
            f"(c.external_user_id = ${len(params) - 1} OR c.external_user_id ILIKE ${len(params)})"
        )
    elif external_user_id:
        params.append(external_user_id)
        filters.append(f"c.external_user_id = ${len(params)}")
    elif external_user_prefix:
        params.append(f"{external_user_prefix}%")
        filters.append(f"c.external_user_id ILIKE ${len(params)}")

    query = f"""
        SELECT
            c.id,
            c.deployment_id,
            c.external_user_id,
            c.companion_id,
            c.started_at,
            c.share_id,
            c.share_token_hash,
            c.message_count
        FROM conversations c
        JOIN companions comp ON comp.id = c.companion_id
        WHERE {' AND '.join(filters)}
        ORDER BY c.started_at DESC
        LIMIT 1
    """

    row = await conn.fetchrow(query, *params)
    return dict(row) if row else None


async def delete_conversation(
    conn: asyncpg.Connection, 
    conversation_id: UUID
) -> bool:
    """
    Delete conversation and all its messages.
    
    Args:
        conn: Database connection
        conversation_id: ID of the conversation to delete
        
    Returns:
        True if conversation was deleted, False if not found
    """
    result = await conn.execute(
        "DELETE FROM conversations WHERE id = $1",
        conversation_id
    )
    # Extract number of deleted rows from result string like "DELETE 1"
    deleted_count = int(result.split()[-1])
    if deleted_count > 0:
        logger.info(f"Deleted conversation {conversation_id}")
        return True
    return False


async def get_user_analytics_summary(
    conn: asyncpg.Connection,
    *,
    companion_id: UUID,
    external_user_id: str,
) -> Dict[str, int]:
    """Return session and message aggregates for a given user within a companion."""

    row = await conn.fetchrow(
        """
        SELECT COUNT(*) AS session_count,
               COALESCE(SUM(c.message_count), 0) AS total_message_count
        FROM conversations c
        WHERE c.companion_id = $1
          AND c.external_user_id = $2
        """,
        companion_id,
        external_user_id,
    )

    if not row:
        return {"session_count": 0, "total_message_count": 0}

    return {
        "session_count": int(row["session_count"] or 0),
        "total_message_count": int(row["total_message_count"] or 0),
    }


    
