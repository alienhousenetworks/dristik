import { Fragment, useState } from 'react';
import { CitedPages } from './CitedPages';
import { Card, Empty, Loading, MutationError, Td, Th, Tile, btn, input, link, primary, sel } from '@/features/brand-vault/ui';
import {
  fmt, useAssessment, useCitation, useComparison, useComparisons, useModel, useRMutation,
  type Assessment, type CitationResult, type Comparison, type PromptRow,
} from './api';
import type { RViewProps } from './ReadinessPage';
import { Bar, Concepts, Note, Score, pctText, shortUrl } from './ui';

function PromptPicker({ rows, value, onChange, id }: { rows: PromptRow[]; value: string; onChange: (v: string) => void; id: string }) {
  return (
    <div className="flex flex-wrap gap-2">
      <label className="sr-only" htmlFor={id}>Prompt</label>
      <input id={id} list={`${id}-list`} className={`${input} min-w-[320px] flex-1`} placeholder="Pick a tracked prompt or type one"
        value={value} onChange={(e) => onChange(e.target.value)} />
      <datalist id={`${id}-list`}>{rows.map((r) => <option key={r.prompt_id ?? r.prompt_text} value={r.prompt_text} />)}</datalist>
    </div>
  );
}
const promptBody = (rows: PromptRow[], text: string, url: string) => {
  const hit = rows.find((r) => r.prompt_text.toLowerCase() === text.trim().toLowerCase() && r.prompt_id);
  return { ...(hit ? { prompt_id: hit.prompt_id } : { prompt_text: text.trim() }), url: url.trim() || undefined };
};

