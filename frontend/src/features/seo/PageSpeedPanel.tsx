import { useState, type FormEvent } from 'react';
import { useMutation } from '@tanstack/react-query';
import { api } from '@/api/client';
import { cn } from '@/lib/cn';
import { ErrorState } from '@/components/states/DataStates';

/**
 * Check one page's speed now: Google's lab test (Lighthouse) and, where Google has enough visits,
 * what real Chrome users experienced over the last 28 days.
 */

interface Lab {
  status: string;
  reason?: string;
  categories?: Record<string, { score: number | null; title: string }>;
  metrics?: Record<string, { display_value?: string; score?: number | null }>;
}
interface Field {
  status: string;
  reason?: string;
  metrics?: Record<string, { percentiles?: { p75?: number | string }; histogram?: { density?: number }[] }>;
}

const LAB_METRICS: [string, string][] = [
  ['largest-contentful-paint', 'Largest content shown'],
  ['interaction-to-next-paint', 'Response to input'],
  ['cumulative-layout-shift', 'Layout shift'],
  ['total-blocking-time', 'Blocked main thread'],
  ['first-contentful-paint', 'First content shown'],
];
const FIELD_METRICS: [string, string, (v: number) => string][] = [
  ['largest_contentful_paint', 'Largest content shown', (v) => `${(v / 1000).toFixed(1)} s`],
  ['interaction_to_next_paint', 'Response to input', (v) => `${Math.round(v)} ms`],
  ['cumulative_layout_shift', 'Layout shift', (v) => v.toFixed(2)],
];

const tone = (score: number | null | undefined) => (score == null ? 'text-ink-muted' : score >= 0.9 ? 'text-status-ok' : score >= 0.5 ? 'text-status-degraded' : 'text-status-failed');

export function PageSpeedPanel({ defaultUrl }: { defaultUrl: string | null }) {
  const [url, setUrl] = useState(defaultUrl ?? '');
  const [strategy, setStrategy] = useState<'mobile' | 'desktop'>('mobile');
  const run = useMutation({
    mutationFn: async () => {
      const [lab, field] = await Promise.all([
        api.post<Lab>('/integrations/performance/pagespeed', { url, strategy }),
        api.post<Field>('/integrations/performance/crux', { origin: url, url, form_factor: strategy === 'mobile' ? 'PHONE' : 'DESKTOP' }),
      ]);
      // Most pages lack page-level visit data; fall back to the whole site's real-visitor data.
      if (field.status === 'DATA_UNAVAILABLE') {
        const origin = new URL(url).origin;
        const siteWide = await api.post<Field>('/integrations/performance/crux', { origin, form_factor: strategy === 'mobile' ? 'PHONE' : 'DESKTOP' });
        if (siteWide.status === 'VERIFIED_LIVE') return { lab, field: siteWide, siteWide: true };
      }
      return { lab, field, siteWide: false };
    },
  });
  const lab = run.data?.lab;
  const field = run.data?.field;
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5" aria-label="Check a page's speed">
      <h2 className="text-[14px] font-semibold text-ink-primary">Check a page's speed</h2>
      <form
        className="mt-2 flex flex-wrap items-end gap-2"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          run.mutate();
        }}
      >
        <input className="min-w-[260px] flex-1 rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[13px]" type="url" aria-label="Page address" required value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://example.com/pricing" />
        <select className="rounded-control border border-line-subtle bg-surface px-2 py-1.5 text-[13px]" aria-label="Device" value={strategy} onChange={(e) => setStrategy(e.target.value as 'mobile' | 'desktop')}>
          <option value="mobile">Phone</option>
          <option value="desktop">Desktop</option>
        </select>
        <button type="submit" className="rounded-control bg-accent px-3 py-1.5 text-[13px] font-medium text-white hover:bg-accent-hover disabled:opacity-50" disabled={run.isPending}>{run.isPending ? 'Testing… (up to a minute)' : 'Test'}</button>
      </form>
      {run.error ? <ErrorState error={run.error} /> : null}
      {run.data ? (
        <div className="mt-3 grid grid-cols-1 gap-5 text-[13px] md:grid-cols-2">
          <div>
            <h3 className="font-medium text-ink-primary">Real visitors, last 28 days</h3>
            {field?.status === 'VERIFIED_LIVE' && field.metrics ? (
              <dl className="mt-1 grid grid-cols-[1fr_auto] gap-x-4 gap-y-1">
                {FIELD_METRICS.map(([k, label, fmt]) => {
                  const raw = field.metrics?.[k]?.percentiles?.p75;
                  const v = raw == null ? null : Number(raw);
                  return (
                    <div key={k} className="contents">
                      <dt className="text-ink-secondary">{label}</dt>
                      <dd className="text-right tabular-nums text-ink-primary">{v == null || Number.isNaN(v) ? '—' : fmt(v)}</dd>
                    </div>
                  );
                })}
              </dl>
            ) : (
              <p className="mt-1 text-ink-secondary">{field?.reason ?? 'Google does not have enough real-visitor data for this page.'}</p>
            )}
            <p className="mt-1 text-[12px] text-ink-muted">
              {run.data.siteWide ? 'Whole site: this page has too few visits for its own figures. ' : ''}75th percentile of Chrome users. This is what search rankings use.
            </p>
          </div>
          <div>
            <h3 className="font-medium text-ink-primary">Lab test, just now</h3>
            {lab?.status === 'VERIFIED_LIVE' ? (
              <>
                <div className="mt-1 flex flex-wrap gap-3">
                  {Object.entries(lab.categories ?? {}).map(([k, c]) => (
                    <span key={k} className={cn('tabular-nums', tone(c.score))}>{c.title} {c.score == null ? '—' : Math.round(c.score * 100)}</span>
                  ))}
                </div>
                <dl className="mt-2 grid grid-cols-[1fr_auto] gap-x-4 gap-y-1">
                  {LAB_METRICS.filter(([k]) => lab.metrics?.[k]).map(([k, label]) => (
                    <div key={k} className="contents">
                      <dt className="text-ink-secondary">{label}</dt>
                      <dd className={cn('text-right tabular-nums', tone(lab.metrics?.[k]?.score))}>{lab.metrics?.[k]?.display_value ?? '—'}</dd>
                    </div>
                  ))}
                </dl>
              </>
            ) : (
              <p className="mt-1 text-ink-secondary">{lab?.reason ?? 'The lab test did not return a result.'}</p>
            )}
          </div>
        </div>
      ) : null}
    </section>
  );
}
