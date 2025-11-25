import { auth } from '@clerk/nextjs/server'
import AuthLanding from '@/components/auth/auth-landing';
import ShareView from '@/components/share/share-view';

export default async function SharePage() {
  const { userId } = await auth()
  
  if (!userId) {
    return <AuthLanding />
  }

  return <ShareView />
}
