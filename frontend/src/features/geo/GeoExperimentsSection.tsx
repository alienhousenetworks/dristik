import { useMemo, useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { Card, GeoSectionHeader, Pill, fmtDate } from './GeoSectionLayout';
import type { GeoSectionProps } from './GeoObservedSections';
import { useGeoAuditList } from './useGeoWorkspaceData';
import type { GeoAudit } from './geoTypes';

/**
 * Before/after tests for AI visibility: capture a baseline from this GEO audit, ship a change,
 * then compare with a later GEO audit run on the same prompts and platforms.
 */

export interface GeoExperiment {
  experiment_id: string;
  audit_id?: string | null;
  title: string;
  hypothesis: string;
  target_urls: string[];
  change_description: string;
  deployment_ref?: string | null;
  baseline_metrics: Record<string, unknown>;
  retest_metrics: Record<string, unknown>;
  observed_delta: Record<string, number>;
  platforms_tested: string[];
  repetitions: number;
  confidence_note: string;
  causation_disclaimer: string;
  limitations: string[];
  status: string;
  created_at?: string;
}

/** Same metrics the backend compares; anything else in a scorecard is ignored for the delta. */
export const METRICS: { key: string; label: string; unit: string }[] = [
  { key: 'brand_mention_rate_pct', label: 'Brand mentioned', unit: '%' },
  { key: 'recommendation_rate_pct', label: 'Brand recommended', unit: '%' },
  { key: 'citation_observation_rate_pct', label: 'Site cited', unit: '%' },
  { key: 'factual_accuracy_pct', label: 'Facts correct', unit: '%' },
  { key: 'observed_performance_score', label: 'Observed visibility score', unit: '' },
  { key: 'readiness_score', label: 'Readiness score', unit: '' },
];

const STATUS_LABEL: Record<string, string> = {
  draft: 'No baseline yet',
  baseline_captured: 'Baseline captured',
  retested: 'Retested',
};

/** Turn a GEO scorecard into the metric dict the experiment engine expects. */
export function metricsFromScorecard(sc: Record<string, unknown>): Record<string, unknown> {
  const obs = (sc.observed_metrics ?? {}) as Record<string, unknown>;
  return {
    observed_performance_score: sc.observed_performance_score ?? null,
    readiness_score: sc.readiness_score ?? null,
    brand_mention_rate_pct: obs.brand_mention_rate_pct ?? null,
    recommendation_rate_pct: obs.recommendation_rate_pct ?? null,
    citation_observation_rate_pct: obs.citation_observation_rate_pct ?? null,
    factual_accuracy_pct: obs.factual_accuracy_pct ?? null,
    captured_at: new Date().toISOString(),
  };
}

const input = 'w-full rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[13px] text-ink-primary';
const btn = 'rounded-control bg-accent px-3 py-1.5 text-[13px] font-medium text-white hover:bg-accent-hover disabled:opacity-50';
const KEY = ['geo', 'experiments'];
const fmt = (v: unknown) => (typeof v === 'number' && Number.isFinite(v) ? (Math.round(v * 10) / 10).toString() : '—');

export function GeoExperimentsSection({ section, audit }: GeoSectionProps) {
  const list = useQuery({
    queryKey: KEY,
    queryFn: () => api.get<{ experiments: GeoExperiment[] }>('/geo/experiments'),
    retry: false,
  });
  const audits = useGeoAuditList();
  const sameSite = useMemo(
    () => (audits.data?.audits ?? []).filter((a) => a.domain.replace(/^www\./, '') === audit.domain.replace(/^www\./, '')),
    [audits.data, audit.domain],
  );
  const siteAuditIds = new Set(sameSite.map((a) => a.audit_id));
  const experiments = (list.data?.experiments ?? []).filter((e) => !e.audit_id || siteAuditIds.has(e.audit_id) || e.audit_id === audit.audit_id);

  return (
    <div className="space-y-4">
      <GeoSectionHeader
        section={section}
        note="Each experiment compares two GEO audits of this site. Differences are observed, not proof that your change caused them: AI answers vary between runs and platforms update their models."
      />
      <CreateExperiment audit={audit} />
      {list.isLoading ? <LoadingSkeleton rows={3} /> : null}
      {list.error ? <ErrorState error={list.error} onRetry={() => void list.refetch()} /> : null}
      {list.data && experiments.length === 0 ? <p className="text-[13px] text-ink-secondary">No experiments for {audit.domain} yet.</p> : null}
      {experiments.map((e) => (
        <ExperimentCard key={e.experiment_id} exp={e} laterAudits={sameSite.filter((a) => a.audit_id !== e.audit_id)} />
      ))}
    </div>
  );
}

function CreateExperiment({ audit }: { audit: GeoAudit }) {
  const qc = useQueryClient();
  const [f, setF] = useState({ title: '', hypothesis: '', change: '', urls: '' });
  const create = useMutation({
    mutationFn: () =>
      api.post('/geo/experiments/create', {
        audit_id: audit.audit_id,
        title: f.title.trim(),
        hypothesis: f.hypothesis.trim(),
        change_description: f.change.trim(),
        target_urls: f.urls.split(/\s+/).filter((u) => u.startsWith('http')),
        platforms_tested: audit.platforms_tested ?? [],
      }),
    onSuccess: () => {
      setF({ title: '', hypothesis: '', change: '', urls: '' });
      void qc.invalidateQueries({ queryKey: KEY });
    },
  });
  return (
    <Card title="New experiment">
      <p className="mb-3 text-[12px] text-ink-secondary">
        The baseline is taken from the GEO audit selected above ({fmtDate(audit.completed_at ?? audit.created_at)?.split(',')[0] ?? audit.audit_id}). Run the change before the next GEO audit.
      </p>
      <form
        className="grid grid-cols-1 gap-3 md:grid-cols-2"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          create.mutate();
        }}
      >
        <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
          Name
          <input className={input} required value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} placeholder="Add pricing FAQ" />
        </label>
        <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
          Pages changed (one per line)
          <textarea className={`${input} h-[34px] min-h-[34px]`} value={f.urls} onChange={(e) => setF({ ...f, urls: e.target.value })} placeholder="https://…" />
        </label>
        <label className="flex flex-col gap-1 text-[12px] text-ink-secondary md:col-span-2">
          What you expect to happen
          <input className={input} required value={f.hypothesis} onChange={(e) => setF({ ...f, hypothesis: e.target.value })} placeholder="AI answers about pricing will cite our page more often" />
        </label>
        <label className="flex flex-col gap-1 text-[12px] text-ink-secondary md:col-span-2">
          The change
          <input className={input} value={f.change} onChange={(e) => setF({ ...f, change: e.target.value })} placeholder="Added a 6-question FAQ with FAQPage markup" />
        </label>
        <div className="md:col-span-2">
          <button type="submit" className={btn} disabled={create.isPending || !f.title.trim() || !f.hypothesis.trim()}>
            {create.isPending ? 'Saving…' : 'Start experiment'}
          </button>
        </div>
      </form>
      {create.error ? <div className="mt-3"><ErrorState error={create.error} /></div> : null}
    </Card>
  );
}

