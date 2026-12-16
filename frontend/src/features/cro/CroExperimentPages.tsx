import { useState, type FormEvent, type ReactNode } from 'react';
import { useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft, Check, Play, Plus, Square } from 'lucide-react';
import { api, ApiError } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { ConfirmDialog } from '@/components/states/ConfirmDialog';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { cn } from '@/lib/cn';
import { Link, useNavigate } from '@/lib/projectRouting';
import { useActiveAudit } from '@/lib/useActiveAudit';

/** CROVariant / CROExperimentResult / CROExperiment (app/cro/models.py). */
export interface CroVariant {
  variant_id: string;
  name: string;
  is_control: boolean;
  traffic_allocation_pct: number;
  description: string;
}

export interface CroExperimentResult {
  control_visitors: number;
  control_conversions: number;
  variant_visitors: number;
  variant_conversions: number;
  control_rate: number | null;
  variant_rate: number | null;
  relative_lift: number | null;
  p_value: number | null;
  adjusted_p_value: number | null;
  confidence_interval_95: number[] | null;
  is_statistically_significant: boolean;
  sample_size_met: boolean;
  duration_met: boolean;
  srm_detected: boolean;
  peeking_warning: boolean;
  guardrail_breached: boolean;
  guardrail_results?: Record<string, { delta_pct: number; status: string; source?: 'first_party_sdk' | 'user_reported' | string }>;
  decision: 'winner' | 'loser' | 'inconclusive' | 'invalid_srm' | 'stopped_guardrail' | string;
  decision_rationale: string;
}

export interface CroExperiment {
  experiment_id: string;
  title: string;
  experiment_type: string;
  hypothesis_statement: string;
  target_audience: string;
  primary_metric: string;
  guardrail_metrics: string[];
  baseline_rate_input: number | null;
  minimum_detectable_effect: number;
  required_sample_per_variant: number;
  total_required_sample: number;
  planned_duration_days: number;
  start_date: string | null;
  end_date: string | null;
  decision_criteria: string;
  owner: string;
  approval_status: 'pending' | 'approved' | 'rejected' | string;
  approved_by: string | null;
  status: 'draft' | 'approved' | 'running' | 'completed' | 'inconclusive' | 'stopped_guardrail' | 'rolled_back' | string;
  variants: CroVariant[];
  latest_result: CroExperimentResult | null;
}

const inputCls =
  'w-full rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[13px] text-ink-primary placeholder:text-ink-muted focus:border-accent focus:outline-none';
const primaryBtn =
  'inline-flex items-center gap-1.5 rounded-control bg-accent px-3 py-1.5 text-[13px] font-medium text-white hover:bg-accent-hover disabled:cursor-not-allowed disabled:opacity-50';
const secondaryBtn =
  'inline-flex items-center gap-1.5 rounded-control border border-line-subtle px-3 py-1.5 text-[13px] text-ink-secondary hover:bg-elevated disabled:cursor-not-allowed disabled:opacity-50';

function Field({ id, label, help, children }: { id: string; label: string; help?: string; children: ReactNode }) {
  return (
    <div className="space-y-1">
      <label htmlFor={id} className="block text-[12px] font-medium text-ink-secondary">{label}</label>
      {children}
      {help ? <p className="text-[11px] text-ink-muted">{help}</p> : null}
    </div>
  );
}

const pctText = (v: number | null | undefined, digits = 1) => (typeof v === 'number' ? `${(v * 100).toFixed(digits)}%` : '—');

