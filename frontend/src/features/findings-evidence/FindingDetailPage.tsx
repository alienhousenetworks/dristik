import { useQuery } from '@tanstack/react-query';
import { ArrowLeft } from 'lucide-react';
import { useParams } from 'react-router-dom';
import { Link } from '@/lib/projectRouting';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import {
  FindingDetailContent,
  type ForensicFinding,
} from '@/components/drawers/FindingDetailContent';
import { EvidenceDrilldown, type EvidenceView } from '@/components/drawers/EvidenceDrilldown';
import { FindingWorkPanel } from '@/components/drawers/FindingWorkPanel';

interface FindingDetailEnvelope {
  audit_id?: string;
  finding?: ForensicFinding;
  evidence_view?: EvidenceView | null;
  developer_ticket?: {
    ticket_id?: string;
    title?: string;
    sections?: Record<string, unknown>;
    [key: string]: unknown;
  };
}

export function FindingDetailPage() {
  const { id } = useParams<{ id: string }>();

  const query = useQuery({
    queryKey: ['findings', 'detail', id],
    queryFn: () => api.get<FindingDetailEnvelope | ForensicFinding>(`/findings/${id}`),
    enabled: Boolean(id),
  });

  if (query.isLoading) return <LoadingSkeleton rows={8} />;
  if (query.error) return <ErrorState error={query.error} onRetry={() => void query.refetch()} />;

  const raw = query.data;
  const envelope = raw && 'finding' in raw && raw.finding ? (raw as FindingDetailEnvelope) : null;
  const finding: ForensicFinding | null = envelope?.finding ?? (raw as ForensicFinding | null) ?? null;
  const ticket = envelope?.developer_ticket ?? null;
  const ticketSections = ticket?.sections ? Object.entries(ticket.sections) : [];

  return (
    <div className="mx-auto max-w-4xl space-y-5">
      <div className="flex items-center justify-between gap-2">
        <Link
          to={envelope?.audit_id ? `/findings?audit=${envelope.audit_id}` : '/findings'}
          className="inline-flex items-center gap-1 text-[12px] font-medium text-ink-secondary hover:text-accent"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to Findings Explorer
        </Link>
        {envelope?.audit_id ? (
          <span className="font-mono text-[11px] text-ink-muted">Audit: {envelope.audit_id}</span>
        ) : null}
      </div>

      <PageHeader
        title={finding?.title || 'Finding Forensic Record'}
        description="What was found and why, why it matters, the exact evidence and capture, how to fix it, and the full forensic record."
      />

      {envelope?.evidence_view ? <EvidenceDrilldown view={envelope.evidence_view} /> : null}

      {finding ? <FindingWorkPanel key={finding.finding_id ?? finding.id} finding={finding} auditId={envelope?.audit_id} /> : null}

      {finding ? <FindingDetailContent finding={finding} /> : null}

      {ticketSections.length > 0 ? (
        <section className="space-y-3 rounded-card border border-line-subtle bg-surface p-5">
          <h2 className="text-[15px] font-semibold text-ink-primary">Developer Ticket Specification</h2>
          <div className="grid grid-cols-1 gap-3">
            {ticketSections.map(([sectionKey, val]) => (
              <div key={sectionKey} className="rounded-control border border-line-subtle bg-elevated p-3">
                <div className="font-mono text-[11px] font-semibold uppercase text-ink-muted">
                  {sectionKey.replace(/_/g, ' ')}
                </div>
                <div className="mt-1 whitespace-pre-wrap text-[12px] text-ink-secondary">
                  {val === null || val === undefined
                    ? '—'
                    : Array.isArray(val)
                      ? val.map((item) => (typeof item === 'string' ? `• ${item}` : JSON.stringify(item))).join('\n')
                      : typeof val === 'object'
                        ? JSON.stringify(val, null, 2)
                        : String(val)}
                </div>
              </div>
            ))}
          </div>
        </section>
      ) : null}
    </div>
  );
}
