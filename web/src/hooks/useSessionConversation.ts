/**
 * Hook for managing session-to-conversation lifecycle.
 * Handles the flow from voice sessions to text conversations based on the CONVERSATION_PERSISTENCE_PLAN.
 */

import { useState, useCallback } from 'react';
import { useAuth } from '@clerk/nextjs';

const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8100';

export type ConversationState = 'idle' | 'voice_active' | 'voice_ended' | 'text_active';

interface UseSessionConversationResult {
  currentConversationId: string | null;
  conversationState: ConversationState;
  startNewVoiceSession: () => Promise<void>;
  endVoiceSession: () => void;
  setConversationFromSession: (sessionId: string) => Promise<void>;
  setConversationDirect: (conversationId: string) => void;
  clearConversation: () => void;
  startTextMode: () => void;
}

export function useSessionConversation(): UseSessionConversationResult {
  const [currentConversationId, setCurrentConversationId] = useState<string | null>(null);
  const [conversationState, setConversationState] = useState<ConversationState>('idle');
  const { getToken } = useAuth();

  const startNewVoiceSession = useCallback(async () => {
    // When starting a new voice session, we don't immediately get a conversation ID
    // The conversation will be created when the WebSocket connects
    // We'll get the conversation ID after the voice session ends
    console.log('[SESSION_CONVERSATION] Starting new voice session');
    setConversationState('voice_active');
    setCurrentConversationId(null); // Will be set later when voice session ends
  }, []);

  const endVoiceSession = useCallback(() => {
    // When voice session ends, we transition to voice_ended state
    // The conversation ID should be available now for text continuation
    console.log('[SESSION_CONVERSATION] Ending voice session');
    setConversationState('voice_ended');
  }, []);

  const setConversationFromSession = useCallback(async (sessionId: string) => {
    if (!sessionId) {
      console.log('[SESSION_CONVERSATION] No session ID provided');
      return;
    }

    console.log('[SESSION_CONVERSATION] Looking up conversation for session:', sessionId);

    try {
      // Look up the conversation created for this session
      const token = await getToken(
        process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE
          ? { template: process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE }
          : undefined
      );
      const response = await fetch(`${API_BASE}/conversations/by-session/${sessionId}` , {
        headers: {
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
      });
      
      console.log('[SESSION_CONVERSATION] API response status:', response.status);
      
      if (response.ok) {
        const conversationData = await response.json();
        console.log('[SESSION_CONVERSATION] API response data:', conversationData);
        
        if (conversationData && conversationData.id) {
          console.log('[SESSION_CONVERSATION] Found conversation:', conversationData.id);
          setCurrentConversationId(conversationData.id);
          setConversationState('voice_ended');
        } else {
          console.log('[SESSION_CONVERSATION] No conversation found in response');
          setConversationState('idle');
        }
      } else {
        const errorText = await response.text();
        console.log('[SESSION_CONVERSATION] API error:', response.status, errorText);
        setConversationState('idle');
      }
    } catch (error) {
      console.error('[SESSION_CONVERSATION] Error looking up conversation:', error);
      setConversationState('idle');
    }
  }, [getToken]);

  const setConversationDirect = useCallback((conversationId: string) => {
    console.log('[SESSION_CONVERSATION] Setting conversation directly:', conversationId);
    setCurrentConversationId(conversationId);
    setConversationState('text_active');
  }, []);

  const startTextMode = useCallback(() => {
    console.log('[SESSION_CONVERSATION] Starting text mode:', {
      conversationState,
      currentConversationId
    });
    if (currentConversationId) {
      console.log('[SESSION_CONVERSATION] Setting state to text_active');
      setConversationState('text_active');
    } else {
      console.log('[SESSION_CONVERSATION] Cannot start text mode - no conversation ID');
    }
  }, [conversationState, currentConversationId]);

  const clearConversation = useCallback(() => {
    setCurrentConversationId(null);
    setConversationState('idle');
  }, []);

  return {
    currentConversationId,
    conversationState,
    startNewVoiceSession,
    endVoiceSession,
    setConversationFromSession,
    setConversationDirect,
    clearConversation,
    startTextMode
  };
}
