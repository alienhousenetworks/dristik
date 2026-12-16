import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';

/** Product detail, catalogue duplicates, monitoring runs, and per-source sync settings for AI shopping. */

const base = (pid: string) => `/projects/${pid}/shopping`;
const SYNCABLE = new Set(['shopify', 'woocommerce', 'merchant_center', 'feed_url', 'structured_data']);

interface Detail {
  product: { product_key: string; title: string; sku?: string | null; price?: number | null; currency?: string | null; url?: string | null };
  appearances: { row_id: string; surface: string; position: number | null; price_text?: string | null; merchant?: string | null; observed_at: string }[];
  alongside: { title: string; competitor: string | null; own: boolean; times: number; avg_position: number | null; prices: string[] }[];
  changes: { change_id: string; change_type: string; field: string | null; old_value: string | null; new_value: string | null; changed_at: string }[];
}

export function ProductDetail({ pid, productKey, onClose }: { pid: string; productKey: string; onClose: () => void }) {
  const q = useQuery({ queryKey: ['shopping', pid, 'product', productKey], queryFn: () => api.get<Detail>(`${base(pid)}/catalog/products/${encodeURIComponent(productKey)}`) });
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5 text-[13px]" aria-label="Product detail">
      <div className="flex items-start gap-3">
        <h2 className="text-[14px] font-semibold text-ink-primary">{q.data?.product.title ?? 'Product'}</h2>
        <button type="button" className="ml-auto text-[12px] text-ink-secondary hover:underline" onClick={onClose}>Close</button>
      </div>
      {q.isLoading ? <LoadingSkeleton rows={3} /> : null}
      {q.error ? <ErrorState error={q.error} /> : null}
      {q.data ? (
        <div className="mt-2 grid grid-cols-1 gap-5 lg:grid-cols-2">
          <div>
            <h3 className="font-medium text-ink-primary">Where AI shopping showed it (90 days)</h3>
            {(q.data.appearances ?? []).length === 0 ? <p className="text-ink-secondary">Not seen in any monitored answer.</p> : null}
            <ul className="mt-1 max-h-64 divide-y divide-line-subtle overflow-y-auto text-[12px]">
              {(q.data.appearances ?? []).map((a) => (
                <li key={a.row_id} className="flex gap-3 py-1">
                  <span className="w-28 text-ink-muted">{new Date(a.observed_at).toLocaleDateString()}</span>
                  <span className="flex-1 text-ink-secondary">{a.surface}{a.merchant ? ` · ${a.merchant}` : ''}{a.price_text ? ` · ${a.price_text}` : ''}</span>
                  <span className="tabular-nums">{a.position != null ? `#${a.position}` : '—'}</span>
                </li>
              ))}
            </ul>
          </div>
          <div>
            <h3 className="font-medium text-ink-primary">Shown alongside</h3>
            <ul className="mt-1 max-h-64 divide-y divide-line-subtle overflow-y-auto text-[12px]">
              {(q.data.alongside ?? []).map((o) => (
                <li key={o.title} className="flex gap-3 py-1">
                  <span className="flex-1 text-ink-primary">{o.title}{o.competitor ? <span className="text-ink-muted"> · {o.competitor}</span> : o.own ? <span className="text-ink-muted"> · yours</span> : null}</span>
                  <span className="tabular-nums text-ink-muted">{o.times}× · avg #{o.avg_position ?? '—'}</span>
                </li>
              ))}
            </ul>
            {(q.data.changes ?? []).length ? (
              <>
                <h3 className="mt-3 font-medium text-ink-primary">Catalogue changes</h3>
                <ul className="text-[12px] text-ink-secondary">
                  {q.data.changes.slice(0, 10).map((c) => <li key={c.change_id}>{new Date(c.changed_at).toLocaleDateString()} {c.field ?? c.change_type.toLowerCase()}: {c.old_value ?? '—'} → {c.new_value ?? '—'}</li>)}
                </ul>
              </>
            ) : null}
          </div>
        </div>
      ) : null}
    </section>
  );
}

interface Dupes {
  duplicates: { sku: string; products: { product_key: string; title: string; source_kind: string }[] }[];
  variant_groups: { group_id: string; title: string; variants: { product_key: string; title: string; sku: string | null; price: number | null }[] }[];
}

