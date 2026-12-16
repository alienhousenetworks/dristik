import { useEffect, useState, type FormEvent } from 'react';
import * as Dialog from '@radix-ui/react-dialog';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { ExternalLink, KeyRound, LogIn, Server, X } from 'lucide-react';
import { API_BASE, api, ApiError } from '@/api/client';
import {
  DATA_PULL_PROVIDERS,
  integrationsApi,
  type ConnectionMode,
  type DataPull,
  type IndexNowKey,
  type ProviderEntry,
  type Verification,
} from '@/api/integrations';
import { ConfirmDialog } from '@/components/states/ConfirmDialog';
import { StatusBadge } from './StatusBadge';

const MODE_LABEL: Record<ConnectionMode, string> = {
  oauth: 'Sign in',
  byok: 'Your API key',
  builtin: 'Dristik key',
};

const MODE_ICON: Record<ConnectionMode, typeof LogIn> = { oauth: LogIn, byok: KeyRound, builtin: Server };

function errorText(err: unknown): string | null {
  if (!err) return null;
  if (err instanceof ApiError) return err.detail;
  if (err instanceof Error) return err.message;
  return String(err);
}

function fmt(ts: string | null | undefined): string {
  if (!ts) return '—';
  const d = new Date(ts);
  return Number.isNaN(d.getTime()) ? ts : d.toLocaleString();
}

