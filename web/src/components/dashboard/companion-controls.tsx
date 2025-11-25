'use client';

import { useState, useEffect, useRef, useCallback, useMemo } from 'react';
import { format } from 'date-fns';
import { useAuth } from '@clerk/nextjs';
import ColumnNavbar from '@/components/layout/column-navbar';
import FormSection from '@/components/ui/form-section';
import { Textarea } from '@/components/ui/textarea';
import Dropdown from '@/components/ui/dropdown';
import CustomSwitch from '@/components/ui/switch';
import Icon from '@/components/ui/icon';
import { useCreateMemory, useMemories, useUpdateMemory, useDeleteMemory, dedupeMemoriesByContentAndCore } from '@/hooks/useMemories';
import PendingChangesBanner from '@/components/ui/pending-changes-banner';
import { useWebSocketSession, type VoiceConfig } from '@/hooks/useWebSocketSession';
import { useCompanions, useCompanion, useUpdateCompanionMeta, useUpdateCompanion, useCompanionVersions } from '@/hooks/useCompanions';
import type { CompanionConfig, CompanionVersionSummary, MemoryItem } from '@/lib/types';
import { useSelectedCompanion } from '@/components/providers';


interface ExtendedFormData {
  identity: string;
  personality: string;
  style: string;
  backstory: string;
  additionalInstructions: string;
  fullSystemPrompt: string;
  popularVoice: string;
  sttProvider: string;
  ttsProvider: string;
  llmProvider: string;
  memoryEvaluationPrompt: string;
  selectedVoice: string;
  coreMemories?: string[];
}




// Temporarily disabled - Build Your Own section
// const STT_OPTIONS = ["OpenAI", "Ultravox", "Cartesia", "Deepgram"] as const;
// const TTS_OPTIONS = ["OpenAI", "ElevenLabs", "Ultravox", "Cartesia"] as const;
// const LLM_OPTIONS = ["openai-gpt4o", "openai-gpt4o-mini", "claude-sonnet-3.7", "claude-sonnet-4", "o3", "gemini", "gemini-2.5-flash", "local-vllm-qwen"] as const;

const TABS = [
  { id: 'system-prompt', label: 'System Prompt' },
  { id: 'voice', label: 'Voice' },
  { id: 'memory', label: 'Memory' },
] as const;

// ──────────────────────────────────────────────────────────────────────────────
// Voice Configuration Constants
// ──────────────────────────────────────────────────────────────────────────────

const VOICE_NAMES = {
  openai: ["alloy", "ash", "ballad", "coral", "echo", "sage", "shimmer", "verse"],
  elevenlabs: ["Sarah", "George", "Callum", "Charlotte", "Matilda", "Will"],
  cartesia: ["Sophie", "Savannah", "Brooke", "Griffin", "Zia", "Carson", "Wise Lady", "Ethan"]
} as const;

type VoiceProvider = keyof typeof VOICE_NAMES;

interface PopularOptionConfig {
  label: string;
  voiceProvider: VoiceProvider;
  config: Omit<VoiceConfig, 'voice_name'>;
}

