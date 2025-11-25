# server/app/routers/sessions.py
from __future__ import annotations

import os
import uuid
import secrets
import logging
from dataclasses import dataclass
from typing import Dict, Optional, Literal
from enum import Enum
from uuid import UUID

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect, status, Depends
from pydantic import BaseModel, Field
from dotenv import load_dotenv

from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineTask
from pipecat.processors.aggregators.openai_llm_context import OpenAILLMContext
from pipecat.adapters.schemas.tools_schema import ToolsSchema

# STT Services
from pipecat.services.openai.stt import OpenAISTTService

# VAD Services
from pipecat.audio.vad.silero import SileroVADAnalyzer

# Try to import optional STT services
try:
    from pipecat.services.cartesia.stt import CartesiaSTTService
    CARTESIA_STT_AVAILABLE = True
except ImportError:
    CARTESIA_STT_AVAILABLE = False

try:
    from pipecat.services.ultravox.stt import UltravoxSTTService
    ULTRAVOX_STT_AVAILABLE = True
except ImportError:
    ULTRAVOX_STT_AVAILABLE = False

try:
    from pipecat.services.deepgram.stt import DeepgramSTTService
    DEEPGRAM_STT_AVAILABLE = True
except ImportError:
    DEEPGRAM_STT_AVAILABLE = False

# LLM Services  
from pipecat.services.openai.llm import OpenAILLMService

# TTS Services
from pipecat.services.openai.tts import OpenAITTSService
from pipecat.services.elevenlabs.tts import ElevenLabsTTSService  
from pipecat.services.cartesia.tts import CartesiaTTSService

# OpenAI Realtime (existing)
from pipecat.services.openai_realtime_beta.openai import (
    OpenAIRealtimeBetaLLMService,
)
from pipecat.services.openai_realtime_beta.events import SessionProperties, TurnDetection, SemanticTurnDetection, InputAudioTranscription
from pipecat.transports.network.fastapi_websocket import (
    FastAPIWebsocketTransport,
    FastAPIWebsocketParams,
)
from pipecat.frames.frames import AudioRawFrame, Frame, StartFrame, EndFrame, InputAudioRawFrame, TranscriptionMessage
from pipecat.serializers.base_serializer import FrameSerializer, FrameSerializerType
from pipecat.processors.transcript_processor import TranscriptProcessor


# Import database functions for message persistence
from ..db import (
    persist_message,
    get_conversation_id,
    create_conversation_for_session,
    cleanup_session_conversation,
    get_db_connection,
    register_session_conversation,
)
from ..repositories.conversation import create_conversation_for_companion, create_conversation_for_companion_version
from ..repositories.companion import CompanionRepository


MAX_LLM_COMPLETION_TOKENS = 180
DEFAULT_OPENAI_REALTIME_MODEL = "gpt-4o-realtime-preview-2025-06-03"
from ..services.context_assembly import build_effective_system_prompt, build_transient_memory_block
from ..models.companion import CompanionConfig
from ..auth import get_current_user
from ..models.user import User

load_dotenv()

# Set up logging
logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO)

router = APIRouter(prefix="/sessions", tags=["sessions"])

# Voice mappings API endpoint
@router.get("/voice-mappings")
async def get_voice_mappings():
    """Get available voice mappings for all providers"""
    return {
        "openai": OPENAI_VOICES,
        "elevenlabs": [{"name": name, "id": voice_id} for name, voice_id in ELEVENLABS_VOICES.items()],
        "cartesia": [{"name": name, "id": voice_id} for name, voice_id in CARTESIA_VOICES.items()]
    }

# ──────────────────────────────────────────────────────────────────────────────
# Custom serializer for raw PCM audio
# ──────────────────────────────────────────────────────────────────────────────
class RawAudioSerializer(FrameSerializer):
    """Serializer that handles raw PCM audio and supports input gating.

    When input gating is enabled (drop_input=True), incoming client audio is
    ignored to avoid overlapping user/assistant turns that cause
    'conversation_already_has_active_response' errors with realtime models.
    """

    def __init__(self, sample_rate: int = 24000, on_audio_activity: Optional[callable] = None):
        super().__init__()
        self._sample_rate = sample_rate
        self._drop_input = False
        self._on_audio_activity = on_audio_activity
        self._buffer = bytearray()
        # Keep up to ~2 seconds of audio for barge-in buffering
        self._buffer_max_bytes = int(sample_rate * 2 * 2)  # 2s * 2 bytes per sample

    @property
    def type(self) -> FrameSerializerType:
        return FrameSerializerType.BINARY

    def set_drop_input(self, drop: bool) -> None:
        self._drop_input = drop

    def is_dropping(self) -> bool:
        return self._drop_input

    def drain_buffer(self) -> bytes:
        data = bytes(self._buffer)
        self._buffer.clear()
        return data

    async def serialize(self, frame: Frame) -> bytes | None:
        if isinstance(frame, AudioRawFrame):
            return frame.audio
        return None

    async def deserialize(self, data: bytes) -> Frame | None:
        try:
            # Track audio activity as soon as bytes arrive
            if self._on_audio_activity is not None:
                try:
                    self._on_audio_activity(len(data))
                except Exception:
                    pass

            if self._drop_input:
                # During assistant speech, buffer a small window for barge-in recovery
                if len(self._buffer) < self._buffer_max_bytes:
                    space = self._buffer_max_bytes - len(self._buffer)
                    self._buffer += data[:space]
                logger.debug(f"[SERIALIZER] Dropping {len(data)} bytes (assistant speaking), buffered={len(self._buffer)}")
                return None

            return InputAudioRawFrame(audio=data, sample_rate=self._sample_rate, num_channels=1)
        except Exception as e:
            logger.error(f"[SERIALIZER] Error deserializing audio: {e}")
            return None

# ──────────────────────────────────────────────────────────────────────────────
# Voice mappings for different services
# ──────────────────────────────────────────────────────────────────────────────

OPENAI_VOICES = ["alloy", "ash", "ballad", "coral", "echo", "sage", "shimmer", "verse"]

# ElevenLabs voices with their actual voice IDs
ELEVENLABS_VOICES = {
    "Sarah": "EXAVITQu4vr4xnSDxMaL",
    "George": "JBFqnCBsd6RMkjVDRZzb",
    "Callum": "N2lVS1w4EtoT3dr4eOWO",
    "Charlotte": "XB0fDUnXU5powFXDhCwa",
    "Matilda": "XrExE9yKIg1WjnnlVkGX",
    "Will": "bIHbv24MWmeRgasZH58o"
}

