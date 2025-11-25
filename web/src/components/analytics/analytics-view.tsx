'use client';

import { useState, useEffect, useMemo } from 'react';
import { useSelectedCompanion } from '@/components/providers';
import { useCompanions } from '@/hooks/useCompanions';
import MessageViewer from '@/components/analytics/message-viewer';
import ContextViewer from '@/components/analytics/context-viewer';
import LabelsTable from '@/components/analytics/labels-table';
import AnalyzeButton from '@/components/analytics/analyze-button';
import LabelsFilters from '@/components/analytics/labels-filters';
import Icon from '@/components/ui/icon';
import {
  useAnalyticsMessages,
  useAnalyticsSystemPrompt,
  usePrivacyJob
} from '@/hooks/useAnalytics';
import Switch from '@/components/ui/switch';
import { useConversationLabels } from '@/hooks/useConversationLabels';
import { useUserMemoriesPanel } from '@/hooks/useMemories';
import UserMemoriesPanel from '@/components/analytics/user-memories-panel';

export default function AnalyticsView() {
  const { selectedCompanionId, setSelectedCompanionId } = useSelectedCompanion();
  const { data: companions } = useCompanions();
  const [selectedConversationId, setSelectedConversationId] = useState<string | null>(null);
  const [selectedMessageId, setSelectedMessageId] = useState<string | null>(null);
  const [privacyOn, setPrivacyOn] = useState(false);
  const [panelUser, setPanelUser] = useState<{
    externalUserId: string;
    conversationId: string | null;
  } | null>(null);
  const [panelPage, setPanelPage] = useState(0);
  const panelPageSize = 25;

  // Data hooks
  // Labels data and job status
  const {
    labels,
    loading: labelsLoading,
    error: labelsError,
    triggerAnalyze,
    job,
    filters,
    pagination,
    analyzing,
    deleteConversation
  } = useConversationLabels(selectedCompanionId);

  const panelQuery = useUserMemoriesPanel(
    selectedCompanionId,
    panelUser?.externalUserId || null,
    {
      limit: panelPageSize,
      offset: panelPage * panelPageSize,
      order_by: 'created_at',
      order_dir: 'DESC',
    }
  );

  const panelFallbackSummary = useMemo(() => {
    if (!panelUser) return null;
    const relevant = labels.filter((row) => (row.external_user_id || '') === panelUser.externalUserId);
    if (relevant.length === 0) {
      return null;
    }
    const totalMessages = relevant.reduce((acc, row) => acc + (row.message_count || 0), 0);
    return {
      session_count: relevant.length,
      total_message_count: totalMessages,
    };
  }, [labels, panelUser]);

  const privacy = usePrivacyJob(selectedConversationId);
  // Do not show original content while privacy is ON
  const redactedFallback = false;
  const computing = privacyOn && (privacy.loadingStatus || privacy.stale || privacy.isComputing || privacy.isRunning);
  const {
    messages,
    loading: messagesLoading,
    error: messagesError,
  } = useAnalyticsMessages(
    selectedConversationId,
    {
      view: privacyOn ? 'redacted' : 'original',
      fallback: redactedFallback,
      enabled: !computing,
    }
  );

  const {
    systemPrompt,
    loading: systemPromptLoading,
    error: systemPromptError
  } = useAnalyticsSystemPrompt(selectedConversationId);

  // privacy hook used above

  const handleConversationSelect = (conversationId: string) => {
    setSelectedConversationId(conversationId);
    setSelectedMessageId(null); // Reset message selection when conversation changes
    setPrivacyOn(false);
  };

  const handleMessageSelect = (messageId: string) => {
    setSelectedMessageId(messageId);
  };

  // Table+Messages vs Messages+Context toggle per PRD
  const showContext = !!selectedMessageId;

  const conversationSummary = useMemo(() => {
    if (!selectedConversationId) return null;
    const entry = (labels || []).find((label) => label.conversation_id === selectedConversationId);
    if (!entry) return null;
    return {
      conversationId: entry.conversation_id,
      externalUserId: entry.external_user_id,
      messageCount: entry.message_count,
      lastMessageAt: entry.last_message_at ?? entry.started_at,
    };
  }, [labels, selectedConversationId]);

  // When switching conversations, sync toggle from persisted flag
  useEffect(() => {
    if (!selectedConversationId) return;
    (async () => {
      try {
        const res = await privacy.refetch();
        if (res.data && typeof res.data.enabled === 'boolean') {
          setPrivacyOn(!!res.data.enabled);
        }
      } catch {}
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedConversationId]);

  const handleTogglePrivacy = (next: boolean) => {
    if (!selectedConversationId) return;
    // Optimistic UI: flip immediately
    setPrivacyOn(next);
    if (next) {
      // Fire-and-forget: ensure redactions exist; compute if stale
      (async () => {
        try {
          await privacy.setEnabled(true);
          const res = await privacy.refetch();
          const stale = !!res.data?.stale;
          if (stale) {
            await privacy.compute();
          }
        } catch (e) {
          console.error(e);
        }
      })();
    } else {
      (async () => {
        try {
          await privacy.setEnabled(false);
          // switching to original view triggers refetch via queryKey change
        } catch (e) {
          console.error(e);
        }
      })();
    }
  };

  // Ensure selected companion exists; if not, select first
  useEffect(() => {
    if (!companions || companions.length === 0) return;
    const exists = selectedCompanionId && companions.some(c => c.id === selectedCompanionId);
    if (!exists) {
      setSelectedCompanionId(companions[0].id);
    }
  }, [selectedCompanionId, companions, setSelectedCompanionId]);

  useEffect(() => {
    setPanelPage(0);
  }, [panelUser?.externalUserId]);

  useEffect(() => {
    setPanelUser(null);
    setPanelPage(0);
  }, [selectedCompanionId]);

  const panelOpen = !!panelUser;

  useEffect(() => {
    if (!panelOpen) return;
    const total = panelQuery.total;
    const totalPages = total > 0 ? Math.ceil(total / panelPageSize) : 1;
    if (panelPage >= totalPages) {
      setPanelPage(Math.max(totalPages - 1, 0));
    }
  }, [panelOpen, panelPage, panelPageSize, panelQuery.total]);

  const mainContent = selectedCompanionId ? (
    <div className="flex h-full min-h-0 flex-1 overflow-hidden">
      <div className="grid h-full min-h-0 flex-1 grid-cols-3 gap-0">
        {!showContext && (
          <div className="col-span-2 border-r border-white/20 bg-black min-h-0">
            <div className="flex h-full min-h-0 flex-col overflow-hidden px-4 pr-4">
              <div className="py-3 border-b border-white/20">
                <div className="flex items-center gap-6">
                  <span className="font-medium text-sm text-white">History</span>
                </div>
              </div>
              <div className="flex-1 min-h-0 flex flex-col overflow-hidden">
                {/* Search row with Analyze button */}
                <div className="flex items-center gap-3 py-3">
                  <input
                    value={filters.q}
                    onChange={(e) => filters.setQ(e.target.value)}
                    placeholder="Search user id"
                    className="w-full md:w-80 px-3.5 pt-3 pb-2.5 rounded-full text-[12px] outline-none "
                    style={{ backgroundColor: 'var(--color-gray-darker)', color: 'white', borderColor: 'var(--color-gray-dark)' }}
                  />
                  <div className="ml-auto">
                    <AnalyzeButton onAnalyze={triggerAnalyze} job={job} optimistic={analyzing} />
                  </div>
                </div>
                {/* Pills row below search */}
                <div className="pb-3">
                  <LabelsFilters
                    engagement={filters.engagement}
                    setEngagement={filters.setEngagement}
                    risk={filters.risk}
                    setRisk={filters.setRisk}
                    q={filters.q}
                    setQ={filters.setQ}
                    showSearch={false}
                  />
                </div>
                {labelsError ? (
                  <div className="text-red-400 text-sm">{labelsError}</div>
                ) : (
                  <div className="flex-1 min-h-0 flex flex-col overflow-hidden">
                    <div className="flex-1 min-h-0 overflow-y-auto pr-1">
                      <LabelsTable
                        rows={labels}
                        loading={labelsLoading}
                        onSelectConversation={handleConversationSelect}
                        onDeleteConversation={async (id) => {
                          await deleteConversation(id);
                          if (selectedConversationId === id) {
                            setSelectedConversationId(null);
                            setSelectedMessageId(null);
                          }
                        }}
                        onShowUserMemories={(row) => {
                          if (!row.external_user_id) {
                            return;
                          }
                          setPanelUser({ externalUserId: row.external_user_id, conversationId: row.conversation_id });
                          setPanelPage(0);
                        }}
                      />
                    </div>
                    <div className="flex items-center justify-between py-2 text-xs text-white/60">
                      <div>Page {pagination.page + 1}</div>
                      <div className="flex items-center gap-2">
                        <button
                          className={`px-2 py-1 rounded ${pagination.hasPrev ? 'hover:bg-white/10' : 'text-white/30 cursor-not-allowed'}`}
                          disabled={!pagination.hasPrev}
                          onClick={() => pagination.setPage(Math.max(0, pagination.page - 1))}
                        >
                          Prev
                        </button>
                        <button
                          className={`px-2 py-1 rounded ${pagination.hasNext ? 'hover:bg-white/10' : 'text-white/30 cursor-not-allowed'}`}
                          disabled={!pagination.hasNext}
                          onClick={() => pagination.setPage(pagination.page + 1)}
                        >
                          Next
                        </button>
                      </div>
                    </div>
                  </div>
                )}
              </div>
            </div>
          </div>
        )}

        {/* Messages Column */}
        <div className={`${showContext ? 'col-span-2' : 'col-span-1'} border-r border-white/20 bg-black min-h-0`}>
          <div className="flex h-full min-h-0 flex-col overflow-hidden px-2">
            <div className="flex items-center gap-2 py-3">
              {showContext && (
                <button
                  className="inline-flex items-center gap-2 text-sm text-white/60 hover:text-white"
                  onClick={() => setSelectedMessageId(null)}
                  title="Show labels table"
                >
                  <Icon name="table" size={14} />
                  <span className="pt-0.5 ">Table</span>
                </button>
              )}
              {selectedConversationId && (
                <div className="ml-auto inline-flex items-center gap-2">
                  <Switch label="Privacy" checked={privacyOn} onCheckedChange={handleTogglePrivacy} disabled={computing} labelTextClassName='text-[12px]' toggleThumbClassName='w-4 h-4' toggleButtonClassName='w-8 h-5' />
                  {privacyOn && (privacy.loadingStatus || privacy.stale || privacy.isComputing || privacy.isRunning) && (
                    <span className="text-xs text-white/40">Computing…</span>
                  )}
                </div>
              )}
            </div>
            <div className="flex-1 min-h-0 overflow-hidden">
              <MessageViewer
                messages={messages}
                selectedMessageId={selectedMessageId}
                onMessageSelect={handleMessageSelect}
                loading={messagesLoading && !computing}
                computing={computing}
                error={messagesError}
                conversationSummary={conversationSummary}
                showSummaryCard={!!selectedConversationId}
              />
            </div>
          </div>
        </div>

        {/* Context Viewer shown only when a message is selected */}
        {showContext && !computing && (
          <div className="col-span-1 flex min-h-0 flex-col overflow-hidden" style={{ backgroundColor: '#161616' }}>
            <div className="flex h-full min-h-0 flex-col px-4 pl-4">
              <ContextViewer
                systemPrompt={systemPrompt}
                messages={messages}
                selectedMessageId={selectedMessageId}
                systemPromptLoading={systemPromptLoading}
                systemPromptError={systemPromptError}
                onBackToTable={() => setSelectedMessageId(null)}
              />
            </div>
          </div>
        )}
      </div>
      {panelOpen && panelUser && (
        <div className="w-[380px] flex-shrink-0">
          <UserMemoriesPanel
            externalUserId={panelUser.externalUserId}
            companionName={companions?.find((c) => c.id === selectedCompanionId)?.name}
            memories={panelQuery.memories}
            totalMemories={panelQuery.total}
            summary={panelQuery.summary}
            fallbackSummary={panelFallbackSummary}
            loading={panelQuery.loading}
            fetching={panelQuery.memoriesQuery.isFetching || panelQuery.summaryQuery.isFetching}
            error={panelQuery.error}
            page={panelPage}
            pageSize={panelPageSize}
            onPageChange={(nextPage) => setPanelPage(nextPage)}
            onClose={() => {
              setPanelUser(null);
              setPanelPage(0);
            }}
            onRefresh={() => {
              void panelQuery.memoriesQuery.refetch();
              void panelQuery.summaryQuery.refetch();
            }}
          />
        </div>
      )}
    </div>
  ) : (
    <div className="flex flex-1 items-center justify-center">
      <div className="text-center">
        <div className="text-white/60 text-lg mb-2">No Companion Selected</div>
        <div className="text-white/40 text-sm">
          Please select a companion from the sidebar to view conversations
        </div>
      </div>
    </div>
  );

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden bg-black">
      {mainContent}
    </div>
  );
}