function ExperimentCard({ exp, laterAudits }: { exp: GeoExperiment; laterAudits: GeoAudit[] }) {
  const qc = useQueryClient();
  const [retestAudit, setRetestAudit] = useState('');
  const [deployRef, setDeployRef] = useState(exp.deployment_ref ?? '');
  const [modelChanged, setModelChanged] = useState(false);
  const record = useMutation({
    mutationFn: async () => {
      const sc = await api.get<{ scorecard: Record<string, unknown> }>(`/geo/audits/${encodeURIComponent(retestAudit)}/scores`);
      const later = laterAudits.find((a) => a.audit_id === retestAudit);
      return api.post(`/geo/experiments/${encodeURIComponent(exp.experiment_id)}/results`, {
        retest_metrics: { ...metricsFromScorecard(sc.scorecard ?? {}), source_audit_id: retestAudit },
        deployment_ref: deployRef.trim() || undefined,
        platforms_tested: later?.platforms_tested ?? undefined,
        model_version_changed: modelChanged,
      });
    },
    onSuccess: () => void qc.invalidateQueries({ queryKey: KEY }),
  });
  const retested = exp.status === 'retested';

  return (
    <Card
      title={exp.title}
      action={<Pill tone={retested ? 'good' : 'neutral'}>{STATUS_LABEL[exp.status] ?? exp.status.replace(/_/g, ' ')}</Pill>}
    >
      <p className="text-[13px] text-ink-secondary">{exp.hypothesis}</p>
      {exp.change_description ? <p className="mt-1 text-[12px] text-ink-muted">Change: {exp.change_description}</p> : null}
      {exp.target_urls.length ? <p className="mt-1 truncate text-[12px] text-ink-muted">Pages: {exp.target_urls.join(', ')}</p> : null}

      <table className="mt-3 w-full text-[13px]">
        <thead className="text-left text-[12px] text-ink-muted">
          <tr>
            <th className="py-1 pr-3 font-medium">Metric</th>
            <th className="py-1 pr-3 text-right font-medium">Before</th>
            <th className="py-1 pr-3 text-right font-medium">After</th>
            <th className="py-1 text-right font-medium">Change</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-line-subtle tabular-nums">
          {METRICS.map((m) => {
            const d = exp.observed_delta[`${m.key}_delta`];
            return (
              <tr key={m.key}>
                <td className="py-1 pr-3 text-ink-primary">{m.label}</td>
                <td className="py-1 pr-3 text-right">{fmt(exp.baseline_metrics[m.key])}{m.unit}</td>
                <td className="py-1 pr-3 text-right">{retested ? `${fmt(exp.retest_metrics[m.key])}${m.unit}` : '—'}</td>
                <td className={`py-1 text-right ${typeof d === 'number' ? (d > 0 ? 'text-status-ok' : d < 0 ? 'text-status-failed' : 'text-ink-muted') : 'text-ink-muted'}`}>
                  {typeof d === 'number' ? `${d > 0 ? '+' : ''}${fmt(d)}` : '—'}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {exp.status === 'draft' ? <p className="mt-2 text-[12px] text-status-degraded">The baseline audit had no observed AI answers, so there is nothing to compare against.</p> : null}
      {retested ? (
        <div className="mt-2 space-y-1 text-[12px] text-ink-muted">
          <p>{exp.confidence_note}</p>
          <p>{exp.causation_disclaimer}</p>
        </div>
      ) : null}

      <form
        className="mt-4 grid grid-cols-1 gap-2 border-t border-line-subtle pt-3 md:grid-cols-[1fr_1fr_auto]"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          record.mutate();
        }}
      >
        <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
          {retested ? 'Compare again with' : 'Compare with a later GEO audit'}
          <select className={input} value={retestAudit} onChange={(e) => setRetestAudit(e.target.value)} required>
            <option value="">{laterAudits.length ? 'Choose an audit' : 'Run another GEO audit first'}</option>
            {laterAudits.map((a) => (
              <option key={a.audit_id} value={a.audit_id}>
                {fmtDate(a.completed_at ?? a.created_at)?.split(',')[0] ?? a.audit_id} · {a.status ?? ''}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
          Release or ticket (optional)
          <input className={input} value={deployRef} onChange={(e) => setDeployRef(e.target.value)} />
        </label>
        <div className="flex items-end">
          <button type="submit" className={btn} disabled={!retestAudit || record.isPending}>
            {record.isPending ? 'Comparing…' : 'Record result'}
          </button>
        </div>
        <label className="flex items-center gap-2 text-[12px] text-ink-secondary md:col-span-3">
          <input type="checkbox" checked={modelChanged} onChange={(e) => setModelChanged(e.target.checked)} />
          An AI platform changed its model between the two audits
        </label>
      </form>
      {record.error ? <div className="mt-2"><ErrorState error={record.error} /></div> : null}
    </Card>
  );
}
