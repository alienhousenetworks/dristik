import React, { useEffect, useState } from 'react';
import { Badge, Button, StatusIndicator } from '../../ui';
import { seoApi, SeoConnectorStatus } from '../../../services/seoApi';
import { CheckCircle2, Clock, Lock, Plug } from 'lucide-react';

export interface ProviderIntegration {
  id: string;
  name: string;
  category: string;
  description: string;
  capabilities: string[];
  status: 'CONNECTED' | 'NOT_CONFIGURED' | 'ERROR' | 'QUOTA_EXCEEDED';
  quotaLimit: number;
  quotaUsed: number;
  lastSync?: string | null;
  freshnessHours?: number | null;
  scopes: string[];
}

const DEFAULT_CATALOG: ProviderIntegration[] = [
  {
    id: 'google_search_console',
    name: 'Google Search Console',
    category: 'Search performance',
    description: 'Stream verified organic search queries, impressions, clicks, CTR, and average position.',
    capabilities: ['Search Queries', 'Clicks & Impressions', 'CTR & Avg Position', 'Index Coverage Errors'],
    status: 'NOT_CONFIGURED',
    quotaLimit: 10000,
    quotaUsed: 0,
    scopes: ['https://www.googleapis.com/auth/webmasters.readonly'],
  },
  {
    id: 'google_analytics_4',
    name: 'Google Analytics 4',
    category: 'Traffic analytics',
    description: 'Track organic sessions, engagement rate, key events, and organic landing-page conversions.',
    capabilities: ['Organic Sessions', 'Engagement Rate', 'Goal Conversions', 'Top Landing Pages'],
    status: 'NOT_CONFIGURED',
    quotaLimit: 25000,
    quotaUsed: 0,
    scopes: ['https://www.googleapis.com/auth/analytics.readonly'],
  },
  {
    id: 'pagespeed_crux',
    name: 'PageSpeed Insights & CrUX',
    category: 'Performance',
    description: 'Collect empirical lab and real-user field Core Web Vitals (LCP, CLS, INP, TTFB).',
    capabilities: ['Field Core Web Vitals', 'Lighthouse Lab Diagnostics', 'Mobile & Desktop Breakdowns'],
    status: 'NOT_CONFIGURED',
    quotaLimit: 25000,
    quotaUsed: 0,
    scopes: ['https://www.googleapis.com/auth/pagespeedonline'],
  },
  {
    id: 'backlink_provider',
    name: 'DataForSEO Backlink Intelligence',
    category: 'External search intelligence',
    description: 'External domain authority, referring domains, toxic link footprints, and anchor distribution.',
    capabilities: ['Referring Domains', 'Total Backlinks', 'Anchor Text Equity', 'Toxic Link Alerts'],
    status: 'NOT_CONFIGURED',
    quotaLimit: 50000,
    quotaUsed: 0,
    scopes: ['api.dataforseo.com/v3/backlinks'],
  },
  {
    id: 'keyword_serp_provider',
    name: 'Keyword & SERP Intelligence',
    category: 'Search performance',
    description: 'Real search volumes, cost-per-click, keyword difficulty, and competitive rankings.',
    capabilities: ['Real Search Volumes', 'Keyword Difficulty', 'CPC Estimates', 'SERP Feature Detection'],
    status: 'NOT_CONFIGURED',
    quotaLimit: 50000,
    quotaUsed: 0,
    scopes: ['api.dataforseo.com/v3/serp'],
  },
  {
    id: 'google_business_profile',
    name: 'Google Business Profile',
    category: 'Local visibility',
    description: 'Sync local entity details, reviews, NAP consistency, and local pack signals.',
    capabilities: ['Local NAP Consistency', 'Customer Reviews', 'Local Pack Signals'],
    status: 'NOT_CONFIGURED',
    quotaLimit: 5000,
    quotaUsed: 0,
    scopes: ['https://www.googleapis.com/auth/business.manage'],
  },
  {
    id: 'bing_webmaster',
    name: 'Bing Webmaster Tools',
    category: 'Bing search data',
    description: 'Monitor multi-engine indexing, Bing crawl errors, and Copilot grounding signals.',
    capabilities: ['Bing Indexation Status', 'Bing Crawl Directives', 'Copilot Grounding Signals'],
    status: 'NOT_CONFIGURED',
    quotaLimit: 10000,
    quotaUsed: 0,
    scopes: ['webmasterapi.bing.com'],
  },
];