# Cartesia voices with their actual voice IDs
CARTESIA_VOICES = {
    "Sophie": "bf0a246a-8642-498a-9950-80c35e9276b5",
    "Savannah": "78ab82d5-25be-4f7d-82b3-7ad64e5b85b2",
    "Brooke": "6f84f4b8-58a2-430c-8c79-688dad597532",
    "Griffin": "c99d36f3-5ffd-4253-803a-535c1bc9c306",
    "Zia": "32b3f3c5-7171-46aa-abe7-b598964aa793",
    "Carson": "4df027cb-2920-4a1f-8c34-f21529d5c3fe",
    "Wise Lady": "c8605446-247c-4d4b-bf81-00fb84e3c7e0",
    "Ethan": "00967b2f-88a6-4a31-8153-110a92134b9f"
}

def get_voice_id(provider: str, voice_name: str) -> str:
    """Map voice name to provider-specific voice ID"""
    voice_mappings = {
        "elevenlabs": (ELEVENLABS_VOICES, "EXAVITQu4vr4xnSDxMaL"),  # Default to Sarah
        "cartesia": (CARTESIA_VOICES, "bf0a246a-8642-498a-9950-80c35e9276b5"),  # Default to Sophie
        "openai": (None, "alloy")  # OpenAI uses voice names directly
    }
    
    if provider not in voice_mappings:
        return "alloy"
    
    mapping, default = voice_mappings[provider]
    
    if provider == "openai":
        return voice_name if voice_name in OPENAI_VOICES else default
    else:
        return mapping.get(voice_name, default)

def normalize_voice_config(voice_config: VoiceConfig) -> VoiceConfig:
    """Normalize and validate voice configuration"""
    # Ensure we have a voice_name
    if not voice_config.voice_name:
        voice_config.voice_name = voice_config.openai_voice or "alloy"

    # For legacy compatibility, set openai_voice if missing
    if voice_config.pipeline_type == PipelineType.OPENAI_REALTIME and not voice_config.openai_voice:
        voice_config.openai_voice = voice_config.voice_name

    if voice_config.pipeline_type == PipelineType.OPENAI_REALTIME and not voice_config.realtime_model:
        voice_config.realtime_model = DEFAULT_OPENAI_REALTIME_MODEL

    return voice_config

# ──────────────────────────────────────────────────────────────────────────────
# Enums for Pipeline Configuration
# ──────────────────────────────────────────────────────────────────────────────

class PipelineType(str, Enum):
    OPENAI_REALTIME = "openai-realtime"
    STT_LLM_TTS = "stt-llm-tts"

class STTProvider(str, Enum):
    OPENAI = "openai"
    ULTRAVOX = "ultravox"
    CARTESIA = "cartesia"
    DEEPGRAM = "deepgram"

class LLMProvider(str, Enum):
    OPENAI_GPT4O = "openai-gpt4o"
    OPENAI_GPT4O_MINI = "openai-gpt4o-mini"
    CLAUDE_SONNET_37 = "claude-sonnet-3.7"
    CLAUDE_SONNET_35 = "claude-sonnet-3.5"  # Deprecated alias
    CLAUDE_SONNET_4 = "claude-sonnet-4"
    CLAUDE_SONNET_45 = "claude-sonnet-4.5"
    GEMINI = "gemini"
    GEMINI_25_FLASH = "gemini-2.5-flash"
    LOCAL_VLLM_QWEN = "local-vllm-qwen"
    MOONSHOT_KIMI_K2 = "moonshot-kimi-k2"

class TTSProvider(str, Enum):
    OPENAI = "openai"
    ELEVENLABS = "elevenlabs"
    CARTESIA = "cartesia"



# ──────────────────────────────────────────────────────────────────────────────
# Advanced Processors
# ──────────────────────────────────────────────────────────────────────────────

# ──────────────────────────────────────────────────────────────────────────────
# Pydantic models
# ──────────────────────────────────────────────────────────────────────────────

class VoiceConfig(BaseModel):
    pipeline_type: PipelineType = PipelineType.OPENAI_REALTIME
    # Voice name (client sends this)
    voice_name: Optional[str] = "alloy"
    # For OpenAI Realtime (legacy support)
    openai_voice: Optional[str] = None
    realtime_model: Optional[str] = Field(default=None, alias="realtimeModel")
    # For STT->LLM->TTS pipeline
    stt_provider: Optional[STTProvider] = None
    llm_provider: Optional[LLMProvider] = None
    tts_provider: Optional[TTSProvider] = None
    tts_voice_id: Optional[str] = None  # Server maps voice_name to this
    temperature: float = 0.7

class SessionCreate(BaseModel):
    system_prompt: str = Field(..., alias="systemPrompt", description="LLM instructions / persona seed")
    # Required companion context for proper conversation tracking
    companion_id: str = Field(..., alias="companionId", description="ID of the companion being tested")
    # Optional conversation ID to connect to existing conversation
    conversation_id: Optional[str] = Field(None, alias="conversationId", description="Optional ID of existing conversation to connect to")
    # Legacy field for backward compatibility
    voice: Optional[str] = Field(None, description="OpenAI voice id (legacy)")
    # New voice configuration
    voice_config: Optional[VoiceConfig] = Field(None, alias="voiceConfig")
    # Optional client-provided stable external user id (for builder sessions)
    client_external_user_id: Optional[str] = Field(None, alias="clientExternalUserId")

class SessionCreated(BaseModel):
    id: str
    ws_url: str

def _make_ws_url(session_id: str) -> str:
    scheme = "wss" if os.getenv("ENV") == "prod" else "ws"
    host = os.getenv("PUBLIC_HOST", "localhost:8100")
    return f"{scheme}://{host}/sessions/ws/{session_id}"

