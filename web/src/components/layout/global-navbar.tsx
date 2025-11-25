'use client';

import { useMemo, useState, useEffect } from 'react';
import { useRouter, usePathname } from 'next/navigation';
import { useSelectedCompanion } from '@/components/providers';
import { useCompanions, useUpdateCompanionMeta } from '@/hooks/useCompanions';
import { cn } from '@/lib/utils';
import Icon from '@/components/ui/icon';

interface NavItem {
  label: string;
  href: string;
  requiresCompanion?: boolean;
}

const NAV_ITEMS: NavItem[] = [
  { label: 'Builder', href: '/' },
  { label: 'Conversations', href: '/conversations', requiresCompanion: true },
  { label: 'Share', href: '/share', requiresCompanion: true },
];

export default function GlobalNavbar() {
  const router = useRouter();
  const pathname = usePathname();
  const { selectedCompanionId } = useSelectedCompanion();
  const { data: companions, isLoading } = useCompanions();
  const { mutateAsync: updateMeta } = useUpdateCompanionMeta();

  const [isEditing, setIsEditing] = useState(false);
  const [draft, setDraft] = useState('');
  const [optimisticName, setOptimisticName] = useState<string | null>(null);

  const companionName = useMemo(() => {
    if (isLoading) return 'Loading companions…';
    if (!companions || companions.length === 0) return 'No companions yet';
    const active = companions.find((companion) => companion.id === selectedCompanionId);
    if (active) return active.name;
    return 'Select a companion';
  }, [companions, isLoading, selectedCompanionId]);

  const displayName = optimisticName ?? companionName;
  const canEdit = selectedCompanionId && companions && companions.length > 0;

  // Reset optimistic name when companion changes
  useEffect(() => {
    setOptimisticName(null);
    setIsEditing(false);
  }, [selectedCompanionId]);

  // Sync draft with current name when not editing
  useEffect(() => {
    if (!isEditing) {
      setDraft(companionName);
    }
  }, [companionName, isEditing]);

  const handleSave = async () => {
    if (!selectedCompanionId) return;
    const trimmed = draft.trim();
    if (!trimmed || trimmed === companionName) {
      setIsEditing(false);
      return;
    }

    try {
      // Optimistic UI update
      setOptimisticName(trimmed);
      setIsEditing(false);
      await updateMeta({ id: selectedCompanionId, meta: { name: trimmed } });
    } catch (e) {
      console.error('Failed to update companion name', e);
      // Revert optimistic update on error
      setOptimisticName(null);
    }
  };

  const handleCancel = () => {
    setDraft(companionName);
    setIsEditing(false);
  };

  const handleNavigate = (item: NavItem) => {
    if (item.requiresCompanion && !selectedCompanionId) {
      return;
    }
    router.push(item.href);
  };

  const isActive = (href: string) => {
    if (href === '/') {
      return pathname === '/';
    }
    return pathname === href || pathname.startsWith(`${href}/`);
  };

  return (
    <header className="border-b border-white/20 bg-black/70 backdrop-blur">
      <div className="flex flex-wrap items-center gap-x-8 gap-y-3 px-4 py-4">
        <div className="flex min-w-0 flex-1 items-center gap-3 overflow-hidden">
          <span className="text-xs uppercase tracking-widest text-white/40">Companion</span>
          {isEditing ? (
            <div className="flex items-center gap-2">
              <input
                className="bg-transparent border border-white/20 rounded px-2 py-1 text-sm text-white focus:outline-none focus:border-white/40 min-w-[140px]"
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                autoFocus
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    void handleSave();
                  } else if (e.key === 'Escape') {
                    handleCancel();
                  }
                }}
              />
              <button
                type="button"
                className="p-1 text-white/80 hover:text-white"
                aria-label="Save name"
                title="Save name"
                onClick={handleSave}
              >
                <Icon name="check" size={12} />
              </button>
              <button
                type="button"
                className="p-1 text-white/60 hover:text-white"
                aria-label="Cancel"
                title="Cancel"
                onClick={handleCancel}
              >
                <Icon name="x" size={12} />
              </button>
            </div>
          ) : (
            <div className="flex items-center gap-2 group">
              <span className="truncate text-sm text-white/80">{displayName}</span>
              {canEdit && (
                <button
                  type="button"
                  onClick={() => setIsEditing(true)}
                  className="opacity-0 group-hover:opacity-100 transition-opacity p-1 text-white/60 hover:text-white"
                  aria-label="Rename companion"
                  title="Rename companion"
                >
                  <Icon name="pencil" size={14} />
                </button>
              )}
            </div>
          )}
        </div>
        <nav className="flex basis-full flex-wrap items-center gap-x-6 gap-y-2 justify-between text-sm sm:basis-auto sm:justify-end sm:ml-auto">
          {NAV_ITEMS.map((item) => {
            const disabled = item.requiresCompanion && !selectedCompanionId;
            return (
              <button
                key={item.href}
                type="button"
                onClick={() => handleNavigate(item)}
                disabled={disabled}
                className={cn(
                  'whitespace-nowrap transition-colors',
                  disabled
                    ? 'cursor-not-allowed text-white/30'
                    : isActive(item.href)
                      ? 'text-white'
                      : 'text-white/60 hover:text-white'
                )}
              >
                {item.label}
              </button>
            );
          })}
        </nav>
      </div>
    </header>
  );
}
