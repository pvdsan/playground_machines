import { auth } from '@clerk/nextjs/server'
import AuthLanding from '@/components/auth/auth-landing';
import AnalyticsView from '@/components/analytics/analytics-view';
import AppShell from '@/components/layout/app-shell';

export default async function ConversationsPage() {
  const { userId } = await auth()
  
  if (!userId) {
    return <AuthLanding />
  }

  return (
    <AppShell>
      <AnalyticsView />
    </AppShell>
  )
}
