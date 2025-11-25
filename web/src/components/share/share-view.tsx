'use client';

import AppShell from '@/components/layout/app-shell';
import { SharePanelContent } from '@/components/dashboard/share-panel';
import { useSelectedCompanion } from '@/components/providers';
import { useCompanion } from '@/hooks/useCompanions';

export default function ShareView() {
  const { selectedCompanionId } = useSelectedCompanion();
  const { data: companionConfig } = useCompanion(selectedCompanionId);

  return (
    <AppShell>
      <div className="flex h-full w-full items-start justify-center overflow-y-auto px-6 py-10">
        <SharePanelContent
          companionId={selectedCompanionId}
          companionConfig={companionConfig ?? null}
          variant="page"
        />
      </div>
    </AppShell>
  );
}
