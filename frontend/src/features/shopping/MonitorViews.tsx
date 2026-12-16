import { MonitorRuns, SourceSettings } from './ShoppingExtras';
import { useRef, useState } from 'react';
import { CheckCircle2, EyeOff, HelpCircle } from 'lucide-react';
import { relativeTime } from '@/components/measurement/types';
import { cn } from '@/lib/cn';
import { Card, Empty, Loading, MutationError, Td, Th, Tile, btn, input, link, primary, sel } from '@/features/brand-vault/ui';
import {
  useChanges, useConnections, useHistory, useMeta, useObservation, useOverview, useProducts, usePrompts, useSettings,
  useSMutation, useSources, useSyncs, type FieldStatus, type ObsProduct, type Sync,
} from './api';
import type { SViewProps } from './ShoppingPage';

const FS: Record<FieldStatus, { text: string; Icon: typeof CheckCircle2; cls: string }> = {
  OBSERVED: { text: 'Observed', Icon: CheckCircle2, cls: 'text-status-ok' },
  NOT_IN_RESPONSE: { text: 'Not in response', Icon: HelpCircle, cls: 'text-ink-secondary' },
  UNOBSERVABLE: { text: 'UNOBSERVABLE', Icon: EyeOff, cls: 'text-ink-muted italic' },
};
export function FieldBadge({ s }: { s: FieldStatus | undefined }) {
  if (!s) return <span className="text-[11px] text-ink-muted">—</span>;
  const { text, Icon, cls } = FS[s];
  return <span className={cn('inline-flex items-center gap-0.5 whitespace-nowrap text-[11px]', cls)}><Icon className="h-3 w-3" aria-hidden />{text}</span>;
}
export const surfaceName = (k: string) => k.replace(/_/g, ' ').replace(/\bai\b/g, 'AI');
export const money = (v: number | null | undefined, cur?: string | null) => (v === null || v === undefined ? '—' : `${v.toLocaleString()}${cur ? ` ${cur}` : ''}`);
const STATUS_TEXT: Record<string, string> = {
  OBSERVED: 'observed', NO_PRODUCTS: 'no products shown', UNOBSERVABLE: 'UNOBSERVABLE', FAILED: 'failed',
  NOT_CONNECTED: 'not connected', BUDGET_EXCEEDED: 'out of credits',
};
export const statusText = (s: string) => STATUS_TEXT[s] ?? s.toLowerCase();

