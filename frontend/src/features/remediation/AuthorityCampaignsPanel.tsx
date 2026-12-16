import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CheckCircle2, Download, Globe2, Mail, ListPlus } from 'lucide-react';
import { api, API_BASE } from '@/api/client';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { AddAuthorityTarget } from './SmallActions';

interface AuthorityTarget {
  campaign_id: string;
  campaign_type: string;
  target_domain: string;
  target_url?: string | null;
  target_query?: string | null;
  status: string;
  pitch_subject?: string | null;
  pitch_body?: string | null;
  proof_url?: string | null;
}

export function AuthorityCampaignsPanel({ auditId }: { auditId: string | null }) {
  const queryClient = useQueryClient();
  const [brandName, setBrandName] = useState('');
  const [canonicalUrl, setCanonicalUrl] = useState('https://');
  const [proofUrlByTarget, setProofUrlByTarget] = useState<Record<string, string>>({});
  const [banner, setBanner] = useState<string | null>(null);

  const listQuery = useQuery({
    queryKey: ['authority-growth', auditId],
    queryFn: () => api.get<{ summary: Record<string, number>; targets: AuthorityTarget[] }>(`/authority-growth/${auditId}`),
    enabled: Boolean(auditId),
  });

  const invalidate = () => void queryClient.invalidateQueries({ queryKey: ['authority-growth', auditId] });

  const seedMutation = useMutation({
    mutationFn: () => api.post(`/authority-growth/${auditId}/seed`, {}),
    onSuccess: () => {
      setBanner('Seeded off-page authority & AI citation gap targets from audited findings.');
      invalidate();
    },
  });

  const pitchMutation = useMutation({
    mutationFn: (campaignId: string) =>
      api.post(`/authority-growth/targets/${campaignId}/pitch`, {
        brand_name: brandName.trim() || 'Our Brand',
        canonical_url: canonicalUrl.trim() || 'https://example.com',
      }),
    onSuccess: () => {
      setBanner('Outreach brief & pitch generated.');
      invalidate();
    },
  });

  const statusMutation = useMutation({
    mutationFn: ({ campaignId, status, proofUrl }: { campaignId: string; status: string; proofUrl?: string }) =>
      api.post(`/authority-growth/targets/${campaignId}/status`, {
        status,
        proof_url: proofUrl || undefined,
      }),
    onSuccess: () => {
      setBanner('Campaign target status updated.');
      invalidate();
    },
  });

  if (!auditId) {
    return (
      <EmptyState
        title="Select an audit for Off-Page Authority & AI Citations"
        description="Turn AI citation-source gaps, unlinked brand mentions, and directory gaps into tracked outreach campaigns."
      />
    );
  }
  if (listQuery.isLoading) return <LoadingSkeleton rows={4} />;
  if (listQuery.error) return <ErrorState error={listQuery.error} onRetry={() => void listQuery.refetch()} />;

  const targets = listQuery.data?.targets ?? [];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-line-subtle bg-surface px-4 py-3">
        <div>
          <h2 className="text-[14px] font-semibold text-ink-primary">
            Off-Page Authority, Digital PR & AI Citation Campaigns
          </h2>
          <p className="text-[11.5px] text-ink-muted">
            Prospect → Pitch Ready → Outreach Sent → Link/Citation Earned → Proof-Verified.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={seedMutation.isPending}
            onClick={() => seedMutation.mutate()}
            className="inline-flex items-center gap-1.5 rounded-control bg-accent px-3 py-1.5 text-[12px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
          >
            <ListPlus className="h-3.5 w-3.5" />
            {seedMutation.isPending ? 'Seeding…' : 'Seed targets from audit'}
          </button>
          <a
            href={`${API_BASE}/authority-growth/${auditId}/export.csv`}
            className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle bg-canvas px-3 py-1.5 text-[12px] text-ink-primary hover:bg-elevated"
          >
            <Download className="h-3.5 w-3.5" />
            Export CSV
          </a>
        </div>
      </div>

      <AddAuthorityTarget auditId={auditId} onDone={invalidate} />

      <div className="grid grid-cols-1 gap-2 rounded-card border border-line-subtle bg-surface p-3 sm:grid-cols-2">
        <input
          type="text"
          value={brandName}
          onChange={(e) => setBrandName(e.target.value)}
          placeholder="Brand name for outreach pitches"
          className="rounded-control border border-line-subtle bg-canvas px-3 py-1.5 text-[12px] text-ink-primary"
        />
        <input
          type="url"
          value={canonicalUrl}
          onChange={(e) => setCanonicalUrl(e.target.value)}
          placeholder="Canonical target URL (https://...)"
          className="rounded-control border border-line-subtle bg-canvas px-3 py-1.5 text-[12px] text-ink-primary"
        />
      </div>

      {banner ? (
        <div className="rounded-control border border-[var(--status-ok)]/30 bg-[var(--status-ok)]/10 px-3 py-2 text-[12px] text-ink-primary">
          {banner}
        </div>
      ) : null}
      {statusMutation.error ? <ErrorState error={statusMutation.error} /> : null}

      {targets.length === 0 ? (
        <EmptyState
          title="No authority outreach targets yet"
          description="Seed targets from your audit findings to track AI citation sources, unlinked mentions, and GBP/directory consistency."
        />
      ) : (
        <div className="space-y-2.5">
          {targets.map((t) => (
            <div key={t.campaign_id} className="rounded-card border border-line-subtle bg-surface p-4">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <div className="flex items-center gap-2">
                    <Globe2 className="h-3.5 w-3.5 text-accent" />
                    <span className="text-[13px] font-semibold text-ink-primary">{t.target_domain}</span>
                    <span className="rounded bg-elevated px-1.5 py-0.5 font-mono text-[10px] uppercase text-ink-secondary">
                      {t.campaign_type.replace(/_/g, ' ')}
                    </span>
                    <span className="rounded border border-line-subtle bg-canvas px-1.5 py-0.5 font-mono text-[10px] text-accent">
                      {t.status}
                    </span>
                  </div>
                  {t.target_query ? (
                    <p className="mt-1 text-[11.5px] text-ink-secondary">{t.target_query}</p>
                  ) : null}
                </div>

                <div className="flex flex-wrap items-center gap-1.5">
                  <button
                    type="button"
                    disabled={pitchMutation.isPending}
                    onClick={() => pitchMutation.mutate(t.campaign_id)}
                    className="inline-flex items-center gap-1 rounded-control border border-line-subtle bg-canvas px-2.5 py-1 text-[11.5px] text-ink-primary hover:bg-elevated"
                  >
                    <Mail className="h-3 w-3 text-accent" />
                    Generate Pitch
                  </button>
                  <button
                    type="button"
                    disabled={statusMutation.isPending}
                    onClick={() => statusMutation.mutate({ campaignId: t.campaign_id, status: 'OUTREACH_SENT' })}
                    className="rounded-control border border-line-subtle bg-canvas px-2.5 py-1 text-[11.5px] text-ink-primary hover:bg-elevated"
                  >
                    Mark Sent
                  </button>
                  <input
                    type="url"
                    value={proofUrlByTarget[t.campaign_id] ?? t.proof_url ?? ''}
                    onChange={(e) =>
                      setProofUrlByTarget((prev) => ({ ...prev, [t.campaign_id]: e.target.value }))
                    }
                    placeholder="Live proof URL..."
                    className="w-44 rounded-control border border-line-subtle bg-canvas px-2 py-1 text-[11px] text-ink-primary"
                  />
                  <button
                    type="button"
                    disabled={statusMutation.isPending}
                    onClick={() =>
                      statusMutation.mutate({
                        campaignId: t.campaign_id,
                        status: 'VERIFIED',
                        proofUrl: proofUrlByTarget[t.campaign_id] ?? t.proof_url ?? '',
                      })
                    }
                    className="inline-flex items-center gap-1 rounded-control bg-accent px-2.5 py-1 text-[11.5px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
                  >
                    <CheckCircle2 className="h-3 w-3" />
                    Verify
                  </button>
                </div>
              </div>

              {t.pitch_body ? (
                <pre className="mt-2.5 whitespace-pre-wrap rounded-control border border-line-subtle bg-canvas p-2.5 font-mono text-[11px] text-ink-secondary">
                  Subject: {t.pitch_subject}
                  {'\n\n'}
                  {t.pitch_body}
                </pre>
              ) : null}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