async def get_or_create_companion_version_for_prompt(companion_id: str, system_prompt: str, *, effective_system_prompt: str | None = None) -> Optional[UUID]:
    """
    Get existing companion version or create new one if system prompt changed.
    Only creates new version if the system prompt is actually different.
    
    Args:
        companion_id: ID of the companion
        system_prompt: The system prompt being used in this session
        
    Returns:
        UUID of companion version (existing or newly created)
    """
    try:
        async with get_db_connection() as conn:
            # Get the companion's owner_id first  
            owner_row = await conn.fetchrow(
                "SELECT owner_id FROM companions WHERE id = $1",
                UUID(companion_id)
            )
            if not owner_row:
                logger.error(f"Companion {companion_id} not found")
                return None
            
            # Get current companion config using proper authorization
            companion = await CompanionRepository.get_companion_by_id(conn, UUID(companion_id), owner_row['owner_id'])
            if not companion:
                logger.error(f"Companion {companion_id} not found or access denied")
                return None
            
            # Check if the system prompt has changed from the latest version
            current_prompt = companion.config.system_prompt.full_system_prompt
            
            # Normalize whitespace for comparison
            normalized_current = current_prompt.strip() if current_prompt else ""
            normalized_new = system_prompt.strip()
            
            logger.info(f"[DEBUG] Comparing system prompts for companion {companion_id}")
            logger.info(f"[DEBUG] Current version: {companion.current_version.version_number if companion.current_version else 'None'}")
            logger.info(f"[DEBUG] Current prompt length: {len(normalized_current)}, New prompt length: {len(normalized_new)}")
            logger.info(f"[DEBUG] Prompts equal: {normalized_current == normalized_new}")
            
            if normalized_current == normalized_new:
                # System prompt hasn't changed, use existing version
                if companion.current_version:
                    logger.info(f"[DEBUG] System prompt unchanged for companion {companion_id}, using existing version {companion.current_version.id}")
                    return companion.current_version.id
                else:
                    logger.warning(f"[DEBUG] No existing version found for companion {companion_id}, creating new one")
            else:
                logger.info(f"[DEBUG] System prompt changed for companion {companion_id}, creating new version")
                logger.info(f"[DEBUG] Old prompt: {normalized_current[:100]}...")
                logger.info(f"[DEBUG] New prompt: {normalized_new[:100]}...")
            
            # Create new config with updated system prompt
            new_config = companion.config
            new_config.system_prompt.full_system_prompt = system_prompt
            
            # Create new version with 'SESSION' status to indicate it's from a testing session
            version_id = await CompanionRepository.create_companion_version_from_config(
                conn, UUID(companion_id), new_config, status='SESSION', effective_system_prompt=effective_system_prompt
            )
            
            logger.info(f"Created companion version {version_id} for session with system prompt: {system_prompt[:100]}...")
            return version_id
            
    except Exception as e:
        logger.error(f"Failed to get/create companion version for session {companion_id}: {e}")
        return None


async def get_or_create_deployment_for_companion(companion_id: str) -> Optional[UUID]:
    """
    Get active deployment for companion, or create a temporary one for testing.
    
    Args:
        companion_id: ID of the companion
        
    Returns:
        UUID of deployment (existing or newly created)
    """
    try:
        async with get_db_connection() as conn:
            # First try to get existing active deployment
            row = await conn.fetchrow(
                "SELECT id FROM deployments WHERE companion_id = $1 AND is_active = true ORDER BY created_at DESC LIMIT 1",
                UUID(companion_id)
            )
            
            if row:
                return row['id']
            
            # No deployment exists - create a temporary one for testing
            logger.info(f"No deployment found for companion {companion_id}, creating temporary deployment for testing")
            
            # Get latest companion version
            version_row = await conn.fetchrow(
                "SELECT id FROM companion_versions WHERE companion_id = $1 ORDER BY version_number DESC LIMIT 1",
                UUID(companion_id)
            )
            
            if not version_row:
                logger.error(f"No version found for companion {companion_id}")
                return None
            
            # Create temporary deployment
            deployment_id = uuid.uuid4()
            await conn.execute(
                """
                INSERT INTO deployments (id, companion_id, version_id, slug, is_active)
                VALUES ($1, $2, $3, $4, true)
                """,
                deployment_id,
                UUID(companion_id),
                version_row['id'],
                f"temp-{companion_id}"
            )
            
            logger.info(f"Created temporary deployment {deployment_id} for companion {companion_id}")
            return deployment_id
            
    except Exception as e:
        logger.error(f"Failed to get/create deployment for companion {companion_id}: {e}")
        return None

# ──────────────────────────────────────────────────────────────────────────────
# Pipeline Builder Functions
# ──────────────────────────────────────────────────────────────────────────────

def build_stt_service(provider: STTProvider):
    """Build STT service based on provider"""
    if provider == STTProvider.OPENAI:
        return OpenAISTTService(api_key=os.getenv("OPENAI_API_KEY"))
    elif provider == STTProvider.DEEPGRAM:
        if not DEEPGRAM_STT_AVAILABLE:
            logger.warning("Deepgram STT not available, falling back to OpenAI STT")
            return OpenAISTTService(api_key=os.getenv("OPENAI_API_KEY"))
        return DeepgramSTTService(api_key=os.getenv("DEEPGRAM_API_KEY"))
    elif provider == STTProvider.ULTRAVOX:
        if not ULTRAVOX_STT_AVAILABLE:
            logger.warning("Ultravox STT not available, falling back to OpenAI STT")
            return OpenAISTTService(api_key=os.getenv("OPENAI_API_KEY"))
        return UltravoxSTTService(api_key=os.getenv("ULTRAVOX_API_KEY"))
    elif provider == STTProvider.CARTESIA:
        if not CARTESIA_STT_AVAILABLE:
            logger.warning("Cartesia STT not available, falling back to OpenAI STT")
            return OpenAISTTService(api_key=os.getenv("OPENAI_API_KEY"))
        return CartesiaSTTService(api_key=os.getenv("CARTESIA_API_KEY"))
    else:
        raise ValueError(f"Unsupported STT provider: {provider}")

