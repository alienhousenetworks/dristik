import type { ReactNode } from 'react';
import { CheckCircle2, CircleHelp, ShieldAlert, ShieldQuestion } from 'lucide-react';
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { cn } from '@/lib/cn';
import type { Filters, Intent, Rate, Verification } from './api';

export interface CViewProps {
  pid: string;
  filters: Filters;
  focus: string | null;
  openEvent: (id: string) => void;
  goTo: (view: string, focus?: string | null, patch?: Partial<Filters>) => void;
}

export const VER: Record<Verification, { label: string; short: string; cls: string; color: string; Icon: typeof CheckCircle2; help: string }> = {
  VERIFIED_IP: { label: 'Verified IP', short: 'Verified', cls: 'text-status-ok', color: 'var(--status-ok)', Icon: CheckCircle2,
    help: "IP is in the operator's published ranges, or passed reverse + forward DNS." },
  UNVERIFIED_IP: { label: 'Unverified IP', short: 'Failed', cls: 'text-severity-critical', color: 'var(--status-failed)', Icon: ShieldAlert,
    help: "IP failed the operator's check: the user agent is probably spoofed." },
  USER_AGENT_ONLY: { label: 'User agent only', short: 'UA only', cls: 'text-severity-high', color: 'var(--status-degraded)', Icon: ShieldQuestion,
    help: 'Nothing to verify against (no published ranges, no IP in the log, or the list could not be loaded). Never counted as verified.' },
  UNKNOWN: { label: 'Unknown', short: 'Unknown', cls: 'text-ink-muted', color: 'var(--status-unknown)', Icon: CircleHelp,
    help: 'No recognised crawler is claimed.' },
};
export const VER_ORDER: Verification[] = ['VERIFIED_IP', 'UNVERIFIED_IP', 'USER_AGENT_ONLY', 'UNKNOWN'];
export const INTENT_LABEL: Record<Intent, string> = {
  RETRIEVAL: 'Retrieval', INDEXER: 'Indexer', TRAINING: 'Training', SHOPPING_AGENT: 'Shopping agent', OTHER: 'Other automation', UNKNOWN: 'Unknown',
};

export function VerificationBadge({ v }: { v: Verification }) {
  const s = VER[v] ?? VER.UNKNOWN;
  return <span className={cn('inline-flex items-center gap-1 whitespace-nowrap text-[11px] font-medium', s.cls)} title={s.help}><s.Icon className="h-3 w-3" aria-hidden />{s.label}</span>;
}

export function IntentBadge({ i, confidence }: { i: Intent; confidence?: number }) {
  return (
    <span className="inline-flex items-center gap-1 whitespace-nowrap rounded-control border border-line-subtle px-1.5 py-0.5 text-[11px]">
      {INTENT_LABEL[i] ?? i}{confidence != null && <span className="text-ink-muted">{Math.round(confidence * 100)}%</span>}
    </span>
  );
}

export function fmtBytes(n: number | null | undefined): string {
  if (n == null) return '—';
  if (n < 1024) return `${n} B`;
  const u = ['KB', 'MB', 'GB', 'TB'];
  let v = n / 1024;
  let i = 0;
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i += 1; }
  return `${v.toFixed(v < 10 ? 1 : 0)} ${u[i]}`;
}

export const num = (n: number | null | undefined) => (n == null ? '—' : n.toLocaleString());
export const ms = (n: number | null | undefined) => (n == null ? '—' : `${Math.round(n)} ms`);

export function RateText({ r }: { r: Rate | null | undefined }) {
  if (!r || r.status !== 'MEASURED' || r.value == null) return <span className="text-ink-muted">Not measured</span>;
  return <span><b>{r.value}%</b> <span className="text-ink-muted">({num(r.numerator)}/{num(r.denominator)})</span></span>;
}

