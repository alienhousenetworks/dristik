import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useParams, useSearchParams } from 'react-router-dom';
import { ApiError } from '@/api/client';
import { LoadingSkeleton } from '@/components/states/DataStates';
import { publicReport } from './api';
import { ResultDetails, Rich, when } from './ui';

export function PublicBiReportPage() {
  const { token = '' } = useParams();
  const [params] = useSearchParams();
  const embed = params.get('embed') === '1';
  const [widgetFilter, setWidgetFilter] = useState('');
  const q = useQuery({ queryKey: ['bi-public', token], queryFn: () => publicReport(token), retry: false });

  useEffect(() => {
    if (!embed || !q.data) return;
    const notify = () => {
      try {
        window.parent?.postMessage({ type: 'dristik-bi-resize', height: document.documentElement.scrollHeight }, '*');
      } catch {
        // ignore cross-origin postMessage restrictions
      }
    };
    notify();
    const id = window.setTimeout(notify, 300);
    return () => window.clearTimeout(id);
  }, [embed, q.data, widgetFilter]);

  if (q.isLoading) return <main className={embed ? 'p-3' : 'mx-auto max-w-5xl p-6'}><LoadingSkeleton rows={6} /></main>;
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
  const visibleWidgets = widgetFilter.trim()
    ? r.widgets.filter((w) => w.title.toLowerCase().includes(widgetFilter.trim().toLowerCase()))
    : r.widgets;
  return (
    <main className={embed ? 'space-y-4 p-3' : 'mx-auto max-w-5xl space-y-6 p-6'}>
      <header className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h1 className={embed ? 'text-[16px] font-semibold text-ink-primary' : 'text-[22px] font-semibold text-ink-primary'}>{r.title}</h1>
          {!embed && r.description && <p className="mt-1 text-[13px] text-ink-secondary">{r.description}</p>}
          <p className="mt-1 text-[11px] text-ink-muted">Snapshot taken {when(r.generated_at)} · read-only · link expires {when(r.expires_at)}</p>
        </div>
        {r.widgets.length > 2 && (
          <input
            type="search"
            value={widgetFilter}
            onChange={(e) => setWidgetFilter(e.target.value)}
            placeholder="Filter widgets…"
            aria-label="Filter report widgets"
            className="rounded-control border border-line-subtle bg-surface px-2.5 py-1 text-[12px]"
          />
        )}
      </header>
      {r.summary.length > 0 && (
        <section className="rounded-card border border-line-subtle bg-surface p-4">
          <h2 className="mb-1 text-[13px] font-semibold">Summary</h2>
          <ul className="list-disc space-y-0.5 pl-4 text-[13px]">{r.summary.map((s, i) => <li key={i}><Rich text={s} /></li>)}</ul>
        </section>
      )}
      {visibleWidgets.map((w, i) => (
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