/** /cro/experiments/new: register a hypothesis-driven A/B experiment. */
export function CroExperimentCreatePage() {
  const navigate = useNavigate();
  const { auditId } = useActiveAudit(null, 20);
  const [form, setForm] = useState({
    title: '',
    experiment_type: 'ab_test',
    change_experience: '',
    target_audience: 'All eligible visitors',
    desired_action: 'complete the primary conversion',
    evidence_rationale: '',
    primary_metric: 'Primary Conversion Rate',
    guardrails: 'Revenue\nQualified lead rate\nCheckout errors',
    baseline_pct: '3',
    mde_pct: '15',
    planned_duration_days: '14',
    owner: 'Growth Lead',
  });
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });

  const baseline = Number(form.baseline_pct) / 100;
  const mde = Number(form.mde_pct) / 100;
  const days = Number(form.planned_duration_days);
  const problems = [
    !form.title.trim() && 'a title',
    !form.change_experience.trim() && 'the change to test',
    !form.evidence_rationale.trim() && 'the evidence behind it',
    !(baseline > 0 && baseline < 1) && 'a baseline rate between 0 and 100%',
    !(mde > 0.01 && mde < 5) && 'a minimum detectable effect above 1%',
    !(Number.isInteger(days) && days >= 7) && 'a duration of at least 7 days',
  ].filter(Boolean) as string[];

  const create = useMutation({
    mutationFn: () =>
      api.post<CroExperiment>('/cro/experiments/create', {
        audit_id: auditId ?? undefined,
        title: form.title.trim(),
        experiment_type: form.experiment_type,
        change_experience: form.change_experience.trim(),
        target_audience: form.target_audience.trim(),
        desired_action: form.desired_action.trim(),
        evidence_rationale: form.evidence_rationale.trim(),
        primary_metric: form.primary_metric.trim(),
        guardrail_metrics: form.guardrails.split('\n').map((s) => s.trim()).filter(Boolean),
        baseline_rate_input: baseline,
        minimum_detectable_effect: mde,
        planned_duration_days: days,
        owner: form.owner.trim(),
      }),
    onSuccess: (exp) => navigate(`/cro/experiments/${encodeURIComponent(exp.experiment_id)}`),
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!problems.length) create.mutate();
  };

  return (
    <div className="space-y-5">
      <Link to="/cro/experiments" className="inline-flex items-center gap-1 text-[12px] text-ink-secondary hover:text-ink-primary">
        <ArrowLeft className="h-3.5 w-3.5" /> Experiments
      </Link>
      <PageHeader title="New CRO experiment" description="The hypothesis, sample size and decision rule are fixed when you create it, so the result can't be argued afterwards." />
      <form onSubmit={submit} className="grid gap-4 rounded-card border border-line-subtle bg-surface p-5 md:grid-cols-2">
        <Field id="x-title" label="Title"><input id="x-title" className={inputCls} value={form.title} onChange={set('title')} /></Field>
        <Field id="x-type" label="Type">
          <select id="x-type" className={inputCls} value={form.experiment_type} onChange={set('experiment_type')}>
            {['ab_test', 'multivariate', 'landing_page', 'headline', 'cta', 'form', 'checkout', 'pricing', 'trust', 'personalization'].map((t) => (
              <option key={t} value={t}>{t.replace(/_/g, ' ')}</option>
            ))}
          </select>
        </Field>
        <div className="md:col-span-2">
          <Field id="x-change" label="If we change…" help="The change visitors will see in the variant.">
            <textarea id="x-change" rows={2} className={inputCls} value={form.change_experience} onChange={set('change_experience')} />
          </Field>
        </div>
        <Field id="x-aud" label="…for"><input id="x-aud" className={inputCls} value={form.target_audience} onChange={set('target_audience')} /></Field>
        <Field id="x-act" label="…more of them will"><input id="x-act" className={inputCls} value={form.desired_action} onChange={set('desired_action')} /></Field>
        <div className="md:col-span-2">
          <Field id="x-why" label="Because" help="The evidence: an audit finding, analytics or research.">
            <textarea id="x-why" rows={2} className={inputCls} value={form.evidence_rationale} onChange={set('evidence_rationale')} />
          </Field>
        </div>
        <Field id="x-metric" label="Primary metric"><input id="x-metric" className={inputCls} value={form.primary_metric} onChange={set('primary_metric')} /></Field>
        <Field id="x-guard" label="Guardrail metrics" help="One per line. A breach stops the experiment.">
          <textarea id="x-guard" rows={3} className={inputCls} value={form.guardrails} onChange={set('guardrails')} />
        </Field>
        <Field id="x-base" label="Baseline conversion rate (%)"><input id="x-base" type="number" step="0.1" min="0.1" max="99" className={inputCls} value={form.baseline_pct} onChange={set('baseline_pct')} /></Field>
        <Field id="x-mde" label="Minimum detectable effect (relative %)" help="The smallest lift worth detecting. Smaller needs more traffic.">
          <input id="x-mde" type="number" step="1" min="2" max="499" className={inputCls} value={form.mde_pct} onChange={set('mde_pct')} />
        </Field>
        <Field id="x-days" label="Planned duration (days)" help="At least 7, to cover weekly cycles."><input id="x-days" type="number" min="7" className={inputCls} value={form.planned_duration_days} onChange={set('planned_duration_days')} /></Field>
        <Field id="x-owner" label="Owner"><input id="x-owner" className={inputCls} value={form.owner} onChange={set('owner')} /></Field>
        <div className="flex flex-wrap items-center gap-3 border-t border-line-subtle pt-4 md:col-span-2">
          <button type="submit" className={primaryBtn} disabled={problems.length > 0 || create.isPending}>
            <Plus className="h-3.5 w-3.5" /> {create.isPending ? 'Creating…' : 'Create experiment'}
          </button>
          {problems.length ? <span className="text-[12px] text-ink-muted">Still needed: {problems.join(', ')}.</span> : null}
          {auditId ? <span className="text-[12px] text-ink-muted">Linked to the selected audit.</span> : null}
        </div>
      </form>
      {create.isError ? <ErrorState error={create.error} /> : null}
    </div>
  );
}

