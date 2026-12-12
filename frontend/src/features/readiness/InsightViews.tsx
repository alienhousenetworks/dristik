import { useState, type ReactNode } from 'react';
import { ScoreTrendChart } from '@/components/charts/Charts';
import { Card, Empty, Loading, MutationError, Td, Th, btn, input, link, sel } from '@/features/brand-vault/ui';
import { API_BASE } from '@/api/client';
import { DIM_LABEL, DIM_ORDER, base, fmt, useEvidence, usePages, useQueue, useRMutation, useTrends, type Rec } from './api';
import type { RViewProps } from './ReadinessPage';
import { CheckText, JsonBlock, Note, PriorityBadge, Score, queueStatusText, shortUrl } from './ui';
import { FormattedData } from '@/components/data/DataView';

// ------------------------------------------------------------------------------ Historical Score Trends
export function TrendsView({ pid, focus, goTo }: RViewProps) {
  const pages = usePages(pid);
  const url = focus && focus.startsWith('http') ? focus : undefined;
  const q = useTrends(pid, url);
  const series = q.data?.series ?? [];
  const data = series.map((s) => ({ label: new Date((s.created_at ?? s.at)!).toLocaleDateString(), Readiness: s.overall ?? s.average ?? null }));
  return (
    <div className="space-y-4">
      <Card title="Readiness over time">
        <label className="text-[12px]">Show{' '}
          <select className={sel} value={url ?? ''} onChange={(e) => goTo('trends', e.target.value || null)}>
            <option value="">Whole site (average per grading run)</option>
            {(pages.data ?? []).map((p) => <option key={p.url_key} value={p.url}>{shortUrl(p.url)}</option>)}
          </select>
        </label>
        {!q.data ? <Loading q={q} /> : series.length === 0 ? <Empty>No history yet: grade {url ? 'this page' : 'the site'} at least once.</Empty> : (
          <>
            <ScoreTrendChart data={data} series={[{ key: 'Readiness', name: url ? 'Readiness' : 'Average readiness', color: 'var(--accent)' }]} />
            <div className="mt-3 overflow-x-auto">
              <table className="w-full text-[12px]">
                <thead><tr><Th>When</Th><Th>Source</Th><Th>Readiness</Th>{DIM_ORDER.map((d) => <Th key={d}>{DIM_LABEL[d]}</Th>)}{!url && <Th>Pages</Th>}</tr></thead>
                <tbody>
                  {[...series].reverse().map((s) => (
                    <tr key={s.grade_id ?? s.batch_id} className="border-t border-line-subtle">
                      <Td>{s.grade_id ? <button type="button" className={link} onClick={() => goTo('breakdown', s.grade_id)}>{fmt(s.created_at)}</button>
                        : <button type="button" className={link} onClick={() => goTo('bulk', s.batch_id)}>{fmt(s.at)}</button>}</Td>
                      <Td>{s.source}{s.scoring_version ? ` · ${s.scoring_version}` : ''}</Td>
                      <Td><Score value={s.overall ?? s.average} /></Td>
                      {DIM_ORDER.map((d) => <Td key={d} className="tabular-nums">{s.dimensions?.[d] === null || s.dimensions?.[d] === undefined ? '—' : Math.round(s.dimensions[d]!)}</Td>)}
                      {!url && <Td>{s.pages}</Td>}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Note>Scores from different scoring versions are not directly comparable; the version is shown with each point.</Note>
          </>
        )}
      </Card>
      {url && (q.data?.citation ?? []).length > 0 && (
        <Card title="Citation readiness assessments of this page">
          <table className="w-full text-[12px]">
            <thead><tr><Th>When</Th><Th>Prompt</Th><Th>Citation readiness</Th></tr></thead>
            <tbody>{q.data!.citation!.slice().reverse().map((c) => (
              <tr key={c.assessment_id} className="border-t border-line-subtle">
                <Td><button type="button" className={link} onClick={() => goTo('citation', c.assessment_id)}>{fmt(c.at)}</button></Td><Td>{c.prompt}</Td><Td><Score value={c.score} kind="citation" /></Td>
              </tr>
            ))}</tbody>
          </table>
        </Card>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------ Evidence Viewer
export function EvidenceView({ pid, focus, goTo }: RViewProps) {
  const pages = usePages(pid);
  const id = focus ?? pages.data?.[0]?.grade_id ?? null;
  const q = useEvidence(pid, id);
  const [check, setCheck] = useState<string | null>(null);
  if (!id) return pages.isLoading ? <Loading q={pages} /> : <Empty>No grades yet.</Empty>;
  if (!q.data) return <Loading q={q} />;
  const e = q.data;
  const all = DIM_ORDER.flatMap((d) => (e.result.dimensions[d]?.checks ?? []).map((c) => ({ ...c, dim: d })));
  const sel1 = all.find((c) => c.id === check) ?? all.find((c) => c.status === 'fail') ?? all[0];
  return (
    <div className="space-y-4">
      <Card title={`Evidence for ${shortUrl(e.url)}`} actions={<div className="flex gap-2">
        <button type="button" className={btn} onClick={() => goTo('breakdown', e.grade_id)}>Score breakdown</button>
        <a className={btn} href={`${API_BASE}${base(pid)}/grades/${e.grade_id}/source`} target="_blank" rel="noreferrer">Stored HTML</a>
      </div>}>
        <dl className="grid gap-x-4 gap-y-1 text-[12px] sm:grid-cols-2">
          <div><dt className="inline text-ink-muted">Graded </dt><dd className="inline">{fmt(e.created_at)} ({e.source}, {e.scoring_version})</dd></div>
          <div><dt className="inline text-ink-muted">HTTP </dt><dd className="inline">{e.status_code ?? '—'} · {e.html_chars.toLocaleString()} characters stored{e.html_truncated ? ' (truncated)' : ''}</dd></div>
          <div><dt className="inline text-ink-muted">HTML SHA-256 </dt><dd className="inline break-all font-mono text-[11px]">{e.html_sha256}</dd></div>
          <div><dt className="inline text-ink-muted">Content SHA-256 </dt><dd className="inline break-all font-mono text-[11px]">{e.content_sha256}</dd></div>
          <div><dt className="inline text-ink-muted">Main content from </dt><dd className="inline">{e.extraction.main_method.replace(/_/g, ' ')}</dd></div>
          <div><dt className="inline text-ink-muted">robots.txt </dt><dd className="inline">{e.context.robots_txt === null ? String(e.context.robots_note ?? 'not checked') : 'read'} · sitemap URLs {String(e.context.sitemap_url_count ?? 'not read')}</dd></div>
        </dl>
      </Card>
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]">
        <Card title="Checks">
          <ul className="max-h-[520px] space-y-1 overflow-auto text-[12px]">
            {all.map((c) => (
              <li key={`${c.dim}-${c.id}`}>
                <button type="button" aria-pressed={sel1?.id === c.id} onClick={() => setCheck(c.id)}
                  className={`flex w-full items-center justify-between gap-2 rounded-control px-2 py-1 text-left ${sel1?.id === c.id ? 'bg-elevated' : 'hover:bg-elevated'}`}>
                  <span><span className="text-ink-muted">{DIM_LABEL[c.dim]} · </span>{c.label}</span><CheckText status={c.status} />
                </button>
              </li>
            ))}
          </ul>
        </Card>
        {sel1 && (
          <Card title={sel1.label} actions={<CheckText status={sel1.status} />}>
            <p className="text-[12px] text-ink-secondary">{sel1.detail}</p>
            <p className="mt-1 text-[11px] text-ink-muted">Score {sel1.score ?? '—'} · weight {sel1.weight}</p>
            <div className="mt-2"><FormattedData data={sel1.evidence} /></div>
          </Card>
        )}
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Extracted outline">
          <ul className="max-h-72 overflow-auto text-[12px]">
            {e.extraction.headings.map((h, i) => <li key={i} style={{ paddingLeft: (h.level - 1) * 12 }}><span className="text-ink-muted">H{h.level} </span>{h.text || <em>(empty)</em>}</li>)}
            {!e.extraction.headings.length && <li className="text-ink-muted">No headings.</li>}
          </ul>
        </Card>
        <Card title="JSON-LD as served">
          {e.extraction.jsonld.length === 0 ? <Empty>No JSON-LD.</Empty> : e.extraction.jsonld.map((b) => (
            <div key={b.index} className="mb-2">
              <p className="text-[12px]">Block {b.index + 1}: {b.ok ? 'parses' : <span className="text-severity-critical">does not parse: {b.error}</span>}</p>
              <JsonBlock value={b.ok ? b.items : b.excerpt} label={`JSON-LD block ${b.index + 1}`} />
            </div>
          ))}
        </Card>
      </div>
      <Card title="Main content as extracted (first 400 blocks)">
        <ol className="max-h-96 space-y-1 overflow-auto text-[12px]">
          {e.extraction.blocks.map((b, i) => (
            <li key={i} className={b.type === 'heading' ? 'font-semibold' : ''}><span className="mr-1 text-[10px] uppercase text-ink-muted">{b.type === 'heading' ? `h${b.level}` : b.type}</span>{b.text}</li>
          ))}
        </ol>
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ Improvement Queue
export function QueueView({ pid, focus, goTo }: RViewProps) {
  const [status, setStatus] = useState('open');
  const [priority, setPriority] = useState('');
  const q = useQueue(pid, { status: status || undefined, priority: priority || undefined });
  const items = q.data?.items ?? [];
  const open = focus ? items.find((r) => r.rec_id === focus) : null;
  return (
    <div className="space-y-4">
      <Card title="Improvement queue" actions={<a className={btn} href={`${API_BASE}${base(pid)}/queue/export.csv`}>Export CSV</a>}>
        <div className="flex flex-wrap gap-2 text-[12px]">
          <label>Status{' '}<select className={sel} value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">All</option>{['open', 'in_progress', 'done', 'verified', 'dismissed'].map((s) => <option key={s} value={s}>{queueStatusText(s)}</option>)}
          </select></label>
          <label>Priority{' '}<select className={sel} value={priority} onChange={(e) => setPriority(e.target.value)}>
            <option value="">All</option><option>P1</option><option>P2</option><option>P3</option>
          </select></label>
          {q.data && <span className="self-center text-ink-muted">
            {Object.entries(q.data.counts.by_status).map(([k, v]) => `${v} ${queueStatusText(k).toLowerCase()}`).join(' · ')}
          </span>}
        </div>
        {!q.data ? <Loading q={q} /> : items.length === 0 ? <Empty>Nothing here. Grade pages or assess prompts to fill the queue.</Empty> : (
          <table className="mt-3 w-full text-[12px]">
            <thead><tr><Th>Priority</Th><Th>Finding</Th><Th>Page</Th><Th>Prompt</Th><Th>Expected outcome</Th><Th>Status</Th></tr></thead>
            <tbody>
              {items.map((r) => (
                <tr key={r.rec_id} className={`border-t border-line-subtle ${focus === r.rec_id ? 'bg-elevated' : ''}`}>
                  <Td><PriorityBadge p={r.priority} /></Td>
                  <Td><button type="button" className={`${link} text-left`} onClick={() => goTo('queue', r.rec_id)}>{r.finding.length > 140 ? `${r.finding.slice(0, 140)}…` : r.finding}</button></Td>
                  <Td>{shortUrl(r.url)}</Td><Td>{r.prompt_text ?? '—'}</Td><Td>{r.expected_outcome}</Td><Td>{queueStatusText(r.status)}</Td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      {open && <RecDetail pid={pid} r={open} goTo={goTo} />}
    </div>
  );
}

function RecDetail({ pid, r, goTo }: { pid: string; r: Rec; goTo: RViewProps['goTo'] }) {
  const [note, setNote] = useState('');
  const [assignee, setAssignee] = useState(r.assignee ?? '');
  const patch = useRMutation<{ status?: string; note?: string; assignee?: string }, Rec>(pid, 'patch', () => `/queue/${r.rec_id}`);
  const recheck = useRMutation<void, Rec>(pid, 'post', () => `/queue/${r.rec_id}/recheck`, () => ({}));
  const fields: [string, ReactNode][] = [
    ['Finding', r.finding],
    ['Affected URL', <a key="u" className={link} href={r.url} target="_blank" rel="noreferrer">{r.url}</a>],
    ['Related prompt', r.prompt_text ?? 'None assessed yet'],
    ['Evidence', r.evidence.grade_id
      ? <button key="e" type="button" className={link} onClick={() => goTo('evidence', r.evidence.grade_id)}>Grade {r.evidence.grade_id} · check “{r.evidence.check}” ({r.evidence.status})</button>
      : <button key="e" type="button" className={link} onClick={() => goTo('citation', r.evidence.assessment_id)}>Assessment {r.evidence.assessment_id} · factor “{r.evidence.factor}”</button>],
    ['Business impact', r.business_impact],
    ['Suggested correction', r.suggested_correction],
    ['Priority', <PriorityBadge key="p" p={r.priority} />],
    ['Expected measurable outcome', r.expected_outcome],
    ['Validation procedure', r.validation],
  ];
  return (
    <Card title="Recommendation" actions={<span className="text-[12px]">{queueStatusText(r.status)}</span>}>
      <dl className="grid gap-2 text-[12px] md:grid-cols-[180px_1fr]">
        {fields.map(([k, v]) => <div key={k} className="contents"><dt className="font-medium text-ink-muted">{k}</dt><dd>{v}</dd></div>)}
      </dl>
      <details className="mt-2 text-[12px]"><summary>Evidence data</summary><FormattedData data={r.evidence.data} className="mt-1" /></details>
      <div className="mt-3 flex flex-wrap items-end gap-2">
        <label className="text-[12px]">Assignee<input className={input} value={assignee} onChange={(e) => setAssignee(e.target.value)} /></label>
        <label className="min-w-[240px] flex-1 text-[12px]">Note<input className={input} value={note} onChange={(e) => setNote(e.target.value)} /></label>
        <button type="button" className={btn} disabled={patch.isPending} onClick={() => patch.mutate({ assignee: assignee || undefined, note: note || undefined })}>Save</button>
        {r.status === 'open' && <button type="button" className={btn} onClick={() => patch.mutate({ status: 'in_progress' })}>Start</button>}
        {(r.status === 'open' || r.status === 'in_progress') && <button type="button" className={btn} onClick={() => patch.mutate({ status: 'done' })}>Mark fixed</button>}
        {r.status !== 'verified' && <button type="button" className={btn} disabled={recheck.isPending} onClick={() => recheck.mutate()}>{recheck.isPending ? 'Re-checking…' : 'Re-check now'}</button>}
        {r.status !== 'dismissed' && r.status !== 'verified' && <button type="button" className={btn} onClick={() => patch.mutate({ status: 'dismissed', note: note || undefined })}>Dismiss</button>}
        {r.status === 'dismissed' && <button type="button" className={btn} onClick={() => patch.mutate({ status: 'open' })}>Reopen</button>}
      </div>
      {recheck.data && <p role="status" className="mt-2 text-[12px]">{recheck.data.status === 'verified' ? 'Verified: the re-grade shows the check passing.' : 'Re-checked: the issue is still present.'}</p>}
      <MutationError error={patch.error ?? recheck.error} />
      <details className="mt-2 text-[12px]"><summary>History</summary>
        <ul className="mt-1 space-y-0.5">{r.history.map((h, i) => <li key={i}>{fmt(h.at)} · {h.event} · {h.by}{h.note ? ` · ${h.note}` : ''}</li>)}</ul>
      </details>
    </Card>
  );
}
