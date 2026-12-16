import { CatalogueDuplicates, ProductDetail } from './ShoppingExtras';
import { useState } from 'react';
import { EyeOff } from 'lucide-react';
import { relativeTime } from '@/components/measurement/types';
import { Card, Empty, Loading, MutationError, Td, Th, Tile, btn, input, link, primary, sel } from '@/features/brand-vault/ui';
import {
  useCompare, useCompetitors, useHealth, useListing, useListings, useMatches, useMerchants, useMeta, useProducts,
  useSkuVisibility, useSMutation, type ListingAnalysis,
} from './api';
import { money, surfaceName } from './MonitorViews';
import type { SViewProps } from './ShoppingPage';

const ISSUE_TEXT: Record<string, string> = {
  price_incorrect: 'wrong price', link_incorrect: 'wrong / missing link', image_missing: 'no image', variant_mismatch: 'variant mismatch',
  availability_incorrect: 'wrong availability',
};
const SEV: Record<string, string> = { high: 'text-severity-high', medium: 'text-severity-medium', low: 'text-severity-low' };

// ------------------------------------------------------------------------------ SKU visibility (+ match review)
export function SkuVisibilityView({ pid, goTo }: SViewProps) {
  const [surface, setSurface] = useState('');
  const [show, setShow] = useState<'all' | 'appearing' | 'never' | 'issues'>('all');
  const q = useSkuVisibility(pid, surface || undefined);
  const meta = useMeta(pid);
  const possible = useMatches(pid, 'possible');
  const prods = useProducts(pid);
  const review = useSMutation<{ row: string; decision: string; product_key?: string }>(pid, 'post', (b) => `/matches/${b.row}`, (b) => ({ decision: b.decision, product_key: b.product_key }));
  const rematch = useSMutation<Record<string, never>, { rows: number; matched: number }>(pid, 'post', () => '/matches/rematch');
  const [pick, setPick] = useState<Record<string, string>>({});
  const [detail, setDetail] = useState<string | null>(null);
  if (!q.data) return <Loading q={q} />;
  const d = q.data;
  const rows = d.products.filter((p) => show === 'all' || (show === 'appearing' ? !p.never_appeared : show === 'never' ? p.never_appeared : Object.keys(p.issues).length > 0));
  return (
    <div className="space-y-4">
      {detail ? <ProductDetail pid={pid} productKey={detail} onClose={() => setDetail(null)} /> : null}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Tile label="Products shown" value={d.summary.appearing ?? 0} sub={`in ${d.answered_observations} answers (30 days)`} />
        <Tile label="Never shown" value={d.summary.never_appeared ?? 0} />
        <Tile label="Wrong prices" value={d.summary.with_price_issues ?? 0} sub="products" />
        <Tile label="Link / image / variant issues" value={(d.summary.with_link_issues ?? 0) + (d.summary.with_missing_images ?? 0) + (d.summary.with_variant_mismatch ?? 0)} sub="products" />
      </div>
      <Card title="SKU visibility" actions={
        <div className="flex gap-2">
          <select aria-label="Surface" className={sel} value={surface} onChange={(e) => setSurface(e.target.value)}><option value="">All surfaces</option>{meta.data?.surfaces.filter((s) => s.observable).map((s) => <option key={s.key} value={s.key}>{s.name}</option>)}</select>
          <select aria-label="Show" className={sel} value={show} onChange={(e) => setShow(e.target.value as typeof show)}><option value="all">All products</option><option value="appearing">Shown</option><option value="never">Never shown</option><option value="issues">With issues</option></select>
        </div>}>
        {!rows.length ? <Empty>{d.products.length ? 'No products match.' : 'Import your catalogue first.'}</Empty> : (
          <div className="max-h-[520px] overflow-auto">
            <table className="w-full text-[12px]">
              <thead><tr><Th>Product</Th><Th>Shown in</Th><Th>Recommended</Th><Th>Avg position</Th><Th>Surfaces</Th><Th>Issues</Th><Th>Last seen</Th></tr></thead>
              <tbody>{rows.map((p) => (
                <tr key={p.product_key} className="border-t border-line-subtle">
                  <Td><button type="button" className="text-left hover:underline" onClick={() => setDetail(p.product_key)}>{p.title}</button><span className="block text-[11px] text-ink-muted">{p.sku ?? ''} {Object.values(p.variant_attrs).join(' / ')}</span></Td>
                  <Td>{p.never_appeared ? <span className="text-ink-muted">never</span> : `${p.observations_present} answers (${p.appearance_rate}%)`}</Td>
                  <Td>{p.recommended || '—'}</Td><Td>{p.avg_position ?? '—'}</Td>
                  <Td>{Object.entries(p.surfaces).map(([k, v]) => `${surfaceName(k)} ${v}`).join(', ') || '—'}</Td>
                  <Td>{Object.entries(p.issues).map(([k, v]) => <span key={k} className="block text-severity-high">{ISSUE_TEXT[k] ?? k} ×{v}</span>)}{!Object.keys(p.issues).length && '—'}</Td>
                  <Td>{p.last_seen ? relativeTime(p.last_seen) : '—'}</Td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
      </Card>
      <Card title="Who AI recommends for each question">
        {!d.prompts.length ? <Empty>No answers yet.</Empty> : (
          <table className="w-full text-[12px]"><thead><tr><Th>Question</Th><Th>Answers</Th><Th>Your recommendations</Th><Th>Competitor recommendations</Th></tr></thead>
            <tbody>{d.prompts.map((x) => (
              <tr key={x.prompt_id} className="border-t border-line-subtle">
                <Td>{x.prompt_text}{x.dominated_by && <span className="block text-[11px] text-severity-high">dominated by {x.dominated_by}</span>}</Td>
                <Td>{x.answers}</Td><Td>{x.own_recommendations}</Td>
                <Td>{Object.entries(x.competitor_recommendations).map(([k, v]) => `${k} ${v}`).join(', ') || '—'}</Td>
              </tr>
            ))}</tbody></table>
        )}
      </Card>
      <Card title="Possible matches to review" actions={<button type="button" className={btn} disabled={rematch.isPending} onClick={() => rematch.mutate({})}>Re-match with current catalogue</button>}>
        {rematch.data && <p role="status" className="mb-2 text-[12px]">Re-checked {rematch.data.rows} displayed products; {rematch.data.matched} linked.</p>}
        <MutationError error={review.error ?? rematch.error} />
        {!possible.data ? <Loading q={possible} /> : !possible.data.rows.length ? <Empty>Nothing to review.</Empty> : (
          <table className="w-full text-[12px]"><thead><tr><Th>Shown by AI</Th><Th>Surface</Th><Th>Link to SKU</Th><Th /></tr></thead>
            <tbody>{possible.data.rows.map((r) => (
              <tr key={r.row_id} className="border-t border-line-subtle">
                <Td>{r.title}<span className="block text-[11px] text-ink-muted">{money(r.price, r.currency)} · score {r.match_score}</span></Td>
                <Td><button type="button" className={link} onClick={() => goTo('history', r.obs_id)}>{surfaceName(r.surface)}</button></Td>
                <Td><select aria-label={`SKU for ${r.title}`} className={`${sel} max-w-[260px]`} value={pick[r.row_id] ?? r.matched_product_key ?? ''} onChange={(e) => setPick({ ...pick, [r.row_id]: e.target.value })}>
                  {prods.data?.products.map((p) => <option key={p.product_key} value={p.product_key}>{p.title}</option>)}</select></Td>
                <Td><div className="flex gap-1">
                  <button type="button" className={btn} onClick={() => review.mutate({ row: r.row_id, decision: 'confirm', product_key: pick[r.row_id] ?? r.matched_product_key ?? undefined })}>Confirm</button>
                  <button type="button" className={btn} onClick={() => review.mutate({ row: r.row_id, decision: 'reject' })}>Not ours</button>
                </div></Td>
              </tr>
            ))}</tbody></table>
        )}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ product comparison
export function ProductComparisonView({ pid, goTo }: SViewProps) {
  const [prompt, setPrompt] = useState('');
  const q = useCompare(pid, prompt || undefined);
  if (!q.data) return <Loading q={q} />;
  const surfacesShown = Object.keys(q.data.answered);
  return (
    <Card title="Products side by side" actions={
      <select aria-label="Question" className={`${sel} max-w-md`} value={prompt} onChange={(e) => setPrompt(e.target.value)}>
        <option value="">All shopping questions</option>{q.data.prompts.map((p) => <option key={p.prompt_id} value={p.prompt_id}>{p.prompt_text}</option>)}
      </select>}>
      {!q.data.products.length ? <Empty>No products shown yet.</Empty> : (
        <div className="overflow-x-auto">
          <table className="w-full text-[12px]">
            <thead><tr><Th>Product</Th><Th>Recommended</Th>{surfacesShown.map((s) => <Th key={s}>{surfaceName(s)} <span className="font-normal text-ink-muted">({q.data!.answered[s]} answers)</span></Th>)}<Th>Evidence</Th></tr></thead>
            <tbody>{q.data.products.map((p, i) => (
              <tr key={i} className="border-t border-line-subtle align-top">
                <Td className={p.own ? 'font-medium' : ''}>{p.title}<span className="block text-[11px] text-ink-muted">{p.own ? 'your SKU' : p.competitor ? `competitor: ${p.competitor}` : 'unattributed'}</span></Td>
                <Td>{p.recommended}</Td>
                {surfacesShown.map((s) => {
                  const x = p.by_surface[s];
                  return <Td key={s}>{x ? <>{x.times}× {x.rate !== null ? `(${x.rate}%)` : ''}<span className="block text-[11px] text-ink-muted">pos {x.avg_position ?? '—'}{x.min_price !== null ? ` · ${x.min_price === x.max_price ? x.min_price : `${x.min_price}–${x.max_price}`}` : ''}</span></> : <span className="text-ink-muted">—</span>}</Td>;
                })}
                <Td>{p.evidence.map((e) => <button key={e.row_id} type="button" className={`${link} block text-[11px]`} onClick={() => goTo('history', e.obs_id)}>{surfaceName(e.surface)} {relativeTime(e.observed_at)}</button>)}</Td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

// ------------------------------------------------------------------------------ merchants
export function MerchantComparisonView({ pid }: SViewProps) {
  const q = useMerchants(pid);
  if (!q.data) return <Loading q={q} />;
  return (
    <Card title="Merchants AI shopping surfaces send buyers to">
      <p className="mb-2 text-[11px] text-ink-muted">{q.data.rows_without_merchant} displayed products had no merchant in the response (not counted). Classes: own = your store, approved reseller = from settings.</p>
      {!q.data.merchants.length ? <Empty>No merchants observed yet.</Empty> : (
        <table className="w-full text-[12px]">
          <thead><tr><Th>Merchant</Th><Th>Class</Th><Th>Share</Th><Th>Your products</Th><Th>Competitor products</Th><Th>Price vs catalogue</Th><Th>Surfaces</Th></tr></thead>
          <tbody>{q.data.merchants.map((m) => (
            <tr key={m.merchant} className="border-t border-line-subtle">
              <Td>{m.merchant}<span className="block text-[11px] text-ink-muted">{m.domain ?? ''}</span></Td>
              <Td>{(m.class ?? 'unknown').replace(/_/g, ' ')}</Td><Td>{m.share}%</Td><Td>{m.own_products}</Td><Td>{m.competitor_products}</Td>
              <Td>{m.avg_price_diff_pct === null ? '—' : `${m.avg_price_diff_pct > 0 ? '+' : ''}${m.avg_price_diff_pct}% avg`}{m.price_mismatches ? <span className="block text-[11px] text-severity-high">{m.price_mismatches} wrong</span> : null}</Td>
              <Td>{Object.entries(m.surfaces).map(([k, v]) => `${surfaceName(k)} ${v}`).join(', ')}</Td>
            </tr>
          ))}</tbody>
        </table>
      )}
    </Card>
  );
}

// ------------------------------------------------------------------------------ competitors
export function CompetitorProductsView({ pid, goTo }: SViewProps) {
  const q = useCompetitors(pid);
  if (!q.data) return <Loading q={q} />;
  return (
    <div className="space-y-4">
      <p className="text-[12px] text-ink-secondary">You were present in {q.data.own_presence_rate ?? 'n/a'}{q.data.own_presence_rate !== null ? '%' : ''} of {q.data.answered_observations} answers. {q.data.unattributed_products} displayed products could not be attributed to you or a tracked competitor.</p>
      {!q.data.competitors.length ? <Card><Empty>No competitor products identified. Add competitors to the project.</Empty></Card> : q.data.competitors.map((c) => (
        <Card key={c.competitor} title={`${c.competitor} · in ${c.presence_rate ?? 'n/a'}% of answers · ${c.recommended} recommendations`}>
          <table className="w-full text-[12px]">
            <thead><tr><Th>Product</Th><Th>Times shown</Th><Th>Avg position</Th><Th>Prices seen</Th><Th>Merchants</Th><Th>Surfaces</Th></tr></thead>
            <tbody>{c.products.map((p) => (
              <tr key={p.title} className="border-t border-line-subtle">
                <Td>{p.title}</Td><Td>{p.times}</Td><Td>{p.avg_position ?? '—'}</Td><Td>{p.prices.join(', ') || '—'}</Td>
                <Td>{Object.keys(p.merchants).join(', ') || '—'}</Td><Td>{Object.entries(p.surfaces).map(([k, v]) => `${surfaceName(k)} ${v}`).join(', ')}</Td>
              </tr>
            ))}</tbody>
          </table>
          <p className="mt-2 text-[11px] text-ink-muted">Top questions: {c.top_prompts.map((t) => t.prompt_text).join(' · ')}</p>
          <button type="button" className={`${link} text-[11px]`} onClick={() => goTo('history')}>See observations</button>
        </Card>
      ))}
    </div>
  );
}

// ------------------------------------------------------------------------------ product data health
export function HealthView({ pid, goTo }: SViewProps) {
  const q = useHealth(pid);
  const check = useSMutation<{ limit: number }, { status: string }>(pid, 'post', () => '/catalog/page-checks');
  const [code, setCode] = useState('');
  if (!q.data) return <Loading q={q} />;
  const d = q.data;
  if (d.status === 'NO_CATALOGUE') return <Card><Empty>Import your catalogue to check product data. <button type="button" className={link} onClick={() => goTo('catalogue')}>Open Catalogue</button></Empty></Card>;
  const prods = d.products.filter((p) => p.issues.length && (!code || p.issues.some((i) => i.code === code)));
  return (
    <div className="space-y-4">
      <CatalogueDuplicates pid={pid} />
      <div className="grid grid-cols-2 gap-2 md:grid-cols-4 xl:grid-cols-7">
        {Object.entries(d.checks).map(([k, c]) => (
          <button key={k} type="button" onClick={() => setCode(code === k ? '' : k)} aria-pressed={code === k}
            className={`rounded-card border p-2 text-left ${code === k ? 'border-accent' : 'border-line-subtle'}`}>
            <span className="block text-[11px] text-ink-secondary">{c.label}</span><span className={`text-[18px] font-semibold ${d.counts[k] ? SEV[c.severity] : ''}`}>{d.counts[k] ?? 0}</span>
          </button>
        ))}
      </div>
      <Card title="Product pages" actions={<button type="button" className={primary} disabled={check.isPending} onClick={() => check.mutate({ limit: 50 })}>Check 50 product pages</button>}>
        <p className="text-[12px]">{d.pages.checked} checked · {d.pages.not_checked} not checked yet · {d.pages.robots_blocked} blocked by robots.txt. Broken URLs, missing schema, and page-vs-catalogue price or availability conflicts need a page check; unchecked pages are not counted as passing.</p>
        {check.data && <p role="status" className="mt-1 text-[12px]">Page checks started.</p>}
        <MutationError error={check.error} />
      </Card>
      <Card title={`Products with issues (${prods.length})`}>
        {!prods.length ? <Empty>No issues{code ? ' of this type' : ''}.</Empty> : (
          <table className="w-full text-[12px]">
            <thead><tr><Th>Product</Th><Th>Score</Th><Th>Issues</Th></tr></thead>
            <tbody>{prods.map((p) => (
              <tr key={p.product_key} className="border-t border-line-subtle align-top">
                <Td>{p.url ? <a className={link} href={p.url} target="_blank" rel="noreferrer noopener">{p.title}</a> : p.title}<span className="block text-[11px] text-ink-muted">{p.sku ?? ''} · page {p.page_status.toLowerCase().replace('_', ' ')}</span></Td>
                <Td>{p.score}</Td>
                <Td><ul className="space-y-0.5">{p.issues.filter((i) => !code || i.code === code).map((i, n) => (
                  <li key={n}><span className={SEV[i.severity]}>{i.label}</span>: {i.detail}
                    {typeof i.evidence.obs_id === 'string' && <button type="button" className={`${link} ml-1 text-[11px]`} onClick={() => goTo('history', i.evidence.obs_id as string)}>evidence</button>}</li>
                ))}</ul></Td>
              </tr>
            ))}</tbody>
          </table>
        )}
      </Card>
      {d.variant_groups.length > 0 && (
        <Card title="Variant groups with inconsistencies">
          <ul className="space-y-1 text-[12px]">{d.variant_groups.map((g) => <li key={g.group_id}><span className="font-medium">{g.titles[0]}</span>: {g.problems.join('; ')}</li>)}</ul>
        </Card>
      )}
      {d.competitor_dominance.length > 0 && (
        <Card title="Questions where a competitor dominates recommendations">
          <ul className="space-y-1 text-[12px]">{d.competitor_dominance.map((x) => <li key={x.prompt_id}>{x.prompt_text}: <span className="text-severity-high">{x.dominated_by}</span></li>)}</ul>
        </Card>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------ Amazon listing optimizer
function Analysis({ a }: { a: ListingAnalysis }) {
  return (
    <div className="space-y-3 text-[12px]">
      <p>Content score <span className="text-[18px] font-semibold">{a.content_score ?? '—'}</span>{a.linked_product ? ` · compared with ${a.linked_product.title}` : ' · not linked to a catalogue product (accuracy check limited)'}</p>
      <div className="grid gap-3 md:grid-cols-2">
        {Object.entries(a.dimensions).map(([k, d]) => (
          <div key={k} className="rounded-card border border-line-subtle p-2">
            <div className="flex justify-between"><span className="font-medium">{k.replace(/_/g, ' ')}</span><span>{d.score ?? (typeof d.status === 'string' ? d.status.toLowerCase().replace('_', ' ') : '—')}</span></div>
            {Array.isArray(d.findings) && d.findings.length > 0 && <ul className="mt-1 list-disc pl-4 text-ink-secondary">{d.findings.map((f) => <li key={f}>{f}</li>)}</ul>}
            {Array.isArray(d.missing) && (d.missing as string[]).length > 0 && <p className="mt-1 text-ink-secondary">Missing: {(d.missing as string[]).join(', ')}</p>}
            {Array.isArray(d.questions) && <ul className="mt-1 text-ink-secondary">{(d.questions as { question: string; covered: boolean }[]).slice(0, 8).map((q) => <li key={q.question}>{q.covered ? '✓' : '✗'} {q.question}</li>)}</ul>}
            {Array.isArray(d.catalogue_conflicts) && (d.catalogue_conflicts as { field: string; listing: string; catalogue: string }[]).map((c) => <p key={c.field} className="mt-1 text-severity-high">{c.field}: listing {c.listing}, catalogue {c.catalogue}</p>)}
            {Array.isArray(d.brand_fact_conflicts) && (d.brand_fact_conflicts as { statement: string; status: string }[]).map((c, i) => <p key={i} className="mt-1 text-severity-high">{c.status.toLowerCase()}: {c.statement}</p>)}
            {typeof d.note === 'string' && <p className="mt-1 text-[11px] text-ink-muted">{d.note}</p>}
          </div>
        ))}
      </div>
      {a.suggested_questions && a.suggested_questions.length > 0 && <p className="text-ink-secondary">Questions shoppers ask (from query fanout): {a.suggested_questions.slice(0, 8).join(' · ')}</p>}
    </div>
  );
}

export function AmazonView({ pid, focus, goTo }: SViewProps) {
  const q = useListings(pid);
  const meta = useMeta(pid);
  const prods = useProducts(pid);
  const one = useListing(pid, focus);
  const save = useSMutation<Record<string, unknown>, ListingAnalysis>(pid, 'post', () => '/amazon/listings');
  const imp = useSMutation<{ content: string }, { saved: number; errors: { line: number; error: string }[] }>(pid, 'post', () => '/amazon/listings/import');
  const del = useSMutation<string>(pid, 'delete', (id) => `/amazon/listings/${id}`);
  const [open, setOpen] = useState(false);
  return (
    <div className="space-y-4">
      <div className="flex items-start gap-2 rounded-card border border-line-subtle bg-elevated p-3 text-[12px]">
        <EyeOff className="mt-0.5 h-4 w-4 text-ink-muted" aria-hidden />
        <p><span className="font-medium">Rufus visibility: UNOBSERVABLE.</span> {q.data?.rufus_visibility.reason ?? meta.data?.rufus.reason}</p>
      </div>
      <Card title="Listings" actions={<div className="flex gap-2">
        <label className={btn}>Import CSV<input type="file" accept=".csv" className="hidden" onChange={async (e) => { const f = e.target.files?.[0]; if (f) imp.mutate({ content: await f.text() }); e.target.value = ''; }} /></label>
        <button type="button" className={primary} onClick={() => setOpen(!open)}>{open ? 'Cancel' : 'Add listing'}</button></div>}>
        {imp.data && <p role="status" className="mb-2 text-[12px]">Imported {imp.data.saved} listings{imp.data.errors.length ? `; ${imp.data.errors.length} rows rejected (${imp.data.errors[0]?.error ?? ''})` : ''}.</p>}
        <MutationError error={imp.error ?? del.error} />
        {open && (
          <form className="mb-3 grid gap-2 text-[12px] md:grid-cols-2" onSubmit={(e) => {
            e.preventDefault();
            const f = new FormData(e.currentTarget);
            const s = (k: string) => String(f.get(k) || '');
            save.mutate({ asin: s('asin'), marketplace: s('marketplace'), title: s('title'), brand: s('brand') || undefined,
              bullets: s('bullets').split('\n').filter((x) => x.trim()), description: s('description'),
              specs: Object.fromEntries(s('specs').split('\n').filter((l) => l.includes(':')).map((l) => [l.slice(0, l.indexOf(':')).trim(), l.slice(l.indexOf(':') + 1).trim()])),
              price: s('price') || undefined, currency: s('currency') || undefined, product_key: s('product_key') || undefined,
              questions: s('questions').split('\n').filter((x) => x.trim()) },
            { onSuccess: (a) => { setOpen(false); goTo('amazon', a.listing_id); } });
          }}>
            <input name="asin" aria-label="ASIN" className={input} placeholder="ASIN" required />
            <select name="marketplace" aria-label="Marketplace" className={sel}>{meta.data?.amazon_marketplaces.map((m) => <option key={m}>{m}</option>)}</select>
            <input name="title" aria-label="Listing title" className={`${input} md:col-span-2`} placeholder="Listing title" required />
            <input name="brand" aria-label="Brand" className={input} placeholder="Brand" />
            <select name="product_key" aria-label="Catalogue product" className={sel}><option value="">Link a catalogue product (for accuracy)</option>{prods.data?.products.map((p) => <option key={p.product_key} value={p.product_key}>{p.title}</option>)}</select>
            <textarea name="bullets" aria-label="Bullet points" className={input} rows={5} placeholder="Bullet points, one per line" />
            <textarea name="specs" aria-label="Specifications" className={input} rows={5} placeholder="Specifications, one per line: Weight: 250 g" />
            <textarea name="description" aria-label="Description" className={`${input} md:col-span-2`} rows={3} placeholder="Product description" />
            <textarea name="questions" aria-label="Customer questions" className={input} rows={3} placeholder="Customer questions from the listing, one per line" />
            <div className="flex gap-2"><input name="price" aria-label="Price" className={input} placeholder="Price" /><input name="currency" aria-label="Currency" className={`${input} w-24`} placeholder="INR" /></div>
            <div><button type="submit" className={primary} disabled={save.isPending}>Analyse listing</button></div>
            <MutationError error={save.error} />
          </form>
        )}
        {!q.data ? <Loading q={q} /> : !q.data.listings.length ? <Empty>No listings yet. Paste a listing or import a CSV.</Empty> : (
          <table className="w-full text-[12px]">
            <thead><tr><Th>Listing</Th><Th>Score</Th><Th>Title</Th><Th>Bullets</Th><Th>Specs</Th><Th>Questions</Th><Th>Accuracy</Th><Th /></tr></thead>
            <tbody>{q.data.listings.map((l) => (
              <tr key={l.listing_id} className="border-t border-line-subtle">
                <Td><button type="button" className={link} onClick={() => goTo('amazon', l.listing_id)}>{l.title}</button><span className="block text-[11px] text-ink-muted">{l.asin} · {l.marketplace}</span></Td>
                <Td>{l.content_score ?? '—'}</Td><Td>{l.scores.title ?? '—'}</Td><Td>{l.scores.bullets ?? '—'}</Td><Td>{l.scores.specifications ?? '—'}</Td>
                <Td>{l.scores.customer_questions ?? '—'}</Td><Td>{l.scores.accuracy ?? '—'}</Td>
                <Td><button type="button" className={btn} onClick={() => { if (window.confirm('Delete this listing analysis?')) del.mutate(l.listing_id); }}>Delete</button></Td>
              </tr>
            ))}</tbody>
          </table>
        )}
      </Card>
      {focus && <Card title="Listing analysis" actions={<button type="button" className={btn} onClick={() => goTo('amazon')}>Close</button>}>{!one.data ? <Loading q={one} /> : <Analysis a={one.data} />}</Card>}
    </div>
  );
}