function VariantForm({ experimentId, hasControl, onAdded }: { experimentId: string; hasControl: boolean; onAdded: () => void }) {
  const [name, setName] = useState(hasControl ? 'Variant B' : 'Control');
  const [isControl, setIsControl] = useState(!hasControl);
  const [traffic, setTraffic] = useState('50');
  const [description, setDescription] = useState('');
  const add = useMutation({
    mutationFn: () =>
      api.post<CroExperiment>(`/cro/experiments/${experimentId}/variants`, {
        name: name.trim(),
        is_control: isControl,
        traffic_allocation_pct: Number(traffic),
        description: description.trim(),
      }),
    onSuccess: () => {
      setName('Variant C');
      setIsControl(false);
      setDescription('');
      onAdded();
    },
  });
  const valid = name.trim() && Number(traffic) > 0 && Number(traffic) <= 100;
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (valid) add.mutate();
      }}
      className="grid gap-3 border-t border-line-subtle pt-3 sm:grid-cols-[1fr_120px_auto]"
    >
      <Field id="v-name" label="Variant name"><input id="v-name" className={inputCls} value={name} onChange={(e) => setName(e.target.value)} /></Field>
      <Field id="v-traffic" label="Traffic %"><input id="v-traffic" type="number" min="1" max="100" className={inputCls} value={traffic} onChange={(e) => setTraffic(e.target.value)} /></Field>
      <label className="flex items-end gap-2 pb-2 text-[12px] text-ink-secondary">
        <input type="checkbox" checked={isControl} onChange={(e) => setIsControl(e.target.checked)} disabled={hasControl} /> Control
      </label>
      <div className="sm:col-span-3">
        <Field id="v-desc" label="What changes in this variant"><input id="v-desc" className={inputCls} value={description} onChange={(e) => setDescription(e.target.value)} /></Field>
      </div>
      <div className="flex items-center gap-3 sm:col-span-3">
        <button type="submit" className={secondaryBtn} disabled={!valid || add.isPending}><Plus className="h-3.5 w-3.5" /> Add variant</button>
        {add.isError ? <span className="text-[12px] text-[var(--sev-critical)]">{add.error instanceof ApiError ? add.error.detail : 'Could not add the variant.'}</span> : null}
      </div>
    </form>
  );
}

