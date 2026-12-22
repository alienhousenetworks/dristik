import { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Link, useNavigate } from '@/lib/projectRouting';
import { Download, ShieldAlert } from 'lucide-react';
import { PageHeader } from '@/components/shell/PageHeader';
import { ModuleReportButton } from '@/components/reports/ModuleReportButton';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { MeasurementBadge, actionLink } from '@/components/measurement/MetricCard';
import { relativeTime, type MeasurementStatus } from '@/components/measurement/types';
import { API_BASE } from '@/api/client';
import { cn } from '@/lib/cn';
import { useActiveProject } from '@/stores/projectStore';
import {
  useBacklinkAudit,
  useBacklinkDecision,
  useBacklinkGap,
  useBacklinkList,
  useBacklinkSummary,
  useReferringDomains,
} from '@/features/projects/api';
import type { MetricAction } from '@/components/measurement/types';
import { BacklinkAnchors, BacklinkHistory } from './BacklinkHistory';
import { WarehouseLinksTab } from './WarehouseLinksTab';
import { ScopedToolsPanel } from '@/features/explore/ScopedToolsPanel';

type Tab = 'overview' | 'links' | 'anchors' | 'history' | 'gap' | 'audit' | 'warehouse';
const TABS: Record<Tab, string> = { overview: 'Overview', links: 'Backlinks', anchors: 'Anchor text', history: 'Changes', gap: 'Backlink Gap', audit: 'Audit', warehouse: 'Warehouse' };
const num = (v: number | null | undefined) => (v === null || v === undefined ? '—' : v.toLocaleString());
const RISK_TONE: Record<string, string> = { high: 'text-status-failed', medium: 'text-status-degraded', low: 'text-ink-secondary', info: 'text-ink-muted', none: 'text-ink-muted' };

function Blocked({ status, reason, action }: { status: string; reason: string | null; action?: MetricAction | null }) {
  const link = actionLink(action ?? null);
  return (
    <div className="border-dashed bg-elevated rounded-card border border-line-subtle p-4">
      <MeasurementBadge status={status as MeasurementStatus} />
      <p className="mt-1 text-[13px] text-ink-secondary">{reason}</p>
      {link ? <Link to={link.to} className="text-[12px] text-accent">{link.label} →</Link> : null}
    </div>
  );
}

