import { auth } from '@clerk/nextjs/server';
import { redirect } from 'next/navigation';
import OnboardingWizard from '@/components/onboarding/onboarding-wizard';

export default async function OnboardingPage() {
  const { userId } = await auth();
  
  if (!userId) {
    redirect('/');
  }

  return <OnboardingWizard />;
}