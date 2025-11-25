'use client';

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ReactQueryDevtools } from '@tanstack/react-query-devtools';
import { useState, useEffect, createContext, useContext, ReactNode } from 'react';
import { useAuth } from '@clerk/nextjs';
import { WebSocketSessionProvider } from '@/hooks/useWebSocketSession';

// Companion Selection Context
interface CompanionContextType {
  selectedCompanionId: string | null;
  setSelectedCompanionId: (id: string | null) => void;
}

const CompanionContext = createContext<CompanionContextType | undefined>(undefined);

export const useSelectedCompanion = () => {
  const context = useContext(CompanionContext);
  if (context === undefined) {
    throw new Error('useSelectedCompanion must be used within a CompanionProvider');
  }
  return context;
};

function CompanionProvider({ children }: { children: ReactNode }) {
  // Initialize to null on both server and client to avoid hydration mismatch.
  // Load any persisted value after mount.
  const [selectedCompanionId, setSelectedCompanionId] = useState<string | null>(null);
  const { userId } = useAuth();

  // Clean up legacy global storage key once on mount
  useEffect(() => {
    if (typeof window === 'undefined') return;
    try {
      window.localStorage.removeItem('selectedCompanionId');
    } catch {
      // ignore storage errors
    }
  }, []);

  // Read initial value from localStorage on mount only (client-side).
  useEffect(() => {
    if (typeof window === 'undefined') return;
    if (!userId) {
      setSelectedCompanionId(null);
      return;
    }

    const storageKey = `selectedCompanionId:${userId}`;
    try {
      const stored = window.localStorage.getItem(storageKey);
      setSelectedCompanionId(stored);
    } catch {
      // ignore storage errors
    }
  }, [userId]);

  // Persist selection to localStorage
  useEffect(() => {
    if (typeof window === 'undefined') return;
    if (!userId) return;

    const storageKey = `selectedCompanionId:${userId}`;
    try {
      if (selectedCompanionId) {
        window.localStorage.setItem(storageKey, selectedCompanionId);
      } else {
        window.localStorage.removeItem(storageKey);
      }
    } catch {
      // ignore storage errors
    }
  }, [selectedCompanionId, userId]);

  return (
    <CompanionContext.Provider value={{ selectedCompanionId, setSelectedCompanionId }}>
      {children}
    </CompanionContext.Provider>
  );
}

export default function Providers({ children }: { children: React.ReactNode }) {
  const [queryClient] = useState(() => new QueryClient({
    defaultOptions: {
      queries: {
        // With SSR, we usually want to set some default staleTime
        // above 0 to avoid refetching immediately on the client
        staleTime: 60 * 1000,
        retry: (failureCount, error: unknown) => {
          // Don't retry on 401/403 errors
          if (error instanceof Error && (error.message.includes('401') || error.message.includes('403'))) {
            return false;
          }
          return failureCount < 3;
        },
      },
    },
  }));

  return (
    <QueryClientProvider client={queryClient}>
      <CompanionProvider>
        <WebSocketSessionProvider>
          {children}
          <ReactQueryDevtools initialIsOpen={false} />
        </WebSocketSessionProvider>
      </CompanionProvider>
    </QueryClientProvider>
  );
}