// ------------------------------------------------------------------------------ Citation Readiness Dashboard
export function CitationView({ pid, domain, focus, goTo }: RViewProps) {
  const q = useCitation(pid);
  const [openCited, setOpenCited] = useState<string | null>(null);
  const [text, setText] = useState('');
  const [url, setUrl] = useState('');
  const assess = useRMutation<Record<string, unknown>, Assessment>(pid, 'post', () => '/citation/assess');
  if (!q.data) return <Loading q={q} />;
  const d = q.data;
  return (
    <div className="space-y-4">
      <Concepts concepts={d.concepts} />
      <Card title="Assess a page for a prompt">
        <PromptPicker rows={d.prompts} value={text} onChange={setText} id="rd-assess-prompt" />
        <div className="mt-2 flex flex-wrap gap-2">
          <label className="sr-only" htmlFor="rd-assess-url">Page</label>
          <input id="rd-assess-url" className={`${input} min-w-[280px] flex-1`} placeholder={`Page on ${domain} (empty: your best-matching graded page)`}
            value={url} onChange={(e) => setUrl(e.target.value)} />
          <button type="button" className={primary} disabled={text.trim().length < 4 || assess.isPending}
            onClick={() => assess.mutate(promptBody(d.prompts, text, url), { onSuccess: (a) => goTo('citation', a.assessment_id) })}>
            {assess.isPending ? 'Assessing…' : 'Assess'}
          </button>
        </div>
        <Note>Compares the page with the pages engines actually cited for this prompt in your recorded runs, when there are any.</Note>
        <MutationError error={assess.error} />
      </Card>
      {focus && <AssessmentDetail pid={pid} id={focus} goTo={goTo} />}
      <Card title="Tracked prompts">
        {d.prompts.length === 0 ? <Empty>No tracked prompts. Add prompts in Prompt Lab or AI Visibility, then assess them here.</Empty> : (
          <div className="overflow-x-auto">
            <table className="w-full text-[12px]">
              <thead><tr><Th>Prompt</Th><Th>Readiness (best page)</Th><Th>Actual citations (90 days)</Th><Th>Citation likelihood</Th><Th /></tr></thead>
              <tbody>
                {d.prompts.map((r) => (
                  <Fragment key={r.prompt_id ?? r.prompt_text}>
                  <tr className="border-t border-line-subtle">
                    <Td>{r.prompt_text}{!r.tracked && <span className="ml-1 text-ink-muted">(not tracked)</span>}</Td>
                    <Td>{r.readiness ? <><Score value={r.readiness.score} kind="citation" /><div className="text-[11px] text-ink-muted">{shortUrl(r.readiness.url)}</div></> : '—'}</Td>
                    <Td>{r.actual.runs ? `${r.actual.runs_citing_you} of ${r.actual.runs} answers` : 'No observed answers'}</Td>
                    <Td>{r.likelihood?.by_engine ? Object.entries(r.likelihood.by_engine).filter(([, v]) => v.available)
                      .map(([e, v]) => `${e} ${pctText(v.likelihood)}`).join(' · ') || '—' : <span className="text-ink-muted">No validated model</span>}</Td>
                    <Td className="whitespace-nowrap">
                      {r.readiness && <button type="button" className={link} onClick={() => goTo('citation', r.readiness!.assessment_id)}>Details</button>}{' '}
                      <button type="button" className={btn} disabled={assess.isPending}
                        onClick={() => assess.mutate(r.prompt_id ? { prompt_id: r.prompt_id } : { prompt_text: r.prompt_text }, { onSuccess: (a) => goTo('citation', a.assessment_id) })}>
                        {r.readiness ? 'Re-assess' : 'Assess'}</button>{' '}
                      <button type="button" className={btn} onClick={() => goTo('compare', null, r.prompt_text)}>Compare</button>{' '}
                      <button type="button" className={link} aria-expanded={openCited === (r.prompt_id ?? r.prompt_text)} onClick={() => setOpenCited(openCited === (r.prompt_id ?? r.prompt_text) ? null : (r.prompt_id ?? r.prompt_text))}>Cited pages</button>
                    </Td>
                  </tr>
                  {openCited === (r.prompt_id ?? r.prompt_text) ? (
                    <tr><td colSpan={5} className="bg-elevated/40 px-3 py-2"><CitedPages pid={pid} promptId={r.prompt_id} promptText={r.prompt_text} /></td></tr>
                  ) : null}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      <ModelPanel pid={pid} />
    </div>
  );
}

function AssessmentDetail({ pid, id, goTo }: { pid: string; id: string; goTo: RViewProps['goTo'] }) {
  const q = useAssessment(pid, id);
  if (!q.data?.result) return <Loading q={q} />;
  const a = q.data;
  return <CitationBreakdown r={a.result!} title={`“${a.prompt_text}” on ${shortUrl(a.url)}`} onGrade={() => goTo('breakdown', a.grade_id)} at={a.created_at} />;
}

export function CitationBreakdown({ r, title, onGrade, at }: { r: CitationResult; title: string; onGrade?: () => void; at?: string }) {
  return (
    <Card title={title} actions={<div className="flex items-center gap-2"><Score value={r.score} band={r.band} kind="citation" />
      {onGrade && <button type="button" className={btn} onClick={onGrade}>Page readiness</button>}</div>}>
      <Note>{r.note}{at ? ` · ${fmt(at)}` : ''}</Note>
      {r.observed && (
        <p className="mt-1 text-[12px] text-ink-secondary">
          Actual: this page was cited in {r.observed.this_page_cited} of {r.observed.runs} recorded answer(s) to this prompt
          {r.compared_with.length ? `; compared with ${r.compared_with.length} cited page(s)` : '; no cited competitor pages to compare with'}.
        </p>
      )}
      {r.prediction && (
        <p className="mt-1 text-[12px] text-ink-secondary">
          Citation likelihood: {r.prediction.available && r.prediction.by_engine
            ? Object.entries(r.prediction.by_engine).map(([e, p]) => p.available ? `${e} ${pctText(p.likelihood)} (test-period observed ${pctText(p.calibration_bin?.observed_rate)})` : `${e}: ${p.reason}`).join(' · ')
            : r.prediction.reason}
        </p>
      )}
      <table className="mt-3 w-full text-[12px]">
        <thead><tr><Th>Factor</Th><Th className="w-48">Score</Th><Th>Why</Th></tr></thead>
        <tbody>
          {r.factors.map((f) => (
            <tr key={f.key} className="border-t border-line-subtle">
              <Td className="font-medium">{f.label}<div className="text-[11px] font-normal text-ink-muted">weight {f.weight}{f.basis === 'prompt_only' ? ' · from the prompt only' : f.basis === 'cited_pages' ? ' · vs cited pages' : ''}</div></Td>
              <Td><Bar value={f.score} label={f.label} /></Td>
              <Td className="text-ink-secondary">{f.detail}</Td>
            </tr>
          ))}
        </tbody>
      </table>
      {r.best_passages[0] && (
        <div className="mt-3 text-[12px]">
          <div className="font-medium">Best-matching passage</div>
          <div className="text-[11px] text-ink-muted">Under “{r.best_passages[0].heading}” · covers {Math.round(r.best_passages[0].term_coverage * 100)}% of the prompt’s terms</div>
          <blockquote className="mt-1 border-l-2 border-line-subtle pl-2">{r.best_passages[0].text}</blockquote>
        </div>
      )}
      {(r.competitor_fetch_failures ?? []).length > 0 && (
        <Note>Could not read: {r.competitor_fetch_failures!.map((f) => `${shortUrl(f.url)} (${f.error})`).join('; ')}</Note>
      )}
    </Card>
  );
}

// ------------------------------------------------------------------------------ predictive model panel
function ModelPanel({ pid }: { pid: string }) {
  const q = useModel(pid);
  const train = useRMutation<void, unknown>(pid, 'post', () => '/model/train', () => ({}));
  if (!q.data) return <Loading q={q} />;
  const m = q.data;
  const s = m.dataset.sufficiency;
  const cur = m.current;
  return (
    <Card title="Citation likelihood model" actions={<button type="button" className={btn} disabled={train.isPending} onClick={() => train.mutate()}>{train.isPending ? 'Training…' : 'Train now'}</button>}>
      <p className="text-[12px] text-ink-secondary">
        {cur ? <><strong>{cur.status === 'validated' ? 'Validated and in use.' : cur.status === 'not_reliable' ? 'Trained but not in use.' : 'Not trained: not enough data.'}</strong> {cur.reason}</>
          : 'No model trained yet. Likelihoods appear only after a model passes validation on newer observations than it was trained on.'}
      </p>
      <div className="mt-3 grid gap-4 lg:grid-cols-2">
        <div>
          <h3 className="mb-1 text-[12px] font-semibold">Data available</h3>
          <table className="w-full text-[12px]">
            <thead><tr><Th>Requirement</Th><Th>Have</Th><Th>Need</Th></tr></thead>
            <tbody>
              {Object.entries(m.requirements).map(([k, need]) => {
                const have = s.have[k] ?? 0;
                return (
                  <tr key={k} className="border-t border-line-subtle">
                    <Td>{k.replace(/_/g, ' ')}</Td><Td className="tabular-nums">{have}</Td>
                    <Td className="tabular-nums">{need} {have >= need ? <span className="text-status-ok">✓ met</span> : <span className="text-ink-muted">short</span>}</Td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <Note>Rows are (page, observed answer) pairs for assessed prompts: your page and the cited competitor pages, measured within 45 days of the answer.</Note>
        </div>
        <div>
          <h3 className="mb-1 text-[12px] font-semibold">Observation coverage</h3>
          {(['engine', 'market', 'topic'] as const).map((k) => (
            <p key={k} className="text-[12px]"><span className="text-ink-muted">{k}: </span>
              {m.dataset.coverage[k].length ? m.dataset.coverage[k].map((c) => `${c.value} ${c.rows} (${c.cited} cited)`).join(' · ') : '—'}</p>
          ))}
          <p className="text-[12px]"><span className="text-ink-muted">period: </span>{fmt(m.dataset.coverage.from)} – {fmt(m.dataset.coverage.to)}</p>
        </div>
      </div>
      {cur?.metrics && (
        <div className="mt-3 grid gap-3 sm:grid-cols-4">
          <Tile label="Ranking (AUC)" value={cur.metrics.auc ?? '—'} sub={`needs ≥ ${m.acceptance.auc}`} />
          <Tile label="Brier skill vs base rate" value={pctText(cur.metrics.brier_skill)} sub={`needs ≥ ${pctText(m.acceptance.brier_skill)}`} />
          <Tile label="Calibration error" value={cur.metrics.ece} sub={`needs ≤ ${m.acceptance.ece}`} />
          <Tile label="Test rows" value={cur.metrics.test_rows} sub={`newest observations from ${fmt(cur.metrics.split.test_from)}`} />
        </div>
      )}
      {cur?.reliability && cur.reliability.length > 0 && (
        <table className="mt-3 w-full text-[12px]" aria-label="Calibration on the test period">
          <thead><tr><Th>Predicted range</Th><Th>Rows</Th><Th>Mean predicted</Th><Th>Observed rate</Th></tr></thead>
          <tbody>{cur.reliability.map((b) => (
            <tr key={b.from} className="border-t border-line-subtle"><Td>{pctText(b.from)}–{pctText(b.to)}</Td><Td>{b.count}</Td><Td>{pctText(b.mean_predicted)}</Td><Td>{pctText(b.observed_rate)}</Td></tr>
          ))}</tbody>
        </table>
      )}
      <MutationError error={train.error} />
    </Card>
  );
}

// ------------------------------------------------------------------------------ Competitor Comparison
export function CompareView({ pid, domain, focus, prefill, goTo }: RViewProps) {
  const dash = useCitation(pid);
  const list = useComparisons(pid);
  const [text, setText] = useState(prefill ?? '');
  const [url, setUrl] = useState('');
  const run = useRMutation<Record<string, unknown>, Comparison>(pid, 'post', () => '/compare');
  const id = focus ?? list.data?.[0]?.comparison_id ?? null;
  const rows = dash.data?.prompts ?? [];
  return (
    <div className="space-y-4">
      <Card title="Compare with the pages AI engines cited">
        <PromptPicker rows={rows} value={text} onChange={setText} id="rd-compare-prompt" />
        <div className="mt-2 flex flex-wrap gap-2">
          <label className="sr-only" htmlFor="rd-compare-url">Your page</label>
          <input id="rd-compare-url" className={`${input} min-w-[280px] flex-1`} placeholder={`Your page on ${domain} (empty: best match)`} value={url} onChange={(e) => setUrl(e.target.value)} />
          <button type="button" className={primary} disabled={text.trim().length < 4 || run.isPending}
            onClick={() => run.mutate(promptBody(rows, text, url), { onSuccess: (c) => goTo('compare', c.comparison_id) })}>{run.isPending ? 'Comparing…' : 'Compare'}</button>
        </div>
        <Note>Competitor pages are the ones engines cited for this prompt in your recorded live answers (Prompt Lab and AI Visibility). Up to three are fetched and graded.</Note>
        <MutationError error={run.error} />
        {(list.data ?? []).length > 0 && (
          <label className="mt-2 block text-[12px]">Earlier comparisons{' '}
            <select className={sel} value={id ?? ''} onChange={(e) => goTo('compare', e.target.value)}>
              {list.data!.map((c) => <option key={c.comparison_id} value={c.comparison_id}>{c.prompt_text} · {fmt(c.created_at)}</option>)}
            </select>
          </label>
        )}
      </Card>
      {id && <ComparisonDetail pid={pid} id={id} goTo={goTo} />}
    </div>
  );
}

function ComparisonDetail({ pid, id, goTo }: { pid: string; id: string; goTo: RViewProps['goTo'] }) {
  const q = useComparison(pid, id);
  if (!q.data) return <Loading q={q} />;
  const r = q.data.result;
  if (r.status !== 'compared') {
    return <Card title={`“${r.prompt_text}”`}><p className="text-[12px] text-ink-secondary">{r.reason}</p></Card>;
  }
  const cols = r.columns ?? [];
  const factorKeys = cols[0]?.citation.factors.map((f) => f.key) ?? [];
  const label = (k: string) => cols[0]!.citation.factors.find((f) => f.key === k)?.label ?? k;
  return (
    <div className="space-y-4">
      <Card title={`“${r.prompt_text}”: ${r.observed.runs} recorded answer(s), ${r.observed.own_cited_runs} cited you`}>
        <div className="overflow-x-auto">
          <table className="w-full text-[12px]">
            <thead>
              <tr><Th>Factor</Th>{cols.map((c) => (
                <Th key={c.url} className="min-w-[150px] normal-case">
                  <button type="button" className={link} onClick={() => goTo('breakdown', c.grade_id)}>{c.role === 'you' ? 'Your page' : shortUrl(c.url)}</button>
                  <div className="font-normal text-ink-muted">cited {c.times_cited}×{c.engines?.length ? ` · ${c.engines.join(', ')}` : ''}</div>
                </Th>
              ))}</tr>
            </thead>
            <tbody>
              <tr className="border-t border-line-subtle"><Td className="font-medium">Citation readiness</Td>{cols.map((c) => <Td key={c.url}><Score value={c.citation.score} kind="citation" /></Td>)}</tr>
              <tr className="border-t border-line-subtle"><Td className="font-medium">Page readiness</Td>{cols.map((c) => <Td key={c.url}><Score value={c.profile.readiness} /></Td>)}</tr>
              {factorKeys.map((k) => (
                <tr key={k} className="border-t border-line-subtle"><Td>{label(k)}</Td>
                  {cols.map((c) => <Td key={c.url}><Bar value={c.citation.factors.find((f) => f.key === k)?.score} label={`${label(k)}, ${c.role === 'you' ? 'your page' : shortUrl(c.url)}`} /></Td>)}</tr>
              ))}
              <tr className="border-t border-line-subtle"><Td>Answer structure</Td>{cols.map((c) => <Td key={c.url}>{`${c.profile.answer_structure.question_headings} question headings, ${c.profile.answer_structure.tables} tables, ${c.profile.answer_structure.lists} lists, ${c.profile.answer_structure.words} words`}</Td>)}</tr>
              <tr className="border-t border-line-subtle"><Td>Evidence</Td>{cols.map((c) => <Td key={c.url}>{`${c.profile.evidence.figures ?? 0} figures, ${c.profile.evidence.external_domains ?? 0} sources`}</Td>)}</tr>
              <tr className="border-t border-line-subtle"><Td>Freshness</Td>{cols.map((c) => <Td key={c.url}>{c.profile.freshness.latest_date ? `${c.profile.freshness.latest_date} (${c.profile.freshness.age_days} days)` : 'No date'}</Td>)}</tr>
            </tbody>
          </table>
        </div>
      </Card>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Missing information">
          <p className="text-[12px] font-medium">Entities the cited pages mention and yours does not</p>
          <p className="text-[12px] text-ink-secondary">{r.missing_entities?.length ? r.missing_entities.join(', ') : 'None.'}</p>
          <p className="mt-2 text-[12px] font-medium">Subtopics the cited pages cover and yours does not</p>
          <ul className="list-disc pl-5 text-[12px] text-ink-secondary">{(r.missing_subtopics ?? []).map((t) => <li key={t}>{t}</li>)}{!r.missing_subtopics?.length && <li>None.</li>}</ul>
          {(r.structure_and_evidence_gaps ?? []).length > 0 && (
            <><p className="mt-2 text-[12px] font-medium">Structure, evidence and freshness</p>
              <ul className="list-disc pl-5 text-[12px] text-ink-secondary">{r.structure_and_evidence_gaps!.map((t) => <li key={t}>{t}</li>)}</ul></>
          )}
        </Card>
        <Card title="Biggest gaps and what to do" actions={<button type="button" className={btn} onClick={() => goTo('queue')}>Improvement queue</button>}>
          {(r.factor_gaps ?? []).length === 0 ? <Empty>No factor trails the best cited page by 15 points or more.</Empty> : (
            <ul className="space-y-2 text-[12px]">
              {r.factor_gaps!.map((g) => (
                <li key={g.factor} className="border-t border-line-subtle pt-2">
                  <div className="font-medium">{g.label}: you {Math.round(g.you)}, best cited page {Math.round(g.best_cited)}</div>
                  <div className="text-ink-secondary">{g.fix}</div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
      {r.note && <Note>{r.note}</Note>}
      {(r.failures ?? []).length > 0 && <Note>Could not read: {r.failures!.map((f) => `${shortUrl(f.url)} (${f.error})`).join('; ')}</Note>}
    </div>
  );
}
