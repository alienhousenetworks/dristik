/**
 * Complete issue register: the same evidence-backed data the five audit PDFs print
 * in Appendix F–J, shown on each category page with respect to its own sections.
 *
 * Backend: GET /reports/{auditId}/issue-register (summary + filtered issues) and
 * GET /reports/{auditId}/issue-register/issues/{iid} (every affected URL, paginated).
 */
import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { ChevronDown, ChevronRight, Download } from 'lucide-react';
import { useNavigate } from '@/lib/projectRouting';
import { api, API_BASE } from '@/api/client';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { ProvenanceBadge } from '@/components/trust/ProvenanceBadge';
import { SeverityBadge } from '@/components/trust/SeverityBadge';
import { cn } from '@/lib/cn';

// --------------------------------------------------------------------------- types

export type RegisterPillar = 'SEO' | 'GEO' | 'AEO' | 'CRO';
export type RegisterTier = 'CRITICAL' | 'HIGH' | 'MEDIUM' | 'LOW' | 'MINOR';

export interface RegisterInstance {
  path: string;
  detail: string;
  selector: string;
}

export interface RegisterIssue {
  iid: string;
  key: string;
  pillar: RegisterPillar;
  pillars: RegisterPillar[];
  tier: RegisterTier;
  tier_label: string;
  triage: 'broken' | 'risk';
  title: string;
  observed: string;
  expected: string;
  fix: string;
  analysis: string;
  analysis_is_ai: boolean;
  source: string;
  source_refs: string[];
  instances: RegisterInstance[];
  instance_total?: number;
  url_count: number;
  templates: Record<string, number>;
  finding_ref: string;
  is_finding: boolean;
  confidence: number | null;
}

export interface RegisterHypothesis {
  hid: string;
  statement: string;
  pillar: RegisterPillar;
  source: string;
  supporting: string[];
  contradicting: string[];
  evidence_ids: string[];
  confidence: number | null;
  confidence_label: string;
  why_unverified: string[];
  validate_with: string[];
  analysis: string;
  source_ref: string;
}

export interface RegisterPassed {
  pillar: RegisterPillar;
  name: string;
  source: string;
  observed: string;
}

export interface RegisterNotTested {
  pillar: RegisterPillar;
  name: string;
  source: string;
  reason: string;
  unlock: string;
}

export interface RegisterRecon {
  source: string;
  measured: number;
  issues: number;
  passed: number;
  not_tested: number;
  excluded: number;
  note: string;
  balanced: boolean;
}

export interface AnswerQualityRow {
  query: string;
  question_type: string;
  score: number | null;
  after_score: number | null;
  citation_probability: number | null;
  detected_answer: string;
  suggested_answer: string;
  evidence_snippet: string;
  gap_analysis: string;
  is_ai: boolean;
}

export interface GrowthRow {
  id: string;
  title: string;
  description: string;
  strategic_value: string;
  effort: string;
  expected_impact: string;
  action_plan: string;
}

export interface IssueRegisterPayload {
  analysis_id: string;
  domain: string;
  pillar: RegisterPillar | null;
  tiers: Array<{ key: RegisterTier; label: string }>;
  summary: {
    tier_counts: Record<string, Record<RegisterTier, number>>;
    passed: Record<string, number>;
    not_tested: Record<string, number>;
    hypotheses: Record<string, number>;
    pillar_names: Record<RegisterPillar, string>;
  };
  filters: { templates: string[]; sources: string[] };
  total: number;
  offset: number;
  limit: number;
  issues: RegisterIssue[];
  passed: RegisterPassed[];
  not_tested: RegisterNotTested[];
  hypotheses: RegisterHypothesis[];
  business_context: Array<{ id: string; title: string; suggestion: string; basis: string; source_id: string }>;
  recon: RegisterRecon[];
  coverage: {
    pages_inspected?: number;
    urls_discovered?: number;
    coverage_pct?: number | null;
    sampling_status?: string;
    discovery_truncated?: boolean;
    untested_discovered_urls?: string[];
    orphan_candidates?: string[];
    orphan_candidates_note?: string;
  };
  answer_quality: AnswerQualityRow[];
  growth_opportunities: GrowthRow[];
}

const TIERS: RegisterTier[] = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'MINOR'];
const TIER_LABEL: Record<RegisterTier, string> = {
  CRITICAL: 'Critical',
  HIGH: 'High',
  MEDIUM: 'Medium',
  LOW: 'Low',
  MINOR: 'Minor improvement',
};

// --------------------------------------------------------------------------- data

export function useIssueRegister(auditId: string | null, pillar: RegisterPillar | null) {
  return useQuery({
    queryKey: ['issue-register', auditId, pillar ?? 'ALL'],
    queryFn: () =>
      api.get<IssueRegisterPayload>(
        `/reports/${auditId}/issue-register?limit=500&instance_limit=25${pillar ? `&pillar=${pillar}` : ''}`,
      ),
    enabled: Boolean(auditId),
    retry: false,
    staleTime: 60_000,
    select: normalizeRegister,
  });
}