// ------------------------------------------------------------------------------ overview
export function OverviewView({ pid, goTo }: SViewProps) {
  const q = useOverview(pid);
  const meta = useMeta(pid);
  const run = useSMutation<Record<string, never>, { status: string; planned: number }>(pid, 'post', () => '/run');
  if (!q.data) return <Loading q={q} />;
  const d = q.data;
  const fields = Object.keys(d.fields);
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Tile label="Catalogue products" value={d.catalogue.active_products} sub={`${d.catalogue.groups} product groups`} />
        <Tile label="Shown by AI (30 days)" value={d.catalogue.seen} sub={`${d.catalogue.never_seen} never shown`} />
        <Tile label="Displayed products linked to a SKU" value={d.rows.matched} sub={`${d.rows.possible} to review · ${d.rows.unmatched} unmatched (kept)`} />
        <Tile label="Observations" value={d.observations.answered} sub={`${d.observations.unobservable} unobservable · ${d.observations.failed_or_blocked} failed or blocked`} />
      </div>
      <Card title="What each AI shopping surface shows, and what Dristik can see" actions={
        <div className="flex items-center gap-2">
          {d.last_run && <span className="text-[11px] text-ink-muted">last run {relativeTime(d.last_run.started_at)} · {d.last_run.status.toLowerCase()}</span>}
          <button type="button" className={primary} disabled={run.isPending || !d.prompts} onClick={() => run.mutate({})}>Run shopping questions</button>
        </div>}>
        {run.data && <p role="status" className="mb-2 text-[12px]">Queued {run.data.planned} observations. Paid provider calls use credits.</p>}
        <MutationError error={run.error} />
        <div className="overflow-x-auto">
          <table className="w-full text-[12px]">
            <thead><tr><Th>Surface</Th><Th>You present</Th>{fields.map((f) => <Th key={f}>{d.fields[f]}</Th>)}</tr></thead>
            <tbody>{Object.entries(d.surfaces).map(([k, s]) => (
              <tr key={k} className="border-t border-line-subtle align-top">
                <Td><span className="font-medium">{s.name}</span><span className="block max-w-[260px] text-[11px] text-ink-muted">{s.method ?? 'No collection method'}</span></Td>
                <Td>{!s.observable ? <FieldBadge s="UNOBSERVABLE" /> : s.own_presence_rate === null ? <span className="text-ink-muted">not run</span> : `${s.own_presence_rate}% of ${s.answered}`}</Td>
                {fields.map((f) => <Td key={f}><FieldBadge s={s.field_status[f] ?? (meta.data?.surfaces.find((x) => x.key === k)?.capabilities[f] === 'UNOBSERVABLE' ? 'UNOBSERVABLE' : undefined)} /></Td>)}
              </tr>
            ))}</tbody>
          </table>
        </div>
        <p className="mt-2 text-[11px] text-ink-muted">Field status comes from each surface's latest answer. “Not in response” means the method could carry the field but this answer had none; UNOBSERVABLE means the method cannot see it, so nothing is filled in.</p>
      </Card>
      <div className="grid gap-4 md:grid-cols-2">
        <Card title="Data issues in what AI showed">
          {!Object.keys(d.issues).length ? <Empty>No price, link, image or variant issues in matched products.</Empty> : (
            <ul className="space-y-1 text-[12px]">{Object.entries(d.issues).map(([k, v]) => <li key={k}>{k.replace(/_/g, ' ')}: <span className="font-medium">{v}</span></li>)}</ul>
          )}
          <button type="button" className={`${link} mt-2 text-[12px]`} onClick={() => goTo('health')}>Open Product Data Health</button>
        </Card>
        <Card title="Competitors shown most">
          {!d.top_competitors.length ? <Empty>No competitor products identified yet.</Empty> : (
            <ul className="space-y-1 text-[12px]">{d.top_competitors.map((c) => <li key={c.name}>{c.name}: {c.rows} products shown</li>)}</ul>
          )}
          <button type="button" className={`${link} mt-2 text-[12px]`} onClick={() => goTo('competitors')}>Open Competitor Product Intelligence</button>
        </Card>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------ prompt monitor
export function PromptMonitorView({ pid }: SViewProps) {
  const meta = useMeta(pid);
  const q = usePrompts(pid);
  const settings = useSettings(pid);
  const add = useSMutation<Record<string, unknown>>(pid, 'post', () => '/prompts');
  const patch = useSMutation<{ id: string; enabled: boolean }>(pid, 'patch', (b) => `/prompts/${b.id}`, (b) => ({ enabled: b.enabled }));
  const del = useSMutation<string>(pid, 'delete', (id) => `/prompts/${id}`);
  const run = useSMutation<{ prompt_ids?: string[] }, { planned: number }>(pid, 'post', () => '/run');
  const save = useSMutation<Record<string, unknown>>(pid, 'put', () => '/settings');
  const [text, setText] = useState('');
  const [country, setCountry] = useState('');
  const [chosen, setChosen] = useState<string[] | null>(null);
  const surfaces = meta.data?.surfaces ?? [];
  const sel_ = chosen ?? meta.data?.default_surfaces ?? [];
  const s = settings.data ?? {};
  return (
    <div className="space-y-4">
      <Card title="Add a shopping question">
        <div className="space-y-2">
          <input aria-label="Shopping question" className={input} placeholder="e.g. Best running shoes for beginners under ₹5,000" value={text} onChange={(e) => setText(e.target.value)} />
          <fieldset className="flex flex-wrap gap-3 text-[12px]"><legend className="mb-1 text-[11px] text-ink-secondary">Surfaces</legend>
            {surfaces.map((x) => (
              <label key={x.key} className="flex items-center gap-1" title={x.note}>
                <input type="checkbox" checked={sel_.includes(x.key)} onChange={(e) => setChosen(e.target.checked ? [...sel_, x.key] : sel_.filter((k) => k !== x.key))} />
                {x.name}{!x.observable && <span className="text-ink-muted"> (UNOBSERVABLE)</span>}
              </label>
            ))}
          </fieldset>
          <div className="flex gap-2">
            <input aria-label="Country" className={`${input} w-32`} maxLength={2} placeholder="Country, e.g. IN" value={country} onChange={(e) => setCountry(e.target.value)} />
            <button type="button" className={primary} disabled={text.trim().length < 3 || !sel_.length || add.isPending}
              onClick={() => add.mutate({ prompt_text: text, surfaces: sel_, country: country.toUpperCase() || undefined }, { onSuccess: () => setText('') })}>Add</button>
          </div>
          <MutationError error={add.error} />
        </div>
      </Card>
      <Card title={`Shopping questions (${q.data?.prompts.length ?? 0}/${q.data?.limit ?? 50})`} actions={
        <button type="button" className={primary} disabled={run.isPending || !q.data?.prompts.length} onClick={() => run.mutate({})}>Run all now</button>}>
        {run.data && <p role="status" className="mb-2 text-[12px]">Queued {run.data.planned} observations.</p>}
        <MutationError error={run.error ?? patch.error ?? del.error} />
        {!q.data ? <Loading q={q} /> : !q.data.prompts.length ? <Empty>No shopping questions yet.</Empty> : (
          <table className="w-full text-[12px]">
            <thead><tr><Th>Question</Th><Th>Country</Th><Th>Latest per surface</Th><Th /></tr></thead>
            <tbody>{q.data.prompts.map((p) => (
              <tr key={p.prompt_id} className={cn('border-t border-line-subtle align-top', !p.enabled && 'opacity-60')}>
                <Td>{p.prompt_text}</Td><Td>{p.country}</Td>
                <Td><ul className="space-y-0.5">{p.surfaces.map((k) => {
                  const l = p.latest[k];
                  return <li key={k}>{surfaceName(k)}: {l ? <>{statusText(l.status)}{l.status === 'OBSERVED' ? `, ${l.products} products` : ''} <span className="text-ink-muted">· {relativeTime(l.observed_at)}</span></> : <span className="text-ink-muted">not run</span>}</li>;
                })}</ul></Td>
                <Td><div className="flex flex-wrap gap-1">
                  <button type="button" className={btn} disabled={run.isPending} onClick={() => run.mutate({ prompt_ids: [p.prompt_id] })}>Run</button>
                  <button type="button" className={btn} onClick={() => patch.mutate({ id: p.prompt_id, enabled: !p.enabled })}>{p.enabled ? 'Pause' : 'Resume'}</button>
                  <button type="button" className={btn} onClick={() => { if (window.confirm('Delete this question? Past observations are kept.')) del.mutate(p.prompt_id); }}>Delete</button>
                </div></Td>
              </tr>
            ))}</tbody>
          </table>
        )}
      </Card>
      <Card title="Monitoring settings">
        {!settings.data ? <Loading q={settings} /> : (
          <form className="grid gap-2 text-[12px] md:grid-cols-2" onSubmit={(e) => {
            e.preventDefault();
            const f = new FormData(e.currentTarget);
            const list = (k: string) => String(f.get(k) || '').split(',').map((x) => x.trim()).filter(Boolean);
            save.mutate({ monitoring_enabled: f.get('monitoring_enabled') === 'on', monitor_frequency_days: Number(f.get('freq') || 7),
              own_merchant_names: list('own'), approved_merchants: list('approved'), price_tolerance_pct: Number(f.get('tol') || 1) });
          }}>
            <label className="flex items-center gap-2"><input type="checkbox" name="monitoring_enabled" defaultChecked={Boolean(s.monitoring_enabled)} />Run automatically every</label>
            <label className="flex items-center gap-2"><input name="freq" type="number" min={1} max={90} className={`${input} w-20`} defaultValue={Number(s.monitor_frequency_days ?? 7)} />days (uses credits)</label>
            <label>Your store names (comma separated)<input name="own" className={input} defaultValue={((s.own_merchant_names as string[]) ?? []).join(', ')} /></label>
            <label>Approved resellers (comma separated)<input name="approved" className={input} defaultValue={((s.approved_merchants as string[]) ?? []).join(', ')} /></label>
            <label>Price tolerance %<input name="tol" type="number" step="0.1" min={0} max={50} className={`${input} w-24`} defaultValue={Number(s.price_tolerance_pct ?? 1)} /></label>
            <div className="flex items-end"><button type="submit" className={primary} disabled={save.isPending}>Save settings</button></div>
            <MutationError error={save.error} />
          </form>
        )}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ catalogue
function SyncRow({ s }: { s: Sync }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <tr className="border-t border-line-subtle">
        <Td>{new Date(s.started_at).toLocaleString()}</Td><Td>{s.trigger}</Td><Td>{s.status.toLowerCase()}</Td>
        <Td>{['created', 'updated', 'unchanged', 'removed', 'rejected'].map((k) => `${k} ${s.counts[k] ?? 0}`).join(' · ')}</Td>
        <Td>{s.errors.length ? <button type="button" className={link} onClick={() => setOpen(!open)}>{s.errors.length} errors</button> : '—'}{s.reason && <span className="block text-[11px] text-ink-muted">{s.reason}</span>}</Td>
      </tr>
      {open && <tr><td colSpan={5} className="bg-elevated px-2 py-1">
        <ul className="max-h-48 overflow-auto text-[11px]">{s.errors.map((e, i) => <li key={i}>{e.ref ?? e.url}: {e.message}</li>)}</ul></td></tr>}
    </>
  );
}

export function CatalogueView({ pid }: SViewProps) {
  const conns = useConnections(pid);
  const src = useSources(pid);
  const prods = useProducts(pid);
  const syncs = useSyncs(pid);
  const changes = useChanges(pid);
  const add = useSMutation<Record<string, unknown>, { source_id: string }>(pid, 'post', () => '/catalog/sources');
  const sync = useSMutation<{ id: string; content?: string }, { status: string; counts?: Record<string, number>; reason?: string | null }>(pid, 'post', (b) => `/catalog/sources/${b.id}/sync`, (b) => ({ content: b.content }));
  const del = useSMutation<string>(pid, 'delete', (id) => `/catalog/sources/${id}`);
  const [kind, setKind] = useState('csv');
  const [val, setVal] = useState('');
  const [integ, setInteg] = useState('');
  const [auto, setAuto] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const kinds = conns.data?.kinds ?? {};
  const options = (conns.data?.connections ?? []).filter((c) => c.kind === kind);
  const upload = async (sourceId: string, file: File) => sync.mutate({ id: sourceId, content: await file.text() });
  const create = () => add.mutate({
    kind, auto_sync: auto, integration_id: integ || undefined,
    url: kind === 'feed_url' ? val : undefined, urls: kind === 'structured_data' ? val.split(/\s+/).filter(Boolean) : undefined,
    merchant_account_id: kind === 'merchant_center' ? val : undefined,
  }, { onSuccess: (s) => { if (kind !== 'csv') sync.mutate({ id: s.source_id }); setVal(''); } });
  return (
    <div className="space-y-4">
      <Card title="Add a catalogue source">
        <div className="flex flex-wrap items-end gap-2 text-[12px]">
          <select aria-label="Source kind" className={sel} value={kind} onChange={(e) => { setKind(e.target.value); setInteg(''); }}>
            {Object.entries(kinds).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          {['shopify', 'woocommerce', 'merchant_center'].includes(kind) && (options.length ? (
            <select aria-label="Connection" className={sel} value={integ} onChange={(e) => setInteg(e.target.value)}>
              <option value="">Choose connection</option>{options.map((o) => <option key={o.integration_id} value={o.integration_id}>{o.target ?? o.integration_id}</option>)}
            </select>) : <span className="text-ink-secondary">Connect it under Integrations first.</span>)}
          {kind === 'merchant_center' && <input aria-label="Merchant Center account ID" className={`${input} w-56`} placeholder="Account ID (optional if only one)" value={val} onChange={(e) => setVal(e.target.value)} />}
          {kind === 'feed_url' && <input aria-label="Feed URL" className={`${input} w-80`} placeholder="https://shop.example.com/feed.xml" value={val} onChange={(e) => setVal(e.target.value)} />}
          {kind === 'structured_data' && <textarea aria-label="Product page URLs" className={`${input} w-80`} rows={2} placeholder="Product page URLs or a sitemap URL" value={val} onChange={(e) => setVal(e.target.value)} />}
          {kind !== 'csv' && <label className="flex items-center gap-1"><input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} />sync daily</label>}
          <button type="button" className={primary} disabled={add.isPending || (['shopify', 'woocommerce', 'merchant_center'].includes(kind) && !integ)} onClick={create}>Add source</button>
        </div>
        <p className="mt-2 text-[11px] text-ink-muted">CSV columns: id or sku, title (required); gtin, brand, price, currency, availability, link, image_link, item_group_id, color, size, description.</p>
        <MutationError error={add.error} />
      </Card>
      <Card title="Sources">
        {sync.data && <p role="status" className="mb-2 text-[12px]">{sync.data.status === 'QUEUED' ? 'Sync started.' : `Sync ${sync.data.status.toLowerCase()}: ${Object.entries(sync.data.counts ?? {}).filter(([, v]) => v).map(([k, v]) => `${k} ${v}`).join(', ')}`}{sync.data.reason ? ` · ${sync.data.reason}` : ''}</p>}
        <MutationError error={sync.error ?? del.error} />
        {!src.data ? <Loading q={src} /> : !src.data.sources.length ? <Empty>No catalogue yet. Add a source above.</Empty> : (
          <table className="w-full text-[12px]">
            <thead><tr><Th>Source</Th><Th>Products</Th><Th>Last sync</Th><Th>Automatic</Th><Th /></tr></thead>
            <tbody>{src.data.sources.map((s) => (
              <tr key={s.source_id} className="border-t border-line-subtle">
                <Td>{s.name}<span className="block text-[11px] text-ink-muted">{kinds[s.kind] ?? s.kind}</span></Td><Td>{s.products}</Td>
                <Td>{s.last_sync_at ? `${relativeTime(s.last_sync_at)} · ${(s.last_status ?? '').toLowerCase()}` : 'never'}</Td>
                <Td>{s.auto_sync ? `every ${s.interval_hours} h` : 'no'}</Td>
                <Td><div className="flex gap-1">
                  {s.kind === 'csv' ? <>
                    <input ref={fileRef} type="file" accept=".csv,.tsv,.txt" aria-label={`Upload CSV for ${s.name}`} className="hidden" onChange={(e) => { const f = e.target.files?.[0]; if (f) void upload(s.source_id, f); e.target.value = ''; }} />
                    <button type="button" className={btn} disabled={sync.isPending} onClick={() => fileRef.current?.click()}>Upload CSV</button>
                  </> : <button type="button" className={btn} disabled={sync.isPending} onClick={() => sync.mutate({ id: s.source_id })}>Sync now</button>}
                  <button type="button" className={btn} onClick={() => { if (window.confirm(`Remove ${s.name}? Its products are marked removed.`)) del.mutate(s.source_id); }}>Remove</button>
                  <SourceSettings pid={pid} source={s} />
                </div></Td>
              </tr>
            ))}</tbody>
          </table>
        )}
      </Card>
      <Card title={`Products (${prods.data?.total ?? 0})`}>
        {!prods.data ? <Loading q={prods} /> : !prods.data.products.length ? <Empty>No products imported.</Empty> : (
          <div className="max-h-[420px] overflow-auto">
            <table className="w-full text-[12px]">
              <thead><tr><Th>Product</Th><Th>SKU / GTIN</Th><Th>Variant</Th><Th>Price</Th><Th>Availability</Th><Th>Source</Th></tr></thead>
              <tbody>{prods.data.products.slice(0, 500).map((p) => (
                <tr key={p.product_key} className="border-t border-line-subtle">
                  <Td>{p.url ? <a className={link} href={p.url} target="_blank" rel="noreferrer noopener">{p.title}</a> : p.title}{!p.image_url && <span className="block text-[11px] text-severity-medium">no image</span>}</Td>
                  <Td>{p.sku ?? '—'}<span className="block text-[11px] text-ink-muted">{p.gtin ?? 'no GTIN'}</span></Td>
                  <Td>{Object.entries(p.variant_attrs).map(([k, v]) => `${k}: ${v}`).join(', ') || '—'}</Td>
                  <Td>{money(p.price, p.currency)}</Td><Td>{p.availability?.replace(/_/g, ' ') ?? 'unknown'}</Td><Td>{p.source_kind}</Td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
      </Card>
      <div className="grid gap-4 xl:grid-cols-2">
        <Card title="Synchronisation history">
          {!syncs.data ? <Loading q={syncs} /> : !syncs.data.syncs.length ? <Empty>No syncs yet.</Empty> : (
            <table className="w-full text-[12px]"><thead><tr><Th>When</Th><Th>Trigger</Th><Th>Status</Th><Th>Counts</Th><Th>Errors</Th></tr></thead>
              <tbody>{syncs.data.syncs.map((s) => <SyncRow key={s.sync_id} s={s} />)}</tbody></table>
          )}
        </Card>
        <Card title="Product changes">
          {!changes.data ? <Loading q={changes} /> : !changes.data.changes.length ? <Empty>No changes recorded.</Empty> : (
            <ul className="max-h-[360px] space-y-1 overflow-auto text-[12px]">{changes.data.changes.map((c) => (
              <li key={c.change_id}><span className="text-ink-muted">{relativeTime(c.changed_at)}</span> · {c.title}: {c.change_type === 'updated' ? <>{c.field} <span className="line-through text-ink-muted">{c.old_value ?? '∅'}</span> → {c.new_value ?? '∅'}</> : c.change_type}</li>
            ))}</ul>
          )}
        </Card>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------ observation history
function RowEvidence({ r }: { r: ObsProduct }) {
  const c = r.checks;
  return (
    <tr className="border-t border-line-subtle align-top">
      <Td>{r.position ?? '—'}</Td>
      <Td>{r.title}<span className="block text-[11px] text-ink-muted">{r.display === 'product_card' ? 'product card' : 'named in answer'}{c.recommended ? ' · recommended' : ''}</span></Td>
      <Td>{r.match_status === 'matched' || r.match_status === 'confirmed' ? <span className="text-status-ok">your SKU ({r.match_method})</span> : r.competitor ? `competitor: ${r.competitor}` : r.match_status}</Td>
      <Td>{r.price_text ?? money(r.price, r.currency)}{c.price?.status === 'mismatch' && <span className="block text-[11px] text-severity-high">catalogue {money(c.price.catalogue, c.price.currency)}</span>}</Td>
      <Td>{r.merchant ?? r.merchant_domain ?? '—'}<span className="block text-[11px] text-ink-muted">{r.merchant_class}</span></Td>
      <Td>{r.url ? <a className={link} href={r.url} target="_blank" rel="noreferrer noopener">link</a> : '—'}</Td>
      <Td><details><summary className="cursor-pointer text-[11px] text-accent">evidence</summary><pre className="max-h-48 max-w-[360px] overflow-auto whitespace-pre-wrap text-[10px]">{JSON.stringify(r.evidence, null, 1)}</pre></details></Td>
    </tr>
  );
}

export function HistoryView({ pid, focus, goTo }: SViewProps) {
  const [surface, setSurface] = useState('');
  const q = useHistory(pid, surface || undefined);
  const meta = useMeta(pid);
  const d = useObservation(pid, focus);
  return (
    <div className="space-y-4">
      <MonitorRuns pid={pid} />
      <select aria-label="Surface" className={sel} value={surface} onChange={(e) => setSurface(e.target.value)}>
        <option value="">All surfaces</option>{meta.data?.surfaces.map((s) => <option key={s.key} value={s.key}>{s.name}</option>)}
      </select>
      {focus && (
        <Card title={d.data ? `${surfaceName(d.data.surface)} · “${d.data.prompt_text}”` : 'Observation'} actions={<button type="button" className={btn} onClick={() => goTo('history')}>Close</button>}>
          {!d.data ? <Loading q={d} /> : (
            <div className="space-y-3 text-[12px]">
              <p>{new Date(d.data.observed_at).toLocaleString()} · {d.data.country} · {statusText(d.data.status)} · {d.data.method}</p>
              {d.data.reason && <p className="text-ink-secondary">{d.data.reason}</p>}
              <div className="flex flex-wrap gap-3">{Object.entries(d.data.field_status).map(([k, v]) => <span key={k}>{meta.data?.fields[k] ?? k}: <FieldBadge s={v} /></span>)}</div>
              {(d.data.product_rows ?? []).length > 0 && (
                <table className="w-full"><thead><tr><Th>#</Th><Th>Product shown</Th><Th>Linked to</Th><Th>Price</Th><Th>Merchant</Th><Th>Link</Th><Th /></tr></thead>
                  <tbody>{d.data.product_rows!.map((r) => <RowEvidence key={r.row_id} r={r} />)}</tbody></table>
              )}
              {d.data.answer_text && <details><summary className="cursor-pointer text-accent">Answer text</summary><p className="whitespace-pre-wrap">{d.data.answer_text}</p></details>}
              {d.data.raw !== undefined && d.data.raw !== null && <details><summary className="cursor-pointer text-accent">Raw response{d.data.raw_truncated ? ' (truncated)' : ''}</summary><pre className="max-h-96 overflow-auto whitespace-pre-wrap text-[10px]">{typeof d.data.raw === 'string' ? d.data.raw : JSON.stringify(d.data.raw, null, 1)}</pre></details>}
            </div>
          )}
        </Card>
      )}
      <Card title="Observations (90 days)">
        {!q.data ? <Loading q={q} /> : !q.data.observations.length ? <Empty>No observations yet. Add shopping questions and run them.</Empty> : (
          <table className="w-full text-[12px]">
            <thead><tr><Th>When</Th><Th>Surface</Th><Th>Question</Th><Th>Status</Th><Th>Products (yours / competitors / other)</Th><Th /></tr></thead>
            <tbody>{q.data.observations.map((o) => (
              <tr key={o.obs_id} className="border-t border-line-subtle">
                <Td>{new Date(o.observed_at).toLocaleString()}</Td><Td>{surfaceName(o.surface)}</Td><Td>{o.prompt_text}</Td>
                <Td>{o.status === 'UNOBSERVABLE' ? <FieldBadge s="UNOBSERVABLE" /> : statusText(o.status)}</Td>
                <Td>{o.products ? `${o.product_counts?.own ?? 0} / ${o.product_counts?.competitor ?? 0} / ${o.product_counts?.other ?? 0}` : '—'}</Td>
                <Td><button type="button" className={btn} onClick={() => goTo('history', o.obs_id)}>Evidence</button></Td>
              </tr>
            ))}</tbody>
          </table>
        )}
      </Card>
    </div>
  );
}
