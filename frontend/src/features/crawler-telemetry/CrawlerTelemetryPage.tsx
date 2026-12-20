import { useEffect, useRef, type ReactNode } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useNavigate } from '@/lib/projectRouting';
import { X } from 'lucide-react';
import { EmptyState, LoadingSkeleton } from '@/components/states/DataStates';
import { PageHeader } from '@/components/shell/PageHeader';
import { ModuleReportButton } from '@/components/reports/ModuleReportButton';
import { relativeTime } from '@/components/measurement/types';
import { cn } from '@/lib/cn';
import { useActiveProject } from '@/stores/projectStore';
import { Loading, input } from '@/features/brand-vault/ui';
import { useEvent, useMeta, useSources, type Filters, type Intent, type Verification } from './api';
import { AlertsView, ErrorsView, IntegrationsView, UrlsView } from './OperationsViews';
import { BotsView, CitationsLinkView, DashboardView, PerformanceView, TimelineView, VerificationView } from './AnalysisViews';
import { INTENT_LABEL, IntentBadge, VER, VER_ORDER, VerificationBadge, fmtBytes, ms, type CViewProps } from './ui';

export const C_VIEWS = [
  ['dashboard', 'AI Crawler Dashboard'],
  ['bots', 'Bot Classification'],
  ['verification', 'IP Verification'],
  ['integrations', 'Provider Integrations'],
  ['timeline', 'Crawl Timeline'],
  ['urls', 'Crawled URLs'],
  ['citations-link', 'Crawl vs Citations'],
  ['errors', 'Error Analytics'],
  ['alerts', 'Alert Manager'],
  ['performance', 'CDN Performance'],
] as const;
type CViewId = (typeof C_VIEWS)[number][0];
const NO_FILTERS: CViewId[] = ['integrations', 'alerts'];

function EventDrawer({ pid, id, onClose }: { pid: string; id: string; onClose: () => void }) {
  const q = useEvent(pid, id);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => { ref.current?.focus(); }, [id]);
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', k);
    return () => window.removeEventListener('keydown', k);
  }, [onClose]);
  const e = q.data;
  const row = (label: string, v: ReactNode) => <div className="grid grid-cols-[130px_1fr] gap-2 border-t border-line-subtle py-1"><span className="text-ink-secondary">{label}</span><span className="break-all">{v ?? '—'}</span></div>;
  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-black/30" onClick={onClose}>
      <div ref={ref} tabIndex={-1} role="dialog" aria-modal="true" aria-label="Source event" className="h-full w-full max-w-xl overflow-y-auto bg-surface p-4 text-[12px] shadow-drawer outline-none" onClick={(ev) => ev.stopPropagation()}>
        <div className="mb-2 flex items-center justify-between"><h3 className="text-[14px] font-semibold">Source event</h3>
          <button type="button" onClick={onClose} aria-label="Close" className="rounded-control p-1 hover:bg-elevated"><X className="h-4 w-4" /></button></div>
        {!e ? <Loading q={q} /> : (
          <>
            {row('When', `${e.ts} (${relativeTime(e.ts)})`)}
            {row('Request', `${e.method} ${e.host ?? ''}${e.path}${e.query ? `?${e.query}` : ''}`)}
            {row('Response', `${e.status} · ${fmtBytes(e.bytes)} · ${ms(e.latency_ms)}${e.cache ? ` · cache ${e.cache}` : ''}${e.waf ? ' · WAF block' : ''}`)}
            {row('Crawler', e.bot ? `${e.bot} (${e.operator})` : 'Not identified')}
            {row('Verification', <><VerificationBadge v={e.verification} /><div className="text-ink-secondary">{e.verification_method}{e.verification_detail ? `: ${e.verification_detail}` : ''}</div></>)}
            {row('Intent', <IntentBadge i={e.intent} confidence={e.confidence} />)}
            {row('Evidence', <ul className="list-disc pl-4">{e.evidence.map((x) => <li key={x}>{x}</li>)}</ul>)}
            {row('Client IP', <span className="font-mono">{e.ip}</span>)}
            {row('User agent', <span className="font-mono">{e.ua || '(none)'}</span>)}
            {row('Provider', `${e.provider}${e.edge ? ` · edge ${e.edge}` : ''}${e.request_id ? ` · request ${e.request_id}` : ''}`)}
            {row('Delivery', `${e.batch.batch_id} · received ${relativeTime(e.batch.received_at)} · ${e.batch.auth_method.split(':')[0]} · line ${e.line_no} of ${e.batch.lines}`)}
            <p className="mt-3 font-medium">Raw log line</p>
            {e.raw_line != null ? <pre className="mt-1 whitespace-pre-wrap break-all rounded-control bg-elevated p-2 font-mono text-[11px]">{e.raw_line}</pre>
              : <p className="text-ink-muted">The raw log for this delivery is no longer kept (retention{e.batch.raw_expires_at ? ` ended ${relativeTime(e.batch.raw_expires_at)}` : ''}). The parsed event above is what was stored.</p>}
          </>
        )}
      </div>
    </div>
  );
}

