import { useEffect, useMemo, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { NavLink, useLocation, useNavigate } from 'react-router-dom';
import { KeyRound, LogIn, Search, Sparkles } from 'lucide-react';
import {
  integrationsApi,
  type ConnectionMode,
  type ProviderCategory,
  type ProviderEntry,
} from '@/api/integrations';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { ConnectDialog } from './ConnectDialog';
import { StatusBadge } from './StatusBadge';

type Tab = 'catalog' | 'connected' | 'providers' | 'usage' | 'mcp';

const TABS: { id: Tab; label: string; to: string }[] = [
  { id: 'catalog', label: 'All integrations', to: '/integrations' },
  { id: 'connected', label: 'Connected', to: '/integrations/connected' },
  { id: 'providers', label: 'AI providers', to: '/integrations/providers' },
  { id: 'usage', label: 'Usage & credits', to: '/integrations/usage' },
  { id: 'mcp', label: 'MCP & Developer', to: '/integrations/mcp' },
];

const CATEGORY_LABEL: Record<ProviderCategory, string> = {
  search: 'Search & traffic',
  authority: 'Authority & backlinks',
  ai: 'AI providers',
  analytics: 'Behaviour & experiments',
  crawl: 'Crawling',
  commerce: 'Commerce & CRM',
  cms: 'CMS & code',
  messaging: 'Messaging & social',
};

const MODE_CHIP: Record<ConnectionMode, { label: string; Icon: typeof LogIn }> = {
  oauth: { label: 'Sign in', Icon: LogIn },
  byok: { label: 'Own key', Icon: KeyRound },
  builtin: { label: 'Dristik key', Icon: Sparkles },
};

export function tabFromPath(pathname: string): Tab {
  const seg = pathname.replace(/\/+$/, '').split('/')[2] ?? '';
  if (seg === 'connected' || seg === 'providers' || seg === 'usage' || seg === 'mcp') return seg;
  return 'catalog';
}

function ProviderCard({ provider, onOpen }: { provider: ProviderEntry; onOpen: () => void }) {
  const connected = Boolean(provider.connection);
  return (
    <button
      type="button"
      onClick={onOpen}
      className="flex h-full flex-col rounded-card border border-line-subtle bg-surface p-4 text-left transition-colors duration-micro hover:border-accent/50 hover:bg-elevated/40"
    >
      <div className="flex w-full items-start justify-between gap-2">
        <span className="font-semibold text-ink-primary">{provider.label}</span>
        <StatusBadge status={provider.status} />
      </div>
      <p className="mt-1.5 line-clamp-2 text-[12px] text-ink-secondary">{provider.description}</p>
      <div className="mt-auto flex flex-wrap items-center gap-1.5 pt-3">
        {provider.modes.map((m) => {
          const { label, Icon } = MODE_CHIP[m];
          const available = provider.available_modes.includes(m);
          return (
            <span
              key={m}
              title={available ? undefined : 'Not configured on this deployment'}
              className={`inline-flex items-center gap-1 rounded bg-elevated px-1.5 py-0.5 text-[10px] ${
                available ? 'text-ink-secondary' : 'text-ink-muted line-through'
              }`}
            >
              <Icon className="h-3 w-3" />
              {label}
            </span>
          );
        })}
        <span className="ml-auto text-[12px] font-medium text-accent">{connected ? 'Manage' : 'Connect'}</span>
      </div>
    </button>
  );
}

function ReturnBanner() {
  const location = useLocation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const params = new URLSearchParams(location.search);
  const outcome = params.get('connector') ?? params.get('external');
  const provider = params.get('provider');

  useEffect(() => {
    if (outcome) void queryClient.invalidateQueries({ queryKey: ['integrations'] });
  }, [outcome, queryClient]);

  if (!outcome) return null;
  const ok = outcome === 'connected';
  return (
    <div
      role="status"
      className={`flex items-center justify-between gap-3 rounded-card px-4 py-3 text-[13px] ${
        ok ? 'bg-accent-soft text-accent' : 'bg-[var(--sev-critical-bg)] text-[var(--sev-critical)]'
      }`}
    >
      <span>
        {ok
          ? `${provider ? provider.replace(/_/g, ' ') : 'The provider'} is connected. Run Test to verify it with a live request.`
          : `The connection did not complete${params.get('reason') ? ` (${params.get('reason')})` : ''}. Nothing was saved.`}
      </span>
      <button type="button" onClick={() => navigate(location.pathname, { replace: true })} className="text-[12px] underline">
        Dismiss
      </button>
    </div>
  );
}

function UsagePanel() {
  const usageQuery = useQuery({ queryKey: ['integrations', 'usage'], queryFn: () => integrationsApi.usage(30), retry: false });
  if (usageQuery.isLoading) return <LoadingSkeleton rows={3} />;
  if (usageQuery.error) return <ErrorState error={usageQuery.error} onRetry={() => void usageQuery.refetch()} />;
  const data = usageQuery.data!;
  if (data.items.length === 0) {
    return <EmptyState title="No provider usage yet" description="Calls made through connected providers in the last 30 days appear here." />;
  }
  return (
    <div className="space-y-3">
      <p className="text-[13px] text-ink-secondary">
        Last {data.days} days · <span className="font-medium text-ink-primary">{data.total_credits}</span> credits spent on Dristik keys. Your own keys are never charged.
      </p>
      <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface">
        <table className="w-full text-[12px]">
          <thead className="bg-elevated text-left text-ink-muted">
            <tr>
              <th className="px-3 py-2 font-medium">Provider</th>
              <th className="px-3 py-2 font-medium">Key</th>
              <th className="px-3 py-2 font-medium">Result</th>
              <th className="px-3 py-2 text-right font-medium">Calls</th>
              <th className="px-3 py-2 text-right font-medium">Credits</th>
            </tr>
          </thead>
          <tbody>
            {data.items.map((row) => (
              <tr key={`${row.provider}-${row.mode}-${row.status}`} className="border-t border-line-subtle">
                <td className="px-3 py-2 text-ink-primary">{row.provider}</td>
                <td className="px-3 py-2 text-ink-secondary">{row.mode === 'builtin' ? 'Dristik key' : row.mode === 'byok' ? 'Own key' : row.mode}</td>
                <td className="px-3 py-2 text-ink-secondary">{row.status.replace(/_/g, ' ').toLowerCase()}</td>
                <td className="px-3 py-2 text-right font-mono">{row.calls}</td>
                <td className="px-3 py-2 text-right font-mono">{row.credits}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function McpPanel() {
  return (
    <div className="space-y-3 rounded-card border border-line-subtle bg-surface p-5">
      <h2 className="text-[15px] font-semibold text-ink-primary">Model Context Protocol (MCP) & OpenAPI</h2>
      <dl className="grid grid-cols-1 gap-3 font-mono text-[12px] sm:grid-cols-2">
        <div className="rounded-control bg-elevated p-3">
          <dt className="text-[11px] text-ink-muted">MCP HTTP endpoint</dt>
          <dd className="mt-1 text-ink-primary">/mcp & /api/v1/mcp</dd>
        </div>
        <div className="rounded-control bg-elevated p-3">
          <dt className="text-[11px] text-ink-muted">MCP SSE stream</dt>
          <dd className="mt-1 text-ink-primary">/mcp/sse</dd>
        </div>
      </dl>
      <p className="text-[12px] text-ink-secondary">Send connection keys in the <code>Authorization: Bearer</code> header. Keys in the URL are refused.</p>
      <a href="/openapi.json" target="_blank" rel="noreferrer" className="inline-block text-[12px] font-medium text-accent hover:underline">
        Inspect the OpenAPI schema →
      </a>
    </div>
  );
}

export function IntegrationsWorkspacePage() {
  const location = useLocation();
  const tab = tabFromPath(location.pathname);
  const [category, setCategory] = useState<ProviderCategory | 'all'>('all');
  const [search, setSearch] = useState('');
  const [openKey, setOpenKey] = useState<string | null>(null);

  const catalogQuery = useQuery({
    queryKey: ['integrations', 'catalog'],
    queryFn: () => integrationsApi.catalog(),
    enabled: tab !== 'mcp' && tab !== 'usage',
    retry: false,
  });

  const providers = useMemo(() => {
    const all = catalogQuery.data?.providers ?? [];
    const q = search.trim().toLowerCase();
    return all.filter((p) => {
      if (tab === 'connected' && !p.connection) return false;
      if (tab === 'providers' && p.category !== 'ai') return false;
      if (tab === 'catalog' && category !== 'all' && p.category !== category) return false;
      if (q && !`${p.label} ${p.description}`.toLowerCase().includes(q)) return false;
      return true;
    });
  }, [catalogQuery.data, tab, category, search]);

  const openProvider = catalogQuery.data?.providers.find((p) => p.key === openKey) ?? null;
  const grouped = useMemo(() => {
    const map = new Map<ProviderCategory, ProviderEntry[]>();
    for (const p of providers) map.set(p.category, [...(map.get(p.category) ?? []), p]);
    return [...map.entries()];
  }, [providers]);

  return (
    <div className="space-y-5">
      <PageHeader
        title="Integrations"
        description="Connect data sources with a provider sign-in, your own API key, or Dristik's key where offered. Keys are verified before saving and never shown again."
      />

      <ReturnBanner />

      <nav className="flex flex-wrap gap-1 border-b border-line-subtle pb-2" aria-label="Integrations sections">
        {TABS.map((t) => (
          <NavLink
            key={t.id}
            to={t.to}
            end
            className={() =>
              `rounded-control px-3 py-1.5 text-[12px] font-medium ${
                tab === t.id ? 'bg-accent-soft text-accent' : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary'
              }`
            }
          >
            {t.label}
          </NavLink>
        ))}
      </nav>

      {tab === 'mcp' ? (
        <McpPanel />
      ) : tab === 'usage' ? (
        <UsagePanel />
      ) : catalogQuery.isLoading ? (
        <LoadingSkeleton rows={6} />
      ) : catalogQuery.error ? (
        <ErrorState error={catalogQuery.error} onRetry={() => void catalogQuery.refetch()} />
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <label className="relative">
              <span className="sr-only">Search integrations</span>
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-muted" />
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search"
                className="w-56 rounded-control border border-line-subtle bg-surface py-1.5 pl-8 pr-3 text-[13px]"
              />
            </label>
            {tab === 'catalog'
              ? (['all', ...(catalogQuery.data?.categories ?? [])] as const).map((c) => (
                  <button
                    key={c}
                    type="button"
                    aria-pressed={category === c}
                    onClick={() => setCategory(c)}
                    className={`rounded-full px-3 py-1 text-[12px] ${
                      category === c ? 'bg-accent text-white' : 'bg-elevated text-ink-secondary hover:text-ink-primary'
                    }`}
                  >
                    {c === 'all' ? 'All' : CATEGORY_LABEL[c]}
                  </button>
                ))
              : null}
            {catalogQuery.data?.credit_balance !== null && catalogQuery.data?.credit_balance !== undefined ? (
              <span className="ml-auto text-[12px] text-ink-secondary">
                Credits: <span className="font-medium text-ink-primary">{catalogQuery.data.credit_balance}</span>
              </span>
            ) : null}
          </div>

          {providers.length === 0 ? (
            <EmptyState
              title={tab === 'connected' ? 'Nothing connected yet' : 'No matching integrations'}
              description={
                tab === 'connected'
                  ? 'Connect Google Search Console, GA4, DataForSEO or an AI provider from All integrations.'
                  : 'Try a different search or category.'
              }
            />
          ) : (
            <div className="space-y-6">
              {grouped.map(([cat, items]) => (
                <section key={cat}>
                  <h2 className="mb-2 text-[13px] font-semibold uppercase tracking-wide text-ink-muted">{CATEGORY_LABEL[cat]}</h2>
                  <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
                    {items.map((p) => (
                      <ProviderCard key={p.key} provider={p} onOpen={() => setOpenKey(p.key)} />
                    ))}
                  </div>
                </section>
              ))}
            </div>
          )}
        </>
      )}

      <ConnectDialog
        provider={openProvider}
        creditBalance={catalogQuery.data?.credit_balance ?? null}
        open={Boolean(openProvider)}
        onClose={() => setOpenKey(null)}
      />
    </div>
  );
}