const POPULAR_OPTIONS: Record<string, PopularOptionConfig> = {
  "sonnet-4.5 - Cartesia (STT) - Anthropic (LLM) - Elevenlabs (TTS)": {
    label: "sonnet-4.5 - Cartesia (STT) - Anthropic (LLM) - Elevenlabs (TTS)",
    voiceProvider: 'elevenlabs',
    config: {
      pipeline_type: 'stt-llm-tts',
      stt_provider: 'cartesia',
      llm_provider: 'claude-sonnet-4.5',
      tts_provider: 'elevenlabs',
      temperature: 0.7
    }
  },
  "sonnet-4 - Cartesia (STT) - Anthropic (LLM) - Elevenlabs (TTS)": {
    label: "sonnet-4 - Cartesia (STT) - Anthropic (LLM) - Elevenlabs (TTS)",
    voiceProvider: 'elevenlabs',
    config: {
      pipeline_type: 'stt-llm-tts',
      stt_provider: 'cartesia',
      llm_provider: 'claude-sonnet-4',
      tts_provider: 'elevenlabs',
      temperature: 0.7
    }
  },
  "sonnet-4.5 - Cartesia (STT) - Anthropic (LLM) - Cartesia (TTS)": {
    label: "sonnet-4.5 - Cartesia (STT) - Anthropic (LLM) - Cartesia (TTS)",
    voiceProvider: 'cartesia',
    config: {
      pipeline_type: 'stt-llm-tts',
      stt_provider: 'cartesia',
      llm_provider: 'claude-sonnet-4.5',
      tts_provider: 'cartesia',
      temperature: 0.7
    }
  },
  "sonnet-4 - Cartesia (STT) - Anthropic (LLM) - Cartesia (TTS)": {
    label: "sonnet-4 - Cartesia (STT) - Anthropic (LLM) - Cartesia (TTS)",
    voiceProvider: 'cartesia',
    config: {
      pipeline_type: 'stt-llm-tts',
      stt_provider: 'cartesia',
      llm_provider: 'claude-sonnet-4',
      tts_provider: 'cartesia',
      temperature: 0.7
    }
  },
  "OpenAI - speech-to-speech (Mini)": {
    label: "OpenAI - speech-to-speech (Mini)",
    voiceProvider: 'openai',
    config: {
      pipeline_type: 'openai-realtime',
      temperature: 0.7,
      realtimeModel: 'gpt-realtime-mini-2025-10-06'
    }
  },
  "OpenAI - speech-to-speech": {
    label: "OpenAI - speech-to-speech",
    voiceProvider: 'openai',
    config: {
      pipeline_type: 'openai-realtime',
      temperature: 0.7,
      realtimeModel: 'gpt-4o-realtime-preview-2025-06-03'
    }
  },
  "gpt4o - Cartesia (STT) - OpenAI (LLM) - Elevenlabs (TTS)": {
    label: "gpt4o - Cartesia (STT) - OpenAI (LLM) - Elevenlabs (TTS)",
    voiceProvider: 'elevenlabs',
    config: {
      pipeline_type: 'stt-llm-tts',
      stt_provider: 'cartesia',
      llm_provider: 'openai-gpt4o',
      tts_provider: 'elevenlabs',
      temperature: 0.7
    }
  },
  "sonnet-3.7 - Cartesia (STT) - Anthropic (LLM) - Elevenlabs (TTS)": {
    label: "sonnet-3.7 - Cartesia (STT) - Anthropic (LLM) - Elevenlabs (TTS)",
    voiceProvider: 'elevenlabs',
    config: {
      pipeline_type: 'stt-llm-tts',
      stt_provider: 'cartesia',
      llm_provider: 'claude-sonnet-3.7',
      tts_provider: 'elevenlabs',
      temperature: 0.7
    }
  },
  "sonnet-3.7 - Cartesia (STT) - Anthropic (LLM) - Cartesia (TTS)": {
    label: "sonnet-3.7 - Cartesia (STT) - Anthropic (LLM) - Cartesia (TTS)",
    voiceProvider: 'cartesia',
    config: {
      pipeline_type: 'stt-llm-tts',
      stt_provider: 'cartesia',
      llm_provider: 'claude-sonnet-3.7',
      tts_provider: 'cartesia',
      temperature: 0.7
    }
  },
  "gpt4o-mini - OpenAI (STT) - OpenAI (LLM) - Elevenlabs (TTS)": {
    label: "gpt4o-mini - OpenAI (STT) - OpenAI (LLM) - Elevenlabs (TTS)",
    voiceProvider: 'elevenlabs',
    config: {
      pipeline_type: 'stt-llm-tts',
      stt_provider: 'openai',
      llm_provider: 'openai-gpt4o-mini',
      tts_provider: 'elevenlabs',
      temperature: 0.7
    }
  },
  "gpt4o-mini - Deepgram (STT) - OpenAI (LLM) - Elevenlabs (TTS)": {
    label: "gpt4o-mini - Deepgram (STT) - OpenAI (LLM) - Elevenlabs (TTS)",
    voiceProvider: 'elevenlabs',
    config: {
      pipeline_type: 'stt-llm-tts',
      stt_provider: 'deepgram',
      llm_provider: 'openai-gpt4o-mini',
      tts_provider: 'elevenlabs',
      temperature: 0.7
    }
  },
  "gemini-2.5-flash - Cartesia (STT) - Google (LLM) - Elevenlabs (TTS)": {
    label: "gemini-2.5-flash - Cartesia (STT) - Google (LLM) - Elevenlabs (TTS)",
    voiceProvider: 'elevenlabs',
    config: {
      pipeline_type: 'stt-llm-tts',
      stt_provider: 'cartesia',
      llm_provider: 'gemini-2.5-flash',
      tts_provider: 'elevenlabs',
      temperature: 0.7
    }
  },
  "kimi-k2 - Cartesia (STT) - Moonshot (LLM) - Elevenlabs (TTS)": {
    label: "kimi-k2 - Cartesia (STT) - Moonshot (LLM) - Elevenlabs (TTS)",
    voiceProvider: 'elevenlabs',
    config: {
      pipeline_type: 'stt-llm-tts',
      stt_provider: 'cartesia',
      llm_provider: 'moonshot-kimi-k2',
      tts_provider: 'elevenlabs',
      temperature: 0.7
    }
  },
  //"local-vllm-qwen - Cartesia (STT) - Qwen (LLM) - Elevenlabs (TTS)": {
  //  label: "local-vllm-qwen - Cartesia (STT) - Qwen (LLM) - Elevenlabs (TTS)",
  //  voiceProvider: 'elevenlabs',
  //  config: {
  //    pipeline_type: 'stt-llm-tts',
  //    stt_provider: 'cartesia',
  //    llm_provider: 'local-vllm-qwen',
  //    tts_provider: 'elevenlabs',
  //    temperature: 0.7
  //  }
  //}
} as const;

const POPULAR_OPTION_MIGRATIONS: Record<string, keyof typeof POPULAR_OPTIONS> = {
  'gpt4o-mini - Cartesia (STT) - OpenAI (LLM) - Elevenlabs (TTS)':
    'gemini-2.5-flash - Cartesia (STT) - Google (LLM) - Elevenlabs (TTS)',
  'sonnet-3.5 - Cartesia (STT) - Anthropic (LLM) - Elevenlabs (TTS)':
    'sonnet-3.7 - Cartesia (STT) - Anthropic (LLM) - Elevenlabs (TTS)',
  'sonnet-3.5 - Cartesia (STT) - Anthropic (LLM) - Cartesia (TTS)':
    'sonnet-3.7 - Cartesia (STT) - Anthropic (LLM) - Cartesia (TTS)',
} as const;

const resolvePopularOptionKey = (key: string): keyof typeof POPULAR_OPTIONS | null => {
  if (key && key in POPULAR_OPTIONS) {
    return key as keyof typeof POPULAR_OPTIONS;
  }
  const migrated = POPULAR_OPTION_MIGRATIONS[key];
  if (migrated && migrated in POPULAR_OPTIONS) {
    return migrated;
  }
  return null;
};

const getResolvedPopularOption = (key: string): PopularOptionConfig | undefined => {
  const resolvedKey = resolvePopularOptionKey(key);
  return resolvedKey ? POPULAR_OPTIONS[resolvedKey] : undefined;
};

const VOICE_POPULAR_OPTIONS = Object.keys(POPULAR_OPTIONS);

