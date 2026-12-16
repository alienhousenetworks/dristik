import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { FlaskConical, Plus, ShieldCheck } from 'lucide-react';
import { api } from '@/api/client';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';

interface CROExperiment {
  exp_id: string;
  name: string;
  hypothesis: string;
  target_url: string;
  required_sample_per_variant: number;
  provider?: string | null;
  status: string;
  promoted_patch_id?: string | null;
  readout?: {
    relative_lift_pct?: number;
    p_value?: number;
    srm_p_value?: number;
    verdict?: string;
    source?: string;
    evidence_class?: string;
    evaluated_at?: string;
    control_visitors?: number;
    variant_visitors?: number;
    guardrails?: Guardrails;
  };
  authorization?: { approved_by: string; approved_at: string; rollback_plan: string } | null;
}

interface GuardrailMetric {
  control: number;
  variant: number;
  delta_pct: number | null;
  p_worse: number;
  status: 'BREACHED' | 'WATCH' | 'OK' | 'NOT_MEASURED' | string;
}
interface Guardrails {
  metrics?: Record<string, GuardrailMetric>;
  measured?: string[];
  breached?: string[];
  any_breached?: boolean;
  rule?: string;
}
type RolloutBody = {
  rollback_plan: string;
  acknowledge_manual_readout: boolean;
  acknowledge_unmeasured_guardrails: boolean;
  guardrail_breached: boolean;
};

const GUARDRAIL_LABELS: Record<string, string> = {
  revenue_per_visitor: 'Revenue per visitor',
  submit_error_rate: 'Form submit errors',
  frustration_rate: 'Rage / dead clicks',
  refund_rate: 'Refunds',
};
const GUARDRAIL_TONE: Record<string, string> = {
  BREACHED: 'text-[var(--sev-critical)]',
  WATCH: 'text-[var(--sev-medium)]',
  OK: 'text-ink-secondary',
  NOT_MEASURED: 'text-ink-muted',
};

