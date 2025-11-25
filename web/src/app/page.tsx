import { auth } from '@clerk/nextjs/server'
import AppShell from '@/components/layout/app-shell';
import CompanionControls from '@/components/dashboard/companion-controls';
import ConversationSimulator from '@/components/dashboard/conversation-simulator';
import AuthLanding from '@/components/auth/auth-landing';
import FirstTimeUserHandler from '@/components/onboarding/first-time-user-handler';

export default async function Home() {
  const { userId } = await auth()
  
  if (!userId) {
    return <AuthLanding />
  }

  return (
    <FirstTimeUserHandler enableOnboarding={true}>
      <AppShell>
        <div className="flex h-full min-h-0">
          <div className="min-h-0 border-r border-white/20 basis-1/3 min-w-[320px] max-w-[420px]">
            <div className="flex h-full min-h-0 flex-col px-4 pb-6 pt-2 overflow-hidden">
              <div className="min-h-0 flex-1 overflow-y-auto">
                <CompanionControls />
              </div>
            </div>
          </div>
          <div className="flex-1 min-h-0 px-4 pb-6 pt-2">
            <div className="flex h-full min-h-0 flex-col">
              <ConversationSimulator />
            </div>
          </div>
        </div>
      </AppShell>
    </FirstTimeUserHandler>
  );
}
