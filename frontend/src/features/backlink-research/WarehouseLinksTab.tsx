import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Database } from 'lucide-react';
import { api } from '@/api/client';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { FormattedData } from '@/components/data/DataView';

export function WarehouseLinksTab({
  projectId,
  domain,
  defaultCompetitors,
}: {
  projectId: string;
  domain: string;
  defaultCompetitors: string[];
}) {
  const [competitors, setCompetitors] = useState(defaultCompetitors.join(', '));

  const linksQ = useQuery({
    queryKey: ['warehouse', 'links', projectId, domain],
    queryFn: () =>
      api.get<Record<string, unknown>>(`/projects/${projectId}/warehouse/links`, {
        ...(domain ? { domain } : {}),
      }),
  });

  const intersectQ = useQuery({
    queryKey: ['warehouse', 'link-intersect', projectId, competitors],
    queryFn: () =>
      api.get<Record<string, unknown>>(`/projects/${projectId}/warehouse/link-intersect`, {
        ...(competitors.trim() ? { competitors: competitors.trim() } : {}),
      }),
    enabled: Boolean(competitors.trim()),
    retry: false,
  });

  return (
    <div className="space-y-4">
      <section className="space-y-2 rounded-card border border-line-subtle bg-surface p-4">
        <h3 className="flex items-center gap-1.5 text-[13px] font-semibold text-ink-primary">
          <Database className="h-4 w-4 text-accent" />
          Stored Link Profile
        </h3>
        <p className="text-[12px] text-ink-secondary">
          Links already collected in the Dristik warehouse for this domain — zero provider credits used.
        </p>
        {linksQ.isLoading ? <LoadingSkeleton rows={3} /> : null}
        {linksQ.error ? <ErrorState error={linksQ.error} /> : null}
        {linksQ.data ? <FormattedData data={linksQ.data} className="max-h-72 overflow-auto" /> : null}
      </section>

      <section className="space-y-2.5 rounded-card border border-line-subtle bg-surface p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-[13px] font-semibold text-ink-primary">Warehouse Link Intersect</h3>
            <p className="text-[12px] text-ink-secondary">
              Domains already observed linking to your competitors but not to you.
            </p>
          </div>
          <input
            value={competitors}
            onChange={(e) => setCompetitors(e.target.value)}
            placeholder="a.com, b.com"
            aria-label="Competitor domains"
            className="w-64 rounded-control border border-line-subtle bg-elevated px-2.5 py-1 text-[12px] text-ink-primary"
          />
        </div>
        {!competitors.trim() ? (
          <p className="text-[12px] text-ink-muted">Add one or more competitor domains above to check stored link overlap.</p>
        ) : intersectQ.isLoading ? (
          <LoadingSkeleton rows={3} />
        ) : intersectQ.error ? (
          <ErrorState error={intersectQ.error} />
        ) : intersectQ.data ? (
          <FormattedData data={intersectQ.data} className="max-h-72 overflow-auto" />
        ) : null}
      </section>
    </div>
  );
}
