'use client';

import { useState, useEffect, useCallback, useMemo } from 'react';
import { useAuth } from '@clerk/nextjs';
import { apiClient } from '@/lib/api';
import { ConversationLabel } from '@/lib/types';
import { subscribeJobEvents } from '@/lib/sse';
import type { JobEvent } from '@/lib/sse';

export function useConversationLabels(companionId: string | null) {
  const { getToken, isLoaded } = useAuth();
  const [labels, setLabels] = useState<ConversationLabel[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [jobId, setJobId] = useState<string | null>(null);
  const [jobStatus, setJobStatus] = useState<{
    status: 'PENDING' | 'RUNNING' | 'COMPLETED' | 'FAILED' | 'CANCELLED' | null;
    processed: number;
    total: number;
    errors: number;
  }>({ status: null, processed: 0, total: 0, errors: 0 });
  const [analyzing, setAnalyzing] = useState(false);

  // Filters
  const [engagement, setEngagement] = useState<string[]>([]);
  const [risk, setRisk] = useState<string[]>([]);
  const [q, setQ] = useState<string>('');
  const [page, setPage] = useState<number>(0);
  const limit = 50;

  const fetchLabels = useCallback(async () => {
    if (!companionId || !isLoaded) {
      setLabels([]);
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
      const data = await apiClient.getConversationLabels(
        companionId,
        { limit, offset: page * limit, fast: true },
        token
      );
      const toTime = (value: string | null) => {
        if (!value) return 0;
        const t = new Date(value).getTime();
        return Number.isFinite(t) ? t : 0;
      };
      const sorted = [...data].sort((a, b) => {
        const aTime = toTime(a.last_message_at ?? a.started_at);
        const bTime = toTime(b.last_message_at ?? b.started_at);
        return bTime - aTime;
      });
      setLabels(sorted);
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to fetch labels';
      setError(msg);
    } finally {
      setLoading(false);
    }
  }, [companionId, getToken, isLoaded, page]);

  // Debounce fetch on page changes
  useEffect(() => {
    let t: NodeJS.Timeout | null = null;
    t = setTimeout(() => { void fetchLabels(); }, 200);
    return () => { if (t) clearTimeout(t); };
  }, [fetchLabels]);

  // Stream job updates via SSE (no polling)
  useEffect(() => {
    if (!jobId || !isLoaded) return;
    const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8100';
    const controller = new AbortController();

    const run = async () => {
      // Helper to merge partial SSE updates robustly
      const applyEvent = (evt: JobEvent) => {
        setJobStatus((prev) => {
          let nextStatus = prev.status;
          if (
            evt?.status === 'PENDING' ||
            evt?.status === 'RUNNING' ||
            evt?.status === 'COMPLETED' ||
            evt?.status === 'FAILED' ||
            evt?.status === 'CANCELLED'
          ) {
            nextStatus = evt.status;
          }
          const hasTotal = typeof evt?.total_conversations === 'number';
          const nextTotal = hasTotal ? evt.total_conversations : prev.total;
          const hasProc = typeof evt?.processed_count === 'number';
          const nextProcessed = hasTotal
            ? (hasProc ? evt.processed_count! : prev.processed)
            : ((prev.processed || 0) + (evt.processed_count ?? 0));
          const nextErrors = (typeof evt?.error_count === 'number') ? evt.error_count : prev.errors;
          return {
            status: nextStatus,
            processed: nextProcessed || 0,
            total: nextTotal || 0,
            errors: nextErrors || 0,
          };
        });
        if (evt?.status && ['COMPLETED', 'FAILED', 'CANCELLED'].includes(evt.status)) {
          setJobId(null);
          setAnalyzing(false);
          fetchLabels();
          controller.abort();
        }
      };

      try {
        const token = await getToken(
          process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE
            ? { template: process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE }
            : undefined
        );
        await subscribeJobEvents(`${API_BASE}/api/analytics/jobs/${jobId}/events`, token || '', applyEvent, controller.signal);
      } catch {
        // Fallback: poll job status periodically if SSE fails
        try {
          const token = await getToken(
            process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE
              ? { template: process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE }
              : undefined
          );
          let ticks = 0;
          const timer = setInterval(async () => {
            ticks += 1;
            try {
              const j = await apiClient.getLabelingJob(jobId, token);
              applyEvent({
                id: jobId!,
                status: j.status,
                total_conversations: j.total_conversations,
                processed_count: j.processed_count,
                error_count: j.error_count,
              });
              if (['COMPLETED', 'FAILED', 'CANCELLED'].includes(j.status)) {
                clearInterval(timer);
              }
            } catch {
              // ignore transient poll errors
            }
            if (ticks > 120) {
              clearInterval(timer);
              setAnalyzing(false);
            }
          }, 1500);
        } catch {
          setAnalyzing(false);
        }
      }
    };
    void run();
    return () => {
      controller.abort();
    };
  }, [jobId, isLoaded, getToken, fetchLabels]);

  // Note: We only fall back to short-term polling if SSE fails to establish.

  const triggerAnalyze = useCallback(async () => {
    if (!companionId || !isLoaded) return;
    try {
      setAnalyzing(true);
      const token = await getToken(
        process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE
          ? { template: process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE }
          : undefined
      );
      const res = await apiClient.triggerLabelingJob(
        companionId,
        { skip_existing: true },
        token
      );
      setJobId(res.job_id);
      setJobStatus({ status: 'PENDING', processed: 0, total: 0, errors: 0 });
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to start labeling job';
      setError(msg);
      setAnalyzing(false);
    }
  }, [companionId, getToken, isLoaded]);

  // Derived, client-side filtered labels for fast UX
  const filtered = useMemo(() => {
    const qLower = q.trim().toLowerCase();
    return labels.filter((r) => {
      if (engagement.length && (!r.engagement_label || !engagement.includes(r.engagement_label))) return false;
      if (risk.length && (!r.dependency_risk_label || !risk.includes(r.dependency_risk_label))) return false;
      if (qLower) {
        const user = (r.external_user_id || '').toLowerCase();
        if (!user.includes(qLower)) return false;
      }
      return true;
    });
  }, [labels, engagement, risk, q]);

  return {
    labels: filtered,
    loading,
    error,
    refetch: fetchLabels,
    triggerAnalyze,
    job: jobId ? { id: jobId, ...jobStatus } : null,
    analyzing,
    deleteConversation: async (conversationId: string) => {
      if (!isLoaded) return;
      try {
        const token = await getToken(
          process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE
            ? { template: process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE }
            : undefined
        );
        await apiClient.deleteAnalyticsConversation(conversationId, token);
        await fetchLabels();
      } catch (err) {
        const msg = err instanceof Error ? err.message : 'Failed to delete conversation';
        setError(msg);
        throw err;
      }
    },
    filters: {
      engagement,
      setEngagement,
      risk,
      setRisk,
      q,
      setQ,
    },
    pagination: {
      page,
      setPage,
      limit,
      hasNext: labels.length === limit,
      hasPrev: page > 0,
    }
  };
}
