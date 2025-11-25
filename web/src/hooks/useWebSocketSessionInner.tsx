'use client';

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { useAuth } from '@clerk/nextjs';
import { useWebSocketAudio } from './useWebSocketAudio';

// Types matching the server-side configuration
export type PipelineType = 'openai-realtime' | 'stt-llm-tts';
export type STTProvider = 'openai' | 'elevenlabs' | 'cartesia' | 'ultravox' | 'deepgram';
export type LLMProvider =
  | 'openai-gpt4o'
  | 'openai-gpt4o-mini'
  | 'claude-sonnet-3.7'
  | 'claude-sonnet-3.5'
  | 'claude-sonnet-4'
  | 'claude-sonnet-4.5'
  | 'gemini'
  | 'gemini-2.5-flash'
  | 'local-vllm-qwen'
  | 'moonshot-kimi-k2';
export type TTSProvider = 'openai' | 'elevenlabs' | 'cartesia';

export interface VoiceConfig {
  pipeline_type: PipelineType;
  voice_name?: string; // Voice name only - server handles ID mapping
  stt_provider?: STTProvider;
  llm_provider?: LLMProvider;
  tts_provider?: TTSProvider;
  temperature?: number;
  realtimeModel?: string;
}

export interface SessionConfig {
  systemPrompt: string;
  companionId: string;
  voiceConfig: VoiceConfig;
  // Optional stable builder test user id to scope memories across refresh
  clientExternalUserId?: string;
}

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8100';

const DEFAULT_CONFIG: SessionConfig = {
  systemPrompt:
    'You are a helpful and friendly companion. Keep your responses conversational and engaging.',
  companionId: '',
  voiceConfig: {
    pipeline_type: 'openai-realtime',
    voice_name: 'alloy',
    temperature: 0.7,
    realtimeModel: 'gpt-4o-realtime-preview-2025-06-03',
  },
};

interface ConnectionState {
  isConnected: boolean;
  isConnecting: boolean;
  isPaused: boolean;
}

interface WebSocketSessionContextValue {
  isConnected: boolean;
  isConnecting: boolean;
  isPaused: boolean;
  isRecording: boolean;
  config: SessionConfig;
  setConfig: (partial: Partial<SessionConfig>) => void;
  toggleSession: () => void;
  startSession: (override?: Partial<SessionConfig>) => Promise<void>;
  stopSession: () => Promise<void>;
  pauseSession: () => Promise<void>;
  resumeSession: () => Promise<void>;
  sessionId: string | null;
  lastSessionId: string | null;
}

const WebSocketSessionContext = createContext<WebSocketSessionContextValue | null>(null);

function useConnectionState(initial: ConnectionState) {
  const [state, setState] = useState<ConnectionState>(initial);
  const stateRef = useRef(state);

  useEffect(() => {
    stateRef.current = state;
  }, [state]);

  const update = useCallback((updates: Partial<ConnectionState>) => {
    setState(prev => {
      const next: ConnectionState = {
        isConnected: updates.isConnected ?? prev.isConnected,
        isConnecting: updates.isConnecting ?? prev.isConnecting,
        isPaused: updates.isPaused ?? prev.isPaused,
      };
      if (
        next.isConnected === prev.isConnected &&
        next.isConnecting === prev.isConnecting &&
        next.isPaused === prev.isPaused
      ) {
        return prev;
      }
      return next;
    });
  }, []);

  return { state, stateRef, update };
}

