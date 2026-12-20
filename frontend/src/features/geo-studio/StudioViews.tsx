import { useMemo, useState } from 'react';
import { btn, Card, Empty, input, link, primary, sel, Td, Th, Tile } from '@/features/brand-vault/ui';
import {
  isGateRun, label, statements, useContent, useContentList, useDiff, useGMutation, usePerformance, usePreview, usePublishes, useReviewQueue,
  useStudioMeta, when, type ContentDetail, type GateRun, type Metric, type Research, type StudioMeta,
} from './api';
import { Badge, Err, GateCard, GateDots, Score } from './ui';

export interface SViewProps { pid: string; focus: string | null; open: (contentId: string | null, view?: string) => void }

// ------------------------------------------------------------------------------ shared: picker and create form
function CreateForm({ pid, meta, onCreated }: { pid: string; meta: StudioMeta; onCreated: (id: string) => void }) {
  const [f, setF] = useState({ title: '', format: 'blog_post', target_prompt: '', target_keyword: '', market: '', target_url: '' });
  const create = useGMutation<typeof f, ContentDetail>(pid, 'post', () => '/studio/content', (b) => ({ ...b, target_url: b.target_url || null }));
  const spec = meta.formats.find((x) => x.key === f.format);
  return (
    <Card title="New piece">
      <form className="grid gap-2 md:grid-cols-2" onSubmit={(e) => { e.preventDefault(); create.mutate(f, { onSuccess: (d) => onCreated(d.content_id) }); }}>
        <label className="text-[11px] text-ink-secondary">Title<input className={input} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} required /></label>
        <label className="text-[11px] text-ink-secondary">Format
          <select className={`${sel} w-full`} value={f.format} onChange={(e) => setF({ ...f, format: e.target.value })}>
            {meta.formats.map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}
          </select>
        </label>
        <label className="text-[11px] text-ink-secondary">Target AI prompt<input className={input} value={f.target_prompt} placeholder="how long does a CRM migration take" onChange={(e) => setF({ ...f, target_prompt: e.target.value })} /></label>
        <label className="text-[11px] text-ink-secondary">Target keyword<input className={input} value={f.target_keyword} onChange={(e) => setF({ ...f, target_keyword: e.target.value })} /></label>
        <label className="text-[11px] text-ink-secondary">Market (country code)<input className={input} maxLength={2} value={f.market} placeholder="US" onChange={(e) => setF({ ...f, market: e.target.value.toUpperCase() })} /></label>
        <label className="text-[11px] text-ink-secondary">Existing page to update (optional)<input className={input} value={f.target_url} placeholder="https://yoursite.com/page" onChange={(e) => setF({ ...f, target_url: e.target.value })} /></label>
        {spec && <p className="text-[11px] text-ink-muted md:col-span-2">{spec.label}: about {spec.words} words. {spec.structure} Structured data: {spec.schema.join(', ') || 'none'}.</p>}
        <div className="md:col-span-2"><button type="submit" className={primary} disabled={create.isPending}>Create</button> <Err error={create.error} /></div>
      </form>
    </Card>
  );
}