export default function CompanionControls() {
  const [activeTab, setActiveTab] = useState('system-prompt');
  const [memoryEnabled, setMemoryEnabled] = useState(true);
  const [showPendingBanner, setShowPendingBanner] = useState(false);
  // Track previous connection state to detect session (re)starts
  const prevConnectionRef = useRef<{ isConnected: boolean; isConnecting: boolean }>({
    isConnected: false,
    isConnecting: false,
  });
  const [bannerSuppressed, setBannerSuppressed] = useState(false);
  const bannerSuppressTimeoutRef = useRef<NodeJS.Timeout | null>(null);
  const previousCompanionCountRef = useRef<number>(0);
  const initialConfigRef = useRef<string | null>(null);
  const lastLoadedCompanionIdRef = useRef<string | null>(null);
  const autosaveTimerRef = useRef<NodeJS.Timeout | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [isHistoryOpen, setIsHistoryOpen] = useState(false);
  const [isApplyingVersion, setIsApplyingVersion] = useState(false);
  const [selectedVersionId, setSelectedVersionId] = useState<string | null>(null);
  
  const { selectedCompanionId, setSelectedCompanionId } = useSelectedCompanion();
  const { config, setConfig, isConnected, isConnecting } = useWebSocketSession();
  const { data: companions } = useCompanions();
  const { data: companionConfig } = useCompanion(selectedCompanionId);
  const { mutateAsync: updateCompanion } = useUpdateCompanion();
  const {
    data: companionVersions,
    isLoading: versionsLoading,
    error: versionsError,
    refetch: refetchVersions,
    fetchVersionConfig,
  } = useCompanionVersions(selectedCompanionId);
  // Core-memory POST enqueues async ingestion (MemoryService.create). Hook keeps a pending row alive until the worker commits.
  const createMemory = useCreateMemory(selectedCompanionId);
  const isMemoryTabActive = activeTab === 'memory';
  const { data: rawMemories = [] } = useMemories(
    selectedCompanionId,
    { limit: 500, order_by: 'created_at', order_dir: 'DESC' },
    { enabled: isMemoryTabActive }
  );
  const allMemories = useMemo(() => dedupeMemoriesByContentAndCore(rawMemories), [rawMemories]);
  const coreMemories = useMemo(() => allMemories.filter((m) => m.is_core), [allMemories]);
  const updateMemory = useUpdateMemory();
  const deleteMemory = useDeleteMemory();
  const { isSignedIn } = useAuth();

  const selectedVersionLabel = useMemo(() => {
    if (!selectedVersionId || !companionVersions) return null;
    const match = companionVersions.find((v) => v.id === selectedVersionId);
    if (!match) return null;
    return `v${match.version_number}`;
  }, [companionVersions, selectedVersionId]);

  // Auto-select first companion if available, or newly created companion
  useEffect(() => {
    if (companions && companions.length > 0) {
      const currentCount = companions.length;
      const previousCount = previousCompanionCountRef.current;

      const selectionExists = selectedCompanionId
        ? companions.some(c => c.id === selectedCompanionId)
        : false;

      // If no companion is selected or current selection is stale, select the first one
      if (!selectedCompanionId || !selectionExists) {
        setSelectedCompanionId(companions[0].id);
      }
      // If a new companion was added, auto-select it (it will be first in the list)
      else if (currentCount > previousCount && previousCount > 0) {
        setSelectedCompanionId(companions[0].id);
      }

      // Update the ref with current count
      previousCompanionCountRef.current = currentCount;
    }
  }, [companions, selectedCompanionId, setSelectedCompanionId]);

  // Helper function to parse structured system prompt into individual fields
  const parseSystemPrompt = useCallback((fullPrompt: string) => {
    const sections = {
      identity: '',
      personality: '',
      style: '',
      backstory: '',
      additionalInstructions: ''
    };

    if (!fullPrompt) return sections;

    // Parse sections from the structured format
    const identityMatch = fullPrompt.match(/# IDENTITY\s*\n\n([\s\S]*?)(?=\n\n#|$)/);
    const personalityMatch = fullPrompt.match(/# PERSONALITY\s*\n\n([\s\S]*?)(?=\n\n#|$)/);
    const styleMatch = fullPrompt.match(/# STYLE\s*\n\n([\s\S]*?)(?=\n\n#|$)/);
    const backstoryMatch = fullPrompt.match(/# BACKSTORY\s*\n\n([\s\S]*?)(?=\n\n#|$)/);
    const additionalMatch = fullPrompt.match(/# ADDITIONAL INSTRUCTIONS\s*\n\n([\s\S]*?)(?=\n\n#|$)/);

    sections.identity = identityMatch?.[1]?.trim() || '';
    sections.personality = personalityMatch?.[1]?.trim() || '';
    sections.style = styleMatch?.[1]?.trim() || '';
    sections.backstory = backstoryMatch?.[1]?.trim() || '';
    sections.additionalInstructions = additionalMatch?.[1]?.trim() || '';

    return sections;
  }, []);

  // Load companion config into form only when switching companions (avoid overwriting local edits)
  useEffect(() => {
    if (companionConfig && selectedCompanionId) {
      const fullPrompt = companionConfig.system_prompt.full_system_prompt || '';

      // Always parse the full prompt to get the most up-to-date individual sections
      const parsedSections = parseSystemPrompt(fullPrompt);

      const availablePopular: string[] = VOICE_POPULAR_OPTIONS as string[];
      let persistedPopular: string | undefined;
      const persistedPopularOptions = companionConfig.voice?.popular_options || [];
      for (const opt of persistedPopularOptions) {
        const resolved = resolvePopularOptionKey(opt);
        if (resolved && availablePopular.includes(resolved)) {
          persistedPopular = resolved;
          break;
        }
      }
      const persistedVoiceName: string | undefined = (companionConfig.voice?.voice || [])[0];

      // Only initialize voice/system state when switching companions or on first mount
      const companionChanged = lastLoadedCompanionIdRef.current !== selectedCompanionId;

      if (companionChanged) {
        setFormData(prev => ({
          ...prev,
          identity: parsedSections.identity || companionConfig.system_prompt.identity || '',
          personality: parsedSections.personality || companionConfig.system_prompt.personality || '',
          style: parsedSections.style || companionConfig.system_prompt.style || '',
          backstory: parsedSections.backstory || companionConfig.system_prompt.backstory || '',
          additionalInstructions: parsedSections.additionalInstructions || companionConfig.system_prompt.additional_instructions || '',
          fullSystemPrompt: fullPrompt,
          memoryEvaluationPrompt: companionConfig.memory.memory_evaluation_prompt || '',
          coreMemories: [...(companionConfig.memory.core_memories || [])],
          // Reset voice selections to the persisted configuration for this companion
          popularVoice: persistedPopular || '',
          selectedVoice: persistedVoiceName || '',
        }));
        setMemoryEnabled(companionConfig.memory.enabled);
        lastLoadedCompanionIdRef.current = selectedCompanionId;
        initialConfigRef.current = null; // Force recompute below for new companion snapshot
      }

      // Store initial config snapshot for dirty detection (per companion)
      const configKey = `${companionConfig.system_prompt.full_system_prompt}-${JSON.stringify(companionConfig.voice)}-${companionConfig.memory.enabled}`;
      if (initialConfigRef.current === null) {
        initialConfigRef.current = configKey;
        if (!isConnected && !isConnecting) {
          setShowPendingBanner(false);
        }
      }
    }
  }, [companionConfig, selectedCompanionId, isConnected, isConnecting, parseSystemPrompt]);

  // Clear pending banner when a new voice session starts (connecting -> true or connected -> true)
  useEffect(() => {
    const prev = prevConnectionRef.current;
    // If a new connect sequence starts, clear pending banner because changes are being applied now
    if (!prev.isConnecting && isConnecting) {
      setShowPendingBanner(false);
      // Suppress any flicker during restart/connect cycle
      setBannerSuppressed(true);
      if (bannerSuppressTimeoutRef.current) clearTimeout(bannerSuppressTimeoutRef.current);
      bannerSuppressTimeoutRef.current = setTimeout(() => {
        setBannerSuppressed(false);
        bannerSuppressTimeoutRef.current = null;
      }, 1500);
    }
    // Also guard the edge case where we jump straight to connected
    if (!prev.isConnected && isConnected) {
      setShowPendingBanner(false);
    }
    prevConnectionRef.current = { isConnected, isConnecting };
  }, [isConnected, isConnecting]);

  // Cleanup suppression timer on unmount
  useEffect(() => {
    return () => {
      if (bannerSuppressTimeoutRef.current) clearTimeout(bannerSuppressTimeoutRef.current);
    };
  }, []);
  
  // (moved) Autosave memory settings comes after formData is defined below
  
  // Form state would typically be managed with React Query mutations
  const [formData, setFormData] = useState<ExtendedFormData>({
    identity: '',
    personality: '',
    style: '',
    backstory: '',
    additionalInstructions: '',
    fullSystemPrompt: '',
    popularVoice: '',
    sttProvider: '',
    ttsProvider: '',
    llmProvider: '',
    memoryEvaluationPrompt: '',
    selectedVoice: '',
    coreMemories: [],
  });
  


  const handleInputChange = useCallback((field: keyof ExtendedFormData) => (value: string) => {
    setFormData(prev => {
      const newData = { ...prev, [field]: value };
      
      // If editing individual fields, clear fullSystemPrompt to let it be computed
      if (['identity', 'personality', 'style', 'backstory', 'additionalInstructions'].includes(field)) {
        newData.fullSystemPrompt = '';
      }
      
      // Show pending changes banner when configuration changes
      setShowPendingBanner(true);
      
      return newData;
    });
  }, []);

  // Memoized helper functions
  const getVoiceOptionsForPopularChoice = useCallback((popularChoice: string): string[] => {
    const option = getResolvedPopularOption(popularChoice);
    return option ? [...VOICE_NAMES[option.voiceProvider]] : [];
  }, []);

  // Removed autosave for memory; we persist via explicit Save button instead
  
  const buildVoiceConfig = useCallback((popularChoice: string, selectedVoice: string): VoiceConfig => {
    const option = getResolvedPopularOption(popularChoice);
    if (!option) return config.voiceConfig;

    return {
      ...option.config,
      voice_name: selectedVoice || VOICE_NAMES[option.voiceProvider][0] || 'alloy'
    };
  }, [config.voiceConfig]);

  // Commented out until needed
  // const handleVoiceConfigChange = (field: keyof VoiceConfig, value: any) => {
  //   setConfig(prev => ({
  //     ...prev,
  //     voiceConfig: {
  //       ...prev.voiceConfig,
  //       [field]: value
  //     }
  //   }));
  // };

  const handlePopularVoiceChange = useCallback((option: string) => {
    console.log('[COMPANION_CONTROLS] Popular voice selected:', option);
    setFormData(prev => ({ ...prev, popularVoice: option, selectedVoice: '' }));
    setShowPendingBanner(true);
  }, []);
  
  const handleVoiceChange = useCallback((voice: string) => {
    console.log('[COMPANION_CONTROLS] Voice selected:', voice);
    setFormData(prev => ({ ...prev, selectedVoice: voice }));
    setShowPendingBanner(true);
  }, []);

  const handleApplyVersion = useCallback(async (version: CompanionVersionSummary) => {
    if (!selectedCompanionId) return;
    setIsApplyingVersion(true);
    try {
      const snapshot = await fetchVersionConfig(version.id);
      const fullPrompt = snapshot.system_prompt.full_system_prompt || '';
      const parsedSections = parseSystemPrompt(fullPrompt);

      const availablePopular: string[] = VOICE_POPULAR_OPTIONS as string[];
      let resolvedPopular: string | undefined;
      const persistedPopularOptions = snapshot.voice?.popular_options || [];
      for (const opt of persistedPopularOptions) {
        const resolved = resolvePopularOptionKey(opt);
        if (resolved && availablePopular.includes(resolved)) {
          resolvedPopular = resolved;
          break;
        }
      }
      const persistedVoiceName: string = (snapshot.voice?.voice || [])[0] || '';

      setFormData(prev => ({
        ...prev,
        identity: parsedSections.identity || snapshot.system_prompt.identity || '',
        personality: parsedSections.personality || snapshot.system_prompt.personality || '',
        style: parsedSections.style || snapshot.system_prompt.style || '',
        backstory: parsedSections.backstory || snapshot.system_prompt.backstory || '',
        additionalInstructions: parsedSections.additionalInstructions || snapshot.system_prompt.additional_instructions || '',
        fullSystemPrompt: fullPrompt,
        memoryEvaluationPrompt: snapshot.memory.memory_evaluation_prompt || '',
        coreMemories: [...(snapshot.memory.core_memories || [])],
        popularVoice: resolvedPopular || '',
        selectedVoice: persistedVoiceName || '',
      }));
      setMemoryEnabled(snapshot.memory.enabled);
      setShowPendingBanner(true);
      setSelectedVersionId(version.id);
      setIsHistoryOpen(false);
    } catch (error) {
      console.error('Failed to load companion version', error);
    } finally {
      setIsApplyingVersion(false);
    }
  }, [fetchVersionConfig, parseSystemPrompt, selectedCompanionId]);

  // Derive all computed values with useMemo - NO useEffect + setState!
  const systemPromptFromFields = useMemo(() => {
    const { identity, personality, style, backstory, additionalInstructions } = formData;
    return [
      identity && `# IDENTITY\n\n${identity}`,
      personality && `# PERSONALITY\n\n${personality}`,
      style && `# STYLE\n\n${style}`,
      backstory && `# BACKSTORY\n\n${backstory}`,
      additionalInstructions && `# ADDITIONAL INSTRUCTIONS\n\n${additionalInstructions}`
    ].filter(Boolean).join('\n\n');
  }, [formData.identity, formData.personality, formData.style, formData.backstory, formData.additionalInstructions]);

  // Use fullSystemPrompt if manually edited, otherwise use computed from fields
  const systemPrompt = formData.fullSystemPrompt || systemPromptFromFields;

  // Derive voice config - NO useEffect!
  const currentVoiceConfig = useMemo(() => {
    if (!formData.popularVoice) return config.voiceConfig;
    return buildVoiceConfig(formData.popularVoice, formData.selectedVoice);
  }, [formData.popularVoice, formData.selectedVoice, buildVoiceConfig, config.voiceConfig]);

  // Use actual formData for display (no need to derive)
  const derivedFormData = useMemo(() => ({
    ...formData,
    fullSystemPrompt: systemPrompt
  }), [formData, systemPrompt]);

  // Persisted voice selections derived from current companion config
  const persistedVoiceName = useMemo(() => (companionConfig?.voice?.voice || [])[0] || '', [companionConfig]);
  const persistedPopularChoice = useMemo(() => {
    const availablePopular: string[] = VOICE_POPULAR_OPTIONS as string[];
    const options = companionConfig?.voice?.popular_options || [];
    for (const opt of options) {
      const resolved = resolvePopularOptionKey(opt);
      if (resolved && availablePopular.includes(resolved)) {
        return resolved;
      }
    }
    return '';
  }, [companionConfig]);
  const defaultVoiceForPopular = useCallback((popularChoice: string) => {
    const option = getResolvedPopularOption(popularChoice);
    if (!option) return 'alloy';
    const list = VOICE_NAMES[option.voiceProvider];
    return list?.[0] || 'alloy';
  }, []);

  // Voice name we intend to save, based on current UI state
  const voiceNameToSave = useMemo(() => {
    if (derivedFormData.selectedVoice) return derivedFormData.selectedVoice;
    if (derivedFormData.popularVoice) return defaultVoiceForPopular(derivedFormData.popularVoice);
    return persistedVoiceName;
  }, [derivedFormData.selectedVoice, derivedFormData.popularVoice, defaultVoiceForPopular, persistedVoiceName]);

  // Determine if there are unsaved changes across System Prompt, Memory, or Voice
  const hasUnsavedChanges = useMemo(() => {
    if (!companionConfig) return false;
    const promptDirty = (systemPrompt || '') !== (companionConfig.system_prompt.full_system_prompt || '');
    const memoryDirty = (memoryEnabled !== !!companionConfig.memory.enabled) ||
      ((formData.memoryEvaluationPrompt || '') !== (companionConfig.memory.memory_evaluation_prompt || ''));
    const voiceDirty = (voiceNameToSave || '') !== (persistedVoiceName || '');
    const popularDirty = (derivedFormData.popularVoice || '') !== (persistedPopularChoice || '');
    return promptDirty || memoryDirty || voiceDirty || popularDirty;
  }, [
    companionConfig,
    systemPrompt,
    memoryEnabled,
    formData.memoryEvaluationPrompt,
    voiceNameToSave,
    persistedVoiceName,
    derivedFormData.popularVoice,
    persistedPopularChoice,
  ]);

  // Explicit Save handler to persist current edits
  const handleSaveAll = useCallback(async () => {
    if (!selectedCompanionId || !companionConfig) return;
    setIsSaving(true);
    try {
      const mergedConfig: Partial<CompanionConfig> = {
        ...companionConfig,
        system_prompt: {
          ...companionConfig.system_prompt,
          full_system_prompt: systemPrompt,
        },
        memory: {
          ...companionConfig.memory,
          enabled: memoryEnabled,
          memory_evaluation_prompt: formData.memoryEvaluationPrompt,
        },
        voice: {
          ...companionConfig.voice,
          popular_options: derivedFormData.popularVoice ? [derivedFormData.popularVoice] : [],
          voice: voiceNameToSave ? [voiceNameToSave] : [],
        }
      };
      await updateCompanion({ id: selectedCompanionId, config: mergedConfig });
      setShowPendingBanner(false);
    } catch (e) {
      console.error('Save failed', e);
    } finally {
      setIsSaving(false);
    }
  }, [
    selectedCompanionId,
    companionConfig,
    systemPrompt,
    memoryEnabled,
    formData.memoryEvaluationPrompt,
    voiceNameToSave,
    derivedFormData.popularVoice,
    updateCompanion,
  ]);

  // Single effect to sync derived values to external config
  useEffect(() => {
    setConfig({ 
      systemPrompt,
      voiceConfig: currentVoiceConfig 
    });
  }, [systemPrompt, currentVoiceConfig, setConfig]);


  const renderSystemPromptTab = () => {
    return (
      <div className="space-y-[20px]">
        {(showPendingBanner && isConnected && !bannerSuppressed) && (
          <div className="-mt-[20px] mb-[20px]">
            <PendingChangesBanner 
              onDismiss={() => setShowPendingBanner(false)}
            />
          </div>
        )}
      <FormSection
        title="Full System Prompt"
        description="Complete system prompt including all categories above"
      >
        <Textarea
          minHeight={240}
          value={derivedFormData.fullSystemPrompt}
          onChange={(e) => {
            const newPrompt = e.target.value;
            handleInputChange('fullSystemPrompt')(newPrompt);
          }}
          placeholder="Complete system prompt will appear here..."
        />
      </FormSection>
      {/** Commented out: additional fields and helper text under System Prompt tab */}
      {/**
      <div className="border-t border-white/20 pt-[20px] mt-[20px]">
        <p className="text-white/60 font-book text-sm mb-[20px]">
          If you want to tweak specific details about your companion, use these fields below
        </p>
      </div>

      <FormSection
        title="Identity"
        description="What's the name of your character?"
      >
        <Textarea
          minHeight={64}
          value={derivedFormData.identity}
          onChange={(e) => handleInputChange('identity')(e.target.value)}
          placeholder="Define your companion's name and primary role..."
        />
      </FormSection>

      <FormSection
        title="Personality"
        description="Describe the personality of your character"
      >
        <Textarea
          minHeight={64}
          value={derivedFormData.personality}
          onChange={(e) => handleInputChange('personality')(e.target.value)}
          placeholder="Describe your companion's core personality traits..."
        />
      </FormSection>

      <FormSection
        title="Style"
        description="What's the vibe of your companion?"
      >
        <Textarea
          minHeight={240}
          value={derivedFormData.style}
          onChange={(e) => handleInputChange('style')(e.target.value)}
          placeholder="Define your companion's communication style and tone..."
        />
      </FormSection>

      <FormSection
        title="Backstory"
        description="What's the vibe of your companion?"
      >
        <Textarea
          minHeight={240}
          value={derivedFormData.backstory}
          onChange={(e) => handleInputChange('backstory')(e.target.value)}
          placeholder="Provide background context for your companion's history and motivations..."
        />
      </FormSection>

      <FormSection
        title="Additional Instructions"
        description="Any additional instructions for your companion"
      >
        <Textarea
          minHeight={128}
          value={derivedFormData.additionalInstructions}
          onChange={(e) => handleInputChange('additionalInstructions')(e.target.value)}
          placeholder="Additional context or instructions..."
        />
      </FormSection>
      */}
    </div>
  );
  };

  const renderVoiceTab = () => (
    <div className="space-y-5">
      {(showPendingBanner && isConnected && !bannerSuppressed) && (
        <div className="-mt-5 mb-5">
          <PendingChangesBanner 
            onDismiss={() => setShowPendingBanner(false)}
          />
        </div>
      )}
      <FormSection
        title="Popular Options"
        description="Select from popular architecture options for your companion."
      >
        <Dropdown
          options={VOICE_POPULAR_OPTIONS}
          value={derivedFormData.popularVoice}
          onChange={handlePopularVoiceChange}
          placeholder="Select a popular voice option"
        />
      </FormSection>

      {derivedFormData.popularVoice && (
        <FormSection
          title="Voice Selection"
          description="Choose a voice for your selected option."
        >
          <Dropdown
            options={availableVoiceOptions}
            value={derivedFormData.selectedVoice}
            onChange={handleVoiceChange}
            placeholder="Select a voice"
          />
          {/* Debug info */}
          <div className="text-xs text-white/40 mt-2">
            Available voices: {availableVoiceOptions.length} (self-contained)
          </div>
        </FormSection>
      )}

      {/* <FormSection
        title="Build Your Own"
        description="Select from multiple providers."
      >
        <div className="grid grid-cols-3 gap-4">
          <div className="space-y-2">
            <label className="block text-xs font-book text-white/60">STT</label>
            <Dropdown
              options={[...STT_OPTIONS]}
              value={derivedFormData.sttProvider}
              onChange={handleInputChange('sttProvider')}
              placeholder="STT"
            />
          </div>
          <div className="space-y-2">
            <label className="block text-xs font-book text-white/60">LLM</label>
            <Dropdown
              options={[...LLM_OPTIONS]}
              value={derivedFormData.llmProvider}
              onChange={handleInputChange('llmProvider')}
              placeholder="LLM"
            />
          </div>
          <div className="space-y-2">
            <label className="block text-xs font-book text-white/60">TTS</label>
            <Dropdown
              options={[...TTS_OPTIONS]}
              value={derivedFormData.ttsProvider}
              onChange={handleInputChange('ttsProvider')}
              placeholder="TTS"
            />
          </div>
        </div>
      </FormSection> */}
    </div>
  );

  const renderMemoryTab = () => (
    <div className="space-y-5">
      {(showPendingBanner && isConnected && !bannerSuppressed) && (
        <div className="-mt-5 mb-5">
          <PendingChangesBanner 
            onDismiss={() => setShowPendingBanner(false)}
          />
        </div>
      )}
      <CustomSwitch
        checked={memoryEnabled}
        onCheckedChange={(checked) => {
          setMemoryEnabled(checked);
          setShowPendingBanner(true);
        }}
        label="Memory"
        labelTextClassName="text-lg"
      />

      <FormSection
        title="Memory Evaluation Guidance"
        description="Describe how your companion should decide what is worth remembering. We’ll transform this into a structured rubric and append a strict 1–10 scoring harness automatically."
      >
        <Textarea
          minHeight={140}
          value={derivedFormData.memoryEvaluationPrompt}
          onChange={(e) => handleInputChange('memoryEvaluationPrompt')(e.target.value)}
          placeholder={`Examples of useful guidance:\n• Prioritize stable personal facts (name, roles, preferences), goals and deadlines, commitments, rules/constraints.\n• Capture strong likes/dislikes, long-term projects, and nuanced feedback that should shape future replies.\n• De-emphasize transient chit-chat, generic Q&A, and ephemeral details.\n(We will apply a consistent 1–10 scoring rubric for you.)`}
        />
      </FormSection>

      {/**
       * Display core memories from DB (memories table) for reliability across reloads.
       * Fallback to config list if DB has none (e.g., before any core memories are added).
       */}
      <CoreMemoriesEditor
        items={coreMemories}
        onAdd={async (val) => {
          const text = (val || '').trim();
          if (!text) return;
          setFormData(prev => ({ ...prev, coreMemories: [...(prev.coreMemories || []), text] }));
          setShowPendingBanner(true);
          try {
            // Persist a corresponding memory row with high importance, system sender, and mark as core
            await createMemory.mutateAsync({ content: text, importance: 1.0, sender_type: 'system', is_core: true });
          } catch (e) { console.error('Failed to persist core memory item', e); }
        }}
        onUpdate={async (id, val) => {
          const text = (val || '').trim();
          if (!text) return;
          try {
            await updateMemory.mutateAsync({ memoryId: id, content: text, companionId: selectedCompanionId! });
          } catch (e) {
            console.error('Failed to update core memory item', e);
          }
        }}
        onDelete={async (id) => {
          try {
            await deleteMemory.mutateAsync({ memoryId: id, companionId: selectedCompanionId! });
          } catch (e) {
            console.error('Failed to delete core memory item', e);
          }
        }}
      />
    </div>
  );


  // Memoized computations
  const selectedCompanion = useMemo(() => 
    companions?.find(c => c.id === selectedCompanionId), 
    [companions, selectedCompanionId]
  );
  
  const companionName = selectedCompanion?.name || 'Loading...';
  const [optimisticName, setOptimisticName] = useState<string | null>(null);
  const displayName = optimisticName ?? companionName;
  const { mutateAsync: updateMeta } = useUpdateCompanionMeta();
  
  useEffect(() => {
    setIsHistoryOpen(false);
    setSelectedVersionId(null);
  }, [selectedCompanionId]);

  // Reset optimistic name when switching companions
  useEffect(() => {
    setOptimisticName(null);
  }, [selectedCompanionId]);
  
  const availableVoiceOptions = useMemo(() => 
    getVoiceOptionsForPopularChoice(derivedFormData.popularVoice),
    [derivedFormData.popularVoice, getVoiceOptionsForPopularChoice]
  );

  return (
    <div className="h-full flex flex-col">
      <ColumnNavbar
        title="Companion Controls"
        tabs={[...TABS]}
        activeTab={activeTab}
        onTabChange={setActiveTab}
        titleClassName="truncate"
        editableTitle
        onTitleSave={async (newTitle: string) => {
          if (!selectedCompanionId) return;
          const trimmed = newTitle.trim();
          if (!trimmed) return;
          try {
            // Optimistic UI: update immediately
            setOptimisticName(trimmed);
            await updateMeta({ id: selectedCompanionId, meta: { name: trimmed } });
          } catch (e) {
            console.error('Failed to update companion name', e);
          }
        }}
        rightSlot={(helpers) => (
          <CompanionHistoryMenu
            helpers={helpers}
            isOpen={isHistoryOpen}
            setIsOpen={setIsHistoryOpen}
            isDisabled={!selectedCompanionId}
            versions={companionVersions}
            loading={versionsLoading}
            error={versionsError}
            isApplying={isApplyingVersion}
            onRefresh={refetchVersions}
            onSelect={handleApplyVersion}
            selectedVersionId={selectedVersionId}
            selectedVersionLabel={selectedVersionLabel}
          />
        )}
      />

      {/* Save bar */}
      <div className="px-0 pt-3 pb-1 flex justify-end">
        <button
          className={`px-3 pb-1.5 pt-2 text-sm rounded ${hasUnsavedChanges && !isSaving ? 'bg-white/10 hover:bg-white/20' : 'bg-white/5 text-white/50 cursor-not-allowed'}`}
          disabled={!hasUnsavedChanges || isSaving}
          onClick={handleSaveAll}
        >
          {isSaving ? 'Saving…' : 'Save'}
        </button>
      </div>
      
      <div className="flex-1 py-1 overflow-y-auto" >
      {/* style={{
        scrollbarWidth: 'thin',
        scrollbarColor: 'rgba(255, 255, 255, 0.2) transparent',
        scrollbarGutter: 'stable'
      }} */}
        <style jsx>{`
          div::-webkit-scrollbar {
            width: 1px;
          }
          div::-webkit-scrollbar-track {
            background: transparent;
          }
          div::-webkit-scrollbar-thumb {
            background: rgba(255, 255, 255, 0.2);
            border-radius: 0;
          }
          div::-webkit-scrollbar-thumb:hover {
            background: rgba(255, 255, 255, 0.4);
          }
        `}</style>
        {activeTab === 'system-prompt' && renderSystemPromptTab()}
        {activeTab === 'voice' && renderVoiceTab()}
        {activeTab === 'memory' && renderMemoryTab()}
      </div>
    </div>
  );
}

interface CompanionHistoryMenuProps {
  helpers: {
    closeTabMenus: () => void;
    closeAllMenus: () => void;
    registerCloseHandler: (handler: () => void) => () => void;
    setMenuOpenState: (open: boolean) => void;
  };
  isOpen: boolean;
  setIsOpen: (open: boolean) => void;
  isDisabled: boolean;
  versions?: CompanionVersionSummary[];
  loading: boolean;
  error: unknown;
  isApplying: boolean;
  onRefresh: () => Promise<unknown> | unknown;
  onSelect: (version: CompanionVersionSummary) => Promise<void> | void;
  selectedVersionId: string | null;
  selectedVersionLabel: string | null;
}

function CompanionHistoryMenu({
  helpers,
  isOpen,
  setIsOpen,
  isDisabled,
  versions,
  loading,
  error,
  isApplying,
  onRefresh,
  onSelect,
  selectedVersionId,
  selectedVersionLabel,
}: CompanionHistoryMenuProps) {
  const { closeTabMenus, registerCloseHandler, setMenuOpenState } = helpers;
  const closeMenu = useCallback(() => {
    setIsOpen(false);
    setMenuOpenState(false);
  }, [setIsOpen, setMenuOpenState]);

  useEffect(() => registerCloseHandler(closeMenu), [closeMenu, registerCloseHandler]);

  useEffect(() => {
    setMenuOpenState(isOpen);
  }, [isOpen, setMenuOpenState]);

  const handleToggle = useCallback(() => {
    if (isDisabled) return;
    if (isOpen) {
      closeMenu();
    } else {
      closeTabMenus();
      setMenuOpenState(true);
      setIsOpen(true);
    }
  }, [closeMenu, closeTabMenus, isDisabled, isOpen, setIsOpen, setMenuOpenState]);

  const handleRefresh = useCallback(() => {
    void onRefresh();
  }, [onRefresh]);

  const errorMessage = useMemo(() => {
    if (!error) return null;
    if (error instanceof Error) return error.message;
    if (typeof error === 'string') return error;
    return 'Unable to load versions.';
  }, [error]);

  const buttonLabel = selectedVersionLabel ? `History (${selectedVersionLabel})` : 'History';
  const disableInteractions = isApplying;

  const formatTimestamp = useCallback((value: string) => {
    const parsed = new Date(value);
    if (Number.isNaN(parsed.getTime())) {
      return value;
    }
    return format(parsed, 'MMM d, yyyy h:mm a');
  }, []);

  return (
    <div className="relative">
      <button
        type="button"
        onClick={handleToggle}
        disabled={isDisabled}
        className={`flex items-center gap-1 text-sm transition-colors ${
          isDisabled ? 'text-white/30 cursor-not-allowed' : 'text-white/70 hover:text-white'
        }`}
      >
        <span>{buttonLabel}</span>
        <Icon name={isOpen ? 'chevron-up' : 'chevron-down'} size={12} className="text-white/60" />
      </button>
      {isOpen && (
        <div
          data-em-navbar-menu="open"
          className="absolute right-0 z-30 mt-2 w-[260px] rounded-md border border-white/10 bg-[#1f1f1f] shadow-xl"
        >
          <div className="px-3 pt-2 pb-1 text-xs uppercase tracking-wide text-white/40">Version history</div>
          {isApplying && (
            <div className="px-3 pb-1 text-xs text-white/50">Applying selected version…</div>
          )}
          <div className="max-h-64 overflow-y-auto py-1">
            {loading ? (
              <div className="px-3 py-2 text-sm text-white/60">Loading history…</div>
            ) : errorMessage ? (
              <div className="px-3 py-2 text-sm text-white/60 space-y-2">
                <div>{errorMessage}</div>
                <button
                  type="button"
                  className="text-xs text-white/60 hover:text-white"
                  onClick={handleRefresh}
                >
                  Retry
                </button>
              </div>
            ) : versions && versions.length > 0 ? (
              versions.map((version) => {
                const isActive = selectedVersionId === version.id;
                return (
                  <button
                    key={version.id}
                    type="button"
                    disabled={disableInteractions}
                    onClick={() => {
                      void onSelect(version);
                    }}
                    className={`w-full px-3 py-2 text-left text-sm transition-colors ${
                      isActive
                        ? 'bg-white/10 text-white'
                        : 'text-white/80 hover:text-white hover:bg-white/10'
                    } ${disableInteractions ? 'cursor-wait opacity-60' : ''}`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-medium">v{version.version_number}</span>
                      <span className="text-xs text-white/50">{formatTimestamp(version.created_at)}</span>
                    </div>
                    <div className="mt-1 text-xs leading-snug text-white/50">
                      {version.config.system_prompt.identity
                        || version.config.system_prompt.personality
                        || version.config.system_prompt.full_system_prompt
                        || 'No description provided.'}
                    </div>
                  </button>
                );
              })
            ) : (
              <div className="px-3 py-2 text-sm text-white/60">No saved versions yet.</div>
            )}
          </div>
          {!loading && !errorMessage && versions && versions.length > 0 && (
            <div className="border-t border-white/10 px-3 py-1.5">
              <button
                type="button"
                className="text-xs text-white/60 hover:text-white"
                onClick={handleRefresh}
                disabled={disableInteractions}
              >
                Refresh history
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function CoreMemoriesEditor({ items, onAdd, onUpdate, onDelete }: {
  items: MemoryItem[];
  onAdd: (val: string) => void;
  onUpdate: (id: string, val: string) => void;
  onDelete: (id: string) => void;
}) {
  const [draft, setDraft] = useState('');
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editingVal, setEditingVal] = useState('');

  return (
    <FormSection
      title="Core Memories"
      description="Add permanent, high-importance memories your companion should always consider."
    >
      <div className="space-y-2">
        <Textarea
          minHeight={60}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="e.g., The user values directness and privacy; always ask before storing sensitive info."
        />
        <div className="flex justify-end">
          <button
            className="px-3 pb-1.5 pt-2 text-sm rounded bg-white/10 hover:bg-white/20"
            onClick={() => { onAdd(draft); setDraft(''); }}
          >Add Core Memory</button>
        </div>

        {items.length > 0 && <div className="mt-3.5 h-px bg-white/10" />}
        <div className="space-y-2">
          {items.map((m) => {
            const isPending = Boolean(m.pending);
            return (
              <div key={m.id} className="flex items-start gap-3 p-2 rounded hover:bg-white/5">
                <div className="flex-1">
                  {editingId === m.id && !isPending ? (
                    <Textarea minHeight={60} value={editingVal} onChange={(e) => setEditingVal(e.target.value)} />
                  ) : (
                    <div className="text-sm text-white">{m.content}</div>
                  )}
                </div>
                <div className="flex items-center  gap-2 pt-1">
                  {isPending ? (
                    <div className="-translate-y-0.5 px-2 py-0.5 rounded-[4px] bg-[color:var(--color-brand-bg)]/70 text-[color:var(--color-brand-solid)]">
                      <span className="text-xs">Syncing...</span>
                    </div>
                  ) : editingId === m.id ? (
                    <>
                      <button className="text-xs px-2 py-1 rounded bg-white/10 hover:bg-white/20" onClick={() => { onUpdate(m.id, editingVal.trim()); setEditingId(null); setEditingVal(''); }}>Save</button>
                      <button className="text-xs px-2 py-1 rounded bg-white/5 hover:bg-white/10" onClick={() => { setEditingId(null); setEditingVal(''); }}>Cancel</button>
                    </>
                  ) : (
                    <>
                      <button
                        className="text-white/70 hover:text-white"
                        title="Edit"
                        onClick={() => {
                          if (isPending) return;
                          setEditingId(m.id);
                          setEditingVal(m.content);
                        }}
                      >
                        <Icon name="pencil" size={14} />
                      </button>
                      <button
                        className="text-white/70 hover:text-white"
                        title="Delete"
                        onClick={() => onDelete(m.id)}
                      >
                        <Icon name="trash" size={14} />
                      </button>
                    </>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </FormSection>
  );
}
