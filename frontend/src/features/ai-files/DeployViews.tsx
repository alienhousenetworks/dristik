import { useEffect, useState } from 'react';
import { relativeTime } from '@/components/measurement/types';
import { Card, Empty, Loading, MutationError, Td, Th, btn, input, primary, sel } from '@/features/brand-vault/ui';
import { cn } from '@/lib/cn';
import {
  FILE_NAMES, useDeployments, useFMutation, useInstructions, useIntegrations, useMeta, useSettings,
  type Settings, type TargetCfg,
} from './api';
import type { FViewProps } from './AiFilesPage';
import { DeploymentLog } from './ReleaseViews';
import { CodeBlock } from './ui';

const PUSH = new Set(['github_pr', 'cloudflare_worker', 'customer_hosted']);

function TargetConfig({ pid, target, cfg, onSave, saving }: { pid: string; target: string; cfg: TargetCfg; onSave: (c: TargetCfg) => void; saving: boolean }) {
  const ints = useIntegrations(pid);
  const [c, setC] = useState<TargetCfg>(cfg);
  const [secret, setSecret] = useState<string | null>(null);
  const rotate = useFMutation<Record<string, never>, { secret: string }>(pid, 'post', () => '/webhook-secret', () => ({}));
  useEffect(() => { setC(cfg); }, [JSON.stringify(cfg)]); // eslint-disable-line react-hooks/exhaustive-deps
  const list = (provider: string) => (ints.data?.integrations ?? []).filter((i) => i.provider === provider);
  return (
    <div className="space-y-2 text-[12px]">
      <label className="flex items-center gap-2"><input type="checkbox" checked={c.enabled} onChange={(e) => setC({ ...c, enabled: e.target.checked })} />Use this target when publishing and rolling back</label>
      {target === 'cloudflare_worker' && (
        <div className="flex flex-wrap gap-3">
          <label>Mode <select className={sel} value={c.mode ?? 'pull'} onChange={(e) => setC({ ...c, mode: e.target.value as 'pull' | 'kv' })}>
            <option value="pull">Pull from Dristik (instant rollback)</option><option value="kv">Push to Workers KV</option>
          </select></label>
          {c.mode === 'kv' && (
            <label>Cloudflare connection <select className={sel} value={c.integration_id ?? ''} onChange={(e) => setC({ ...c, integration_id: e.target.value || null })}>
              <option value="">Choose…</option>{list('cloudflare_edge').map((i) => <option key={i.integration_id} value={i.integration_id}>{i.name}</option>)}
            </select></label>
          )}
        </div>
      )}
      {target === 'github_pr' && (
        <div className="space-y-2">
          <div className="flex flex-wrap gap-3">
            <label>GitHub connection <select className={sel} value={c.integration_id ?? ''} onChange={(e) => setC({ ...c, integration_id: e.target.value || null })}>
              <option value="">Choose…</option>{list('github').map((i) => <option key={i.integration_id} value={i.integration_id}>{i.name}{i.repository ? ` (${i.repository})` : ''}</option>)}
            </select></label>
            <label>Base branch <input className={cn(input, 'w-32')} value={c.base_branch ?? 'main'} onChange={(e) => setC({ ...c, base_branch: e.target.value })} /></label>
          </div>
          {!list('github').length && <p className="text-ink-muted">No GitHub connection yet. Connect one in Integrations.</p>}
          <div className="grid gap-2 md:grid-cols-3">
            {Object.entries(FILE_NAMES).map(([k, n]) => (
              <label key={k}>Path for {n}<input className={cn(input, 'font-mono')} placeholder={`public/${n}`} value={c.paths?.[k] ?? ''}
                onChange={(e) => setC({ ...c, paths: { ...(c.paths ?? {}), [k]: e.target.value } })} /></label>
            ))}
          </div>
        </div>
      )}
      {target === 'customer_hosted' && (
        <div className="space-y-2">
          <label className="block">Webhook URL (optional, https; called on every publish and rollback)
            <input className={input} placeholder="https://deploy.example.com/hooks/dristik" value={c.webhook_url ?? ''} onChange={(e) => setC({ ...c, webhook_url: e.target.value || null })} />
          </label>
          <div className="flex items-center gap-2">
            <button type="button" className={btn} onClick={() => rotate.mutate({}, { onSuccess: (r) => setSecret(r.secret) })}>{cfg.webhook_secret_set ? 'Rotate signing secret' : 'Create signing secret'}</button>
            {secret && <code className="rounded bg-elevated px-1.5 py-0.5 font-mono text-[11px]">{secret}</code>}
          </div>
          {secret && <p className="text-[11px] text-severity-medium">Copy it now: it is not shown again.</p>}
        </div>
      )}
      <button type="button" className={primary} disabled={saving} onClick={() => onSave(c)}>Save</button>
    </div>
  );
}

