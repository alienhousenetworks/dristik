import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { MapPin, Grid3X3, Building2, Play } from 'lucide-react';
import { api } from '@/api/client';
import { useProjectStore } from '@/stores/projectStore';
import { MeasurementBadge } from '@/components/measurement/MetricCard';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import type { MeasurementStatus } from '@/components/measurement/types';

/** One point of a geo-grid (app/research/local_geogrid.py). */
interface GeoGridCell {
  row: number;
  col: number;
  lat: number;
  lng: number;
  status: string;
  reason?: string | null;
  rank: number | null;
  in_local_pack?: boolean;
  top_competitors: unknown[];
}

interface GeoGrid {
  grid_id?: string;
  keyword: string;
  business_name: string;
  center_lat?: number;
  center_lng?: number;
  grid_size: number;
  radius_km: number;
  status: string;
  reason?: string | null;
  solv_pct: number | null;
  avg_rank: number | null;
  observed_at?: string;
  cells: GeoGridCell[];
}

/** Response of GET /projects/{id}/local/overview (app/workspace/local_hub.py). */
interface LocalOverview {
  project_id: string;
  domain: string;
  gbp: { status: string; reason: string | null; observed_at: string | null; metrics: Record<string, unknown> };
  listings: { status: string; reason: string | null; count: number; items: unknown[] };
  geogrids: GeoGrid[];
}