function Picker({ pid, focus, open, view }: SViewProps & { view: string }) {
  const meta = useStudioMeta(pid);
  const list = useContentList(pid);
  const order = meta.data?.gates.map((g) => g.key) ?? [];
  return (
    <div className="space-y-3">
      <Card title="Content">
        {list.isLoading ? <p className="text-[12px] text-ink-muted">Loading…</p> : !list.data?.length ? <Empty>No content yet. Create a piece below to start with research.</Empty> : (
          <table className="w-full text-[12px]">
            <thead><tr><Th>Title</Th><Th>Format</Th><Th>Status</Th><Th>Version</Th><Th>Gates</Th><Th>Updated</Th></tr></thead>
            <tbody>
              {list.data.map((c) => (
                <tr key={c.content_id} className={c.content_id === focus ? 'bg-elevated' : ''}>
                  <Td><button type="button" className={link} onClick={() => open(c.content_id, view)}>{c.title}</button></Td>
                  <Td>{meta.data?.formats.find((x) => x.key === c.format)?.label ?? c.format}{c.mode === 'update' ? ' (update)' : ''}</Td>
                  <Td><Badge value={c.status} /></Td><Td>v{c.current_version ?? '—'}{c.approved_version ? ` · approved v${c.approved_version}` : ''}</Td>
                  <Td><GateDots summary={c.gate_summary} order={order} /></Td><Td>{when(c.updated_at)}</Td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      {meta.data && <CreateForm pid={pid} meta={meta.data} onCreated={(id) => open(id, 'research')} />}
    </div>
  );
}

function Header({ c, open }: { c: ContentDetail; open: SViewProps['open'] }) {
  return (
    <div className="flex flex-wrap items-center gap-2 text-[12px]">
      <button type="button" className={btn} onClick={() => open(null)}>← All content</button>
      <strong className="text-[14px] text-ink-primary">{c.title}</strong><Badge value={c.status} />
      <span className="text-ink-muted">{c.format_spec?.label} · v{c.current_version ?? '—'}{c.approved_version ? ` · approved v${c.approved_version}` : ''}
        {c.target_prompt ? ` · prompt “${c.target_prompt}”` : ''}{c.target_url ? ` · updates ${c.target_url}` : ''}</span>
    </div>
  );
}

/** Loads the focused piece; without one shows the picker. */
function WithContent({ props, view, children }: { props: SViewProps; view: string; children: (c: ContentDetail) => React.ReactNode }) {
  const q = useContent(props.pid, props.focus);
  if (!props.focus) return <Picker {...props} view={view} />;
  if (q.isLoading) return <p className="text-[12px] text-ink-muted">Loading…</p>;
  if (q.error || !q.data) return <Err error={q.error ?? new Error('Not found')} />;
  return <div className="space-y-3"><Header c={q.data} open={props.open} />{children(q.data)}</div>;
}

function gatesOf(c: ContentDetail): GateRun | null {
  return isGateRun(c.current?.gates) ? c.current!.gates as GateRun : null;
}

// ------------------------------------------------------------------------------ 1. research
function ResearchBlocks({ r }: { r: Research }) {
  const b = r.blocks;
  const ai = b.ai_cited as { status: string; reason?: string; runs?: number; engines?: string[]; pages?: { url: string; times: number; engines: string[] }[] };
  const comp = (b.competitor_pages?.pages ?? []) as { url: string; status: string; title?: string; words?: number; schema_types?: string[]; source_id?: string; reason?: string }[];
  const own = (b.existing_content as { pages?: { url: string; title?: string; readiness?: number | null }[]; target?: { url: string; status: string; title?: string } });
  const questions = (b.related_questions?.questions ?? []) as string[];
  const fan = (b.fanouts?.queries ?? []) as string[];
  const claims = b.brand.claims ?? [];
  const sd = b.structured_data as { format_types?: string[]; competitor_types?: { type: string; pages: number }[] };
  return (
    <div className="space-y-3">
      <div className="grid gap-2 md:grid-cols-4">
        {Object.entries(r.summary).map(([k, v]) => <Tile key={k} label={label(k)} value={<Badge value={v === 'ok' ? 'pass' : v === 'not_requested' ? 'not_run' : 'warn'} text={label(v)} />} />)}
      </div>
      <div className="grid gap-3 lg:grid-cols-2">
        <Card title="Search intent and questions">
          <p className="text-[12px]"><strong>{label(String(b.intent?.intent ?? ''))}</strong> <span className="text-ink-muted">— {String(b.intent?.method ?? '')}</span></p>
          <h4 className="mt-2 text-[12px] font-medium text-ink-muted">Related questions (People Also Ask)</h4>
          {questions.length ? <ul className="list-disc pl-5 text-[12px]">{questions.map((q) => <li key={q}>{q}</li>)}</ul> : <p className="text-[12px] text-ink-muted">{b.related_questions?.status === 'not_requested' ? 'Uses paid SERP data; tick “use paid research data”.' : 'None found.'}</p>}
          <h4 className="mt-2 text-[12px] font-medium text-ink-muted">Query fan-outs</h4>
          {fan.length ? <ul className="list-disc pl-5 text-[12px]">{fan.map((q) => <li key={q}>{q}</li>)}</ul> : <p className="text-[12px] text-ink-muted">None found.</p>}
          <p className="mt-1 text-[11px] text-ink-muted">{String(b.fanouts?.method ?? '')}</p>
        </Card>
        <Card title="Sources AI engines cite for this prompt">
          {ai.status !== 'ok' ? <p className="text-[12px] text-ink-muted">{ai.reason ?? label(ai.status)}</p> : (
            <>
              <p className="mb-1 text-[12px] text-ink-secondary">{ai.runs} tracked answers from {ai.engines?.join(', ')}.</p>
              <ul className="space-y-1 text-[12px]">{ai.pages?.map((p) => <li key={p.url}><a className={link} href={p.url} target="_blank" rel="noreferrer">{p.url}</a> — cited {p.times}× ({p.engines.join(', ')})</li>)}</ul>
            </>
          )}
        </Card>
        <Card title="Competitor pages read">
          {!comp.length ? <p className="text-[12px] text-ink-muted">{b.competitor_pages?.status === 'none_found' ? 'No competitor pages to read yet.' : label(b.competitor_pages?.status ?? '')}</p> : (
            <table className="w-full text-[12px]"><thead><tr><Th>Page</Th><Th>Words</Th><Th>Schema</Th><Th>Source</Th></tr></thead>
              <tbody>{comp.map((p) => <tr key={p.url}><Td><a className={link} href={p.url} target="_blank" rel="noreferrer">{p.title || p.url}</a>{p.status !== 'ok' && <span className="text-ink-muted"> ({p.reason})</span>}</Td>
                <Td>{p.words ?? '—'}</Td><Td>{p.schema_types?.join(', ') || '—'}</Td><Td>{p.source_id ?? '—'}</Td></tr>)}</tbody></table>
          )}
        </Card>
        <Card title="Your existing content">
          {own.target && <p className="mb-1 text-[12px]">Page being updated: <a className={link} href={own.target.url} target="_blank" rel="noreferrer">{own.target.title || own.target.url}</a> <Badge value={own.target.status === 'ok' ? 'pass' : 'fail'} text={own.target.status} /></p>}
          {own.pages?.length ? <ul className="space-y-1 text-[12px]">{own.pages.map((p) => <li key={p.url}><a className={link} href={p.url} target="_blank" rel="noreferrer">{p.title || p.url}</a> — readiness <Score v={p.readiness} /></li>)}</ul>
            : <p className="text-[12px] text-ink-muted">No graded pages of yours match this topic.</p>}
        </Card>
        <Card title={`Approved brand knowledge${b.brand.profile_version ? ` (profile v${b.brand.profile_version})` : ''}`}>
          {b.brand.status !== 'ok' ? <p className="text-[12px] text-severity-high">{b.brand.reason ?? 'Not configured'}</p> : null}
          {claims.length ? <ul className="space-y-1 text-[12px]">{claims.map((c) => <li key={c.claim_id}><code className="text-[10px] text-ink-muted">C:{c.claim_id}</code> {c.statement}</li>)}</ul>
            : <p className="text-[12px] text-ink-muted">No approved claims match. The writer will request verification instead of stating facts.</p>}
        </Card>
        <Card title="Structured data">
          <p className="text-[12px]">This format carries: <strong>{sd.format_types?.join(', ') || 'none'}</strong></p>
          <p className="text-[12px] text-ink-secondary">Competitors use: {sd.competitor_types?.length ? sd.competitor_types.map((t) => `${t.type} (${t.pages})`).join(', ') : 'nothing detected'}</p>
        </Card>
      </div>
      <Card title={`Citable sources the writer may use (${r.sources.length})`}>
        {!r.sources.length ? <Empty>No sources. The writer can only use approved brand claims.</Empty> : (
          <table className="w-full text-[12px]"><thead><tr><Th>ID</Th><Th>Origin</Th><Th>Source</Th><Th>Excerpt</Th></tr></thead>
            <tbody>{r.sources.map((s) => <tr key={s.id}><Td><code>{s.id}</code></Td><Td><Badge value={s.origin === 'customer' ? 'pass' : 'pending'} text={s.origin === 'customer' ? 'Your page' : 'External'} /></Td>
              <Td>{s.url ? <a className={link} href={s.url} target="_blank" rel="noreferrer">{s.title}</a> : s.title}</Td><Td className="max-w-md truncate text-ink-secondary">{s.text.slice(0, 160)}</Td></tr>)}</tbody></table>
        )}
      </Card>
    </div>
  );
}

export function ResearchView(props: SViewProps) {
  const { pid } = props;
  const meta = useStudioMeta(pid);
  const [paid, setPaid] = useState(false);
  const [gen, setGen] = useState({ model: 'platform', instructions: '', max_cost_usd: 1 });
  const run = useGMutation<{ id: string }>(pid, 'post', (b) => `/studio/content/${b.id}/research`, () => ({ use_paid_data: paid }));
  const write = useGMutation<{ id: string }>(pid, 'post', (b) => `/studio/content/${b.id}/generate`, () => gen);
  return (
    <WithContent props={props} view="research">
      {(c) => (
        <>
          <Card title="Research" actions={
            <span className="flex items-center gap-2 text-[12px]">
              <label className="flex items-center gap-1"><input type="checkbox" checked={paid} onChange={(e) => setPaid(e.target.checked)} /> use paid research data (SERP, keyword metrics)</label>
              <button type="button" className={primary} disabled={run.isPending} onClick={() => run.mutate({ id: c.content_id })}>{run.isPending ? 'Researching…' : c.research ? 'Re-run research' : 'Run research'}</button>
            </span>}>
            <p className="text-[12px] text-ink-secondary">Research is captured before writing and kept with the piece. The writer may only use these sources and your approved brand claims; you can see exactly what was used.</p>
            <Err error={run.error} />
          </Card>
          {c.research ? <ResearchBlocks r={c.research} /> : <Empty>No research yet.</Empty>}
          {c.research && (
            <Card title="Generate a draft">
              <div className="grid gap-2 md:grid-cols-3">
                <label className="text-[11px] text-ink-secondary">Model
                  <select className={`${sel} w-full`} value={gen.model} onChange={(e) => setGen({ ...gen, model: e.target.value })}>
                    {meta.data?.models.map((m) => <option key={m.id} value={m.id} disabled={!m.available}>{m.label}{m.available ? '' : ' (not configured)'}</option>)}
                  </select>
                </label>
                <label className="text-[11px] text-ink-secondary">Cost limit (USD)<input type="number" min={0.01} step={0.1} className={input} value={gen.max_cost_usd} onChange={(e) => setGen({ ...gen, max_cost_usd: Number(e.target.value) })} /></label>
                <label className="text-[11px] text-ink-secondary md:col-span-3">Extra instructions<textarea className={input} rows={2} value={gen.instructions} onChange={(e) => setGen({ ...gen, instructions: e.target.value })} /></label>
              </div>
              <div className="mt-2 flex items-center gap-2">
                <button type="button" className={primary} disabled={write.isPending || !['DRAFT', 'CHANGES_REQUESTED', 'APPROVED', 'PUBLISHED', 'PUBLISH_FAILED', 'REJECTED'].includes(c.status)}
                  onClick={() => write.mutate({ id: c.content_id }, { onSuccess: () => props.open(c.content_id, 'editor') })}>{write.isPending ? 'Writing and checking…' : 'Generate and run gates'}</button>
                <span className="text-[11px] text-ink-muted">Creates a new version. Every gate then runs on it; finishing generation is not a pass.</span>
              </div>
              <Err error={write.error} />
            </Card>
          )}
        </>
      )}
    </WithContent>
  );
}

// ------------------------------------------------------------------------------ 2. editor
const EDITABLE = ['DRAFT', 'CHANGES_REQUESTED', 'APPROVED', 'PUBLISHED', 'PUBLISH_FAILED', 'REJECTED'];

function GateOverview({ g, meta }: { g: GateRun | null; meta: StudioMeta | undefined }) {
  if (!g) return <p className="text-[12px] text-ink-muted">Gates have not run on this version.</p>;
  return (
    <div className="space-y-1">
      <p className="text-[11px] text-ink-muted">Run {when(g.run_at)} by {g.run_by} on v{g.version}.</p>
      <ol className="space-y-1">
        {g.order.map((k, i) => (
          <li key={k} className="flex items-start gap-2 text-[12px]">
            <span className="w-4 text-ink-muted">{i + 1}.</span><Badge value={g.gates[k]?.status ?? 'not_run'} />
            <span><strong>{g.labels[k]}</strong>{meta?.gates.find((x) => x.key === k)?.hard ? <span className="text-[10px] text-ink-muted"> must pass</span> : null} — <span className="text-ink-secondary">{g.gates[k]?.summary}</span></span>
          </li>
        ))}
      </ol>
      {g.blocking.length > 0 && <p className="text-[12px] text-severity-critical">Blocking: {g.blocking.map((k) => g.labels[k]).join(', ')}.</p>}
    </div>
  );
}

function Editor({ pid, c, meta }: { pid: string; c: ContentDetail; meta: StudioMeta | undefined }) {
  const [md, setMd] = useState(c.current?.markdown ?? '');
  const [schema, setSchema] = useState(c.current?.schema_jsonld ?? '');
  const [note, setNote] = useState('');
  const [preview, setPreview] = useState(false);
  const save = useGMutation<{ id: string }>(pid, 'put', (b) => `/studio/content/${b.id}`, () => ({ markdown: md, schema_jsonld: schema, note }));
  const gates = useGMutation<{ id: string }>(pid, 'post', (b) => `/studio/content/${b.id}/gates`, () => ({}));
  const tr = useGMutation<{ id: string; action: string; note?: string }>(pid, 'post', (b) => `/studio/content/${b.id}/transition`, (b) => ({ action: b.action, note: b.note ?? '' }));
  const dirty = md !== (c.current?.markdown ?? '') || schema !== (c.current?.schema_jsonld ?? '');
  const editable = EDITABLE.includes(c.status);
  const g = gatesOf(c);
  const [a, setA] = useState<number | undefined>(undefined);
  const [b2, setB2] = useState<number | undefined>(undefined);
  const diff = useDiff(pid, c.content_id, a, b2);
  const insertSnippet = (snippet: string) => {
    if (!editable) return;
    setMd((prev) => (prev ? `${prev.replace(/\s+$/, '')}\n\n${snippet}\n` : `${snippet}\n`));
  };
  return (
    <div className="grid gap-3 xl:grid-cols-[1fr_380px]">
      <div className="space-y-3">
        <Card
          title={`Editor — v${c.current_version ?? 0}`}
          actions={
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[11px] text-ink-muted">Cite inline: [C:claim_id], [S1], [VERIFY: …]</span>
              <button type="button" className={btn} onClick={() => setPreview((p) => !p)}>
                {preview ? 'Hide preview' : 'Side-by-side preview'}
              </button>
            </div>
          }
        >
          {c.status === 'IN_REVIEW' && <p className="mb-2 text-[12px] text-severity-high">In review: withdraw it from review to edit.</p>}
          {(c.status === 'APPROVED' || c.status === 'PUBLISHED') && <p className="mb-2 text-[12px] text-severity-high">Saving creates a new version and returns the piece to draft; the approval does not carry over.</p>}
          <div className="mb-2 flex flex-wrap items-center gap-1 rounded-control border border-line-subtle bg-elevated p-1.5 text-[11px]" role="toolbar" aria-label="Markdown formatting and block commands">
            <button type="button" className={btn} disabled={!editable} onClick={() => insertSnippet('## Section heading')}>/h2 Heading</button>
            <button type="button" className={btn} disabled={!editable} onClick={() => insertSnippet('### Direct answer\nConcise 40–60 word factual answer. [C:claim_id]')}>/answer Block</button>
            <button type="button" className={btn} disabled={!editable} onClick={() => insertSnippet('| Criteria | Our Product | Alternative |\n| --- | --- | --- |\n| Pricing | ... | ... |')}>/table Compare</button>
            <button type="button" className={btn} disabled={!editable} onClick={() => insertSnippet('## Frequently Asked Questions\n\n### Question?\nDirect factual answer. [S1]')}>/faq Block</button>
            <button type="button" className={btn} disabled={!editable} onClick={() => insertSnippet('> Key takeaway backed by verified data. [C:claim_id]')}>/callout Quote</button>
            <button type="button" className={btn} disabled={!editable} onClick={() => insertSnippet('[C:claim_id]')}>+ Brand Claim</button>
            <button type="button" className={btn} disabled={!editable} onClick={() => insertSnippet('[VERIFY: confirm figure before publish]')}>+ Verify Flag</button>
          </div>
          <div className={preview ? 'grid gap-3 lg:grid-cols-2' : undefined}>
            <label className="block text-[11px] text-ink-secondary">Content (Markdown)
              <textarea aria-label="Content markdown" className={`${input} font-mono`} rows={22} value={md} disabled={!editable} onChange={(e) => setMd(e.target.value)} />
            </label>
            {preview && (
              <div className="rounded-control border border-line-subtle bg-canvas p-3 text-[13px] leading-relaxed overflow-y-auto max-h-[500px]" aria-label="Markdown live preview">
                {md.split(/\n{2,}/).filter(Boolean).map((block, idx) => {
                  if (block.startsWith('### ')) return <h3 key={idx} className="mt-3 text-[14px] font-semibold">{block.slice(4)}</h3>;
                  if (block.startsWith('## ')) return <h2 key={idx} className="mt-4 text-[16px] font-semibold">{block.slice(3)}</h2>;
                  if (block.startsWith('# ')) return <h1 key={idx} className="text-[18px] font-bold">{block.slice(2)}</h1>;
                  if (block.startsWith('> ')) return <blockquote key={idx} className="my-2 border-l-2 border-accent pl-3 text-ink-secondary">{block.slice(2)}</blockquote>;
                  return <p key={idx} className="my-2 whitespace-pre-wrap">{block}</p>;
                })}
              </div>
            )}
          </div>
          <label className="mt-2 block text-[11px] text-ink-secondary">Structured data (JSON-LD; leave empty to derive it from the content)
            <textarea aria-label="Structured data" className={`${input} font-mono`} rows={6} value={schema} disabled={!editable} onChange={(e) => setSchema(e.target.value)} />
          </label>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <input className={`${input} max-w-xs`} placeholder="Version note" value={note} onChange={(e) => setNote(e.target.value)} disabled={!editable} />
            <button type="button" className={primary} disabled={!editable || !dirty || save.isPending} onClick={() => save.mutate({ id: c.content_id }, { onSuccess: () => setNote('') })}>Save as new version</button>
            <button type="button" className={btn} disabled={dirty || gates.isPending || !c.current_version} onClick={() => gates.mutate({ id: c.content_id })}>{gates.isPending ? 'Running gates…' : 'Run quality gates'}</button>
            {dirty && <span className="text-[11px] text-ink-muted">Save before running gates.</span>}
          </div>
          <Err error={save.error ?? gates.error} />
        </Card>
        <Card title="Version history">
          <table className="w-full text-[12px]"><thead><tr><Th>Version</Th><Th>Source</Th><Th>By</Th><Th>At</Th><Th>Gates</Th><Th>Note</Th><Th>Compare</Th></tr></thead>
            <tbody>{c.versions.map((v) => (
              <tr key={v.version}><Td>v{v.version}{v.version === c.approved_version ? ' ✓ approved' : ''}{v.version === c.published_version ? ' · published' : ''}</Td><Td>{v.source}</Td><Td>{v.created_by}</Td>
                <Td>{when(v.created_at)}</Td><Td>{v.gates_run_at ? when(v.gates_run_at) : '—'}</Td><Td>{v.note || '—'}</Td>
                <Td><button type="button" className={btn} onClick={() => setA(v.version)}>A</button> <button type="button" className={btn} onClick={() => setB2(v.version)}>B</button></Td></tr>
            ))}</tbody></table>
          {a && b2 && a !== b2 && (
            <div className="mt-2">
              <p className="text-[12px]">v{a} → v{b2}: +{diff.data?.added ?? 0} / −{diff.data?.removed ?? 0} lines{diff.data?.schema_changed ? ' · structured data changed' : ''}</p>
              <pre className="max-h-80 overflow-auto rounded bg-elevated p-2 text-[11px]">{diff.data?.diff.map((l, i) => (
                <div key={i} className={l.startsWith('+') ? 'text-status-ok' : l.startsWith('-') ? 'text-status-failed' : 'text-ink-secondary'}>{l}</div>))}</pre>
            </div>
          )}
        </Card>
      </div>
      <div className="space-y-3">
        <Card title="Quality pipeline"><GateOverview g={g} meta={meta} /></Card>
        <Card title="Workflow">
          <div className="flex flex-wrap gap-2">
            {(c.status === 'DRAFT' || c.status === 'CHANGES_REQUESTED') && <button type="button" className={primary} disabled={tr.isPending} onClick={() => tr.mutate({ id: c.content_id, action: 'submit' })}>Submit for review</button>}
            {c.status === 'IN_REVIEW' && <button type="button" className={btn} onClick={() => tr.mutate({ id: c.content_id, action: 'withdraw' })}>Withdraw from review</button>}
            {c.status !== 'ARCHIVED' && <button type="button" className={btn} onClick={() => tr.mutate({ id: c.content_id, action: 'archive' })}>Archive</button>}
            {(c.status === 'ARCHIVED' || c.status === 'REJECTED') && <button type="button" className={btn} onClick={() => tr.mutate({ id: c.content_id, action: 'restore' })}>Restore to draft</button>}
          </div>
          <Err error={tr.error} />
          <h4 className="mt-3 text-[12px] font-medium text-ink-muted">Review and approval history</h4>
          {!c.reviews.length ? <p className="text-[12px] text-ink-muted">None yet.</p> : (
            <ul className="space-y-1 text-[12px]">{c.reviews.map((r) => (
              <li key={r.review_id}><strong>{label(r.action)}</strong> by {r.actor} · v{r.version} · {when(r.at)}{r.note ? <div className="text-ink-secondary">“{r.note}”</div> : null}
                {r.action === 'approved' && <div className="text-[10px] text-ink-muted">sha256 {r.sha256.slice(0, 12)}…</div>}</li>))}</ul>
          )}
        </Card>
      </div>
    </div>
  );
}

export function EditorView(props: SViewProps) {
  const meta = useStudioMeta(props.pid);
  return <WithContent props={props} view="editor">{(c) => <Editor key={`${c.content_id}-${c.current_version ?? 0}`} pid={props.pid} c={c} meta={meta.data} />}</WithContent>;
}

// ------------------------------------------------------------------------------ 3. brand compliance
export function BrandComplianceView(props: SViewProps) {
  const [checked, setChecked] = useState<Record<string, boolean>>({});
  return (
    <WithContent props={props} view="brand">
      {(c) => {
        const g = gatesOf(c);
        const brand = g?.gates.brand;
        return (
          <div className="grid gap-3 lg:grid-cols-2">
            <GateCard title="Brand FactCheck and brand rules" gate={brand} hard>
              {brand?.used_terms?.length ? <p className="mt-2 text-[12px]">Approved terminology used: {brand.used_terms.join(', ')}</p> : null}
            </GateCard>
            <Card title="Reviewer checklist">
              <p className="mb-2 text-[12px] text-ink-secondary">Tone, positioning, audience and market cannot be judged reliably by a machine. The reviewer confirms each point against the approved brand profile.</p>
              {!brand?.manual_checks?.length ? <p className="text-[12px] text-ink-muted">Run the gates to build the checklist.</p> : (
                <ul className="space-y-1">{brand.manual_checks.map((m) => (
                  <li key={m}><label className="flex items-start gap-2 text-[12px]"><input type="checkbox" checked={Boolean(checked[m])} onChange={(e) => setChecked({ ...checked, [m]: e.target.checked })} />{m}</label></li>))}</ul>
              )}
            </Card>
            <GateCard title="Duplicate content check" gate={g?.gates.duplicate} hard />
            <GateCard title="Content generation" gate={g?.gates.generation} hard />
          </div>
        );
      }}
    </WithContent>
  );
}

// ------------------------------------------------------------------------------ 4. evidence panel
export function EvidenceView(props: SViewProps) {
  const [only, setOnly] = useState<'all' | 'problems'>('problems');
  return (
    <WithContent props={props} view="evidence">
      {(c) => {
        const g = gatesOf(c)?.gates.evidence;
        const rows = statements(c.current).filter((s) => only === 'all' || s.state !== 'supported');
        return (
          <div className="space-y-3">
            <div className="grid gap-2 md:grid-cols-6">
              <Tile label="Factual statements" value={g?.counts?.checked ?? '—'} />
              <Tile label="Supported" value={g?.counts?.supported ?? '—'} />
              <Tile label="Unsupported" value={g?.counts?.unsupported ?? '—'} />
              <Tile label="Awaiting verification" value={g?.counts?.needs_verification ?? '—'} />
              <Tile label="Customer facts" value={g?.counts?.customer_facts ?? '—'} sub="from approved brand claims" />
              <Tile label="External" value={g?.counts?.external ?? '—'} sub="from research sources" />
            </div>
            <Card title="Evidence" actions={
              <span className="flex items-center gap-2"><Badge value={g?.status ?? 'not_run'} />
                <select className={sel} value={only} onChange={(e) => setOnly(e.target.value as 'all' | 'problems')}><option value="problems">Problems only</option><option value="all">All statements</option></select></span>}>
              {g?.method && <p className="mb-2 text-[11px] text-ink-muted">{g.method}</p>}
              {!statements(c.current).length ? <Empty>{g ? 'No factual statements needing evidence were found.' : 'Run the quality gates to check evidence.'}</Empty> : !rows.length ? <Empty>Every factual statement is supported.</Empty> : (
                <table className="w-full text-[12px]"><thead><tr><Th>Statement</Th><Th>Type</Th><Th>State</Th><Th>Evidence</Th><Th>Problems</Th></tr></thead>
                  <tbody>{rows.map((s, i) => (
                    <tr key={i}><Td className="max-w-sm">{s.text}</Td><Td>{s.kinds.map(label).join(', ') || 'link'}</Td><Td><Badge value={s.state} /></Td>
                      <Td>{s.support.map((x) => (
                        <div key={x.ref}><code className="text-[10px]">{x.ref}</code> <Badge value={x.type === 'customer_fact' ? 'pass' : 'pending'} text={x.type === 'customer_fact' ? 'Customer fact' : x.type === 'customer_page' ? 'Your page' : 'External'} />{' '}
                          {x.url ? <a className={link} href={x.url} target="_blank" rel="noreferrer">{x.title || x.url}</a> : <span className="text-ink-secondary">{x.statement}</span>}</div>))}
                        {!s.support.length && <span className="text-ink-muted">none</span>}</Td>
                      <Td className="max-w-sm text-severity-critical">{s.problems.join(' ')}{s.verification_requests.length ? <span className="text-severity-high">Verify: {s.verification_requests.join('; ')}</span> : null}</Td></tr>
                  ))}</tbody></table>
              )}
            </Card>
          </div>
        );
      }}
    </WithContent>
  );
}

// ------------------------------------------------------------------------------ 5. citation readiness
export function CitationView(props: SViewProps) {
  return (
    <WithContent props={props} view="citation">
      {(c) => {
        const g = gatesOf(c);
        const cite = g?.gates.citation;
        const geo = g?.gates.geo;
        return (
          <div className="grid gap-3 lg:grid-cols-2">
            <GateCard title="Citation readiness for the target prompt" gate={cite}>
              {cite?.factors?.length ? (
                <ul className="mt-2 space-y-1">{cite.factors.map((f) => (
                  <li key={f.key} className="flex items-center gap-2 text-[12px]"><span className="w-48 text-ink-secondary">{f.label}</span>
                    <span className="h-2 flex-1 rounded bg-elevated"><span className="block h-2 rounded bg-accent" style={{ width: `${f.score ?? 0}%` }} /></span><Score v={f.score} /></li>))}</ul>
              ) : null}
              <p className="mt-2 text-[11px] text-ink-muted">A readiness score built from the factors above, not a probability that an engine will cite the page.</p>
            </GateCard>
            <GateCard title="GEO validation (AI readiness)" gate={geo}>
              {geo?.dimensions ? <div className="mt-2 grid grid-cols-2 gap-1 text-[12px]">{Object.entries(geo.dimensions).map(([k, v]) => <div key={k}>{label(k)}: <Score v={v} /></div>)}</div> : null}
            </GateCard>
            <GateCard title="SEO validation" gate={g?.gates.seo} />
            <GateCard title="Research" gate={g?.gates.research} hard />
          </div>
        );
      }}
    </WithContent>
  );
}

// ------------------------------------------------------------------------------ 6. approval queue
export function ApprovalQueueView(props: SViewProps) {
  const { pid } = props;
  const meta = useStudioMeta(pid);
  const q = useReviewQueue(pid);
  const [sel2, setSel] = useState<string | null>(props.focus);
  const detail = useContent(pid, sel2);
  const [note, setNote] = useState('');
  const [ack, setAck] = useState(false);
  const tr = useGMutation<{ id: string; action: string }>(pid, 'post', (b) => `/studio/content/${b.id}/transition`, (b) => ({ action: b.action, note, acknowledge_advisory: ack }));
  const order = meta.data?.gates.map((g) => g.key) ?? [];
  const c = detail.data;
  const g = c ? gatesOf(c) : null;
  return (
    <div className="grid gap-3 xl:grid-cols-[420px_1fr]">
      <Card title="Approval queue">
        {!q.data?.length ? <Empty>Nothing waiting for review.</Empty> : (
          <ul className="divide-y divide-line-subtle">{q.data.map((r) => (
            <li key={r.content_id} className="py-2">
              <button type="button" className={`${link} text-left`} onClick={() => { setSel(r.content_id); setNote(''); setAck(false); }}>{r.title}</button>
              <div className="mt-0.5 flex flex-wrap items-center gap-2 text-[11px] text-ink-muted"><Badge value={r.status} /> v{r.current_version}
                {r.submitted_by ? ` · submitted by ${r.submitted_by} ${when(r.submitted_at)}` : ''}<GateDots summary={r.gates} order={order} /></div>
            </li>))}</ul>
        )}
      </Card>
      {!c ? <Card title="Review"><Empty>Select a piece to review.</Empty></Card> : (
        <div className="space-y-3">
          <Card title={`Review: ${c.title} (v${c.current_version})`} actions={<Badge value={c.status} />}>
            <GateOverview g={g} meta={meta.data} />
            {g && g.advisory_failures.length > 0 && c.status === 'IN_REVIEW' && (
              <label className="mt-2 flex items-center gap-2 text-[12px] text-severity-high"><input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />
                I have reviewed the failed advisory gates ({g.advisory_failures.map((k) => g.labels[k]).join(', ')}) and accept them.</label>
            )}
            {c.status === 'IN_REVIEW' && (
              <div className="mt-2 space-y-2">
                <textarea className={input} rows={2} placeholder="Reviewer note (required to request changes or reject)" value={note} onChange={(e) => setNote(e.target.value)} />
                <div className="flex flex-wrap gap-2">
                  <button type="button" className={primary} disabled={tr.isPending} onClick={() => tr.mutate({ id: c.content_id, action: 'approve' })}>Approve v{c.current_version}</button>
                  <button type="button" className={btn} disabled={tr.isPending} onClick={() => tr.mutate({ id: c.content_id, action: 'request_changes' })}>Request changes</button>
                  <button type="button" className={btn} disabled={tr.isPending} onClick={() => tr.mutate({ id: c.content_id, action: 'reject' })}>Reject</button>
                </div>
                <p className="text-[11px] text-ink-muted">Approval is recorded with your name and bound to this exact version (sha256 {c.current?.sha256.slice(0, 12)}…). Any later edit needs a new approval.</p>
              </div>
            )}
            {c.status === 'APPROVED' && <p className="mt-2 text-[12px]">Approved. <button type="button" className={link} onClick={() => props.open(c.content_id, 'publishing')}>Publish it →</button></p>}
            <Err error={tr.error} />
          </Card>
          <Card title="Content"><pre className="max-h-[520px] overflow-auto whitespace-pre-wrap text-[12px]">{c.current?.markdown}</pre></Card>
        </div>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------ 7. publishing manager
function PublishPanel({ pid, c, meta }: { pid: string; c: ContentDetail; meta: StudioMeta }) {
  const [iid, setIid] = useState(meta.integrations[0]?.integration_id ?? '');
  const [at, setAt] = useState('');
  const preview = usePreview(pid, c.content_id, iid || undefined);
  const pub = useGMutation<{ id: string }>(pid, 'post', (b) => `/studio/content/${b.id}/publish`,
    () => ({ integration_id: iid, scheduled_for: at ? new Date(at).toISOString() : null }));
  const canPublish = ['APPROVED', 'PUBLISH_FAILED', 'PUBLISHED'].includes(c.status) && c.approved_version === c.current_version;
  if (!meta.integrations.length) return <Card title="Publish"><Empty>No CMS integration. Connect WordPress, Shopify, Webflow or GitHub under Integrations.</Empty></Card>;
  return (
    <Card title="Publish">
      {!canPublish && <p className="mb-2 text-[12px] text-severity-high">Only the approved version can be published. Current status: {label(c.status)}.</p>}
      <div className="flex flex-wrap items-end gap-2">
        <label className="text-[11px] text-ink-secondary">Destination
          <select className={`${sel} block`} value={iid} onChange={(e) => setIid(e.target.value)}>
            {meta.integrations.map((i) => <option key={i.integration_id} value={i.integration_id}>{i.name} ({i.provider}{i.native ? '' : ', generic'})</option>)}
          </select>
        </label>
        <label className="text-[11px] text-ink-secondary">Schedule (optional)<input type="datetime-local" className={`${input} block`} value={at} onChange={(e) => setAt(e.target.value)} /></label>
        <button type="button" className={primary} disabled={!canPublish || pub.isPending || !iid} onClick={() => pub.mutate({ id: c.content_id })}>
          {at ? 'Schedule' : pub.isPending ? 'Publishing…' : `Publish now (${meta.publish_credits} credits)`}</button>
      </div>
      <p className="mt-1 text-[11px] text-ink-muted">Before publishing, the approved version is checked again against your brand facts as they are now. Credits are refunded if the CMS rejects it.</p>
      <Err error={pub.error} />
      {preview.data && (
        <div className="mt-3">
          <p className="text-[12px]"><strong>What will happen:</strong> {preview.data.action} · slug <code>{preview.data.slug}</code> · {preview.data.words} words</p>
          <iframe title="Publish preview" sandbox="" className="mt-2 h-96 w-full rounded border border-line-subtle bg-white" srcDoc={`<h1>${preview.data.title.replace(/</g, '&lt;')}</h1>${preview.data.html}`} />
        </div>
      )}
      <Err error={preview.error} />
    </Card>
  );
}

export function PublishingView(props: SViewProps) {
  const { pid } = props;
  const meta = useStudioMeta(pid);
  const hist = usePublishes(pid);
  const list = useContentList(pid);
  const titles = useMemo(() => Object.fromEntries((list.data ?? []).map((c) => [c.content_id, c.title])), [list.data]);
  const act = useGMutation<{ id: string; op: 'verify' | 'rollback' | 'cancel' }>(pid, 'post', (b) => `/studio/publishes/${b.id}/${b.op}`, () => ({}));
  const focused = useContent(pid, props.focus);
  return (
    <div className="space-y-3">
      {props.focus && focused.data && meta.data ? <><Header c={focused.data} open={props.open} /><PublishPanel pid={pid} c={focused.data} meta={meta.data} /></>
        : <Card title="Publish"><p className="text-[12px] text-ink-secondary">Choose an approved piece from the list (Content Editor or Approval Queue) to publish it.</p></Card>}
      <Card title="Publishing history">
        {!hist.data?.length ? <Empty>Nothing published yet.</Empty> : (
          <table className="w-full text-[12px]"><thead><tr><Th>Content</Th><Th>Version</Th><Th>Destination</Th><Th>Status</Th><Th>URL</Th><Th>Verification</Th><Th>When</Th><Th /></tr></thead>
            <tbody>{hist.data.map((p) => (
              <tr key={p.publish_id}>
                <Td><button type="button" className={link} onClick={() => props.open(p.content_id, 'publishing')}>{titles[p.content_id] ?? p.content_id}</button></Td>
                <Td>v{p.version} · {p.operation}</Td><Td>{p.provider}</Td><Td><Badge value={p.status} /><div className="max-w-xs text-[11px] text-ink-muted">{p.message}</div></Td>
                <Td>{p.published_url ? <a className={link} href={p.published_url} target="_blank" rel="noreferrer">open</a> : '—'}</Td>
                <Td>{p.verification?.status ? <><Badge value={p.verification.status} /><div className="text-[11px] text-ink-muted">{p.verification.detail}</div></> : '—'}</Td>
                <Td>{p.status === 'scheduled' ? `scheduled ${when(p.scheduled_for)}` : when(p.executed_at ?? p.created_at)} by {p.created_by}{p.rolled_back_at ? ` · rolled back by ${p.rolled_back_by}` : ''}</Td>
                <Td className="whitespace-nowrap">
                  {['live', 'submitted', 'pending_merge', 'draft_created'].includes(p.status) && <button type="button" className={btn} onClick={() => act.mutate({ id: p.publish_id, op: 'verify' })}>Verify</button>}{' '}
                  {['live', 'submitted', 'pending_merge', 'draft_created'].includes(p.status) && p.rollback_supported ? <button type="button" className={btn} onClick={() => act.mutate({ id: p.publish_id, op: 'rollback' })}>Roll back</button> : null}
                  {p.status === 'scheduled' && <button type="button" className={btn} onClick={() => act.mutate({ id: p.publish_id, op: 'cancel' })}>Cancel</button>}
                </Td>
              </tr>))}</tbody></table>
        )}
        <Err error={act.error} />
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ 8. performance
function MetricCard({ name, m, fmt }: { name: string; m: Metric | undefined; fmt?: (v: unknown) => string }) {
  const f = fmt ?? ((v: unknown) => (v === null || v === undefined ? '—' : String(v)));
  if (!m) return null;
  const pairs: [string, string, string][] = [['before', 'after', ''], ['avg_position_before', 'avg_position_after', ' (avg position)'],
    ['cited_rate_before', 'cited_rate_after', ' (% of answers citing you)']];
  const p = pairs.find(([a]) => a in m);
  return (
    <div className="rounded-card border border-line-subtle bg-surface p-3">
      <div className="mb-1 flex items-center justify-between"><h3 className="text-[13px] font-semibold">{name}</h3><Badge value={m.status === 'measured' ? 'pass' : 'not_run'} text={label(m.status)} /></div>
      {m.status === 'not_measured' ? <p className="text-[12px] text-ink-muted">{m.reason}</p> : p ? (
        <p className="text-[12px]">Before <strong>{f(m[p[0]])}</strong> → after <strong>{f(m[p[1]])}</strong>{p[2]}</p>
      ) : null}
      {typeof m.basis === 'string' && <p className="text-[11px] text-ink-muted">{m.basis}</p>}
    </div>
  );
}

export function PerformanceView(props: SViewProps) {
  const perf = usePerformance(props.pid, props.focus);
  return (
    <WithContent props={props} view="performance">
      {() => {
        const d = perf.data;
        if (perf.isLoading) return <p className="text-[12px] text-ink-muted">Loading…</p>;
        if (!d || d.status !== 'measured') return <Empty>{d?.reason ?? 'Performance is measured after publishing.'}</Empty>;
        const m = d.metrics ?? {};
        return (
          <div className="space-y-3">
            <p className="text-[12px] text-ink-secondary">Published {when(d.published_at)} at <a className={link} href={d.url} target="_blank" rel="noreferrer">{d.url}</a>. Comparing {d.window_days}-day windows before and after. {d.note}</p>
            <div className="grid gap-3 md:grid-cols-3">
              <MetricCard name="Organic rankings" m={m.rankings} />
              <MetricCard name="AI citations of the page" m={m.ai_citations} />
              <MetricCard name="Target prompt visibility" m={m.prompt_visibility} />
              <MetricCard name="AI referral traffic" m={m.ai_referrals} />
              <MetricCard name="Conversions" m={m.conversions} />
              <MetricCard name="Revenue" m={m.revenue} fmt={(v) => (typeof v === 'number' ? v.toLocaleString(undefined, { style: 'currency', currency: String(m.revenue?.currency ?? 'USD') }) : '—')} />
            </div>
            <Card title="What to do next"><ul className="list-disc pl-5 text-[12px]">{d.next_actions?.map((a) => <li key={a}>{a}</li>)}</ul></Card>
          </div>
        );
      }}
    </WithContent>
  );
}

