"use client";

import { useMemo, useState } from 'react';
import { useMemories, useSearchMemories, useUpdateMemory, useDeleteMemory } from '@/hooks/useMemories';
import type { MemoryItem } from '@/lib/types';
import Icon from '@/components/ui/icon';

export default function MemoriesTab({ companionId }: { companionId: string }) {

  const [q, setQ] = useState('');
  const [selectedUser, setSelectedUser] = useState<string>('');
  const { data: list = [], isLoading, isFetching, refetch } = useMemories(companionId, { limit: 500, order_by: 'created_at', order_dir: 'DESC' });
  const search = useSearchMemories(companionId);
  const update = useUpdateMemory();
  const del = useDeleteMemory();
  // free-entry user filter; no conversations dropdown

  const loading = (!q && (isLoading || isFetching)) || (q && search.isPending);

  const results: MemoryItem[] | null = useMemo(() => (q.trim() ? (search.data?.items || []) : null), [q, search.data?.items]);

  const rows = results ?? list;

  const runSearch = () => {
    const qq = q.trim();
    if (!qq) return;
    search.mutate({ query: qq, top_k: 100, min_saliency: 0.2, external_user_id: selectedUser || undefined });
  };

  return (
    <div className="flex-1 min-h-0 flex flex-col">
      {/* Search bar aligned to Conversations padding */}
      <div className="pb-2 pt-3 flex items-center gap-2">
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter') runSearch(); }}
          placeholder="Search memories"
          className="w-full md:w-80 px-3.5 pt-3 pb-2.5 rounded-full text-[12px] outline-none"
          style={{ backgroundColor: 'var(--color-gray-darker)', color: 'white', borderColor: 'var(--color-gray-dark)' }}
        />
        {/* External user filter (optional) */}
        <input
          value={selectedUser}
          onChange={(e) => setSelectedUser(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter') runSearch(); }}
          placeholder="(Optional) Filter by user external ID / UUID"
          className="w-full md:w-65 px-3.5 pt-3 pb-2.5 rounded-full text-[12px] outline-none"
          style={{ backgroundColor: 'var(--color-gray-darker)', color: 'white', borderColor: 'var(--color-gray-dark)' }}
        />
        <button className="px-3 py-2 text-sm text-white/80 hover:text-white" onClick={runSearch} title="Search">
          <Icon name="search" size={16} />
        </button>
      </div>
      <div className="pb-4 text-[11px] text-white/40">
        This search simulates exactly how your companion retrieves memory items during conversations.
      </div>

      {/* Table styled like LabelsTable */}
      <div className="relative w-full flex-1 min-h-0 memories-outer">
        <div className="w-full h-full overflow-auto ">
          {loading && (
            <div className="pointer-events-none absolute top-2 right-2 z-50">
              <span className="inline-block h-4 w-4 rounded-full border-2 border-white/40 border-t-transparent animate-spin" />
            </div>
          )}
          <table className="w-full text-sm text-white/80">
          <thead className="sticky top-0 bg-black border-b border-white/20">
            <tr>
              <th className="font-light pl-0 pr-3 py-2 text-left">Content</th>
              <th className="font-light px-3 py-2 text-left whitespace-nowrap">Importance</th>
              <th className="font-light px-3 py-2 text-left whitespace-nowrap">Core</th>
              <th className="font-light px-3 py-2 text-right"></th>
            </tr>
          </thead>
          <tbody>
            {(rows || []).length === 0 && !loading && (
              <tr><td className="pl-0 pr-3 py-4 text-white/50" colSpan={4}>No memories found.</td></tr>
            )}

            {/* Non-search view: top 5 core, divider, then top 5 non-core */}
            {!q && (rows || []).length > 0 && (
              <>
                {(rows || []).filter(m => m.is_core).slice(0, 5).map(m => (
                  <MemoryRow key={m.id} item={m} onSave={async (u) => { await update.mutateAsync({ memoryId: m.id, companionId, ...u }); refetch(); }} onDelete={async () => { await del.mutateAsync({ memoryId: m.id, companionId }); refetch(); }} />
                ))}
                {(rows || []).some(m => m.is_core) && (rows || []).some(m => !m.is_core) && (
                  <tr><td colSpan={4}><div className="h-px bg-white/10" /></td></tr>
                )}
                {(rows || []).filter(m => !m.is_core).slice(0, 5).map(m => (
                  <MemoryRow key={m.id} item={m} onSave={async (u) => { await update.mutateAsync({ memoryId: m.id, companionId, ...u }); refetch(); }} onDelete={async () => { await del.mutateAsync({ memoryId: m.id, companionId }); refetch(); }} />
                ))}
              </>
            )}

            {/* Search view: only matching core and non-core returned by server */}
            {!!q && (rows || []).map((m) => (
              <MemoryRow
                key={m.id}
                item={m}
                onSave={async (updates) => {
                  await update.mutateAsync({ memoryId: m.id, companionId, ...updates });
                  if (!q) refetch();
                }}
                onDelete={async () => {
                  await del.mutateAsync({ memoryId: m.id, companionId });
                  if (!q) refetch();
                }}
              />
            ))}
          </tbody>
        </table>
        </div>
      </div>
      <style jsx>{`
        .memories-outer { position: relative; }

        .memories-scroll::-webkit-scrollbar {
          width: 4px;
          height: 4px;
        }
        .memories-scroll::-webkit-scrollbar-track {
          background: transparent;
        }
        .memories-scroll::-webkit-scrollbar-thumb {
          background: rgba(255, 255, 255, 0.2);
          border-radius: 2px;
        }
        .memories-scroll::-webkit-scrollbar-thumb:hover {
          background: rgba(255, 255, 255, 0.35);
        }
        .memories-scroll {
          scrollbar-width: thin; /* Firefox */
          scrollbar-color: rgba(255, 255, 255, 0.2) transparent;
          scrollbar-gutter: stable; /* reserve only the inline-end gutter */
        }
      `}</style>
    </div>
  );
}

function MemoryRow({ item, onSave, onDelete }: { item: MemoryItem; onSave: (u: { importance?: number; commentary?: string }) => Promise<void>; onDelete: () => Promise<void> }) {
  const [editing, setEditing] = useState(false);
  const [importance, setImportance] = useState<number>(item.importance);
  const [commentary, setCommentary] = useState<string>(item.commentary || '');

  return (
    <tr className="hover:bg-white/5 border-b border-white/5 group">
      <td className="pl-0 pr-3 py-2 align-top">
        <div className="text-sm text-white">{item.content}</div>
        {item.score != null && (
          <div className="text-[10px] text-white/40 mt-1">score: {item.score?.toFixed(3)}</div>
        )}
        {(item.commentary && !editing) && (
          <div className="text-[10px] text-white/50 mt-1">{item.commentary}</div>
        )}
      </td>
      <td className="px-3 py-2 align-top">
        {editing ? (
          <input
            type="number"
            step="0.1"
            min={0}
            max={1}
            className="w-20 bg-black/30 border border-white/10 rounded px-2 py-1 text-sm outline-none focus:border-white/30"
            value={importance}
            onChange={(e) => setImportance(parseFloat(e.target.value || '0'))}
          />
        ) : (
          <div className="text-sm text-white/90">{item.importance.toFixed(2)}</div>
        )}
      </td>
      <td className="px-3 py-2 align-top text-white/70">{item.is_core ? 'true' : 'false'}</td>
      <td className="px-3 py-2 align-top text-right whitespace-nowrap">
        {editing ? (
          <>
            <button
              className="text-xs px-2 py-1 rounded bg-white/10 hover:bg-white/20"
              onClick={async () => { await onSave({ importance, commentary }); setEditing(false); }}
            >Save</button>
            <button className="text-xs px-2 py-1 rounded bg-white/5 hover:bg-white/10" onClick={() => setEditing(false)}>Cancel</button>
          </>
        ) : (
          <div className="flex items-center gap-2 opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 transition-opacity">
            <button className="text-white/70 hover:text-white" title="Edit" onClick={() => setEditing(true)}>
              <Icon name="pencil" size={14} />
            </button>
            <button className="text-white/70 hover:text-white" title="Delete" onClick={onDelete}>
              <Icon name="trash" size={14} />
            </button>
          </div>
        )}
      </td>
    </tr>
  );
}