function Overview({ projectId, domain }: { projectId: string; domain: string }) {
  const s = useBacklinkSummary(projectId, domain);
  const refs = useReferringDomains(projectId, domain, s.data?.status === 'ESTIMATED');
  if (s.isLoading) return <LoadingSkeleton rows={4} />;
  if (s.error) return <ErrorState error={s.error} />;
  const d = s.data!;
  if (!d.metrics) return <Blocked status={d.status} reason={d.reason} action={d.action} />;
  const m = d.metrics;
  const tiles: [string, string][] = [
    ['Referring domains', num(m.referring_domains)],
    ['Backlinks', num(m.backlinks)],
    ['Domain rank (0–1000)', num(m.domain_rank)],
    ['Dofollow share', m.dofollow_share === null ? '—' : `${Math.round(m.dofollow_share * 100)}%`],
    ['Referring IPs / subnets', `${num(m.referring_ips)} / ${num(m.referring_subnets)}`],
    ['Broken backlinks', num(m.broken_backlinks)],
  ];
  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-6">
        {tiles.map(([label, value]) => (
          <div key={label} className="rounded-card border border-line-subtle bg-surface p-3">
            <div className="text-[11px] text-ink-muted">{label}</div>
            <div className="mt-0.5 text-[18px] font-semibold text-ink-primary">{value}</div>
          </div>
        ))}
      </div>
      <div className="rounded-card border border-line-subtle bg-surface p-3">
        <h3 className="mb-1 text-[13px] font-semibold text-ink-primary">Top referring domains</h3>
        {refs.isLoading ? <LoadingSkeleton rows={3} /> : null}
        {refs.data && refs.data.status !== 'ESTIMATED' ? <Blocked status={refs.data.status} reason={refs.data.reason} /> : null}
        {refs.data?.rows.length ? (
          <table className="w-full text-[12px]">
            <thead className="text-left text-[12px] text-ink-muted"><tr><th className="px-2 py-1.5 font-medium">Domain</th><th className="px-2 py-1.5 text-right font-medium">Rank</th><th className="px-2 py-1.5 text-right font-medium">Links</th><th className="px-2 py-1.5 text-right font-medium">Spam score</th><th className="px-2 py-1.5 font-medium">First seen</th></tr></thead>
            <tbody>
              {refs.data.rows.slice(0, 50).map((r) => (
                <tr key={r.domain} className="border-t border-line-subtle">
                  <td className="px-2 py-1.5 text-ink-primary">{r.domain}{r.nofollow_only ? <span className="ml-1 text-[10px] text-ink-muted">nofollow</span> : null}</td>
                  <td className="px-2 py-1.5 text-right">{num(r.domain_rank)}</td>
                  <td className="px-2 py-1.5 text-right">{num(r.backlinks)}</td>
                  <td className="px-2 py-1.5 text-right">{num(r.spam_score)}</td>
                  <td className="px-2 py-1.5 text-ink-muted">{r.first_seen ? r.first_seen.slice(0, 10) : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
      </div>
      <p className="text-[11px] text-ink-muted">Third-party link index estimate · {d.method} · {d.cached ? `cached ${relativeTime(d.fetched_at)}` : 'fetched now'}. {d.note}</p>
    </div>
  );
}

function Links({ projectId, domain }: { projectId: string; domain: string }) {
  const [status, setStatus] = useState('live');
  const q = useBacklinkList(projectId, domain, status, true);
  return (
    <div className="space-y-3">
      <div className="flex gap-1 text-[12px]" role="tablist">
        {['live', 'new', 'lost'].map((s) => (
          <button key={s} type="button" role="tab" aria-selected={status === s} onClick={() => setStatus(s)} className={cn('rounded-control border px-2 py-1 capitalize', status === s ? 'border-accent bg-accent/10' : 'border-line-subtle text-ink-muted')}>{s}</button>
        ))}
        <span className="ml-auto self-center text-ink-muted">One link per referring domain, strongest first</span>
      </div>
      {q.isLoading ? <LoadingSkeleton rows={5} /> : null}
      {q.error ? <ErrorState error={q.error} /> : null}
      {q.data && q.data.status !== 'ESTIMATED' ? <Blocked status={q.data.status} reason={q.data.reason} /> : null}
      {q.data?.status === 'ESTIMATED' ? (
        <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface">
          <table className="w-full text-[12px]">
            <thead className="text-left text-[12px] text-ink-muted"><tr><th className="px-3 py-2 font-medium">Source page</th><th className="px-3 py-2 font-medium">Anchor → target</th><th className="px-3 py-2 text-right font-medium">Rank</th><th className="px-3 py-2 font-medium">Type</th><th className="px-3 py-2 font-medium">First seen</th></tr></thead>
            <tbody>
              {q.data.rows.map((r) => (
                <tr key={`${r.url_from}-${r.url_to}`} className="border-t border-line-subtle align-top">
                  <td className="max-w-[320px] truncate px-3 py-1.5"><a href={r.url_from} target="_blank" rel="noreferrer noopener nofollow" className="text-ink-primary hover:text-accent">{r.url_from.replace(/^https?:\/\//, '')}</a></td>
                  <td className="px-3 py-1.5"><span className="text-ink-primary">{r.anchor || <em className="text-ink-muted">no anchor</em>}</span><div className="truncate text-[11px] text-ink-muted">{r.url_to.replace(/^https?:\/\//, '')}{r.is_broken ? <span className="ml-1 text-status-failed">broken target</span> : null}</div></td>
                  <td className="px-3 py-1.5 text-right">{num(r.domain_rank)}</td>
                  <td className="px-3 py-1.5">{r.dofollow ? 'dofollow' : <span className="text-ink-muted">nofollow</span>}{r.is_lost ? <span className="ml-1 text-status-failed">lost</span> : r.is_new ? <span className="ml-1 text-status-ok">new</span> : null}</td>
                  <td className="px-3 py-1.5 text-ink-muted">{r.first_seen ? r.first_seen.slice(0, 10) : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {!q.data.rows.length ? <p className="p-3 text-[12px] text-ink-muted">No links in this view.</p> : null}
        </div>
      ) : null}
    </div>
  );
}

function Gap({ projectId, defaults }: { projectId: string; defaults: string[] }) {
  const [rivals, setRivals] = useState(defaults.join(', '));
  const gap = useBacklinkGap(projectId);
  const d = gap.data;
  return (
    <div className="space-y-3">
      <div className="flex items-end gap-2 text-[12px]">
        <label className="flex flex-1 flex-col">Competitors (up to 4, comma separated)
          <input value={rivals} onChange={(e) => setRivals(e.target.value)} placeholder="rival.com, other.com" className="rounded-control border border-line-subtle bg-surface px-2 py-1.5" />
        </label>
        <button type="button" disabled={gap.isPending || !rivals.trim()} onClick={() => gap.mutate({ competitors: rivals.split(',').map((r) => r.trim()).filter(Boolean).slice(0, 4) })} className="rounded-control bg-accent px-4 py-1.5 font-medium text-white hover:bg-accent-hover disabled:opacity-50">
          {gap.isPending ? 'Comparing…' : 'Find prospects'}
        </button>
      </div>
      {gap.error ? <ErrorState error={gap.error} /> : null}
      {d && d.status !== 'ESTIMATED' ? <Blocked status={d.status} reason={d.reason} action={d.action} /> : null}
      {d?.status === 'ESTIMATED' ? (
        <>
          <p className="text-[12px] text-ink-secondary">{num(d.counts.prospects)} domains link to a competitor but not to you · {num(d.counts.linking_to_all_competitors)} link to every competitor · {num(d.counts.shared_with_you)} already link to you and a competitor.</p>
          <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface">
            <table className="w-full text-[12px]">
              <thead className="text-left text-[12px] text-ink-muted">
                <tr><th className="px-3 py-2 font-medium">Prospect domain</th><th className="px-3 py-2 text-right font-medium">Rank</th><th className="px-3 py-2 text-right font-medium">Spam</th>{d.domains.slice(1).map((c) => <th key={c} className="px-3 py-2 text-right font-medium normal-case">{c}</th>)}</tr>
              </thead>
              <tbody>
                {d.prospects.slice(0, 300).map((p) => (
                  <tr key={p.domain} className="border-t border-line-subtle">
                    <td className="px-3 py-1.5 text-ink-primary">{p.domain}</td>
                    <td className="px-3 py-1.5 text-right">{num(p.domain_rank)}</td>
                    <td className={cn('px-3 py-1.5 text-right', (p.spam_score ?? 0) >= 30 && 'text-status-degraded')}>{num(p.spam_score)}</td>
                    {d.domains.slice(1).map((c) => <td key={c} className="px-3 py-1.5 text-right">{c in p.links_to ? `✓ ${num(p.links_to[c])}` : '—'}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {Object.entries(d.skipped_competitors ?? {}).map(([dom, why]) => <p key={dom} className="text-[11px] text-status-degraded">{dom} skipped: {why}</p>)}
          {(d.notes ?? []).map((n) => <p key={n} className="text-[11px] text-ink-muted">{n}</p>)}
          <p className="text-[11px] text-ink-muted">Third-party estimate · {d.method}</p>
        </>
      ) : null}
    </div>
  );
}

function Audit({ projectId }: { projectId: string }) {
  const [started, setStarted] = useState(false);
  const [risk, setRisk] = useState<'flagged' | 'all' | 'high' | 'medium'>('flagged');
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [downloadingDisavow, setDownloadingDisavow] = useState(false);
  const [disavowError, setDisavowError] = useState<Error | null>(null);
  const q = useBacklinkAudit(projectId, started);
  const decide = useBacklinkDecision(projectId);
  const downloadDisavow = async () => {
    setDownloadingDisavow(true);
    setDisavowError(null);
    try {
      const res = await fetch(`${API_BASE}/projects/${projectId}/backlinks/disavow.txt`, { credentials: 'include' });
      if (!res.ok) throw new Error(`Download failed (HTTP ${res.status})`);
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'disavow.txt';
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setDisavowError(err instanceof Error ? err : new Error('Failed to download disavow.txt'));
    } finally {
      setDownloadingDisavow(false);
    }
  };
  if (!started) {
    return (
      <div className="rounded-card border border-line-subtle bg-surface p-4 text-[13px] text-ink-secondary">
        <p>The audit fetches up to 1,000 referring domains and your anchor profile from the link index, flags patterns worth reviewing, and lets you record keep/disavow decisions. Nothing is disavowed automatically.</p>
        <button type="button" onClick={() => setStarted(true)} className="mt-3 inline-flex items-center gap-1 rounded-control bg-accent px-4 py-1.5 text-[12px] font-medium text-white hover:bg-accent-hover"><ShieldAlert className="h-3.5 w-3.5" /> Run backlink audit</button>
      </div>
    );
  }
  if (q.isLoading) return <LoadingSkeleton rows={6} />;
  if (q.error) return <ErrorState error={q.error} />;
  const d = q.data!;
  if (d.status !== 'ESTIMATED' || !d.summary) return <Blocked status={d.status} reason={d.reason} action={d.action} />;
  const rows = d.domains.filter((r) => (risk === 'all' ? true : risk === 'flagged' ? r.flags.length > 0 : r.risk === risk));
  const toggle = (dom: string) => setSelected((s) => { const n = new Set(s); if (n.has(dom)) n.delete(dom); else n.add(dom); return n; });
  const apply = (decision: string | null) => { decide.mutate({ domains: [...selected], decision }); setSelected(new Set()); };
  const rc = d.summary.risk_counts;
  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-card border border-line-subtle bg-surface p-3"><div className="text-[11px] text-ink-muted">Domains analysed</div><div className="text-[18px] font-semibold">{num(d.summary.referring_domains_analysed)} <span className="text-[12px] font-normal text-ink-muted">of {num(d.summary.total_referring_domains)}</span></div></div>
        <div className="rounded-card border border-line-subtle bg-surface p-3"><div className="text-[11px] text-ink-muted">High / medium risk</div><div className="text-[18px] font-semibold"><span className="text-status-failed">{rc.high ?? 0}</span> / <span className="text-status-degraded">{rc.medium ?? 0}</span></div></div>
        <div className="rounded-card border border-line-subtle bg-surface p-3"><div className="text-[11px] text-ink-muted">Reviewed / disavowed</div><div className="text-[18px] font-semibold">{d.summary.reviewed} / {d.summary.disavowed}</div></div>
        <div className="rounded-card border border-line-subtle bg-surface p-3"><div className="text-[11px] text-ink-muted">Exact-match anchors</div><div className={cn('text-[18px] font-semibold', d.anchors?.warning && 'text-status-degraded')}>{d.anchors?.exact_match_share === null || !d.anchors ? '—' : `${Math.round(d.anchors.exact_match_share * 100)}%`}</div></div>
      </div>
      {d.anchors?.warning ? <p className="rounded-card border border-status-degraded/40 bg-status-degraded/10 p-2 text-[12px] text-status-degraded">{d.anchors.warning}</p> : null}
      {d.anchors ? (
        <div className="rounded-card border border-line-subtle bg-surface p-3 text-[12px]">
          <h3 className="mb-1 font-semibold text-ink-primary">Anchor profile</h3>
          <div className="flex flex-wrap gap-3">{Object.entries(d.anchors.distribution).sort((a, b) => b[1].referring_domains - a[1].referring_domains).map(([k, v]) => <span key={k}><span className="capitalize">{k.replace('_', ' ')}</span> <span className="text-ink-muted">{v.share === null ? '—' : `${Math.round(v.share * 100)}%`}</span></span>)}</div>
          <p className="mt-1 text-[11px] text-ink-muted">{d.anchors.method}</p>
        </div>
      ) : null}
      <div className="flex flex-wrap items-center gap-1 text-[12px]">
        {(['flagged', 'high', 'medium', 'all'] as const).map((r) => <button key={r} type="button" aria-pressed={risk === r} onClick={() => setRisk(r)} className={cn('rounded-control border px-2 py-1 capitalize', risk === r ? 'border-accent bg-accent/10' : 'border-line-subtle text-ink-muted')}>{r}</button>)}
        <span className="ml-auto flex gap-1">
          <button type="button" disabled={!selected.size || decide.isPending} onClick={() => apply('keep')} className="rounded-control border border-line-subtle px-2 py-1 disabled:opacity-40">Keep</button>
          <button type="button" disabled={!selected.size || decide.isPending} onClick={() => apply('review')} className="rounded-control border border-line-subtle px-2 py-1 disabled:opacity-40">Review later</button>
          <button type="button" disabled={!selected.size || decide.isPending} onClick={() => apply('disavow')} className="rounded-control border border-status-failed/50 px-2 py-1 text-status-failed disabled:opacity-40">Mark disavow ({selected.size})</button>
          <button type="button" disabled={!selected.size || decide.isPending} onClick={() => apply(null)} className="rounded-control px-2 py-1 text-ink-muted disabled:opacity-40">Clear</button>
          <button type="button" disabled={downloadingDisavow} onClick={() => void downloadDisavow()} className="inline-flex items-center gap-1 rounded-control border border-line-subtle px-2 py-1 disabled:opacity-40"><Download className="h-3 w-3" /> {downloadingDisavow ? 'Downloading…' : 'disavow.txt'}</button>
        </span>
      </div>
      {disavowError ? <ErrorState error={disavowError} /> : null}
      {decide.error ? <ErrorState error={decide.error} /> : null}
      <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface">
        <table className="w-full text-[12px]">
          <thead className="text-left text-[12px] text-ink-muted"><tr><th className="w-6 px-2 py-2" /><th className="px-2 py-2 font-medium">Domain</th><th className="px-2 py-2 font-medium">Risk</th><th className="px-2 py-2 font-medium">Why</th><th className="px-2 py-2 text-right font-medium">Links</th><th className="px-2 py-2 text-right font-medium">Spam</th><th className="px-2 py-2 font-medium">Decision</th></tr></thead>
          <tbody>
            {rows.slice(0, 500).map((r) => (
              <tr key={r.domain} className="border-t border-line-subtle align-top">
                <td className="px-2 py-1.5"><input type="checkbox" aria-label={`Select ${r.domain}`} checked={selected.has(r.domain)} onChange={() => toggle(r.domain)} /></td>
                <td className="px-2 py-1.5 text-ink-primary">{r.domain}</td>
                <td className={cn('px-2 py-1.5 font-medium capitalize', RISK_TONE[r.risk])}>{r.risk}</td>
                <td className="px-2 py-1.5 text-ink-muted">{r.flags.map((f) => f.description).join('; ') || '—'}</td>
                <td className="px-2 py-1.5 text-right">{num(r.backlinks)}</td>
                <td className="px-2 py-1.5 text-right">{num(r.spam_score)}</td>
                <td className="px-2 py-1.5 capitalize">{r.decision ? <span className={r.decision.decision === 'disavow' ? 'text-status-failed' : ''}>{r.decision.decision}</span> : <span className="text-ink-muted">—</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {!rows.length ? <p className="p-3 text-[12px] text-ink-muted">No domains in this view.</p> : null}
      </div>
      <p className="text-[11px] text-ink-muted">{d.method} The disavow file contains only domains a person marked “disavow”; upload it yourself in Google Search Console.</p>
    </div>
  );
}

export function BacklinkResearchPage() {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const { project, isLoading } = useActiveProject();
  const tab = (params.get('tab') as Tab) || 'overview';
  const domain = params.get('domain') ?? '';
  const [draft, setDraft] = useState(domain);
  if (isLoading) return <LoadingSkeleton rows={5} />;
  if (!project) return <EmptyState title="No project yet" description="Create a project to research backlinks." actionLabel="Create project" onAction={() => navigate('/projects?new=1')} />;
  const set = (next: Record<string, string>) => setParams({ ...Object.fromEntries(params), ...next });
  return (
    <div className="space-y-4">
      <PageHeader title="Backlinks" actions={<ModuleReportButton pid={project.project_id} module="backlinks" />} description="Link inventory, competitor gap and audit from the DataForSEO link index — third-party estimates." />
      {tab === 'overview' || tab === 'links' || tab === 'anchors' || tab === 'history' ? (
        <form className="flex gap-2 text-[12px]" onSubmit={(e) => { e.preventDefault(); set({ domain: draft.trim() }); }}>
          <input value={draft} onChange={(e) => setDraft(e.target.value)} placeholder={`${project.primary_domain} (or any domain)`} aria-label="Domain" className="flex-1 rounded-control border border-line-subtle bg-surface px-3 py-1.5" />
          <button type="submit" className="rounded-control bg-accent px-4 font-medium text-white hover:bg-accent-hover">Analyse</button>
        </form>
      ) : null}
      <div role="tablist" className="flex gap-1 border-b border-line-subtle text-[13px]">
        {(Object.keys(TABS) as Tab[]).map((t) => (
          <button key={t} type="button" role="tab" aria-selected={tab === t} onClick={() => set({ tab: t })} className={cn('-mb-px border-b-2 px-3 py-1.5', tab === t ? 'border-accent text-ink-primary' : 'border-transparent text-ink-muted')}>{TABS[t]}</button>
        ))}
      </div>
      {tab === 'overview' ? <Overview projectId={project.project_id} domain={domain} /> : null}
      {tab === 'links' ? <Links projectId={project.project_id} domain={domain} /> : null}
      {tab === 'anchors' ? <BacklinkAnchors projectId={project.project_id} domain={domain} /> : null}
      {tab === 'history' ? <BacklinkHistory projectId={project.project_id} domain={domain} /> : null}
      {tab === 'gap' ? <Gap projectId={project.project_id} defaults={project.competitors.map((c) => c.hostname).slice(0, 4)} /> : null}
      {tab === 'audit' ? <Audit projectId={project.project_id} /> : null}
      {tab === 'warehouse' ? (
        <WarehouseLinksTab
          projectId={project.project_id}
          domain={domain}
          defaultCompetitors={project.competitors.map((c) => c.hostname).slice(0, 4)}
        />
      ) : null}
      <ScopedToolsPanel
        title="External Authority Providers & Sync"
        description="Connect external authority data sources, check coverage, inspect findings, and track sync jobs."
        prefixes={['/external-authority/']}
      />
    </div>
  );
}
