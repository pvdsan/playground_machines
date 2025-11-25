'use client';

type Props = {
  onAnalyze: () => void;
  job: { status: 'PENDING' | 'RUNNING' | 'COMPLETED' | 'FAILED' | 'CANCELLED' | null; processed: number; total: number; errors: number } | null;
  optimistic?: boolean;
};

export default function AnalyzeButton({ onAnalyze, job, optimistic = false }: Props) {
  const running = optimistic || (!!job && (job.status === 'PENDING' || job.status === 'RUNNING'));
  return (
    <button
      className={`font-bold text-sm transition-colors ${running ? 'text-white/40' : 'text-white/80 hover:text-white'}`}
      onClick={onAnalyze}
      disabled={running}
      title={running ? 'Labeling in progress' : 'Analyze conversations'}
      style={{ background: 'transparent' }}
    >
      {running ? (
        <span className="inline-flex items-center gap-2">
          <span className="animate-spin inline-block h-3 w-3 rounded-full border-2 border-white/40 border-t-transparent" />
          <span>Analyzing… {job?.processed ?? 0}/{job?.total ?? 0}</span>
        </span>
      ) : (
        'Analyze'
      )}
    </button>
  );
}
