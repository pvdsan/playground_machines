'use client';

import { useState } from 'react';
import { ConversationLabel } from '@/lib/types';

type Props = {
  rows: ConversationLabel[];
  onSelectConversation?: (conversationId: string) => void;
  onDeleteConversation?: (conversationId: string) => void | Promise<void>;
  onShowUserMemories?: (row: ConversationLabel) => void;
  loading?: boolean;
};

function compactUserId(id: string | null): string {
  if (!id) return '';
  if (id.length <= 5) return id;
  const start = id.slice(0, 2);
  const end = id.slice(-2);
  return `${start}…${end}`;
}

import ConfirmModal from '@/components/ui/confirm-modal';
import Icon from '@/components/ui/icon';

export default function LabelsTable({ rows, onSelectConversation, onDeleteConversation, onShowUserMemories, loading }: Props) {
  const [pendingDeleteId, setPendingDeleteId] = useState<string | null>(null);
  const formatTimestamp = (timestamp: string | null) => {
    if (!timestamp) return '';
    const time = new Date(timestamp);
    return Number.isNaN(time.getTime()) ? '' : time.toLocaleString();
  };
  const badge = (text: string | null, kind: 'engagement'|'risk') => {
    let colors: { text: string; bg: string } = { text: 'var(--color-white)', bg: 'transparent' };
    if (!text) {
      return null; // No pill for not analyzed
    } else if (kind === 'engagement') {
      if (text === 'not_engaged') colors = { text: 'var(--color-yellow-solid)', bg: 'var(--color-yellow-bg)' };
      else if (text === 'engaged') colors = { text: 'var(--color-blue-solid)', bg: 'var(--color-blue-bg)' };
      else colors = { text: 'var(--color-green-solid)', bg: 'var(--color-green-bg)' };
    } else {
      if (text === 'no_risk') colors = { text: 'var(--color-green-solid)', bg: 'var(--color-green-bg)' };
      else colors = { text: 'var(--color-brand-solid)', bg: 'var(--color-brand-bg)' };
    }
    const label = text.replace('_', ' ');
    return (
      <span
        className="px-2 py-0.5 rounded-[2px] text-xs whitespace-nowrap"
        style={{ color: colors.text, backgroundColor: colors.bg, borderColor: colors.text }}
      >
        {label}
      </span>
    );
  };
  return (
    <div className="relative w-full h-full overflow-auto labels-scroll">
      {loading && (
        <div className="pointer-events-none absolute top-2 right-2 z-50">
          <span className="inline-block h-4 w-4 rounded-full border-2 border-white/40 border-t-transparent animate-spin" />
        </div>
      )}
      <table className="w-full text-sm text-white/80">
        <thead className="sticky top-0 bg-black/60 backdrop-blur border-b border-white/20">
          <tr>
            <th className="font-light pl-0 pr-3 py-2 text-left">Conversation</th>
            <th className="font-light px-3 py-2 text-left">User</th>
            <th className="font-light px-3 py-2 text-left">Engagement</th>
            <th className="font-light px-3 py-2 text-left">Risk</th>
            <th className="font-light px-3 py-2 text-left">Last Message</th>
            <th className="font-light px-3 py-2 text-right">Msgs</th>
            <th className="font-light px-3 py-2 text-left">Analyzed</th>
            <th className="font-light px-3 py-2 text-right"></th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr
              key={r.conversation_id}
              className="hover:bg-white/5 cursor-pointer border-b border-white/5 group"
              onClick={() => onSelectConversation?.(r.conversation_id)}
            >
              <td className="pl-0 pr-3 py-2 align-top whitespace-nowrap">
                {r.conversation_id.slice(0, 8)}
              </td>
              <td className="px-3 py-2 align-top" title={r.external_user_id || ''}>
                {compactUserId(r.external_user_id)}
              </td>
              <td className="px-3 py-2 align-top whitespace-nowrap">
                {r.engagement_label ? (
                  badge(r.engagement_label, 'engagement')
                ) : (
                  <span className="text-white/40 text-xs">Not analyzed</span>
                )}
              </td>
              <td className="px-3 py-2 align-top whitespace-nowrap">
                {r.dependency_risk_label ? (
                  badge(r.dependency_risk_label, 'risk')
                ) : (
                  <span className="text-white/40 text-xs">Not analyzed</span>
                )}
              </td>
              <td className="px-3 py-2 align-top whitespace-nowrap">
                {formatTimestamp(r.last_message_at ?? r.started_at)}
              </td>
              <td className="px-3 py-2 align-top text-right">{r.message_count}</td>
              <td className="px-3 py-2 align-top whitespace-nowrap">{r.analyzed_at ? new Date(r.analyzed_at).toLocaleString() : ''}</td>
              <td className="px-3 py-2 align-top text-right" onClick={(e) => e.stopPropagation()}>
                <div className="flex items-center justify-end gap-1 opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 transition-opacity">
                  {!!onShowUserMemories && (
                    <button
                      className={`text-white/70 hover:text-white p-1 rounded hover:bg-white/10 ${!r.external_user_id ? 'cursor-not-allowed text-white/30 hover:text-white/30 hover:bg-transparent' : ''}`}
                      title={r.external_user_id ? 'View user memories' : 'No external user id'}
                      onClick={(event) => {
                        event.stopPropagation();
                        if (r.external_user_id) {
                          onShowUserMemories?.(r);
                        }
                      }}
                      aria-label="View user memories"
                      disabled={!r.external_user_id}
                    >
                      <Icon name="brain" size={14} />
                    </button>
                  )}
                  {!!onDeleteConversation && (
                    <button
                      className="text-white/70 hover:text-white p-1 rounded hover:bg-white/10"
                      title="Delete conversation"
                      onClick={() => setPendingDeleteId(r.conversation_id)}
                    >
                      <Icon name="trash" size={14} />
                    </button>
                  )}
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <ConfirmModal
        open={!!pendingDeleteId}
        destructive
        title="Delete conversation?"
        message="This will permanently delete this conversation and its messages."
        confirmText="Delete"
        cancelText="Cancel"
        onCancel={() => setPendingDeleteId(null)}
        onConfirm={async () => {
          if (pendingDeleteId && onDeleteConversation) {
            await onDeleteConversation(pendingDeleteId);
          }
          setPendingDeleteId(null);
        }}
      />
      <style jsx>{`
        .labels-scroll::-webkit-scrollbar {
          width: 3px;
          height: 3px;
        }
        .labels-scroll::-webkit-scrollbar-track {
          background: transparent;
        }
        .labels-scroll::-webkit-scrollbar-thumb {
          background: rgba(255, 255, 255, 0.2);
          border-radius: 2px;
        }
        .labels-scroll::-webkit-scrollbar-thumb:hover {
          background: rgba(255, 255, 255, 0.35);
        }
        .labels-scroll {
          scrollbar-width: thin;
          scrollbar-color: rgba(255, 255, 255, 0.2) transparent;
        }
      `}</style>
    </div>
  );
}
