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
  };
  authorization?: { approved_by: string; approved_at: string; rollback_plan: string } | null;
}

function RolloutForm({ exp, pending, onSubmit }: { exp: CROExperiment; pending: boolean; onSubmit: (body: { rollback_plan: string; acknowledge_manual_readout: boolean; guardrail_breached: boolean }) => void }) {
  const [plan, setPlan] = useState('');
  const [ack, setAck] = useState(false);
  const [guardrail, setGuardrail] = useState(false);
  const manual = exp.readout?.evidence_class !== 'OBSERVED';
  return (
    <form
      className="mt-2 space-y-1.5 rounded-control border border-line-subtle p-2.5 text-[12px]"
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit({ rollback_plan: plan, acknowledge_manual_readout: ack, guardrail_breached: guardrail });
      }}
    >
      <p className="font-medium text-ink-primary">Authorize 100% rollout</p>
      <textarea
        rows={2}
        value={plan}
        onChange={(e) => setPlan(e.target.value)}
        placeholder="Rollback plan, e.g. turn off flag dristik_cro_… in GrowthBook and revert patch."
        aria-label="Rollback plan"
        className="w-full rounded-control border border-line-subtle bg-canvas px-2 py-1"
      />
      <label className="flex items-center gap-1.5">
        <input type="checkbox" checked={guardrail} onChange={(e) => setGuardrail(e.target.checked)} /> A guardrail metric (revenue, errors, bounce) got worse
      </label>
      {manual ? (
        <label className="flex items-center gap-1.5">
          <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} /> The readout uses numbers typed in by a user; I verified them in the testing tool
        </label>
      ) : null}
      <button
        type="submit"
        disabled={pending || plan.trim().length < 10 || guardrail || (manual && !ack)}
        className="inline-flex items-center gap-1.5 rounded-control bg-accent px-3 py-1.5 font-medium text-white hover:bg-accent-hover disabled:opacity-50"
      >
        <ShieldCheck className="h-3.5 w-3.5" /> Approve rollout
      </button>
    </form>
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
    mutationFn: ({ expId, body }: { expId: string; body: { rollback_plan: string; acknowledge_manual_readout: boolean; guardrail_breached: boolean } }) =>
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
