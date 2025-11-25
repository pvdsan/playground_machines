import logging
import os
from typing import List
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, status

from ..auth import get_current_user
from ..db import get_db
from ..models.user import User
from ..models.companion import (
    CompanionSummary, CompanionDetail, CompanionCreate, CompanionUpdate, CompanionConfig,
    CompanionVersionSummary, Voice
)
from ..repositories.companion import CompanionRepository
from ..repositories.voice import VoiceRepository

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["api"])

# ──────────────────────────────────────────────────────────────────────────────
# User endpoints
# ──────────────────────────────────────────────────────────────────────────────

@router.get("/me")
async def get_current_user_profile(user: User = Depends(get_current_user)):
    """Get current authenticated user's profile"""
    return {
        "id": str(user.id),
        "clerk_user_id": user.clerk_user_id,
        "email": user.email,
        "username": user.username,
        "display_name": user.display_name,
        "avatar_url": user.avatar_url,
        "auth_provider": user.auth_provider,
        "created_at": user.created_at.isoformat(),
        "updated_at": user.updated_at.isoformat(),
        "onboarding_completed": user.onboarding_completed,
        "onboarding_completed_at": user.onboarding_completed_at.isoformat() if user.onboarding_completed_at else None,
    }


@router.get("/auth/dev-token")
async def get_dev_token():
    """Return a development token when auth bypass is enabled.

    - Requires DISABLE_AUTH_FOR_TESTING=true in the server environment.
    - Intended for local notebooks and manual testing only.
    """
    if os.getenv("DISABLE_AUTH_FOR_TESTING") == "true":
        return {"token": "mock-dev-token"}
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")

@router.post("/me/complete-onboarding")
async def complete_onboarding(
    user: User = Depends(get_current_user),
    conn: asyncpg.Connection = Depends(get_db)
):
    """Mark onboarding as completed for the current user"""
    try:
        await conn.execute("""
            UPDATE users 
            SET onboarding_completed = true, 
                onboarding_completed_at = NOW(),
                updated_at = NOW()
            WHERE id = $1
        """, user.id)
        
        return {"message": "Onboarding completed successfully"}
    except Exception as e:
        logger.error(f"Failed to complete onboarding for user {user.id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to complete onboarding"
        )


# ──────────────────────────────────────────────────────────────────────────────
# Companion endpoints
# ──────────────────────────────────────────────────────────────────────────────

@router.get("/companions", response_model=List[CompanionSummary])
async def get_companions(
    user: User = Depends(get_current_user),
    conn: asyncpg.Connection = Depends(get_db)
):
    """Get all companions belonging to the current user"""
    try:
        companions = await CompanionRepository.get_companions_by_user(conn, user.id)
        return companions
    except Exception as e:
        logger.error(f"Failed to fetch companions for user {user.id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch companions"
        )

@router.get("/companions/{companion_id}", response_model=CompanionConfig)
async def get_companion(
    companion_id: UUID,
    user: User = Depends(get_current_user),
    conn: asyncpg.Connection = Depends(get_db)
):
    """Get companion configuration by ID"""
    try:
        companion = await CompanionRepository.get_companion_by_id(conn, companion_id, user.id)
        if not companion:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Companion not found"
            )
        # Workaround: some older rows store the entire config JSON string in full_system_prompt.
        # Ensure we return clean text for full_system_prompt.
        cfg = companion.config
        try:
            fsp = cfg.system_prompt.full_system_prompt or ""
            if isinstance(fsp, str) and fsp.strip().startswith("{"):
                import json as _json
                parsed = _json.loads(fsp)
                if isinstance(parsed, dict):
                    inner = parsed.get("system_prompt") or {}
                    inner_fsp = inner.get("full_system_prompt")
                    if isinstance(inner_fsp, str) and inner_fsp:
                        cfg.system_prompt.full_system_prompt = inner_fsp
        except Exception:
            # If anything goes wrong, fall back to existing value
            pass
        return cfg
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to fetch companion {companion_id} for user {user.id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch companion"
        )