export function LocalWorkspacePage() {
  const activeProjectId = useProjectStore((s) => s.activeProjectId);
  const qc = useQueryClient();
  const [keyword, setKeyword] = useState('');
  const [businessName, setBusinessName] = useState('');
  const [lat, setLat] = useState('28.6139');
  const [lng, setLng] = useState('77.2090');
  const [gridSize, setGridSize] = useState(3);
  const radiusKm = 5;

  const localQ = useQuery({
    queryKey: ['local-overview', activeProjectId],
    enabled: Boolean(activeProjectId),
    queryFn: () => api.get<LocalOverview>(`/projects/${activeProjectId}/local/overview`),
  });

  const gridMut = useMutation({
    mutationFn: () =>
      api.post<GeoGrid>(`/projects/${activeProjectId}/local/geogrid`, {
        keyword: keyword.trim(),
        business_name: businessName.trim(),
        center_lat: Number(lat),
        center_lng: Number(lng),
        grid_size: gridSize,
        radius_km: radiusKm,
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['local-overview', activeProjectId] }),
  });

  if (!activeProjectId) {
    return <div className="p-6 text-sm text-ink-secondary">Select a project to manage Local SEO &amp; Geo-Grid rankings.</div>;
  }

  if (localQ.isLoading) {
    return <div className="p-6"><LoadingSkeleton rows={6} /></div>;
  }

  if (localQ.error) {
    return <div className="p-6"><ErrorState error={localQ.error} onRetry={() => void localQ.refetch()} /></div>;
  }

  const latestGrid = gridMut.data || localQ.data?.geogrids?.[0];
  const listingItems = (localQ.data?.listings?.items ?? []) as Record<string, unknown>[];

  return (
    <div className="space-y-6 p-6">
      <div>
        <h1 className="text-xl font-semibold text-ink-primary flex items-center gap-2">
          <MapPin className="h-5 w-5 text-accent" /> Local Search Intelligence &amp; Geo-Grid
        </h1>
        <p className="text-xs text-ink-secondary mt-1">
          Reuses your existing Google Business Profile &amp; Business Listings connectors alongside 3×3 / 5×5 / 7×7 coordinate Map Rank tracking.
        </p>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="rounded-xl border border-line-subtle bg-surface p-4 space-y-2">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-medium text-ink-primary flex items-center gap-1.5">
              <Building2 className="h-4 w-4 text-accent" /> Google Business Profile
            </h2>
            <MeasurementBadge status={(localQ.data?.gbp?.status || 'NOT_CONNECTED') as MeasurementStatus} />
          </div>
          {localQ.data?.gbp?.reason && <div className="text-xs text-ink-secondary">{localQ.data.gbp.reason}</div>}
          {localQ.data?.gbp?.metrics && Object.keys(localQ.data.gbp.metrics).length > 0 && (
            <div className="grid grid-cols-2 gap-2 pt-2 text-xs">
              {Object.entries(localQ.data.gbp.metrics).map(([k, v]) => (
                <div key={k} className="rounded-lg bg-elevated p-2">
                  <div className="text-ink-secondary">{k.replace(/_/g, ' ')}</div>
                  <div className="font-semibold text-ink-primary">{String(v)}</div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="rounded-xl border border-line-subtle bg-surface p-4 space-y-2">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-medium text-ink-primary">NAP &amp; Directory Listings</h2>
            <MeasurementBadge status={(localQ.data?.listings?.status || 'NOT_CONNECTED') as MeasurementStatus} />
          </div>
          <div className="text-xs text-ink-secondary">
            {localQ.data?.listings?.reason || `${localQ.data?.listings?.count ?? 0} directory listing record(s) collected.`}
          </div>
          {listingItems.length > 0 && (
            <div className="overflow-x-auto pt-1">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-line-subtle text-ink-secondary">
                  <tr>
                    <th className="py-1 pr-2 font-medium">Name / Source</th>
                    <th className="py-1 pr-2 font-medium">Address</th>
                    <th className="py-1 font-medium">Phone / Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line-subtle">
                  {listingItems.slice(0, 20).map((item, idx) => (
                    <tr key={String(item.id ?? item.url ?? item.name ?? idx)}>
                      <td className="py-1 pr-2 font-medium text-ink-primary">
                        {String(item.title ?? item.name ?? item.directory ?? item.source ?? '—')}
                      </td>
                      <td className="py-1 pr-2 text-ink-secondary">
                        {String(item.address ?? item.location ?? '—')}
                      </td>
                      <td className="py-1 text-ink-secondary">
                        {String(item.phone ?? item.status ?? '—')}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>

      <div className="rounded-xl border border-line-subtle bg-surface p-4 space-y-4">
        <h2 className="text-sm font-medium text-ink-primary flex items-center gap-1.5">
          <Grid3X3 className="h-4 w-4 text-accent" /> Map Rank Tracker (Geo-Grid)
        </h2>
        <form
          className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            gridMut.mutate();
          }}
        >
          <input
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
            placeholder="Local keyword (e.g. dentist near me)"
            required
            className="rounded-lg border border-line-subtle bg-elevated px-2.5 py-1.5 text-xs text-ink-primary"
          />
          <input
            value={businessName}
            onChange={(e) => setBusinessName(e.target.value)}
            placeholder="Business name"
            required
            className="rounded-lg border border-line-subtle bg-elevated px-2.5 py-1.5 text-xs text-ink-primary"
          />
          <input
            value={lat}
            onChange={(e) => setLat(e.target.value)}
            placeholder="Lat"
            required
            className="rounded-lg border border-line-subtle bg-elevated px-2.5 py-1.5 text-xs text-ink-primary"
          />
          <input
            value={lng}
            onChange={(e) => setLng(e.target.value)}
            placeholder="Lng"
            required
            className="rounded-lg border border-line-subtle bg-elevated px-2.5 py-1.5 text-xs text-ink-primary"
          />
          <select
            value={gridSize}
            onChange={(e) => setGridSize(Number(e.target.value))}
            className="rounded-lg border border-line-subtle bg-elevated px-2.5 py-1.5 text-xs text-ink-primary"
          >
            <option value={3}>3 × 3 Grid</option>
            <option value={5}>5 × 5 Grid</option>
            <option value={7}>7 × 7 Grid</option>
          </select>
          <button
            type="submit"
            disabled={gridMut.isPending}
            className="rounded-lg bg-accent px-3 py-1.5 text-xs font-medium text-white flex items-center justify-center gap-1 disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" /> {gridMut.isPending ? 'Scanning…' : `Run (${radiusKm}km)`}
          </button>
        </form>

        {gridMut.error ? <ErrorState error={gridMut.error} /> : null}

        {latestGrid && (
          <div className="space-y-3 pt-2 border-t border-line-subtle">
            <div className="flex items-center gap-3 text-xs">
              <MeasurementBadge status={(latestGrid.status || 'NOT_MEASURED') as MeasurementStatus} />
              <span className="text-ink-secondary">
                {latestGrid.reason || `SoLV (Top-3): ${latestGrid.solv_pct ?? '—'}% · Avg Rank: ${latestGrid.avg_rank ?? '—'}`}
              </span>
            </div>
            {latestGrid.cells.length > 0 && (
              <div
                className="grid gap-1.5 max-w-md"
                style={{ gridTemplateColumns: `repeat(${latestGrid.grid_size || 3}, minmax(0, 1fr))` }}
              >
                {latestGrid.cells.map((c, idx) => (
                  <div
                    key={idx}
                    className={`rounded-lg p-2 text-center text-xs font-mono ${
                      c.rank && c.rank <= 3
                        ? 'bg-status-ok-bg text-status-ok'
                        : c.rank && c.rank <= 10
                        ? 'bg-status-degraded-bg text-status-degraded'
                        : 'bg-elevated text-ink-secondary'
                    }`}
                  >
                    {c.rank ? `#${c.rank}` : '—'}
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
