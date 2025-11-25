'use client';

import { useUser } from '@/hooks/useUser';
import { useCompanions, useCreateCompanion } from '@/hooks/useCompanions';
import { useSelectedCompanion } from '@/components/providers';
import { useClerk } from '@clerk/nextjs';
import Icon from '@/components/ui/icon';
import { cn } from '@/lib/utils';

interface SidebarProps {
  isExpanded: boolean;
  onToggle: () => void;
}

export default function Sidebar({ isExpanded, onToggle }: SidebarProps) {
  const { user, avatarUrl } = useUser();
  const { data: companions } = useCompanions();
  const { setSelectedCompanionId } = useSelectedCompanion();
  const createCompanionMutation = useCreateCompanion();
  const { signOut } = useClerk();

  const generateCompanionName = () => {
    // Generate a UUID and use the first 8 characters for a readable name
    const uuid = crypto.randomUUID();
    return uuid.substring(0, 8);
  };

  const handleCreateCompanion = async () => {
    try {
      const companionName = generateCompanionName();
      await createCompanionMutation.mutateAsync({
        name: companionName,
        description: `AI companion ${companionName}`,
        config: {
          system_prompt: {
            full_system_prompt: 'You are a helpful and friendly AI companion. Keep your responses conversational and engaging.',
            identity: 'AI Companion',
            personality: 'Helpful and friendly',
            style: 'Conversational',
            backstory: '',
            additional_instructions: '',
            self_image: 'I am a helpful AI assistant'
          },
          memory: {
            enabled: false,
            core_memories: [],
            memory_evaluation_prompt: '',
            recency: 0.995,
            top_k: 50,
            min_saliency: 0.2
          },
          voice: {
            popular_options: ['OpenAI - speech-to-speech (Mini)', 'OpenAI - speech-to-speech'],
            build_your_own: {
              STT: ['OpenAI'],
              TTS: ['OpenAI'],
              LLM: ['openai-gpt4o-mini']
            },
            voice: ['Alloy'],
            temperature: 0.7
          }
        }
      });
      
      // The mutation will invalidate the companions query, which will trigger a refetch
      // We'll auto-select the new companion by finding it in the updated list
      // This will happen in the useEffect that watches the companions list
    } catch (error) {
      console.error('Failed to create companion:', error);
      alert('Failed to create companion. Please try again.');
    }
  };

  const handleSignOut = async () => {
    try {
      setSelectedCompanionId(null);
    } catch {
      // ignore state reset issues during sign out
    }
    await signOut({ redirectUrl: '/' });
  };

  return (
    <div className={cn(
      "bg-black border-r border-white/20 transition-all duration-300 flex flex-col",
      isExpanded ? "w-266" : "w-[52px]"
    )}>
      {/* User Avatar Section */}
      <div className="p-4">
        <div className={`flex items-center ${isExpanded ? 'justify-between' : 'justify-center'}`}>
          <div 
            className={`relative rounded-full bg-gray-darker flex items-center justify-center cursor-pointer hover:bg-gray-dark transition-colors group flex-shrink-0 ${
              isExpanded ? 'w-8 h-8' : 'w-6 h-6'
            }`}
            style={!isExpanded ? { minWidth: '24px', minHeight: '24px', maxWidth: '24px', maxHeight: '24px' } : {}}
            onClick={onToggle}
          >
            {avatarUrl ? (
              <img 
                src={avatarUrl} 
                alt={user?.display_name || 'User'} 
                className="w-full h-full rounded-full object-cover"
              />
            ) : (
              <Icon name="user" size={isExpanded ? 20 : 8} color="rgba(255, 255, 255, 0.6)" />
            )}
            {!isExpanded && (
              <div className="absolute inset-0 w-6 h-6 bg-gray-button rounded-full flex items-center justify-center opacity-0 group-hover:opacity-100 transition-opacity">
                <Icon name="chevron-right" size={12} color="white" />
              </div>
            )}
          </div>
          
          {isExpanded && (
            <button
              onClick={onToggle}
              className="ml-auto flex h-7 w-7 items-center justify-center rounded-full transition-colors hover:bg-gray-dark"
              aria-label="Collapse sidebar"
            >
              <Icon name="x" size={16} color="rgba(255, 255, 255, 0.6)" />
            </button>
          )}
        </div>

      </div>

      {/* Companions Section - Only show when expanded */}
      {isExpanded && (
        <div className="flex-1 flex flex-col p-4">
          <div className="flex items-center justify-between mb-4">
            <h3 className="text-white/60 font-book text-sm">My Companions</h3>
            <button 
              onClick={handleCreateCompanion}
              disabled={createCompanionMutation.isPending}
              className="flex items-center gap-1 text-white/60 hover:text-white transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <Icon name="plus" size={16} />
              <span className="text-sm font-medium">
                {createCompanionMutation.isPending ? 'Creating...' : 'New'}
              </span>
            </button>
          </div>

          {/* Companions List */}
          <div className="flex-1 space-y-3">
            {companions?.map((companion) => (
              <div
                key={companion.id}
                onClick={() => setSelectedCompanionId(companion.id)}
                className="flex items-center justify-between p-0 transition-colors cursor-pointer group"
              >
                <div className="flex items-center gap-3">
                  <div className="w-8 h-8 bg-gray-darker rounded-full flex items-center justify-center">
                    <Icon name="user" size={16} color="rgba(255, 255, 255, 0.6)" />
                  </div>
                  <div className="flex-1 min-w-0">
                    <div className="text-white font-medium text-sm truncate">{companion.name}</div>
                    <div className="text-white/60 text-[12px] truncate font-book">
                      Edited {companion.last_updated}
                    </div>
                  </div>
                </div>
                <Icon name="arrow-right" size={16} className="text-white/60 group-hover:text-white transition-colors" />
              </div>
            ))}
          </div>

          {/* Sign Out Button */}
          <div className="mt-4 pt-4">
            <button
              onClick={handleSignOut}
              className="flex items-center gap-3 w-full p-2 text-white/60 hover:text-white hover:bg-white/5 rounded-lg transition-colors group"
            >
              <div className="w-8 h-8 bg-gray-darker rounded-full flex items-center justify-center group-hover:bg-gray-dark transition-colors">
                <Icon name="log-out" size={16} color="rgba(255, 255, 255, 0.6)" />
              </div>
              <span className="text-sm font-medium">Sign Out</span>
            </button>
          </div>
        </div>
      )}

      {/* Sign Out Button for collapsed state */}
      {!isExpanded && (
        <div className="mt-auto p-4">
          <button
            onClick={handleSignOut}
            className="w-6 h-6 flex items-center justify-center hover:bg-gray-dark rounded-full transition-colors group"
            title="Sign Out"
          >
            <Icon name="log-out" size={16} color="rgba(255, 255, 255, 0.6)" />
          </button>
        </div>
      )}
    </div>
  );
}