def build_llm_service(provider: LLMProvider, system_prompt: str, temperature: float):
    """Build LLM service based on provider"""
    if provider == LLMProvider.OPENAI_GPT4O:
        return OpenAILLMService(
            api_key=os.getenv("OPENAI_API_KEY"),
            model="gpt-4o",
            system_prompt=system_prompt,
            params=OpenAILLMService.InputParams(
                temperature=temperature,
                max_tokens=MAX_LLM_COMPLETION_TOKENS,
            )
        )
    elif provider == LLMProvider.OPENAI_GPT4O_MINI:
        return OpenAILLMService(
            api_key=os.getenv("OPENAI_API_KEY"),
            model="gpt-4o-mini",
            system_prompt=system_prompt,
            params=OpenAILLMService.InputParams(
                temperature=temperature,
                max_tokens=MAX_LLM_COMPLETION_TOKENS,
            )
        )
    elif provider in (
        LLMProvider.CLAUDE_SONNET_37,
        LLMProvider.CLAUDE_SONNET_35,
    ):
        return OpenAILLMService(
            api_key=os.getenv("OPENROUTER_API_KEY"),
            base_url="https://openrouter.ai/api/v1",
            model="anthropic/claude-3.7-sonnet",
            system_prompt=system_prompt,
            params=OpenAILLMService.InputParams(
                temperature=temperature,
                max_tokens=MAX_LLM_COMPLETION_TOKENS,
            )
        )
    elif provider == LLMProvider.CLAUDE_SONNET_4:
        return OpenAILLMService(
            api_key=os.getenv("OPENROUTER_API_KEY"),
            base_url="https://openrouter.ai/api/v1",
            model="anthropic/claude-sonnet-4",
            system_prompt=system_prompt,
            params=OpenAILLMService.InputParams(
                temperature=temperature,
                max_tokens=MAX_LLM_COMPLETION_TOKENS,
            )
        )
    elif provider == LLMProvider.CLAUDE_SONNET_45:
        return OpenAILLMService(
            api_key=os.getenv("OPENROUTER_API_KEY"),
            base_url="https://openrouter.ai/api/v1",
            model="anthropic/claude-sonnet-4.5",
            system_prompt=system_prompt,
            params=OpenAILLMService.InputParams(
                temperature=temperature,
                max_tokens=MAX_LLM_COMPLETION_TOKENS,
            )
        )
    elif provider == LLMProvider.MOONSHOT_KIMI_K2:
        # OpenRouter Moonshot Kimi K2 model – OpenRouter handles fallback routing.
        return OpenAILLMService(
            api_key=os.getenv("OPENROUTER_API_KEY"),
            base_url="https://openrouter.ai/api/v1",
            model="moonshotai/kimi-k2-0905",
            system_prompt=system_prompt,
            params=OpenAILLMService.InputParams(
                temperature=temperature,
                max_tokens=MAX_LLM_COMPLETION_TOKENS,
            )
        )
    elif provider in (LLMProvider.GEMINI, LLMProvider.GEMINI_25_FLASH):
        # Use OpenRouter for Gemini
        return OpenAILLMService(
            api_key=os.getenv("OPENROUTER_API_KEY"),
            base_url="https://openrouter.ai/api/v1",
            model="google/gemini-2.5-flash",
            system_prompt=system_prompt,
            params=OpenAILLMService.InputParams(
                temperature=temperature,
                max_tokens=MAX_LLM_COMPLETION_TOKENS,
            )
        )
    elif provider == LLMProvider.LOCAL_VLLM_QWEN:
        return OpenAILLMService(
            api_key=os.getenv("VLLM_API_KEY"),
            base_url=os.getenv("VLLM_URL"),
            model="Qwen/QwQ-32B-AWQ",
            system_prompt=system_prompt,
            params=OpenAILLMService.InputParams(
                temperature=temperature,
                max_tokens=MAX_LLM_COMPLETION_TOKENS,
            )
        )
    else:
        raise ValueError(f"Unsupported LLM provider: {provider}")

def build_tts_service(provider: TTSProvider, voice_id: Optional[str] = None):
    """Build TTS service based on provider"""
    if provider == TTSProvider.OPENAI:
        return OpenAITTSService(
            api_key=os.getenv("OPENAI_API_KEY"),
            voice=voice_id or "alloy"
        )
    elif provider == TTSProvider.ELEVENLABS:
        logger.info(f"[PIPELINE_BUILD] Building ElevenLabs TTS service with voice_id: {voice_id}")
        return ElevenLabsTTSService(
            api_key=os.getenv("ELEVEN_API_KEY"),
            voice_id=voice_id or "pNInz6obpgDQGcFmaJgB",
            model="eleven_flash_v2_5",
            params=ElevenLabsTTSService.InputParams(
                stability=0.7,
                similarity_boost=0.8,
                style=0.5,
                use_speaker_boost=True
            )
        )
    elif provider == TTSProvider.CARTESIA:
        return CartesiaTTSService(
            api_key=os.getenv("CARTESIA_API_KEY"),
            voice_id=voice_id or "c8605446-247c-4d4b-bf81-00fb84e3c7e0",  # Default Cartesia voice
            model="sonic-2"
        )
    else:
        raise ValueError(f"Unsupported TTS provider: {provider}")

def build_pipeline(transport: FastAPIWebsocketTransport, cfg: SessionCreate) -> Pipeline:
    """Build the appropriate pipeline based on configuration"""
    logger.info(f"[PIPELINE_BUILD] Building pipeline with system_prompt: '{cfg.system_prompt[:200]}...'")
    
    # Initialize voice config
    voice_config = _initialize_voice_config(cfg)
    logger.info(f"[PIPELINE_BUILD] Using voice config: {voice_config}")
    
    # Build appropriate pipeline
    if voice_config.pipeline_type == PipelineType.OPENAI_REALTIME:
        return _build_openai_realtime_pipeline(transport, cfg, voice_config)
    elif voice_config.pipeline_type == PipelineType.STT_LLM_TTS:
        return _build_stt_llm_tts_pipeline(transport, cfg, voice_config)
    else:
        raise ValueError(f"Unsupported pipeline type: {voice_config.pipeline_type}")

def _initialize_voice_config(cfg: SessionCreate) -> VoiceConfig:
    """Initialize and normalize voice configuration"""
    # Handle legacy voice parameter
    if not cfg.voice_config and cfg.voice:
        cfg.voice_config = VoiceConfig(
            pipeline_type=PipelineType.OPENAI_REALTIME,
            voice_name=cfg.voice,
            openai_voice=cfg.voice
        )
    elif not cfg.voice_config:
        cfg.voice_config = VoiceConfig(pipeline_type=PipelineType.OPENAI_REALTIME)
    
    return normalize_voice_config(cfg.voice_config)

def _build_openai_realtime_pipeline(transport: FastAPIWebsocketTransport, cfg: SessionCreate, voice_config: VoiceConfig) -> tuple:
    """Build OpenAI Realtime pipeline"""
    voice_name = voice_config.voice_name or "alloy"
    logger.info(f"[PIPELINE_BUILD] Creating OpenAI Realtime LLM with voice: {voice_name}")
    
    llm = OpenAIRealtimeBetaLLMService(
        api_key=os.getenv("OPENAI_API_KEY"),
        model=voice_config.realtime_model or DEFAULT_OPENAI_REALTIME_MODEL,
        session_properties=SessionProperties(
            instructions=cfg.system_prompt,
            voice=voice_name,
            modalities=["audio", "text"],
            temperature=voice_config.temperature,
            input_audio_format="pcm16",
            output_audio_format="pcm16",
            input_audio_transcription=InputAudioTranscription(),
            turn_detection=SemanticTurnDetection()
        ),
        start_audio_paused=False,
    )
    
    transcript = TranscriptProcessor()
    context = OpenAILLMContext([{"role": "user", "content": "Greet the user. Assume English first."}])
    context_aggregator = llm.create_context_aggregator(context)
    
    return Pipeline([
        transport.input(),
        context_aggregator.user(),
        llm,
        transcript.user(),
        transport.output(),
        transcript.assistant(),
        context_aggregator.assistant(),
    ]), transcript, context_aggregator, context