function ResultsForm({ experimentId, onRecorded }: { experimentId: string; onRecorded: () => void }) {
  const [v, setV] = useState({ control_visitors: '', control_conversions: '', variant_visitors: '', variant_conversions: '', days_elapsed: '14' });
  const n = (s: string) => Number(s);
  const valid =
    n(v.control_visitors) > 0 && n(v.variant_visitors) > 0 &&
    n(v.control_conversions) >= 0 && n(v.variant_conversions) >= 0 &&
    n(v.control_conversions) <= n(v.control_visitors) && n(v.variant_conversions) <= n(v.variant_visitors) &&
    n(v.days_elapsed) >= 1 && Object.values(v).every((x) => x !== '' && Number.isInteger(n(x)));
  const record = useMutation({
    mutationFn: () =>
      api.post(`/cro/experiments/${experimentId}/results`, {
        control_visitors: n(v.control_visitors),
        control_conversions: n(v.control_conversions),
        variant_visitors: n(v.variant_visitors),
        variant_conversions: n(v.variant_conversions),
        days_elapsed: n(v.days_elapsed),
      }),
    onSuccess: onRecorded,
  });
  const field = (k: keyof typeof v, label: string) => (
    <Field id={`r-${k}`} label={label}>
      <input id={`r-${k}`} type="number" min="0" step="1" className={inputCls} value={v[k]} onChange={(e) => setV({ ...v, [k]: e.target.value })} />
    </Field>
  );
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (valid) record.mutate();
      }}
      className="space-y-3"
    >
      <div className="grid gap-3 sm:grid-cols-5">
        {field('control_visitors', 'Control visitors')}
        {field('control_conversions', 'Control conversions')}
        {field('variant_visitors', 'Variant visitors')}
        {field('variant_conversions', 'Variant conversions')}
        {field('days_elapsed', 'Days elapsed')}
      </div>
      <div className="flex items-center gap-3">
        <button type="submit" className={primaryBtn} disabled={!valid || record.isPending}>{record.isPending ? 'Evaluating…' : 'Evaluate results'}</button>
        <span className="text-[11px] text-ink-muted">Counts from your testing tool. Conversions can't exceed visitors.</span>
      </div>
      {record.isError ? <ErrorState error={record.error} /> : null}
    </form>
  );
}

const DECISION_STYLE: Record<string, string> = {
  winner: 'text-[var(--status-success,#16a34a)]',
  loser: 'text-[var(--sev-critical)]',
  stopped_guardrail: 'text-[var(--sev-critical)]',
  invalid_srm: 'text-[var(--sev-high)]',
};

