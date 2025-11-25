'use client';

import { useState } from 'react';
import Sidebar from '@/components/layout/sidebar';
import GlobalNavbar from '@/components/layout/global-navbar';

interface AppShellProps {
  children: React.ReactNode;
}

export default function AppShell({ children }: AppShellProps) {
  const [isSidebarExpanded, setIsSidebarExpanded] = useState(false);

  return (
    <div className="flex h-[100dvh] min-h-0 bg-black overflow-hidden">
      <Sidebar
        isExpanded={isSidebarExpanded}
        onToggle={() => setIsSidebarExpanded((prev) => !prev)}
      />
      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        <GlobalNavbar />
        <main className="flex-1 min-h-0 overflow-hidden">
          {children}
        </main>
      </div>
    </div>
  );
}