def _build_stt_llm_tts_pipeline(transport: FastAPIWebsocketTransport, cfg: SessionCreate, voice_config: VoiceConfig) -> tuple:
    """Build STT-LLM-TTS pipeline"""
    logger.info(f"[PIPELINE_BUILD] Creating STT-LLM-TTS pipeline")
    
    if not all([voice_config.stt_provider, voice_config.llm_provider, voice_config.tts_provider]):
        raise ValueError("STT, LLM, and TTS providers must be specified for stt-llm-tts pipeline")
    
    # Map voice name to provider-specific voice ID
    voice_name = voice_config.voice_name or "alloy"
    tts_provider_str = voice_config.tts_provider.value if voice_config.tts_provider else "openai"
    voice_id = get_voice_id(tts_provider_str, voice_name)
    
    logger.info(f"[PIPELINE_BUILD] Voice mapping: '{voice_name}' -> '{voice_id}' for provider '{tts_provider_str}'")
    
    # Build services
    stt = build_stt_service(voice_config.stt_provider)
    llm = build_llm_service(voice_config.llm_provider, cfg.system_prompt, voice_config.temperature)
    tts = build_tts_service(voice_config.tts_provider, voice_id)
    
    logger.info(f"[PIPELINE_BUILD] Built STT-LLM-TTS components: {voice_config.stt_provider} -> {voice_config.llm_provider} -> {voice_config.tts_provider} (voice: {voice_name} -> {voice_id})")
    
    # Create pipeline components
    transcript = TranscriptProcessor()
    messages = [{"role": "system", "content": cfg.system_prompt}]
    context = OpenAILLMContext(messages)
    context_aggregator = llm.create_context_aggregator(context)
    
    return Pipeline([
        transport.input(),
        stt,
        transcript.user(),
        context_aggregator.user(),
        llm,
        # AdvancedThinkingFilter(model_type="qwen"),  # Temporarily disabled for testing
        tts,
        transport.output(),
        transcript.assistant(),
        context_aggregator.assistant()
    ]), transcript, context_aggregator, context

# ──────────────────────────────────────────────────────────────────────────────
# In-memory registries (swap for DB later)
# ──────────────────────────────────────────────────────────────────────────────
_active_tasks: Dict[str, PipelineTask] = {}
_session_cfg: Dict[str, SessionCreate] = {}
# Associate session to owner (builder) and a one-time handshake token
_session_owner: Dict[str, str] = {}
_session_token: Dict[str, str] = {}


@dataclass
class ShareSessionContext:
    share_id: UUID
    visitor_token_hash: bytes
    conversation_id: UUID


_session_share_ctx: Dict[str, ShareSessionContext] = {}


def _register_session(
    payload: SessionCreate,
    *,
    owner_id: Optional[str] = None,
    share_ctx: Optional[ShareSessionContext] = None,
) -> SessionCreated:
    """Store session config and issue a one-time WebSocket token."""

    session_id = str(uuid.uuid4())
    _session_cfg[session_id] = payload
    if owner_id:
        _session_owner[session_id] = owner_id
    if share_ctx:
        _session_share_ctx[session_id] = share_ctx

    token = secrets.token_urlsafe(32)
    _session_token[session_id] = token
    return SessionCreated(id=session_id, ws_url=f"{_make_ws_url(session_id)}?t={token}")


def create_share_voice_session(
    payload: SessionCreate,
    *,
    share_id: UUID,
    visitor_token_hash: bytes,
    conversation_id: UUID,
) -> SessionCreated:
    """Register a voice session originating from public sharing flow."""

    if payload.voice_config is None:
        raise ValueError("Public voice sessions require a voice configuration")

    normalize_voice_config(payload.voice_config)

    ctx = ShareSessionContext(
        share_id=share_id,
        visitor_token_hash=visitor_token_hash,
        conversation_id=conversation_id,
    )
    return _register_session(payload, owner_id=None, share_ctx=ctx)

# Graceful shutdown helper: cancel any active session tasks
async def cancel_active_session_tasks(timeout: float = 8.0) -> None:
    try:
        if not _active_tasks:
            return
        import asyncio
        tasks = list(_active_tasks.values())
        _active_tasks.clear()
        async def _cancel(t: PipelineTask):
            try:
                await t.cancel()
            except Exception:
                pass
        await asyncio.wait_for(asyncio.gather(*(_cancel(t) for t in tasks), return_exceptions=True), timeout=timeout)
    except Exception:
        # Best-effort only
        pass

