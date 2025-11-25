'use client';

import { memo } from 'react';
import Icon from '@/components/ui/icon';
import { cn } from '@/lib/utils';

type VoiceSessionState = 'idle' | 'connecting' | 'recording' | 'paused' | 'connected';

type LabelOverrides = Partial<Record<VoiceSessionState, string>>;

export interface VoiceSessionControlsProps {
  isConnecting: boolean;
  isConnected: boolean;
  isRecording: boolean;
  isPaused?: boolean;
  disablePrimary?: boolean;
  onPrimary: () => void;
  onRestart?: () => void;
  disableRestart?: boolean;
  showRestart?: boolean;
  isRestarting?: boolean;
  className?: string;
  primarySize?: 'md' | 'lg';
  labels?: LabelOverrides;
  restartTitle?: string;
}

const DEFAULT_LABELS: Record<VoiceSessionState, string> = {
  idle: 'PRESS TO\nSPEAK',
  connecting: 'CONNECTING...',
  recording: 'RECORDING...',
  paused: 'PAUSED\nTAP TO RESUME',
  connected: 'CONNECTED\nTAP TO PAUSE',
};

const PRIMARY_SIZE_MAP = {
  lg: 'w-48 h-48 text-[18px]',
  md: 'w-36 h-36 text-[16px]',
};

function resolveState(props: VoiceSessionControlsProps): VoiceSessionState {
  if (props.isConnecting) return 'connecting';
  if (props.isRecording) return 'recording';
  if (props.isPaused) return 'paused';
  if (props.isConnected) return 'connected';
  return 'idle';
}

function resolveLabel(state: VoiceSessionState, overrides?: LabelOverrides): string {
  return overrides?.[state] ?? DEFAULT_LABELS[state];
}

function voiceButtonClasses(state: VoiceSessionState, disabled?: boolean): string {
  if (disabled) return 'bg-gray-button cursor-not-allowed opacity-40';
  switch (state) {
    case 'recording':
      return 'bg-[color:var(--color-brand-solid)] hover:bg-[color:var(--color-brand-solid-hover)]';
    case 'paused':
      return 'bg-[color:var(--color-green-solid)] hover:bg-[color:var(--color-green-solid-hover)]';
    case 'connected':
      return 'bg-[color:var(--color-blue-solid)] hover:bg-[color:var(--color-blue-solid-hover)]';
    case 'connecting':
      return 'bg-[color:var(--color-yellow-solid)] opacity-60 cursor-wait';
    case 'idle':
    default:
      return 'bg-[color:var(--color-gray-button)] hover:bg-[color:var(--color-gray-darker)]';
  }
}

function restartButtonClasses(disabled?: boolean): string {
  return cn(
    'w-16 h-16 rounded-full flex items-center justify-center transition-all duration-200',
    disabled
      ? 'bg-[color:var(--color-gray-button)] opacity-50 cursor-not-allowed'
      : 'bg-[color:var(--color-gray-button)] hover:bg-[color:var(--color-gray-button-hover)]'
  );
}

function VoiceSessionControlsComponent(props: VoiceSessionControlsProps) {
  const {
    isConnecting,
    isConnected,
    isRecording,
    isPaused,
    disablePrimary,
    onPrimary,
    onRestart,
    disableRestart,
    showRestart,
    isRestarting,
    className,
    primarySize = 'lg',
    labels,
    restartTitle = 'Restart session',
  } = props;

  const state = resolveState(props);
  const label = resolveLabel(state, labels);

  return (
    <div className={cn('flex items-center gap-6', className)}>
      <button
        type="button"
        onClick={onPrimary}
        disabled={disablePrimary || isConnecting}
        className={cn(
          'rounded-full flex items-center justify-center transition-all duration-200 text-center font-book text-white whitespace-pre-line',
          PRIMARY_SIZE_MAP[primarySize],
          voiceButtonClasses(state, disablePrimary || isConnecting)
        )}
      >
        <span className="px-6 leading-[20px] select-none">
          {label}
        </span>
      </button>

      {showRestart && onRestart ? (
        <button
          type="button"
          onClick={onRestart}
          disabled={disableRestart}
          className={restartButtonClasses(disableRestart)}
          title={restartTitle}
        >
          {isRestarting ? (
            <Icon name="restart" size={22} color="white" className="animate-spin" />
          ) : (
            <Icon name="restart" size={22} color="white" />
          )}
        </button>
      ) : null}
    </div>
  );
}

export const VoiceSessionControls = memo(VoiceSessionControlsComponent);
