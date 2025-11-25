'use client';

import { useState } from 'react';
import { ConversationSummary } from '@/lib/types';
import { formatDistanceToNow } from 'date-fns';
import ColumnNavbar from '@/components/layout/column-navbar';
import Icon from '@/components/ui/icon';
import ConfirmModal from '@/components/ui/confirm-modal';

interface ChatListProps {
  conversations: ConversationSummary[];
  selectedConversationId: string | null;
  onConversationSelect: (conversationId: string) => void;
  onConversationDelete: (conversationId: string) => void;
  loading: boolean;
  error: string | null;
  companionId: string;
}

export default function ChatList({
  conversations,
  selectedConversationId,
  onConversationSelect,
  onConversationDelete,
  loading,
  error,
  companionId
}: ChatListProps) {
  const [activeTab, setActiveTab] = useState('Chats');
  const [pendingDeleteId, setPendingDeleteId] = useState<string | null>(null);

  const tabs = [
    { id: 'Chats', label: 'Chats' },
    { id: 'Users', label: 'Users', disabled: true }
  ];

  const renderTabContent = () => {
    if (activeTab === 'Chats') {
      if (loading) {
        return (
          <div className="flex-1 flex items-center justify-center py-4">
            <div className="text-white/60 text-sm">Loading conversations...</div>
          </div>
        );
      }

      if (error) {
        return (
          <div className="flex-1 flex items-center justify-center py-4">
            <div className="text-red-400 text-sm text-center">{error}</div>
          </div>
        );
      }

      if (conversations.length === 0) {
        return (
          <div className="flex-1 flex items-center justify-center p-4">
            <div className="text-white/60 text-sm text-center">
              No conversations found
            </div>
          </div>
        );
      }

      return (
        <div className="py-4">
          <div className="space-y-2">
            {conversations.map((conversation, index) => {
              const isSelected = selectedConversationId === conversation.id;
              return (
                <div
                  key={conversation.id}
                  onClick={() => onConversationSelect(conversation.id)}
                  className="flex items-center justify-between py-1 transition-colors cursor-pointer group hover:bg-white/5"
                >
                  <div className="flex-1 min-w-0">
                    {/* Single line layout matching analytics.jpg */}
                    <div className="text-sm font-medium truncate">
                      <span className={isSelected ? 'text-white' : 'text-white/60'}>
                        Latest chat summary here
                      </span>
                    </div>
                    <div className="text-xs mt-1">
                      <span className={isSelected ? 'text-white' : 'text-white/60'}>
                        ID: {conversation.external_user_id.split('-')[0]}...
                      </span>
                      <span className={`ml-4 ${isSelected ? 'text-white' : 'text-white/60'}`}>
                        {formatDistanceToNow(new Date(conversation.started_at), { addSuffix: true })}
                      </span>
                    </div>
                  </div>
                  <div className="ml-2 flex items-center gap-2">
                    <button
                      className={`p-1 rounded hover:bg-white/10 transition-colors ${isSelected ? 'text-white' : 'text-white/60 group-hover:text-white'}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        setPendingDeleteId(conversation.id);
                      }}
                      aria-label="Delete conversation"
                    >
                      <Icon name="trash" size={14} />
                    </button>
                    <Icon 
                      name="arrow-right" 
                      size={16} 
                      className={`transition-colors ${isSelected ? 'text-white' : 'text-white/60 group-hover:text-white'}`}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      );
    }

    return (
      <div className="flex-1 flex items-center justify-center p-4">
        <div className="text-white/60 text-sm text-center">
          {activeTab} feature coming soon
        </div>
      </div>
    );
  };

  return (
    <div className="h-full flex flex-col">
      {/* ColumnNavbar with proper background */}
      <div className="flex-shrink-0">
        <ColumnNavbar
          title={companionId.split('-')[0] + '...'}
          tabs={tabs}
          activeTab={activeTab}
          onTabChange={(tabId) => !tabs.find(t => t.id === tabId)?.disabled && setActiveTab(tabId)}
          titleClassName="truncate"
        />
      </div>
      
      {/* Content Area - constrained height */}
      <div className="flex-1 min-h-0 overflow-y-auto">
        {renderTabContent()}
      </div>

      {/* Delete confirmation modal */}
      <ConfirmModal
        open={!!pendingDeleteId}
        destructive
        title="Delete conversation?"
        message="This will permanently delete this conversation and its messages."
        confirmText="Delete"
        cancelText="Cancel"
        onCancel={() => setPendingDeleteId(null)}
        onConfirm={() => {
          if (pendingDeleteId) {
            onConversationDelete(pendingDeleteId);
            setPendingDeleteId(null);
          }
        }}
      />
    </div>
  );
}
