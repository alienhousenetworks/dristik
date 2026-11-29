import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { ProvenanceBadge } from '@/components/trust/ProvenanceBadge';
import { useAnalysesList } from '@/features/dashboard/api';

interface WorkforceAgent {
  agent_id: string;
  agent_name: string;
  domain: string;
  description: string;
  status: string;
  mode: 'DETERMINISTIC' | 'HYBRID' | string;
  claims_count: number;
  unavailable_reason?: string | null;
}

interface WorkforceResponse {
  analysis_id: string;
  total_agents: number;
  agents: WorkforceAgent[];
}

export function AgentsWorkforcePage({
  defaultFilter = 'all',
}: {
  defaultFilter?: 'all' | 'failures';
}) {
  const [params, setParams] = useSearchParams();
  const analysesQuery = useAnalysesList(30);
  const analyses = useMemo(() => analysesQuery.data ?? [], [analysesQuery.data]);

  const selectedAuditId =
    params.get('audit') ||
    analyses.find((a) => String(a.status).toLowerCase() === 'completed')?.analysis_id ||
    analyses[0]?.analysis_id ||
    null;

  const q = params.get('q') ?? '';
  const statusFilter = params.get('status') ?? defaultFilter;

  const workforceQuery = useQuery({
    queryKey: ['agents', 'workforce', selectedAuditId],
    queryFn: () => api.get<WorkforceResponse>(`/analyses/${selectedAuditId}/agent-workforce`),
    enabled: Boolean(selectedAuditId),
  });

  const filteredAgents = useMemo(() => {
    const list = workforceQuery.data?.agents ?? [];
    return list.filter((a) => {
      const matchesQ =
        !q ||
        a.agent_name.toLowerCase().includes(q.toLowerCase()) ||
        a.domain.toLowerCase().includes(q.toLowerCase()) ||
        a.description.toLowerCase().includes(q.toLowerCase());
      if (!matchesQ) return false;
      if (statusFilter === 'failures') {
        return a.status === 'failed' || a.status === 'unavailable' || Boolean(a.unavailable_reason);
      }
      if (statusFilter !== 'all') {
        return a.status.toLowerCase() === statusFilter;
      }
      return true;
    });
  }, [workforceQuery.data, q, statusFilter]);

  if (analysesQuery.isLoading || workforceQuery.isLoading) {
    return <LoadingSkeleton rows={6} />;
  }
  if (workforceQuery.error) {
    return (
      <ErrorState
        error={workforceQuery.error}
        onRetry={() => void workforceQuery.refetch()}
      />
    );
  }

  const totalFromApi = workforceQuery.data?.total_agents ?? 0;

  return (
    <div className="space-y-5">
      <PageHeader
        title={defaultFilter === 'failures' ? 'Agent Failures & Unavailability' : 'AI Agent Workforce'}
        description={`Audit-scoped workforce (${totalFromApi} agents returned by backend). No global catalog endpoint exists.`}
        actions={
          analyses.length > 0 ? (
            <select
              aria-label="Select audit for agent workforce"
              value={selectedAuditId ?? ''}
              onChange={(e) => {
                const next = new URLSearchParams(params);
                next.set('audit', e.target.value);
                setParams(next, { replace: true });
              }}
              className="rounded-control border border-line-subtle bg-surface px-3 py-1.5 font-mono text-[12px] text-ink-primary"
            >
              {analyses.map((a) => (
                <option key={a.analysis_id} value={a.analysis_id}>
                  {a.domain} · {a.status}
                </option>
              ))}
            </select>
          ) : null
        }
      />

      {!selectedAuditId ? (
        <EmptyState
          title="Select or run an audit first"
          description="Agent workforce records are scoped to a specific audit execution."
        />
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-3 rounded-card border border-line-subtle bg-surface p-3">
            <input
              value={q}
              onChange={(e) => {
                const next = new URLSearchParams(params);
                if (e.target.value) next.set('q', e.target.value);
                else next.delete('q');
                setParams(next, { replace: true });
              }}
              placeholder="Search loaded audit agents by name or domain…"
              className="min-w-[220px] flex-1 rounded-control border border-line-subtle bg-elevated px-3 py-1.5 text-[13px]"
            />
            <select
              aria-label="Filter agent status"
              value={statusFilter}
              onChange={(e) => {
                const next = new URLSearchParams(params);
                next.set('status', e.target.value);
                setParams(next, { replace: true });
              }}
              className="rounded-control border border-line-subtle bg-surface px-3 py-1.5 text-[13px]"
            >
              <option value="all">All statuses</option>
              <option value="completed">Completed</option>
              <option value="failures">Failed / Unavailable</option>
              <option value="pending">Pending</option>
            </select>
          </div>

          {filteredAgents.length === 0 ? (
            <EmptyState
              variant="filtered"
              title="No matching agents"
              description="No agents in this audit match the current filter."
            />
          ) : (
            <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface">
              <table className="w-full border-collapse text-left text-[13px]">
                <thead>
                  <tr className="border-b border-line-subtle bg-elevated text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                    <th className="px-[var(--cell-px)] py-2.5">Agent</th>
                    <th className="px-[var(--cell-px)] py-2.5">Domain</th>
                    <th className="px-[var(--cell-px)] py-2.5">Mode</th>
                    <th className="px-[var(--cell-px)] py-2.5">Status</th>
                    <th className="px-[var(--cell-px)] py-2.5">Claims</th>
                    <th className="px-[var(--cell-px)] py-2.5">Unavailable Reason</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line-subtle">
                  {filteredAgents.map((agent) => (
                    <tr key={agent.agent_id} className="h-[var(--row-height)] hover:bg-elevated/60">
                      <td className="px-[var(--cell-px)]">
                        <div className="font-medium text-ink-primary">{agent.agent_name}</div>
                        <div className="max-w-md truncate text-[11px] text-ink-muted">
                          {agent.description}
                        </div>
                      </td>
                      <td className="px-[var(--cell-px)] font-mono text-[12px] text-ink-secondary">
                        {agent.domain}
                      </td>
                      <td className="px-[var(--cell-px)]">
                        <ProvenanceBadge
                          epistemicClass={
                            agent.mode === 'DETERMINISTIC' ? 'PYTHON_VERIFIED' : 'AI_INFERRED'
                          }
                        />
                      </td>
                      <td className="px-[var(--cell-px)] font-mono text-[12px] text-ink-primary">
                        {agent.status}
                      </td>
                      <td className="tabular-nums px-[var(--cell-px)] font-mono text-[12px]">
                        {agent.claims_count}
                      </td>
                      <td className="px-[var(--cell-px)] text-[12px] text-ink-secondary">
                        {agent.unavailable_reason ?? '—'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div className="border-t border-line-subtle bg-elevated px-4 py-2 text-[11px] text-ink-muted">
                Showing {filteredAgents.length} of {totalFromApi} returned agents for audit{' '}
                <span className="font-mono">{selectedAuditId}</span>.
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
