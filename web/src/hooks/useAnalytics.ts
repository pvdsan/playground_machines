'use client';

import { useState, useEffect, useCallback, useRef } from 'react';
import { useAuth } from '@clerk/nextjs';
import { apiClient, ConversationSummary, AnalyticsMessage, SystemPromptResponse } from '@/lib/api';
import { useQuery, useQueryClient, useMutation } from '@tanstack/react-query';
import { subscribeJobEvents } from '@/lib/sse';

// Hook for fetching conversations for a companion
export function useAnalyticsConversations(companionId: string | null) {
  const { getToken, isLoaded } = useAuth();
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const fetchConversations = useCallback(async () => {
    if (!companionId || !isLoaded) {
      setConversations([]);
      setError(null);
      return;
    }

    setLoading(true);
    setError(null);

    try {
      const token = await getToken(
        process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE
          ? { template: process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE }
          : undefined
      );
      const data = await apiClient.getAnalyticsConversations(companionId, token);
      setConversations(data);
    } catch (err) {
      const errorMessage = err instanceof Error ? err.message : 'Failed to fetch conversations';
      setError(errorMessage);
    } finally {
      setLoading(false);
    }
  }, [companionId, getToken, isLoaded]);

  useEffect(() => {
    fetchConversations();
  }, [fetchConversations]);

  return {
    conversations,
    loading,
    error,
    refetch: fetchConversations,
    deleteConversation: async (conversationId: string) => {
      try {
        const token = await getToken(
          process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE
            ? { template: process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE }
            : undefined
        );
        await apiClient.deleteAnalyticsConversation(conversationId, token);
        setConversations(prev => prev.filter(c => c.id !== conversationId));
      } catch (err) {
        const errorMessage = err instanceof Error ? err.message : 'Failed to delete conversation';
        setError(errorMessage);
        throw err;
      }
    }
  };
}

// Hook for fetching messages for a conversation
export function useAnalyticsMessages(
  conversationId: string | null,
  opts?: { view?: 'redacted' | 'original'; fallback?: boolean; enabled?: boolean }
) {
  const { getToken, isLoaded } = useAuth();
  const query = useQuery<AnalyticsMessage[], Error>({
    queryKey: ['analytics-messages', conversationId, opts?.view || 'original', !!opts?.fallback],
    enabled: (opts?.enabled ?? true) && !!conversationId && isLoaded,
    queryFn: async () => {
      const token = await getToken(
        process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE
          ? { template: process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE }
          : undefined
      );
      try {
        return await apiClient.getAnalyticsMessages(conversationId!, token, { view: opts?.view, fallback: opts?.fallback });
      } catch (err) {
        const msg = err instanceof Error ? err.message : String(err);
        // For redacted view, a 409 indicates privacy view not ready; treat as empty gracefully
        if ((opts?.view === 'redacted') && msg.includes(' 409')) {
          return [];
        }
        throw err as Error;
      }
    },
    staleTime: 60_000,
    refetchOnWindowFocus: true,
  });

  return {
    messages: query.data || [],
    loading: query.isLoading,
    error: query.error ? query.error.message : null,
    refetch: query.refetch,
  };
}

// Hook for fetching system prompt for a conversation
export function useAnalyticsSystemPrompt(conversationId: string | null) {
  const { getToken, isLoaded } = useAuth();
  const query = useQuery<SystemPromptResponse, Error>({
    queryKey: ['analytics-system-prompt', conversationId],
    enabled: !!conversationId && isLoaded,
    queryFn: async () => {
      const token = await getToken(
        process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE
          ? { template: process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE }
          : undefined
      );
      return apiClient.getAnalyticsSystemPrompt(conversationId!, token);
    },
    staleTime: 300_000,
  });

  return {
    systemPrompt: query.data?.system_prompt || null,
    loading: query.isLoading,
    error: query.error ? query.error.message : null,
    refetch: query.refetch
  };
}