# ──────────────────────────────────────────────────────────────────────────────
# POST  /sessions  → create a new voice session
# ──────────────────────────────────────────────────────────────────────────────
@router.post("/", response_model=SessionCreated, status_code=status.HTTP_201_CREATED)
async def create_session(payload: SessionCreate, user: User = Depends(get_current_user)):
    logger.info(f"[SESSION_CREATE] Received payload: companionId='{payload.companion_id}', systemPrompt='{payload.system_prompt[:100]}...', voiceConfig={payload.voice_config}")
    logger.info(f"[SESSION_CREATE] Full system prompt length: {len(payload.system_prompt)} characters")
    
    # Validate companion exists and is owned by current user
    async with get_db_connection() as conn:
        owner_ok = await conn.fetchval(
            "SELECT COUNT(*) FROM companions WHERE id = $1 AND owner_id = $2",
            UUID(payload.companion_id), user.id,
        )
        if not owner_ok:
            raise HTTPException(
                status_code=404,
                detail=f"Companion {payload.companion_id} not found"
            )
    
    logger.info(f"[SESSION_CREATE] Using companion {payload.companion_id} directly (no deployment required)")

    # Compose effective system prompt (includes core memories if enabled)
    try:
        async with get_db_connection() as conn:
            effective_prompt, builder_prompt = await build_effective_system_prompt(conn, companion_id=UUID(payload.companion_id))
        final_prompt = effective_prompt or builder_prompt or payload.system_prompt
        if not (final_prompt or "").strip():
            final_prompt = "You are a helpful and friendly companion. Keep your responses conversational and engaging."
        payload.system_prompt = final_prompt
    except Exception as e:
        logger.warning(f"[SESSION_CREATE] Failed to assemble effective prompt, falling back. Error: {e}")
        if not payload.system_prompt.strip():
            payload.system_prompt = "You are a helpful and friendly companion. Keep your responses conversational and engaging."

    logger.info(f"[SESSION_CREATE] Final system prompt being used: '{payload.system_prompt[:200]}...'")
    
    # Handle legacy voice parameter
    if not payload.voice_config and payload.voice:
        valid_voices = ["alloy", "nova", "shimmer", "echo", "fable", "onyx"]
        voice = payload.voice.lower() if payload.voice.lower() in valid_voices else "alloy"
        payload.voice_config = VoiceConfig(
            pipeline_type=PipelineType.OPENAI_REALTIME,
            voice_name=voice,
            openai_voice=voice  # Keep for backward compatibility
        )
    elif not payload.voice_config:
        # Default configuration
        payload.voice_config = VoiceConfig(pipeline_type=PipelineType.OPENAI_REALTIME)
    
    # Validate configuration based on pipeline type
    if payload.voice_config.pipeline_type == PipelineType.STT_LLM_TTS:
        if not all([payload.voice_config.stt_provider, payload.voice_config.llm_provider, payload.voice_config.tts_provider]):
            raise HTTPException(
                status_code=422, 
                detail="STT, LLM, and TTS providers must be specified for stt-llm-tts pipeline"
            )
    
    normalize_voice_config(payload.voice_config)

    result = _register_session(payload, owner_id=str(user.id))

    logger.info(
        f"[SESSION] Created session {result.id} with pipeline='{payload.voice_config.pipeline_type}' "
        f"and prompt='{payload.system_prompt[:50]}...'"
    )

    return result

# ──────────────────────────────────────────────────────────────────────────────
# PATCH /sessions/{id} → hot-swap prompt / voice **without** closing the socket
# ──────────────────────────────────────────────────────────────────────────────
@router.patch("/{session_id}", status_code=status.HTTP_200_OK)
async def update_session(session_id: str, payload: SessionCreate, user: User = Depends(get_current_user)):
    if session_id in _active_tasks:
        raise HTTPException(
            status_code=409,
            detail="Cannot update an active session. Please stop the session first.",
        )

    if session_id not in _session_cfg:
        raise HTTPException(status_code=404, detail="Session not found")
    if _session_owner.get(session_id) != str(user.id):
        raise HTTPException(status_code=404, detail="Session not found")

    _session_cfg[session_id] = payload
    logger.info(f"[SESSION] Updated session {session_id}")
    return {"status": "updated"}

