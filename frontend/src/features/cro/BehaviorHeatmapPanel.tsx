import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ExternalLink, RefreshCw } from 'lucide-react';
import { api } from '@/api/client';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';

/* Shape of GET /analyses/{id}/behavior (backend: app/api/routes/audits/behavior.py) */
interface PostHogView {
  total_clicks?: number;
  clicks?: unknown[];
  rage_clicks?: Array<{ n: number }>;
  scroll?: Array<{ depth_px: number; visitors: number }>;
}
interface PostHogPage {
  url: string;
  devices?: Record<string, PostHogView>;
}
interface ProviderState {
  state: string;
  error?: string;
  note?: string;
  window?: string;
  window_days?: number;
  fetched_at?: string;
  pages?: Record<string, PostHogPage>;
  audited_pages?: Record<string, Record<string, Record<string, number>>>;
}
interface BehaviorPayload {
  status: string;
  collected_at?: string;
  providers?: { posthog?: ProviderState; clarity?: ProviderState };
  heatmaps?: Array<{ url: string; device: string; total_clicks?: number; heatmap_url: string }>;
}
interface BehaviorResponse {
  connected: { posthog: boolean; clarity: boolean };
  behavior: BehaviorPayload | null;
}

const STATE_TEXT: Record<string, string> = {
  MEASURED: 'Data received',
  CONNECTED_NO_DATA: 'Connected, no data for these pages',
  RATE_LIMITED: 'Daily limit reached',
  ERROR: 'Error',
  NOT_CONNECTED: 'Not connected',
};

const pathOf = (u: string) => {
  try {
    return new URL(u).pathname || '/';
  } catch {
    return u;
  }
};

function ProviderRow({
  name,
  connected,
  state,
  detail,
}: {
  name: string;
  connected: boolean;
  state?: ProviderState;
  detail: string;
}) {
  const s = state?.state ?? (connected ? 'CONNECTED_NO_DATA' : 'NOT_CONNECTED');
  const tone =
    s === 'MEASURED' ? 'text-status-ok' : s === 'NOT_CONNECTED' ? 'text-ink-muted' : s === 'ERROR' ? 'text-[var(--sev-critical)]' : 'text-[var(--sev-medium)]';
  return (
    <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line-subtle py-3 last:border-b-0">
      <div className="min-w-0">
        <div className="text-[13px] font-semibold text-ink-primary">{name}</div>
        <div className="text-[12px] text-ink-secondary">{detail}</div>
        {state?.error || state?.note ? (
          <div className="mt-1 text-[12px] text-ink-muted">{state.error ?? state.note}</div>
        ) : null}
      </div>
      <span className={`text-[12px] font-medium ${tone}`}>{STATE_TEXT[s] ?? s}</span>
    </div>
  );
}

function ScrollReach({ scroll }: { scroll: Array<{ depth_px: number; visitors: number }> }) {
  const top = Math.max(0, ...scroll.map((b) => b.visitors));
  if (!top) return null;
  const marks = [900, 1800, 2700, 3600];
  const rows = marks
    .map((m) => {
      const reached = scroll.filter((b) => b.depth_px >= m).map((b) => b.visitors);
      return reached.length ? { m, pct: Math.round((100 * Math.max(...reached)) / top) } : null;
    })
    .filter(Boolean) as Array<{ m: number; pct: number }>;
  if (!rows.length) return null;
  return (
    <div className="mt-3 space-y-1.5">
      <div className="text-[12px] font-medium text-ink-primary">How far visitors scrolled ({top.toLocaleString()} visitors)</div>
      {rows.map((r) => (
        <div key={r.m} className="flex items-center gap-2 text-[12px]">
          <span className="w-40 text-ink-secondary">Past screen {r.m / 900} ({r.m.toLocaleString()} px)</span>
          <span className="h-2 flex-1 rounded bg-elevated">
            <span className="block h-2 rounded bg-accent" style={{ width: `${r.pct}%` }} />
          </span>
          <span className="w-10 text-right tabular-nums text-ink-primary">{r.pct}%</span>
        </div>
      ))}
    </div>
  );
}

const CLARITY_COLS: Array<[string, string]> = [
  ['sessions', 'Sessions'],
  ['avg_scroll_depth_pct', 'Avg scroll'],
  ['dead_click_sessions_pct', 'Dead clicks'],
  ['rage_click_sessions_pct', 'Rage clicks'],
  ['quickback_sessions_pct', 'Quick-backs'],
  ['script_error_sessions_pct', 'Script errors'],
];
const DEVICE_LABEL: Record<string, string> = { pc: 'Desktop', mobile: 'Mobile', tablet: 'Tablet', all: 'All' };

