import React, { useState, useEffect, useMemo } from 'react';
import { Integration, ConnectorType } from '../types';

interface ConnectorsModalProps {
  isOpen: boolean;
  onClose: () => void;
  targetUrl?: string;
  initialTab?: ConnectorType;
  onIntegrationAdded?: () => void;
  notice?: string | null;
}

export type ConnectorCategory = 'ALL' | 'CONNECTED' | 'ANALYTICS' | 'CRM' | 'GEO' | 'CMS' | 'SOCIAL' | 'MESSAGING' | 'DEVELOPER';

export interface ConnectorDefinition {
  id: ConnectorType;
  label: string;
  icon: string;
  category: 'ANALYTICS' | 'CRM' | 'GEO' | 'CMS' | 'SOCIAL' | 'MESSAGING' | 'DEVELOPER';
  desc: string;
  tag: string;
  supportsEnvDefault?: boolean;
  defaultEnvVars?: string[];
}

export const ALL_CONNECTORS: ConnectorDefinition[] = [
  { id: 'google_search_console', label: 'Search Console', icon: 'GSC', category: 'ANALYTICS', desc: 'Verified queries, CTR, rank positions', tag: 'Google Search Console', supportsEnvDefault: true, defaultEnvVars: ['GOOGLE_APPLICATION_CREDENTIALS'] },
  { id: 'google_analytics_4', label: 'Google Analytics 4', icon: 'GA4', category: 'ANALYTICS', desc: 'Organic sessions, funnels, conversions', tag: 'Google Analytics 4', supportsEnvDefault: true, defaultEnvVars: ['GOOGLE_APPLICATION_CREDENTIALS', 'GA4_PROPERTY_ID'] },
  { id: 'dataforseo', label: 'DataForSEO Index', icon: 'SEO', category: 'ANALYTICS', desc: 'Live SERP, search volume & backlinks', tag: 'DataForSEO v3', supportsEnvDefault: true, defaultEnvVars: ['DATAFORSEO_LOGIN', 'DATAFORSEO_PASSWORD'] },
  { id: 'crux', label: 'Google CrUX', icon: 'CWV', category: 'ANALYTICS', desc: '75th-percentile field Core Web Vitals', tag: 'Chrome UX Report', supportsEnvDefault: true, defaultEnvVars: ['CRUX_API_KEY', 'PAGESPEED_API_KEY'] },
  { id: 'crm', label: 'CRM & Revenue', icon: 'CRM', category: 'CRM', desc: 'HubSpot, Salesforce, Stripe pipeline', tag: 'Pipeline Attribution', supportsEnvDefault: true, defaultEnvVars: ['HUBSPOT_API_KEY', 'STRIPE_API_KEY'] },
  { id: 'live_ai_search', label: 'Live AI Citations', icon: 'GEO', category: 'GEO', desc: 'Perplexity, ChatGPT, Claude, Gemini', tag: 'Answer Engine Test', supportsEnvDefault: true, defaultEnvVars: ['PERPLEXITY_API_KEY', 'OPENAI_API_KEY', 'ANTHROPIC_API_KEY', 'GEMINI_API_KEY'] },
  { id: 'wordpress', label: 'WordPress', icon: 'W', category: 'CMS', desc: 'Auto schema & metadata deploy', tag: 'REST & Bridge Plugin' },
  { id: 'github', label: 'GitHub', icon: 'GH', category: 'CMS', desc: 'Automated remediation Pull Requests', tag: 'GitHub API', supportsEnvDefault: true, defaultEnvVars: ['GITHUB_TOKEN'] },
  { id: 'shopify', label: 'Shopify', icon: 'S', category: 'CMS', desc: 'Liquid theme & product SEO', tag: 'Admin GraphQL', supportsEnvDefault: true, defaultEnvVars: ['SHOPIFY_ACCESS_TOKEN'] },
  { id: 'webflow', label: 'Webflow', icon: 'WF', category: 'CMS', desc: 'Custom head code & CMS collections', tag: 'Webflow Sites' },
  { id: 'generic', label: 'Generic Web', icon: 'URL', category: 'CMS', desc: 'Direct HTML crawl & patch pack ZIP', tag: 'Direct Crawl' },
  { id: 'framer', label: 'Framer', icon: 'FR', category: 'CMS', desc: 'API readiness required', tag: 'Capability gated' },
  { id: 'wix', label: 'Wix', icon: 'WX', category: 'CMS', desc: 'API readiness required', tag: 'Capability gated' },
  { id: 'sanity', label: 'Sanity', icon: 'SN', category: 'CMS', desc: 'Project, dataset & documents', tag: 'Sanity HTTP API' },
  { id: 'openai_search', label: 'OpenAI APIs', icon: 'OA', category: 'GEO', desc: 'ChatGPT search & model evaluation', tag: 'OpenAI API', supportsEnvDefault: true, defaultEnvVars: ['OPENAI_API_KEY'] },
  { id: 'perplexity', label: 'Perplexity', icon: 'PX', category: 'GEO', desc: 'Live Sonar answer API handshake', tag: 'Perplexity API', supportsEnvDefault: true, defaultEnvVars: ['PERPLEXITY_API_KEY'] },
  { id: 'claude', label: 'Claude', icon: 'CL', category: 'GEO', desc: 'Anthropic model & web search tool', tag: 'Anthropic API', supportsEnvDefault: true, defaultEnvVars: ['ANTHROPIC_API_KEY'] },
  { id: 'gemini', label: 'Gemini', icon: 'GM', category: 'GEO', desc: 'Google Gemini grounding & models', tag: 'Gemini API', supportsEnvDefault: true, defaultEnvVars: ['GEMINI_API_KEY'] },
  { id: 'linkedin', label: 'LinkedIn', icon: 'IN', category: 'SOCIAL', desc: 'OAuth scopes govern publishing', tag: 'LinkedIn API', supportsEnvDefault: true, defaultEnvVars: ['LINKEDIN_API_KEY'] },
  { id: 'x', label: 'X', icon: 'X', category: 'SOCIAL', desc: 'OAuth scopes govern publishing', tag: 'X API' },
  { id: 'tiktok', label: 'TikTok', icon: 'TT', category: 'SOCIAL', desc: 'Approval and scopes required', tag: 'TikTok API' },
  { id: 'instagram', label: 'Instagram', icon: 'IG', category: 'SOCIAL', desc: 'Professional account required', tag: 'Instagram Graph API' },
  { id: 'whatsapp_business', label: 'WhatsApp Business', icon: 'WA', category: 'MESSAGING', desc: 'Phone Number ID + Meta token', tag: 'WhatsApp Cloud API' },
  { id: 'telegram', label: 'Telegram', icon: 'TG', category: 'MESSAGING', desc: 'Bot token handshake & messages', tag: 'Telegram Bot API' },
  { id: 'slack', label: 'Slack', icon: 'SL', category: 'MESSAGING', desc: 'Bot token + channel notifications', tag: 'Slack API' },
  { id: 'hubspot', label: 'HubSpot', icon: 'HS', category: 'CRM', desc: 'Contacts, companies & deals API', tag: 'HubSpot CRM API', supportsEnvDefault: true, defaultEnvVars: ['HUBSPOT_API_KEY'] },
  { id: 'salesforce', label: 'Salesforce', icon: 'SF', category: 'CRM', desc: 'Instance URL + access token', tag: 'Salesforce REST API' },
  { id: 'stripe', label: 'Stripe', icon: 'ST', category: 'CRM', desc: 'Account, customers & revenue APIs', tag: 'Stripe API', supportsEnvDefault: true, defaultEnvVars: ['STRIPE_API_KEY'] },
];

interface RegistryProviderMeta {
  id: string;
  implementation_status?: string;
  connection_status?: string;
  credential_mode?: string;
  notes?: string | null;
  env_configured?: boolean;
  env_vars?: string[];
  supports_env?: boolean;
  supports_byok?: boolean;
  supports_oauth?: boolean;
  docs_url?: string;
}

const GoogleIcon = () => (
  <svg className="w-4 h-4 shrink-0" viewBox="0 0 24 24">
    <path
      fill="#4285F4"
      d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"
    />
    <path
      fill="#34A853"
      d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"
    />
    <path
      fill="#FBBC05"
      d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.06H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.94l2.85-2.22.81-.63z"
    />
    <path
      fill="#EA4335"
      d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.06l3.66 2.84c.87-2.6 3.3-4.52 6.16-4.52z"
    />
  </svg>
);

