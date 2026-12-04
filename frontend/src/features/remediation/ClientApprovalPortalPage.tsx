import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { CheckCircle2, FileText, ShieldCheck, XCircle } from 'lucide-react';
import { useParams } from 'react-router-dom';
import { api } from '@/api/client';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';

interface PortalPacket {
  packet_id: string;
  title: string;
  status: string;
  sla_due_at: string;
  qa_reviewer: string;
  client_decision_by?: string | null;
  client_notes?: string | null;
  snapshot?: {
    website_url?: string;
    patches_preview?: Array<{ patch_id: string; title: string; risk_level?: string; status: string }>;
    content_preview?: Array<{ item_id: string; title: string; status: string }>;
    sprints_count?: number;
    experiments_count?: number;
    authority_targets_count?: number;
  };
}

export function ClientApprovalPortalPage() {
  const { token } = useParams<{ token: string }>();
  const [reviewerEmail, setReviewerEmail] = useState('');
  const [notes, setNotes] = useState('');
  const [confirmation, setConfirmation] = useState<string | null>(null);

  const portalQuery = useQuery({
    queryKey: ['agency-portal', token],
    queryFn: () => api.get<{ packet: PortalPacket }>(`/agency-desk/portal/${token}`),
    enabled: Boolean(token),
    retry: false,
  });

  const decideMutation = useMutation({
    mutationFn: (decision: 'APPROVE' | 'REQUEST_REVISION') =>
      api.post<{ packet: PortalPacket; cascaded_approvals: { patches: number; content_items: number } }>(
        `/agency-desk/portal/${token}/decide`,
        {
          decision,
          reviewer_email: reviewerEmail.trim(),
          notes: notes.trim() || undefined,
        },
      ),
    onSuccess: (res) => {
      if (res.packet.status === 'APPROVED') {
        setConfirmation(
          `Approved! Unlocked ${res.cascaded_approvals.patches} patches and ${res.cascaded_approvals.content_items} content drafts for deployment.`,
        );
      } else {
        setConfirmation('Revision request recorded and sent back to the agency fulfillment queue.');
      }
      void portalQuery.refetch();
    },
  });

  if (portalQuery.isLoading) {
    return (
      <div className="mx-auto max-w-4xl p-6">
        <LoadingSkeleton rows={6} />
      </div>
    );
  }
  if (portalQuery.error) {
    return (
      <div className="mx-auto max-w-4xl p-6">
        <ErrorState error={portalQuery.error} onRetry={() => void portalQuery.refetch()} />
      </div>
    );
  }

  const pkt = portalQuery.data?.packet;
  if (!pkt) return null;

  const snap = pkt.snapshot ?? {};
  const isDecided = pkt.status === 'APPROVED' || pkt.status === 'REVISION_REQUESTED';

  return (
    <div className="min-h-screen bg-canvas px-4 py-8 text-ink-primary">
      <div className="mx-auto max-w-4xl space-y-5">
        <header className="rounded-card border border-line-subtle bg-surface p-6">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1.5 rounded bg-accent-soft px-2.5 py-1 font-mono text-[11px] font-semibold uppercase text-accent">
              <ShieldCheck className="h-3.5 w-3.5" />
              Dristik Client Approval Portal
            </span>
            <span className="rounded border border-line-subtle bg-canvas px-2.5 py-1 font-mono text-[11px] text-ink-secondary">
              Status: {pkt.status}
            </span>
          </div>
          <h1 className="mt-3 text-[20px] font-semibold text-ink-primary">{pkt.title}</h1>
          <p className="mt-1 font-mono text-[11.5px] text-ink-muted">
            {snap.website_url ? `${snap.website_url} · ` : ''}
            QA Reviewed by: {pkt.qa_reviewer} · Review SLA Due: {new Date(pkt.sla_due_at).toLocaleDateString()}
          </p>
        </header>

        {confirmation ? (
          <div className="rounded-card border border-[var(--status-ok)]/40 bg-[var(--status-ok)]/10 p-4 text-[13px] text-ink-primary">
            {confirmation}
          </div>
        ) : null}

        {decideMutation.error ? <ErrorState error={decideMutation.error} /> : null}

        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <div className="rounded-card border border-line-subtle bg-surface p-3.5">
            <p className="font-mono text-[10.5px] uppercase text-ink-muted">Remediation Fixes</p>
            <p className="mt-1 text-[20px] font-semibold">{snap.patches_preview?.length ?? 0}</p>
          </div>
          <div className="rounded-card border border-line-subtle bg-surface p-3.5">
            <p className="font-mono text-[10.5px] uppercase text-ink-muted">Content & AEO Drafts</p>
            <p className="mt-1 text-[20px] font-semibold">{snap.content_preview?.length ?? 0}</p>
          </div>
          <div className="rounded-card border border-line-subtle bg-surface p-3.5">
            <p className="font-mono text-[10.5px] uppercase text-ink-muted">CRO Experiments</p>
            <p className="mt-1 text-[20px] font-semibold">{snap.experiments_count ?? 0}</p>
          </div>
          <div className="rounded-card border border-line-subtle bg-surface p-3.5">
            <p className="font-mono text-[10.5px] uppercase text-ink-muted">Authority Targets</p>
            <p className="mt-1 text-[20px] font-semibold">{snap.authority_targets_count ?? 0}</p>
          </div>
        </div>

        {(snap.patches_preview?.length ?? 0) > 0 ? (
          <section className="rounded-card border border-line-subtle bg-surface p-5">
            <h2 className="text-[14px] font-semibold text-ink-primary">Included Technical & SEO/GEO Fixes</h2>
            <ul className="mt-3 space-y-1.5 text-[12.5px]">
              {snap.patches_preview!.map((p) => (
                <li
                  key={p.patch_id}
                  className="flex items-center justify-between gap-2 rounded-control border border-line-subtle bg-canvas/60 px-3 py-2"
                >
                  <span className="truncate font-medium">{p.title}</span>
                  <span className="shrink-0 font-mono text-[10.5px] text-ink-muted">
                    {p.risk_level ?? ''} · {p.status}
                  </span>
                </li>
              ))}
            </ul>
          </section>
        ) : null}

        {(snap.content_preview?.length ?? 0) > 0 ? (
          <section className="rounded-card border border-line-subtle bg-surface p-5">
            <h2 className="flex items-center gap-1.5 text-[14px] font-semibold text-ink-primary">
              <FileText className="h-4 w-4 text-accent" />
              Included Content & AEO Drafts
            </h2>
            <ul className="mt-3 space-y-1.5 text-[12.5px]">
              {snap.content_preview!.map((c) => (
                <li
                  key={c.item_id}
                  className="flex items-center justify-between gap-2 rounded-control border border-line-subtle bg-canvas/60 px-3 py-2"
                >
                  <span className="truncate font-medium">{c.title}</span>
                  <span className="shrink-0 font-mono text-[10.5px] text-ink-muted">{c.status}</span>
                </li>
              ))}
            </ul>
          </section>
        ) : null}

        <section className="rounded-card border border-line-subtle bg-surface p-5">
          <h2 className="text-[14px] font-semibold text-ink-primary">Client Sign-Off</h2>
          {isDecided ? (
            <p className="mt-2 text-[12.5px] text-ink-secondary">
              Recorded decision: <strong>{pkt.status}</strong> by <code>{pkt.client_decision_by}</code>
              {pkt.client_notes ? ` — "${pkt.client_notes}"` : ''}
            </p>
          ) : (
            <div className="mt-3 space-y-3">
              <input
                type="email"
                value={reviewerEmail}
                onChange={(e) => setReviewerEmail(e.target.value)}
                placeholder="Your work email (required for approval audit trail)"
                className="w-full rounded-control border border-line-subtle bg-canvas px-3 py-2 text-[12.5px] text-ink-primary"
              />
              <textarea
                rows={2}
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                placeholder="Optional sign-off notes or revision feedback..."
                className="w-full rounded-control border border-line-subtle bg-canvas px-3 py-2 text-[12.5px] text-ink-primary"
              />
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  disabled={!reviewerEmail.includes('@') || decideMutation.isPending}
                  onClick={() => decideMutation.mutate('APPROVE')}
                  className="inline-flex items-center gap-1.5 rounded-control bg-accent px-4 py-2 text-[12.5px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
                >
                  <CheckCircle2 className="h-4 w-4" />
                  Approve Monthly Deliverables
                </button>
                <button
                  type="button"
                  disabled={!reviewerEmail.includes('@') || decideMutation.isPending}
                  onClick={() => decideMutation.mutate('REQUEST_REVISION')}
                  className="inline-flex items-center gap-1.5 rounded-control border border-[var(--sev-critical)]/40 px-4 py-2 text-[12.5px] font-medium text-[var(--sev-critical)] hover:bg-[var(--sev-critical-bg)] disabled:opacity-50"
                >
                  <XCircle className="h-4 w-4" />
                  Request Revision
                </button>
              </div>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