export function WebSocketSessionProvider({ children }: { children: ReactNode }) {
  const [config, setConfigState] = useState<SessionConfig>(DEFAULT_CONFIG);
  const configRef = useRef(config);
  useEffect(() => {
    configRef.current = config;
  }, [config]);

  const { state: connectionState, stateRef: connectionStateRef, update: updateConnectionState } =
    useConnectionState({ isConnected: false, isConnecting: false, isPaused: false });

  const {
    initializeAudio,
    startRecording,
    stopRecording,
    playAudio,
    cleanup: cleanupAudio,
    isInitialized: audioInitialized,
    isRecording,
  } = useWebSocketAudio();

  const [sessionId, setSessionId] = useState<string | null>(null);
  const [lastSessionId, setLastSessionId] = useState<string | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const { getToken } = useAuth();

  const setConfig = useCallback((partial: Partial<SessionConfig>) => {
    setConfigState(prev => {
      const nextVoice = partial.voiceConfig
        ? { ...prev.voiceConfig, ...partial.voiceConfig }
        : prev.voiceConfig;
      const next: SessionConfig = {
        ...prev,
        ...partial,
        voiceConfig: nextVoice,
      };
      const unchanged =
        next.systemPrompt === prev.systemPrompt &&
        next.companionId === prev.companionId &&
        next.clientExternalUserId === prev.clientExternalUserId &&
        JSON.stringify(next.voiceConfig) === JSON.stringify(prev.voiceConfig);
      if (unchanged) {
        return prev;
      }
      return next;
    });
  }, []);

  const startWebSocketSession = useCallback(
    async (effectiveConfig: SessionConfig) => {
      if (!effectiveConfig.companionId) {
        throw new Error('Companion ID is required to start a session');
      }

      const voiceName = effectiveConfig.voiceConfig.voice_name || 'alloy';

      const payload: Record<string, unknown> = {
        systemPrompt: effectiveConfig.systemPrompt,
        companionId: effectiveConfig.companionId,
        voiceConfig: effectiveConfig.voiceConfig,
        voice: voiceName,
      };
      if (effectiveConfig.clientExternalUserId) {
        payload.clientExternalUserId = effectiveConfig.clientExternalUserId;
      }

      console.log('[WEBSOCKET_SESSION] Sending payload to server:', JSON.stringify(payload, null, 2));

      const token = await getToken(
        process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE
          ? { template: process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE }
          : undefined
      );
      const response = await fetch(`${API_BASE}/sessions/`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify(payload),
      });

      if (!response.ok) {
        const errorText = await response.text();
        throw new Error(`Failed to create WebSocket session: ${response.status} - ${errorText}`);
      }

      const { id, ws_url } = await response.json();
      console.log('[WEBSOCKET_SESSION] Session created:', id);
      setSessionId(id);
      setLastSessionId(id);

      const ws = new WebSocket(ws_url);
      ws.binaryType = 'arraybuffer';
      wsRef.current = ws;

      ws.onopen = async () => {
        try {
          await initializeAudio(effectiveConfig.voiceConfig.pipeline_type);
          await startRecording((pcm: Int16Array) => {
            if (ws.readyState === WebSocket.OPEN && pcm?.length) {
              ws.send(pcm.buffer);
            }
          });
          updateConnectionState({ isConnected: true, isConnecting: false, isPaused: false });
        } catch (audioError) {
          console.error('[WEBSOCKET_SESSION] Audio initialization/recording failed:', audioError);
          ws.close();
          updateConnectionState({ isConnected: false, isConnecting: false, isPaused: false });
        }
      };

      ws.onmessage = event => {
        if (event.data instanceof ArrayBuffer) {
          playAudio(new Int16Array(event.data));
        }
      };

      ws.onerror = () => {
        updateConnectionState({ isConnected: false, isConnecting: false, isPaused: false });
      };

      ws.onclose = () => {
        updateConnectionState({ isConnected: false, isConnecting: false, isPaused: false });
      };
    },
    [getToken, initializeAudio, startRecording, playAudio, updateConnectionState]
  );

  const startSession = useCallback(
    async (override?: Partial<SessionConfig>) => {
      const currentConfig = configRef.current;
      const effectiveConfig = {
        ...currentConfig,
        ...override,
        voiceConfig: {
          ...currentConfig.voiceConfig,
          ...(override?.voiceConfig || {}),
        },
      };

      updateConnectionState({ isConnecting: true, isPaused: false });

      try {
        if (!audioInitialized) {
          await initializeAudio(effectiveConfig.voiceConfig.pipeline_type);
        }

        await startWebSocketSession(effectiveConfig);
      } catch (err) {
        console.error('[WEBSOCKET_SESSION] Error starting session:', err);
        updateConnectionState({ isConnecting: false });
        throw err;
      }
    },
    [audioInitialized, initializeAudio, startWebSocketSession, updateConnectionState]
  );

  const stopSession = useCallback(async () => {
    console.log('[WEBSOCKET_SESSION] Stopping session. Current sessionId:', sessionId);
    updateConnectionState({ isConnecting: false, isPaused: false });

    try {
      stopRecording();

      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }

      try {
        cleanupAudio();
      } catch {
        // noop
      }
    } finally {
      console.log('[WEBSOCKET_SESSION] Session stopped. Clearing current sessionId, keeping lastSessionId:', lastSessionId);
      setSessionId(null);
      updateConnectionState({ isConnected: false, isPaused: false });
    }
  }, [cleanupAudio, lastSessionId, sessionId, stopRecording, updateConnectionState]);

  const pauseSession = useCallback(async () => {
    const current = connectionStateRef.current;
    if (current.isConnected && !current.isPaused) {
      console.log('[WEBSOCKET_SESSION] Pausing session');
      stopRecording();
      updateConnectionState({ isPaused: true });
    } else {
      console.log('[WEBSOCKET_SESSION] Cannot pause - already paused or not connected', {
        isConnected: current.isConnected,
        isPaused: current.isPaused,
      });
    }
  }, [stopRecording, updateConnectionState, connectionStateRef]);

  const resumeSession = useCallback(async () => {
    const current = connectionStateRef.current;
    if (current.isConnected && current.isPaused && wsRef.current) {
      console.log('[WEBSOCKET_SESSION] Resuming session');
      try {
        if (!audioInitialized) {
          await initializeAudio(configRef.current.voiceConfig.pipeline_type);
        }
        await startRecording((pcm: Int16Array) => {
          if (wsRef.current?.readyState === WebSocket.OPEN && pcm?.length) {
            wsRef.current.send(pcm.buffer);
          }
        });
        updateConnectionState({ isPaused: false });
      } catch (error) {
        console.error('[WEBSOCKET_SESSION] Error resuming session:', error);
      }
    } else {
      console.log('[WEBSOCKET_SESSION] Cannot resume - not paused or not connected', {
        isConnected: current.isConnected,
        isPaused: current.isPaused,
        hasWebSocket: !!wsRef.current,
      });
    }
  }, [audioInitialized, initializeAudio, startRecording, updateConnectionState, connectionStateRef]);

  const toggleSession = useCallback(() => {
    const current = connectionStateRef.current;
    if (current.isConnected || current.isConnecting) {
      void stopSession();
    } else {
      void startSession();
    }
  }, [startSession, stopSession, connectionStateRef]);

  useEffect(() => {
    return () => {
      stopRecording();
      cleanupAudio();

      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const value = useMemo<WebSocketSessionContextValue>(
    () => ({
      isConnected: connectionState.isConnected,
      isConnecting: connectionState.isConnecting,
      isPaused: connectionState.isPaused,
      isRecording,
      config,
      setConfig,
      toggleSession,
      startSession,
      stopSession,
      pauseSession,
      resumeSession,
      sessionId,
      lastSessionId,
    }),
    [
      connectionState.isConnected,
      connectionState.isConnecting,
      connectionState.isPaused,
      isRecording,
      config,
      setConfig,
      toggleSession,
      startSession,
      stopSession,
      pauseSession,
      resumeSession,
      sessionId,
      lastSessionId,
    ]
  );

  return (
    <WebSocketSessionContext.Provider value={value}>
      {children}
    </WebSocketSessionContext.Provider>
  );
}

export function useWebSocketSession(): WebSocketSessionContextValue {
  const context = useContext(WebSocketSessionContext);
  if (!context) {
    throw new Error('useWebSocketSession must be used within a WebSocketSessionProvider');
  }
  return context;
}