export function DeployView({ pid, domain }: FViewProps) {
  const meta = useMeta(pid);
  const st = useSettings(pid);
  const deps = useDeployments(pid);
  const [target, setTarget] = useState<string | null>(null);
  const [newKey, setNewKey] = useState<string | null>(null);
  const [label, setLabel] = useState('');
  const save = useFMutation<Partial<Settings> & { targets: Record<string, TargetCfg> }>(pid, 'put', () => '/settings');
  const createKey = useFMutation<{ label: string }, { key: string }>(pid, 'post', () => '/keys');
  const revoke = useFMutation<{ id: string }>(pid, 'delete', (b) => `/keys/${b.id}`);
  const redeploy = useFMutation<{ target: string }>(pid, 'post', (b) => `/deploy/${b.target}/redeploy`, () => ({}));
  const chosen = target ?? Object.entries(st.data?.targets ?? {}).find(([, v]) => v.enabled)?.[0] ?? 'cloudflare_worker';
  const ins = useInstructions(pid, chosen);
  if (!meta.data || !st.data || !deps.data) return <Loading q={!meta.data ? meta : !st.data ? st : deps} />;
  const targets = st.data.targets;
  const active = (deps.data.keys ?? []).filter((k) => !k.revoked_at);
  return (
    <div className="space-y-4">
      <div className="grid gap-4 xl:grid-cols-[18rem_minmax(0,1fr)]">
        <Card title="Targets">
          <ul className="space-y-1">
            {Object.entries(meta.data.targets).map(([id, t]) => (
              <li key={id}>
                <button type="button" onClick={() => setTarget(id)} aria-current={chosen === id ? 'true' : undefined}
                  className={cn('w-full rounded-control px-2 py-1.5 text-left text-[12px]', chosen === id ? 'bg-accent/10 font-medium text-accent' : 'hover:bg-elevated')}>
                  {t.label}{targets[id]?.enabled && <span className="ml-1 text-[10px] font-semibold text-status-ok">ON</span>}
                  <span className="block text-[11px] font-normal text-ink-muted">{t.summary}</span>
                </button>
              </li>
            ))}
          </ul>
        </Card>
        <div className="space-y-4">
          <Card title={meta.data.targets[chosen]?.label ?? chosen} actions={targets[chosen]?.enabled && PUSH.has(chosen) && st.data.published_release_id ? (
            <button type="button" className={btn} disabled={redeploy.isPending} onClick={() => redeploy.mutate({ target: chosen })}>Redeploy published release</button>) : undefined}>
            <TargetConfig pid={pid} target={chosen} cfg={targets[chosen] ?? { enabled: false }} saving={save.isPending}
              onSave={(c) => save.mutate({ targets: { [chosen]: { ...c, webhook_secret_set: undefined } as TargetCfg } })} />
            <MutationError error={save.error ?? redeploy.error} />
          </Card>
          <Card title="Set up">
            {!ins.data ? <Loading q={ins} /> : (
              <div className="space-y-3">
                <ol className="list-decimal space-y-1 pl-5 text-[12px]">{ins.data.steps.map((s, i) => <li key={i}>{s.replace(/example\.com/g, domain)}</li>)}</ol>
                {ins.data.code && (
                  <div>
                    <div className="mb-1 flex items-center justify-between text-[11px] text-ink-muted">
                      <span>{ins.data.filename}</span>
                      <button type="button" className={btn} onClick={() => void navigator.clipboard?.writeText(ins.data!.code)}>Copy</button>
                    </div>
                    <CodeBlock label={`${ins.data.label} code`}>{ins.data.code}</CodeBlock>
                  </div>
                )}
                {ins.data.notes.map((n, i) => <p key={i} className="text-[11px] text-ink-muted">{n}</p>)}
              </div>
            )}
          </Card>
        </div>
      </div>
      <Card title="Pull keys" actions={
        <div className="flex items-center gap-2">
          <input className={cn(input, 'w-40')} placeholder="Label (e.g. worker)" value={label} onChange={(e) => setLabel(e.target.value)} aria-label="Key label" />
          <button type="button" className={primary} onClick={() => createKey.mutate({ label }, { onSuccess: (r) => { setNewKey(r.key); setLabel(''); } })}>Create pull key</button>
        </div>}>
        <p className="mb-2 text-[11px] text-ink-muted">The Worker, WordPress plugin or your server sends this key to read the published files. Only a hash is stored; revoke a key and anything using it falls back to your own files.</p>
        {newKey && <div role="status" className="mb-2 rounded-control border border-severity-medium/40 bg-severity-medium/5 p-2 text-[12px]">New key (copy it now, it is not shown again): <code className="font-mono">{newKey}</code></div>}
        {!active.length ? <Empty>No active keys.</Empty> : (
          <table className="w-full">
            <thead><tr><Th>Key</Th><Th>Label</Th><Th>Created</Th><Th>Last used</Th><Th /></tr></thead>
            <tbody>{active.map((k) => (
              <tr key={k.key_id} className="border-t border-line-subtle text-[12px]">
                <Td className="font-mono">{k.prefix}…</Td><Td>{k.label ?? '—'}</Td><Td>{relativeTime(k.created_at)} · {k.created_by}</Td>
                <Td>{k.last_used_at ? relativeTime(k.last_used_at) : 'Never'}</Td>
                <Td><button type="button" className={btn} onClick={() => revoke.mutate({ id: k.key_id })}>Revoke</button></Td>
              </tr>
            ))}</tbody>
          </table>
        )}
        <MutationError error={createKey.error ?? revoke.error} />
      </Card>
      <Card title="Deployment log"><DeploymentLog items={deps.data.deployments} targets={meta.data.targets} /></Card>
    </div>
  );
}