# ──────────────────────────────────────────────────────────────────────────────
# WebSocket  /sessions/ws/{id}  ↔︎  Pipecat pipeline
# ──────────────────────────────────────────────────────────────────────────────
@router.websocket("/ws/{session_id}")
async def voice_session(websocket: WebSocket, session_id: str):
    logger.info(f"[WS] WebSocket connection attempt for session {session_id}")
    
    # Validate session and one-time token before accepting
    token = websocket.query_params.get("t") if hasattr(websocket, "query_params") else None
    if session_id not in _session_cfg:
        logger.error(f"[WS] Session {session_id} not found (pre-accept)")
        await websocket.close(code=1008, reason="Session not found")
        return
    expected = _session_token.get(session_id)
    if not token or not expected or token != expected:
        logger.error(f"[WS] Invalid or missing token for session {session_id}")
        await websocket.close(code=1008, reason="Unauthorized")
        return
    # One-time use
    _session_token.pop(session_id, None)

    # Accept after validation
    await websocket.accept()
    logger.info(f"[WS] WebSocket connection accepted for session {session_id}")
    
    # Extra safety: verify session still exists
    if session_id not in _session_cfg:
        logger.error(f"[WS] Session {session_id} not found")
        await websocket.close(code=1008, reason="Session not found")
        return

    cfg = _session_cfg[session_id]
    share_ctx = _session_share_ctx.get(session_id)
    if share_ctx and not cfg.conversation_id:
        try:
            cfg.conversation_id = str(share_ctx.conversation_id)
        except Exception:
            pass
    logger.info(f"[WS] Starting Pipecat pipeline for session {session_id}")

    try:
        # Check OpenAI API key first
        openai_key = os.getenv("OPENAI_API_KEY")
        if not openai_key:
            logger.error("[WS] OPENAI_API_KEY not found in environment")
            await websocket.close(code=1008, reason="OpenAI API key not configured")
            return
        
        logger.info(f"[WS] OpenAI API key found: {openai_key[:10]}...")

        # A. Create transport around this WebSocket with custom serializer
        # Configure transport params based on pipeline type
        # Track per-connection audio activity and bot speaking state
        audio_activity = {"heard": False}
        bot_speaking = {"value": False}

        # Build serializer with activity callback and keep a handle for gating
        def _on_audio_activity(nbytes: int):
            audio_activity["heard"] = True

        # Choose serializer sample rate to match input path:
        # - STT-LLM-TTS uses 16 kHz (Silero requirement)
        # - OpenAI Realtime uses 24 kHz
        is_openai = cfg.voice_config.pipeline_type == PipelineType.OPENAI_REALTIME
        serializer_sr = 24000 if is_openai else 16000
        serializer = RawAudioSerializer(sample_rate=serializer_sr, on_audio_activity=_on_audio_activity)
        if cfg.voice_config.pipeline_type == PipelineType.STT_LLM_TTS:
            # For STT-LLM-TTS, use Silero VAD with 16kHz (Silero requirement)
            # Both input and VAD must use the same sample rate
            transport_params = FastAPIWebsocketParams(
                audio_in_enabled=True,
                audio_out_enabled=True,
                vad_enabled=True,  # Enable VAD for STT-LLM-TTS
                vad_analyzer=SileroVADAnalyzer(sample_rate=16000),  # Silero needs 16kHz
                audio_in_passthrough=True,
                audio_in_sample_rate=16000,  # Must match Silero VAD sample rate
                audio_out_sample_rate=24000,  # Keep 24kHz for output quality
                audio_in_channels=1,  # Mono
                audio_out_channels=1,  # Mono
                add_wav_header=False,  # Raw PCM
                serializer=serializer,  # Serializer matches 16kHz input for STT
            )
        else:
            # For OpenAI Realtime, disable VAD since OpenAI handles it internally
            transport_params = FastAPIWebsocketParams(
                audio_in_enabled=True,
                audio_out_enabled=True,
                vad_enabled=False,  # Disable VAD since OpenAI handles it
                audio_in_passthrough=True,
                audio_in_sample_rate=24000,
                audio_out_sample_rate=24000,
                audio_in_channels=1,  # Mono
                audio_out_channels=1,  # Mono
                add_wav_header=False,  # Raw PCM
                serializer=serializer,
            )
        
        transport = FastAPIWebsocketTransport(
            websocket=websocket,
            params=transport_params,
        )
        
        if cfg.voice_config.pipeline_type == PipelineType.STT_LLM_TTS:
            logger.info("[WS] Transport created for STT-LLM-TTS with Silero VAD and custom RawAudioSerializer")
        else:
            logger.info("[WS] Transport created for OpenAI Realtime with custom RawAudioSerializer")

        # If OpenAI pipeline, initially gate user audio until the greeting completes
        # to avoid overlapping response creation errors. We'll lift this gate after
        # the first assistant turn ends and flush any buffered audio.
        greeting_gate = {"active": is_openai}
        greeting_timer = {"task": None}
        if is_openai:
            serializer.set_drop_input(True)
            # Safety: auto-lift greeting gate after 12s in case transcript handler isn't invoked
            import asyncio
            async def _auto_release_greeting():
                try:
                    await asyncio.sleep(12)
                    if greeting_gate["active"]:
                        logger.warning("[WS] Auto-releasing OpenAI greeting gate after timeout")
                        greeting_gate["active"] = False
                        serializer.set_drop_input(False)
                except Exception:
                    pass
            greeting_timer["task"] = asyncio.create_task(_auto_release_greeting())

        # B. Build pipeline based on configuration
        pipeline, transcript, context_aggregator, llm_context = build_pipeline(transport, cfg)
        # Read memory enable flag once for this session
        try:
            async with get_db_connection() as _conn:
                comp_row = await CompanionRepository.get_companion_by_id_no_auth(_conn, UUID(cfg.companion_id))
                mem_enabled = bool(getattr(getattr(comp_row, "config", None), "memory", None) and comp_row.config.memory.enabled)
                # Also fetch evaluation guidance for importance scoring
                from ..services.memory_service import MemoryService
                mem_cfg = await MemoryService.get_companion_memory_config(_conn, companion_id=UUID(cfg.companion_id))
                eval_guidance = mem_cfg.get("evaluation_prompt", "")
        except Exception:
            mem_enabled = False
            eval_guidance = ""
        logger.info(f"[WS] Pipeline created with type='{cfg.voice_config.pipeline_type if cfg.voice_config else 'legacy'}''")
        
        logger.info("[WS] Pipeline created")
        
        task = PipelineTask(pipeline)
        _active_tasks[session_id] = task
        logger.info("[WS] Task created")

        # Use existing conversation if provided, otherwise create new one
        ext_user = cfg.client_external_user_id or session_id
        try:
            if share_ctx:
                conversation_id = share_ctx.conversation_id
                logger.info(
                    "[WS] Using share conversation %s for session %s (share %s)",
                    conversation_id,
                    session_id,
                    share_ctx.share_id,
                )
                register_session_conversation(session_id, conversation_id)
            elif cfg.conversation_id:
                # Use existing conversation ID provided from text mode
                conversation_id = UUID(cfg.conversation_id)
                logger.info(f"[WS] Using existing conversation {conversation_id} for session {session_id}")
                
                # Update session tracking to link this WebSocket session to the conversation
                register_session_conversation(session_id, conversation_id)
            else:
                # Create new conversation - existing logic
                # Get or create companion version for this session using builder prompt,
                # but cache the effective prompt that includes core memories
                async with get_db_connection() as conn:
                    effective_prompt, builder_prompt = await build_effective_system_prompt(conn, companion_id=UUID(cfg.companion_id))
                version_id = await get_or_create_companion_version_for_prompt(
                    cfg.companion_id,
                    builder_prompt or cfg.system_prompt,
                    effective_system_prompt=effective_prompt or cfg.system_prompt,
                )
                
                if version_id:
                    # Create conversation linked to this specific version
                    async with get_db_connection() as conn:
                        conversation_id = await create_conversation_for_companion_version(
                            conn,
                            UUID(cfg.companion_id),
                            version_id,
                            ext_user
                        )
                    # Track session → conversation mapping for cleanup and lookups
                    try:
                        register_session_conversation(session_id, conversation_id)
                    except Exception:
                        pass
                    logger.info(f"[WS] Created conversation {conversation_id} for session {session_id} with companion {cfg.companion_id} version {version_id}")
                else:
                    # Fallback to direct companion conversation if version creation fails
                    async with get_db_connection() as conn:
                        conversation_id = await create_conversation_for_companion(
                            conn, 
                            UUID(cfg.companion_id), 
                            ext_user
                        )
                    try:
                        register_session_conversation(session_id, conversation_id)
                    except Exception:
                        pass
                    logger.warning(f"[WS] Created fallback conversation {conversation_id} for session {session_id} with companion {cfg.companion_id} (version creation failed)")
        except Exception as e:
            logger.error(f"[WS] Failed to handle conversation for session {session_id}: {e}")
            conversation_id = None

        # Register transcript event handler for message persistence (only for OpenAI Realtime)
        if transcript and conversation_id:
            @transcript.event_handler("on_transcript_update")
            async def on_transcript_update(processor, frame):
                for msg in frame.messages:
                    if isinstance(msg, TranscriptionMessage):
                        timestamp = f"[{msg.timestamp}] " if msg.timestamp else ""
                        line = f"{timestamp}{msg.role}: {msg.content}"
                        logger.info(f"[TRANSCRIPT] {line}")
                        
                        # Persist message to database and enqueue memory creation if enabled
                        if msg.content.strip():  # Only persist non-empty messages
                            mid = await persist_message(
                                conversation_id,
                                msg.role,
                                msg.content,
                                input_modality="voice",
                            )
                            # Best-effort, run memory creation in background to avoid blocking audio
                            if mem_enabled and mid and str(mid) != str(UUID(int=0)):
                                try:
                                    from ..services.modal_gateway import dispatch_memory_ingest_job
                                    import asyncio as _asyncio
                                    async def _dispatch():
                                        try:
                                            await dispatch_memory_ingest_job(
                                                companion_id=UUID(cfg.companion_id),
                                                items=[{
                                                    "message_id": str(mid) if mid else None,
                                                    "content": msg.content,
                                                    "sender_type": msg.role,
                                                    "conversation_id": str(conversation_id) if conversation_id else None,
                                                    "external_user_id": ext_user,
                                                    "importance_guidance": eval_guidance or "",
                                                    "weight_user": 1.0,
                                                    "modality": "voice",
                                                    "is_core": False,
                                                }]
                                            )
                                        except Exception as _e:
                                            logger.warning(f"[WS] Modal memory dispatch failed: {_e}")
                                    _asyncio.create_task(_dispatch())
                                except Exception as e:
                                    logger.warning(f"[WS] Failed to enqueue memory creation: {e}")

                        # After a user turn, optionally inject a transient memory context
                        try:
                            if mem_enabled and msg.role == "user" and msg.content.strip():
                                async with get_db_connection() as _conn:
                                    block = await build_transient_memory_block(
                                        _conn,
                                        companion_id=UUID(cfg.companion_id),
                                        user_text=msg.content,
                                        external_user_id=ext_user,
                                        conversation_id=None,  # allow cross-session recall for the same user
                                        memory_enabled=True,
                                        recent_messages=None,
                                    )
                                if block:
                                    # Best-effort: add as a system message to the LLM context,
                                    # then emit a context frame so the next assistant turn sees it.
                                    try:
                                        if hasattr(llm_context, "add_system_message"):
                                            llm_context.add_system_message(block)
                                        elif hasattr(llm_context, "add_message"):
                                            llm_context.add_message({"role": "system", "content": block})
                                    except Exception as e:
                                        logger.warning(f"[WS] Failed to add memory block to LLM context: {e}")
                                    try:
                                        await task.queue_frames([context_aggregator.user().get_context_frame()])
                                    except Exception as e:
                                        logger.warning(f"[WS] Failed to queue context frame for memory block: {e}")
                        except Exception as e:
                            logger.warning(f"[WS] Memory retrieval/injection failed: {e}")

                        # OpenAI initial greeting gate: if the first assistant turn
                        # just arrived, lift the input gate and flush any buffered audio
                        if is_openai and msg.role == "assistant" and greeting_gate.get("active"):
                            try:
                                logger.debug("[WS] Transcript shows assistant turn → lifting initial greeting gate")
                                greeting_gate["active"] = False
                                serializer.set_drop_input(False)
                                # Cancel safety timer if running
                                if greeting_timer.get("task") and not greeting_timer["task"].done():
                                    greeting_timer["task"].cancel()
                                buffered = serializer.drain_buffer()
                                if buffered:
                                    logger.debug(f"[WS] Flushing buffered user audio after greeting (via transcript): {len(buffered)} bytes")
                                    await task.queue_frames([
                                        InputAudioRawFrame(audio=buffered, sample_rate=transport_params.audio_in_sample_rate or 24000, num_channels=1)
                                    ])
                            except Exception as e:
                                logger.warning(f"[WS] Failed to lift greeting gate via transcript: {e}")

        #@transport.event_handler("on_first_participant_joined")
        #async def on_first_participant_joined(transport, participant):
        #    await transport.capture_participant_transcription(participant["id"])
        #    # Kick off the conversation.
        #    await task.queue_frames([context_aggregator.user().get_context_frame()])
        
        # Set up event handlers for connection events  
        @transport.event_handler("on_client_connected")
        async def on_client_connected(transport, client):
            logger.info(f"[WS] Client connected")
            # Revert to immediate greeting injection so the AI starts first
            await task.queue_frames([context_aggregator.user().get_context_frame()])

        @transport.event_handler("on_client_disconnected") 
        async def on_client_disconnected(transport, client):
            logger.info(f"[WS] Client disconnected")
            await task.cancel()

        # Gate user audio while the assistant is speaking for STT pipeline.
        # For OpenAI, only apply a temporary gate during the initial greeting.
        if cfg.voice_config.pipeline_type == PipelineType.STT_LLM_TTS:
            speaking_timer = {"task": None}

            @transport.event_handler("on_bot_started_speaking")
            async def _on_bot_started_speaking(_transport, *_args, **_kwargs):
                logger.debug("[WS] Bot started speaking → gating user audio")
                bot_speaking["value"] = True
                serializer.set_drop_input(True)
                # Safety: auto-ungate after 15s in case stop event not received
                import asyncio
                if speaking_timer["task"] and not speaking_timer["task"].done():
                    speaking_timer["task"].cancel()

                async def _auto_ungate():
                    try:
                        await asyncio.sleep(15)
                        logger.warning("[WS] Auto-ungating user audio due to prolonged bot speaking state")
                        bot_speaking["value"] = False
                        serializer.set_drop_input(False)
                    except Exception:
                        pass

                speaking_timer["task"] = asyncio.create_task(_auto_ungate())

            @transport.event_handler("on_bot_stopped_speaking")
            async def _on_bot_stopped_speaking(_transport, *_args, **_kwargs):
                logger.debug("[WS] Bot stopped speaking → allowing user audio")
                bot_speaking["value"] = False
                serializer.set_drop_input(False)
                # Cancel safety timer
                if speaking_timer["task"] and not speaking_timer["task"].done():
                    speaking_timer["task"].cancel()
                # If we buffered barge-in audio while bot was speaking, flush it now
                buffered = serializer.drain_buffer()
                if buffered:
                    logger.debug(f"[WS] Flushing buffered barge-in audio: {len(buffered)} bytes")
                    await task.queue_frames([
                        InputAudioRawFrame(audio=buffered, sample_rate=transport_params.audio_in_sample_rate or 24000, num_channels=1)
                    ])
        else:
            # No additional gating handlers needed for OpenAI; transcript handler will release the gate.
            pass

        runner = PipelineRunner(handle_sigint=False)
        logger.info("[WS] Starting pipeline runner...")
        
        await runner.run(task)
        
    except Exception as e:
        logger.error(f"[WS] Error in session {session_id}: {e}", exc_info=True)
        await websocket.close(code=1011, reason=f"Pipeline error: {str(e)}")
    finally:
        logger.info(f"[WS] Cleaning up session {session_id}")
        if session_id in _active_tasks:
            task = _active_tasks.pop(session_id, None)
            if task:
                await task.cancel()
        _session_cfg.pop(session_id, None)
        _session_share_ctx.pop(session_id, None)
        # Clean up session-to-conversation mapping
        cleanup_session_conversation(session_id)
        logger.info(f"[WS] Session {session_id} cleanup complete")
