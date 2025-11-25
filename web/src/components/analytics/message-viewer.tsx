'use client';

import Icon from '@/components/ui/icon';
import { AnalyticsMessage } from '@/lib/types';

interface ConversationSummaryInfo {
  conversationId: string;
  externalUserId: string | null;
  messageCount: number;
  lastMessageAt: string | null;
}

interface MessageViewerProps {
  messages: AnalyticsMessage[];
  selectedMessageId: string | null;
  onMessageSelect: (messageId: string) => void;
  loading: boolean;
  error: string | null;
  computing?: boolean;
  conversationSummary?: ConversationSummaryInfo | null;
  showSummaryCard?: boolean;
}

export default function MessageViewer({
  messages,
  selectedMessageId,
  onMessageSelect,
  loading,
  error,
  computing,
  conversationSummary,
  showSummaryCard = false,
}: MessageViewerProps) {
  if (computing) {
    return (
      <div className="h-full flex items-center justify-center">
        <div className="text-white/60">Computing redactions…</div>
      </div>
    );
  }
  if (loading) {
    return (
      <div className="h-full flex items-center justify-center">
        <div className="text-white/60">Loading messages...</div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="h-full flex items-center justify-center p-4">
        <div className="text-red-400 text-sm text-center">{error}</div>
      </div>
    );
  }

  const summary = showSummaryCard && conversationSummary ? conversationSummary : null;
  const visibleMessages = messages.filter((message) => {
    if (!message) return false;
    if (typeof (message as unknown as { role?: unknown }).role !== 'string') return false;
    return message.role !== 'system';
  });
  const hasMessages = visibleMessages.length > 0;

  const formatLastMessage = (timestamp: string | null) => {
    if (!timestamp) return '—';
    const date = new Date(timestamp);
    if (Number.isNaN(date.getTime())) return '—';
    try {
      return new Intl.DateTimeFormat('en-US', {
        timeZone: 'America/Los_Angeles',
        month: 'short',
        day: 'numeric',
        year: 'numeric',
        hour: 'numeric',
        minute: '2-digit',
      }).format(date);
    } catch {
      return date.toLocaleString('en-US', {
        month: 'short',
        day: 'numeric',
        year: 'numeric',
        hour: 'numeric',
        minute: '2-digit',
      });
    }
  };

  const emptyStateText = conversationSummary
    ? 'No messages yet for this conversation'
    : 'Select a conversation to view messages';

  const messageCountLabel = summary
    ? Number.isFinite(summary.messageCount)
      ? `${summary.messageCount} ${summary.messageCount === 1 ? 'message' : 'messages'}`
      : '—'
    : '—';

  const lastMessageLabel = summary ? formatLastMessage(summary.lastMessageAt) : '—';

  return (
    <div className="h-full flex flex-col">
      {/* Add subtle horizontal padding so hover borders/rings are not clipped by parent overflow */}
      <div className="flex-1 overflow-y-auto py-2 ">
        <div className="max-w-full mx-auto space-y-6">
          {summary && (
            <div className="border border-white/20  px-4 py-3 text-sm text-white/80">
              <div className="flex flex-col gap-1.5">
                <div className="text-white/70">
                  <span className="text-white/50 mr-2">User ID:</span>
                  <span className="text-white/90 break-all">{summary.externalUserId || '—'}</span>
                </div>
                <div className="text-white/70">
                  <span className="text-white/50 mr-2">Last message:</span>
                  <span className="text-white/90">{lastMessageLabel}</span>
                </div>
                <div className="text-white/70">
                  <span className="text-white/50 mr-2">Length:</span>
                  <span className="text-white/90">{messageCountLabel}</span>
                </div>
              </div>
            </div>
          )}
          {hasMessages ? visibleMessages.map((message, idx) => {
            if (!message.id) {
              return null;
            }
            const isSelected = selectedMessageId === message.id;
            const timestamp = new Date(message.created_at).toLocaleTimeString('en-US', {
              hour: 'numeric',
              minute: '2-digit',
              hour12: true,
            });
            const modalityIcon = message.input_modality === 'voice'
              ? 'mic'
              : message.input_modality === 'text'
                ? 'message-square'
                : null;

            return (
              <div
                key={message.id ?? `m-${idx}`}
                onClick={() => onMessageSelect(message.id)}
                className={`
                  flex flex-col cursor-pointer px-1
                  ${message.role === 'user' ? 'items-end' : 'items-start'}
                  ${isSelected ? 'opacity-100' : 'opacity-90 hover:opacity-100'}
                `}
              >
                {message.role === 'assistant' ? (
                  // AI messages with background (14px text size)
                  <div className="max-w-xs lg:max-w-md xl:max-w-lg">
                    <div 
                      className={`
                        p-[8px] pb-[6px] text-white transition-colors duration-150
                        ${isSelected ? 'ring-1 ring-white/30' : 'hover:ring-1 hover:ring-white/20'}
                      `}
                      style={{ 
                        backgroundColor: '#161616', 
                        borderRadius: '7px',
                      }}
                    >
                      <p className="text-[14px] font-book leading-relaxed">
                        {message.content}
                      </p>
                    </div>
                    <div className="text-xs text-white opacity-50 mt-1 flex items-center gap-1">
                      {modalityIcon && (
                        <Icon name={modalityIcon} size={12} className="text-white/60" />
                      )}
                      <span>{timestamp}</span>
                    </div>
                  </div>
                ) : (
                  // User messages without background (14px text size)
                  <div className="max-w-xs lg:max-w-md xl:max-w-lg">
                    <div 
                      className={`
                        py-2 px-1 rounded transition-colors duration-150
                        ${isSelected ? 'bg-white/5 ring-1 ring-white/20' : 'hover:bg-white/5'}
                      `}
                    >
                      <p className="text-[14px] font-book leading-relaxed text-white">
                        {message.content}
                      </p>
                    </div>
                    <div className="text-xs text-white opacity-50 mt-1 flex items-center gap-1 justify-end">
                      {modalityIcon && (
                        <Icon name={modalityIcon} size={12} className="text-white/60" />
                      )}
                      <span>{timestamp}</span>
                    </div>
                  </div>
                )}
              </div>
            );
          }) : (
            <div className="text-white/60 text-sm text-center py-8">
              {emptyStateText}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
