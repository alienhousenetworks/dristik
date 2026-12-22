import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Database, Search } from 'lucide-react';
import { api } from '@/api/client';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { FormattedData } from '@/components/data/DataView';

export function WarehouseTab({ projectId, country }: { projectId: string; country: string | null }) {
  const [keywordsText, setKeywordsText] = useState('');
  const [adsKeyword, setAdsKeyword] = useState('');

  const statsQ = useQuery({
    queryKey: ['warehouse', 'stats', projectId],
    queryFn: () => api.get<Record<string, unknown>>(`/projects/${projectId}/warehouse/stats`),
  });

  const lookupMut = useMutation({
    mutationFn: () =>
      api.post<Record<string, unknown>>(`/projects/${projectId}/warehouse/keywords/lookup`, {
        keywords: keywordsText
          .split(/[\n,]/)
          .map((k) => k.trim())
          .filter(Boolean),
        ...(country ? { country } : {}),
      }),
  });

  const adsQ = useQuery({
    queryKey: ['warehouse', 'ads', projectId, adsKeyword],
    queryFn: () =>
      api.get<Record<string, unknown>>(`/projects/${projectId}/warehouse/ads`, {
        ...(adsKeyword.trim() ? { keyword: adsKeyword.trim() } : {}),
      }),
  });

  const hasKeywords = keywordsText.trim().length > 0;

  return (
    <div className="space-y-4">
      <section className="space-y-2 rounded-card border border-line-subtle bg-surface p-4">
        <h3 className="flex items-center gap-1.5 text-[13px] font-semibold text-ink-primary">
          <Database className="h-4 w-4 text-accent" />
          Organization Research Warehouse
        </h3>
        <p className="text-[12px] text-ink-secondary">
          Previously collected keyword, ranking, link, and ad observations stored in Dristik — zero provider credits used.
        </p>
        {statsQ.isLoading ? <LoadingSkeleton rows={2} /> : null}
        {statsQ.error ? <ErrorState error={statsQ.error} /> : null}
        {statsQ.data ? <FormattedData data={statsQ.data} className="max-h-56 overflow-auto" /> : null}
      </section>

      <section className="space-y-2.5 rounded-card border border-line-subtle bg-surface p-4">
        <h3 className="text-[13px] font-semibold text-ink-primary">Batch Keyword Lookup</h3>
        <textarea
          rows={3}
          value={keywordsText}
          onChange={(e) => setKeywordsText(e.target.value)}
          placeholder="Enter keywords separated by commas or newlines"
          aria-label="Keywords to look up"
          className="w-full rounded-control border border-line-subtle bg-elevated px-3 py-2 text-[12px] text-ink-primary"
        />
        <button
          type="button"
          disabled={!hasKeywords || lookupMut.isPending}
          onClick={() => lookupMut.mutate()}
          className="inline-flex items-center gap-1.5 rounded-control bg-accent px-3 py-1.5 text-[12px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
        >
          <Search className="h-3.5 w-3.5" />
          {lookupMut.isPending ? 'Looking up…' : 'Lookup in Warehouse'}
        </button>
        {lookupMut.error ? <ErrorState error={lookupMut.error} /> : null}
        {lookupMut.data ? <FormattedData data={lookupMut.data} className="max-h-72 overflow-auto" /> : null}
      </section>

      <section className="space-y-2.5 rounded-card border border-line-subtle bg-surface p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-[13px] font-semibold text-ink-primary">Paid Ad Observations</h3>
          <input
            value={adsKeyword}
            onChange={(e) => setAdsKeyword(e.target.value)}
            placeholder="Filter by keyword"
            aria-label="Filter ads by keyword"
            className="rounded-control border border-line-subtle bg-elevated px-2.5 py-1 text-[12px] text-ink-primary"
          />
        </div>
        {adsQ.isLoading ? <LoadingSkeleton rows={3} /> : null}
        {adsQ.error ? <ErrorState error={adsQ.error} /> : null}
        {adsQ.data ? <FormattedData data={adsQ.data} className="max-h-72 overflow-auto" /> : null}
      </section>
    </div>
  );
}