export function CrawlerTelemetryPage() {
  const navigate = useNavigate();
  const { project, isLoading } = useActiveProject();
  const [params, setParams] = useSearchParams();
  const pid = project?.project_id;
  const meta = useMeta(pid);
  const sources = useSources(pid);
  if (isLoading) return <LoadingSkeleton rows={6} />;
  if (!project || !pid) {
    return <EmptyState title="No project yet" description="Create a project to see which AI crawlers visit the site." actionLabel="Create project" onAction={() => navigate('/projects?new=1')} />;
  }
  const view = (params.get('view') as CViewId) || 'dashboard';
  const filters: Filters = {
    days: Number(params.get('days') || 30), bot: params.get('bot') || undefined, intent: (params.get('intent') as Intent) || '',
    verification: (params.get('verification') as Verification) || '', source_id: params.get('source') || undefined, ai_only: params.get('ai') === '1',
  };
  const set = (patch: Record<string, string | null | undefined>) => setParams((p) => {
    for (const [k, v] of Object.entries(patch)) { if (v) p.set(k, v); else p.delete(k); }
    return p;
  });
  const goTo: CViewProps['goTo'] = (v, focus, patch) => set({
    view: v, focus: focus === undefined ? (v === view ? params.get('focus') : null) : focus,
    ...(patch ? { bot: patch.bot ?? params.get('bot'), intent: patch.intent === undefined ? params.get('intent') : patch.intent || null } : {}),
  });
  const props: CViewProps = { pid, filters, focus: params.get('focus'), openEvent: (id) => set({ event: id }), goTo };
  const event = params.get('event');
  return (
    <div className="space-y-4">
      <PageHeader title="AI Crawler Telemetry" actions={<ModuleReportButton pid={pid} module="crawler_telemetry" />}
        description="Which AI crawlers really reach the site, from your CDN logs: every request is IP-verified against the operator's published ranges, classified by intent, and traceable to its raw log line." />
      <nav className="flex flex-wrap items-center gap-1 border-b border-line-subtle pb-2" aria-label="Crawler telemetry screens">
        {C_VIEWS.map(([id, text]) => (
          <button key={id} type="button" onClick={() => goTo(id, null)} aria-current={view === id ? 'page' : undefined}
            className={cn('rounded-control px-3 py-1.5 text-[12px] font-medium', view === id ? 'bg-accent text-white' : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary')}>{text}</button>
        ))}
      </nav>
      {!NO_FILTERS.includes(view) && (
        <div className="flex flex-wrap items-center gap-2 text-[12px]" role="group" aria-label="Filters">
          <select className={input} value={filters.days} onChange={(e) => set({ days: e.target.value })} aria-label="Period">
            {[1, 7, 30, 90, 180, 365].map((d) => <option key={d} value={d}>{d === 1 ? 'Last 24 hours' : `Last ${d} days`}</option>)}
          </select>
          <select className={input} value={filters.verification} onChange={(e) => set({ verification: e.target.value })} aria-label="Verification">
            <option value="">All verification states</option>{VER_ORDER.map((v) => <option key={v} value={v}>{VER[v].label}</option>)}
          </select>
          <select className={input} value={filters.intent} onChange={(e) => set({ intent: e.target.value })} aria-label="Intent">
            <option value="">All intents</option>{Object.entries(INTENT_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <select className={input} value={filters.bot ?? ''} onChange={(e) => set({ bot: e.target.value })} aria-label="Crawler">
            <option value="">All crawlers</option>{(meta.data?.registry ?? []).filter((r) => !r.robots_token_only).map((r) => <option key={r.token} value={r.token}>{r.token}</option>)}
          </select>
          {(sources.data?.sources.length ?? 0) > 1 && (
            <select className={input} value={filters.source_id ?? ''} onChange={(e) => set({ source: e.target.value })} aria-label="Source">
              <option value="">All sources</option>{sources.data!.sources.map((s) => <option key={s.source_id} value={s.source_id}>{s.name}</option>)}
            </select>
          )}
          <label className="inline-flex items-center gap-1"><input type="checkbox" checked={Boolean(filters.ai_only)} onChange={(e) => set({ ai: e.target.checked ? '1' : null })} />AI crawlers only</label>
        </div>
      )}
      {view === 'dashboard' && <DashboardView {...props} />}
      {view === 'bots' && <BotsView {...props} />}
      {view === 'verification' && <VerificationView {...props} />}
      {view === 'integrations' && <IntegrationsView {...props} />}
      {view === 'timeline' && <TimelineView {...props} />}
      {view === 'urls' && <UrlsView {...props} />}
      {view === 'citations-link' && <CitationsLinkView {...props} />}
      {view === 'errors' && <ErrorsView {...props} />}
      {view === 'alerts' && <AlertsView {...props} />}
      {view === 'performance' && <PerformanceView {...props} />}
      {event && <EventDrawer pid={pid} id={event} onClose={() => set({ event: null })} />}
    </div>
  );
}
