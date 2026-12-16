import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Briefcase, CheckCircle2, Copy, Send } from 'lucide-react';
import { api } from '@/api/client';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { RevokePacket } from './SmallActions';

interface ApprovalPacket {
  packet_id: string;
  revoked_at?: string | null;
  share_token: string;
  analysis_id: string;
  title: string;
  status: string;
  sla_due_at: string;
  qa_reviewer: string;
  client_decision_by?: string | null;
  client_notes?: string | null;
  snapshot?: {
    patches_preview?: Array<{ patch_id: string; title: string; status: string }>;
    content_preview?: Array<{ item_id: string; title: string; status: string }>;
    sprints_count?: number;
    experiments_count?: number;
    authority_targets_count?: number;
  };
}

export function AgencyDeskPanel({ auditId }: { auditId: string | null }) {
  const queryClient = useQueryClient();
  const [title, setTitle] = useState('Monthly SEO / GEO / AEO / CRO Deliverable Packet');
  const [slaDays, setSlaDays] = useState(3);
  const [banner, setBanner] = useState<string | null>(null);

  const queueQuery = useQuery({
    queryKey: ['agency-desk', 'queue'],
    queryFn: () =>
      api.get<{ summary: Record<string, number>; packets: ApprovalPacket[] }>('/agency-desk/queue'),
  });

  const invalidate = () => void queryClient.invalidateQueries({ queryKey: ['agency-desk', 'queue'] });

  const createPacketMutation = useMutation({
    mutationFn: () =>
      api.post<{ packet: ApprovalPacket }>(`/agency-desk/${auditId}/packets`, {
        title: title.trim() || 'Monthly Deliverable Packet',
        sla_days: slaDays,
      }),
    onSuccess: (res) => {
      setBanner(`Created Client Approval Packet (${res.packet.packet_id}). Share token copied-ready.`);
      invalidate();
    },
  });

  if (queueQuery.isLoading) return <LoadingSkeleton rows={4} />;
  if (queueQuery.error) return <ErrorState error={queueQuery.error} onRetry={() => void queueQuery.refetch()} />;

  const summary = queueQuery.data?.summary ?? {};
  const packets = queueQuery.data?.packets ?? [];

  return (
    <div className="space-y-4">
      <div className="rounded-card border border-line-subtle bg-surface p-4">
        <div className="mb-3 flex items-center gap-2">
          <Briefcase className="h-4 w-4 text-accent" />
          <h2 className="text-[14px] font-semibold text-ink-primary">
            Managed Agency Fulfillment Desk & Client Approval Portal
          </h2>
        </div>
        <div className="grid grid-cols-1 gap-2.5 md:grid-cols-12">
          <input
            type="text"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Monthly Deliverable Packet title"
            className="rounded-control border border-line-subtle bg-canvas px-3 py-1.5 text-[12px] text-ink-primary md:col-span-7"
          />
          <input
            type="number"
            min={1}
            max={30}
            value={slaDays}
            onChange={(e) => setSlaDays(Number(e.target.value) || 3)}
            className="rounded-control border border-line-subtle bg-canvas px-3 py-1.5 text-[12px] text-ink-primary md:col-span-2"
            title="Client review SLA (days)"
          />
          <button
            type="button"
            disabled={!auditId || createPacketMutation.isPending}
            onClick={() => createPacketMutation.mutate()}
            className="inline-flex items-center justify-center gap-1.5 rounded-control bg-accent px-3 py-1.5 text-[12px] font-medium text-white hover:bg-accent-hover disabled:opacity-50 md:col-span-3"
          >
            <Send className="h-3.5 w-3.5" />
            {createPacketMutation.isPending ? 'Creating…' : 'Send Client Approval Packet'}
          </button>
        </div>

        <div className="mt-3 flex flex-wrap gap-3 font-mono text-[11px] text-ink-muted">
          <span>Total: <strong className="text-ink-primary">{summary.total ?? 0}</strong></span>
          <span>Awaiting Client: <strong className="text-accent">{summary.awaiting_client ?? 0}</strong></span>
          <span>Approved: <strong className="text-[var(--status-ok)]">{summary.approved ?? 0}</strong></span>
          <span>Revision Requested: <strong className="text-[var(--status-degraded)]">{summary.revision_requested ?? 0}</strong></span>
        </div>
      </div>

      {banner ? (
        <div className="rounded-control border border-[var(--status-ok)]/30 bg-[var(--status-ok)]/10 px-3 py-2 text-[12px] text-ink-primary">
          {banner}
        </div>
      ) : null}
      {createPacketMutation.error ? <ErrorState error={createPacketMutation.error} /> : null}

      {packets.length === 0 ? (
        <EmptyState
          title="No client approval packets yet"
          description="Bundle QA-reviewed patches, Content Studio drafts, CRO experiments, and authority pitches into one client sign-off link."
        />
      ) : (
        <div className="space-y-2.5">
          {packets.map((pkt) => (
            <div key={pkt.packet_id} className="rounded-card border border-line-subtle bg-surface p-4">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <div className="flex items-center gap-2">
                    <span className="text-[13.5px] font-semibold text-ink-primary">{pkt.title}</span>
                    <span className="rounded border border-line-subtle bg-canvas px-1.5 py-0.5 font-mono text-[10px] text-accent">
                      {pkt.status}
                    </span>
                  </div>
                  <p className="mt-0.5 font-mono text-[10.5px] text-ink-muted">
                    {pkt.packet_id} · QA: {pkt.qa_reviewer} · SLA Due: {new Date(pkt.sla_due_at).toLocaleDateString()}
                    {pkt.client_decision_by ? ` · Signed by: ${pkt.client_decision_by}` : ''}
                  </p>
                </div>

                <div className="flex items-center gap-1.5">
                  {!pkt.revoked_at ? <RevokePacket packetId={pkt.packet_id} onDone={() => void queueQuery.refetch()} /> : <span className="text-[11px] text-ink-muted">Link revoked</span>}
                  <button
                    type="button"
                    onClick={() => {
                      const url = `${window.location.origin}/portal/${pkt.share_token}`;
                      void navigator.clipboard?.writeText(url);
                      setBanner(`Copied client approval portal link: ${url}`);
                    }}
                    className="inline-flex items-center gap-1 rounded-control border border-line-subtle bg-canvas px-2.5 py-1 font-mono text-[11px] text-ink-primary hover:bg-elevated"
                  >
                    <Copy className="h-3 w-3 text-accent" />
                    Copy Portal Link
                  </button>
                  <a
                    href={`/portal/${pkt.share_token}`}
                    target="_blank"
                    rel="noreferrer"
                    className="rounded-control border border-accent/40 bg-accent-soft px-2.5 py-1 text-[11px] font-medium text-accent hover:bg-elevated"
                  >
                    Open Portal
                  </a>
                </div>
              </div>

              {pkt.snapshot ? (
                <div className="mt-2.5 flex flex-wrap gap-3 font-mono text-[11px] text-ink-secondary">
                  <span>{pkt.snapshot.patches_preview?.length ?? 0} patches</span>
                  <span>{pkt.snapshot.content_preview?.length ?? 0} articles/drafts</span>
                  <span>{pkt.snapshot.experiments_count ?? 0} CRO experiments</span>
                  <span>{pkt.snapshot.authority_targets_count ?? 0} authority targets</span>
                </div>
              ) : null}

              {pkt.status === 'APPROVED' ? (
                <p className="mt-2 inline-flex items-center gap-1 text-[11.5px] text-[var(--status-ok)]">
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  Client approved — included patches & content drafts automatically unlocked for deployment.
                </p>
              ) : null}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