export function CatalogueDuplicates({ pid }: { pid: string }) {
  const q = useQuery({ queryKey: ['shopping', pid, 'duplicates'], queryFn: () => api.get<Dupes>(`${base(pid)}/catalog/duplicates`) });
  if (q.error) return <ErrorState error={q.error} />;
  if (!q.data) return null;
  const duplicates = q.data.duplicates ?? [];
  const variant_groups = q.data.variant_groups ?? [];
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5 text-[13px]" aria-label="Duplicate products">
      <h2 className="text-[14px] font-semibold text-ink-primary">Duplicates and variants</h2>
      <p className="text-[12px] text-ink-secondary">The same SKU listed more than once splits AI shopping signals between listings. Variants are grouped so they count as one product.</p>
      {duplicates.length === 0 ? <p className="mt-2 text-status-ok">No duplicate SKUs.</p> : (
        <ul className="mt-2 divide-y divide-line-subtle">
          {duplicates.map((d) => (
            <li key={d.sku} className="py-1.5">
              <span className="font-medium text-status-degraded">SKU {d.sku}</span> appears {d.products.length} times:
              <span className="text-ink-secondary"> {d.products.map((p) => `${p.title} (${p.source_kind})`).join('; ')}</span>
            </li>
          ))}
        </ul>
      )}
      {variant_groups.length ? <p className="mt-2 text-[12px] text-ink-muted">{variant_groups.length} products have variants grouped together.</p> : null}
    </section>
  );
}

interface RunRow {
  run_id: string;
  trigger: string;
  status: string;
  started_at: string;
  finished_at: string | null;
  counts: Record<string, number>;
}

export function MonitorRuns({ pid }: { pid: string }) {
  const q = useQuery({ queryKey: ['shopping', pid, 'runs'], queryFn: () => api.get<{ runs: RunRow[] }>(`${base(pid)}/runs`) });
  if (q.error) return <ErrorState error={q.error} />;
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5 text-[13px]" aria-label="Monitoring runs">
      <h2 className="text-[14px] font-semibold text-ink-primary">Monitoring runs</h2>
      {q.data && (q.data.runs ?? []).length === 0 ? <p className="text-ink-secondary">No runs yet.</p> : null}
      <ul className="mt-2 divide-y divide-line-subtle text-[12px]">
        {(q.data?.runs ?? []).map((r) => (
          <li key={r.run_id} className="flex flex-wrap gap-x-3 py-1">
            <span className="w-36 text-ink-muted">{new Date(r.started_at).toLocaleString()}</span>
            <span className="text-ink-secondary">{r.trigger}</span>
            <span className={r.status.toLowerCase() === 'completed' ? 'text-status-ok' : r.status.toLowerCase() === 'failed' ? 'text-status-failed' : 'text-ink-secondary'}>{r.status.toLowerCase()}</span>
            <span className="ml-auto text-ink-muted">{Object.entries(r.counts ?? {}).filter(([, v]) => v).map(([k, v]) => `${k.replace(/_/g, ' ')} ${v}`).join(' · ')}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function SourceSettings({ pid, source }: { pid: string; source: { source_id: string; kind: string; name: string; auto_sync: boolean | number; interval_hours: number } }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState(source.name);
  const [auto, setAuto] = useState(Boolean(source.auto_sync));
  const [hours, setHours] = useState(String(source.interval_hours || 24));
  const save = useMutation({
    mutationFn: () => api.patch(`${base(pid)}/catalog/sources/${encodeURIComponent(source.source_id)}`, { name, auto_sync: SYNCABLE.has(source.kind) ? auto : undefined, interval_hours: Number(hours) || undefined }),
    onSuccess: () => {
      setOpen(false);
      void qc.invalidateQueries({ queryKey: ['shopping'] });
    },
  });
  if (!open) return <button type="button" className="rounded-control border border-line-subtle px-2 py-0.5 text-[11px] hover:bg-elevated" onClick={() => setOpen(true)}>Settings</button>;
  return (
    <div className="flex flex-col gap-1 text-[12px]">
      <input className="rounded-control border border-line-subtle bg-surface px-2 py-1" aria-label="Source name" value={name} onChange={(e) => setName(e.target.value)} />
      {SYNCABLE.has(source.kind) ? (
        <label className="flex items-center gap-1.5">
          <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} /> Sync every
          <input className="w-14 rounded-control border border-line-subtle bg-surface px-1 py-0.5" inputMode="numeric" aria-label="Hours between syncs" value={hours} onChange={(e) => setHours(e.target.value)} /> h
        </label>
      ) : null}
      <span className="flex gap-2">
        <button type="button" className="text-accent hover:underline" disabled={save.isPending} onClick={() => save.mutate()}>Save</button>
        <button type="button" className="text-ink-secondary hover:underline" onClick={() => setOpen(false)}>Cancel</button>
      </span>
      {save.error ? <ErrorState error={save.error} /> : null}
    </div>
  );
}