export function BehaviorHeatmapPanel({
  auditId,
  onNavigate,
}: {
  auditId?: string | null;
  onNavigate: (path: string) => void;
}) {
  const qc = useQueryClient();
  const [openUrl, setOpenUrl] = useState<string | null>(null);
  const key = ['cro', 'behavior', auditId];
  const query = useQuery({
    queryKey: key,
    queryFn: () => api.get<BehaviorResponse>(`/analyses/${auditId}/behavior`),
    enabled: Boolean(auditId),
    retry: false,
  });
  const refresh = useMutation({
    mutationFn: () => api.post<BehaviorResponse>(`/analyses/${auditId}/behavior/refresh`, {}),
    onSuccess: (data) => qc.setQueryData(key, data),
  });

  if (!auditId) return null;
  if (query.isLoading) return <LoadingSkeleton rows={3} />;
  if (query.error) return <ErrorState error={query.error} onRetry={() => void query.refetch()} />;

  const data = query.data;
  const connected = data?.connected ?? { posthog: false, clarity: false };
  const b = data?.behavior;
  const ph = b?.providers?.posthog;
  const cl = b?.providers?.clarity;
  const anyConnected = connected.posthog || connected.clarity;
  const phPages = Object.values(ph?.pages ?? {});
  const clPages = Object.entries(cl?.audited_pages ?? {});

  return (
    <section className="space-y-4 rounded-card border border-line-subtle bg-surface p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-[15px] font-semibold text-ink-primary">Visitor behaviour & heatmaps</h3>
          <p className="mt-0.5 max-w-2xl text-[12px] text-ink-secondary">
            Real clicks and scrolling from this site&apos;s own analytics. A crawler cannot see visitors, so nothing here is
            estimated.
          </p>
        </div>
        <div className="flex gap-2">
          {anyConnected ? (
            <button
              type="button"
              onClick={() => refresh.mutate()}
              disabled={refresh.isPending}
              className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle bg-elevated px-3 py-1.5 text-[12px] font-medium text-ink-primary hover:border-accent disabled:opacity-60"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${refresh.isPending ? 'animate-spin' : ''}`} />
              {refresh.isPending ? 'Fetching…' : b ? 'Refresh visitor data' : 'Fetch visitor data'}
            </button>
          ) : null}
          <button
            type="button"
            onClick={() => onNavigate('/integrations')}
            className="rounded-control bg-accent px-3 py-1.5 text-[12px] font-medium text-white hover:bg-accent-hover"
          >
            {anyConnected ? 'Manage connections' : 'Connect PostHog or Clarity'}
          </button>
        </div>
      </div>
      {refresh.error ? <ErrorState error={refresh.error} /> : null}

      <div className="rounded-control border border-line-subtle px-4">
        <ProviderRow
          name="PostHog"
          connected={connected.posthog}
          state={ph}
          detail="Click and rage-click heatmaps on this audit's page captures, plus scroll reach (last 30 days)."
        />
        <ProviderRow
          name="Microsoft Clarity"
          connected={connected.clarity}
          state={cl}
          detail="Per-page scroll depth, dead, rage and error clicks, quick-backs (last 3 days). Clarity's API has no click positions, so its visual heatmaps stay in Clarity."
        />
      </div>

      {!anyConnected ? (
        <div className="grid grid-cols-1 gap-3 text-[12px] text-ink-secondary md:grid-cols-2">
          <div className="rounded-control bg-elevated p-3">
            <div className="mb-1 font-semibold text-ink-primary">Connect PostHog</div>
            <ol className="list-decimal space-y-1 pl-4">
              <li>posthog-js must run on the website (heatmaps are captured by default).</li>
              <li>In PostHog: Settings → Personal API keys → create a key with read access to the project.</li>
              <li>In Dristik Integrations: choose PostHog, paste the key and the project ID.</li>
            </ol>
          </div>
          <div className="rounded-control bg-elevated p-3">
            <div className="mb-1 font-semibold text-ink-primary">Connect Microsoft Clarity</div>
            <ol className="list-decimal space-y-1 pl-4">
              <li>The Clarity tracking code must run on the website.</li>
              <li>A Clarity project admin: Settings → Data Export → Generate new API token.</li>
              <li>In Dristik Integrations: choose Microsoft Clarity and paste the token.</li>
            </ol>
          </div>
          <p className="text-ink-muted md:col-span-2">
            Data exists only from the day the tracking code was installed; nothing is backfilled.
          </p>
        </div>
      ) : !b ? (
        <p className="text-[12px] text-ink-secondary">
          Connected. This audit ran before the connection, so fetch the visitor data now to add it to the CRO report.
        </p>
      ) : null}

      {phPages.length ? (
        <div className="space-y-4">
          {phPages.map((page) => {
            const desk = page.devices?.desktop;
            const mob = page.devices?.mobile;
            const link = b?.heatmaps?.find((h) => h.url === page.url);
            const rage = [...(desk?.rage_clicks ?? []), ...(mob?.rage_clicks ?? [])].reduce((n, p) => n + (p.n || 0), 0);
            const isOpen = openUrl === page.url || phPages.length === 1;
            return (
              <article key={page.url} className="rounded-control border border-line-subtle p-4">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <div className="font-mono text-[12px] font-semibold text-ink-primary">{pathOf(page.url)}</div>
                  <div className="text-[12px] text-ink-secondary">
                    {[
                      desk?.total_clicks ? `${desk.total_clicks.toLocaleString()} desktop clicks` : null,
                      mob?.total_clicks ? `${mob.total_clicks.toLocaleString()} mobile clicks` : null,
                      rage ? `${rage.toLocaleString()} rage clicks` : null,
                    ]
                      .filter(Boolean)
                      .join(' · ')}
                  </div>
                </div>
                {link ? (
                  isOpen ? (
                    <figure className="mt-3">
                      <img
                        src={link.heatmap_url}
                        alt={`Desktop click heatmap for ${pathOf(page.url)}`}
                        loading="lazy"
                        className="mx-auto block max-h-[720px] w-auto max-w-full rounded border border-line-subtle"
                      />
                      <figcaption className="mt-1.5 flex flex-wrap justify-between gap-2 text-[11px] text-ink-muted">
                        <span>
                          Desktop clicks (screens 1024 px and wider) drawn on this audit&apos;s capture. Red = most clicked.
                        </span>
                        <a href={link.heatmap_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-accent">
                          <ExternalLink className="h-3 w-3" /> Full size
                        </a>
                      </figcaption>
                    </figure>
                  ) : (
                    <button type="button" onClick={() => setOpenUrl(page.url)} className="mt-2 text-[12px] font-medium text-accent">
                      Show heatmap
                    </button>
                  )
                ) : (
                  <p className="mt-2 text-[12px] text-ink-muted">
                    Only mobile clicks were recorded; heatmaps are drawn on the desktop capture, so none is shown.
                  </p>
                )}
                {desk?.scroll?.length || mob?.scroll?.length ? <ScrollReach scroll={desk?.scroll ?? mob?.scroll ?? []} /> : null}
              </article>
            );
          })}
        </div>
      ) : null}

      {clPages.length ? (
        <div className="overflow-x-auto">
          <div className="mb-1.5 text-[12px] font-medium text-ink-primary">
            Microsoft Clarity · last {cl?.window_days ?? 3} days · share of sessions with each behaviour
          </div>
          <table className="w-full min-w-[640px] border-collapse text-[12px]">
            <thead>
              <tr className="border-b border-line-subtle text-left text-ink-muted">
                <th className="py-1.5 pr-3 font-medium">Page</th>
                <th className="py-1.5 pr-3 font-medium">Device</th>
                {CLARITY_COLS.map(([, label]) => (
                  <th key={label} className="py-1.5 pr-3 text-right font-medium">
                    {label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-line-subtle">
              {clPages.flatMap(([url, devices]) =>
                Object.entries(devices).map(([dev, m]) => (
                  <tr key={`${url}-${dev}`}>
                    <td className="py-1.5 pr-3 font-mono text-ink-primary">{pathOf(url)}</td>
                    <td className="py-1.5 pr-3 text-ink-secondary">{DEVICE_LABEL[dev] ?? dev}</td>
                    {CLARITY_COLS.map(([k]) => {
                      const v = m[k];
                      const txt = typeof v !== 'number' ? '—' : k === 'sessions' ? Math.round(v).toLocaleString() : `${v.toFixed(1)}%`;
                      return (
                        <td key={k} className="py-1.5 pr-3 text-right tabular-nums text-ink-primary">
                          {txt}
                        </td>
                      );
                    })}
                  </tr>
                )),
              )}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}