@router.get("/companions/{companion_id}/versions", response_model=List[CompanionVersionSummary])
async def get_companion_versions(
    companion_id: UUID,
    user: User = Depends(get_current_user),
    conn: asyncpg.Connection = Depends(get_db)
):
    """List available versions for a companion owned by the current user."""
    try:
        versions = await CompanionRepository.list_companion_versions(conn, companion_id, user.id)
        if versions is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Companion not found"
            )
        return versions
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to fetch companion versions for {companion_id} and user {user.id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch companion versions"
        )


@router.get("/companions/{companion_id}/versions/{version_id}", response_model=CompanionConfig)
async def get_companion_version_config(
    companion_id: UUID,
    version_id: UUID,
    user: User = Depends(get_current_user),
    conn: asyncpg.Connection = Depends(get_db)
):
    """Retrieve a sanitized configuration snapshot for a specific version."""
    try:
        config = await CompanionRepository.get_companion_version_config(conn, companion_id, version_id, user.id)
        if not config:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Companion version not found"
            )
        return config
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Failed to fetch companion version {version_id} for companion {companion_id} and user {user.id}: {e}"
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch companion version"
        )

@router.post("/companions", response_model=CompanionConfig)
async def create_companion(
    companion_data: CompanionCreate,
    user: User = Depends(get_current_user),
    conn: asyncpg.Connection = Depends(get_db)
):
    """Create a new companion"""
    try:
        companion = await CompanionRepository.create_companion(conn, user.id, companion_data)
        return companion.config
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to create companion for user {user.id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create companion"
        )

@router.put("/companions/{companion_id}", response_model=CompanionConfig)
async def update_companion(
    companion_id: UUID,
    updates: CompanionUpdate,
    user: User = Depends(get_current_user),
    conn: asyncpg.Connection = Depends(get_db)
):
    """Update companion configuration (creates new version)"""
    try:
        companion = await CompanionRepository.update_companion(conn, companion_id, user.id, updates)
        if not companion:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Companion not found"
            )
        return companion.config
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to update companion {companion_id} for user {user.id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update companion"
        )

@router.patch("/companions/{companion_id}/config", response_model=CompanionConfig)
async def update_companion_config(
    companion_id: UUID,
    config: CompanionConfig,
    user: User = Depends(get_current_user),
    conn: asyncpg.Connection = Depends(get_db)
):
    """Update companion configuration without creating a new deployment (for testing/development)"""
    try:
        # Get existing companion to verify ownership
        companion = await CompanionRepository.get_companion_by_id(conn, companion_id, user.id)
        if not companion:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Companion not found"
            )
        
        # Create new version with the updated config
        updates = CompanionUpdate(config=config)
        updated_companion = await CompanionRepository.update_companion(conn, companion_id, user.id, updates)
        
        return updated_companion.config
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to update companion config {companion_id} for user {user.id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update companion configuration"
        )

@router.delete("/companions/{companion_id}")
async def delete_companion(
    companion_id: UUID,
    user: User = Depends(get_current_user),
    conn: asyncpg.Connection = Depends(get_db)
):
    """Delete companion"""
    try:
        deleted = await CompanionRepository.delete_companion(conn, companion_id, user.id)
        if not deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Companion not found"
            )
        return {"message": "Companion deleted successfully"}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to delete companion {companion_id} for user {user.id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete companion"
        )