// Privacy job status + compute hook using React Query + SSE
export function usePrivacyJob(conversationId: string | null) {
  const { getToken, isLoaded } = useAuth();
  const qc = useQueryClient();
  const controllerRef = useRef<AbortController | null>(null);

  const statusQuery = useQuery<{ status?: string; job_id?: string; stale: boolean; error?: string; enabled?: boolean; last_computed_at?: string }, Error>({
    queryKey: ['privacy-status', conversationId],
    enabled: !!conversationId && isLoaded,
    queryFn: async () => {
      const token = await getToken(
        process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE
          ? { template: process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE }
          : undefined
      );
      return apiClient.getPrivacyStatus(conversationId!, token);
    },
    staleTime: 2_000,
    refetchOnWindowFocus: true,
  });

  const computeMutation = useMutation<{ job_id: string }, Error, { force?: boolean; model?: string; provider?: string }>({
    mutationFn: async (body) => {
      const token = await getToken(
        process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE
          ? { template: process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE }
          : undefined
      );
      return apiClient.triggerPrivacyRedaction(conversationId!, body || {}, token);
    },
    onSuccess: async (data) => {
      // Subscribe to SSE and invalidate messages on completion
      const token = await getToken(
        process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE
          ? { template: process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE }
          : undefined
      );
      if (controllerRef.current) controllerRef.current.abort();
      controllerRef.current = new AbortController();
      subscribeJobEvents(`${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8100'}/api/analytics/jobs/${data.job_id}/events`, token || '', (evt) => {
        if (evt?.status && ['COMPLETED','FAILED','CANCELLED'].includes(evt.status)) {
          controllerRef.current?.abort();
          controllerRef.current = null;
          // Refresh privacy status and redacted messages
          qc.invalidateQueries({ queryKey: ['privacy-status', conversationId] });
          qc.invalidateQueries({ queryKey: ['analytics-messages', conversationId, 'redacted', false] });
          qc.invalidateQueries({ queryKey: ['analytics-messages', conversationId, 'redacted', true] });
        }
      }, controllerRef.current.signal).catch(() => {/* swallow SSE errors */});
    },
  });

  // Auto-subscribe to a running job discovered via status (covers refreshes)
  useEffect(() => {
    (async () => {
      if (!conversationId || !isLoaded) return;
      const status = statusQuery.data?.status;
      const jobId = statusQuery.data?.job_id;
      if (!jobId || !status || !['PENDING','RUNNING'].includes(status)) return;
      // already subscribed
      if (controllerRef.current) return;
      const token = await getToken(
        process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE
          ? { template: process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE }
          : undefined
      );
      controllerRef.current = new AbortController();
      subscribeJobEvents(`${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8100'}/api/analytics/jobs/${jobId}/events`, token || '', (evt) => {
        if (evt?.status && ['COMPLETED','FAILED','CANCELLED'].includes(evt.status)) {
          controllerRef.current?.abort();
          controllerRef.current = null;
          qc.invalidateQueries({ queryKey: ['privacy-status', conversationId] });
          qc.invalidateQueries({ queryKey: ['analytics-messages', conversationId, 'redacted', false] });
          qc.invalidateQueries({ queryKey: ['analytics-messages', conversationId, 'redacted', true] });
        }
      }, controllerRef.current.signal).catch(() => {/* swallow SSE errors */});
    })();
    // Cleanup on conversation change
    return () => {
      if (controllerRef.current) {
        controllerRef.current.abort();
        controllerRef.current = null;
      }
    };
  }, [conversationId, isLoaded, statusQuery.data?.status, statusQuery.data?.job_id, getToken, qc]);

  return {
    status: statusQuery.data?.status,
    stale: !!statusQuery.data?.stale,
    jobId: statusQuery.data?.job_id || null,
    enabled: !!statusQuery.data?.enabled,
    // Expose granular flags so UI can control when to show progress
    loadingStatus: statusQuery.isLoading,
    isComputing: computeMutation.isPending,
    isRunning: !!statusQuery.data?.status && (statusQuery.data?.status === 'PENDING' || statusQuery.data?.status === 'RUNNING'),
    error: statusQuery.error?.message || computeMutation.error?.message || null,
    compute: (opts?: { force?: boolean; model?: string; provider?: string }) => computeMutation.mutateAsync(opts || {}),
    refetch: () => statusQuery.refetch(),
    setEnabled: async (enabled: boolean) => {
      const token = await getToken(
        process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE
          ? { template: process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE }
          : undefined
      );
      await apiClient.togglePrivacyFlag(conversationId!, enabled, token);
      await qc.invalidateQueries({ queryKey: ['privacy-status', conversationId] });
    },
  };
}
