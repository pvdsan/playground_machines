'use client';

import Icon from '@/components/ui/icon';
import { AnalyticsMessage } from '@/lib/types';
import ColumnNavbar from '@/components/layout/column-navbar';

interface ContextViewerProps {
  systemPrompt: string | null;
  messages: AnalyticsMessage[];
  selectedMessageId: string | null;
  systemPromptLoading: boolean;
  systemPromptError: string | null;
  onBackToTable?: () => void;
}

export default function ContextViewer({
  systemPrompt,
  messages,
  selectedMessageId,
  systemPromptLoading,
  systemPromptError,
  onBackToTable
}: ContextViewerProps) {
  // Find the selected message and all messages before it
  const selectedMessageIndex = selectedMessageId 
    ? messages.findIndex(msg => msg.id === selectedMessageId)
    : -1;
  
  const contextMessages = selectedMessageIndex >= 0 
    ? messages.slice(0, selectedMessageIndex + 1)
    : [];

  const tabs = [
    { id: 'context', label: 'Context' },
    { id: 'table', label: 'Table' },
  ];

  return (
    <div 
      className="h-full flex flex-col"
      style={{ backgroundColor: '#161616' }}
    >
      {/* ColumnNavbar with proper background */}
      <div className="flex-shrink-0">
        <ColumnNavbar
          title="Context Viewer"
          tabs={tabs}
          activeTab="context"
          onTabChange={(tabId) => {
            if (tabId === 'table') onBackToTable?.();
          }}
          titleClassName="text-white/80"
        />
      </div>

      {/* Content Area - constrained height */}
      <div className="flex-1 min-h-0 overflow-y-auto">
        {/* System Prompt Section - Always visible */}
        <div className="sticky top-0 z-10 " style={{ backgroundColor: '#161616' }}>
          <div 
            className="py-4 border-b border-white/10"
          >
            <h3 className="text-white/80 text-sm font-medium mb-2">System Prompt</h3>
            {systemPromptLoading ? (
              <div className="text-white/60 text-sm">Loading system prompt...</div>
            ) : systemPromptError ? (
              <div className="text-red-400 text-sm">{systemPromptError}</div>
            ) : systemPrompt ? (
              <div className="text-white/80 text-sm whitespace-pre-wrap leading-relaxed">
                {systemPrompt}
              </div>
            ) : (
              <div className="text-white/60 text-sm">No system prompt found</div>
            )}
          </div>
        </div>

        {/* Context Messages */}
        <div className="py-4">
          {selectedMessageId ? (
            contextMessages.length > 0 ? (
              <div className="space-y-4">
                <h3 className="text-white/80 text-sm font-medium mb-4">
                  Conversation Context (up to selected message)
                </h3>
                {contextMessages.map((message) => {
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
                      key={message.id}
                      className={`
                        p-3 rounded-lg border
                        ${message.id === selectedMessageId 
                          ? 'border-white/30 bg-white/5' 
                          : 'border-white/10'
                        }
                      `}
                      style={{ backgroundColor: '#252525' }}
                    >
                      <div className="flex justify-between items-center mb-2">
                        <span className="text-white/60 text-xs font-medium uppercase">
                          {message.role}
                        </span>
                        <div className="flex items-center gap-1 text-white/50 text-xs">
                          {modalityIcon && (
                            <Icon name={modalityIcon} size={12} className="text-white/60" />
                          )}
                          <span>{timestamp}</span>
                        </div>
                      </div>
                      <div className="text-white/80 text-sm whitespace-pre-wrap leading-relaxed">
                        {message.content}
                      </div>
                      {message.id === selectedMessageId && (
                        <div className="mt-2 pt-2 border-t border-white/10">
                          <span className="text-white/60 text-xs">
                            ← Selected Message
                          </span>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            ) : (
              <div className="text-white/60 text-sm text-center py-8">
                No context messages found
              </div>
            )
          ) : messages.length > 0 ? (
            <div className="text-white/60 text-sm text-center py-8">
              Click on a message to see its context
            </div>
          ) : (
            <div className="text-white/60 text-sm text-center py-8">
              Select a conversation to view context
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
