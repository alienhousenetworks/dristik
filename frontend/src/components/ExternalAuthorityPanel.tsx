import React, { useEffect, useState } from 'react';
import {
  connectExternalApiKey,
  disconnectExternal,
  fetchExternalHealth,
  saveExternalBrand,
  saveExternalCompetitors,
  saveExternalLocal,
  startExternalOAuth,
  syncExternal,
} from '../services/externalAuthority';

interface ConnectorRow {
  provider_id: string;
  provider: string;
  connection_status: string;
  status: string;
  account?: string | null;
  property?: string | null;
  last_successful_sync?: string | null;
  last_attempted_sync?: string | null;
  next_sync?: string | null;
  token_status?: string | null;
  quota_status?: string | null;
  error_message?: string | null;
  capabilities?: string[];
  auth_mode?: string;
  credential_source?: string | null;
  enabled?: boolean;
}

const API_KEY_PROVIDERS = [
  { id: 'dataforseo', label: 'DataForSEO (SERP & Backlinks)', usesBasicAuth: true, envHint: 'DATAFORSEO_LOGIN & DATAFORSEO_PASSWORD' },
  { id: 'ahrefs', label: 'Ahrefs API v3', usesBasicAuth: false, envHint: 'AHREFS_API_KEY' },
  { id: 'semrush', label: 'Semrush Authority API', usesBasicAuth: false, envHint: 'SEMRUSH_API_KEY' },
  { id: 'majestic', label: 'Majestic Flow Metrics', usesBasicAuth: false, envHint: 'MAJESTIC_API_KEY' },
  { id: 'moz', label: 'Moz Link Explorer', usesBasicAuth: false, envHint: 'MOZ_API_KEY' },
  { id: 'serpapi', label: 'SerpAPI Live Search', usesBasicAuth: false, envHint: 'SERPAPI_KEY' },
  { id: 'citations', label: 'Business Directories & Citations', usesBasicAuth: false, envHint: 'CITATIONS_API_KEY' },
  { id: 'brand_mentions', label: 'Brand Mentions Tracker', usesBasicAuth: false, envHint: 'BRAND_MENTIONS_API_KEY' },
];