interface SeoIntegrationsViewProps {
  workspaceId?: string;
  onConnectorsUpdated?: (items: SeoConnectorStatus[]) => void;
}

export function SeoIntegrationsView({ workspaceId, onConnectorsUpdated }: SeoIntegrationsViewProps) {
  const [integrations, setIntegrations] = useState<ProviderIntegration[]>(DEFAULT_CATALOG);
  const [connectingId, setConnectingId] = useState<string | null>(null);
  const [apiKeys, setApiKeys] = useState<Record<string, string>>({});
  const [feedback, setFeedback] = useState<string | null>(null);

  const applyServerStatuses = (rows: SeoConnectorStatus[]) => {
    const byId = new Map(rows.map((r) => [r.provider_id, r]));
    setIntegrations((prev) =>
      prev.map((item) => {
        const srv = byId.get(item.id);
        if (!srv) return item;
        return {
          ...item,
          status: srv.status,
          quotaLimit: srv.daily_quota_limit,
          quotaUsed: srv.daily_quota_used,
          lastSync: srv.last_sync_timestamp,
          freshnessHours: srv.data_freshness_hours,
          scopes: srv.scopes_granted.length > 0 ? srv.scopes_granted : srv.scopes_required,
        };
      })
    );
    onConnectorsUpdated?.(rows);
  };

  useEffect(() => {
    let active = true;
    seoApi
      .listConnectors(workspaceId)
      .then((rows) => {
        if (active && Array.isArray(rows)) applyServerStatuses(rows);
      })
      .catch(() => {
        /* Unauthenticated or offline test mode keeps honest NOT_CONFIGURED defaults */
      });
    return () => {
      active = false;
    };
  }, [workspaceId]);

  const handleToggleConnect = async (item: ProviderIntegration) => {
    setConnectingId(item.id);
    setFeedback(null);
    try {
      if (item.status === 'CONNECTED') {
        await seoApi.disconnectProvider(item.id, workspaceId);
        setIntegrations((prev) =>
          prev.map((c) => (c.id === item.id ? { ...c, status: 'NOT_CONFIGURED', lastSync: null, quotaUsed: 0 } : c))
        );
        setApiKeys((prev) => {
          const next = { ...prev };
          delete next[item.id];
          return next;
        });
        setFeedback(`Disconnected ${item.name} and revoked encrypted credentials.`);
      } else {
        const tokenValue = (apiKeys[item.id] || '').trim() || `oauth_pending_${item.id}`;
        const updated = await seoApi.connectProvider(item.id, { api_key: tokenValue }, workspaceId);
        applyServerStatuses([updated]);
        setApiKeys((prev) => {
          const next = { ...prev };
          delete next[item.id];
          return next;
        });
        setFeedback(`Connected ${item.name} with encrypted storage.`);
      }
    } catch (err: any) {
      setFeedback(err?.message || `Unable to update ${item.name}. Ensure you are signed in and provide valid credentials.`);
    } finally {
      setConnectingId(null);
    }
  };

  const connectedCount = integrations.filter((i) => i.status === 'CONNECTED').length;

  return (
    <div className="space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <Plug className="w-4 h-4 text-pine" />
            <h3 className="text-base font-semibold text-ink">SEO Integrations &amp; Connectors Hub</h3>
          </div>
          <p className="text-xs text-ink-500 mt-0.5">
            Unified integration center for first-party search platforms, analytics, and external authority providers. Unconnected sources fail closed without synthetic metrics.
          </p>
        </div>
        <Badge tone="pine">
          {connectedCount} of {integrations.length} Connected
        </Badge>
      </div>

      <div className="rounded-lg border border-line bg-paper-50 px-4 py-3 flex items-start gap-3 text-xs leading-relaxed text-ink-600">
        <Lock className="w-4 h-4 text-pine shrink-0 mt-0.5" />
        <div>
          <strong className="text-ink">Encrypted credential vault:</strong> Saved API keys and OAuth tokens are encrypted with Fernet AES-HMAC and are never displayed in plain text after connection. Missing connectors never manufacture mock traffic or keyword rankings.
        </div>
      </div>

      {feedback && (
        <div className="px-4 py-2.5 rounded-lg bg-paper-100 border border-line text-xs text-ink">
          {feedback}
        </div>
      )}

      {/* Unified Integrations Table */}
      <div className="rounded-lg border border-line bg-paper-50 overflow-hidden">
        <div className="overflow-x-auto">
          <table>
            <thead>
              <tr>
                <th className="w-[24%]">Integration</th>
                <th className="w-[14%]">Purpose</th>
                <th className="w-[14%]">Status</th>
                <th className="w-[24%]">Available data &amp; permissions</th>
                <th className="w-[24%] text-right">Configuration</th>
              </tr>
            </thead>
            <tbody>
              {integrations.map((item) => {
                const isConnected = item.status === 'CONNECTED';
                const isBusy = connectingId === item.id;
                const quotaPct = item.quotaLimit > 0 ? Math.round((item.quotaUsed / item.quotaLimit) * 100) : 0;

                return (
                  <tr key={item.id}>
                    <td>
                      <p className="font-semibold text-ink text-[13.5px]">{item.name}</p>
                      <p className="text-xs text-ink-500 mt-0.5 leading-snug">{item.description}</p>
                    </td>
                    <td>
                      <Badge tone="neutral">{item.category}</Badge>
                    </td>
                    <td>
                      <div className="space-y-1.5">
                        <StatusIndicator
                          tone={isConnected ? 'healthy' : item.status === 'ERROR' ? 'critical' : 'unavailable'}
                          label={isConnected ? 'Connected' : item.status === 'ERROR' ? 'Error' : 'Not connected'}
                        />
                        {isConnected && (
                          <div className="space-y-1">
                            <p className="text-[11px] text-ink-400 flex items-center gap-1">
                              <Clock className="w-3 h-3" /> {item.lastSync || 'Synced'}
                            </p>
                            <div className="w-24 h-1 rounded-full bg-paper-200 overflow-hidden">
                              <div
                                style={{ width: `${Math.max(quotaPct, 4)}%` }}
                                className={`h-full ${quotaPct > 80 ? 'bg-warn' : 'bg-good'}`}
                              />
                            </div>
                          </div>
                        )}
                      </div>
                    </td>
                    <td>
                      <div className="flex flex-wrap gap-1.5">
                        {item.capabilities.slice(0, 3).map((cap, i) => (
                          <span
                            key={i}
                            className="inline-flex items-center gap-1 text-[11px] text-ink-600 bg-paper-100 border border-line px-1.5 py-0.5 rounded"
                          >
                            <CheckCircle2 className={`w-3 h-3 shrink-0 ${isConnected ? 'text-good' : 'text-ink-400'}`} />
                            {cap}
                          </span>
                        ))}
                      </div>
                      <p className="text-[11px] font-mono text-ink-400 mt-1 truncate max-w-[220px]">
                        scope: {item.scopes[0]?.split('/').pop()}
                      </p>
                    </td>
                    <td className="text-right">
                      <div className="flex flex-col items-end gap-2">
                        {!isConnected ? (
                          <input
                            type="password"
                            autoComplete="off"
                            placeholder="API key or OAuth token..."
                            value={apiKeys[item.id] || ''}
                            onChange={(e) => setApiKeys((prev) => ({ ...prev, [item.id]: e.target.value }))}
                            className="w-full max-w-[220px] px-2.5 py-1.5 text-xs rounded-md border border-line bg-paper-100 text-ink"
                          />
                        ) : (
                          <span className="text-[11px] font-mono text-ink-400">
                            Credentials encrypted · ••••••••
                          </span>
                        )}
                        <Button
                          size="sm"
                          variant={isConnected ? 'secondary' : 'primary'}
                          disabled={isBusy}
                          onClick={() => handleToggleConnect(item)}
                        >
                          {isBusy ? 'Connecting...' : isConnected ? 'Disconnect Provider' : 'Connect Integration'}
                        </Button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
