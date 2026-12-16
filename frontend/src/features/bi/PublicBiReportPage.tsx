import { useQuery } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { ApiError } from '@/api/client';
import { LoadingSkeleton } from '@/components/states/DataStates';
import { publicReport } from './api';
import { ResultDetails, Rich, when } from './ui';

export function PublicBiReportPage() {
  const { token = '' } = useParams();
  const q = useQuery({ queryKey: ['bi-public', token], queryFn: () => publicReport(token), retry: false });
  if (q.isLoading) return <main className="mx-auto max-w-5xl p-6"><LoadingSkeleton rows={6} /></main>;
  if (q.error || !q.data) {
    const gone = q.error instanceof ApiError && q.error.status === 410;
    return (
      <main className="mx-auto max-w-xl p-10 text-center">
        <h1 className="text-[18px] font-semibold">{gone ? 'This report link is no longer available' : 'Report not found'}</h1>
        <p className="mt-2 text-[13px] text-ink-secondary">{gone && q.error instanceof ApiError ? q.error.detail : 'Check the link, or ask the sender for a new one.'}</p>
      </main>
    );
  }
  const r = q.data;
  return (
    <main className="mx-auto max-w-5xl space-y-6 p-6">
      <header>
        <h1 className="text-[22px] font-semibold text-ink-primary">{r.title}</h1>
        {r.description && <p className="mt-1 text-[13px] text-ink-secondary">{r.description}</p>}
        <p className="mt-1 text-[11px] text-ink-muted">Snapshot taken {when(r.generated_at)} · read-only · link expires {when(r.expires_at)}</p>
      </header>
      {r.summary.length > 0 && (
        <section className="rounded-card border border-line-subtle bg-surface p-4">
          <h2 className="mb-1 text-[13px] font-semibold">Summary</h2>
          <ul className="list-disc space-y-0.5 pl-4 text-[13px]">{r.summary.map((s, i) => <li key={i}><Rich text={s} /></li>)}</ul>
        </section>
      )}
      {r.widgets.map((w, i) => (
        <section key={i} className="space-y-2 rounded-card border border-line-subtle bg-surface p-4">
          <h2 className="text-[14px] font-semibold">{w.title}</h2>
          {w.note && <p className="text-[12px] text-ink-secondary">{w.note}</p>}
          {w.error && <p className="text-[12px] text-status-failed">{w.error}</p>}
          {w.result && <ResultDetails res={w.result} />}
        </section>
      ))}
    </main>
  );
}
