import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import { Card, Loading, Td, Th } from '@/features/brand-vault/ui';

export interface Capability {
  capability_id: string; name: string; category: string; status: string; detail: string; last_run_at: string | null;
  dependencies: string[]; evidence: Record<string, unknown>;
}
export interface CapabilityStatus { generated_at: string; summary: Record<string, number>; capabilities: Capability[]; method: string }

const TONE: Record<string, string> = {
  OPERATIONAL: 'bg-status-ok-bg text-status-ok', READY: 'bg-status-info-bg text-status-info', DEGRADED: 'bg-status-degraded-bg text-status-degraded',
  FAILED: 'bg-status-failed-bg text-status-failed', NOT_CONFIGURED: 'bg-elevated text-ink-secondary', NOT_CONNECTED: 'bg-elevated text-ink-secondary',
  UNMEASURED: 'bg-elevated text-ink-muted',
};
const ORDER = ['FAILED', 'DEGRADED', 'NOT_CONNECTED', 'NOT_CONFIGURED', 'UNMEASURED', 'READY', 'OPERATIONAL'];

export function CapabilitiesView() {
  const q = useQuery({ queryKey: ['platform', 'capabilities'], queryFn: () => api.get<CapabilityStatus>('/platform/capabilities'), refetchInterval: 60_000 });
  if (!q.data) return <Loading q={q} />;
  const caps = [...q.data.capabilities].sort((a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status));
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2 text-[12px]">
        {ORDER.filter((s) => q.data.summary[s]).map((s) => (
          <span key={s} className={`rounded px-2 py-1 font-medium ${TONE[s]}`}>{q.data.summary[s]} {s.toLowerCase().replace('_', ' ')}</span>
        ))}
      </div>
      <Card title="Capability status">
        <table className="w-full text-[12px]">
          <thead><tr><Th>Capability</Th><Th>Status</Th><Th>Why</Th><Th>Last real run</Th></tr></thead>
          <tbody>
            {caps.map((c) => (
              <tr key={c.capability_id} className="border-t border-line-subtle">
                <Td><div className="font-medium text-ink-primary">{c.name}</div><div className="font-mono text-[10px] text-ink-muted">{c.capability_id}</div></Td>
                <Td><span className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${TONE[c.status] ?? ''}`}>{c.status.replace('_', ' ')}</span></Td>
                <Td className="text-ink-secondary">{c.detail}</Td>
                <Td className="text-ink-muted">{c.last_run_at ? new Date(c.last_run_at).toLocaleString() : '—'}</Td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
      <p className="text-[11px] text-ink-muted">{q.data.method} Updated {new Date(q.data.generated_at).toLocaleTimeString()}.</p>
    </div>
  );
}