/** Tolerate partial payloads (older backends, proxies): every list defaults to empty. */
function normalizeRegister(raw: IssueRegisterPayload): IssueRegisterPayload {
  const r = (raw ?? {}) as Partial<IssueRegisterPayload>;
  const summary = (r.summary ?? {}) as Partial<IssueRegisterPayload['summary']>;
  return {
    analysis_id: r.analysis_id ?? '',
    domain: r.domain ?? '',
    pillar: r.pillar ?? null,
    tiers: r.tiers ?? [],
    summary: {
      tier_counts: summary.tier_counts ?? {},
      passed: summary.passed ?? {},
      not_tested: summary.not_tested ?? {},
      hypotheses: summary.hypotheses ?? {},
      pillar_names: summary.pillar_names ?? { SEO: 'SEO', GEO: 'GEO', AEO: 'AEO', CRO: 'CRO' },
    },
    filters: r.filters ?? { templates: [], sources: [] },
    total: r.total ?? 0,
    offset: r.offset ?? 0,
    limit: r.limit ?? 0,
    issues: (r.issues ?? []).map((i) => ({ ...i, instances: i.instances ?? [], pillars: i.pillars ?? [], source_refs: i.source_refs ?? [], templates: i.templates ?? {} })),
    passed: r.passed ?? [],
    not_tested: r.not_tested ?? [],
    hypotheses: (r.hypotheses ?? []).map((h) => ({ ...h, supporting: h.supporting ?? [], contradicting: h.contradicting ?? [], evidence_ids: h.evidence_ids ?? [], why_unverified: h.why_unverified ?? [], validate_with: h.validate_with ?? [] })),
    business_context: r.business_context ?? [],
    recon: r.recon ?? [],
    coverage: r.coverage ?? {},
    answer_quality: r.answer_quality ?? [],
    growth_opportunities: r.growth_opportunities ?? [],
  };
}

// --------------------------------------------------------------------------- primitives

function Card({ title, subtitle, actions, children }: { title: string; subtitle?: string; actions?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-4">
      <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="text-[13px] font-semibold text-ink-primary">{title}</h2>
          {subtitle ? <p className="mt-0.5 max-w-3xl text-[12px] text-ink-muted">{subtitle}</p> : null}
        </div>
        {actions}
      </div>
      {children}
    </section>
  );
}

export function TierBadge({ tier }: { tier: RegisterTier }) {
  if (tier === 'MINOR') {
    return (
      <span className="inline-flex items-center rounded-[6px] border border-[var(--sev-info)]/30 bg-[var(--sev-info-bg)] px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wide text-[var(--sev-info)]">
        Minor
      </span>
    );
  }
  return <SeverityBadge severity={tier} />;
}

function Muted({ children }: { children: React.ReactNode }) {
  return <p className="text-[12px] text-ink-muted">{children}</p>;
}

// --------------------------------------------------------------------------- summary

