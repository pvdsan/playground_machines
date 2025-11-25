"use client";

import Icon from '@/components/ui/icon';
import type { MemoryItem, UserAnalyticsSummary } from '@/lib/types';

type SummaryLike = Pick<UserAnalyticsSummary, 'session_count' | 'total_message_count'>;

type Props = {
  externalUserId: string;
  companionName?: string;
  memories: MemoryItem[];
  totalMemories: number;
  summary: UserAnalyticsSummary | null;
  fallbackSummary: SummaryLike | null;
  loading: boolean;
  fetching: boolean;
  error: string | null;
  page: number;
  pageSize: number;
  onPageChange: (page: number) => void;
  onClose: () => void;
  onRefresh?: () => void;
};

function formatDate(value: string | null | undefined) {
  if (!value) return '';
  const dt = new Date(value);
  if (Number.isNaN(dt.getTime())) return '';
  return dt.toLocaleString();
}

export default function UserMemoriesPanel({
  externalUserId,
  companionName,
  memories,
  totalMemories,
  summary,
  fallbackSummary,
  loading,
  fetching,
  error,
  page,
  pageSize,
  onPageChange,
  onClose,
  onRefresh,
}: Props) {
  const derivedSessionCount = summary?.session_count ?? fallbackSummary?.session_count ?? 0;
  const derivedMessageCount = summary?.total_message_count ?? fallbackSummary?.total_message_count ?? 0;
  const totalPages = Math.max(1, Math.ceil(Math.max(totalMemories, 1) / pageSize));
  const currentPage = Math.min(page + 1, totalPages);
  const hasRows = memories.length > 0;
  const rawStart = hasRows ? page * pageSize + 1 : 0;
  const rawEnd = hasRows ? rawStart + memories.length - 1 : 0;
  const rangeStart = hasRows ? Math.min(totalMemories, rawStart) : 0;
  const rangeEnd = hasRows ? Math.min(totalMemories, rawEnd) : 0;

  return (
    <div className="flex h-full min-h-0 flex-col border-l border-white/20 bg-black/95">
      <div className="flex items-start justify-between px-4 pt-4 pb-3 border-b border-white/10">
        <div>
          <div className="text-xs uppercase tracking-wide text-white/40">User&apos;s Memories</div>
          <div className="text-base text-white font-medium break-all">
            {externalUserId}
          </div>
          {companionName && (
            <div className="text-xs text-white/40 mt-1">{companionName}</div>
          )}
        </div>
        <div className="flex items-center gap-2">
          {onRefresh && (
            <button
              className="p-1.5 rounded hover:bg-white/10 text-white/70 hover:text-white"
              onClick={onRefresh}
              aria-label="Refresh user memories"
            >
              <Icon name="restart" size={14} />
            </button>
          )}
          <button
            className="p-1.5 rounded hover:bg-white/10 text-white/70 hover:text-white"
            onClick={onClose}
            aria-label="Close user memories panel"
          >
            <Icon name="x" size={16} />
          </button>
        </div>
      </div>

      <div className="px-4 py-3 border-b border-white/10">
        <div className="grid grid-cols-2 gap-y-1 gap-x-3 text-sm">
          <div className="text-white/50">Memory count</div>
          <div className="text-white/90 text-right">{loading && !fetching ? '—' : totalMemories}</div>
          <div className="text-white/50">Session count</div>
          <div className="text-white/90 text-right">{loading && !fetching ? '—' : derivedSessionCount}</div>
          <div className="text-white/50">Total message count</div>
          <div className="text-white/90 text-right">{loading && !fetching ? '—' : derivedMessageCount}</div>
        </div>
      </div>

      {error && (
        <div className="px-4 py-3 text-sm text-red-400 border-b border-white/10">{error}</div>
      )}

      <div className="relative flex-1 min-h-0">
        {loading ? (
          <div className="absolute inset-0 flex items-center justify-center text-white/60 text-sm">
            Loading memories…
          </div>
        ) : memories.length === 0 ? (
          <div className="absolute inset-0 flex items-center justify-center text-white/60 text-sm">
            No memories recorded for this user.
          </div>
        ) : (
          <div className="h-full overflow-auto">
            {fetching && (
              <div className="pointer-events-none absolute top-3 right-4">
                <span className="inline-block h-4 w-4 rounded-full border-2 border-white/40 border-t-transparent animate-spin" />
              </div>
            )}
            <table className="w-full text-sm text-white/80">
              <thead className="sticky top-0 bg-black border-b border-white/10">
                <tr>
                  <th className="font-light px-4 py-2 text-left">Content</th>
                  <th className="font-light px-2 py-2 text-left whitespace-nowrap">Created</th>
                  <th className="font-light px-2 py-2 text-left whitespace-nowrap">Importance</th>
                </tr>
              </thead>
              <tbody>
                {memories.map((memory) => (
                  <tr key={memory.id} className="border-b border-white/5">
                    <td className="px-4 py-2 align-top text-white">
                      <div className="text-sm leading-relaxed whitespace-pre-wrap break-words">{memory.content}</div>
                      {memory.commentary && (
                        <div className="mt-1 text-[11px] text-white/40">{memory.commentary}</div>
                      )}
                    </td>
                    <td className="px-2 py-2 align-top text-xs text-white/70 whitespace-nowrap">{formatDate(memory.created_at)}</td>
                    <td className="px-2 py-2 align-top text-xs text-white/80">{memory.importance?.toFixed?.(2) ?? ''}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className="flex items-center justify-between px-4 py-3 border-t border-white/10 text-xs text-white/60">
        <div>
          {totalMemories > 0 && memories.length > 0
            ? `Showing ${rangeStart}-${rangeEnd} of ${totalMemories}`
            : `Page ${currentPage} of ${totalPages}`}
        </div>
        <div className="flex items-center gap-2">
          <button
            className={`px-2 py-1 rounded ${page > 0 ? 'hover:bg-white/10' : 'cursor-not-allowed text-white/30'}`}
            onClick={() => page > 0 && onPageChange(page - 1)}
            disabled={page <= 0}
          >
            Prev
          </button>
          <button
            className={`px-2 py-1 rounded ${(page + 1) < totalPages ? 'hover:bg-white/10' : 'cursor-not-allowed text-white/30'}`}
            onClick={() => (page + 1) < totalPages && onPageChange(page + 1)}
            disabled={(page + 1) >= totalPages}
          >
            Next
          </button>
        </div>
      </div>
    </div>
  );
}