export function ConnectDialog({
  provider,
  creditBalance,
  open,
  onClose,
}: {
  provider: ProviderEntry | null;
  creditBalance: number | null;
  open: boolean;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const connection = provider?.connection ?? null;
  const preferred: ConnectionMode | undefined = provider
    ? (provider.available_modes.find((m) => m === connection?.mode) ?? provider.available_modes[0] ?? provider.modes[0])
    : undefined;
  const [mode, setMode] = useState<ConnectionMode | undefined>(preferred);
  const [values, setValues] = useState<Record<string, string>>({});
  const [shop, setShop] = useState('');
  const [editing, setEditing] = useState(!connection);
  const [lastResult, setLastResult] = useState<Verification | null>(null);
  const [pipelineNote, setPipelineNote] = useState<string | null>(null);
  const [confirmDisconnect, setConfirmDisconnect] = useState(false);
  const [pulled, setPulled] = useState<DataPull | null>(null);
  const [indexNowKey, setIndexNowKey] = useState<IndexNowKey | null>(null);

  useEffect(() => {
    setMode(preferred);
    setValues({});
    setShop('');
    setEditing(!connection);
    setLastResult(null);
    setPulled(null);
    setIndexNowKey(null);
    // Reset only when a different provider opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [provider?.key, open]);

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ['integrations'] });
  };

  const connectMutation = useMutation({
    mutationFn: async () => {
      if (!provider || !mode) throw new Error('Choose how to connect.');
      if (connection && mode !== 'oauth') {
        return integrationsApi.updateCredentials(connection.id, { mode, values: mode === 'byok' ? values : undefined });
      }
      return integrationsApi.connect({ provider: provider.key, mode, values: mode === 'byok' ? values : undefined });
    },
    onSuccess: (res) => {
      setLastResult(res.verification);
      const bp = 'backlink_pipeline' in res ? res.backlink_pipeline : undefined;
      setPipelineNote(
        bp?.status === 'FAILED'
          ? `Connected, but backlink reports could not use this key yet: ${bp.detail ?? 'unknown error'}`
          : bp?.status === 'NOT_MIRRORED'
            ? bp.detail ?? null
            : null,
      );
      setValues({});
      setEditing(false);
      refresh();
    },
  });

  const oauthMutation = useMutation({
    mutationFn: async () => {
      if (!provider) throw new Error('No provider selected.');
      const start = await integrationsApi.oauthStart(provider.key, provider.oauth.needs_shop ? { shop: shop.trim() } : {});
      if (start.method === 'GET') {
        window.location.assign(start.url);
        return;
      }
      const res = await api.post<{ authorize_url?: string }>(start.url, start.body ?? {});
      if (!res.authorize_url) throw new Error('The provider did not return a sign-in address.');
      window.location.assign(res.authorize_url);
    },
  });

  const githubAppMutation = useMutation({
    mutationFn: async () => {
      const start = await integrationsApi.githubAppStart();
      window.location.assign(start.url);
    },
  });

  const pullMutation = useMutation({
    mutationFn: () => integrationsApi.pullData(connection!.id),
    onSuccess: (res) => {
      setPulled(res.data);
      refresh();
    },
  });

  const indexNowMutation = useMutation({
    mutationFn: (siteUrl: string) => integrationsApi.generateIndexNowKey(siteUrl),
    onSuccess: (res) => {
      setIndexNowKey(res);
      setValues((v) => ({ ...v, api_key: res.key, site_url: res.site_url, key_location: res.key_location }));
    },
  });

  const testMutation = useMutation({
    mutationFn: () => integrationsApi.test(connection!.id),
    onSuccess: (res) => {
      setLastResult(res.verification);
      refresh();
    },
  });

  const disconnectMutation = useMutation({
    mutationFn: () => integrationsApi.disconnect(connection!.id),
    onSuccess: () => {
      setConfirmDisconnect(false);
      refresh();
      onClose();
    },
  });

  if (!provider) return null;

  const submitByok = (e: FormEvent) => {
    e.preventDefault();
    connectMutation.mutate();
  };

  const err =
    errorText(connectMutation.error) ??
    errorText(oauthMutation.error) ??
    errorText(testMutation.error) ??
    errorText(pullMutation.error) ??
    errorText(githubAppMutation.error) ??
    errorText(indexNowMutation.error) ??
    errorText(disconnectMutation.error);

  const showForm = editing || !connection;

  return (
    <>
      <Dialog.Root open={open} onOpenChange={(o) => (!o ? onClose() : undefined)}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-40 bg-black/35" />
          <Dialog.Content
            aria-describedby="connect-desc"
            className="fixed right-0 top-0 z-50 flex h-full w-full max-w-md flex-col overflow-y-auto border-l border-line-subtle bg-surface p-6 shadow-[var(--shadow-popover)]"
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <Dialog.Title className="text-[18px] font-semibold text-ink-primary">{provider.label}</Dialog.Title>
                <p id="connect-desc" className="mt-1 text-[13px] text-ink-secondary">{provider.description}</p>
              </div>
              <Dialog.Close aria-label="Close" className="rounded-control p-1 text-ink-muted hover:bg-elevated hover:text-ink-primary">
                <X className="h-4 w-4" />
              </Dialog.Close>
            </div>

            <div className="mt-3 flex flex-wrap items-center gap-2">
              <StatusBadge status={provider.status} />
              {provider.docs_url ? (
                <a href={provider.docs_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-[12px] text-accent hover:underline">
                  Provider docs <ExternalLink className="h-3 w-3" />
                </a>
              ) : null}
              {provider.key === 'wordpress_self_hosted' ? (
                <a href={`${API_BASE}/connectors/wordpress/download-plugin`} className="text-[12px] text-accent hover:underline" title="Optional. Lets Dristik read the site and add schema and meta tags through a scoped key.">
                  Download the Dristik plugin (optional)
                </a>
              ) : null}
            </div>

            {connection ? (
              <section className="mt-5 rounded-card border border-line-subtle bg-canvas p-4 text-[12px]">
                <dl className="grid grid-cols-[auto,1fr] gap-x-4 gap-y-1.5">
                  <dt className="text-ink-muted">Connected with</dt>
                  <dd className="text-ink-primary">{MODE_LABEL[connection.mode]}</dd>
                  {connection.secret_hint ? (
                    <>
                      <dt className="text-ink-muted">Saved key</dt>
                      <dd className="font-mono text-ink-primary">{connection.secret_hint}</dd>
                    </>
                  ) : null}
                  {connection.model ? (
                    <>
                      <dt className="text-ink-muted">Model</dt>
                      <dd className="font-mono text-ink-primary">{connection.model}</dd>
                    </>
                  ) : null}
                  <dt className="text-ink-muted">Last verified</dt>
                  <dd className="text-ink-primary">{fmt(connection.last_verified_at)}</dd>
                  <dt className="text-ink-muted">Last data sync</dt>
                  <dd className="text-ink-primary">{fmt(connection.last_sync_ok_at)}</dd>
                </dl>
                {connection.last_error ? (
                  <p className="mt-3 rounded-control bg-[var(--sev-critical-bg)] px-2.5 py-1.5 text-[var(--sev-critical)]">{connection.last_error}</p>
                ) : null}
                <div className="mt-4 flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={() => testMutation.mutate()}
                    disabled={testMutation.isPending}
                    className="rounded-control border border-line-subtle bg-surface px-3 py-1.5 text-[12px] font-medium text-ink-primary hover:bg-elevated disabled:opacity-60"
                  >
                    {testMutation.isPending ? 'Testing…' : 'Test connection'}
                  </button>
                  {DATA_PULL_PROVIDERS[provider.key] ? (
                    <button
                      type="button"
                      onClick={() => pullMutation.mutate()}
                      disabled={pullMutation.isPending}
                      className="rounded-control border border-line-subtle bg-surface px-3 py-1.5 text-[12px] font-medium text-ink-primary hover:bg-elevated disabled:opacity-60"
                    >
                      {pullMutation.isPending ? 'Pulling…' : DATA_PULL_PROVIDERS[provider.key]}
                    </button>
                  ) : null}
                  {!editing ? (
                    <button
                      type="button"
                      onClick={() => setEditing(true)}
                      className="rounded-control border border-line-subtle bg-surface px-3 py-1.5 text-[12px] font-medium text-ink-primary hover:bg-elevated"
                    >
                      Change credentials
                    </button>
                  ) : null}
                  <button
                    type="button"
                    onClick={() => setConfirmDisconnect(true)}
                    className="rounded-control border border-[var(--sev-critical)]/40 px-3 py-1.5 text-[12px] font-medium text-[var(--sev-critical)] hover:bg-[var(--sev-critical-bg)]"
                  >
                    Disconnect
                  </button>
                </div>
              </section>
            ) : null}

            {pulled ? (
              <section className="mt-4 rounded-card border border-line-subtle bg-canvas p-3 text-[12px] text-ink-secondary">
                {pulled.assistants ? (
                  <>
                    <p className="font-medium text-ink-primary">AI referral sessions: {pulled.total_ai_sessions ?? 0}</p>
                    <ul className="mt-1 space-y-0.5">
                      {pulled.assistants.map((a) => (
                        <li key={a.assistant}>
                          {a.assistant}: {a.sessions} <span className="text-ink-muted">({a.classifications.join(', ').toLowerCase().replace(/_/g, ' ')})</span>
                        </li>
                      ))}
                    </ul>
                    {pulled.limitation ? <p className="mt-2 text-ink-muted">{pulled.limitation}</p> : null}
                  </>
                ) : (
                  <p>
                    Retrieved {pulled.rows?.length ?? 0} {pulled.resource}
                    {pulled.complete === false ? ' (more exist; showing the most recent)' : ''}.
                    {pulled.note ? ` ${pulled.note}` : ''}
                  </p>
                )}
              </section>
            ) : null}

            {lastResult ? (
              <p
                role="status"
                className={`mt-4 rounded-control px-3 py-2 text-[12px] ${
                  lastResult.ok ? 'bg-accent-soft text-accent' : 'bg-[var(--sev-critical-bg)] text-[var(--sev-critical)]'
                }`}
              >
                {lastResult.message}
              </p>
            ) : null}
            {pipelineNote ? (
              <p role="status" className="mt-2 rounded-control bg-status-degraded-bg px-3 py-2 text-[12px] text-status-degraded">
                {pipelineNote}
              </p>
            ) : null}

            {showForm ? (
              <section className="mt-5">
                {provider.modes.length > 1 ? (
                  <div role="tablist" aria-label="Connection method" className="flex gap-1 rounded-control bg-elevated p-1">
                    {provider.modes.map((m) => {
                      const Icon = MODE_ICON[m];
                      const available = provider.available_modes.includes(m);
                      return (
                        <button
                          key={m}
                          role="tab"
                          type="button"
                          aria-selected={mode === m}
                          disabled={!available}
                          title={available ? undefined : 'Not configured on this deployment'}
                          onClick={() => setMode(m)}
                          className={`flex flex-1 items-center justify-center gap-1.5 rounded-[6px] px-2 py-1.5 text-[12px] font-medium disabled:cursor-not-allowed disabled:opacity-40 ${
                            mode === m ? 'bg-surface text-ink-primary shadow-sm' : 'text-ink-secondary hover:text-ink-primary'
                          }`}
                        >
                          <Icon className="h-3.5 w-3.5" />
                          {MODE_LABEL[m]}
                        </button>
                      );
                    })}
                  </div>
                ) : null}

                {provider.available_modes.length === 0 ? (
                  <p className="mt-4 text-[13px] text-ink-secondary">
                    This provider is not configured on this deployment yet. Ask your Dristik administrator to set it up.
                  </p>
                ) : mode === 'oauth' ? (
                  <div className="mt-4 space-y-3">
                    <p className="text-[13px] text-ink-secondary">
                      You will be sent to {provider.label} to approve read access. Dristik stores the token encrypted and only for this organization.
                    </p>
                    {provider.oauth.needs_shop ? (
                      <div>
                        <label htmlFor="cd-shop" className="block text-[12px] font-medium text-ink-secondary">Store address</label>
                        <input
                          id="cd-shop"
                          value={shop}
                          placeholder="your-store.myshopify.com"
                          onChange={(e) => setShop(e.target.value)}
                          className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[14px]"
                        />
                      </div>
                    ) : null}
                    <button
                      type="button"
                      onClick={() => oauthMutation.mutate()}
                      disabled={oauthMutation.isPending || (provider.oauth.needs_shop && !shop.trim())}
                      className="w-full rounded-control bg-accent px-4 py-2.5 text-[14px] font-medium text-white hover:bg-accent-hover disabled:opacity-60"
                    >
                      {oauthMutation.isPending ? 'Opening…' : `Connect with ${provider.label}`}
                    </button>
                    {provider.github_app?.configured ? (
                      <>
                        <p className="text-[12px] text-ink-secondary">
                          For pull-request remediation, install the Dristik GitHub App instead. You choose exactly which repositories it can access.
                        </p>
                        <button
                          type="button"
                          onClick={() => githubAppMutation.mutate()}
                          disabled={githubAppMutation.isPending}
                          className="w-full rounded-control border border-line-subtle bg-surface px-4 py-2.5 text-[14px] font-medium text-ink-primary hover:bg-elevated disabled:opacity-60"
                        >
                          {githubAppMutation.isPending ? 'Opening…' : 'Install the GitHub App'}
                        </button>
                      </>
                    ) : null}
                  </div>
                ) : mode === 'builtin' ? (
                  <div className="mt-4 space-y-3 text-[13px] text-ink-secondary">
                    <p>Use Dristik&apos;s own {provider.label} account. Nothing to paste.</p>
                    <p className="rounded-control bg-elevated p-3 text-[12px]">
                      {provider.builtin.cost_credits_per_call > 0
                        ? `${provider.builtin.cost_credits_per_call} credit(s) per request. `
                        : 'No per-request charge. '}
                      {provider.builtin.cost_note}
                      {creditBalance !== null ? ` Current balance: ${creditBalance} credits.` : ''}
                    </p>
                    <button
                      type="button"
                      onClick={() => connectMutation.mutate()}
                      disabled={connectMutation.isPending}
                      className="w-full rounded-control bg-accent px-4 py-2.5 text-[14px] font-medium text-white hover:bg-accent-hover disabled:opacity-60"
                    >
                      {connectMutation.isPending ? 'Verifying…' : 'Use Dristik key'}
                    </button>
                  </div>
                ) : mode === 'byok' ? (
                  <form onSubmit={submitByok} className="mt-4 space-y-3" autoComplete="off">
                    {provider.key === 'indexnow' ? (
                      <div className="rounded-control bg-elevated p-3 text-[12px] text-ink-secondary">
                        {indexNowKey ? (
                          <p>
                            {indexNowKey.instructions} File: <span className="font-mono text-ink-primary">{indexNowKey.file_name}</span>
                          </p>
                        ) : (
                          <button
                            type="button"
                            disabled={!values.site_url || indexNowMutation.isPending}
                            onClick={() => indexNowMutation.mutate(values.site_url ?? '')}
                            className="font-medium text-accent hover:underline disabled:opacity-50"
                          >
                            {indexNowMutation.isPending ? 'Generating…' : 'Generate a key for the site URL below'}
                          </button>
                        )}
                      </div>
                    ) : null}
                    {provider.byok_fields.map((f) => (
                      <div key={f.name}>
                        <label htmlFor={`cd-${f.name}`} className="block text-[12px] font-medium text-ink-secondary">
                          {f.label}
                          {f.required ? null : <span className="ml-1 text-ink-muted">(optional)</span>}
                        </label>
                        <input
                          id={`cd-${f.name}`}
                          name={f.name}
                          type={f.secret ? 'password' : 'text'}
                          required={f.required}
                          autoComplete={f.secret ? 'new-password' : 'off'}
                          spellCheck={false}
                          placeholder={f.placeholder}
                          value={values[f.name] ?? ''}
                          onChange={(e) => setValues((v) => ({ ...v, [f.name]: e.target.value }))}
                          className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 font-mono text-[13px]"
                        />
                        {f.help ? <p className="mt-1 text-[11px] text-ink-muted">{f.help}</p> : null}
                      </div>
                    ))}
                    <p className="text-[11px] text-ink-muted">
                      Dristik checks the key with {provider.label} before saving it. Saved keys are encrypted and never shown again.
                    </p>
                    <button
                      type="submit"
                      disabled={connectMutation.isPending}
                      className="w-full rounded-control bg-accent px-4 py-2.5 text-[14px] font-medium text-white hover:bg-accent-hover disabled:opacity-60"
                    >
                      {connectMutation.isPending ? 'Verifying…' : connection ? 'Verify and replace' : 'Verify and connect'}
                    </button>
                  </form>
                ) : null}
              </section>
            ) : null}

            {provider.unimplemented.length > 0 ? (
              <p className="mt-5 text-[11px] text-ink-muted">
                Not available yet: {provider.unimplemented.map((u) => u.replace(/_/g, ' ')).join(', ')}.
              </p>
            ) : null}

            {err ? (
              <div role="alert" className="mt-4 rounded-control border border-[var(--sev-critical)]/30 bg-[var(--sev-critical-bg)] px-3 py-2 text-[12px] text-[var(--sev-critical)]">
                {err}
              </div>
            ) : null}
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>

      <ConfirmDialog
        open={confirmDisconnect}
        title={`Disconnect ${provider.label}?`}
        description="Dristik deletes the stored credentials and, where the provider supports it, revokes the authorization. Audits will stop using this data source."
        confirmLabel="Disconnect"
        destructive
        pending={disconnectMutation.isPending}
        onConfirm={() => disconnectMutation.mutate()}
        onCancel={() => setConfirmDisconnect(false)}
      />
    </>
  );
}