export const ConnectorsModal: React.FC<ConnectorsModalProps> = ({
  isOpen,
  onClose,
  targetUrl = '',
  initialTab,
  onIntegrationAdded,
  notice,
}) => {
  const [integrations, setIntegrations] = useState<Integration[]>([]);
  const [activeTab, setActiveTab] = useState<ConnectorType>(initialTab || 'dataforseo');
  const [categoryFilter, setCategoryFilter] = useState<ConnectorCategory>('ALL');
  const [searchQuery, setSearchQuery] = useState('');
  const [studioView, setStudioView] = useState<'studio' | 'active_list'>('studio');
  const [isReconfiguring, setIsReconfiguring] = useState(false);
  const [loading, setLoading] = useState(false);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  // Selected credential mode for the active connector: 'env' | 'byok' | 'oauth'
  const [credentialMode, setCredentialMode] = useState<'env' | 'byok'>('env');

  // Form states
  const [siteUrl, setSiteUrl] = useState(targetUrl || '');
  const [gscSiteUrl, setGscSiteUrl] = useState(targetUrl || '');
  const [gscCredentials, setGscCredentials] = useState('');
  const [gscAuthMode, setGscAuthMode] = useState<'oauth' | 'service_account' | 'env'>('oauth');
  const [oauthProviders, setOauthProviders] = useState<
    Record<string, { configured: boolean; label: string; client_id_env: string; client_secret_env: string }>
  >({});

  const [wpUsername, setWpUsername] = useState('');
  const [wpAppPassword, setWpAppPassword] = useState('');
  const [wpPluginKey, setWpPluginKey] = useState('');
  const [wpAuthMode, setWpAuthMode] = useState<'app_password' | 'plugin'>('app_password');

  const [ghRepo, setGhRepo] = useState('');
  const [ghToken, setGhToken] = useState('');
  const [ghBranch, setGhBranch] = useState('main');

  const [shopifyUrl, setShopifyUrl] = useState('');
  const [shopifyToken, setShopifyToken] = useState('');

  const [webflowSiteId, setWebflowSiteId] = useState('');
  const [webflowToken, setWebflowToken] = useState('');

  // GA4 states
  const [ga4AuthMode, setGa4AuthMode] = useState<'oauth' | 'manual' | 'env'>('oauth');
  const [ga4PropertyId, setGa4PropertyId] = useState('');
  const [ga4MeasurementId, setGa4MeasurementId] = useState('');
  const [ga4ApiKey, setGa4ApiKey] = useState('');

  // DataForSEO states
  const [dfsLogin, setDfsLogin] = useState('');
  const [dfsPassword, setDfsPassword] = useState('');

  // CrUX states
  const [cruxApiKey, setCruxApiKey] = useState('');

  // CRM states
  const [crmPlatform, setCrmPlatform] = useState<'hubspot' | 'salesforce' | 'stripe' | 'postgresql'>('hubspot');
  const [crmApiKey, setCrmApiKey] = useState('');

  // Live AI Search states
  const [aiEngine, setAiEngine] = useState<'perplexity' | 'openai' | 'claude' | 'gemini'>('perplexity');
  const [aiApiKey, setAiApiKey] = useState('');

  // Generic Provider API states
  const [providerToken, setProviderToken] = useState('');
  const [providerResource, setProviderResource] = useState('');
  const [providerDataset, setProviderDataset] = useState('');
  const [providerApiUrl, setProviderApiUrl] = useState('');
  const [providerWebhookSecret, setProviderWebhookSecret] = useState('');
  const [resourcePreview, setResourcePreview] = useState<{ integrationId: string; resource: string; result: any } | null>(null);
  const [actionDrafts, setActionDrafts] = useState<Record<string, Record<string, string>>>({});
  const [providerRegistry, setProviderRegistry] = useState<Record<string, RegistryProviderMeta>>({});

  const fetchIntegrations = async () => {
    try {
      const res = await fetch('/api/v1/connectors');
      if (res.ok) {
        const data = await res.json();
        setIntegrations(Array.isArray(data) ? data : []);
      }
    } catch (e) {
      console.error('Failed to load integrations', e);
    }
  };

  const fetchProviderRegistry = async () => {
    try {
      const res = await fetch('/api/v1/connectors/registry');
      if (!res.ok) return;
      const data = await res.json();
      const next: Record<string, RegistryProviderMeta> = {};
      for (const item of data.providers || []) next[item.id] = item;
      setProviderRegistry(next);
    } catch {
      // Keep directory visible even if registry metadata is temporarily offline
    }
  };

  // Find active integration(s) for a connector ID
  const getConnectorIntegrations = (connId: ConnectorType): Integration[] => {
    return integrations.filter((integration) => {
      const match =
        integration.provider === connId ||
        (connId === 'google_analytics_4' && (integration.provider as string) === 'google_analytics') ||
        (connId === 'google_analytics' && (integration.provider as string) === 'google_analytics_4');
      return match;
    });
  };

  const getConnectedIntegration = (connId: ConnectorType): Integration | undefined => {
    return getConnectorIntegrations(connId).find(
      (i) => String(i.status || '').toLowerCase() === 'connected',
    );
  };

  const isConnectorConnected = (connId: ConnectorType): boolean => {
    return Boolean(getConnectedIntegration(connId));
  };

  const isEnvReady = (connId: ConnectorType): boolean => {
    return Boolean(providerRegistry[connId]?.env_configured);
  };

  const supportsEnvMode = (connId: ConnectorType): boolean => {
    const def = ALL_CONNECTORS.find((c) => c.id === connId);
    return Boolean(providerRegistry[connId]?.supports_env || def?.supportsEnvDefault);
  };

  const getEnvVarNames = (connId: ConnectorType): string[] => {
    const regVars = providerRegistry[connId]?.env_vars;
    if (regVars && regVars.length > 0) return regVars;
    const def = ALL_CONNECTORS.find((c) => c.id === connId);
    return def?.defaultEnvVars || [`${connId.toUpperCase()}_API_KEY`];
  };

  const getEffectiveCredentialBadge = (connId: ConnectorType, integ?: Integration): { label: string; mode: 'env' | 'byok' | 'oauth2' | 'none' } => {
    const target = integ || getConnectedIntegration(connId);
    if (!target) {
      if (isEnvReady(connId)) return { label: '.ENV READY', mode: 'env' };
      return { label: 'NOT CONNECTED', mode: 'none' };
    }
    const mode = target.settings?.credential_mode || (target.settings?.auth_mode === 'oauth2' ? 'oauth2' : providerRegistry[connId]?.credential_mode);
    if (mode === 'env') return { label: 'SERVER .ENV', mode: 'env' };
    if (mode === 'oauth2' || target.settings?.auth_mode === 'oauth2') return { label: 'OAUTH 2.0', mode: 'oauth2' };
    return { label: 'CUSTOM BYOK', mode: 'byok' };
  };

  // Reset form fields and choose smart default credential mode when switching tabs
  useEffect(() => {
    setProviderToken('');
    setProviderResource('');
    setProviderDataset('');
    setProviderApiUrl('');
    setProviderWebhookSecret('');
    setIsReconfiguring(false);
    setStatusMessage(null);

    const existing = getConnectedIntegration(activeTab);
    if (existing) {
      const existingMode = existing.settings?.credential_mode;
      if (existingMode === 'env' || existingMode === 'byok') {
        setCredentialMode(existingMode);
      } else {
        setCredentialMode(isEnvReady(activeTab) ? 'env' : 'byok');
      }
    } else if (supportsEnvMode(activeTab) && isEnvReady(activeTab)) {
      setCredentialMode('env');
    } else {
      setCredentialMode('byok');
    }
  }, [activeTab, providerRegistry, integrations.length]);

  useEffect(() => {
    if (isOpen) {
      fetchIntegrations();
      fetchProviderRegistry();
      if (targetUrl) {
        setSiteUrl(targetUrl);
        setGscSiteUrl(targetUrl);
      }
      if (initialTab) {
        setActiveTab(initialTab);
      }
      if (notice) {
        const saved = /connected/i.test(notice);
        setStatusMessage(saved ? `✓ ${notice}` : notice);
      }
    }
  }, [isOpen, targetUrl, initialTab, notice]);

  // Listen for Google / Connector OAuth callback from popup window / broadcast
  useEffect(() => {
    const onAuthSuccess = async (provider?: string) => {
      setLoading(false);
      setIsReconfiguring(false);
      setStatusMessage(`✓ Signed in${provider ? ` with ${provider}` : ''}. Connected successfully.`);
      await fetchIntegrations();
      await fetchProviderRegistry();
      onIntegrationAdded?.();
    };

    const handleMessage = async (e: MessageEvent) => {
      if (e.data && (e.data.type === 'GSC_OAUTH_SUCCESS' || e.data.type === 'OAUTH_SUCCESS')) {
        await onAuthSuccess(e.data.provider);
      }
    };

    let bcGsc: BroadcastChannel | null = null;
    let bcConn: BroadcastChannel | null = null;
    try {
      bcGsc = new BroadcastChannel('dristik_gsc_auth');
      bcGsc.onmessage = async () => {
        await onAuthSuccess('Google Search Console');
      };
      bcConn = new BroadcastChannel('dristik_connector_oauth');
      bcConn.onmessage = async (e) => {
        await onAuthSuccess(e.data?.provider);
      };
    } catch (_) {}

    const handleStorage = async (e: StorageEvent) => {
      if ((e.key === 'dristik_gsc_auth_sync' || e.key === 'dristik_connector_oauth_sync') && e.newValue) {
        try {
          const payload = JSON.parse(e.newValue);
          localStorage.removeItem(e.key);
          await onAuthSuccess(payload?.provider);
        } catch (_) {}
      }
    };

    window.addEventListener('message', handleMessage);
    window.addEventListener('storage', handleStorage);
    return () => {
      window.removeEventListener('message', handleMessage);
      window.removeEventListener('storage', handleStorage);
      if (bcGsc) try { bcGsc.close(); } catch (_) {}
      if (bcConn) try { bcConn.close(); } catch (_) {}
    };
  }, []);

  useEffect(() => {
    if (!isOpen) return;
    fetch('/api/v1/connectors/oauth/providers')
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (data) setOauthProviders(data.providers || data);
      })
      .catch(() => {});
  }, [isOpen]);

  const startOauth = (provider: string, params: Record<string, string>) => {
    const ready = oauthProviders[provider];
    if (ready && !ready.configured) {
      setStatusMessage(`Add ${ready.client_id_env} and ${ready.client_secret_env} to backend/.env, then restart the API.`);
      return;
    }
    setLoading(true);
    setStatusMessage('Redirecting to OAuth consent screen in this tab...');
    const query = new URLSearchParams(Object.entries(params).filter(([, value]) => value));
    window.location.assign(`/api/v1/connectors/oauth/${provider}/authorize?${query.toString()}`);
  };

  const handleGoogleOAuth = () => {
    setLoading(true);
    setStatusMessage(null);
    const cleanDomain = (gscSiteUrl || siteUrl || targetUrl || 'example.com')
      .replace('https://', '')
      .replace('http://', '')
      .split('/')[0];
    if (!cleanDomain) {
      setStatusMessage('Enter the site URL before signing in with Google.');
      setLoading(false);
      return;
    }
    const gscReady = oauthProviders['google_search_console'] || oauthProviders['google_analytics_4'];
    if (gscReady && !gscReady.configured) {
      setStatusMessage('Add GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET to backend/.env, then restart the API.');
      setLoading(false);
      return;
    }
    setStatusMessage('Taking you to Google in this tab. Search Console will show as connected when you return.');
    window.location.assign(
      `/api/v1/connectors/oauth/google_search_console/authorize?domain=${encodeURIComponent(cleanDomain)}`,
    );
  };

  const handleConnect = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setStatusMessage(null);

    const effectiveTargetUrl = siteUrl || targetUrl || 'https://example.com';
    const isUsingEnv = supportsEnvMode(activeTab) && credentialMode === 'env';

    let payload: any = {
      provider: activeTab,
      credential_mode: isUsingEnv ? 'env' : 'byok',
      name: `${activeTab.toUpperCase()} (${isUsingEnv ? 'Server .env' : effectiveTargetUrl})`,
      target_url: effectiveTargetUrl,
    };

    if (activeTab === 'google_search_console') {
      payload.provider = 'google_search_console';
      payload.target_url = gscSiteUrl || effectiveTargetUrl;
      payload.credential_mode = gscAuthMode === 'env' ? 'env' : 'byok';
      payload.name = `Google Search Console (${gscAuthMode === 'env' ? 'Server .env' : payload.target_url})`;
      payload.api_key = gscAuthMode === 'env' ? undefined : gscCredentials;
    } else if (activeTab === 'wordpress') {
      payload.target_url = effectiveTargetUrl;
      payload.credential_mode = 'byok';
      payload.username = wpUsername;
      payload.app_password = wpAppPassword;
      payload.api_key = wpPluginKey;
    } else if (activeTab === 'github') {
      payload.repository = ghRepo;
      payload.github_token = isUsingEnv ? undefined : ghToken;
      payload.branch = ghBranch;
      payload.target_url = effectiveTargetUrl || `https://github.com/${ghRepo}`;
      payload.name = `GitHub: ${ghRepo || (isUsingEnv ? 'Server .env' : 'Repo')}`;
    } else if (activeTab === 'shopify') {
      payload.target_url = shopifyUrl || effectiveTargetUrl;
      payload.api_key = isUsingEnv ? undefined : shopifyToken;
      payload.name = `Shopify (${isUsingEnv ? 'Server .env' : payload.target_url})`;
    } else if (activeTab === 'webflow') {
      payload.target_url = webflowSiteId || effectiveTargetUrl;
      payload.api_key = webflowToken;
      payload.credential_mode = 'byok';
    } else if (activeTab === 'google_analytics_4') {
      payload.provider = 'google_analytics_4';
      payload.target_url = effectiveTargetUrl;
      payload.credential_mode = ga4AuthMode === 'env' ? 'env' : 'byok';
      payload.name = `Google Analytics 4 (${ga4AuthMode === 'env' ? 'Server .env' : ga4PropertyId || ga4MeasurementId || effectiveTargetUrl})`;
      if (ga4AuthMode !== 'env') {
        let apiKeyPayload = ga4ApiKey;
        if (apiKeyPayload && apiKeyPayload.trim().startsWith('{')) {
          try {
            const parsed = JSON.parse(apiKeyPayload);
            if (ga4PropertyId && !parsed.property_id) parsed.property_id = ga4PropertyId.trim();
            if (ga4MeasurementId && !parsed.measurement_id) parsed.measurement_id = ga4MeasurementId.trim();
            apiKeyPayload = JSON.stringify(parsed);
          } catch {
            // keep original
          }
        } else if (!apiKeyPayload && (ga4PropertyId || ga4MeasurementId)) {
          apiKeyPayload = JSON.stringify({
            property_id: ga4PropertyId.trim(),
            measurement_id: ga4MeasurementId.trim(),
          });
        }
        payload.api_key = apiKeyPayload;
      }
    } else if (activeTab === 'crm') {
      payload.provider = 'crm';
      payload.target_url = effectiveTargetUrl;
      payload.name = `CRM: ${crmPlatform.toUpperCase()} (${isUsingEnv ? 'Server .env' : 'BYOK'})`;
      payload.api_key = isUsingEnv ? undefined : crmApiKey;
    } else if (activeTab === 'dataforseo') {
      payload.provider = 'dataforseo';
      payload.target_url = effectiveTargetUrl;
      payload.credential_mode = isUsingEnv ? 'env' : 'byok';
      payload.name = isUsingEnv
        ? `DataForSEO (Server .env)`
        : `DataForSEO (${dfsLogin || effectiveTargetUrl})`;
      payload.username = isUsingEnv ? undefined : dfsLogin;
      payload.api_key = isUsingEnv ? undefined : dfsPassword;
      payload.app_password = isUsingEnv ? undefined : dfsPassword;
    } else if (activeTab === 'live_ai_search') {
      payload.provider = 'live_ai_search';
      payload.target_url = effectiveTargetUrl;
      payload.credential_mode = isUsingEnv ? 'env' : 'byok';
      payload.name = isUsingEnv
        ? `Live AI Citations (Server .env)`
        : `Live AI Citations (${aiEngine.toUpperCase()} BYOK)`;
      payload.api_key = isUsingEnv ? undefined : aiApiKey;
    } else if (activeTab === 'crux') {
      payload.provider = 'crux';
      payload.target_url = effectiveTargetUrl;
      payload.credential_mode = isUsingEnv ? 'env' : 'byok';
      payload.name = isUsingEnv
        ? `Google CrUX (Server .env)`
        : `Google CrUX (${effectiveTargetUrl} BYOK)`;
      payload.api_key = isUsingEnv ? undefined : cruxApiKey;
    } else if (['framer', 'wix'].includes(activeTab)) {
      setStatusMessage('This provider is listed for visibility, but its approved API capability is not configured yet. No connection was saved.');
      setLoading(false);
      return;
    } else if (
      [
        'sanity',
        'openai_search',
        'perplexity',
        'claude',
        'gemini',
        'linkedin',
        'x',
        'tiktok',
        'instagram',
        'whatsapp_business',
        'telegram',
        'slack',
        'hubspot',
        'salesforce',
        'stripe',
      ].includes(activeTab)
    ) {
      payload.credential_mode = isUsingEnv ? 'env' : 'byok';
      payload.api_key = isUsingEnv ? undefined : providerToken;
      payload.access_token = isUsingEnv ? undefined : providerToken;
      payload.webhook_secret = providerWebhookSecret || undefined;
      payload.api_url = providerApiUrl || undefined;
      payload.repository = providerResource || undefined;
      payload.branch = providerDataset || undefined;
      if (activeTab === 'slack' || activeTab === 'instagram') payload.account_id = providerResource || undefined;
      payload.target_url =
        providerApiUrl ||
        effectiveTargetUrl ||
        ({
          sanity: 'https://api.sanity.io',
          openai_search: 'https://api.openai.com',
          perplexity: 'https://api.perplexity.ai',
          claude: 'https://api.anthropic.com',
          gemini: 'https://generativelanguage.googleapis.com',
          linkedin: 'https://api.linkedin.com',
          x: 'https://api.x.com',
          tiktok: 'https://open.tiktokapis.com',
          instagram: 'https://graph.facebook.com',
          whatsapp_business: 'https://graph.facebook.com',
          telegram: 'https://api.telegram.org',
          slack: 'https://slack.com',
          hubspot: 'https://api.hubapi.com',
          salesforce: providerApiUrl || '',
          stripe: 'https://api.stripe.com',
        } as Record<string, string>)[activeTab] ||
        '';
      payload.name = `${activeTab.toUpperCase()} (${isUsingEnv ? 'Server .env' : 'BYOK'})`;
      if (activeTab === 'salesforce') payload.api_url = providerApiUrl;
    } else {
      payload.target_url = effectiveTargetUrl;
    }

    try {
      const existing = getConnectorIntegrations(payload.provider)[0];
      const endpoint = existing
        ? `/api/v1/connectors/${existing.integration_id}/credentials`
        : '/api/v1/connectors/connect';
      const res = await fetch(endpoint, {
        method: existing ? 'PUT' : 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (res.ok && data.success) {
        setStatusMessage(`✓ ${data.message || data.health?.message || 'Connected successfully'}`);
        setIsReconfiguring(false);
        await fetchIntegrations();
        await fetchProviderRegistry();
        onIntegrationAdded?.();
      } else {
        const detail = data.health?.message || data.detail || data.message || 'The connector was not saved.';
        setStatusMessage(typeof detail === 'string' ? detail : JSON.stringify(detail));
        await fetchIntegrations();
        await fetchProviderRegistry();
      }
    } catch (err: any) {
      setStatusMessage(`Connection failed: ${err.message}`);
    } finally {
      setLoading(false);
    }
  };

  const handleDisconnect = async (integrationId: string) => {
    setLoading(true);
    try {
      const res = await fetch(`/api/v1/connectors/${integrationId}`, { method: 'DELETE' });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        setStatusMessage(data.detail || 'Disconnect failed.');
        return;
      }
      setStatusMessage('Disconnected and removed local connection.');
      setIsReconfiguring(false);
      await fetchIntegrations();
      await fetchProviderRegistry();
    } catch {
      setStatusMessage('Disconnect failed: network error.');
    } finally {
      setLoading(false);
    }
  };

  const handleConnectorAction = async (integrationId: string, action: 'test' | 'reconnect' | 'refresh' | 'revoke') => {
    setLoading(true);
    try {
      const route =
        action === 'test'
          ? `/api/v1/connectors/${integrationId}/health`
          : `/api/v1/connectors/${integrationId}/${action}`;
      const res = await fetch(route, { method: action === 'test' ? 'GET' : 'POST' });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setStatusMessage(data.detail || `${action} failed.`);
      } else if (action === 'test') {
        setStatusMessage(
          data.authenticated
            ? `✓ Live provider handshake passed: ${data.message || 'authenticated'}`
            : `Connection check failed: ${data.message || data.status || 'not authenticated'}`,
        );
      } else {
        setStatusMessage(data.message || (data.success ? `✓ ${action} completed.` : `${action} did not complete.`));
      }
      await fetchIntegrations();
      await fetchProviderRegistry();
    } catch {
      setStatusMessage(`${action} failed: network error.`);
    } finally {
      setLoading(false);
    }
  };

  const handleReadResource = async (integrationId: string, resource: string) => {
    setLoading(true);
    setResourcePreview(null);
    try {
      const res = await fetch(`/api/v1/connectors/${integrationId}/resources/${encodeURIComponent(resource)}?limit=5`);
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setStatusMessage(data.detail || `Could not read ${resource}.`);
        return;
      }
      setResourcePreview({ integrationId, resource, result: data });
      setStatusMessage(
        data.status === 'LIVE_DATA'
          ? `✓ Read ${data.resource_count ?? 0} live ${resource} records.`
          : data.message || `Resource status: ${data.status || 'unavailable'}`,
      );
    } catch {
      setStatusMessage(`Could not read ${resource}: network error.`);
    } finally {
      setLoading(false);
    }
  };

  const setActionDraftField = (integrationId: string, field: string, value: string) => {
    setActionDrafts((current) => ({
      ...current,
      [integrationId]: { ...(current[integrationId] || {}), [field]: value },
    }));
  };

  const handleProviderAction = async (integrationId: string, action: string, payload: Record<string, string>) => {
    const approved = window.confirm(`Dristik will send the "${action}" action to the connected provider. Continue?`);
    if (!approved) return;
    setLoading(true);
    try {
      const key =
        typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
          ? crypto.randomUUID()
          : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
      const res = await fetch(`/api/v1/connectors/${integrationId}/actions`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action, idempotency_key: key, approval_confirmed: true, payload }),
      });
      const data = await res.json().catch(() => ({}));
      const result = data.result || data.detail || data;
      if (!res.ok) {
        setStatusMessage(typeof result === 'string' ? result : JSON.stringify(result));
      } else {
        setResourcePreview({ integrationId, resource: `action: ${action}`, result });
        setStatusMessage(
          result.status === 'SUCCEEDED'
            ? `✓ Provider accepted ${action}.`
            : result.message || `${action}: ${result.status || 'unverified'}`,
        );
      }
      await fetchIntegrations();
      await fetchProviderRegistry();
    } catch {
      setStatusMessage(`Action "${action}" failed at the network layer. Check the provider before retrying.`);
    } finally {
      setLoading(false);
    }
  };

  // Telemetry counts
  const connectedProviderCount = useMemo(
    () => ALL_CONNECTORS.filter((c) => isConnectorConnected(c.id)).length,
    [integrations],
  );

  const envReadyProviderCount = useMemo(
    () => ALL_CONNECTORS.filter((c) => isEnvReady(c.id)).length,
    [providerRegistry],
  );

  const filteredConnectors = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return ALL_CONNECTORS.filter((c) => {
      if (categoryFilter === 'CONNECTED' && !isConnectorConnected(c.id)) return false;
      if (categoryFilter !== 'ALL' && categoryFilter !== 'CONNECTED' && c.category !== categoryFilter) return false;
      if (
        q &&
        !c.label.toLowerCase().includes(q) &&
        !c.desc.toLowerCase().includes(q) &&
        !c.tag.toLowerCase().includes(q) &&
        !c.id.toLowerCase().includes(q)
      ) {
        return false;
      }
      return true;
    });
  }, [categoryFilter, searchQuery, integrations]);

  const activeDef = useMemo(
    () => ALL_CONNECTORS.find((c) => c.id === activeTab) || ALL_CONNECTORS[0],
    [activeTab],
  );
  const activeIntegration = getConnectedIntegration(activeTab);
  const activeAnyIntegration = getConnectorIntegrations(activeTab)[0];
  const activeBadge = getEffectiveCredentialBadge(activeTab, activeIntegration);
  const activeEnvConfigured = isEnvReady(activeTab);
  const activeEnvVars = getEnvVarNames(activeTab);
  const activeSupportsEnv = supportsEnvMode(activeTab);

  if (!isOpen) return null;

  const renderCredentialSourceSelector = () => {
    if (!activeSupportsEnv) return null;
    return (
      <div className="space-y-2.5">
        <div className="flex items-center justify-between">
          <label className="text-xs font-semibold text-ink uppercase tracking-wider">
            Choose Credential Option
          </label>
          <span className="text-[11px] font-mono text-ink-500">
            Active choice: <strong className="text-ink">{credentialMode === 'env' ? 'Platform Server .env' : 'Bring Your Own Key (BYOK)'}</strong>
          </span>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          {/* Option 1: Platform Environment (.env) */}
          <button
            type="button"
            onClick={() => setCredentialMode('env')}
            className={`p-3.5 rounded-xl border text-left transition flex flex-col justify-between gap-2 cursor-pointer ${
              credentialMode === 'env'
                ? 'bg-pine/[0.06] border-pine ring-1 ring-pine/30 shadow-xs'
                : 'bg-paper-50 border-line hover:border-ink-400'
            }`}
          >
            <div className="flex items-center justify-between w-full">
              <div className="flex items-center gap-2">
                <span
                  className={`w-3.5 h-3.5 rounded-full border flex items-center justify-center ${
                    credentialMode === 'env' ? 'border-pine bg-pine text-white' : 'border-ink-400'
                  }`}
                >
                  {credentialMode === 'env' && <span className="w-1.5 h-1.5 rounded-full bg-white" />}
                </span>
                <span className="text-xs font-bold text-ink">Use Platform .env</span>
              </div>
              {activeEnvConfigured ? (
                <span className="text-[10px] font-mono font-bold px-2 py-0.5 rounded-full bg-good/15 text-good border border-good/30">
                  ● .ENV DETECTED
                </span>
              ) : (
                <span className="text-[10px] font-mono px-2 py-0.5 rounded-full bg-warn/15 text-warn border border-warn/30">
                  NOT IN .ENV
                </span>
              )}
            </div>
            <p className="text-[11px] text-ink-500 leading-relaxed">
              Authenticate directly using server environment variables ({activeEnvVars.join(', ')}) without typing keys in the browser.
            </p>
          </button>

          {/* Option 2: Bring Your Own Key (BYOK) */}
          <button
            type="button"
            onClick={() => setCredentialMode('byok')}
            className={`p-3.5 rounded-xl border text-left transition flex flex-col justify-between gap-2 cursor-pointer ${
              credentialMode === 'byok'
                ? 'bg-paper-100 border-ink ring-1 ring-ink/20 shadow-xs'
                : 'bg-paper-50 border-line hover:border-ink-400'
            }`}
          >
            <div className="flex items-center justify-between w-full">
              <div className="flex items-center gap-2">
                <span
                  className={`w-3.5 h-3.5 rounded-full border flex items-center justify-center ${
                    credentialMode === 'byok' ? 'border-ink bg-ink text-paper-50' : 'border-ink-400'
                  }`}
                >
                  {credentialMode === 'byok' && <span className="w-1.5 h-1.5 rounded-full bg-paper-50" />}
                </span>
                <span className="text-xs font-bold text-ink">Bring Your Own Key (BYOK)</span>
              </div>
              <span className="text-[10px] font-mono px-2 py-0.5 rounded-full bg-paper-200 text-ink-700 border border-line font-semibold">
                CUSTOM KEY
              </span>
            </div>
            <p className="text-[11px] text-ink-500 leading-relaxed">
              Provide dedicated workspace credentials encrypted with AES-GCM. Strictly uses your key and never falls back to .env.
            </p>
          </button>
        </div>
      </div>
    );
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-5 scrim">
      <div className="relative w-full max-w-6xl sheet border border-line rounded-2xl shadow-2xl overflow-hidden flex flex-col max-h-[94vh] bg-paper">
        {/* ─────────────────────────────────────────────────────────────
            ZONE 1: TOP EXECUTIVE TELEMETRY HEADER & FILTER BAR
            ───────────────────────────────────────────────────────────── */}
        <div className="px-6 py-4 border-b border-line bg-paper-50 space-y-3.5">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex items-center gap-3.5">
              <div className="w-11 h-11 rounded-xl bg-pine/10 border border-pine/20 flex items-center justify-center text-pine shadow-2xs">
                <svg className="w-5 h-5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    strokeWidth={2}
                    d="M13.828 10.172a4 4 0 00-5.656 0l-4 4a4 4 0 105.656 5.656l1.102-1.101m-.758-4.899a4 4 0 005.656 0l4-4a4 4 0 00-5.656-5.656l-1.1 1.1"
                  />
                </svg>
              </div>
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="text-lg font-semibold text-ink tracking-tight">
                    Connectors & Data Intelligence Studio
                  </h2>
                  <span className="inline-flex items-center gap-1.5 text-[11px] font-mono font-bold px-2.5 py-0.5 rounded-full bg-good/15 text-good border border-good/30">
                    <span className="w-2 h-2 rounded-full bg-good animate-pulse" />
                    {connectedProviderCount} Connected
                  </span>
                  <span className="inline-flex items-center gap-1 text-[11px] font-mono font-semibold px-2.5 py-0.5 rounded-full bg-pine/10 text-pine border border-pine/20">
                    ◆ {envReadyProviderCount} Server .env Ready
                  </span>
                  <span className="text-[11px] font-mono px-2 py-0.5 rounded-full bg-paper-200 text-ink-600 border border-line">
                    {ALL_CONNECTORS.length} Total Providers
                  </span>
                </div>
                <p className="text-xs text-ink-500 mt-0.5">
                  Manage live SEO search indexes (DataForSEO, GSC), visitor telemetry (GA4, CrUX), AI answer engine citations, CRM revenue, and CMS remediation.
                </p>
              </div>
            </div>

            <div className="flex items-center gap-2">
              <div className="inline-flex rounded-xl border border-line bg-paper-100 p-1">
                <button
                  type="button"
                  onClick={() => setStudioView('studio')}
                  className={`px-3 py-1 text-xs font-semibold rounded-lg transition ${
                    studioView === 'studio'
                      ? 'bg-paper-50 text-ink shadow-2xs border border-line'
                      : 'text-ink-500 hover:text-ink'
                  }`}
                >
                  Connector Studio
                </button>
                <button
                  type="button"
                  onClick={() => setStudioView('active_list')}
                  className={`px-3 py-1 text-xs font-semibold rounded-lg transition ${
                    studioView === 'active_list'
                      ? 'bg-paper-50 text-ink shadow-2xs border border-line'
                      : 'text-ink-500 hover:text-ink'
                  }`}
                >
                  Active Connections ({integrations.length})
                </button>
              </div>

              <button
                type="button"
                onClick={() => {
                  fetchIntegrations();
                  fetchProviderRegistry();
                }}
                className="px-3 py-1.5 rounded-xl border border-line bg-paper-50 hover:bg-paper-100 text-xs font-medium text-ink-700 transition"
              >
                Refresh
              </button>

              <button
                type="button"
                onClick={onClose}
                aria-label="Close connectors studio"
                className="text-ink-500 hover:text-ink p-1.5 rounded-xl border border-line bg-paper-50 hover:bg-paper-100 transition"
              >
                ✕
              </button>
            </div>
          </div>

          {/* Search & Category Filter Strip */}
          {studioView === 'studio' && (
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-3 pt-1">
              <div className="flex items-center gap-1.5 overflow-x-auto pb-1 md:pb-0">
                {(
                  [
                    { id: 'ALL', label: `All (${ALL_CONNECTORS.length})` },
                    { id: 'CONNECTED', label: `Connected (${connectedProviderCount})` },
                    { id: 'ANALYTICS', label: 'Search & SEO' },
                    { id: 'GEO', label: 'AI Citations' },
                    { id: 'CRM', label: 'CRM & Revenue' },
                    { id: 'CMS', label: 'CMS & Code' },
                    { id: 'SOCIAL', label: 'Social' },
                    { id: 'MESSAGING', label: 'Messaging' },
                  ] as const
                ).map((cat) => (
                  <button
                    key={cat.id}
                    type="button"
                    onClick={() => setCategoryFilter(cat.id)}
                    className={`text-xs px-3 py-1 rounded-full font-medium whitespace-nowrap transition cursor-pointer ${
                      categoryFilter === cat.id
                        ? 'bg-ink text-paper-50 font-semibold shadow-2xs'
                        : 'bg-paper-100 text-ink-600 hover:bg-paper-200 hover:text-ink'
                    }`}
                  >
                    {cat.label}
                  </button>
                ))}
              </div>

              <div className="relative w-full md:w-64 shrink-0">
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Search connectors (e.g. DataForSEO, GSC)..."
                  className="w-full bg-paper-100 border border-line rounded-xl px-3 py-1.5 text-xs text-ink placeholder:text-ink-400 focus:outline-none focus:border-pine"
                />
                {searchQuery && (
                  <button
                    type="button"
                    onClick={() => setSearchQuery('')}
                    className="absolute right-2.5 top-1.5 text-xs text-ink-400 hover:text-ink"
                  >
                    ✕
                  </button>
                )}
              </div>
            </div>
          )}
        </div>

        {/* ─────────────────────────────────────────────────────────────
            ZONE 2 & 3: MASTER-DETAIL WORKSPACE OR ACTIVE CONNECTIONS VIEW
            ───────────────────────────────────────────────────────────── */}
        {studioView === 'active_list' ? (
          <div className="flex-1 overflow-y-auto p-6 space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-base font-semibold text-ink">Active & Configured Workspace Connections</h3>
                <p className="text-xs text-ink-500">
                  Inspect live provider handshakes, credential sources (.env vs BYOK vs OAuth), and read live records.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setStudioView('studio')}
                className="btn-secondary text-xs px-3 py-1.5"
              >
                ← Back to Connector Studio
              </button>
            </div>

            {integrations.length === 0 ? (
              <div className="p-12 text-center bg-paper-50 rounded-2xl border border-line space-y-3">
                <div className="text-sm font-semibold text-ink">No workspace connectors saved yet</div>
                <p className="text-xs text-ink-500 max-w-md mx-auto">
                  Select any provider in the Connector Studio to connect with 1-click Server .env credentials, OAuth 2.0, or Bring Your Own Key (BYOK).
                </p>
                <button
                  type="button"
                  onClick={() => setStudioView('studio')}
                  className="btn-primary text-xs px-4 py-2"
                >
                  Open Connector Studio
                </button>
              </div>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {integrations.map((integ) => {
                  const isConn = String(integ.status).toLowerCase() === 'connected';
                  const credBadge = getEffectiveCredentialBadge(integ.provider, integ);
                  return (
                    <div
                      key={integ.integration_id}
                      className={`p-5 rounded-2xl border transition space-y-3 shadow-2xs ${
                        isConn ? 'bg-good/[0.03] border-good/40' : 'bg-paper-50 border-line'
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="space-y-1 min-w-0">
                          <div className="flex items-center gap-2">
                            <span
                              className={`w-2.5 h-2.5 rounded-full shrink-0 ${
                                isConn ? 'bg-good shadow-[0_0_8px_rgba(52,199,89,0.8)]' : 'bg-warn'
                              }`}
                            />
                            <span className="text-sm font-bold text-ink truncate">{integ.name}</span>
                          </div>
                          <div className="text-xs text-ink-500 font-mono truncate">
                            {integ.target_url || integ.repository || 'Global Workspace Integration'}
                          </div>
                        </div>

                        <div className="flex flex-col items-end gap-1 shrink-0">
                          <span
                            className={`text-[10px] font-mono font-bold px-2.5 py-0.5 rounded-full border ${
                              isConn
                                ? 'bg-good/15 text-good border-good/30'
                                : 'bg-warn/15 text-warn border-warn/30'
                            }`}
                          >
                            {isConn ? '● CONNECTED' : String(integ.status).toUpperCase()}
                          </span>
                          <span className="text-[10px] font-mono font-semibold px-2 py-0.5 rounded-full bg-paper-200 text-ink-700 border border-line">
                            {credBadge.label}
                          </span>
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center justify-between gap-2 pt-3 border-t border-line/60 text-xs">
                        <button
                          type="button"
                          onClick={() => {
                            setActiveTab(integ.provider);
                            setStudioView('studio');
                          }}
                          className="text-pine font-semibold hover:underline"
                        >
                          Open in Studio →
                        </button>
                        <div className="flex flex-wrap items-center gap-2">
                          <button
                            type="button"
                            disabled={loading}
                            onClick={() => handleConnectorAction(integ.integration_id, 'test')}
                            className="px-2.5 py-1 rounded-lg border border-line bg-paper-50 hover:bg-paper-100 text-ink-700 font-medium"
                          >
                            Verify Handshake
                          </button>
                          <button
                            type="button"
                            disabled={loading}
                            onClick={() => handleDisconnect(integ.integration_id)}
                            className="px-2.5 py-1 rounded-lg border border-bad/30 bg-bad/5 hover:bg-bad/10 text-bad font-medium"
                          >
                            Disconnect
                          </button>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        ) : (
          <div className="flex-1 overflow-hidden grid grid-cols-1 md:grid-cols-12">
            {/* ─────────────────────────────────────────────────────────────
                ZONE 2 (LEFT): SEARCHABLE PROVIDER DIRECTORY SIDEBAR
                ───────────────────────────────────────────────────────────── */}
            <div className="md:col-span-4 lg:col-span-4 border-r border-line overflow-y-auto p-3.5 space-y-1.5 bg-paper-100/50 max-h-[72vh]">
              {filteredConnectors.length === 0 ? (
                <div className="p-8 text-center text-xs text-ink-500">
                  No connectors match &ldquo;{searchQuery}&rdquo; in this category.
                </div>
              ) : (
                filteredConnectors.map((item) => {
                  const connectedInteg = getConnectedIntegration(item.id);
                  const connected = Boolean(connectedInteg);
                  const envAvailable = isEnvReady(item.id);
                  const badge = getEffectiveCredentialBadge(item.id, connectedInteg);
                  const isSelected = activeTab === item.id;

                  return (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => setActiveTab(item.id)}
                      className={`w-full flex items-center justify-between gap-3 p-3 rounded-xl border text-left transition cursor-pointer ${
                        isSelected
                          ? 'bg-paper-50 border-ink shadow-sm ring-1 ring-ink/15'
                          : connected
                          ? 'bg-good/[0.04] border-good/30 hover:border-good/60'
                          : 'bg-paper-50/70 border-line/80 hover:bg-paper-50 hover:border-ink-400'
                      }`}
                    >
                      <div className="flex items-center gap-3 min-w-0">
                        <div
                          className={`w-9 h-9 rounded-lg border flex items-center justify-center font-mono text-xs font-bold shrink-0 ${
                            connected
                              ? 'bg-good/15 border-good/30 text-good'
                              : isSelected
                              ? 'bg-ink text-paper-50 border-ink'
                              : 'bg-paper-200 border-line text-ink-700'
                          }`}
                        >
                          {item.icon}
                        </div>
                        <div className="min-w-0">
                          <div className="flex items-center gap-1.5">
                            <span className="text-xs font-bold text-ink truncate">{item.label}</span>
                          </div>
                          <p className="text-[11px] text-ink-500 truncate mt-0.5">{item.desc}</p>
                        </div>
                      </div>

                      <div className="flex flex-col items-end gap-1 shrink-0">
                        {connected ? (
                          <>
                            <span className="inline-flex items-center gap-1 text-[10px] font-mono font-bold px-2 py-0.5 rounded-full bg-good/15 text-good border border-good/30">
                              <span className="w-1.5 h-1.5 rounded-full bg-good" />
                              CONNECTED
                            </span>
                            <span className="text-[9px] font-mono font-semibold text-ink-500">
                              {badge.label}
                            </span>
                          </>
                        ) : envAvailable ? (
                          <span className="inline-flex items-center gap-1 text-[10px] font-mono font-semibold px-2 py-0.5 rounded-full bg-pine/10 text-pine border border-pine/25">
                            ◆ .ENV READY
                          </span>
                        ) : (
                          <span className="text-[10px] font-mono text-ink-400">
                            {providerRegistry[item.id]?.implementation_status === 'adapter_required'
                              ? 'GATED'
                              : 'CONFIGURE'}
                          </span>
                        )}
                      </div>
                    </button>
                  );
                })
              )}
            </div>

            {/* ─────────────────────────────────────────────────────────────
                ZONE 3 (RIGHT): INSPECTOR & CONNECTION CONTROL STUDIO
                ───────────────────────────────────────────────────────────── */}
            <div className="md:col-span-8 lg:col-span-8 overflow-y-auto p-6 space-y-6 max-h-[72vh] bg-paper-50">
              {/* Studio Provider Header */}
              <div className="flex flex-wrap items-start justify-between gap-4 pb-4 border-b border-line">
                <div className="flex items-center gap-3.5">
                  <div
                    className={`w-12 h-12 rounded-2xl border flex items-center justify-center font-mono text-base font-bold shadow-2xs ${
                      activeIntegration
                        ? 'bg-good/15 border-good/30 text-good'
                        : 'bg-paper-200 border-line text-ink'
                    }`}
                  >
                    {activeDef.icon}
                  </div>
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="text-xl font-bold text-ink tracking-tight">{activeDef.label}</h3>
                      <span className="text-[10px] font-mono uppercase px-2 py-0.5 rounded-full bg-paper-200 text-ink-700 border border-line font-semibold">
                        {activeDef.tag}
                      </span>
                      {activeIntegration ? (
                        <span className="inline-flex items-center gap-1.5 text-xs font-mono font-bold px-3 py-0.5 rounded-full bg-good/15 text-good border border-good/30">
                          <span className="w-2 h-2 rounded-full bg-good animate-pulse" />
                          CONNECTED · {activeBadge.label}
                        </span>
                      ) : activeEnvConfigured ? (
                        <span className="inline-flex items-center gap-1 text-xs font-mono font-semibold px-3 py-0.5 rounded-full bg-pine/10 text-pine border border-pine/25">
                          ◆ SERVER .ENV READY
                        </span>
                      ) : (
                        <span className="text-xs font-mono px-2.5 py-0.5 rounded-full bg-paper-200 text-ink-500 border border-line">
                          NOT CONNECTED
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-ink-500 mt-1">{activeDef.desc}</p>
                  </div>
                </div>

                {providerRegistry[activeTab]?.docs_url && (
                  <a
                    href={providerRegistry[activeTab]?.docs_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-xs font-mono text-pine hover:underline shrink-0"
                  >
                    Provider API Docs ↗
                  </a>
                )}
              </div>

              {/* Status Banner Feedback */}
              {statusMessage && (
                <div
                  className={`p-3.5 rounded-xl text-xs font-mono border flex items-center justify-between gap-3 ${
                    statusMessage.startsWith('✓')
                      ? 'bg-good/10 border-good/30 text-good font-semibold'
                      : 'bg-warn/10 border-warn/30 text-ink-800'
                  }`}
                >
                  <span>{statusMessage}</span>
                  <button
                    type="button"
                    onClick={() => setStatusMessage(null)}
                    className="text-ink-400 hover:text-ink shrink-0"
                  >
                    ✕
                  </button>
                </div>
              )}

              {/* ─────────────────────────────────────────────────────────────
                  STATE A: CONNECTED HERO CARD (Shown whenever connected!)
                  ───────────────────────────────────────────────────────────── */}
              {activeIntegration && (
                <div className="rounded-2xl border-2 border-good/40 bg-good/[0.04] p-5 space-y-4 shadow-sm">
                  <div className="flex flex-wrap items-start justify-between gap-4">
                    <div className="space-y-1">
                      <div className="flex items-center gap-2">
                        <span className="inline-flex items-center justify-center w-6 h-6 rounded-full bg-good text-white text-xs font-bold">
                          ✓
                        </span>
                        <h4 className="text-base font-bold text-ink">
                          {activeDef.label} is Connected & Active
                        </h4>
                      </div>
                      <p className="text-xs text-ink-600 pl-8">
                        Dristik is authorized to stream live telemetry and execute verified operations with this integration.
                      </p>
                    </div>

                    <div className="flex items-center gap-2">
                      <span className="text-xs font-mono font-bold px-3 py-1 rounded-xl bg-paper-50 border border-good/40 text-good shadow-2xs">
                        Source: {activeBadge.label}
                      </span>
                    </div>
                  </div>

                  {/* Connection Metadata Grid */}
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-2">
                    <div className="p-3 rounded-xl bg-paper-50 border border-line/80">
                      <span className="text-[10px] font-mono uppercase text-ink-500 block">Integration Name</span>
                      <span className="text-xs font-semibold text-ink mt-0.5 block truncate">
                        {activeIntegration.name}
                      </span>
                    </div>
                    <div className="p-3 rounded-xl bg-paper-50 border border-line/80">
                      <span className="text-[10px] font-mono uppercase text-ink-500 block">Target Domain / Resource</span>
                      <span className="text-xs font-mono font-semibold text-ink mt-0.5 block truncate">
                        {activeIntegration.target_url || activeIntegration.repository || 'Global Workspace'}
                      </span>
                    </div>
                    <div className="p-3 rounded-xl bg-paper-50 border border-line/80">
                      <span className="text-[10px] font-mono uppercase text-ink-500 block">Credential Mode</span>
                      <span className="text-xs font-mono font-bold text-pine mt-0.5 block">
                        {activeBadge.mode === 'env'
                          ? 'Platform Server .env'
                          : activeBadge.mode === 'oauth2'
                          ? 'OAuth 2.0 Consent'
                          : 'Bring Your Own Key (BYOK)'}
                      </span>
                    </div>
                  </div>

                  {/* Live Resource Read Buttons (HubSpot / Salesforce / Stripe / Sanity) */}
                  {(({
                    hubspot: ['contacts', 'companies', 'deals'],
                    salesforce: ['accounts', 'leads', 'opportunities', 'campaigns'],
                    stripe: ['customers', 'subscriptions', 'payment_intents'],
                    sanity: ['documents'],
                  } as Record<string, string[]>)[activeIntegration.provider] || []).length > 0 && (
                    <div className="pt-2 space-y-1.5">
                      <span className="text-[10px] font-mono uppercase text-ink-500 block font-semibold">
                        Inspect Live Provider Records
                      </span>
                      <div className="flex flex-wrap gap-2">
                        {(({
                          hubspot: ['contacts', 'companies', 'deals'],
                          salesforce: ['accounts', 'leads', 'opportunities', 'campaigns'],
                          stripe: ['customers', 'subscriptions', 'payment_intents'],
                          sanity: ['documents'],
                        } as Record<string, string[]>)[activeIntegration.provider] || []).map((resource) => (
                          <button
                            key={resource}
                            type="button"
                            disabled={loading}
                            onClick={() => handleReadResource(activeIntegration.integration_id, resource)}
                            className="rounded-lg border border-line bg-paper-50 px-3 py-1.5 text-xs font-medium text-ink-700 hover:bg-paper-100 disabled:opacity-40 transition cursor-pointer"
                          >
                            Read {resource.replace('_', ' ')}
                          </button>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* Confirmed Write Actions (Telegram / Slack / X / WhatsApp / Instagram) */}
                  {['telegram', 'slack', 'x', 'whatsapp_business', 'instagram'].includes(activeIntegration.provider) && (
                    <div className="rounded-xl border border-line bg-paper-50 p-3.5 space-y-2.5">
                      <div className="text-[10px] uppercase tracking-wide font-semibold text-ink-500">
                        Explicitly Confirmed Provider Action
                      </div>
                      {activeIntegration.provider === 'telegram' && (
                        <div className="space-y-2">
                          <input
                            value={actionDrafts[activeIntegration.integration_id]?.chat_id || ''}
                            onChange={(e) => setActionDraftField(activeIntegration.integration_id, 'chat_id', e.target.value)}
                            placeholder="Telegram chat ID"
                            className="w-full rounded-lg border border-line bg-paper-100 px-3 py-1.5 text-xs text-ink"
                          />
                          <textarea
                            value={actionDrafts[activeIntegration.integration_id]?.text || ''}
                            onChange={(e) => setActionDraftField(activeIntegration.integration_id, 'text', e.target.value)}
                            placeholder="Message text"
                            rows={2}
                            className="w-full rounded-lg border border-line bg-paper-100 px-3 py-1.5 text-xs text-ink"
                          />
                          <button
                            type="button"
                            disabled={
                              loading ||
                              !actionDrafts[activeIntegration.integration_id]?.chat_id ||
                              !actionDrafts[activeIntegration.integration_id]?.text
                            }
                            onClick={() =>
                              handleProviderAction(activeIntegration.integration_id, 'send_message', {
                                chat_id: actionDrafts[activeIntegration.integration_id]?.chat_id || '',
                                text: actionDrafts[activeIntegration.integration_id]?.text || '',
                              })
                            }
                            className="btn-secondary text-xs px-3 py-1.5"
                          >
                            Send Telegram Message…
                          </button>
                        </div>
                      )}
                      {activeIntegration.provider === 'slack' && (
                        <div className="space-y-2">
                          <input
                            value={actionDrafts[activeIntegration.integration_id]?.channel || ''}
                            onChange={(e) => setActionDraftField(activeIntegration.integration_id, 'channel', e.target.value)}
                            placeholder="Slack channel ID"
                            className="w-full rounded-lg border border-line bg-paper-100 px-3 py-1.5 text-xs text-ink"
                          />
                          <textarea
                            value={actionDrafts[activeIntegration.integration_id]?.text || ''}
                            onChange={(e) => setActionDraftField(activeIntegration.integration_id, 'text', e.target.value)}
                            placeholder="Message text"
                            rows={2}
                            className="w-full rounded-lg border border-line bg-paper-100 px-3 py-1.5 text-xs text-ink"
                          />
                          <button
                            type="button"
                            disabled={
                              loading ||
                              !actionDrafts[activeIntegration.integration_id]?.channel ||
                              !actionDrafts[activeIntegration.integration_id]?.text
                            }
                            onClick={() =>
                              handleProviderAction(activeIntegration.integration_id, 'post_message', {
                                channel: actionDrafts[activeIntegration.integration_id]?.channel || '',
                                text: actionDrafts[activeIntegration.integration_id]?.text || '',
                              })
                            }
                            className="btn-secondary text-xs px-3 py-1.5"
                          >
                            Post Slack Message…
                          </button>
                        </div>
                      )}
                      {activeIntegration.provider === 'x' && (
                        <div className="space-y-2">
                          <textarea
                            value={actionDrafts[activeIntegration.integration_id]?.text || ''}
                            onChange={(e) => setActionDraftField(activeIntegration.integration_id, 'text', e.target.value)}
                            placeholder="Post text"
                            rows={2}
                            className="w-full rounded-lg border border-line bg-paper-100 px-3 py-1.5 text-xs text-ink"
                          />
                          <button
                            type="button"
                            disabled={loading || !actionDrafts[activeIntegration.integration_id]?.text}
                            onClick={() =>
                              handleProviderAction(activeIntegration.integration_id, 'publish_post', {
                                text: actionDrafts[activeIntegration.integration_id]?.text || '',
                              })
                            }
                            className="btn-secondary text-xs px-3 py-1.5"
                          >
                            Publish on X…
                          </button>
                        </div>
                      )}
                      {activeIntegration.provider === 'whatsapp_business' && (
                        <div className="space-y-2">
                          <input
                            value={actionDrafts[activeIntegration.integration_id]?.to || ''}
                            onChange={(e) => setActionDraftField(activeIntegration.integration_id, 'to', e.target.value)}
                            placeholder="Recipient phone number (international format)"
                            className="w-full rounded-lg border border-line bg-paper-100 px-3 py-1.5 text-xs text-ink"
                          />
                          <input
                            value={actionDrafts[activeIntegration.integration_id]?.template_name || ''}
                            onChange={(e) =>
                              setActionDraftField(activeIntegration.integration_id, 'template_name', e.target.value)
                            }
                            placeholder="Approved WhatsApp template name"
                            className="w-full rounded-lg border border-line bg-paper-100 px-3 py-1.5 text-xs text-ink"
                          />
                          <button
                            type="button"
                            disabled={
                              loading ||
                              !actionDrafts[activeIntegration.integration_id]?.to ||
                              !actionDrafts[activeIntegration.integration_id]?.template_name
                            }
                            onClick={() =>
                              handleProviderAction(activeIntegration.integration_id, 'send_template', {
                                to: actionDrafts[activeIntegration.integration_id]?.to || '',
                                template_name: actionDrafts[activeIntegration.integration_id]?.template_name || '',
                              })
                            }
                            className="btn-secondary text-xs px-3 py-1.5"
                          >
                            Send Approved Template…
                          </button>
                        </div>
                      )}
                      {activeIntegration.provider === 'instagram' && (
                        <div className="space-y-2">
                          <input
                            value={actionDrafts[activeIntegration.integration_id]?.media_url || ''}
                            onChange={(e) => setActionDraftField(activeIntegration.integration_id, 'media_url', e.target.value)}
                            placeholder="Public HTTPS image URL"
                            className="w-full rounded-lg border border-line bg-paper-100 px-3 py-1.5 text-xs text-ink"
                          />
                          <textarea
                            value={actionDrafts[activeIntegration.integration_id]?.caption || ''}
                            onChange={(e) => setActionDraftField(activeIntegration.integration_id, 'caption', e.target.value)}
                            placeholder="Caption (optional)"
                            rows={2}
                            className="w-full rounded-lg border border-line bg-paper-100 px-3 py-1.5 text-xs text-ink"
                          />
                          <button
                            type="button"
                            disabled={
                              loading || !actionDrafts[activeIntegration.integration_id]?.media_url?.startsWith('https://')
                            }
                            onClick={() =>
                              handleProviderAction(activeIntegration.integration_id, 'publish_image', {
                                media_url: actionDrafts[activeIntegration.integration_id]?.media_url || '',
                                caption: actionDrafts[activeIntegration.integration_id]?.caption || '',
                              })
                            }
                            className="btn-secondary text-xs px-3 py-1.5"
                          >
                            Publish Image…
                          </button>
                        </div>
                      )}
                    </div>
                  )}

                  {/* Connected Action Toolbar */}
                  <div className="flex flex-wrap items-center justify-between gap-2 pt-3 border-t border-good/30">
                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        disabled={loading}
                        onClick={() => handleConnectorAction(activeIntegration.integration_id, 'test')}
                        className="px-3.5 py-1.5 rounded-xl bg-paper-50 hover:bg-paper-100 border border-line text-xs font-semibold text-ink transition cursor-pointer"
                      >
                        {loading ? 'Testing...' : 'Verify Live Handshake'}
                      </button>
                      <button
                        type="button"
                        disabled={loading}
                        onClick={() => setIsReconfiguring((prev) => !prev)}
                        className="px-3.5 py-1.5 rounded-xl bg-paper-50 hover:bg-paper-100 border border-line text-xs font-semibold text-pine transition cursor-pointer"
                      >
                        {isReconfiguring ? 'Hide Credential Options' : 'Switch Option (.env ↔ BYOK) / Reconfigure'}
                      </button>
                      {activeIntegration.settings?.auth_mode === 'oauth2' && (
                        <button
                          type="button"
                          disabled={loading}
                          onClick={() => handleConnectorAction(activeIntegration.integration_id, 'refresh')}
                          className="px-3 py-1.5 rounded-xl bg-paper-50 hover:bg-paper-100 border border-line text-xs font-medium text-ink-700 transition cursor-pointer"
                        >
                          Refresh OAuth Token
                        </button>
                      )}
                    </div>

                    <button
                      type="button"
                      disabled={loading}
                      onClick={() => handleDisconnect(activeIntegration.integration_id)}
                      className="px-3.5 py-1.5 rounded-xl bg-bad/10 hover:bg-bad/20 border border-bad/30 text-xs font-semibold text-bad transition cursor-pointer"
                    >
                      Disconnect
                    </button>
                  </div>
                </div>
              )}

              {/* Live Resource Preview Drawer */}
              {resourcePreview && (
                <div className="rounded-2xl border border-line bg-paper-100 p-4 space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <div className="text-xs font-bold text-ink">
                      Live Resource Preview: {resourcePreview.resource}
                    </div>
                    <button
                      type="button"
                      onClick={() => setResourcePreview(null)}
                      className="text-xs text-ink-500 hover:text-ink"
                    >
                      Close ✕
                    </button>
                  </div>
                  <div className="text-[11px] font-mono text-ink-500">
                    {resourcePreview.result.status || 'UNKNOWN'} · {resourcePreview.result.resource_count ?? '0'} records
                  </div>
                  <pre className="max-h-56 overflow-auto rounded-xl bg-paper-50 p-3 text-[11px] leading-relaxed text-ink-700 whitespace-pre-wrap break-words border border-line">
                    {JSON.stringify(resourcePreview.result.records || resourcePreview.result, null, 2)}
                  </pre>
                </div>
              )}

              {/* ─────────────────────────────────────────────────────────────
                  STATE B: CONFIGURATION & CREDENTIAL SOURCE STUDIO
                  (Shown when not connected OR when user clicks Switch Option / Reconfigure)
                  ───────────────────────────────────────────────────────────── */}
              {(!activeIntegration || isReconfiguring) && (
                <form
                  onSubmit={handleConnect}
                  className="space-y-5 bg-paper-100/60 p-5 rounded-2xl border border-line shadow-2xs"
                >
                  {activeIntegration && isReconfiguring && (
                    <div className="flex items-center justify-between pb-3 border-b border-line">
                      <span className="text-xs font-bold text-ink uppercase tracking-wider">
                        Switch Credential Source or Update Configuration
                      </span>
                      <button
                        type="button"
                        onClick={() => setIsReconfiguring(false)}
                        className="text-xs text-ink-500 hover:text-ink"
                      >
                        Cancel
                      </button>
                    </div>
                  )}

                  {/* 1. DATAFORSEO FORM (With explicit Env vs BYOK option!) */}
                  {activeTab === 'dataforseo' && (
                    <div className="space-y-4">
                      {renderCredentialSourceSelector()}

                      <div>
                        <label className="text-xs text-ink-700 font-medium block mb-1">
                          Target Website Domain
                        </label>
                        <input
                          type="url"
                          value={siteUrl}
                          onChange={(e) => setSiteUrl(e.target.value)}
                          placeholder="https://example.com"
                          className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink placeholder:text-ink-400 focus:outline-none focus:border-pine font-mono"
                          required
                        />
                      </div>

                      {credentialMode === 'env' ? (
                        <div
                          className={`p-4 rounded-xl border text-xs space-y-1.5 ${
                            activeEnvConfigured
                              ? 'bg-good/10 border-good/30 text-ink-800'
                              : 'bg-warn/10 border-warn/30 text-ink-800'
                          }`}
                        >
                          <div className="font-bold text-ink flex items-center gap-2">
                            <span className={`w-2 h-2 rounded-full ${activeEnvConfigured ? 'bg-good' : 'bg-warn'}`} />
                            <span>
                              {activeEnvConfigured
                                ? 'DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD detected in server .env'
                                : 'DATAFORSEO_LOGIN / DATAFORSEO_PASSWORD not detected in server .env'}
                            </span>
                          </div>
                          <p className="text-[11px] text-ink-600 leading-relaxed">
                            {activeEnvConfigured
                              ? 'Click below to connect and verify live DataForSEO SERP & Backlink telemetry using the server environment credentials. No manual login or password entry required.'
                              : 'Add DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD to backend/.env, or switch the option above to Bring Your Own Key (BYOK).'}
                          </p>
                        </div>
                      ) : (
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
                          <div>
                            <label className="text-xs text-ink-700 font-medium block mb-1">
                              DataForSEO API Login (BYOK)
                            </label>
                            <input
                              type="text"
                              value={dfsLogin}
                              onChange={(e) => setDfsLogin(e.target.value)}
                              placeholder="login@company.com"
                              className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink placeholder:text-ink-400 focus:outline-none focus:border-pine font-mono"
                              required={credentialMode === 'byok'}
                            />
                          </div>
                          <div>
                            <label className="text-xs text-ink-700 font-medium block mb-1">
                              DataForSEO API Password (BYOK)
                            </label>
                            <input
                              type="password"
                              value={dfsPassword}
                              onChange={(e) => setDfsPassword(e.target.value)}
                              placeholder="••••••••••••••••"
                              className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink placeholder:text-ink-400 focus:outline-none focus:border-pine font-mono"
                              required={credentialMode === 'byok'}
                            />
                          </div>
                        </div>
                      )}
                    </div>
                  )}

                  {/* 2. GOOGLE CRUX FORM (With Env vs BYOK option) */}
                  {activeTab === 'crux' && (
                    <div className="space-y-4">
                      {renderCredentialSourceSelector()}

                      <div>
                        <label className="text-xs text-ink-700 font-medium block mb-1">Target Website URL</label>
                        <input
                          type="url"
                          value={siteUrl}
                          onChange={(e) => setSiteUrl(e.target.value)}
                          placeholder="https://example.com"
                          className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink placeholder:text-ink-400 focus:outline-none focus:border-pine font-mono"
                          required
                        />
                      </div>

                      {credentialMode === 'env' ? (
                        <div
                          className={`p-4 rounded-xl border text-xs space-y-1.5 ${
                            activeEnvConfigured ? 'bg-good/10 border-good/30' : 'bg-warn/10 border-warn/30'
                          }`}
                        >
                          <div className="font-bold text-ink">
                            {activeEnvConfigured
                              ? '✓ CRUX_API_KEY / PAGESPEED_API_KEY detected in server .env'
                              : 'CRUX_API_KEY not found in server .env'}
                          </div>
                          <p className="text-[11px] text-ink-600">
                            {activeEnvConfigured
                              ? 'Dristik will query Chrome User Experience Report field metrics using the server .env API key.'
                              : 'Set CRUX_API_KEY in backend/.env or switch option to Bring Your Own Key (BYOK).'}
                          </p>
                        </div>
                      ) : (
                        <div>
                          <label className="text-xs text-ink-700 font-medium block mb-1">
                            Google Cloud / CrUX API Key (BYOK)
                          </label>
                          <input
                            type="password"
                            value={cruxApiKey}
                            onChange={(e) => setCruxApiKey(e.target.value)}
                            placeholder="AIzaSy..."
                            className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink placeholder:text-ink-400 focus:outline-none focus:border-pine font-mono"
                            required={credentialMode === 'byok'}
                          />
                        </div>
                      )}
                    </div>
                  )}

                  {/* 3. LIVE AI CITATIONS FORM (With Env vs BYOK option) */}
                  {activeTab === 'live_ai_search' && (
                    <div className="space-y-4">
                      {renderCredentialSourceSelector()}

                      <div>
                        <label className="text-xs text-ink-700 font-medium block mb-1">Target Website Domain</label>
                        <input
                          type="url"
                          value={siteUrl}
                          onChange={(e) => setSiteUrl(e.target.value)}
                          placeholder="https://example.com"
                          className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink placeholder:text-ink-400 focus:outline-none focus:border-pine font-mono"
                          required
                        />
                      </div>

                      {credentialMode === 'env' ? (
                        <div
                          className={`p-4 rounded-xl border text-xs space-y-1.5 ${
                            activeEnvConfigured ? 'bg-good/10 border-good/30' : 'bg-warn/10 border-warn/30'
                          }`}
                        >
                          <div className="font-bold text-ink">
                            {activeEnvConfigured
                              ? '✓ AI Answer Engine API keys detected in server .env'
                              : 'No Answer Engine API keys detected in server .env'}
                          </div>
                          <p className="text-[11px] text-ink-600">
                            {activeEnvConfigured
                              ? 'Dristik will dispatch live citation verification queries using the server .env keys (Perplexity / OpenAI / Anthropic / Gemini).'
                              : 'Configure PERPLEXITY_API_KEY or OPENAI_API_KEY in backend/.env, or switch to Bring Your Own Key (BYOK).'}
                          </p>
                        </div>
                      ) : (
                        <>
                          <div>
                            <label className="text-xs text-ink-700 font-medium block mb-1">Primary Answer Engine</label>
                            <div className="grid grid-cols-4 gap-2">
                              {(['perplexity', 'openai', 'claude', 'gemini'] as const).map((eng) => (
                                <button
                                  key={eng}
                                  type="button"
                                  onClick={() => setAiEngine(eng)}
                                  className={`p-2 rounded-xl border text-xs font-mono font-bold capitalize transition ${
                                    aiEngine === eng
                                      ? 'bg-paper-50 border-ink text-ink shadow-2xs'
                                      : 'bg-paper-100 border-line text-ink-500 hover:text-ink'
                                  }`}
                                >
                                  {eng}
                                </button>
                              ))}
                            </div>
                          </div>
                          <div>
                            <label className="text-xs text-ink-700 font-medium block mb-1">
                              {aiEngine === 'perplexity'
                                ? 'Perplexity API Key (pplx-...)'
                                : aiEngine === 'openai'
                                ? 'OpenAI API Key (sk-...)'
                                : aiEngine === 'claude'
                                ? 'Anthropic API Key (sk-ant-...)'
                                : 'Google Gemini API Key (AIzaSy...)'}
                            </label>
                            <input
                              type="password"
                              value={aiApiKey}
                              onChange={(e) => setAiApiKey(e.target.value)}
                              placeholder="Paste custom BYOK API key"
                              className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink placeholder:text-ink-400 focus:outline-none focus:border-pine font-mono"
                              required={credentialMode === 'byok'}
                            />
                          </div>
                        </>
                      )}
                    </div>
                  )}

                  {/* 4. GOOGLE SEARCH CONSOLE FORM */}
                  {activeTab === 'google_search_console' && (
                    <div className="space-y-4">
                      <div className="flex flex-wrap items-center gap-2 p-1 bg-paper-200/70 rounded-xl border border-line w-fit">
                        <button
                          type="button"
                          onClick={() => setGscAuthMode('oauth')}
                          className={`px-3 py-1.5 text-xs rounded-lg font-semibold transition ${
                            gscAuthMode === 'oauth'
                              ? 'bg-paper-50 text-ink shadow-2xs border border-line'
                              : 'text-ink-500 hover:text-ink'
                          }`}
                        >
                          1-Click Google OAuth
                        </button>
                        <button
                          type="button"
                          onClick={() => setGscAuthMode('service_account')}
                          className={`px-3 py-1.5 text-xs rounded-lg font-semibold transition ${
                            gscAuthMode === 'service_account'
                              ? 'bg-paper-50 text-ink shadow-2xs border border-line'
                              : 'text-ink-500 hover:text-ink'
                          }`}
                        >
                          BYOK Service Account JSON
                        </button>
                      </div>

                      <div>
                        <label className="text-xs text-ink-700 font-medium block mb-1">
                          Website / GSC Property URL
                        </label>
                        <input
                          type="url"
                          value={gscSiteUrl}
                          onChange={(e) => setGscSiteUrl(e.target.value)}
                          placeholder="https://example.com"
                          className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink placeholder:text-ink-400 focus:outline-none focus:border-pine font-mono"
                          required
                        />
                      </div>

                      {gscAuthMode === 'oauth' ? (
                        <div className="space-y-2.5 pt-1">
                          <button
                            type="button"
                            onClick={handleGoogleOAuth}
                            disabled={loading}
                            className="w-full py-2.5 px-4 bg-paper-50 hover:bg-paper-100 text-ink font-semibold rounded-xl border border-line text-sm transition flex items-center justify-center gap-2 shadow-2xs cursor-pointer"
                          >
                            <GoogleIcon />
                            Sign in with Google Search Console
                          </button>
                          <p className="text-[11px] text-ink-500 text-center">
                            Uses read-only Search Console scope to verify queries, clicks, impressions, and rank positions.
                          </p>
                        </div>
                      ) : (
                        <div>
                          <label className="text-xs text-ink-700 font-medium block mb-1">
                            Service Account JSON Credentials (BYOK)
                          </label>
                          <textarea
                            value={gscCredentials}
                            onChange={(e) => setGscCredentials(e.target.value)}
                            placeholder='{"type": "service_account", "project_id": "...", "private_key": "..."}'
                            rows={4}
                            className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-xs text-ink font-mono placeholder:text-ink-400 focus:outline-none focus:border-pine"
                            required
                          />
                        </div>
                      )}
                    </div>
                  )}

                  {/* 5. GOOGLE ANALYTICS 4 FORM */}
                  {activeTab === 'google_analytics_4' && (
                    <div className="space-y-4">
                      <div className="flex flex-wrap items-center gap-2 p-1 bg-paper-200/70 rounded-xl border border-line w-fit">
                        <button
                          type="button"
                          onClick={() => setGa4AuthMode('oauth')}
                          className={`px-3 py-1.5 text-xs rounded-lg font-semibold transition ${
                            ga4AuthMode === 'oauth'
                              ? 'bg-paper-50 text-ink shadow-2xs border border-line'
                              : 'text-ink-500 hover:text-ink'
                          }`}
                        >
                          1-Click Google OAuth
                        </button>
                        <button
                          type="button"
                          onClick={() => setGa4AuthMode('manual')}
                          className={`px-3 py-1.5 text-xs rounded-lg font-semibold transition ${
                            ga4AuthMode === 'manual'
                              ? 'bg-paper-50 text-ink shadow-2xs border border-line'
                              : 'text-ink-500 hover:text-ink'
                          }`}
                        >
                          BYOK Property ID / Service Account
                        </button>
                      </div>

                      {ga4AuthMode === 'oauth' ? (
                        <div className="space-y-3 pt-1">
                          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                            <div>
                              <label className="text-xs text-ink-700 font-medium block mb-1">Target Website URL</label>
                              <input
                                type="url"
                                value={siteUrl}
                                onChange={(e) => setSiteUrl(e.target.value)}
                                placeholder="https://example.com"
                                className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink font-mono"
                              />
                            </div>
                            <div>
                              <label className="text-xs text-ink-700 font-medium block mb-1">
                                GA4 Property ID (Optional — Auto-discovered)
                              </label>
                              <input
                                type="text"
                                value={ga4PropertyId}
                                onChange={(e) => setGa4PropertyId(e.target.value)}
                                placeholder="properties/123456789"
                                className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink font-mono"
                              />
                            </div>
                          </div>
                          <button
                            type="button"
                            onClick={() =>
                              startOauth('google_analytics_4', {
                                domain: siteUrl || targetUrl,
                                property_id: ga4PropertyId,
                              })
                            }
                            disabled={loading}
                            className="w-full py-2.5 px-4 bg-paper-50 hover:bg-paper-100 text-ink font-semibold rounded-xl border border-line text-sm transition flex items-center justify-center gap-2 shadow-2xs cursor-pointer"
                          >
                            <GoogleIcon />
                            Sign in with Google Analytics
                          </button>
                        </div>
                      ) : (
                        <div className="space-y-3">
                          <div>
                            <label className="text-xs text-ink-700 font-medium block mb-1">Target Website URL</label>
                            <input
                              type="url"
                              value={siteUrl}
                              onChange={(e) => setSiteUrl(e.target.value)}
                              placeholder="https://example.com"
                              className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink font-mono"
                              required
                            />
                          </div>
                          <div className="grid grid-cols-2 gap-3">
                            <div>
                              <label className="text-xs text-ink-700 font-medium block mb-1">GA4 Property ID</label>
                              <input
                                type="text"
                                value={ga4PropertyId}
                                onChange={(e) => setGa4PropertyId(e.target.value)}
                                placeholder="properties/123456789"
                                className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink font-mono"
                                required
                              />
                            </div>
                            <div>
                              <label className="text-xs text-ink-700 font-medium block mb-1">Measurement ID (Optional)</label>
                              <input
                                type="text"
                                value={ga4MeasurementId}
                                onChange={(e) => setGa4MeasurementId(e.target.value)}
                                placeholder="G-XXXXXXXXXX"
                                className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink font-mono"
                              />
                            </div>
                          </div>
                          <div>
                            <label className="text-xs text-ink-700 font-medium block mb-1">
                              Service Account JSON (BYOK)
                            </label>
                            <textarea
                              value={ga4ApiKey}
                              onChange={(e) => setGa4ApiKey(e.target.value)}
                              placeholder='{"type": "service_account", "property_id": "123456789", ...}'
                              rows={3}
                              className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-xs text-ink font-mono"
                            />
                          </div>
                        </div>
                      )}
                    </div>
                  )}

                  {/* 6. CRM & REVENUE FORM */}
                  {activeTab === 'crm' && (
                    <div className="space-y-4">
                      {renderCredentialSourceSelector()}

                      <div>
                        <label className="text-xs text-ink-700 font-medium block mb-1">Select CRM Platform</label>
                        <div className="grid grid-cols-4 gap-2">
                          {(['hubspot', 'salesforce', 'stripe', 'postgresql'] as const).map((plat) => (
                            <button
                              key={plat}
                              type="button"
                              onClick={() => setCrmPlatform(plat)}
                              className={`p-2 rounded-xl border text-xs font-mono font-bold capitalize transition ${
                                crmPlatform === plat
                                  ? 'bg-paper-50 border-ink text-ink shadow-2xs'
                                  : 'bg-paper-100 border-line text-ink-500 hover:text-ink'
                              }`}
                            >
                              {plat}
                            </button>
                          ))}
                        </div>
                      </div>

                      {crmPlatform !== 'postgresql' && (
                        <button
                          type="button"
                          onClick={() => startOauth(crmPlatform, { domain: siteUrl })}
                          className="w-full py-2.5 px-4 rounded-xl border border-line bg-paper-50 hover:bg-paper-100 text-xs font-semibold capitalize cursor-pointer"
                        >
                          1-Click OAuth Sign in with {crmPlatform}
                        </button>
                      )}

                      <div>
                        <label className="text-xs text-ink-700 font-medium block mb-1">Target Website Domain</label>
                        <input
                          type="url"
                          value={siteUrl}
                          onChange={(e) => setSiteUrl(e.target.value)}
                          placeholder="https://example.com"
                          className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink font-mono"
                          required
                        />
                      </div>

                      {credentialMode === 'byok' && (
                        <div>
                          <label className="text-xs text-ink-700 font-medium block mb-1">
                            {crmPlatform === 'hubspot'
                              ? 'HubSpot Private App Access Token (pat-na1-...)'
                              : crmPlatform === 'salesforce'
                              ? 'Salesforce Access Token'
                              : crmPlatform === 'stripe'
                              ? 'Stripe Restricted API Key (rk_live_...)'
                              : 'PostgreSQL Connection URI (postgresql://...)'}
                          </label>
                          <input
                            type="password"
                            value={crmApiKey}
                            onChange={(e) => setCrmApiKey(e.target.value)}
                            placeholder="Paste BYOK credential"
                            className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink font-mono"
                            required={credentialMode === 'byok'}
                          />
                        </div>
                      )}
                    </div>
                  )}

                  {/* 7. WORDPRESS FORM */}
                  {activeTab === 'wordpress' && (
                    <div className="space-y-4">
                      <div className="flex items-center gap-2 p-1 bg-paper-200/70 rounded-xl border border-line w-fit">
                        <button
                          type="button"
                          onClick={() => setWpAuthMode('app_password')}
                          className={`px-3 py-1.5 text-xs rounded-lg font-semibold transition ${
                            wpAuthMode === 'app_password'
                              ? 'bg-paper-50 text-ink shadow-2xs border border-line'
                              : 'text-ink-500 hover:text-ink'
                          }`}
                        >
                          Application Passwords (Native)
                        </button>
                        <button
                          type="button"
                          onClick={() => setWpAuthMode('plugin')}
                          className={`px-3 py-1.5 text-xs rounded-lg font-semibold transition ${
                            wpAuthMode === 'plugin'
                              ? 'bg-paper-50 text-ink shadow-2xs border border-line'
                              : 'text-ink-500 hover:text-ink'
                          }`}
                        >
                          Dristik Bridge Plugin
                        </button>
                      </div>

                      <button
                        type="button"
                        onClick={() => startOauth('wordpress', { domain: siteUrl })}
                        className="w-full py-2.5 px-4 rounded-xl border border-line bg-paper-50 hover:bg-paper-100 text-xs font-semibold cursor-pointer"
                      >
                        1-Click Sign in with WordPress.com OAuth
                      </button>

                      <div>
                        <label className="text-xs text-ink-700 font-medium block mb-1">WordPress Site URL</label>
                        <input
                          type="url"
                          value={siteUrl}
                          onChange={(e) => setSiteUrl(e.target.value)}
                          placeholder="https://mysite.com"
                          className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink font-mono"
                          required
                        />
                      </div>

                      {wpAuthMode === 'app_password' ? (
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                          <div>
                            <label className="text-xs text-ink-700 font-medium block mb-1">Admin Username</label>
                            <input
                              type="text"
                              value={wpUsername}
                              onChange={(e) => setWpUsername(e.target.value)}
                              placeholder="admin"
                              className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink"
                              required
                            />
                          </div>
                          <div>
                            <label className="text-xs text-ink-700 font-medium block mb-1">Application Password</label>
                            <input
                              type="password"
                              value={wpAppPassword}
                              onChange={(e) => setWpAppPassword(e.target.value)}
                              placeholder="abcd efgh ijkl mnop"
                              className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink font-mono"
                              required
                            />
                          </div>
                        </div>
                      ) : (
                        <div>
                          <label className="text-xs text-ink-700 font-medium block mb-1">Dristik Plugin Secret Key</label>
                          <input
                            type="password"
                            value={wpPluginKey}
                            onChange={(e) => setWpPluginKey(e.target.value)}
                            placeholder="dstk_live_••••••••••••"
                            className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink font-mono"
                            required
                          />
                        </div>
                      )}
                    </div>
                  )}

                  {/* 8. GITHUB FORM */}
                  {activeTab === 'github' && (
                    <div className="space-y-4">
                      {renderCredentialSourceSelector()}

                      <button
                        type="button"
                        onClick={() => startOauth('github', { domain: siteUrl, repository: ghRepo })}
                        className="w-full py-2.5 px-4 rounded-xl border border-line bg-paper-50 hover:bg-paper-100 text-xs font-semibold cursor-pointer"
                      >
                        1-Click Sign in with GitHub OAuth
                      </button>

                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                        <div>
                          <label className="text-xs text-ink-700 font-medium block mb-1">Repository (owner/repo)</label>
                          <input
                            type="text"
                            value={ghRepo}
                            onChange={(e) => setGhRepo(e.target.value)}
                            placeholder="acme-corp/marketing-website"
                            className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink font-mono"
                            required
                          />
                        </div>
                        <div>
                          <label className="text-xs text-ink-700 font-medium block mb-1">Target Branch</label>
                          <input
                            type="text"
                            value={ghBranch}
                            onChange={(e) => setGhBranch(e.target.value)}
                            placeholder="main"
                            className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink font-mono"
                          />
                        </div>
                      </div>

                      {credentialMode === 'byok' && (
                        <div>
                          <label className="text-xs text-ink-700 font-medium block mb-1">
                            Personal Access Token (BYOK)
                          </label>
                          <input
                            type="password"
                            value={ghToken}
                            onChange={(e) => setGhToken(e.target.value)}
                            placeholder="ghp_••••••••••••••••••••••••••••••••"
                            className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink font-mono"
                            required={credentialMode === 'byok'}
                          />
                        </div>
                      )}
                    </div>
                  )}

                  {/* 9. SHOPIFY FORM */}
                  {activeTab === 'shopify' && (
                    <div className="space-y-4">
                      {renderCredentialSourceSelector()}

                      <button
                        type="button"
                        onClick={() => startOauth('shopify', { shop: shopifyUrl, domain: shopifyUrl })}
                        className="w-full py-2.5 px-4 rounded-xl border border-line bg-paper-50 hover:bg-paper-100 text-xs font-semibold cursor-pointer"
                      >
                        1-Click Sign in with Shopify OAuth
                      </button>

                      <div>
                        <label className="text-xs text-ink-700 font-medium block mb-1">Store Domain</label>
                        <input
                          type="text"
                          value={shopifyUrl}
                          onChange={(e) => setShopifyUrl(e.target.value)}
                          placeholder="mystore.myshopify.com"
                          className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink font-mono"
                          required
                        />
                      </div>

                      {credentialMode === 'byok' && (
                        <div>
                          <label className="text-xs text-ink-700 font-medium block mb-1">
                            Admin API Access Token (BYOK)
                          </label>
                          <input
                            type="password"
                            value={shopifyToken}
                            onChange={(e) => setShopifyToken(e.target.value)}
                            placeholder="shpat_••••••••••••••••••••••••••••••••"
                            className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink font-mono"
                            required={credentialMode === 'byok'}
                          />
                        </div>
                      )}
                    </div>
                  )}

                  {/* 10. WEBFLOW FORM */}
                  {activeTab === 'webflow' && (
                    <div className="space-y-4">
                      <button
                        type="button"
                        onClick={() => startOauth('webflow', { domain: siteUrl })}
                        className="w-full py-2.5 px-4 rounded-xl border border-line bg-paper-50 hover:bg-paper-100 text-xs font-semibold cursor-pointer"
                      >
                        1-Click Sign in with Webflow OAuth
                      </button>
                      <div>
                        <label className="text-xs text-ink-700 font-medium block mb-1">Webflow Site ID</label>
                        <input
                          type="text"
                          value={webflowSiteId}
                          onChange={(e) => setWebflowSiteId(e.target.value)}
                          placeholder="6482f... (Found in Site Settings)"
                          className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink font-mono"
                          required
                        />
                      </div>
                      <div>
                        <label className="text-xs text-ink-700 font-medium block mb-1">Webflow API Token (BYOK)</label>
                        <input
                          type="password"
                          value={webflowToken}
                          onChange={(e) => setWebflowToken(e.target.value)}
                          placeholder="wfl_••••••••••••"
                          className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink font-mono"
                          required
                        />
                      </div>
                    </div>
                  )}

                  {/* 11. GENERIC WEBSITE FORM */}
                  {activeTab === 'generic' && (
                    <div className="space-y-3">
                      <div className="text-xs text-ink-700 leading-relaxed bg-paper-50 p-3.5 rounded-xl border border-line">
                        <span className="text-ink font-semibold">Generic Website (Crawl-Only):</span> Zero credentials required. Dristik audits public HTML and exports ready-to-deploy Developer Patch Packs (ZIP).
                      </div>
                      <div>
                        <label className="text-xs text-ink-700 font-medium block mb-1">Public Website URL</label>
                        <input
                          type="url"
                          value={siteUrl}
                          onChange={(e) => setSiteUrl(e.target.value)}
                          placeholder="https://example.com"
                          className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink"
                          required
                        />
                      </div>
                    </div>
                  )}

                  {/* 12. ALL OTHER PROVIDERS (OpenAI, Perplexity, Claude, Gemini, HubSpot, Salesforce, Stripe, Sanity, Social, Messaging) */}
                  {[
                    'sanity',
                    'openai_search',
                    'perplexity',
                    'claude',
                    'gemini',
                    'linkedin',
                    'x',
                    'tiktok',
                    'instagram',
                    'whatsapp_business',
                    'telegram',
                    'slack',
                    'hubspot',
                    'salesforce',
                    'stripe',
                  ].includes(activeTab) && (
                    <div className="space-y-4">
                      {renderCredentialSourceSelector()}

                      {['linkedin', 'slack', 'instagram', 'whatsapp_business', 'hubspot', 'salesforce', 'stripe'].includes(
                        activeTab,
                      ) && (
                        <button
                          type="button"
                          disabled={loading}
                          onClick={() =>
                            startOauth(activeTab, {
                              domain: providerApiUrl || siteUrl,
                              shop: providerApiUrl || siteUrl,
                              repository: providerResource,
                            })
                          }
                          className="w-full py-2.5 px-4 border border-line bg-paper-50 rounded-xl text-xs font-semibold text-ink hover:bg-paper-100 disabled:opacity-50 cursor-pointer"
                        >
                          1-Click Connect with{' '}
                          {activeTab === 'whatsapp_business'
                            ? 'Meta'
                            : activeTab[0].toUpperCase() + activeTab.slice(1)}{' '}
                          OAuth
                        </button>
                      )}

                      {activeSupportsEnv && credentialMode === 'env' ? (
                        <div
                          className={`p-4 rounded-xl border text-xs space-y-1.5 ${
                            activeEnvConfigured ? 'bg-good/10 border-good/30' : 'bg-warn/10 border-warn/30'
                          }`}
                        >
                          <div className="font-bold text-ink">
                            {activeEnvConfigured
                              ? `✓ ${activeEnvVars.join(', ')} detected in server .env`
                              : `${activeEnvVars.join(', ')} not configured in server .env`}
                          </div>
                          <p className="text-[11px] text-ink-600">
                            {activeEnvConfigured
                              ? `Click below to verify a live API handshake with ${activeDef.label} using the server's environment credentials.`
                              : `Set ${activeEnvVars.join(', ')} in backend/.env, or switch the option above to Bring Your Own Key (BYOK).`}
                          </p>
                        </div>
                      ) : (
                        <div>
                          <label className="text-xs text-ink-700 font-medium block mb-1">
                            API Key / Access Token (BYOK)
                          </label>
                          <input
                            type="password"
                            autoComplete="new-password"
                            value={providerToken}
                            onChange={(e) => setProviderToken(e.target.value)}
                            placeholder={`Paste ${activeDef.label} credential`}
                            className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink font-mono"
                            required={!activeSupportsEnv || credentialMode === 'byok'}
                          />
                        </div>
                      )}

                      {activeTab === 'sanity' && (
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                          <div>
                            <label className="text-xs text-ink-700 font-medium block mb-1">Sanity Project ID</label>
                            <input
                              value={providerResource}
                              onChange={(e) => setProviderResource(e.target.value)}
                              placeholder="Project ID"
                              className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink"
                              required
                            />
                          </div>
                          <div>
                            <label className="text-xs text-ink-700 font-medium block mb-1">Dataset</label>
                            <input
                              value={providerDataset}
                              onChange={(e) => setProviderDataset(e.target.value)}
                              placeholder="production"
                              className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink"
                              required
                            />
                          </div>
                        </div>
                      )}

                      {activeTab === 'whatsapp_business' && (
                        <div>
                          <label className="text-xs text-ink-700 font-medium block mb-1">
                            WhatsApp Phone Number ID
                          </label>
                          <input
                            value={providerResource}
                            onChange={(e) => setProviderResource(e.target.value)}
                            placeholder="Phone Number ID from Meta"
                            className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink"
                            required
                          />
                        </div>
                      )}

                      {activeTab === 'salesforce' && (
                        <div>
                          <label className="text-xs text-ink-700 font-medium block mb-1">
                            Salesforce Instance URL
                          </label>
                          <input
                            type="url"
                            value={providerApiUrl}
                            onChange={(e) => setProviderApiUrl(e.target.value)}
                            placeholder="https://your-domain.my.salesforce.com"
                            className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink"
                            required
                          />
                        </div>
                      )}

                      {activeTab === 'telegram' && (
                        <div>
                          <label className="text-xs text-ink-700 font-medium block mb-1">
                            Telegram Webhook Secret Token (Optional)
                          </label>
                          <input
                            type="password"
                            autoComplete="new-password"
                            value={providerWebhookSecret}
                            onChange={(e) => setProviderWebhookSecret(e.target.value)}
                            placeholder="Secret configured in setWebhook"
                            className="w-full bg-paper-50 border border-line rounded-xl px-3.5 py-2 text-sm text-ink"
                          />
                        </div>
                      )}
                    </div>
                  )}

                  {/* Submit Button */}
                  {!(activeTab === 'google_search_console' && gscAuthMode === 'oauth') &&
                    !(activeTab === 'google_analytics_4' && ga4AuthMode === 'oauth') &&
                    !['framer', 'wix'].includes(activeTab) && (
                      <button
                        type="submit"
                        disabled={loading}
                        className="w-full py-3 px-5 btn-primary text-white font-semibold rounded-xl text-sm transition disabled:opacity-50 flex items-center justify-center gap-2 cursor-pointer"
                      >
                        {loading
                          ? 'Authenticating & Verifying Live Handshake...'
                          : activeSupportsEnv && credentialMode === 'env'
                          ? `Connect ${activeDef.label} Using Server .env`
                          : activeAnyIntegration
                          ? `Save & Verify ${activeDef.label} (${credentialMode.toUpperCase()})`
                          : `Connect ${activeDef.label} (${credentialMode.toUpperCase()})`}
                      </button>
                    )}
                </form>
              )}

              {/* Footer Security & Epistemic Discipline Notice */}
              <div className="p-4 rounded-xl bg-paper-100 border border-line text-xs text-ink-600 flex items-start gap-3">
                <span className="text-pine font-bold text-sm">🔒</span>
                <div className="space-y-0.5">
                  <div className="font-semibold text-ink">Zero-Fake Telemetry & Credential Isolation</div>
                  <p className="text-[11px] text-ink-500 leading-relaxed">
                    When you select <strong>Platform .env</strong>, Dristik uses server-side environment variables without storing duplicate secrets in the tenant row. When you select <strong>Bring Your Own Key (BYOK)</strong>, your key is encrypted with AES-GCM and strictly used without silently falling back to server defaults.
                  </p>
                </div>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