export function TierSummary({ data, pillar }: { data: IssueRegisterPayload; pillar: RegisterPillar | null }) {
  const scopes: Array<RegisterPillar | null> = pillar ? [pillar] : [null, 'SEO', 'GEO', 'AEO', 'CRO'];
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-[12px]">
        <thead>
          <tr className="border-b border-line-subtle text-left text-ink-muted">
            <th className="py-1.5 pr-3 font-medium">Scope</th>
            {TIERS.map((t) => (
              <th key={t} className="py-1.5 pr-3 font-medium">{TIER_LABEL[t].split(' ')[0]}</th>
            ))}
            <th className="py-1.5 pr-3 font-medium">Passed</th>
            <th className="py-1.5 pr-3 font-medium">Not tested</th>
            <th className="py-1.5 pr-3 font-medium">Unverified</th>
          </tr>
        </thead>
        <tbody>
          {scopes.map((s) => {
            const k = s ?? 'ALL';
            const c = data.summary.tier_counts[k] ?? ({} as Record<RegisterTier, number>);
            return (
              <tr key={k} className="border-b border-line-subtle/60">
                <td className="py-1.5 pr-3 font-medium text-ink-primary">{s ? data.summary.pillar_names[s] : 'All pillars'}</td>
                {TIERS.map((t) => (
                  <td
                    key={t}
                    className={cn(
                      'py-1.5 pr-3 font-mono',
                      (t === 'CRITICAL' || t === 'HIGH') && (c[t] ?? 0) > 0 ? 'font-semibold text-[var(--sev-high)]' : 'text-ink-secondary',
                    )}
                  >
                    {c[t] ?? 0}
                  </td>
                ))}
                <td className="py-1.5 pr-3 font-mono text-ink-secondary">{data.summary.passed[k] ?? 0}</td>
                <td className="py-1.5 pr-3 font-mono text-ink-secondary">{data.summary.not_tested[k] ?? 0}</td>
                <td className="py-1.5 pr-3 font-mono text-ink-secondary">{data.summary.hypotheses[k] ?? 0}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="mt-2 text-[11.5px] text-ink-muted">
        Distinct issues: confirmed findings plus every measured issue not already covered by a finding. Rows that only add
        per-URL detail to a finding are not counted twice. Unverified hypotheses are never counted as issues.
      </p>
    </div>
  );
}

// --------------------------------------------------------------------------- issues

function InstancesTable({ auditId, issue }: { auditId: string; issue: RegisterIssue }) {
  const total = issue.instance_total ?? issue.instances.length;
  const [all, setAll] = useState(false);
  const full = useQuery({
    queryKey: ['issue-register', 'item', auditId, issue.iid],
    queryFn: () => api.get<RegisterIssue>(`/reports/${auditId}/issue-register/issues/${issue.iid}?limit=2000`),
    enabled: all && total > issue.instances.length,
    retry: false,
  });
  const rows = all && full.data ? full.data.instances : issue.instances;
  if (!rows.length) return null;
  return (
    <div className="mt-2">
      <table className="w-full text-[11.5px]">
        <thead>
          <tr className="border-b border-line-subtle text-left text-ink-muted">
            <th className="w-[34%] py-1 pr-3 font-medium">URL</th>
            <th className="py-1 pr-3 font-medium">Measured detail</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((x, i) => (
            <tr key={`${x.path}-${i}`} className="border-b border-line-subtle/50 align-top">
              <td className="break-all py-1 pr-3 font-mono text-ink-primary">{x.path === 'site' ? 'site-wide' : x.path}</td>
              <td className="break-words py-1 pr-3 text-ink-secondary">
                {x.detail || '—'}
                {x.selector ? <span className="ml-1 font-mono text-ink-muted">{x.selector}</span> : null}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {total > rows.length ? (
        <button
          type="button"
          onClick={() => setAll(true)}
          disabled={full.isFetching}
          className="mt-1.5 text-[12px] font-medium text-accent hover:underline disabled:opacity-60"
        >
          {full.isFetching ? 'Loading…' : `Show all ${total.toLocaleString()} affected rows`}
        </button>
      ) : null}
      {full.error ? <ErrorState error={full.error} /> : null}
    </div>
  );
}

function IssueRow({ auditId, issue, onOpenFinding }: { auditId: string; issue: RegisterIssue; onOpenFinding?: (findingRef: string) => void }) {
  const [open, setOpen] = useState(false);
  const tmpl = Object.entries(issue.templates).sort((a, b) => b[1] - a[1]);
  return (
    <li className="border-b border-line-subtle/70 last:border-b-0">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="flex w-full items-start gap-2 py-2.5 text-left hover:bg-elevated/50"
      >
        {open ? <ChevronDown className="mt-0.5 h-3.5 w-3.5 shrink-0 text-ink-muted" /> : <ChevronRight className="mt-0.5 h-3.5 w-3.5 shrink-0 text-ink-muted" />}
        <span className="w-[74px] shrink-0 font-mono text-[11px] text-accent">{issue.iid}</span>
        <TierBadge tier={issue.tier} />
        <span className="min-w-0 flex-1">
          <span className="block text-[13px] font-medium text-ink-primary">{issue.title}</span>
          {issue.observed ? <span className="mt-0.5 block truncate text-[12px] text-ink-muted">{issue.observed}</span> : null}
        </span>
        <span className="shrink-0 text-right text-[11.5px] text-ink-muted">
          <span className="font-mono text-ink-secondary">{issue.url_count}</span> URL{issue.url_count === 1 ? '' : 's'}
          <span className="block">{issue.source}</span>
        </span>
      </button>
      {open ? (
        <div className="space-y-1.5 pb-3 pl-[26px] text-[12.5px] text-ink-secondary">
          <div className="flex flex-wrap items-center gap-1.5">
            {issue.is_finding ? (
              <button
                type="button"
                onClick={() => onOpenFinding?.(issue.iid)}
                className="rounded-[6px] border border-line-subtle px-1.5 py-0.5 text-[11px] font-medium text-accent hover:bg-elevated"
              >
                Confirmed finding · open full write-up
              </button>
            ) : null}
            {issue.finding_ref ? (
              <button
                type="button"
                onClick={() => onOpenFinding?.(issue.finding_ref)}
                className="rounded-[6px] border border-line-subtle px-1.5 py-0.5 font-mono text-[11px] text-accent hover:bg-elevated"
              >
                Adds detail to {issue.finding_ref}
              </button>
            ) : null}
            {issue.pillars.length ? <span className="text-[11.5px] text-ink-muted">Also affects {issue.pillars.join(', ')}</span> : null}
            {issue.confidence != null ? <span className="text-[11.5px] text-ink-muted">· confidence {issue.confidence.toFixed(2)}</span> : null}
          </div>
          {issue.observed ? <p><b className="text-ink-primary">Observed.</b> {issue.observed}</p> : null}
          {issue.expected ? <p><b className="text-ink-primary">Expected.</b> {issue.expected}</p> : null}
          {issue.analysis ? (
            <p className="flex flex-wrap items-start gap-1.5">
              <b className="text-ink-primary">Analysis.</b>
              {issue.analysis_is_ai ? <ProvenanceBadge epistemicClass="AI_INFERRED" /> : null}
              <span>{issue.analysis}</span>
            </p>
          ) : null}
          {issue.fix ? <p><b className="text-ink-primary">Fix.</b> {issue.fix}</p> : null}
          <p className="text-[11.5px] text-ink-muted">
            Evidence: {issue.source_refs.filter(Boolean).join(', ') || issue.source}
            {tmpl.length ? ` · Templates: ${tmpl.map(([k, v]) => `${k} ${v}`).join(', ')}` : ''}
          </p>
          <InstancesTable auditId={auditId} issue={issue} />
        </div>
      ) : null}
    </li>
  );
}

export function IssueList({
  auditId,
  issues,
  emptyText,
  onOpenFinding,
  initial = 15,
}: {
  auditId: string;
  issues: RegisterIssue[];
  emptyText: string;
  onOpenFinding?: (findingRef: string) => void;
  initial?: number;
}) {
  const [tier, setTier] = useState<RegisterTier | 'ALL'>('ALL');
  const [q, setQ] = useState('');
  const [hideLinked, setHideLinked] = useState(false);
  const [limit, setLimit] = useState(initial);
  const filtered = useMemo(() => {
    const qq = q.trim().toLowerCase();
    return issues.filter(
      (i) =>
        (tier === 'ALL' || i.tier === tier) &&
        (!hideLinked || !i.finding_ref) &&
        (!qq || `${i.iid} ${i.title} ${i.observed} ${i.source} ${i.instances.map((x) => x.path).join(' ')}`.toLowerCase().includes(qq)),
    );
  }, [issues, tier, q, hideLinked]);
  if (!issues.length) return <Muted>{emptyText}</Muted>;
  return (
    <div>
      <div className="mb-2 flex flex-wrap items-center gap-1.5 text-[12px]">
        {(['ALL', ...TIERS] as const).map((t) => {
          const n = t === 'ALL' ? issues.length : issues.filter((i) => i.tier === t).length;
          if (t !== 'ALL' && !n) return null;
          return (
            <button
              key={t}
              type="button"
              onClick={() => setTier(t)}
              className={cn(
                'rounded-control px-2 py-1 font-medium',
                tier === t ? 'bg-accent-soft text-accent' : 'text-ink-secondary hover:bg-elevated',
              )}
            >
              {t === 'ALL' ? 'All' : TIER_LABEL[t]} <span className="font-mono opacity-70">{n}</span>
            </button>
          );
        })}
        <label className="ml-1 inline-flex items-center gap-1 text-ink-secondary">
          <input type="checkbox" checked={hideLinked} onChange={(e) => setHideLinked(e.target.checked)} />
          Hide rows that only add detail to a finding
        </label>
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Filter by ID, text or URL"
          className="ml-auto w-56 rounded-control border border-line-subtle bg-surface px-2 py-1 text-[12px] text-ink-primary"
        />
      </div>
      <ul>
        {filtered.slice(0, limit).map((i) => (
          <IssueRow key={i.iid} auditId={auditId} issue={i} onOpenFinding={onOpenFinding} />
        ))}
      </ul>
      {filtered.length > limit ? (
        <button type="button" onClick={() => setLimit((l) => l + 50)} className="mt-2 text-[12px] font-medium text-accent hover:underline">
          Show {Math.min(50, filtered.length - limit)} more of {filtered.length - limit} remaining
        </button>
      ) : null}
      {!filtered.length ? <Muted>No issues match these filters.</Muted> : null}
    </div>
  );
}

// --------------------------------------------------------------------------- hypotheses

export function HypothesisList({ hypotheses }: { hypotheses: RegisterHypothesis[] }) {
  if (!hypotheses.length) {
    return <Muted>No unverified hypotheses for this scope. Hypotheses that repeated a confirmed finding or a measured issue are counted once, there.</Muted>;
  }
  return (
    <ul className="space-y-3">
      {hypotheses.map((h) => (
        <li key={h.hid} className="rounded-card border border-dashed border-line-subtle bg-surface p-4">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-[11px] text-ink-muted">{h.hid}</span>
            <ProvenanceBadge epistemicClass="HYPOTHESIS" />
            <span className="text-[11.5px] text-ink-muted">
              {h.pillar} · {h.source} ·{' '}
              {h.confidence != null ? `confidence ${h.confidence.toFixed(2)}${h.confidence_label ? ` (${h.confidence_label})` : ''}` : h.confidence_label ? `confidence: ${h.confidence_label}` : 'confidence not recorded'}
            </span>
          </div>
          <div className="mt-1.5 text-[14px] font-semibold text-ink-primary">{h.statement}</div>
          <div className="mt-2 grid gap-3 text-[12.5px] text-ink-secondary md:grid-cols-2">
            <div>
              <div className="font-medium text-ink-primary">Supporting evidence</div>
              {h.supporting.length ? (
                <ul className="mt-1 list-disc space-y-0.5 pl-4">{h.supporting.map((s, i) => <li key={i}>{s}</li>)}</ul>
              ) : (
                <Muted>No supporting evidence record was captured.</Muted>
              )}
              {h.evidence_ids.length ? <p className="mt-1 font-mono text-[11px] text-ink-muted">{h.evidence_ids.join(', ')}</p> : null}
              {h.contradicting.length ? (
                <>
                  <div className="mt-2 font-medium text-ink-primary">Contradicting evidence</div>
                  <ul className="mt-1 list-disc space-y-0.5 pl-4">{h.contradicting.map((s, i) => <li key={i}>{s}</li>)}</ul>
                </>
              ) : null}
            </div>
            <div>
              <div className="font-medium text-ink-primary">Why it remains unverified</div>
              <p className="mt-1">{h.why_unverified.join(' ')}</p>
              {h.validate_with.length ? (
                <>
                  <div className="mt-2 font-medium text-ink-primary">What would validate it</div>
                  <ul className="mt-1 list-disc space-y-0.5 pl-4">{h.validate_with.map((s, i) => <li key={i}>{s}</li>)}</ul>
                </>
              ) : null}
            </div>
          </div>
          {h.analysis ? (
            <p className="mt-2 flex flex-wrap items-start gap-1.5 text-[12px] text-ink-secondary">
              {h.analysis.toLowerCase().startsWith('ai review') ? <ProvenanceBadge epistemicClass="AI_INFERRED" /> : null}
              {h.analysis}
            </p>
          ) : null}
        </li>
      ))}
    </ul>
  );
}

// --------------------------------------------------------------------------- other panels

export function PassedList({ rows }: { rows: RegisterPassed[] }) {
  const [limit, setLimit] = useState(20);
  if (!rows.length) return <Muted>No passing checks were recorded for this scope.</Muted>;
  return (
    <div>
      <table className="w-full text-[12px]">
        <tbody>
          {rows.slice(0, limit).map((p, i) => (
            <tr key={i} className="border-b border-line-subtle/50 align-top">
              <td className="w-10 py-1 pr-2 font-mono text-[11px] text-[var(--status-ok)]">{p.pillar}</td>
              <td className="py-1 pr-3 font-medium text-ink-primary">{p.name}</td>
              <td className="w-36 py-1 pr-3 text-ink-muted">{p.source}</td>
              <td className="py-1 text-ink-secondary">{p.observed || '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length > limit ? (
        <button type="button" onClick={() => setLimit(rows.length)} className="mt-1.5 text-[12px] font-medium text-accent hover:underline">
          Show all {rows.length}
        </button>
      ) : null}
    </div>
  );
}

export function NotTestedList({ rows }: { rows: RegisterNotTested[] }) {
  const [limit, setLimit] = useState(20);
  if (!rows.length) return <Muted>Everything in scope was measured.</Muted>;
  return (
    <div>
      <table className="w-full text-[12px]">
        <thead>
          <tr className="border-b border-line-subtle text-left text-ink-muted">
            <th className="py-1 pr-2 font-medium">Pillar</th>
            <th className="py-1 pr-3 font-medium">Check</th>
            <th className="py-1 pr-3 font-medium">Why not tested</th>
            <th className="py-1 font-medium">Needs</th>
          </tr>
        </thead>
        <tbody>
          {rows.slice(0, limit).map((n, i) => (
            <tr key={i} className="border-b border-line-subtle/50 align-top">
              <td className="py-1 pr-2 font-mono text-[11px] text-ink-muted">{n.pillar}</td>
              <td className="py-1 pr-3 text-ink-primary">{n.name}<span className="block text-[11px] text-ink-muted">{n.source}</span></td>
              <td className="py-1 pr-3 text-ink-secondary">{n.reason || '—'}</td>
              <td className="py-1 text-ink-secondary">{n.unlock || '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length > limit ? (
        <button type="button" onClick={() => setLimit(rows.length)} className="mt-1.5 text-[12px] font-medium text-accent hover:underline">
          Show all {rows.length}
        </button>
      ) : null}
    </div>
  );
}

function UrlChips({ urls }: { urls: string[] }) {
  const [limit, setLimit] = useState(60);
  return (
    <div>
      <div className="flex flex-wrap gap-1">
        {urls.slice(0, limit).map((u) => (
          <span key={u} className="rounded-[6px] border border-line-subtle bg-elevated px-1.5 py-0.5 font-mono text-[11px] text-ink-secondary">{u}</span>
        ))}
      </div>
      {urls.length > limit ? (
        <button type="button" onClick={() => setLimit(urls.length)} className="mt-1.5 text-[12px] font-medium text-accent hover:underline">
          Show all {urls.length.toLocaleString()}
        </button>
      ) : null}
    </div>
  );
}

export function CoveragePanel({ data }: { data: IssueRegisterPayload }) {
  const c = data.coverage;
  const un = c.untested_discovered_urls ?? [];
  const oc = c.orphan_candidates ?? [];
  return (
    <div className="space-y-3 text-[12.5px] text-ink-secondary">
      <p>
        <span className="font-mono text-ink-primary">{c.pages_inspected ?? 0}</span> of{' '}
        <span className="font-mono text-ink-primary">{(c.urls_discovered ?? 0).toLocaleString()}</span> discovered URLs inspected
        {c.coverage_pct != null ? ` (${c.coverage_pct}%)` : ''} · crawl mode {c.sampling_status || '—'}
        {c.discovery_truncated ? ' · discovery truncated' : ''}.
      </p>
      {un.length ? (
        <div>
          <div className="mb-1 font-medium text-ink-primary">Discovered but not inspected ({un.length.toLocaleString()})</div>
          <UrlChips urls={un} />
        </div>
      ) : null}
      {oc.length ? (
        <div>
          <div className="mb-1 font-medium text-ink-primary">Orphan candidates, not verified ({oc.length.toLocaleString()})</div>
          <p className="mb-1 text-[11.5px] text-ink-muted">{c.orphan_candidates_note}</p>
          <UrlChips urls={oc} />
        </div>
      ) : null}
    </div>
  );
}

export function ReconTable({ rows }: { rows: RegisterRecon[] }) {
  return (
    <table className="w-full text-[12px]">
      <thead>
        <tr className="border-b border-line-subtle text-left text-ink-muted">
          <th className="py-1 pr-3 font-medium">Source</th>
          <th className="py-1 pr-2 font-medium">Measured</th>
          <th className="py-1 pr-2 font-medium">Issues</th>
          <th className="py-1 pr-2 font-medium">Passed</th>
          <th className="py-1 pr-2 font-medium">Not tested</th>
          <th className="py-1 pr-2 font-medium">Excluded</th>
          <th className="py-1 font-medium">Check</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.source} className="border-b border-line-subtle/50 align-top">
            <td className="py-1 pr-3 text-ink-primary">
              {r.source}
              {r.note ? <span className="block text-[11px] text-ink-muted">{r.note}</span> : null}
            </td>
            <td className="py-1 pr-2 font-mono">{r.measured.toLocaleString()}</td>
            <td className="py-1 pr-2 font-mono">{r.issues.toLocaleString()}</td>
            <td className="py-1 pr-2 font-mono">{r.passed.toLocaleString()}</td>
            <td className="py-1 pr-2 font-mono">{r.not_tested.toLocaleString()}</td>
            <td className="py-1 pr-2 font-mono">{r.excluded.toLocaleString()}</td>
            <td className={cn('py-1 font-medium', r.balanced ? 'text-[var(--status-ok)]' : 'text-[var(--sev-critical)]')}>
              {r.balanced ? 'Balanced' : 'Mismatch'}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function AnswerQualityTable({ rows }: { rows: AnswerQualityRow[] }) {
  if (!rows.length) return <Muted>No buyer queries were evaluated in this run.</Muted>;
  return (
    <div className="space-y-2">
      <p className="flex flex-wrap items-center gap-1.5 text-[12px] text-ink-muted">
        <ProvenanceBadge epistemicClass="AI_INFERRED" /> Each query was answered from the site's own content and scored by the analysis
        model (0–10). “After fix” is a projection, not a measurement.
      </p>
      <ul className="space-y-2">
        {rows.map((r, i) => (
          <li key={i} className="rounded-control border border-line-subtle p-3 text-[12.5px]">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <span className="font-medium text-ink-primary">{r.query}</span>
              <span className="font-mono text-[12px] text-ink-secondary">
                now {r.score ?? '—'}/10 → after fix {r.after_score ?? '—'}/10
                {r.citation_probability != null ? ` · citation odds ${Math.round(r.citation_probability * 100)}%` : ''}
              </span>
            </div>
            {r.question_type ? <div className="text-[11.5px] text-ink-muted">{r.question_type}</div> : null}
            {r.detected_answer ? <p className="mt-1 text-ink-secondary"><b className="text-ink-primary">What the site supports.</b> {r.detected_answer}</p> : null}
            {r.evidence_snippet ? <p className="mt-0.5 text-[11.5px] italic text-ink-muted">“{r.evidence_snippet}”</p> : null}
            {r.gap_analysis ? <p className="mt-1 text-ink-secondary"><b className="text-ink-primary">Gap.</b> {r.gap_analysis}</p> : null}
            {r.suggested_answer ? <p className="mt-1 text-ink-secondary"><b className="text-ink-primary">Answer once fixed.</b> {r.suggested_answer}</p> : null}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function GrowthList({ rows }: { rows: GrowthRow[] }) {
  if (!rows.length) return <Muted>No growth opportunities with usable content were recorded.</Muted>;
  return (
    <ul className="space-y-2">
      {rows.map((o) => (
        <li key={o.id || o.title} className="rounded-control border border-line-subtle p-3 text-[12.5px]">
          <div className="font-medium text-ink-primary">{o.title}</div>
          <div className="text-[11.5px] text-ink-muted">Value {o.strategic_value || '—'} · effort {o.effort || '—'}</div>
          {o.description ? <p className="mt-1 text-ink-secondary">{o.description}</p> : null}
          {o.expected_impact ? <p className="mt-1 text-ink-secondary"><b className="text-ink-primary">Expected impact.</b> {o.expected_impact}</p> : null}
          {o.action_plan ? <p className="mt-1 text-ink-secondary"><b className="text-ink-primary">Plan.</b> {o.action_plan}</p> : null}
        </li>
      ))}
    </ul>
  );
}

export function BusinessContextList({ rows }: { rows: IssueRegisterPayload['business_context'] }) {
  if (!rows.length) return null;
  return (
    <table className="w-full text-[12px]">
      <tbody>
        {rows.map((b) => (
          <tr key={b.id} className="border-b border-line-subtle/50 align-top">
            <td className="w-14 py-1 pr-2 font-mono text-[11px] text-ink-muted">{b.id}</td>
            <td className="py-1 pr-3 text-ink-primary">{b.title}</td>
            <td className="py-1 pr-3 text-ink-secondary">{b.suggestion || '—'}</td>
            <td className="w-24 py-1 text-[11px] text-ink-muted">{b.basis}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

// --------------------------------------------------------------------------- category mapping

type Block =
  | 'summary'
  | 'issues'
  | 'hypotheses'
  | 'passed'
  | 'notTested'
  | 'coverage'
  | 'recon'
  | 'business'
  | 'answerQuality'
  | 'growth';

interface SectionSpec {
  title: string;
  subtitle: string;
  /** Issue key prefixes or source names; empty = every issue of the pillar. */
  match?: string[];
  blocks: Block[];
}

const ALL_PILLAR: Block[] = ['summary', 'issues', 'passed', 'notTested', 'hypotheses'];

export const CATEGORY_REGISTER_SECTIONS: Record<RegisterPillar, Record<string, SectionSpec>> = {
  SEO: {
    overview: { title: 'Every measured SEO issue, by severity', subtitle: 'Counts from the complete issue register (the same data as the SEO PDF, Appendix F).', blocks: ['summary'] },
    technical: { title: 'Scoring checks & diagnostic tests', subtitle: 'Every rule the scoring engine and the diagnostic inventory evaluated.', match: ['check:', 'diag:', 'Scoring check', 'Diagnostic test'], blocks: ['issues', 'passed', 'notTested'] },
    crawl: { title: 'Crawl, status codes & coverage', subtitle: 'Per-page crawl records, fetch failures and URLs found but not inspected.', match: ['page:', 'link:fetch_failed'], blocks: ['issues', 'coverage'] },
    indexation: { title: 'Indexability & canonical issues', subtitle: 'Per-URL indexability and canonical records.', match: ['page:noindex', 'page:canonical', 'content:cannibal'], blocks: ['issues'] },
    'on-page': { title: 'Every title, description & heading issue', subtitle: 'Each affected URL with the measured text, length and pixel width.', match: ['meta:', 'heading:'], blocks: ['issues'] },
    keywords: { title: 'SERP snippet issues', subtitle: 'Titles and descriptions that Google will truncate.', match: ['meta:too_long', 'meta:too_short'], blocks: ['issues'] },
    'content-intent': { title: 'Content issues', subtitle: 'Thin pages, cannibalisation and unverifiable claims.', match: ['page:thin', 'content:', 'claims:'], blocks: ['issues'] },
    links: { title: 'Every broken link & redirect', subtitle: 'Link-checker results with the page each broken link is on.', match: ['link:', 'arch:', 'page:redirect_chain'], blocks: ['issues', 'coverage'] },
    performance: { title: 'Performance issues by URL', subtitle: 'Lab TTFB, render-blocking resources and layout-shift images.', match: ['perf:', 'img:dimensions'], blocks: ['issues'] },
    schema: { title: 'Structured-data issues', subtitle: 'Schema validation, product/offer completeness and recommended types.', match: ['schema:', 'sig:faq_schema'], blocks: ['issues'] },
    media: { title: 'Every flagged image', subtitle: 'Format, alt attribute, dimensions and transport, image by image.', match: ['img:'], blocks: ['issues'] },
    mobile: { title: 'Mobile issues', subtitle: 'Viewport meta and above-the-fold defects on small screens.', match: ['page:viewport', 'vp:'], blocks: ['issues'] },
    security: { title: 'Security header issues', subtitle: 'From the security header scan.', match: ['sec:', 'img:insecure'], blocks: ['issues'] },
    'sitemaps-robots': { title: 'Discovery coverage', subtitle: 'URLs found in sitemaps and links that were not inspected.', blocks: ['coverage'] },
    issues: { title: 'Complete SEO issue register', subtitle: 'Every SEO issue measured in this run, most severe first, with each affected URL. Same data as the SEO PDF, Appendix F–J.', blocks: [...ALL_PILLAR, 'growth', 'recon'] },
  },
  GEO: {
    overview: { title: 'Every measured GEO issue, by severity', subtitle: 'On-site readiness issues from the core audit (same data as the GEO PDF).', blocks: ['summary'] },
    readiness: { title: 'On-site readiness issues', subtitle: 'Claims, citable passages, schema grounding and AI-crawler signals, item by item.', match: ['claims:', 'passages:', 'schema:recommended', 'sig:', 'page:render'], blocks: ['issues', 'passed'] },
    entities: { title: 'Entity identity conflicts & business context', subtitle: 'Where the site names itself differently, and what the audit inferred about the business (context, not defects).', match: ['contra:', 'consistency:'], blocks: ['issues', 'business'] },
    'knowledge-graph': { title: 'Entity graph consistency', subtitle: 'Schema identity conflicts between Organization, Open Graph and Twitter metadata.', match: ['contra:', 'consistency:'], blocks: ['issues'] },
    'crawler-access': { title: 'AI crawler & agent signals', subtitle: 'robots.txt AI-bot access, /llms.txt and agent-readiness signals.', match: ['sig:'], blocks: ['issues', 'passed'] },
    recommendations: { title: 'Complete GEO issue register', subtitle: 'Every GEO issue, unverified hypotheses and the checks that passed.', blocks: [...ALL_PILLAR, 'business'] },
  },
  AEO: {
    overview: { title: 'Every measured AEO issue, by severity', subtitle: 'Same data as the AEO PDF.', blocks: ['summary'] },
    answerability: { title: 'Buyer-query answer quality', subtitle: 'AI-evaluated answers built only from the site’s content, with the gap analysis for each.', match: ['aiq:'], blocks: ['answerQuality', 'issues'] },
    questions: { title: 'Every unanswered or partly answered buyer question', subtitle: 'From the 50-question buyer graph and the core questions, with what to publish.', match: ['q:'], blocks: ['issues'] },
    snippets: { title: 'FAQ & question markup', subtitle: 'FAQPage / QAPage signals and recommended schema.', match: ['sig:faq_schema', 'schema:'], blocks: ['issues'] },
    'content-gaps': { title: 'Answer gaps', subtitle: 'Missing answers and product answers missing required elements.', match: ['q:', 'aeo:completeness'], blocks: ['issues'] },
    'structured-data': { title: 'Structured data for answers', subtitle: 'Schema issues that affect answer extraction.', match: ['schema:', 'sig:faq_schema'], blocks: ['issues'] },
    extractability: { title: 'Extractability issues', subtitle: 'Weak passages and content that only appears after JavaScript.', match: ['passages:', 'page:render', 'sig:extractable'], blocks: ['issues'] },
    'search-intent': { title: 'Answer quality by buyer intent', subtitle: 'How well the site answers each buyer query today.', blocks: ['answerQuality'] },
    recommendations: { title: 'Complete AEO issue register', subtitle: 'Every AEO issue, unverified hypotheses and the checks that passed.', blocks: ALL_PILLAR },
  },
  CRO: {
    overview: { title: 'Every measured CRO issue, by severity', subtitle: 'Same data as the CRO PDF.', blocks: ['summary'] },
    elements: { title: 'CTA & form issues', subtitle: 'Above-the-fold CTA defects and form labelling/privacy, item by item.', match: ['vp:', 'form:'], blocks: ['issues'] },
    friction: { title: 'Friction issues', subtitle: 'Viewport defects, forms and accessibility barriers.', match: ['vp:', 'form:', 'wcag:'], blocks: ['issues'] },
    wcag: { title: 'Every WCAG 2.2 violation', subtitle: 'Each violation with its page, element and the fix. Same data as the CRO PDF, Appendix F.', match: ['wcag:', 'form:labels'], blocks: ['issues'] },
    experiments: { title: 'Unverified hypotheses (experiment candidates)', subtitle: 'Not findings. Each lists its evidence, why it is unverified and the data needed to test it.', blocks: ['hypotheses'] },
    opportunities: { title: 'Growth opportunities & open issues', subtitle: 'Upside beyond fixing defects, plus every open CRO issue.', blocks: ['growth', 'issues'] },
    'checkout-lead': { title: 'Lead-capture form issues', subtitle: 'Forms collecting personal data.', match: ['form:'], blocks: ['issues'] },
    mobile: { title: 'Mobile experience issues', subtitle: 'Defects on mobile and small-mobile viewports.', match: ['vp:', 'page:viewport'], blocks: ['issues'] },
    performance: { title: 'Performance issues affecting conversion', subtitle: 'Slow responses and layout shift.', match: ['perf:', 'img:dimensions'], blocks: ['issues'] },
    recommendations: { title: 'Complete CRO issue register', subtitle: 'Every CRO issue, unverified hypotheses and the checks that passed.', blocks: [...ALL_PILLAR, 'business'] },
  },
};

/** A match entry with ':' is an issue-key prefix; anything else is a source name. */
function matches(issue: RegisterIssue, match?: string[]): boolean {
  if (!match || !match.length) return true;
  return match.some((m) => (m.includes(':') ? issue.key.startsWith(m) : issue.source.includes(m)));
}

function sourceMatches(source: string, match?: string[]): boolean {
  if (!match || !match.length) return true;
  return match.some((m) => (m === 'sig:' ? source === 'Agent-readiness signal' : !m.includes(':') && source.includes(m)));
}

export function CategoryRegisterPanel({
  auditId,
  pillar,
  sectionId,
}: {
  auditId: string | null;
  pillar: RegisterPillar;
  sectionId: string;
}) {
  const spec = CATEGORY_REGISTER_SECTIONS[pillar][sectionId];
  const q = useIssueRegister(spec ? auditId : null, pillar);
  const navigate = useNavigate();
  if (!spec || !auditId) return null;
  if (q.isLoading) return <LoadingSkeleton rows={3} />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => void q.refetch()} />;
  const data = q.data;
  if (!data) return null;
  const issues = data.issues.filter((i) => matches(i, spec.match));
  const passed = data.passed.filter((p) => sourceMatches(p.source, spec.match));
  const notTested = data.not_tested.filter((n) => sourceMatches(n.source, spec.match));
  // Confirmed findings carry key "finding:<source id>"; open the full finding from a detail row.
  const findingSourceIds = new Map(data.issues.filter((i) => i.is_finding).map((i) => [i.iid, i.key.replace(/^finding:/, '')]));
  const onOpenFinding = (ref: string) => {
    const id = findingSourceIds.get(ref);
    if (id) navigate(`/findings/${encodeURIComponent(id)}?audit=${encodeURIComponent(auditId)}`);
  };
  const csv = `${API_BASE}/reports/${auditId}/export/issue-register.csv?pillar=${pillar}`;
  return (
    <div className="space-y-4">
      {spec.blocks.includes('summary') ? (
        <Card title={spec.title} subtitle={spec.subtitle} actions={<CsvLink href={csv} />}>
          <TierSummary data={data} pillar={pillar} />
        </Card>
      ) : null}
      {spec.blocks.includes('answerQuality') ? (
        <Card title={spec.blocks[0] === 'answerQuality' ? spec.title : 'Buyer-query answer quality'} subtitle={spec.blocks[0] === 'answerQuality' ? spec.subtitle : undefined}>
          <AnswerQualityTable rows={data.answer_quality} />
        </Card>
      ) : null}
      {spec.blocks.includes('growth') ? (
        <Card title="Growth opportunities (not defects)" subtitle="Upside beyond fixing defects. Entries with placeholder content are withheld.">
          <GrowthList rows={data.growth_opportunities} />
        </Card>
      ) : null}
      {spec.blocks.includes('issues') ? (
        <Card
          title={spec.blocks.includes('summary') ? 'All issues' : spec.title}
          subtitle={spec.blocks.includes('summary') ? undefined : spec.subtitle}
          actions={<CsvLink href={csv} />}
        >
          <IssueList auditId={auditId} issues={issues} onOpenFinding={onOpenFinding} emptyText="No issues were measured for this section in the selected audit." />
        </Card>
      ) : null}
      {spec.blocks.includes('business') && data.business_context.length ? (
        <Card title="Business-profile notes (context, not defects)" subtitle="What the audit inferred about the business. These shape recommendations but are not counted as issues.">
          <BusinessContextList rows={data.business_context} />
        </Card>
      ) : null}
      {spec.blocks.includes('hypotheses') ? (
        <Card title={spec.blocks[0] === 'hypotheses' ? spec.title : 'Unverified hypotheses'} subtitle={spec.blocks[0] === 'hypotheses' ? spec.subtitle : 'Never mixed with confirmed findings; excluded from every count and score.'}>
          <HypothesisList hypotheses={data.hypotheses} />
        </Card>
      ) : null}
      {spec.blocks.includes('coverage') ? (
        <Card title="Crawl coverage" subtitle="What was found but not inspected. No finding describes these URLs.">
          <CoveragePanel data={data} />
        </Card>
      ) : null}
      {spec.blocks.includes('passed') ? (
        <Card title="Passed checks" subtitle="Measured and found healthy.">
          <PassedList rows={passed} />
        </Card>
      ) : null}
      {spec.blocks.includes('notTested') ? (
        <Card title="Not tested" subtitle="Excluded from scores rather than counted as zero.">
          <NotTestedList rows={notTested} />
        </Card>
      ) : null}
      {spec.blocks.includes('recon') ? (
        <Card title="Completeness reconciliation" subtitle="For every data source: measured = issues + passed + not tested + excluded. Covers the whole audit.">
          <ReconTable rows={data.recon} />
        </Card>
      ) : null}
    </div>
  );
}

function CsvLink({ href }: { href: string }) {
  return (
    <a href={href} className="inline-flex items-center gap-1 rounded-control border border-line-subtle px-2 py-1 text-[12px] font-medium text-accent hover:bg-elevated">
      <Download className="h-3.5 w-3.5" /> CSV
    </a>
  );
}