@router.post("/users/me/default-companion", response_model=CompanionConfig)
async def create_default_companion(
    user: User = Depends(get_current_user),
    conn: asyncpg.Connection = Depends(get_db)
):
    """Create default companion for new users"""
    try:
        # Check if user already has companions
        existing_companions = await CompanionRepository.get_companions_by_user(conn, user.id)
        if existing_companions:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="User already has companions"
            )
        
        # Create default companion with sensible defaults
        default_companion_data = CompanionCreate(
            name="My AI Companion",
            description="A friendly AI companion ready to chat",
            config=CompanionConfig(
                system_prompt={
                    "identity": "You are a helpful and friendly AI companion",
                    "personality": "Warm, empathetic, and supportive",
                    "style": "Conversational and approachable",
                    "backstory": "You're designed to be a thoughtful companion for meaningful conversations",
                    "additional_instructions": "Be encouraging and help users explore their thoughts and ideas",
                    "self_image": "A caring companion who genuinely enjoys helping people",
                    "full_system_prompt": "You are a helpful and friendly AI companion. You are warm, empathetic, and supportive. Respond in a conversational and approachable way. You're designed to be a thoughtful companion for meaningful conversations. Be encouraging and help users explore their thoughts and ideas. You see yourself as a caring companion who genuinely enjoys helping people."
                },
                voice={
                    "popular_options": ["OpenAI - speech-to-speech"],
                    "voice": ["alloy"],
                    "temperature": 0.25
                },
                memory={
                    "enabled": False,
                    "core_memories": [],
                    "memory_evaluation_prompt": "",
                    "recency": 0.995,
                    "top_k": 50,
                    "min_saliency": 0.2
                }
            )
        )
        
        companion = await CompanionRepository.create_companion(conn, user.id, default_companion_data)
        return companion.config
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to create default companion for user {user.id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create default companion"
        )

# ──────────────────────────────────────────────────────────────────────────────
# Minimal name-only endpoint (get/update current user's companion name)
# ──────────────────────────────────────────────────────────────────────────────

from pydantic import BaseModel  # local import to avoid touching top imports


class NamePayload(BaseModel):
    name: str


@router.get("/companion-name")
async def get_companion_name(
    user: User = Depends(get_current_user),
    conn: asyncpg.Connection = Depends(get_db)
):
    """Return the name and id of the user's primary companion.

    If the user has none, create a default and return it.
    """
    try:
        companions = await CompanionRepository.get_companions_by_user(conn, user.id)
        if companions:
            primary = companions[0]
            return {"id": str(primary.id), "name": primary.name}

        created = await CompanionRepository.create_companion(
            conn,
            user.id,
            CompanionCreate(name="My AI Companion", description="", config=CompanionConfig())
        )
        return {"id": str(created.id), "name": created.name}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get companion name for user {user.id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get companion name"
        )


@router.put("/companion-name")
async def set_companion_name(
    payload: NamePayload,
    user: User = Depends(get_current_user),
    conn: asyncpg.Connection = Depends(get_db)
):
    """Set the name of the user's primary companion.

    - Picks the most recently updated companion if multiple exist
    - Creates one if none exists, then sets its name
    Returns { id, name } for immediate UI usage.
    """
    try:
        companions = await CompanionRepository.get_companions_by_user(conn, user.id)
        if companions:
            target_id = companions[0].id
        else:
            created = await CompanionRepository.create_companion(
                conn,
                user.id,
                CompanionCreate(name="My AI Companion", description="", config=CompanionConfig())
            )
            target_id = created.id

        updated = await CompanionRepository.update_companion(
            conn,
            target_id,
            user.id,
            updates=CompanionUpdate(name=payload.name)
        )
        if not updated:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Companion not found")

        return {"id": str(updated.id), "name": payload.name}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to set companion name for user {user.id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to set companion name"
        )

# ──────────────────────────────────────────────────────────────────────────────
# Voice endpoints
# ──────────────────────────────────────────────────────────────────────────────

@router.get("/voices", response_model=List[Voice])
async def get_voices(
    provider: str = None,
    user: User = Depends(get_current_user),
    conn: asyncpg.Connection = Depends(get_db)
):
    """Get available voices, optionally filtered by provider"""
    try:
        if provider:
            voices = await VoiceRepository.get_voices_by_provider(conn, provider)
        else:
            voices = await VoiceRepository.get_all_voices(conn)
        return voices
    except Exception as e:
        logger.error(f"Failed to fetch voices: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch voices"
        )

@router.get("/voices/{voice_id}", response_model=Voice)
async def get_voice(
    voice_id: UUID,
    user: User = Depends(get_current_user),
    conn: asyncpg.Connection = Depends(get_db)
):
    """Get voice by ID"""
    try:
        voice = await VoiceRepository.get_voice_by_id(conn, voice_id)
        if not voice:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Voice not found"
            )
        return voice
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to fetch voice {voice_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch voice"
        )