/** Links to the source events behind a figure. */
export function EventLinks({ ids, openEvent, label = 'events' }: { ids: string[] | undefined; openEvent: (id: string) => void; label?: string }) {
  if (!ids?.length) return null;
  return (
    <span className="inline-flex flex-wrap items-center gap-1 text-[11px]">
      <span className="text-ink-muted">{label}:</span>
      {ids.map((id, i) => (
        <button key={id} type="button" className="text-accent hover:underline" onClick={() => openEvent(id)} aria-label={`Open source event ${i + 1}`}>#{i + 1}</button>
      ))}
    </span>
  );
}

const TOOLTIP_STYLE = { backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-subtle)', borderRadius: 8, fontSize: 12, color: 'var(--text-primary)' };
const AXIS_TICK = { fill: 'var(--text-muted)', fontSize: 11 };
export const SERIES = Array.from({ length: 8 }, (_, i) => `var(--series-${i + 1})`);

/** Stacked bars over time. Colours follow the series key, never its rank (fixed order, "other" in neutral). */
export function StackedBars({ data, keys, colors, labels, height = 220, x = 'bucket', ariaLabel }: {
  data: Record<string, unknown>[]; keys: string[]; colors?: Record<string, string>; labels?: Record<string, string>; height?: number; x?: string; ariaLabel: string;
}) {
  const color = (k: string, i: number) => colors?.[k] ?? (k === 'other' ? 'var(--sev-info)' : SERIES[i % SERIES.length]);
  return (
    <div style={{ height }} role="img" aria-label={ariaLabel}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 8, right: 8, left: -12, bottom: 4 }} barCategoryGap={2}>
          <CartesianGrid strokeDasharray="3 3" stroke="var(--border-subtle)" vertical={false} />
          <XAxis dataKey={x} tick={AXIS_TICK} stroke="var(--border-subtle)" tickFormatter={(v: string) => String(v).slice(5)} />
          <YAxis tick={AXIS_TICK} stroke="var(--border-subtle)" allowDecimals={false} />
          <Tooltip contentStyle={TOOLTIP_STYLE} cursor={{ fill: 'var(--bg-elevated)' }} />
          {keys.length > 1 && <Legend wrapperStyle={{ fontSize: 11 }} />}
          {keys.map((k, i) => (
            <Bar key={k} dataKey={k} name={labels?.[k] ?? k} stackId="a" fill={color(k, i)} stroke="var(--bg-surface)" strokeWidth={1}
              radius={i === keys.length - 1 ? [4, 4, 0, 0] : undefined} isAnimationActive={false} />
          ))}
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

/** Horizontal share bar with a text legend (identity is never colour alone). */
export function ShareBar({ parts }: { parts: { key: string; label: string; value: number; color: string }[] }) {
  const total = parts.reduce((s, p) => s + p.value, 0);
  if (!total) return <p className="text-[12px] text-ink-muted">No requests.</p>;
  return (
    <div>
      <div className="flex h-3 w-full overflow-hidden rounded-full bg-elevated" role="img" aria-label={parts.map((p) => `${p.label} ${p.value}`).join(', ')}>
        {parts.filter((p) => p.value).map((p) => <div key={p.key} style={{ width: `${(p.value / total) * 100}%`, background: p.color }} className="border-r-2 border-surface last:border-r-0" />)}
      </div>
      <ul className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-[11px]">
        {parts.map((p) => (
          <li key={p.key} className="inline-flex items-center gap-1"><span className="inline-block h-2 w-2 rounded-full" style={{ background: p.color }} aria-hidden />
            {p.label} <b>{num(p.value)}</b> <span className="text-ink-muted">{Math.round((p.value / total) * 100)}%</span></li>
        ))}
      </ul>
    </div>
  );
}

export function NoData({ children }: { children: ReactNode }) {
  return <p className="rounded-card border border-dashed border-line-subtle p-4 text-center text-[12px] text-ink-muted">{children}</p>;
}
