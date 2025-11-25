import json
from datetime import datetime
from typing import Optional, List, Dict, Any, Union
from uuid import UUID

from pydantic import BaseModel, Field

# Voice-related models
class VoiceBase(BaseModel):
    name: str = Field(..., max_length=100)
    provider: str = Field(..., max_length=50)
    provider_key: str = Field(..., max_length=255)

class Voice(VoiceBase):
    id: UUID
    created_at: datetime

    class Config:
        from_attributes = True

# System Prompt structure matching web client expectations
class SystemPrompt(BaseModel):
    full_system_prompt: str = Field(default="", description="Complete system prompt")
    identity: str = Field(default="", description="Character identity")
    personality: str = Field(default="", description="Character personality")
    style: str = Field(default="", description="Communication style")
    backstory: str = Field(default="", description="Character backstory")
    additional_instructions: str = Field(default="", description="Additional instructions")
    self_image: str = Field(default="", description="Character self-image")

# Memory configuration
class MemoryConfig(BaseModel):
    enabled: bool = Field(default=False)
    core_memories: List[str] = Field(default_factory=list)
    memory_evaluation_prompt: str = Field(default="")
    recency: float = Field(default=0.995, ge=0.0, le=1.0)
    top_k: int = Field(default=50, ge=1, le=1000)
    min_saliency: float = Field(default=0.2, ge=0.0, le=1.0)

# Voice configuration matching web client expectations
class VoiceConfig(BaseModel):
    popular_options: List[str] = Field(default_factory=lambda: [
        "sonnet-4.5 - Anthropic (LLM) - Elevenlabs (STT - TTS)",
        "sonnet-4 - Anthropic (LLM) - Elevenlabs (STT - TTS)",
        "OpenAI - speech-to-speech (Mini)",
        "OpenAI - speech-to-speech",
        "gpt4o - OpenAI (LLM) - Elevenlabs (STT - TTS)",
        "sonnet-3.7 - Anthropic (LLM) - Elevenlabs (STT - TTS)",
        "gpt4o - OpenAI (LLM) - Cartesia (STT - TTS)",
        "sonnet-3.7 - Anthropic (LLM) - Cartesia (STT - TTS)",
        "sonnet-4.5 - Anthropic (LLM) - Cartesia (STT - TTS)",
        "sonnet-4 - Anthropic (LLM) - Cartesia (STT - TTS)",
    ])
    build_your_own: Dict[str, List[str]] = Field(default_factory=lambda: {
        "STT": ["OpenAI", "ElevenLabs", "Ultravox", "Cartesia"],
        "TTS": ["OpenAI", "ElevenLabs", "Ultravox", "Cartesia"],
        "LLM": [
            "openai-gpt4o",
            "openai-gpt4o-mini",
            "claude-sonnet-3.7",
            "claude-sonnet-4",
            "claude-sonnet-4.5",
            "o3",
            "gemini-2.5-flash",
            "gemini",
        ]
    })
    voice: List[str] = Field(default_factory=lambda: ["Alloy", "Ash", "Ballad", "Coral"])
    temperature: float = Field(default=0.25, ge=0.0, le=2.0)

# Complete companion configuration
class CompanionConfig(BaseModel):
    system_prompt: SystemPrompt = Field(default_factory=SystemPrompt)
    memory: MemoryConfig = Field(default_factory=MemoryConfig)
    voice: VoiceConfig = Field(default_factory=VoiceConfig)

# Companion base models
class CompanionBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    description: Optional[str] = Field(None, max_length=500)

class CompanionCreate(CompanionBase):
    config: Optional[CompanionConfig] = Field(default_factory=CompanionConfig)

class CompanionUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    description: Optional[str] = Field(None, max_length=500)
    config: Optional[CompanionConfig] = None

# Database models
class Companion(CompanionBase):
    id: UUID
    owner_id: UUID
    created_at: datetime

    class Config:
        from_attributes = True

class CompanionVersion(BaseModel):
    id: UUID
    companion_id: UUID
    version_number: int
    system_prompt: str
    voice_id: Optional[UUID]
    memory_enabled: bool
    status: str  # DRAFT | DEPLOYED | ARCHIVED
    created_at: datetime

    class Config:
        from_attributes = True

class CompanionVersionSummary(BaseModel):
    id: UUID
    version_number: int
    created_at: datetime
    config: CompanionConfig

    class Config:
        from_attributes = True

# Response models for API
class CompanionSummary(BaseModel):
    """Simplified companion info for lists"""
    id: UUID
    name: str
    last_updated: str  # Formatted relative time like "2 days ago"

class CompanionDetail(Companion):
    """Companion with full configuration"""
    config: CompanionConfig
    current_version: Optional[CompanionVersion] = None


def parse_companion_config_payload(
    payload: Union[str, Dict[str, Any], None]
) -> CompanionConfig:
    """Parse stored companion configuration JSON into a CompanionConfig model.

    Handles legacy records where the JSON is double-encoded or includes out-of-range
    values for fields like `min_saliency`.
    """

    config = CompanionConfig()

    if payload is None:
        return config

    try:
        parsed: Union[Dict[str, Any], str, None]

        if isinstance(payload, dict):
            parsed = payload
        elif isinstance(payload, str):
            parsed = json.loads(payload)
        else:
            parsed = None

        if isinstance(parsed, str):
            try:
                parsed = json.loads(parsed)
            except Exception:
                parsed = {"system_prompt": {"full_system_prompt": payload}}

        if isinstance(parsed, dict):
            try:
                memory_section = parsed.get('memory') or {}
                min_saliency = memory_section.get('min_saliency')
                if isinstance(min_saliency, (int, float)):
                    if 1 < min_saliency <= 10:
                        memory_section['min_saliency'] = float(min_saliency) / 10.0
                    elif min_saliency > 10:
                        memory_section['min_saliency'] = 0.2
                    parsed['memory'] = memory_section
            except Exception:
                # Best effort sanitization; fall back to raw values on failure
                pass

            try:
                config = CompanionConfig(**parsed)
            except Exception:
                # If validation fails, fall back to treating the payload as plain text
                if isinstance(payload, str):
                    config.system_prompt.full_system_prompt = payload
        elif isinstance(payload, str):
            config.system_prompt.full_system_prompt = payload
    except (json.JSONDecodeError, ValueError, TypeError):
        if isinstance(payload, str):
            config.system_prompt.full_system_prompt = payload

    return config
