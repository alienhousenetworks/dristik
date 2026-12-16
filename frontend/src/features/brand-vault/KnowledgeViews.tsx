import { useMemo, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { EditClaim } from './BrandToolsView';
import { relativeTime } from '@/components/measurement/types';
import {
  CATEGORY_LABELS, useAccessLog, useBvMutation, useClaimHistory, useClaims, useDocument, useDocuments, useOverview, useProducts,
  useProfile, useReview, type BrandClaim, type BrandDocument, type ClaimStatus, type Evidence, type ProfileData,
} from './api';
import {
  Card, ClaimStatusBadge, Empty, FactBadge, Loading, MutationError, Td, Th, Tile, ValidityText, btn, fmtDate, input, link, pct,
  primary, sel,
} from './ui';
import type { BvViewProps } from './BrandVaultPage';

// ------------------------------------------------------------------------------ overview
export function BrandOverviewView({ pid, goTo }: BvViewProps) {
  const q = useOverview(pid);
  const access = useAccessLog(pid);
  if (!q.data) return <Loading q={q} />;
  const d = q.data;
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Tile label="Approved profile" value={d.profile.approved_version ? `v${d.profile.approved_version}` : 'None'}
          sub={d.profile.approved_version ? `approved ${fmtDate(d.profile.approved_at)}${d.profile.draft_pending ? ' · draft waiting' : ''}` : 'Subsystems get no profile until one is approved'} />
        <Tile label="Approved claims" value={d.claims.by_status.approved}
          sub={`${d.claims.awaiting_review} awaiting review · ${d.claims.review_overdue} due for re-verification`} />
        <Tile label="AI answer accuracy" value={pct(d.factcheck.accuracy.value)}
          sub={d.factcheck.accuracy.denominator ? `${d.factcheck.accuracy.numerator} of ${d.factcheck.accuracy.denominator} checkable statements verified` : 'No statement could be checked yet'} />
        <Tile label="Impersonation risks" value={d.impersonation.high + d.impersonation.medium}
          sub={`${d.impersonation.high} high · ${d.impersonation.medium} medium · ${d.impersonation.unchecked} unchecked`} />
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="FactCheck results, last 30 days" actions={<button type="button" className={link} onClick={() => goTo('factcheck')}>Open dashboard</button>}>
          <ul className="space-y-1">
            {Object.entries(d.factcheck.statuses).map(([s, n]) => (
              <li key={s} className="flex items-center justify-between text-[12px]"><FactBadge status={s as never} /><span className="tabular-nums">{n}</span></li>
            ))}
          </ul>
          <p className="mt-2 text-[11px] text-ink-muted">Unverifiable means no approved claim covers the statement. It is not counted as an error.</p>
        </Card>
        <Card title="Approved claims by category" actions={<button type="button" className={link} onClick={() => goTo('claims')}>Open registry</button>}>
          <table className="w-full text-[12px]"><tbody>
            {Object.entries(d.claims.approved_by_category).map(([k, n]) => (
              <tr key={k} className="border-t border-line-subtle"><Td>{CATEGORY_LABELS[k] ?? k}</Td><Td className="text-right tabular-nums">{n || <span className="text-ink-muted">none</span>}</Td></tr>
            ))}
          </tbody></table>
        </Card>
        <Card title="Knowledge documents">
          <p className="text-[12px] text-ink-secondary">{d.documents.count} documents · {d.documents.chunks} passages · {d.documents.claims_proposed} claims proposed from documents</p>
          <button type="button" className={`${link} mt-1 text-[12px]`} onClick={() => goTo('documents')}>Manage documents</button>
        </Card>
        <Card title="Which subsystems read this knowledge">
          {!access.data?.access.length ? <Empty>No subsystem has read the brand knowledge yet.</Empty> : (
            <table className="w-full text-[12px]">
              <thead><tr><Th>Consumer</Th><Th>Profile</Th><Th>Claims</Th><Th>When</Th></tr></thead>
              <tbody>{access.data.access.slice(0, 8).map((a, i) => (
                <tr key={i} className="border-t border-line-subtle"><Td>{a.consumer.replace(/_/g, ' ')}</Td><Td>{a.profile_version ? `v${a.profile_version}` : 'none approved'}</Td><Td>{a.claims}</Td><Td>{relativeTime(a.at)}</Td></tr>
              ))}</tbody>
            </table>
          )}
        </Card>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------ profile editor
const TEXT_AREA = new Set(['official_description', 'brand_positioning', 'brand_tone', 'writing_guidelines']);
const LABELS: Record<string, string> = {
  brand_name: 'Brand name', legal_name: 'Legal company name', website: 'Official website', industry: 'Industry',
  official_description: 'Official description', brand_positioning: 'Brand positioning', brand_tone: 'Brand tone',
  writing_guidelines: 'Writing guidelines', aliases: 'Brand aliases', products: 'Products', services: 'Services',
  target_customers: 'Target customers', differentiators: 'Key differentiators', approved_terminology: 'Approved terminology',
  forbidden_terminology: 'Forbidden terminology', compliance_restrictions: 'Compliance restrictions',
  official_domains: 'Official domains', official_social_profiles: 'Official social profiles',
};
const TEXT_KEYS = ['brand_name', 'legal_name', 'website', 'industry', 'official_description', 'brand_positioning', 'brand_tone', 'writing_guidelines'];
const LIST_KEYS = ['aliases', 'products', 'services', 'target_customers', 'differentiators', 'approved_terminology', 'forbidden_terminology', 'compliance_restrictions', 'official_domains', 'official_social_profiles'];
interface Icp { name: string; description: string; company_size: string; industries: string[]; pain_points: string[]; buying_triggers: string[] }
const lines = (v: unknown) => (Array.isArray(v) ? (v as string[]).join('\n') : '');
const toList = (s: string) => s.split('\n').map((x) => x.trim()).filter(Boolean);

export function ProfileEditorView({ pid }: BvViewProps) {
  const q = useProfile(pid);
  const save = useBvMutation<{ data: ProfileData; note: string }>(pid, 'put', () => '/profile');
  const approve = useBvMutation<{ version: number }>(pid, 'post', () => '/profile/approve');
  const [form, setForm] = useState<ProfileData | null>(null);
  const [note, setNote] = useState('');
  const source = q.data ? (q.data.draft?.data ?? q.data.approved?.data ?? q.data.defaults ?? {}) : null;
  const data = form ?? source;
  if (!q.data || !data) return <Loading q={q} />;
  const v = q.data;
  const set = (k: string, val: unknown) => setForm({ ...data, [k]: val });
  const icps = (data.ideal_customer_profiles as Icp[] | undefined) ?? [];
  const setIcp = (i: number, patch: Partial<Icp>) => set('ideal_customer_profiles', icps.map((x, j) => (j === i ? { ...x, ...patch } : x)));

  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_280px]">
      <Card title={v.draft ? `Editing draft v${v.draft.version}` : v.approved ? `Approved v${v.approved.version}: saving creates a new draft` : 'New brand profile'}>
        <p className="mb-3 text-[12px] text-ink-secondary">Subsystems only ever read the approved version. Saving makes a draft; someone with approval rights must approve it.</p>
        <div className="grid gap-3 md:grid-cols-2">
          {TEXT_KEYS.map((k) => (
            <label key={k} className={TEXT_AREA.has(k) ? 'md:col-span-2' : ''}>
              <span className="text-[11px] font-medium text-ink-secondary">{LABELS[k]}{k === 'brand_name' ? ' (required)' : ''}</span>
              {TEXT_AREA.has(k)
                ? <textarea className={input} rows={k === 'writing_guidelines' ? 5 : 3} value={String(data[k] ?? '')} onChange={(e) => set(k, e.target.value)} />
                : <input className={input} value={String(data[k] ?? '')} onChange={(e) => set(k, e.target.value)} />}
            </label>
          ))}
          {LIST_KEYS.map((k) => (
            <label key={k}>
              <span className="text-[11px] font-medium text-ink-secondary">{LABELS[k]} <span className="text-ink-muted">(one per line)</span></span>
              <textarea className={input} rows={3} value={lines(data[k])} onChange={(e) => set(k, e.target.value.split('\n'))} />
            </label>
          ))}
        </div>
        <h3 className="mt-4 text-[12px] font-semibold">Ideal customer profiles</h3>
        {icps.map((icp, i) => (
          <fieldset key={i} className="mt-2 grid gap-2 rounded-control border border-line-subtle p-2 md:grid-cols-3">
            <legend className="sr-only">Customer profile {i + 1}</legend>
            <input aria-label="Profile name" placeholder="Name" className={input} value={icp.name} onChange={(e) => setIcp(i, { name: e.target.value })} />
            <input aria-label="Company size" placeholder="Company size" className={input} value={icp.company_size} onChange={(e) => setIcp(i, { company_size: e.target.value })} />
            <button type="button" className={btn} onClick={() => set('ideal_customer_profiles', icps.filter((_, j) => j !== i))}>Remove</button>
            <textarea aria-label="Description" placeholder="Description" className={`${input} md:col-span-3`} rows={2} value={icp.description} onChange={(e) => setIcp(i, { description: e.target.value })} />
            {(['industries', 'pain_points', 'buying_triggers'] as const).map((k) => (
              <textarea key={k} aria-label={k.replace('_', ' ')} placeholder={`${k.replace('_', ' ')} (one per line)`} className={input} rows={2}
                value={lines(icp[k])} onChange={(e) => setIcp(i, { [k]: e.target.value.split('\n') })} />
            ))}
          </fieldset>
        ))}
        <button type="button" className={`${btn} mt-2`} onClick={() => set('ideal_customer_profiles', [...icps, { name: '', description: '', company_size: '', industries: [], pain_points: [], buying_triggers: [] }])}>Add customer profile</button>
        <div className="mt-4 flex flex-wrap items-center gap-2">
          <input aria-label="Change note" placeholder="What changed (optional)" className={`${input} max-w-sm`} value={note} onChange={(e) => setNote(e.target.value)} />
          <button type="button" className={primary} disabled={save.isPending}
            onClick={() => {
              const clean: ProfileData = { ...data };
              for (const k of LIST_KEYS) clean[k] = toList(lines(data[k]));
              clean.ideal_customer_profiles = icps.map((x) => ({ ...x, industries: toList(lines(x.industries)), pain_points: toList(lines(x.pain_points)), buying_triggers: toList(lines(x.buying_triggers)) }));
              save.mutate({ data: clean, note }, { onSuccess: () => { setForm(null); setNote(''); } });
            }}>Save draft</button>
          {v.draft && <button type="button" className={btn} disabled={approve.isPending || form !== null} title={form ? 'Save the draft first' : undefined}
            onClick={() => approve.mutate({ version: v.draft!.version })}>Approve draft v{v.draft.version}</button>}
        </div>
        <MutationError error={save.error ?? approve.error} />
      </Card>
      <div className="space-y-4">
        <Card title="From the project (read only)">
          <p className="text-[11px] text-ink-muted">Competitors and markets come from project settings and are frozen into each approved version.</p>
          <ul className="mt-2 text-[12px]">{v.registry.competitors.map((c) => <li key={c.domain}>{c.name || c.domain} <span className="text-ink-muted">{c.domain}</span></li>)}</ul>
          {!v.registry.competitors.length && <Empty>No competitors configured.</Empty>}
        </Card>
        <Card title="Version history">
          <ol className="space-y-1 text-[12px]">
            {v.history.map((h) => (
              <li key={h.version}><span className="font-medium">v{h.version}</span> {h.status}{h.approved_at ? ` · approved ${fmtDate(h.approved_at)}` : ` · saved ${fmtDate(h.created_at)}`}{h.note && <span className="block text-ink-muted">{h.note}</span>}</li>
            ))}
          </ol>
          {!v.history.length && <Empty>No versions yet.</Empty>}
        </Card>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------ documents
const KIND_LABELS: Record<string, string> = { pdf: 'PDF', docx: 'Word (DOCX)', txt: 'Text', markdown: 'Markdown', html: 'HTML file', catalog: 'Product catalogue (CSV/JSON)', internal: 'Internal document', api_docs: 'API documentation (OpenAPI)' };
const EXT_KIND: Record<string, string> = { pdf: 'pdf', docx: 'docx', txt: 'txt', md: 'markdown', markdown: 'markdown', html: 'html', htm: 'html', csv: 'catalog', json: 'catalog', yaml: 'api_docs', yml: 'api_docs' };

function toBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result).split(',')[1] ?? '');
    r.onerror = () => reject(r.error);
    r.readAsDataURL(file);
  });
}