function ResultSummary({ r }: { r: CroExperimentResult }) {
  const checks: [string, boolean, boolean?][] = [
    ['Statistically significant', r.is_statistically_significant],
    ['Required sample reached', r.sample_size_met],
    ['Minimum duration reached', r.duration_met],
    ['No sample-ratio mismatch', !r.srm_detected],
    ['No guardrail breached', !r.guardrail_breached],
    ['No early-peeking risk', !r.peeking_warning],
  ];
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-baseline gap-3">
        <span className={cn('text-[18px] font-semibold uppercase', DECISION_STYLE[r.decision] ?? 'text-ink-primary')}>{r.decision.replace(/_/g, ' ')}</span>
        <span className="text-[13px] text-ink-secondary">{r.decision_rationale}</span>
      </div>
      <dl className="grid gap-3 text-[13px] sm:grid-cols-4">
        <div><dt className="text-[11px] text-ink-muted">Control rate</dt><dd className="font-mono">{pctText(r.control_rate, 2)}</dd></div>
        <div><dt className="text-[11px] text-ink-muted">Variant rate</dt><dd className="font-mono">{pctText(r.variant_rate, 2)}</dd></div>
        <div><dt className="text-[11px] text-ink-muted">Relative lift</dt><dd className="font-mono">{pctText(r.relative_lift)}</dd></div>
        <div><dt className="text-[11px] text-ink-muted">p-value (adjusted)</dt><dd className="font-mono">{r.p_value?.toFixed(4) ?? '—'} ({r.adjusted_p_value?.toFixed(4) ?? '—'})</dd></div>
      </dl>
      <ul className="grid gap-1 text-[12px] sm:grid-cols-3">
        {checks.map(([label, ok]) => (
          <li key={label} className={ok ? 'text-ink-secondary' : 'font-medium text-[var(--sev-high)]'}>{ok ? '✓' : '✗'} {label}</li>
        ))}
      </ul>
      {Object.keys(r.guardrail_results ?? {}).length ? (
        <ul className="space-y-0.5 text-[12px]" aria-label="Guardrails">
          {Object.entries(r.guardrail_results ?? {}).map(([name, g]) => (
            <li key={name} className={g.status === 'breached' ? 'font-medium text-[var(--sev-critical)]' : 'text-ink-secondary'}>
              {name.replace(/_/g, ' ')}: {g.delta_pct > 0 ? '+' : ''}{g.delta_pct}% ({g.status},{' '}
              {g.source === 'first_party_sdk' ? 'measured from site events' : 'reported by user'})
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

/** /cro/experiments/:experimentId: the experiment, its variants, approval, run control and results. */
export function CroExperimentDetailPage() {
  const { experimentId = '' } = useParams<{ experimentId: string }>();
  const qc = useQueryClient();
  const [confirm, setConfirm] = useState<null | 'start' | 'stop'>(null);
  const key = ['cro', 'experiment', experimentId];
  const exp = useQuery({ queryKey: key, queryFn: () => api.get<CroExperiment>(`/cro/experiments/${experimentId}`), enabled: Boolean(experimentId) });
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: key });
    void qc.invalidateQueries({ queryKey: ['cro', 'experiments'] });
  };
  const approve = useMutation({ mutationFn: () => api.post(`/cro/experiments/${experimentId}/approve`), onSuccess: refresh });
  const start = useMutation({ mutationFn: () => api.post(`/cro/experiments/${experimentId}/start`), onSuccess: refresh });
  const stop = useMutation({ mutationFn: () => api.post(`/cro/experiments/${experimentId}/stop`), onSuccess: refresh });

  if (exp.isLoading) return <LoadingSkeleton rows={8} />;
  if (exp.isError) {
    if (exp.error instanceof ApiError && exp.error.status === 404) return <EmptyState title="Experiment not found" description="It may belong to another organisation." />;
    return <ErrorState error={exp.error} onRetry={() => void exp.refetch()} />;
  }
  const e = exp.data!;
  const hasControl = e.variants.some((v) => v.is_control);
  const traffic = e.variants.reduce((s, v) => s + v.traffic_allocation_pct, 0);
  const editable = e.status === 'draft' || e.status === 'approved';
  const readyToStart = e.approval_status === 'approved' && e.status === 'approved';
  const actionError = approve.error ?? start.error ?? stop.error;

  return (
    <div className="space-y-5">
      <Link to="/cro/experiments" className="inline-flex items-center gap-1 text-[12px] text-ink-secondary hover:text-ink-primary">
        <ArrowLeft className="h-3.5 w-3.5" /> Experiments
      </Link>
      <PageHeader
        title={e.title}
        description={`${e.experiment_type.replace(/_/g, ' ')} · owner ${e.owner}`}
        actions={
          <>
            <span className="rounded border border-line-subtle px-2 py-1 font-mono text-[11px] uppercase">{e.status.replace(/_/g, ' ')}</span>
            {e.approval_status !== 'approved' && e.status === 'draft' ? (
              <button type="button" className={secondaryBtn} onClick={() => approve.mutate()} disabled={approve.isPending}><Check className="h-3.5 w-3.5" /> Approve</button>
            ) : null}
            {readyToStart ? (
              <button type="button" className={primaryBtn} onClick={() => setConfirm('start')} disabled={start.isPending || !hasControl || e.variants.length < 2}
                title={!hasControl || e.variants.length < 2 ? 'Add a control and at least one variant first' : undefined}>
                <Play className="h-3.5 w-3.5" /> Start
              </button>
            ) : null}
            {e.status === 'running' ? (
              <button type="button" className={secondaryBtn} onClick={() => setConfirm('stop')} disabled={stop.isPending}><Square className="h-3.5 w-3.5" /> Stop</button>
            ) : null}
          </>
        }
      />
      {actionError ? <ErrorState error={actionError} /> : null}

      <section className="space-y-3 rounded-card border border-line-subtle bg-surface p-4">
        <h2 className="text-[14px] font-semibold text-ink-primary">Hypothesis</h2>
        <p className="whitespace-pre-line text-[13px] text-ink-secondary">{e.hypothesis_statement}</p>
        <dl className="grid gap-3 text-[13px] sm:grid-cols-4">
          <div><dt className="text-[11px] text-ink-muted">Primary metric</dt><dd>{e.primary_metric}</dd></div>
          <div><dt className="text-[11px] text-ink-muted">Baseline / MDE</dt><dd className="font-mono">{pctText(e.baseline_rate_input)} / {pctText(e.minimum_detectable_effect, 0)}</dd></div>
          <div><dt className="text-[11px] text-ink-muted">Sample needed</dt><dd className="font-mono">{e.required_sample_per_variant.toLocaleString()} per variant</dd></div>
          <div><dt className="text-[11px] text-ink-muted">Duration</dt><dd className="font-mono">{e.planned_duration_days} days{e.start_date ? ` · started ${new Date(e.start_date).toLocaleDateString()}` : ''}</dd></div>
        </dl>
        <p className="text-[11px] text-ink-muted">Decision rule: {e.decision_criteria}</p>
        {e.guardrail_metrics.length ? <p className="text-[11px] text-ink-muted">Guardrails: {e.guardrail_metrics.join(', ')}</p> : null}
        {e.approved_by ? <p className="text-[11px] text-ink-muted">Approved by {e.approved_by}</p> : null}
      </section>

      <section className="space-y-3 rounded-card border border-line-subtle bg-surface p-4">
        <div className="flex items-center justify-between">
          <h2 className="text-[14px] font-semibold text-ink-primary">Variants</h2>
          {e.variants.length ? (
            <span className={cn('font-mono text-[11px]', Math.round(traffic) === 100 ? 'text-ink-muted' : 'text-[var(--sev-high)]')}>Traffic total {Math.round(traffic)}%</span>
          ) : null}
        </div>
        {e.variants.length === 0 ? <p className="text-[13px] text-ink-muted">No variants yet. Add a control and at least one variant before starting.</p> : (
          <ul className="divide-y divide-line-subtle text-[13px]">
            {e.variants.map((v) => (
              <li key={v.variant_id} className="flex items-center justify-between gap-3 py-2">
                <span><span className="font-medium text-ink-primary">{v.name}</span>{v.is_control ? <span className="ml-2 rounded border border-line-subtle px-1 text-[10px] uppercase text-ink-muted">control</span> : null}
                  {v.description ? <span className="block text-[12px] text-ink-secondary">{v.description}</span> : null}</span>
                <span className="font-mono text-[12px]">{v.traffic_allocation_pct}%</span>
              </li>
            ))}
          </ul>
        )}
        {editable ? <VariantForm key={e.variants.length} experimentId={e.experiment_id} hasControl={hasControl} onAdded={refresh} /> : null}
      </section>

      <section className="space-y-3 rounded-card border border-line-subtle bg-surface p-4">
        <h2 className="text-[14px] font-semibold text-ink-primary">Results</h2>
        {e.latest_result ? <ResultSummary r={e.latest_result} /> : <p className="text-[13px] text-ink-muted">No results recorded yet.</p>}
        {e.status !== 'draft' ? <ResultsForm experimentId={e.experiment_id} onRecorded={refresh} /> : <p className="text-[12px] text-ink-muted">Results can be recorded once the experiment is approved.</p>}
      </section>

      <ConfirmDialog
        open={confirm !== null}
        title={confirm === 'start' ? 'Start this experiment?' : 'Stop this experiment?'}
        description={confirm === 'start'
          ? 'The start date is recorded now. Evaluating results before the planned duration will be flagged as early peeking.'
          : 'The end date is recorded and the experiment is marked completed.'}
        confirmLabel={confirm === 'start' ? 'Start' : 'Stop experiment'}
        destructive={confirm === 'stop'}
        pending={start.isPending || stop.isPending}
        onCancel={() => setConfirm(null)}
        onConfirm={() => {
          if (confirm === 'start') start.mutate();
          else stop.mutate();
          setConfirm(null);
        }}
      />
    </div>
  );
}
