import { useState } from 'react';
import { Bell, Check, Play, ShieldCheck, Trash2, X } from 'lucide-react';
import { LoadingSkeleton } from '@/components/states/DataStates';
import {
  useAskAiAgents,
  useAskAiApprovals,
  useAskAiExecutions,
  useAskAiInsights,
  useCreateApproval,
  useCreateMonitoringRule,
  useDecideApproval,
  useDeleteMonitoringRule,
  useRunAgentDelegation,
} from './api';

export function AgentDelegationPanel({ projectId }: { projectId: string }) {
  const [goal, setGoal] = useState('');
  const agentsQuery = useAskAiAgents(projectId);
  const execsQuery = useAskAiExecutions(projectId);
  const delegate = useRunAgentDelegation(projectId);

  return (
    <div className="space-y-4">
      <div className="rounded-card border border-line-subtle bg-surface p-4">
        <h3 className="text-[14px] font-semibold text-ink-primary">Delegate Investigation to Specialist Agents</h3>
        <p className="mt-0.5 text-[12px] text-ink-muted">
          Ask AI automatically discovers matching specialists from Dristik&apos;s live registry ({agentsQuery.data?.count ?? 0} agents) and consolidates grounded findings.
        </p>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (!goal.trim()) return;
            delegate.mutate({ goal: goal.trim(), max_agents: 6 }, { onSuccess: () => setGoal('') });
          }}
          className="mt-3 flex gap-2"
        >
          <input
            value={goal}
            onChange={(e) => setGoal(e.target.value)}
            placeholder="e.g. Investigate why our SEO and CRO scores are dropping..."
            className="flex-1 rounded-control border border-line-subtle bg-surface px-3 py-2 text-[13px] text-ink-primary"
          />
          <button
            type="submit"
            disabled={delegate.isPending || !goal.trim()}
            className="inline-flex items-center gap-1.5 rounded-control bg-accent px-4 py-2 text-[12px] font-medium text-white hover:bg-accent-hover disabled:opacity-60"
          >
            <Play className="h-3.5 w-3.5" /> {delegate.isPending ? 'Running…' : 'Delegate'}
          </button>
        </form>
      </div>

      {(execsQuery.data?.executions.length ?? 0) > 0 ? (
        <div className="space-y-3">
          <h4 className="text-[13px] font-semibold text-ink-primary">Recent Multi-Agent Executions</h4>
          {execsQuery.data!.executions.map((ex) => (
            <div key={ex.execution_id} className="rounded-card border border-line-subtle bg-surface p-4">
              <div className="flex items-center justify-between gap-2">
                <div className="text-[13px] font-semibold text-ink-primary">{ex.goal}</div>
                <span className="rounded-full bg-emerald-500/10 px-2 py-0.5 text-[11px] font-medium text-emerald-600 dark:text-emerald-400">
                  {ex.status}
                </span>
              </div>
              <p className="mt-1 text-[12px] text-ink-secondary">{ex.result?.summary}</p>
              <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {ex.agents.map((ag) => (
                  <div key={ag.agent_id} className="rounded-control border border-line-subtle bg-elevated p-2.5">
                    <div className="text-[12px] font-medium text-ink-primary">{ag.name}</div>
                    <div className="font-mono text-[10px] text-ink-muted">{ag.agent_id}</div>
                    <ul className="mt-1.5 space-y-0.5 text-[11px] text-ink-secondary">
                      {ag.highlights.slice(0, 2).map((h, i) => (
                        <li key={i}>• {h}</li>
                      ))}
                    </ul>
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>
      ) : null}

      <div className="rounded-card border border-line-subtle bg-surface p-4">
        <h4 className="text-[13px] font-semibold text-ink-primary">
          Discovered Specialist Registry ({agentsQuery.data?.count ?? 0})
        </h4>
        {agentsQuery.isLoading ? (
          <LoadingSkeleton rows={3} />
        ) : (
          <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {(agentsQuery.data?.agents ?? []).slice(0, 30).map((a) => (
              <div key={a.agent_id} className="rounded-control border border-line-subtle bg-elevated p-2.5">
                <div className="text-[12px] font-semibold text-ink-primary">{a.name}</div>
                <div className="font-mono text-[10px] text-ink-muted">{a.agent_id}</div>
                {a.pillar ? <div className="mt-0.5 text-[11px] text-accent">{a.pillar}</div> : null}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

export function OperationsAndMonitoringPanel({ projectId }: { projectId: string }) {
  const approvalsQuery = useAskAiApprovals(projectId);
  const insightsQuery = useAskAiInsights(projectId);
  const createApproval = useCreateApproval(projectId);
  const decideApproval = useDecideApproval(projectId);
  const createRule = useCreateMonitoringRule(projectId);
  const deleteRule = useDeleteMonitoringRule(projectId);

  const [ruleName, setRuleName] = useState('');
  const [metric, setMetric] = useState('overall_score');
  const [operator, setOperator] = useState('lt');
  const [threshold, setThreshold] = useState('70');

  return (
    <div className="space-y-4">
      {/* Proactive Intelligence Alerts */}
      <div className="rounded-card border border-line-subtle bg-surface p-4">
        <div className="flex items-center gap-2">
          <Bell className="h-4 w-4 text-accent" />
          <h3 className="text-[14px] font-semibold text-ink-primary">Proactive Intelligence &amp; Alerts</h3>
        </div>
        {insightsQuery.isLoading ? (
          <LoadingSkeleton rows={2} />
        ) : (insightsQuery.data?.alerts.length ?? 0) === 0 ? (
          <p className="mt-2 text-[12px] text-ink-muted">No active anomalies or triggered rules detected.</p>
        ) : (
          <div className="mt-3 space-y-2">
            {insightsQuery.data!.alerts.map((al) => (
              <div key={al.id} className="rounded-control border border-line-subtle bg-elevated p-3">
                <div className="flex items-center justify-between">
                  <span className="text-[13px] font-medium text-ink-primary">{al.title}</span>
                  <span className="rounded-full bg-amber-500/10 px-2 py-0.5 text-[10px] font-semibold uppercase text-amber-600 dark:text-amber-400">
                    {al.severity}
                  </span>
                </div>
                <p className="mt-1 text-[12px] text-ink-secondary">{al.detail}</p>
                <p className="mt-1 text-[11px] text-accent">Recommended: {al.recommended_action}</p>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Monitoring Rules */}
      <div className="rounded-card border border-line-subtle bg-surface p-4">
        <h3 className="text-[14px] font-semibold text-ink-primary">Continuous Monitoring Rules</h3>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (!ruleName.trim()) return;
            createRule.mutate(
              { name: ruleName.trim(), metric, operator, threshold: Number(threshold) || 70, cadence: 'on_audit' },
              { onSuccess: () => setRuleName('') },
            );
          }}
          className="mt-3 grid gap-2 sm:grid-cols-5"
        >
          <input
            value={ruleName}
            onChange={(e) => setRuleName(e.target.value)}
            placeholder="Rule name (e.g. Health drop alert)"
            className="rounded-control border border-line-subtle bg-surface px-3 py-1.5 text-[12px] sm:col-span-2"
          />
          <select value={metric} onChange={(e) => setMetric(e.target.value)} className="rounded-control border border-line-subtle bg-surface px-2 py-1.5 text-[12px]">
            <option value="overall_score">Overall Score</option>
            <option value="google_score">Google / SEO Score</option>
            <option value="human_score">Human / CRO Score</option>
            <option value="ai_readiness">AI Readiness</option>
            <option value="critical_high_findings">Critical/High Findings</option>
          </select>
          <div className="flex gap-1">
            <select value={operator} onChange={(e) => setOperator(e.target.value)} className="rounded-control border border-line-subtle bg-surface px-2 py-1.5 text-[12px]">
              <option value="lt">&lt;</option>
              <option value="gt">&gt;</option>
              <option value="drop_by">drops by</option>
            </select>
            <input
              type="number"
              value={threshold}
              onChange={(e) => setThreshold(e.target.value)}
              className="w-20 rounded-control border border-line-subtle bg-surface px-2 py-1.5 text-[12px]"
            />
          </div>
          <button type="submit" disabled={createRule.isPending} className="rounded-control bg-accent px-3 py-1.5 text-[12px] font-medium text-white hover:bg-accent-hover">
            Add rule
          </button>
        </form>
        {(insightsQuery.data?.rules.length ?? 0) > 0 ? (
          <ul className="mt-3 divide-y divide-line-subtle rounded-control border border-line-subtle">
            {insightsQuery.data!.rules.map((r) => (
              <li key={r.rule_id} className="flex items-center justify-between px-3 py-2 text-[12px]">
                <span>
                  <strong className="text-ink-primary">{r.name}</strong>{' '}
                  <span className="text-ink-muted">({r.metric} {r.operator} {r.threshold} · {r.cadence})</span>
                </span>
                <button type="button" onClick={() => deleteRule.mutate(r.rule_id)} className="text-ink-muted hover:text-rose-500">
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </li>
            ))}
          </ul>
        ) : null}
      </div>

      {/* Approval-Gated Operational Actions (Level 3) */}
      <div className="rounded-card border border-line-subtle bg-surface p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-accent" />
            <h3 className="text-[14px] font-semibold text-ink-primary">Approval-Gated Operations (Level 3)</h3>
          </div>
          <div className="flex flex-wrap gap-1.5">
            <button
              type="button"
              onClick={() =>
                createApproval.mutate({
                  action_type: 'create_content_draft',
                  title: 'Stage AI visibility gap content draft',
                  description: 'Draft an approval-gated Content Studio article targeting the highest-impact citation gap.',
                  permission_level: 'level_2_workspace',
                })
              }
              className="rounded-control border border-line-subtle px-2.5 py-1 text-[12px] text-ink-secondary hover:bg-elevated"
            >
              + Stage Content Draft
            </button>
            <button
              type="button"
              onClick={() =>
                createApproval.mutate({
                  action_type: 'create_outreach_draft',
                  title: 'Stage publisher correction outreach draft',
                  description: 'Draft a fact-grounded correction email to a citing publisher for human approval.',
                  permission_level: 'level_3_external',
                })
              }
              className="rounded-control border border-line-subtle px-2.5 py-1 text-[12px] text-ink-secondary hover:bg-elevated"
            >
              + Stage Outreach Draft
            </button>
            <button
              type="button"
              onClick={() =>
                createApproval.mutate({
                  action_type: 'update_llms_txt',
                  title: 'Stage llms.txt update',
                  description: 'Prepare an updated llms.txt release reflecting newly published pages for approval.',
                  permission_level: 'level_2_workspace',
                })
              }
              className="rounded-control border border-line-subtle px-2.5 py-1 text-[12px] text-ink-secondary hover:bg-elevated"
            >
              + Stage llms.txt Update
            </button>
            <button
              type="button"
              onClick={() =>
                createApproval.mutate({
                  action_type: 'run_audit',
                  title: 'Run fresh full-site retest audit',
                  description: 'Verify whether recent SEO/CRO fixes improved scores and evidence certification.',
                  permission_level: 'level_3_external',
                })
              }
              className="rounded-control border border-line-subtle px-2.5 py-1 text-[12px] text-ink-secondary hover:bg-elevated"
            >
              + Request Retest Approval
            </button>
          </div>
        </div>
        {(approvalsQuery.data?.approvals.length ?? 0) === 0 ? (
          <p className="mt-2 text-[12px] text-ink-muted">No pending or historical approval requests.</p>
        ) : (
          <div className="mt-3 space-y-2">
            {approvalsQuery.data!.approvals.map((ap) => (
              <div key={ap.approval_id} className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-line-subtle bg-elevated p-3">
                <div>
                  <div className="text-[13px] font-medium text-ink-primary">{ap.title}</div>
                  <div className="text-[11px] text-ink-muted">{ap.description || ap.action_type} · {ap.permission_level}</div>
                </div>
                {ap.status === 'pending' ? (
                  <div className="flex gap-1.5">
                    <button
                      type="button"
                      onClick={() => decideApproval.mutate({ id: ap.approval_id, decision: 'approve' })}
                      className="inline-flex items-center gap-1 rounded-control bg-emerald-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-emerald-700"
                    >
                      <Check className="h-3 w-3" /> Approve
                    </button>
                    <button
                      type="button"
                      onClick={() => decideApproval.mutate({ id: ap.approval_id, decision: 'reject' })}
                      className="inline-flex items-center gap-1 rounded-control border border-line-subtle px-2.5 py-1 text-[11px] text-ink-secondary hover:bg-surface"
                    >
                      <X className="h-3 w-3" /> Reject
                    </button>
                  </div>
                ) : (
                  <span className="rounded-full bg-surface px-2.5 py-0.5 text-[11px] font-medium uppercase text-ink-secondary">
                    {ap.status}
                  </span>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