export function DocumentManagerView({ pid }: BvViewProps) {
  const q = useDocuments(pid);
  const [open, setOpen] = useState<string | null>(null);
  const [kind, setKind] = useState('auto');
  const [url, setUrl] = useState('');
  const [urlKind, setUrlKind] = useState<'url' | 'sitemap' | 'api_docs'>('url');
  const upload = useBvMutation<{ kind: string; filename: string; content_base64: string }, BrandDocument>(pid, 'post', () => '/documents');
  const fromUrl = useBvMutation<{ url: string; kind: string }>(pid, 'post', () => '/documents/url');
  const del = useBvMutation<string>(pid, 'delete', (id) => `/documents/${id}`);
  const [fileError, setFileError] = useState('');
  if (!q.data) return <Loading q={q} />;
  const d = q.data;

  const onFile = async (file: File | undefined) => {
    setFileError('');
    if (!file) return;
    if (file.size > d.max_bytes) { setFileError(`The file is larger than ${Math.round(d.max_bytes / 1048576)} MB.`); return; }
    const ext = file.name.split('.').pop()?.toLowerCase() ?? '';
    const k = kind === 'auto' ? EXT_KIND[ext] : kind;
    if (!k) { setFileError('Choose the document type: the file extension is not recognised.'); return; }
    upload.mutate({ kind: k, filename: file.name, content_base64: await toBase64(file) });
  };

  return (
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Upload a document">
          <div className="flex flex-wrap items-center gap-2">
            <select aria-label="Document type" className={sel} value={kind} onChange={(e) => setKind(e.target.value)}>
              <option value="auto">Detect from extension</option>
              {Object.entries(KIND_LABELS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </select>
            <input aria-label="Choose file" type="file" className="text-[12px]" onChange={(e) => void onFile(e.target.files?.[0])} />
          </div>
          <p className="mt-2 text-[11px] text-ink-muted">Text is extracted, split into sections and passages, hashed and indexed. Factual sentences become <strong>proposed</strong> claims; none is approved automatically. {d.notion.configured ? '' : d.notion.detail + ' Export Notion pages as Markdown or PDF instead.'}</p>
          {upload.data && <p role="status" className="mt-2 text-[12px]">{upload.data.duplicate ? `Already uploaded as “${upload.data.title}”.` : `Added “${upload.data.title}”: ${upload.data.chunks} passages, ${upload.data.claims_proposed} claims proposed for review.`}</p>}
          {fileError && <p role="alert" className="mt-2 text-[12px] text-severity-critical">{fileError}</p>}
          <MutationError error={upload.error} />
        </Card>
        <Card title="Add a web page, sitemap or API docs URL">
          <div className="flex flex-wrap gap-2">
            <select aria-label="URL type" className={sel} value={urlKind} onChange={(e) => setUrlKind(e.target.value as typeof urlKind)}>
              <option value="url">Web page</option><option value="sitemap">Sitemap (same site, first 25 pages)</option><option value="api_docs">OpenAPI document</option>
            </select>
            <input aria-label="URL" className={`${input} min-w-[220px] flex-1`} placeholder="https://" value={url} onChange={(e) => setUrl(e.target.value)} />
            <button type="button" className={primary} disabled={!url || fromUrl.isPending} onClick={() => fromUrl.mutate({ url, kind: urlKind }, { onSuccess: () => setUrl('') })}>{fromUrl.isPending ? 'Reading…' : 'Add'}</button>
          </div>
          <p className="mt-2 text-[11px] text-ink-muted">Respects robots.txt; private network addresses are refused.</p>
          <MutationError error={fromUrl.error} />
        </Card>
      </div>
      <Card title={`Documents (${d.documents.length})`}>
        {!d.documents.length ? <Empty>No documents yet.</Empty> : (
          <table className="w-full text-[12px]">
            <thead><tr><Th>Title</Th><Th>Type</Th><Th>Passages</Th><Th>Claims proposed</Th><Th>Search</Th><Th>Added</Th><Th /></tr></thead>
            <tbody>{d.documents.map((doc) => (
              <tr key={doc.doc_id} className="border-t border-line-subtle">
                <Td><button type="button" className={link} onClick={() => setOpen(open === doc.doc_id ? null : doc.doc_id)}>{doc.title}</button><span className="block text-[11px] text-ink-muted">{doc.source_ref}</span></Td>
                <Td>{KIND_LABELS[doc.kind] ?? doc.kind}</Td><Td>{doc.chunks} in {doc.sections} sections</Td><Td>{doc.claims_proposed}</Td>
                <Td>{doc.embeddings === 'none' ? 'keyword' : 'semantic + keyword'}</Td><Td>{fmtDate(doc.created_at)}</Td>
                <Td><button type="button" className={btn} disabled={del.isPending} onClick={() => { if (window.confirm(`Delete “${doc.title}”? Claims keep a note that their source was removed.`)) del.mutate(doc.doc_id); }}>Delete</button></Td>
              </tr>
            ))}</tbody>
          </table>
        )}
      </Card>
      {open && <DocumentDetail pid={pid} id={open} />}
    </div>
  );
}

function DocumentDetail({ pid, id }: { pid: string; id: string }) {
  const q = useDocument(pid, id);
  if (!q.data) return <Loading q={q} />;
  const { document: doc, chunks, claims } = q.data;
  return (
    <Card title={doc.title}>
      <p className="text-[11px] text-ink-muted">SHA-256 {doc.sha256.slice(0, 16)}… · {Math.round(doc.size_bytes / 1024)} KB · {Object.entries(doc.metadata).filter(([, v]) => typeof v !== 'object').map(([k, v]) => `${k}: ${String(v)}`).join(' · ')}</p>
      <div className="mt-3 grid gap-4 lg:grid-cols-2">
        <div>
          <h3 className="text-[12px] font-semibold">Passages</h3>
          <ol className="mt-1 max-h-96 space-y-2 overflow-auto text-[12px]">
            {chunks.map((c) => <li key={c.chunk_id}><span className="text-[11px] font-medium text-ink-secondary">{c.section}{c.page ? ` · page ${c.page}` : ''}</span><p className="whitespace-pre-wrap">{c.text}</p></li>)}
          </ol>
        </div>
        <div>
          <h3 className="text-[12px] font-semibold">Claims drawn from this document</h3>
          <ul className="mt-1 space-y-2 text-[12px]">
            {claims.map((c) => <li key={c.claim_id}><ClaimStatusBadge status={c.status} /> {c.statement}</li>)}
          </ul>
          {!claims.length && <Empty>No factual sentences were found.</Empty>}
        </div>
      </div>
    </Card>
  );
}

// ------------------------------------------------------------------------------ products
export function ProductKnowledgeView({ pid, goTo }: BvViewProps) {
  const q = useProducts(pid);
  if (!q.data) return <Loading q={q} />;
  const d = q.data;
  return (
    <div className="space-y-4">
      {d.profile_status !== 'APPROVED' && <p className="rounded-control bg-elevated px-3 py-2 text-[12px]">No approved profile yet: products and services below come from the draft.</p>}
      {!d.items.length && <Card><Empty>No products or services in the profile. Add them in the Profile Editor.</Empty></Card>}
      <div className="grid gap-4 lg:grid-cols-2">
        {d.items.map((it) => (
          <Card key={it.name} title={<>{it.name} <span className="text-[11px] font-normal text-ink-muted">{it.type}</span></>}>
            <h3 className="text-[12px] font-medium text-ink-muted">Approved facts</h3>
            <ul className="mt-1 space-y-1 text-[12px]">{it.approved_claims.map((c) => <li key={c.claim_id}>{c.statement} <ValidityText v={c.validity} /></li>)}</ul>
            {!it.approved_claims.length && <Empty>No approved facts. AI answers about this cannot be verified.</Empty>}
            {it.proposed_claims.length > 0 && <p className="mt-2 text-[12px]"><button type="button" className={link} onClick={() => goTo('review')}>{it.proposed_claims.length} proposed claims waiting for review</button></p>}
            {it.reference.length > 0 && (
              <details className="mt-2 text-[12px]"><summary className="cursor-pointer text-ink-secondary">Reference passages (not approved)</summary>
                <ul className="mt-1 space-y-1">{it.reference.map((r) => <li key={r.chunk_id}><span className="text-ink-muted">{r.document} / {r.section}:</span> {r.text.slice(0, 300)}</li>)}</ul>
              </details>
            )}
          </Card>
        ))}
      </div>
      {d.unlinked_claims.length > 0 && (
        <Card title="Product and pricing claims not linked to a listed product">
          <ul className="space-y-1 text-[12px]">{d.unlinked_claims.map((c) => <li key={c.claim_id}><ClaimStatusBadge status={c.status} /> {c.statement}</li>)}</ul>
        </Card>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------ claims registry
interface ClaimForm { category: string; subject: string; statement: string; value: string; disallowed: string; is_exhaustive: boolean; key_fact: boolean; valid_from: string; valid_until: string; review_interval_days: number; evidence_url: string }
const EMPTY_FORM: ClaimForm = { category: 'company', subject: '', statement: '', value: '', disallowed: '', is_exhaustive: false, key_fact: false, valid_from: '', valid_until: '', review_interval_days: 180, evidence_url: '' };

export function ClaimsRegistryView({ pid, goTo }: BvViewProps) {
  const [status, setStatus] = useState<string>('approved');
  const [category, setCategory] = useState('');
  const q = useClaims(pid, status || undefined, category || undefined);
  const qcClaims = useQueryClient();
  const [form, setForm] = useState<ClaimForm | null>(null);
  const create = useBvMutation<Record<string, unknown>, BrandClaim>(pid, 'post', () => '/claims');
  const act = useBvMutation<{ id: string; action: 'retire' | 'verify'; note: string }>(pid, 'post', (b) => `/claims/${b.id}/${b.action}`, (b) => ({ note: b.note }));
  const cats = q.data?.categories ?? Object.entries(CATEGORY_LABELS).map(([key, label]) => ({ key, label }));

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <select aria-label="Claim status" className={sel} value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">All statuses</option>
          {(['approved', 'proposed', 'superseded', 'retired', 'rejected'] as ClaimStatus[]).map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
        <select aria-label="Category" className={sel} value={category} onChange={(e) => setCategory(e.target.value)}>
          <option value="">All categories</option>{cats.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}
        </select>
        <button type="button" className={primary} onClick={() => setForm(form ? null : EMPTY_FORM)}>{form ? 'Cancel' : 'Propose a claim'}</button>
      </div>
      {form && (
        <Card title="Propose a claim">
          <div className="grid gap-2 md:grid-cols-2">
            <label><span className="text-[11px] text-ink-secondary">Category</span>
              <select className={`${sel} w-full`} value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })}>{cats.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}</select></label>
            <label><span className="text-[11px] text-ink-secondary">Subject</span><input className={input} value={form.subject} placeholder="e.g. Starter plan price" onChange={(e) => setForm({ ...form, subject: e.target.value })} /></label>
            <label className="md:col-span-2"><span className="text-[11px] text-ink-secondary">Statement</span><input className={input} value={form.statement} placeholder="The Starter plan costs ₹39,999 per month." onChange={(e) => setForm({ ...form, statement: e.target.value })} /></label>
            <label><span className="text-[11px] text-ink-secondary">Exact value (compared with AI answers)</span><input className={input} value={form.value} placeholder="₹39,999" onChange={(e) => setForm({ ...form, value: e.target.value })} /></label>
            <label><span className="text-[11px] text-ink-secondary">Known wrong values (comma separated)</span><input className={input} value={form.disallowed} placeholder="₹29,999, free" onChange={(e) => setForm({ ...form, disallowed: e.target.value })} /></label>
            <label><span className="text-[11px] text-ink-secondary">Valid from</span><input type="date" className={input} value={form.valid_from} onChange={(e) => setForm({ ...form, valid_from: e.target.value })} /></label>
            <label><span className="text-[11px] text-ink-secondary">Valid until</span><input type="date" className={input} value={form.valid_until} onChange={(e) => setForm({ ...form, valid_until: e.target.value })} /></label>
            <label><span className="text-[11px] text-ink-secondary">Re-verify every (days)</span><input type="number" min={7} max={1095} className={input} value={form.review_interval_days} onChange={(e) => setForm({ ...form, review_interval_days: Number(e.target.value) })} /></label>
            <label><span className="text-[11px] text-ink-secondary">Evidence URL</span><input className={input} value={form.evidence_url} placeholder="https://yoursite.com/pricing" onChange={(e) => setForm({ ...form, evidence_url: e.target.value })} /></label>
            <label className="flex items-center gap-2 text-[12px]"><input type="checkbox" checked={form.is_exhaustive} onChange={(e) => setForm({ ...form, is_exhaustive: e.target.checked })} />This is the complete list (anything else AI names is wrong)</label>
            <label className="flex items-center gap-2 text-[12px]"><input type="checkbox" checked={form.key_fact} onChange={(e) => setForm({ ...form, key_fact: e.target.checked })} />Key fact (flag answers that omit it)</label>
          </div>
          <button type="button" className={`${primary} mt-3`} disabled={!form.subject || !form.statement || create.isPending}
            onClick={() => create.mutate({
              category: form.category, subject: form.subject, statement: form.statement, value: form.value,
              disallowed_values: form.disallowed.split(',').map((x) => x.trim()).filter(Boolean), is_exhaustive: form.is_exhaustive, key_fact: form.key_fact,
              valid_from: form.valid_from ? new Date(form.valid_from).toISOString() : null, valid_until: form.valid_until ? new Date(form.valid_until).toISOString() : null,
              review_interval_days: form.review_interval_days, evidence: form.evidence_url ? [{ kind: 'url', url: form.evidence_url }] : [],
            }, { onSuccess: () => setForm(null) })}>Propose</button>
          <p className="mt-1 text-[11px] text-ink-muted">The claim stays proposed until someone with approval rights approves it with evidence.</p>
          <MutationError error={create.error} />
        </Card>
      )}
      {!q.data ? <Loading q={q} /> : (
        <Card title={`${q.data.claims.length} claims`}>
          {!q.data.claims.length ? <Empty>No claims match.</Empty> : (
            <table className="w-full text-[12px]">
              <thead><tr><Th>Claim</Th><Th>Category</Th><Th>Status</Th><Th>Evidence</Th><Th>Valid</Th><Th>Last verified</Th><Th /></tr></thead>
              <tbody>{q.data.claims.map((c) => (
                <tr key={c.claim_id} className="border-t border-line-subtle">
                  <Td><span className="font-medium">{c.subject}</span><span className="block">{c.statement}</span>{c.value && <span className="block text-[11px] text-ink-muted">value: {c.value}{c.is_exhaustive ? ' · complete list' : ''}{c.key_fact ? ' · key fact' : ''}</span>}</Td>
                  <Td>{CATEGORY_LABELS[c.category] ?? c.category}</Td>
                  <Td><ClaimStatusBadge status={c.status} /><span className="block text-[11px] text-ink-muted">v{c.version} · {c.source_type.replace('_', ' ')}</span></Td>
                  <Td>{c.evidence.length ? <EvidenceList ev={c.evidence} /> : <span className="text-severity-medium">none</span>}</Td>
                  <Td><ValidityText v={c.validity} />{c.valid_until && <span className="block text-[11px] text-ink-muted">until {fmtDate(c.valid_until)}</span>}</Td>
                  <Td>{fmtDate(c.last_verified_at ?? c.approved_at)}{c.review_due_at && <span className="block text-[11px] text-ink-muted">due {fmtDate(c.review_due_at)}</span>}</Td>
                  <Td>
                    <div className="flex flex-col gap-1">
                      <button type="button" className={btn} onClick={() => goTo('history', c.claim_id)}>History</button>
                      <EditClaim pid={pid} claim={c} onDone={() => void qcClaims.invalidateQueries({ queryKey: ['brand-vault'] })} />
                      {c.status === 'approved' && <>
                        <button type="button" className={btn} disabled={act.isPending} onClick={() => act.mutate({ id: c.claim_id, action: 'verify', note: '' })}>Mark verified</button>
                        <button type="button" className={btn} disabled={act.isPending} onClick={() => { const note = window.prompt('Why is this claim no longer true?'); if (note) act.mutate({ id: c.claim_id, action: 'retire', note }); }}>Retire</button>
                      </>}
                    </div>
                  </Td>
                </tr>
              ))}</tbody>
            </table>
          )}
          <MutationError error={act.error} />
        </Card>
      )}
    </div>
  );
}

export function EvidenceList({ ev }: { ev: Evidence[] }) {
  return (
    <ul className="space-y-0.5">
      {ev.map((e, i) => (
        <li key={e.evidence_id ?? i} className="text-[11px]">
          {e.kind === 'url' && e.url ? <a className={link} href={e.url} target="_blank" rel="noreferrer noopener">{e.url.replace(/^https?:\/\//, '').slice(0, 50)}</a>
            : e.kind === 'document_chunk' ? <span>{e.document ?? 'document'}: “{(e.quote ?? '').slice(0, 120)}”</span>
              : e.kind === 'document_removed' ? <span className="text-severity-medium">source document was deleted</span>
                : <span>note: {e.quote}</span>}
        </li>
      ))}
    </ul>
  );
}

// ------------------------------------------------------------------------------ claim history
export function ClaimHistoryView({ pid, focus, goTo }: BvViewProps) {
  const all = useClaims(pid);
  const lineages = useMemo(() => {
    const m = new Map<string, BrandClaim>();
    for (const c of all.data?.claims ?? []) {
      const cur = m.get(c.lineage_id);
      if (!cur || c.version > cur.version) m.set(c.lineage_id, c);
    }
    return Array.from(m.values());
  }, [all.data]);
  const id = focus ?? lineages[0]?.claim_id ?? null;
  const q = useClaimHistory(pid, id);
  const focusLineage = all.data?.claims.find((c) => c.claim_id === id)?.lineage_id;
  if (!all.data) return <Loading q={all} />;
  if (!lineages.length) return <Card><Empty>No claims yet.</Empty></Card>;
  return (
    <div className="space-y-4">
      <select aria-label="Claim" className={sel} value={lineages.find((l) => l.lineage_id === focusLineage)?.claim_id ?? ''} onChange={(e) => goTo('history', e.target.value)}>
        {lineages.map((l) => <option key={l.lineage_id} value={l.claim_id}>{l.subject} (v{l.version})</option>)}
      </select>
      {!q.data ? <Loading q={q} /> : (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card title="Versions">
            <ol className="space-y-3 text-[12px]">
              {q.data.versions.map((v) => (
                <li key={v.claim_id} className="border-l-2 border-line-subtle pl-3">
                  <div className="flex items-center gap-2"><span className="font-medium">v{v.version}</span><ClaimStatusBadge status={v.status} /></div>
                  <p>{v.statement}</p>
                  {v.value && <p className="text-ink-muted">value: {v.value}</p>}
                  <p className="text-[11px] text-ink-muted">{v.approved_at ? `approved ${fmtDate(v.approved_at)} by ${v.approved_by}` : `proposed ${fmtDate(v.created_at)}`}{v.valid_until ? ` · in force until ${fmtDate(v.valid_until)}` : ''}</p>
                </li>
              ))}
            </ol>
          </Card>
          <Card title="Approval history">
            <ol className="space-y-1 text-[12px]">
              {q.data.events.map((e) => (
                <li key={e.event_id}><span className="font-medium">{e.action.replace(/_/g, ' ')}</span> · v{e.snapshot.version ?? '?'} · {e.actor} · {new Date(e.at).toLocaleString()}{e.note && <span className="block text-ink-muted">“{e.note}”</span>}</li>
              ))}
            </ol>
          </Card>
        </div>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------ evidence review & approval
export function EvidenceReviewView({ pid }: BvViewProps) {
  const q = useReview(pid);
  const decide = useBvMutation<{ id: string; action: 'approve' | 'reject'; note: string }>(pid, 'post', (b) => `/claims/${b.id}/${b.action}`, (b) => ({ note: b.note }));
  const addEv = useBvMutation<{ id: string; kind: string; url?: string; quote?: string }>(pid, 'post', (b) => `/claims/${b.id}/evidence`, ({ id: _id, ...rest }) => rest);
  const approveProfile = useBvMutation<{ version: number }>(pid, 'post', () => '/profile/approve');
  const [evUrl, setEvUrl] = useState<Record<string, string>>({});
  if (!q.data) return <Loading q={q} />;
  const d = q.data;
  return (
    <div className="space-y-4">
      {d.profile_draft && (
        <Card title={`Profile draft v${d.profile_draft.version} waiting for approval`}>
          <p className="text-[12px] text-ink-secondary">Saved {fmtDate(d.profile_draft.created_at)} by {d.profile_draft.created_by}{d.profile_draft.note ? `: ${d.profile_draft.note}` : ''}.</p>
          <button type="button" className={`${primary} mt-2`} disabled={approveProfile.isPending} onClick={() => approveProfile.mutate({ version: d.profile_draft!.version })}>Approve profile v{d.profile_draft.version}</button>
          <MutationError error={approveProfile.error} />
        </Card>
      )}
      <Card title={`Proposed claims (${d.proposed_claims.length})`}>
        <p className="mb-2 text-[12px] text-ink-secondary">Claims proposed by documents, AI suggestions, people or older fact records. A claim needs evidence before it can be approved, and only a person can approve it.</p>
        {!d.proposed_claims.length ? <Empty>Nothing waiting for review.</Empty> : (
          <ul className="space-y-3">
            {d.proposed_claims.map((c) => (
              <li key={c.claim_id} className="rounded-control border border-line-subtle p-3 text-[12px]">
                <div className="flex flex-wrap items-center gap-2"><span className="font-medium">{c.subject}</span><span className="text-ink-muted">{CATEGORY_LABELS[c.category] ?? c.category} · from {c.source_type.replace('_', ' ')}</span></div>
                <p className="mt-1">{c.statement}</p>
                {c.replaces && <p className="mt-1 text-ink-secondary">Replaces approved v{c.replaces.version}: <span className="line-through">{c.replaces.statement}</span></p>}
                <div className="mt-2"><span className="text-[12px] font-medium text-ink-muted">Evidence</span>{c.evidence.length ? <EvidenceList ev={c.evidence} /> : <p className="text-severity-medium">No evidence yet: add a source URL before approving.</p>}</div>
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <input aria-label={`Evidence URL for ${c.subject}`} className={`${input} max-w-xs`} placeholder="https:// source" value={evUrl[c.claim_id] ?? ''} onChange={(e) => setEvUrl({ ...evUrl, [c.claim_id]: e.target.value })} />
                  <button type="button" className={btn} disabled={!evUrl[c.claim_id] || addEv.isPending} onClick={() => addEv.mutate({ id: c.claim_id, kind: 'url', url: evUrl[c.claim_id] }, { onSuccess: () => setEvUrl({ ...evUrl, [c.claim_id]: '' }) })}>Add evidence</button>
                  <button type="button" className={primary} disabled={!c.evidence.length || decide.isPending} title={c.evidence.length ? undefined : 'Add evidence first'} onClick={() => decide.mutate({ id: c.claim_id, action: 'approve', note: '' })}>Approve</button>
                  <button type="button" className={btn} disabled={decide.isPending} onClick={() => { const note = window.prompt('Reason for rejecting (optional)') ?? ''; decide.mutate({ id: c.claim_id, action: 'reject', note }); }}>Reject</button>
                </div>
              </li>
            ))}
          </ul>
        )}
        <MutationError error={decide.error ?? addEv.error} />
      </Card>
      <Card title={`Approved claims due for re-verification (${d.due_for_reverification.length})`}>
        {!d.due_for_reverification.length ? <Empty>All approved claims are within their review interval.</Empty> : (
          <ul className="space-y-1 text-[12px]">{d.due_for_reverification.map((c) => <li key={c.claim_id}>{c.statement} <ValidityText v={c.validity} /></li>)}</ul>
        )}
      </Card>
    </div>
  );
}