export function GuardrailTable({ guardrails }: { guardrails?: Guardrails }) {
  const metrics = Object.entries(guardrails?.metrics ?? {});
  if (!metrics.length) {
    return <p className="text-[11px] text-ink-muted">Guardrails not measured: this readout has no first-party site events.</p>;
  }
  return (
    <table className="w-full text-[11px]" aria-label="Guardrails">
      <thead>
        <tr className="text-left text-ink-muted">
          <th className="font-normal">Guardrail</th>
          <th className="font-normal">Control</th>
          <th className="font-normal">Variant</th>
          <th className="font-normal">Change</th>
          <th className="font-normal">Status</th>
        </tr>
      </thead>
      <tbody>
        {metrics.map(([key, m]) => (
          <tr key={key}>
            <td>{GUARDRAIL_LABELS[key] ?? key}</td>
            <td className="tabular-nums">{m.status === 'NOT_MEASURED' ? '—' : m.control}</td>
            <td className="tabular-nums">{m.status === 'NOT_MEASURED' ? '—' : m.variant}</td>
            <td className="tabular-nums">{m.delta_pct == null || m.status === 'NOT_MEASURED' ? '—' : `${m.delta_pct > 0 ? '+' : ''}${m.delta_pct}%`}</td>
            <td className={GUARDRAIL_TONE[m.status] ?? ''}>{m.status === 'NOT_MEASURED' ? 'Not enough data' : m.status}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function RolloutForm({ exp, pending, onSubmit }: { exp: CROExperiment; pending: boolean; onSubmit: (body: RolloutBody) => void }) {
  const [plan, setPlan] = useState('');
  const [ack, setAck] = useState(false);
  const [ackGuards, setAckGuards] = useState(false);
  const [reported, setReported] = useState(false);
  const manual = exp.readout?.evidence_class !== 'OBSERVED';
  const guards = exp.readout?.guardrails;
  const breached = Boolean(guards?.any_breached);
  const unmeasured = !(guards?.measured ?? []).length;
  return (
    <form
      className="mt-2 space-y-1.5 rounded-control border border-line-subtle p-2.5 text-[12px]"
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit({ rollback_plan: plan, acknowledge_manual_readout: ack, acknowledge_unmeasured_guardrails: ackGuards, guardrail_breached: reported });
      }}
    >
      <p className="font-medium text-ink-primary">Authorize 100% rollout</p>
      <GuardrailTable guardrails={guards} />
      {breached ? (
        <p className="text-[11px] text-[var(--sev-critical)]">A guardrail was breached in the measured data. Rollout is blocked.</p>
      ) : null}
      <textarea
        rows={2}
        value={plan}
        onChange={(e) => setPlan(e.target.value)}
        placeholder="Rollback plan, e.g. turn off flag dristik_cro_… in GrowthBook and revert patch."
        aria-label="Rollback plan"
        className="w-full rounded-control border border-line-subtle bg-canvas px-2 py-1"
      />
      {unmeasured ? (
        <label className="flex items-center gap-1.5">
          <input type="checkbox" checked={ackGuards} onChange={(e) => setAckGuards(e.target.checked)} /> No guardrail could be measured; I checked revenue, errors and refunds in our analytics
        </label>
      ) : null}
      <label className="flex items-center gap-1.5">
        <input type="checkbox" checked={reported} onChange={(e) => setReported(e.target.checked)} /> A metric Dristik cannot see got worse (blocks rollout)
      </label>
      {manual ? (
        <label className="flex items-center gap-1.5">
          <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} /> The readout uses numbers typed in by a user; I verified them in the testing tool
        </label>
      ) : null}
      <button
        type="submit"
        disabled={pending || plan.trim().length < 10 || breached || reported || (manual && !ack) || (unmeasured && !ackGuards)}
        className="inline-flex items-center gap-1.5 rounded-control bg-accent px-3 py-1.5 font-medium text-white hover:bg-accent-hover disabled:opacity-50"
      >
        <ShieldCheck className="h-3.5 w-3.5" /> Approve rollout
      </button>
    </form>
  );
}

const fieldCls = 'w-full rounded-control border border-line-subtle bg-canvas px-2.5 py-1.5 text-[12px] text-ink-primary';

function LaunchForm({ expId, onDone }: { expId: string; onDone: () => void }) {
  const [provider, setProvider] = useState<'growthbook' | 'posthog'>('growthbook');
  const [apiKey, setApiKey] = useState('');
  const [projectId, setProjectId] = useState('');
  const [host, setHost] = useState('');
  const launch = useMutation({
    mutationFn: () =>
      api.post(`/cro-experiments/${expId}/launch`, {
        provider,
        api_key: apiKey.trim() || undefined,
        project_id: projectId.trim() || undefined,
        api_host: host.trim() || undefined,
      }),
    onSuccess: () => {
      setApiKey('');
      onDone();
    },
  });
  return (
    <details className="mt-2 rounded-control border border-line-subtle p-3 text-[12px]">
      <summary className="cursor-pointer font-medium text-ink-primary">Launch in GrowthBook or PostHog</summary>
      <form
        className="mt-2 grid grid-cols-1 gap-2 md:grid-cols-4"
        onSubmit={(e) => {
          e.preventDefault();
          launch.mutate();
        }}
      >
        <label className="flex flex-col gap-1 text-ink-secondary">
          Tool
          <select className={fieldCls} value={provider} onChange={(e) => setProvider(e.target.value as 'growthbook' | 'posthog')}>
            <option value="growthbook">GrowthBook</option>
            <option value="posthog">PostHog</option>
          </select>
        </label>
        <label className="flex flex-col gap-1 text-ink-secondary">
          API key
          <input className={fieldCls} type="password" autoComplete="off" value={apiKey} onChange={(e) => setApiKey(e.target.value)} placeholder="Used once, not stored" />
        </label>
        {provider === 'posthog' ? (
          <label className="flex flex-col gap-1 text-ink-secondary">
            PostHog project ID
            <input className={fieldCls} value={projectId} onChange={(e) => setProjectId(e.target.value)} />
          </label>
        ) : null}
        <label className="flex flex-col gap-1 text-ink-secondary">
          API host (self-hosted only)
          <input className={fieldCls} value={host} onChange={(e) => setHost(e.target.value)} placeholder="https://…" />
        </label>
        <div className="flex items-end md:col-span-4">
          <button type="submit" disabled={launch.isPending} className="rounded-control bg-accent px-3 py-1.5 font-medium text-white hover:bg-accent-hover disabled:opacity-50">
            {launch.isPending ? 'Launching…' : 'Launch experiment'}
          </button>
        </div>
      </form>
      {launch.error ? <ErrorState error={launch.error} /> : null}
    </details>
  );
}

function ManualReadoutForm({ expId, onDone }: { expId: string; onDone: () => void }) {
  const [v, setV] = useState({ control_visitors: '', control_conversions: '', variant_visitors: '', variant_conversions: '' });
  const n = (x: string) => Number.parseInt(x, 10);
  const valid = Object.values(v).every((x) => Number.isFinite(n(x)) && n(x) >= 0) && n(v.control_visitors) > 0 && n(v.variant_visitors) > 0;
  const evaluate = useMutation({
    mutationFn: () =>
      api.post(`/cro-experiments/${expId}/evaluate`, {
        control_visitors: n(v.control_visitors),
        control_conversions: n(v.control_conversions),
        variant_visitors: n(v.variant_visitors),
        variant_conversions: n(v.variant_conversions),
      }),
    onSuccess: onDone,
  });
  const fields: [keyof typeof v, string][] = [
    ['control_visitors', 'Control visitors'],
    ['control_conversions', 'Control conversions'],
    ['variant_visitors', 'Variant visitors'],
    ['variant_conversions', 'Variant conversions'],
  ];
  return (
    <details className="mt-2 rounded-control border border-line-subtle p-3 text-[12px]">
      <summary className="cursor-pointer font-medium text-ink-primary">Enter results by hand</summary>
      <p className="mt-1 text-ink-muted">Use this when the test ran in another tool. The readout is marked as user-reported, not measured.</p>
      <form
        className="mt-2 grid grid-cols-2 gap-2 md:grid-cols-5"
        onSubmit={(e) => {
          e.preventDefault();
          evaluate.mutate();
        }}
      >
        {fields.map(([k, label]) => (
          <label key={k} className="flex flex-col gap-1 text-ink-secondary">
            {label}
            <input className={fieldCls} inputMode="numeric" value={v[k]} onChange={(e) => setV({ ...v, [k]: e.target.value })} />
          </label>
        ))}
        <div className="flex items-end">
          <button type="submit" disabled={!valid || evaluate.isPending} className="rounded-control border border-line-subtle px-3 py-1.5 hover:bg-elevated disabled:opacity-50">
            {evaluate.isPending ? 'Calculating…' : 'Calculate readout'}
          </button>
        </div>
      </form>
      {evaluate.error ? <ErrorState error={evaluate.error} /> : null}
    </details>
  );
}

export function CROExperimentsPanel({ auditId }: { auditId: string | null }) {
  const queryClient = useQueryClient();
  const [name, setName] = useState('');
  const [hypothesis, setHypothesis] = useState('');
  const [targetUrl, setTargetUrl] = useState('https://');
  const [banner, setBanner] = useState<string | null>(null);

  const expQuery = useQuery({
    queryKey: ['cro-experiments', auditId],
    queryFn: () => api.get<{ experiments: CROExperiment[] }>(`/cro-experiments/${auditId}`),
    enabled: Boolean(auditId),
  });

  const invalidate = () => void queryClient.invalidateQueries({ queryKey: ['cro-experiments', auditId] });

  const createMutation = useMutation({
    mutationFn: () =>
      api.post(`/cro-experiments/${auditId}`, {
        name,
        hypothesis,
        target_url: targetUrl,
      }),
    onSuccess: () => {
      setName('');
      setHypothesis('');
      setBanner('Experiment hypothesis created with Evan Miller sample size.');
      invalidate();
    },
  });

  const measureMutation = useMutation({
    mutationFn: (expId: string) => api.post<{ status: string; reason?: string }>(`/cro-experiments/${expId}/measure`),
    onSuccess: (res) => {
      setBanner(res.status === 'MEASURED' ? 'Readout measured from your site events.' : res.reason ?? 'No exposures recorded yet.');
      invalidate();
    },
  });

  const promoteMutation = useMutation({
    mutationFn: ({ expId, body }: { expId: string; body: RolloutBody }) =>
      api.post(`/cro-experiments/${expId}/promote`, body),
    onSuccess: () => {
      setBanner('Validated winner promoted into a permanent deployable Remediation Patch.');
      invalidate();
    },
  });

  if (!auditId) {
    return (
      <EmptyState
        title="Select an audit to manage CRO Experiments"
        description="Turn CRO findings into statistically powered GrowthBook/PostHog A/B tests with SRM guardrails and human-approved winner rollouts."
      />
    );
  }
  if (expQuery.isLoading) return <LoadingSkeleton rows={4} />;
  if (expQuery.error) return <ErrorState error={expQuery.error} onRetry={() => void expQuery.refetch()} />;

  const experiments = expQuery.data?.experiments ?? [];

  return (
    <div className="space-y-4">
      <div className="rounded-card border border-line-subtle bg-surface p-4">
        <div className="mb-3 flex items-center gap-2">
          <FlaskConical className="h-4 w-4 text-accent" />
          <h2 className="text-[14px] font-semibold text-ink-primary">
            New CRO A/B Experiment Hypothesis
          </h2>
        </div>
        <div className="grid grid-cols-1 gap-2.5 md:grid-cols-3">
          <input
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Experiment name (e.g., Pricing Sticky CTA)"
            className="rounded-control border border-line-subtle bg-canvas px-3 py-1.5 text-[12px] text-ink-primary"
          />
          <input
            type="url"
            value={targetUrl}
            onChange={(e) => setTargetUrl(e.target.value)}
            placeholder="https://example.com/pricing"
            className="rounded-control border border-line-subtle bg-canvas px-3 py-1.5 text-[12px] text-ink-primary"
          />
          <button
            type="button"
            disabled={!name.trim() || hypothesis.trim().length < 10 || createMutation.isPending}
            onClick={() => createMutation.mutate()}
            className="inline-flex items-center justify-center gap-1.5 rounded-control bg-accent px-3 py-1.5 text-[12px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
          >
            <Plus className="h-3.5 w-3.5" />
            {createMutation.isPending ? 'Creating…' : 'Create Hypothesis'}
          </button>
        </div>
        <textarea
          rows={2}
          value={hypothesis}
          onChange={(e) => setHypothesis(e.target.value)}
          placeholder="If we simplify the hero CTA and add social proof near pricing, trial signups will increase by 15%..."
          className="mt-2.5 w-full rounded-control border border-line-subtle bg-canvas px-3 py-1.5 text-[12px] text-ink-primary"
        />
      </div>

      {banner ? (
        <div className="rounded-control border border-line-subtle bg-elevated px-3 py-2 text-[12px] text-ink-primary">
          {banner}
        </div>
      ) : null}

      {promoteMutation.error ? <ErrorState error={promoteMutation.error} /> : null}

      {experiments.length === 0 ? (
        <EmptyState
          title="No CRO experiments yet"
          description="Create a hypothesis above to compute required sample size and track SRM + statistical significance."
        />
      ) : (
        <div className="space-y-2.5">
          {experiments.map((exp) => (
            <div
              key={exp.exp_id}
              className="rounded-card border border-line-subtle bg-surface p-4"
            >
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <p className="text-[13.5px] font-semibold text-ink-primary">{exp.name}</p>
                  <p className="mt-0.5 text-[12px] text-ink-secondary">{exp.hypothesis}</p>
                  <p className="mt-1 font-mono text-[10.5px] text-ink-muted">
                    {exp.exp_id} · Target: {exp.target_url} · Required N/variant: {exp.required_sample_per_variant.toLocaleString()} · Status: {exp.status}
                  </p>
                </div>
                {exp.status !== 'ROLLED_OUT' ? (
                  <button
                    type="button"
                    disabled={measureMutation.isPending}
                    onClick={() => measureMutation.mutate(exp.exp_id)}
                    className="rounded-control border border-line-subtle px-3 py-1.5 text-[12px] hover:bg-elevated disabled:opacity-50"
                  >
                    Measure from site events
                  </button>
                ) : null}
              </div>
              {exp.readout?.verdict ? (
                <p className="mt-2 rounded bg-canvas px-2.5 py-1.5 font-mono text-[11px] text-ink-secondary">
                  {exp.readout.verdict}
                  <span className="ml-2 text-ink-muted">
                    [{exp.readout.evidence_class === 'OBSERVED' ? 'measured from site events' : 'user-reported numbers'}
                    {exp.readout.evaluated_at ? `, ${new Date(exp.readout.evaluated_at).toLocaleString()}` : ''}]
                  </span>
                </p>
              ) : null}
              {!exp.provider && !['ROLLED_OUT', 'WINNER_PENDING_APPROVAL', 'RUNNING'].includes(exp.status) ? (
                <LaunchForm expId={exp.exp_id} onDone={invalidate} />
              ) : null}
              {exp.status !== 'ROLLED_OUT' ? <ManualReadoutForm expId={exp.exp_id} onDone={invalidate} /> : null}
              {exp.status === 'STOPPED_GUARDRAIL' ? (
                <div className="mt-2">
                  <GuardrailTable guardrails={exp.readout?.guardrails} />
                </div>
              ) : null}
              {exp.status === 'WINNER_PENDING_APPROVAL' ? (
                <RolloutForm exp={exp} pending={promoteMutation.isPending} onSubmit={(body) => promoteMutation.mutate({ expId: exp.exp_id, body })} />
              ) : null}
              {exp.authorization ? (
                <p className="mt-2 text-[11px] text-ink-muted">
                  Rollout approved by {exp.authorization.approved_by} on {new Date(exp.authorization.approved_at).toLocaleString()}. Rollback: {exp.authorization.rollback_plan}
                </p>
              ) : null}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