export function ExternalAuthorityPanel({
  isOpen,
  onClose,
  domain,
  notice,
}: {
  isOpen: boolean;
  onClose: () => void;
  domain: string;
  notice?: string | null;
}) {
  const [rows, setRows] = useState<ConnectorRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [providerForKey, setProviderForKey] = useState('dataforseo');
  const [credentialMode, setCredentialMode] = useState<'env' | 'byok'>('env');
  const [apiKey, setApiKey] = useState('');
  const [dfsLogin, setDfsLogin] = useState('');
  const [dfsPassword, setDfsPassword] = useState('');
  const [brand, setBrand] = useState('');
  const [aliases, setAliases] = useState('');
  const [competitors, setCompetitors] = useState('');
  const [applicability, setApplicability] = useState('UNKNOWN');
  const [businessName, setBusinessName] = useState('');
  const [phone, setPhone] = useState('');
  const [address, setAddress] = useState('');
  const [directories, setDirectories] = useState('');

  async function load() {
    const payload = await fetchExternalHealth();
    setRows(((payload.connectors || []) as unknown) as ConnectorRow[]);
  }

  useEffect(() => {
    if (!isOpen) return;
    load().catch((err: unknown) => setError(err instanceof Error ? err.message : 'Could not load connectors.'));
  }, [isOpen]);

  if (!isOpen) return null;

  async function run(action: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await action();
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Request failed.');
    } finally {
      setBusy(false);
    }
  }

  const selectedProviderMeta = API_KEY_PROVIDERS.find((p) => p.id === providerForKey) || API_KEY_PROVIDERS[0];
  const selectedRow = rows.find((r) => r.provider_id === providerForKey);
  const connectedCount = rows.filter((r) => r.connection_status === 'CONNECTED').length;

  return (
    <div className="scrim fixed inset-0 z-50 overflow-y-auto p-4 flex items-center justify-center">
      <div className="sheet max-w-4xl w-full mx-auto rounded-2xl border border-line shadow-2xl overflow-hidden flex flex-col max-h-[92vh]">
        {/* Header */}
        <div className="px-6 py-4 border-b border-line bg-paper-50 flex items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <span className="text-[10px] font-mono uppercase tracking-wider px-2 py-0.5 rounded-full bg-pine/10 text-pine border border-pine/20 font-bold">
                External Authority & Corroboration
              </span>
              <span className="text-[11px] font-mono px-2 py-0.5 rounded-full bg-good/10 text-good border border-good/20 font-semibold">
                {connectedCount} / {rows.length} Connected
              </span>
            </div>
            <h2 className="text-lg font-semibold text-ink mt-1">External Search, Backlink & Entity Providers</h2>
            <p className="text-xs text-ink-500">
              Choose between Platform Server .env credentials or Bring Your Own Key (BYOK). Unconnected providers remain strictly unmeasured.
            </p>
          </div>
          <button type="button" className="btn-secondary px-3.5 py-1.5 text-xs" onClick={onClose}>
            Close
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-6 space-y-6">
          {notice && (
            <div className="p-3 rounded-xl bg-good/10 border border-good/30 text-xs font-medium text-good flex items-center gap-2">
              <span>✓</span>
              <span>{notice}</span>
            </div>
          )}
          {error && (
            <div className="p-3 rounded-xl bg-bad/10 border border-bad/30 text-xs font-medium text-bad">
              {error}
            </div>
          )}

          {/* Provider Status Grid */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {rows.map((row) => {
              const isConnected = row.connection_status === 'CONNECTED';
              const isEnvSource = row.credential_source === 'application' || row.token_status === 'application';
              return (
                <article
                  key={row.provider_id}
                  className={`rounded-xl border p-4 text-xs space-y-2.5 transition ${
                    isConnected
                      ? 'bg-good/[0.03] border-good/40 shadow-2xs'
                      : 'bg-paper-50 border-line hover:border-ink-300'
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span
                        className={`w-2.5 h-2.5 rounded-full ${
                          isConnected ? 'bg-good shadow-[0_0_8px_rgba(52,199,89,0.7)]' : 'bg-ink-300'
                        }`}
                      />
                      <h3 className="font-semibold text-sm text-ink">{row.provider}</h3>
                    </div>
                    <div className="flex items-center gap-1.5">
                      {isConnected ? (
                        <>
                          <span className="font-mono text-[10px] px-2 py-0.5 rounded-full bg-good/15 text-good border border-good/30 font-bold">
                            ● CONNECTED
                          </span>
                          <span className="font-mono text-[10px] px-2 py-0.5 rounded-full bg-paper-200 text-ink-700 border border-line font-semibold">
                            {isEnvSource ? 'SERVER .ENV' : row.auth_mode === 'oauth' ? 'OAUTH 2.0' : 'CUSTOM BYOK'}
                          </span>
                        </>
                      ) : (
                        <span className="font-mono text-[10px] px-2 py-0.5 rounded-full bg-paper-200 text-ink-500 border border-line">
                          {row.connection_status}
                        </span>
                      )}
                    </div>
                  </div>

                  <div className="grid grid-cols-2 gap-1.5 text-[11px] text-ink-600 bg-paper-100/70 p-2.5 rounded-lg border border-line/60 font-mono">
                    <div className="truncate">Account: {row.account || (isEnvSource ? 'Platform .env' : '—')}</div>
                    <div className="truncate">Property: {row.property || domain || '—'}</div>
                    <div className="truncate">Last sync: {row.last_successful_sync ? new Date(row.last_successful_sync).toLocaleDateString() : '—'}</div>
                    <div className="truncate">Token: {row.token_status || '—'}</div>
                  </div>

                  {row.capabilities && row.capabilities.length > 0 && (
                    <div className="flex flex-wrap gap-1">
                      {row.capabilities.map((cap) => (
                        <span key={cap} className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-paper-100 text-ink-600 border border-line">
                          {cap}
                        </span>
                      ))}
                    </div>
                  )}

                  {row.error_message && <p className="text-bad text-[11px] font-mono">{row.error_message}</p>}

                  <div className="flex flex-wrap items-center justify-between gap-2 pt-1.5 border-t border-line/60">
                    {isConnected ? (
                      <span className="text-[11px] text-good font-semibold flex items-center gap-1">
                        ✓ Active ({isEnvSource ? 'Using Server .env' : 'Using Account Credentials'})
                      </span>
                    ) : (
                      <span className="text-[11px] text-ink-400">Not connected</span>
                    )}
                    <div className="flex items-center gap-1.5">
                      {row.auth_mode === 'oauth' && !isConnected && (
                        <button
                          type="button"
                          className="btn-primary px-3 py-1 text-xs"
                          disabled={busy}
                          onClick={() =>
                            run(async () => {
                              const started = await startExternalOAuth(row.provider_id, domain);
                              window.location.assign(started.authorize_url);
                            })
                          }
                        >
                          Connect OAuth
                        </button>
                      )}
                      {API_KEY_PROVIDERS.some((p) => p.id === row.provider_id) && (
                        <button
                          type="button"
                          className="btn-secondary px-2.5 py-1 text-[11px]"
                          onClick={() => {
                            setProviderForKey(row.provider_id);
                            setCredentialMode(isEnvSource ? 'byok' : 'env');
                          }}
                        >
                          {isConnected ? 'Switch Option / Configure' : 'Configure'}
                        </button>
                      )}
                      {isConnected && !isEnvSource && (
                        <button
                          type="button"
                          className="text-bad hover:underline text-[11px] px-2 py-1 font-medium"
                          disabled={busy}
                          onClick={() => run(() => disconnectExternal(row.provider_id))}
                        >
                          Disconnect
                        </button>
                      )}
                    </div>
                  </div>
                </article>
              );
            })}
          </div>

          {/* DataForSEO & API Provider Credential Mode Selector (Env vs BYOK) */}
          <form
            className="space-y-4 border border-line rounded-2xl p-5 bg-paper-50 shadow-2xs"
            onSubmit={(event) => {
              event.preventDefault();
              run(() => {
                if (credentialMode === 'env') {
                  return connectExternalApiKey(providerForKey, domain, { credential_mode: 'env' });
                }
                if (selectedProviderMeta.usesBasicAuth) {
                  return connectExternalApiKey(providerForKey, domain, {
                    credential_mode: 'byok',
                    login: dfsLogin,
                    password: dfsPassword,
                  });
                }
                return connectExternalApiKey(providerForKey, domain, {
                  credential_mode: 'byok',
                  api_key: apiKey,
                });
              });
            }}
          >
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 border-b border-line pb-3">
              <div>
                <h3 className="font-semibold text-sm text-ink">Configure DataForSEO & SEO Intelligence Providers</h3>
                <p className="text-xs text-ink-500">
                  Select whether to authenticate via server <code className="font-mono">.env</code> credentials or Bring Your Own Key (BYOK).
                </p>
              </div>
              {selectedRow?.connection_status === 'CONNECTED' && (
                <span className="text-[11px] font-mono px-2.5 py-1 rounded-full bg-good/15 text-good border border-good/30 font-bold">
                  ● Currently Connected ({selectedRow.credential_source === 'application' ? 'Server .env' : 'Custom BYOK'})
                </span>
              )}
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label className="text-xs font-medium text-ink-700 block mb-1">Select Provider</label>
                <select
                  className="field text-xs py-2"
                  value={providerForKey}
                  onChange={(event) => setProviderForKey(event.target.value)}
                >
                  {API_KEY_PROVIDERS.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.label}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="text-xs font-medium text-ink-700 block mb-1">Credential Source Option</label>
                <div className="grid grid-cols-2 gap-2 p-1 bg-paper-100 rounded-xl border border-line">
                  <button
                    type="button"
                    onClick={() => setCredentialMode('env')}
                    className={`py-1.5 px-3 rounded-lg text-xs font-semibold transition ${
                      credentialMode === 'env'
                        ? 'bg-paper-50 text-pine shadow-xs border border-pine/30'
                        : 'text-ink-500 hover:text-ink'
                    }`}
                  >
                    Platform .env
                  </button>
                  <button
                    type="button"
                    onClick={() => setCredentialMode('byok')}
                    className={`py-1.5 px-3 rounded-lg text-xs font-semibold transition ${
                      credentialMode === 'byok'
                        ? 'bg-paper-50 text-ink shadow-xs border border-line'
                        : 'text-ink-500 hover:text-ink'
                    }`}
                  >
                    Custom BYOK
                  </button>
                </div>
              </div>
            </div>

            {credentialMode === 'env' ? (
              <div className="p-3.5 rounded-xl bg-pine/5 border border-pine/20 text-xs text-ink-700 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div className="space-y-0.5">
                  <div className="font-semibold text-ink flex items-center gap-1.5">
                    <span className="w-2 h-2 rounded-full bg-pine" />
                    <span>Using Server Environment Credentials ({selectedProviderMeta.envHint})</span>
                  </div>
                  <p className="text-[11px] text-ink-500">
                    Dristik will authenticate {selectedProviderMeta.label} directly using the server&apos;s <code className="font-mono">.env</code> configuration without requiring you to enter a key.
                  </p>
                </div>
                <button className="btn-primary px-4 py-2 text-xs shrink-0" type="submit" disabled={busy}>
                  {busy ? 'Verifying .env...' : `Verify & Use Server .env`}
                </button>
              </div>
            ) : (
              <div className="space-y-3 p-3.5 rounded-xl bg-paper-100/70 border border-line">
                <div className="text-xs font-semibold text-ink">
                  Bring Your Own Key (BYOK) for {selectedProviderMeta.label}
                </div>
                {selectedProviderMeta.usesBasicAuth ? (
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <input
                      className="field text-xs py-2 font-mono"
                      type="text"
                      value={dfsLogin}
                      onChange={(e) => setDfsLogin(e.target.value)}
                      placeholder="DataForSEO API Login (email)"
                      required
                    />
                    <input
                      className="field text-xs py-2 font-mono"
                      type="password"
                      autoComplete="off"
                      value={dfsPassword}
                      onChange={(e) => setDfsPassword(e.target.value)}
                      placeholder="DataForSEO API Password"
                      required
                    />
                  </div>
                ) : (
                  <input
                    className="field text-xs py-2 font-mono"
                    type="password"
                    autoComplete="off"
                    value={apiKey}
                    onChange={(event) => setApiKey(event.target.value)}
                    placeholder={`Paste custom ${selectedProviderMeta.label} API key`}
                    required
                  />
                )}
                <div className="flex justify-end">
                  <button
                    className="btn-primary px-4 py-2 text-xs"
                    type="submit"
                    disabled={busy || (selectedProviderMeta.usesBasicAuth ? !dfsLogin || !dfsPassword : !apiKey)}
                  >
                    {busy ? 'Authenticating BYOK...' : 'Save & Verify BYOK Key'}
                  </button>
                </div>
              </div>
            )}
          </form>

          {/* Brand & Competitor Profile Form */}
          <form
            className="grid sm:grid-cols-2 gap-3 border border-line rounded-2xl p-5 bg-paper-50"
            onSubmit={(event) => {
              event.preventDefault();
              run(async () => {
                await saveExternalBrand(brand, aliases.split(',').map((item) => item.trim()).filter(Boolean));
                await saveExternalCompetitors(
                  competitors.split('\n').map((line) => line.trim()).filter(Boolean).map((line) => {
                    const [name, domainValue] = line.includes(',') ? line.split(',', 2) : [line, line];
                    return { name: name.trim(), domain: (domainValue || name).trim() };
                  }),
                );
                await saveExternalLocal({
                  applicability,
                  name: businessName,
                  phone,
                  address,
                  website: domain,
                  expected_directories: directories.split(',').map((item) => item.trim()).filter(Boolean),
                });
              });
            }}
          >
            <div className="sm:col-span-2">
              <h3 className="font-semibold text-sm text-ink">Entity, Brand & Competitor Context</h3>
              <p className="text-xs text-ink-500">Used to corroborate citations, directory NAP consistency, and competitor SERP overlap.</p>
            </div>
            <label className="text-xs font-medium text-ink-700">
              Brand name
              <input className="field mt-1 text-xs py-2" value={brand} onChange={(event) => setBrand(event.target.value)} />
            </label>
            <label className="text-xs font-medium text-ink-700">
              Aliases
              <input className="field mt-1 text-xs py-2" value={aliases} onChange={(event) => setAliases(event.target.value)} placeholder="comma separated" />
            </label>
            <label className="text-xs font-medium text-ink-700 sm:col-span-2">
              Competitors
              <textarea className="field mt-1 text-xs py-2" rows={2} value={competitors} onChange={(event) => setCompetitors(event.target.value)} placeholder="Name, competitor.com" />
            </label>
            <label className="text-xs font-medium text-ink-700">
              Local applicability
              <select className="field mt-1 text-xs py-2" value={applicability} onChange={(event) => setApplicability(event.target.value)}>
                <option value="UNKNOWN">Unknown</option>
                <option value="LOCAL_BUSINESS">Local business</option>
                <option value="NON_LOCAL_BUSINESS">Not a local business</option>
              </select>
            </label>
            <label className="text-xs font-medium text-ink-700">
              Business name
              <input className="field mt-1 text-xs py-2" value={businessName} onChange={(event) => setBusinessName(event.target.value)} />
            </label>
            <label className="text-xs font-medium text-ink-700">
              Phone
              <input className="field mt-1 text-xs py-2" value={phone} onChange={(event) => setPhone(event.target.value)} />
            </label>
            <label className="text-xs font-medium text-ink-700">
              Address
              <input className="field mt-1 text-xs py-2" value={address} onChange={(event) => setAddress(event.target.value)} />
            </label>
            <label className="text-xs font-medium text-ink-700 sm:col-span-2">
              Expected directories
              <input className="field mt-1 text-xs py-2" value={directories} onChange={(event) => setDirectories(event.target.value)} placeholder="comma separated hosts" />
            </label>
            <div className="sm:col-span-2 flex flex-wrap gap-2 pt-2">
              <button className="btn-secondary px-4 py-1.5 text-xs" type="submit" disabled={busy}>
                Save Profile
              </button>
              <button className="btn-primary px-4 py-1.5 text-xs" type="button" disabled={busy || !domain} onClick={() => run(() => syncExternal(domain))}>
                Sync Connected Providers
              </button>
            </div>
          </form>
        </div>
      </div>
    </div>
  );
}
