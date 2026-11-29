import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Plug } from 'lucide-react';
import { useLocation } from 'react-router-dom';
import { api, API_BASE } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';

interface ConnectorEntry {
  id?: string;
  key?: string;
  name?: string;
  category?: string;
  status?: string;
  description?: string;
  reason?: string | null;
}

type IntTab = 'registry' | 'connected' | 'providers' | 'mcp';

function tabFromPath(pathname: string): IntTab {
  if (pathname.includes('/connected')) return 'connected';
  if (pathname.includes('/providers')) return 'providers';
  if (pathname.includes('/mcp')) return 'mcp';
  return 'registry';
}

export function IntegrationsWorkspacePage() {
  const { pathname } = useLocation();
  const [tab, setTab] = useState<IntTab>(() => tabFromPath(pathname));

  useEffect(() => {
    setTab(tabFromPath(pathname));
  }, [pathname]);

  const registryQuery = useQuery({
    queryKey: ['integrations', 'registry'],
    queryFn: () => api.get<ConnectorEntry[] | { connectors?: ConnectorEntry[] }>('/connectors/registry'),
    retry: false,
  });

  const connectedQuery = useQuery({
    queryKey: ['integrations', 'connected'],
    queryFn: () => api.get<ConnectorEntry[] | { connectors?: ConnectorEntry[] }>('/connectors'),
    enabled: tab === 'connected',
    retry: false,
  });

  const providersQuery = useQuery({
    queryKey: ['integrations', 'providers'],
    queryFn: () => api.get<ConnectorEntry[] | { providers?: ConnectorEntry[] }>('/connect/providers'),
    enabled: tab === 'providers',
    retry: false,
  });

  const activeQuery =
    tab === 'registry' ? registryQuery : tab === 'connected' ? connectedQuery : providersQuery;

  const list =
    tab === 'registry'
      ? Array.isArray(registryQuery.data)
        ? registryQuery.data
        : registryQuery.data?.connectors ?? []
      : tab === 'connected'
        ? Array.isArray(connectedQuery.data)
          ? connectedQuery.data
          : connectedQuery.data?.connectors ?? []
        : Array.isArray(providersQuery.data)
          ? providersQuery.data
          : providersQuery.data?.providers ?? [];

  return (
    <div className="space-y-5">
      <PageHeader
        title="Integrations & Connectors"
        description="External data connectors, AI model providers, and MCP endpoints. Stored secrets are never redisplayed after creation."
      />

      <div className="flex flex-wrap gap-1 border-b border-line-subtle pb-2" role="tablist">
        {(
          [
            ['registry', 'Connector Registry'],
            ['connected', 'Connected Services'],
            ['providers', 'AI Providers'],
            ['mcp', 'MCP & Developer'],
          ] as const
        ).map(([id, label]) => (
          <button
            key={id}
            role="tab"
            type="button"
            aria-selected={tab === id}
            onClick={() => setTab(id)}
            className={`rounded-control px-3 py-1.5 text-[12px] font-medium ${
              tab === id
                ? 'bg-accent-soft text-accent'
                : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {tab === 'mcp' ? (
        <div className="space-y-3 rounded-card border border-line-subtle bg-surface p-5">
          <h2 className="text-[15px] font-semibold text-ink-primary">Model Context Protocol (MCP) & OpenAPI</h2>
          <dl className="grid grid-cols-1 gap-3 font-mono text-[12px] sm:grid-cols-2">
            <div className="rounded-control bg-elevated p-3">
              <dt className="text-[11px] text-ink-muted">MCP HTTP Endpoint</dt>
              <dd className="mt-1 text-ink-primary">/mcp & /api/v1/mcp</dd>
            </div>
            <div className="rounded-control bg-elevated p-3">
              <dt className="text-[11px] text-ink-muted">MCP SSE Stream</dt>
              <dd className="mt-1 text-ink-primary">/mcp/sse</dd>
            </div>
          </dl>
          <a
            href={`${API_BASE}/openapi/download`}
            target="_blank"
            rel="noreferrer"
            className="inline-block text-[12px] font-medium text-accent hover:underline"
          >
            Download OpenAPI schema ({API_BASE}/openapi/download) →
          </a>
        </div>
      ) : activeQuery.isLoading ? (
        <LoadingSkeleton rows={4} />
      ) : activeQuery.error ? (
        <ErrorState error={activeQuery.error} onRetry={() => void activeQuery.refetch()} />
      ) : list.length === 0 ? (
        <EmptyState
          title="No integrations found"
          description="Connect Google Search Console, GA4, GitHub, Jira, or an AI provider to enrich audits."
        />
      ) : (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3">
          {list.map((item, idx) => (
            <div
              key={item.id ?? item.key ?? idx}
              className="rounded-card border border-line-subtle bg-surface p-4"
            >
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2 font-semibold text-ink-primary">
                  <Plug className="h-4 w-4 text-accent" />
                  <span>{item.name ?? item.key ?? item.id}</span>
                </div>
                {item.status ? (
                  <span className="rounded bg-elevated px-2 py-0.5 font-mono text-[10px] text-ink-secondary">
                    {item.status}
                  </span>
                ) : null}
              </div>
              {item.description ? (
                <p className="mt-2 text-[12px] text-ink-secondary">{item.description}</p>
              ) : null}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
