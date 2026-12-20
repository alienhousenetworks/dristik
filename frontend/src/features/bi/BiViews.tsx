import { useEffect, useMemo, useRef, useState } from 'react';
import { Copy, Download, MessageSquare, Play, Plus, Send, Trash2 } from 'lucide-react';
import { useMutation } from '@tanstack/react-query';
import { Card, Empty, Td, Th, btn, input, link, primary, sel } from '@/features/brand-vault/ui';
import { LoadingSkeleton } from '@/components/states/DataStates';
import {
  dimensionValues, downloadUrl, drill, emptyPlan, errText, runQuery, runReport, useAsk, useCatalog, useCoverage, useDeleteQuery, useDeleteReport, useDeleteSession,
  useExport, useExports, useHistory, useQueries, useReports, useRevoke, useRunQuery, useSaveQuery, useSaveReport, useSaveSettings, useSession, useSessions,
  useSettings, useShare, useShares, type Answer, type Catalog, type ChartType, type Filter, type Plan, type QueryResult, type Report, type ReportRun, type Row,
  type Widget,
} from './api';
import { CHART_LABELS, ChartView, Pill, PRESET_LABELS, Records, ResultDetails, ResultTable, Rich, Warnings, fmt, when } from './ui';

export interface BiProps {
  pid: string;
  draft: Plan;
  setDraft: (p: Plan) => void;
  widgets: Widget[];
  setWidgets: (w: Widget[]) => void;
  go: (view: string) => void;
}

function Err({ error }: { error: unknown }) {
  if (!error) return null;
  return <p role="alert" className="text-[12px] text-severity-critical">{errText(error)}</p>;
}

function metricLabel(cat: Catalog | undefined, key: string) {
  return cat?.metrics.find((m) => m.key === key)?.label ?? key;
}

// ------------------------------------------------------------------------------ Data Explorer
export function ExplorerView({ pid, setDraft, go }: BiProps) {
  const cat = useCatalog();
  const cov = useCoverage(pid);
  const [q, setQ] = useState('');
  const [group, setGroup] = useState('');
  const status = useMemo(() => Object.fromEntries((cov.data ?? []).map((c) => [c.dataset, c])), [cov.data]);
  if (cat.isLoading) return <LoadingSkeleton rows={6} />;
  if (cat.error) return <Err error={cat.error} />;
  const c = cat.data!;
  const term = q.trim().toLowerCase();
  const metrics = c.metrics.filter((m) => (!group || c.datasets.find((d) => d.key === m.dataset)?.group === group)
    && (!term || `${m.label} ${m.definition} ${m.key}`.toLowerCase().includes(term)));
  const open = (key: string) => { setDraft(emptyPlan(key)); go('builder'); };
  return (
    <div className="space-y-4">
      <Card title="Datasets" actions={<span className="text-[11px] text-ink-muted">Status over the last 28 days</span>}>
        <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
          {c.datasets.map((d) => {
            const s = status[d.key];
            return (
              <div key={d.key} className="rounded-card border border-line-subtle p-3" data-testid={`dataset-${d.key}`}>
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[13px] font-semibold text-ink-primary">{d.label}</span>
                  {s ? <Pill value={s.status} /> : cov.isLoading ? <span className="text-[10px] text-ink-muted">checking…</span> : null}
                </div>
                <div className="text-[11px] text-ink-muted">{d.group} · {d.evidence.toLowerCase()} · fresh within {d.freshness_hours >= 24 ? `${d.freshness_hours / 24} d` : `${d.freshness_hours} h`}
                  {d.sensitive ? ' · restricted by role' : ''}</div>
                <p className="mt-1 text-[12px] text-ink-secondary">{d.description}</p>
                {s?.reason && s.status !== 'MEASURED' && <p className="mt-1 text-[11px] text-status-degraded">{s.reason}</p>}
                {s?.status === 'MEASURED' && <p className="mt-1 text-[11px] text-ink-muted">{s.rows_scanned ?? 0} rows{s.last_data_at ? ` · newest ${String(s.last_data_at).slice(0, 10)}` : ''}</p>}
                <div className="mt-2 flex flex-wrap gap-1">
                  {d.metrics.slice(0, 4).map((m) => (
                    <button key={m} type="button" className={btn} disabled={!d.allowed} onClick={() => open(m)}>{metricLabel(c, m)}</button>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      </Card>
      <Card title={`Metric catalogue (${metrics.length})`} actions={
        <div className="flex gap-2">
          <select aria-label="Group" className={sel} value={group} onChange={(e) => setGroup(e.target.value)}>
            <option value="">All groups</option>{c.groups.map((g) => <option key={g}>{g}</option>)}
          </select>
          <input aria-label="Search metrics" className={input} placeholder="Search metrics…" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>}>
        <div className="overflow-x-auto">
          <table className="w-full text-[12px]">
            <thead><tr><Th>Metric</Th><Th>Definition</Th><Th>Aggregation</Th><Th>Source</Th><Th>Dimensions</Th><Th>Fresh</Th><Th /></tr></thead>
            <tbody>
              {metrics.map((m) => {
                const ds = c.datasets.find((d) => d.key === m.dataset);
                return (
                  <tr key={m.key} className="border-t border-line-subtle">
                    <Td className="font-medium">{m.label}{m.lower_is_better && <div className="text-[10px] text-ink-muted">lower is better</div>}</Td>
                    <Td className="max-w-md text-ink-secondary">{m.definition}</Td>
                    <Td>{m.aggregation}{m.unit ? ` (${m.unit})` : ''}</Td>
                    <Td className="text-ink-secondary">{ds?.label}<div className="text-[10px] text-ink-muted">{m.source}</div></Td>
                    <Td className="text-[11px] text-ink-muted">{m.dimensions.map((d) => c.dimensions.find((x) => x.key === d)?.label ?? d).join(', ')}</Td>
                    <Td>{m.freshness_hours >= 24 ? `${m.freshness_hours / 24} d` : `${m.freshness_hours} h`}</Td>
                    <Td><button type="button" className={btn} disabled={!ds?.allowed} title={ds?.allowed ? undefined : 'Your role cannot view this dataset'} onClick={() => open(m.key)}>Explore</button></Td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>
      <PolicyCard />
    </div>
  );
}

function PolicyCard() {
  const s = useSettings();
  const save = useSaveSettings();
  if (!s.data) return null;
  const roles = s.data.sensitive_roles;
  const toggle = (r: string) => save.mutate({ sensitive_roles: roles.includes(r) ? roles.filter((x) => x !== r) : [...roles, r] });
  return (
    <Card title="Data access policy">
      <p className="mb-2 text-[12px] text-ink-secondary">Revenue, conversion and GA4 data are visible only to these roles. Owners and system administrators always have access.
        Changing this needs organisation-admin rights.</p>
      <div className="flex flex-wrap gap-3 text-[12px]">
        {s.data.roles.map((r) => (
          <label key={r} className="flex items-center gap-1">
            <input type="checkbox" checked={roles.includes(r)} disabled={r === 'owner' || r === 'system_admin' || save.isPending} onChange={() => toggle(r)} />{r.replace('_', ' ')}
          </label>
        ))}
      </div>
      <label className="mt-2 flex items-center gap-1 text-[12px]">
        <input type="checkbox" checked={s.data.analyst_llm} disabled={save.isPending} onChange={() => save.mutate({ analyst_llm: !s.data!.analyst_llm })} />
        Let the analyst use a language model to interpret questions the rules cannot (it only ever proposes a query plan; it never sees your data or writes SQL)
      </label>
      <Err error={save.error} />
    </Card>
  );
}

// ------------------------------------------------------------------------------ Conversational Analyst
function AnswerCard({ a, pid, onAsk }: { a: Answer; pid: string; onAsk: (q: string) => void }) {
  const [rec, setRec] = useState<{ records: Row[]; note: string | null } | null>(null);
  const d = useMutation({ mutationFn: (r: Row) => drill(pid, a.plan!, r), onSuccess: setRec });
  const res = a.result && a.plan && a.date_range && a.metrics_used && a.coverage ? {
    ...a.result, interpretation: a.interpretation ?? '', date_range: a.date_range, metrics: a.metrics_used, coverage: a.coverage, warnings: a.warnings ?? [],
    explanations: a.explanations ?? [], sources: a.sources ?? [], references: a.references, validation: a.validation, chart: a.chart ?? a.result.chart,
  } : null;
  return (
    <div className="space-y-2 rounded-card border border-line-subtle bg-surface p-3" data-testid="answer">
      <p className="text-[13px] text-ink-primary"><Rich text={a.headline} /></p>
      {a.interpreter === 'llm' && <p className="text-[10px] text-ink-muted">Interpreted with the model, then validated against the approved catalogue.</p>}
      {a.intent === 'event_impact' && a.trend && a.chart && (
        <><ResultTable columns={a.result!.columns} rows={a.result!.rows} />
          <ChartView chart={a.chart} rows={a.trend.rows} columns={a.trend.columns} height={200} />
          <p className="text-[11px] text-ink-muted">Published on {a.trend.marker}.</p></>
      )}
      {res && a.intent !== 'event_impact' && <ResultDetails res={res} onRow={a.plan!.dimensions.length ? (r) => d.mutate(r) : undefined} />}
      {a.intent === 'event_impact' && <Warnings items={a.warnings} />}
      {!res && a.intent !== 'event_impact' && <Warnings items={a.warnings} />}
      {a.steps && <ol className="list-decimal space-y-0.5 pl-4 text-[12px] text-ink-secondary">{a.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>}
      {a.intent === 'explain' && a.explanations && <ul className="list-disc pl-4 text-[12px]">{a.explanations.map((x, i) => <li key={i}>{x}</li>)}</ul>}
      {a.summary && <ul className="list-disc space-y-0.5 pl-4 text-[12px]">{a.summary.map((x, i) => <li key={i}><Rich text={x} /></li>)}</ul>}
      {a.evidence && a.evidence.length > 0 && (
        <div><div className="text-[12px] font-medium text-ink-muted">Evidence for the top result</div><Records records={a.evidence} /></div>
      )}
      {rec && <div><div className="text-[12px] font-medium text-ink-muted">Drill-down</div>{rec.note && <p className="text-[11px] text-ink-muted">{rec.note}</p>}<Records records={rec.records} /></div>}
      <Err error={d.error} />
      {a.suggestions && a.suggestions.length > 0 && (
        <div className="flex flex-wrap gap-1">{a.suggestions.map((s) => <button key={s} type="button" className={btn} onClick={() => onAsk(s)}>{s}</button>)}</div>
      )}
    </div>
  );
}

export function AnalystView({ pid, setDraft, go }: BiProps) {
  const cat = useCatalog();
  const sessions = useSessions(pid);
  const [sid, setSid] = useState<string | null>(null);
  const sess = useSession(pid, sid);
  const ask = useAsk(pid);
  const del = useDeleteSession(pid);
  const [q, setQ] = useState('');
  const [pending, setPending] = useState<string | null>(null);
  const end = useRef<HTMLDivElement>(null);
  const turns = sess.data?.turns ?? [];
  useEffect(() => { end.current?.scrollIntoView?.({ block: 'end' }); }, [turns.length, pending]);
  const send = (question: string) => {
    const text = question.trim();
    if (text.length < 2 || ask.isPending) return;
    setPending(text);
    setQ('');
    ask.mutate({ sid, question: text }, { onSuccess: ({ sid: id }) => setSid(id), onSettled: () => setPending(null) });
  };
  const lastPlan = [...turns].reverse().find((t) => t.answer.plan)?.answer.plan;
  return (
    <div className="grid gap-4 lg:grid-cols-[220px_1fr]">
      <Card title="Conversations" actions={<button type="button" className={btn} onClick={() => setSid(null)}><Plus className="inline h-3 w-3" /> New</button>}>
        {!sessions.data?.length && <Empty>No conversations yet.</Empty>}
        <ul className="space-y-1">
          {sessions.data?.map((s) => (
            <li key={s.session_id} className="flex items-center gap-1">
              <button type="button" className={`flex-1 truncate text-left text-[12px] ${s.session_id === sid ? 'font-semibold text-accent' : 'text-ink-secondary hover:text-ink-primary'}`}
                onClick={() => setSid(s.session_id)} title={s.title}><MessageSquare className="mr-1 inline h-3 w-3" />{s.title}</button>
              <button type="button" aria-label={`Delete ${s.title}`} className="text-ink-muted hover:text-status-failed"
                onClick={() => del.mutate(s.session_id, { onSuccess: () => { if (sid === s.session_id) setSid(null); } })}><Trash2 className="h-3 w-3" /></button>
            </li>
          ))}
        </ul>
      </Card>
      <div className="space-y-3">
        {!sid && !pending && (
          <Card title="Ask about your data">
            <p className="mb-2 text-[12px] text-ink-secondary">Answers come only from this project's measured data, using approved metrics. Each answer shows the numbers, dates,
              coverage, sources and how it was calculated. Follow-up questions keep the context — for example “which prompts caused the increase?”.</p>
            <div className="flex flex-wrap gap-1">{(cat.data?.examples ?? []).map((e) => <button key={e} type="button" className={btn} onClick={() => send(e)}>{e}</button>)}</div>
          </Card>
        )}
        {sess.isLoading && <LoadingSkeleton rows={3} />}
        {turns.map((t) => (
          <div key={t.turn_id} className="space-y-1.5">
            <div className="ml-auto w-fit max-w-[80%] rounded-card bg-accent/10 px-3 py-1.5 text-[13px] text-ink-primary">{t.question}</div>
            <AnswerCard a={t.answer} pid={pid} onAsk={send} />
          </div>
        ))}
        {pending && (
          <div className="space-y-1.5">
            <div className="ml-auto w-fit max-w-[80%] rounded-card bg-accent/10 px-3 py-1.5 text-[13px]">{pending}</div>
            <p className="text-[12px] text-ink-muted" role="status">Working out the query and reading the data…</p>
          </div>
        )}
        <Err error={ask.error} />
        <div ref={end} />
        <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); send(q); }}>
          <input aria-label="Question" className={input} maxLength={1000} placeholder="Ask a question, e.g. Which competitor gained the most AI citations this month?"
            value={q} onChange={(e) => setQ(e.target.value)} />
          <button type="submit" className={primary} disabled={ask.isPending || q.trim().length < 2}><Send className="inline h-3.5 w-3.5" /> Ask</button>
        </form>
        {lastPlan && <button type="button" className={link + ' text-[12px]'} onClick={() => { setDraft(lastPlan); go('builder'); }}>Open the last answer in the Query Builder</button>}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------ Query Builder
function FilterRow({ f, pid, metric, dims, onChange, onRemove }: { f: Filter; pid: string; metric: string; dims: { key: string; label: string }[];
  onChange: (f: Filter) => void; onRemove: () => void }) {
  const [opts, setOpts] = useState<string[]>([]);
  useEffect(() => {
    let live = true;
    if (f.dimension) dimensionValues(pid, f.dimension, metric).then((r) => { if (live) setOpts(r.values); }).catch(() => { if (live) setOpts([]); });
    return () => { live = false; };
  }, [pid, f.dimension, metric]);
  const listId = `vals-${f.dimension}`;
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <select aria-label="Filter dimension" className={sel} value={f.dimension} onChange={(e) => onChange({ ...f, dimension: e.target.value, values: [] })}>
        {dims.map((d) => <option key={d.key} value={d.key}>{d.label}</option>)}
      </select>
      <select aria-label="Filter operator" className={sel} value={f.op} onChange={(e) => onChange({ ...f, op: e.target.value as Filter['op'] })}>
        <option value="in">is any of</option><option value="not_in">is none of</option><option value="contains">contains</option><option value="not_empty">is set</option>
      </select>
      {f.op !== 'not_empty' && (
        <>
          <input aria-label="Filter values" className={`${input} max-w-xs`} list={listId} placeholder="values, comma separated" value={f.values.join(', ')}
            onChange={(e) => onChange({ ...f, values: e.target.value.split(',').map((v) => v.trim()).filter(Boolean) })} />
          <datalist id={listId}>{opts.map((o) => <option key={o} value={o} />)}</datalist>
        </>
      )}
      <button type="button" className={btn} aria-label="Remove filter" onClick={onRemove}><Trash2 className="h-3 w-3" /></button>
    </div>
  );
}

export function BuilderView({ pid, draft, setDraft, widgets, setWidgets, go }: BiProps) {
  const cat = useCatalog();
  const run = useRunQuery(pid);
  const saveQ = useSaveQuery(pid);
  const exp = useExport(pid);
  const [rec, setRec] = useState<{ records: Row[]; note: string | null } | null>(null);
  const drillM = useMutation({ mutationFn: (r: Row) => drill(pid, run.data!.plan, r), onSuccess: setRec });
  const [title, setTitle] = useState('');
  const c = cat.data;
  if (!c) return cat.isLoading ? <LoadingSkeleton rows={5} /> : <Err error={cat.error} />;
  const first = c.metrics.find((m) => m.key === draft.metrics[0]);
  const dataset = first?.dataset ?? c.datasets[0]?.key ?? '';
  const m0 = draft.metrics[0] ?? '';
  const ds = c.datasets.find((d) => d.key === dataset) ?? c.datasets[0]!;
  const picked = draft.metrics.map((k) => c.metrics.find((m) => m.key === k)).filter(Boolean) as Catalog['metrics'];
  const allowedDims = c.dimensions.filter((d) => picked.every((m) => m.dimensions.includes(d.key)));
  const set = (p: Partial<Plan>) => setDraft({ ...draft, ...p });
  const toggleMetric = (k: string) => {
    const next = draft.metrics.includes(k) ? draft.metrics.filter((x) => x !== k) : [...draft.metrics, k].slice(0, 6);
    if (!next.length) return;
    const ms = next.map((x) => c.metrics.find((m) => m.key === x)!);
    set({ metrics: next, dimensions: draft.dimensions.filter((d) => ms.every((m) => m.dimensions.includes(d))),
      filters: draft.filters.filter((f) => ms.every((m) => m.dimensions.includes(f.dimension))), sort: null, having: null });
  };
  const toggleDim = (k: string) => set({ dimensions: draft.dimensions.includes(k) ? draft.dimensions.filter((x) => x !== k) : [...draft.dimensions, k].slice(0, 3), sort: null });
  const filterDims = allowedDims.filter((d) => d.key !== 'date');
  const res = run.data;
  return (
    <div className="space-y-4">
      <Card title="Build a query" actions={<span className="text-[11px] text-ink-muted">Only approved metrics and dimensions; the server validates every plan.</span>}>
        <div className="grid gap-4 lg:grid-cols-2">
          <div className="space-y-3">
            <label className="block text-[12px]">Dataset
              <select aria-label="Dataset" className={`${sel} ml-2`} value={dataset} onChange={(e) => {
                const d = c.datasets.find((x) => x.key === e.target.value)!;
                setDraft({ ...emptyPlan(d.metrics[0]), date_range: draft.date_range });
              }}>
                {c.groups.map((g) => (
                  <optgroup key={g} label={g}>{c.datasets.filter((d) => d.group === g).map((d) => <option key={d.key} value={d.key} disabled={!d.allowed}>{d.label}{d.allowed ? '' : ' (restricted)'}</option>)}</optgroup>
                ))}
              </select>
            </label>
            <p className="text-[11px] text-ink-muted">{ds.description} Source: {ds.source}.</p>
            <fieldset><legend className="text-[12px] font-medium">Metrics</legend>
              <div className="mt-1 flex flex-wrap gap-2 text-[12px]">
                {ds.metrics.map((k) => {
                  const m = c.metrics.find((x) => x.key === k)!;
                  return <label key={k} className="flex items-center gap-1" title={m.definition}><input type="checkbox" checked={draft.metrics.includes(k)} onChange={() => toggleMetric(k)} />{m.label}</label>;
                })}
              </div>
            </fieldset>
            <fieldset><legend className="text-[12px] font-medium">Group by (up to 3)</legend>
              <div className="mt-1 flex flex-wrap gap-2 text-[12px]">
                {allowedDims.map((d) => <label key={d.key} className="flex items-center gap-1"><input type="checkbox" checked={draft.dimensions.includes(d.key)} onChange={() => toggleDim(d.key)} />{d.label}</label>)}
              </div>
            </fieldset>
          </div>
          <div className="space-y-3 text-[12px]">
            <div className="flex flex-wrap items-center gap-2">
              <label>Dates <select aria-label="Date range" className={sel} value={draft.date_range.preset} onChange={(e) => set({ date_range: { preset: e.target.value } })}>
                {c.presets.map((p) => <option key={p} value={p}>{PRESET_LABELS[p] ?? p}</option>)}</select></label>
              {draft.date_range.preset === 'custom' && (
                <>
                  <input aria-label="Start date" type="date" className={sel} value={draft.date_range.start ?? ''} onChange={(e) => set({ date_range: { ...draft.date_range, start: e.target.value } })} />
                  <input aria-label="End date" type="date" className={sel} value={draft.date_range.end ?? ''} onChange={(e) => set({ date_range: { ...draft.date_range, end: e.target.value } })} />
                </>
              )}
              <label>Compare <select aria-label="Compare" className={sel} value={draft.compare ?? ''} onChange={(e) => set({ compare: (e.target.value || null) as Plan['compare'], sort: null, having: null })}>
                <option value="">No comparison</option><option value="previous_period">Previous period</option>
                {!ds.windowed && <option value="previous_year">Same period last year</option>}</select></label>
              {draft.dimensions.includes('date') && (
                <label>Interval <select aria-label="Granularity" className={sel} value={draft.granularity ?? 'day'} onChange={(e) => set({ granularity: e.target.value as Plan['granularity'] })}>
                  <option value="day">Day</option><option value="week">Week</option><option value="month">Month</option></select></label>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <label>Sort <select aria-label="Sort" className={sel} value={draft.sort ? `${draft.sort.by}|${draft.sort.on}|${draft.sort.direction}` : ''}
                onChange={(e) => { const [by, on, direction] = e.target.value.split('|'); set({ sort: by ? { by, on: on as 'value', direction: direction as 'asc' } : null }); }}>
                <option value="">Default</option>
                {draft.metrics.flatMap((m) => [
                  <option key={`${m}v-d`} value={`${m}|value|desc`}>{metricLabel(c, m)} — highest first</option>,
                  <option key={`${m}v-a`} value={`${m}|value|asc`}>{metricLabel(c, m)} — lowest first</option>,
                  ...(draft.compare ? [<option key={`${m}c-d`} value={`${m}|change|desc`}>{metricLabel(c, m)} — biggest increase</option>,
                    <option key={`${m}c-a`} value={`${m}|change|asc`}>{metricLabel(c, m)} — biggest decrease</option>] : []),
                ])}
              </select></label>
              <label>Rows <input aria-label="Row limit" type="number" min={1} max={500} className={`${sel} w-20`} value={draft.limit ?? 50} onChange={(e) => set({ limit: Number(e.target.value) || 50 })} /></label>
              <label>Chart <select aria-label="Chart type" className={sel} value={draft.chart ?? 'auto'} onChange={(e) => set({ chart: e.target.value as ChartType })}>
                {Object.entries(CHART_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
            </div>
            {draft.compare && m0 && (
              <label>Show <select aria-label="Changed rows" className={sel} value={draft.having ? (draft.having.op === '>' ? 'up' : 'down') : ''}
                onChange={(e) => set({ having: e.target.value ? { metric: m0, on: 'change', op: e.target.value === 'up' ? '>' : '<', value: 0 } : null })}>
                <option value="">All rows</option><option value="up">Only rows that increased</option><option value="down">Only rows that decreased</option>
              </select></label>
            )}
            <div className="space-y-1.5">
              <div className="font-medium">Filters</div>
              {draft.filters.map((f, i) => (
                <FilterRow key={i} f={f} pid={pid} metric={m0} dims={filterDims}
                  onChange={(nf) => set({ filters: draft.filters.map((x, j) => (j === i ? nf : x)) })} onRemove={() => set({ filters: draft.filters.filter((_, j) => j !== i) })} />
              ))}
              {filterDims.length > 0 && draft.filters.length < 10 && (
                <button type="button" className={btn} onClick={() => set({ filters: [...draft.filters, { dimension: filterDims.find((d) => d.key === 'competitor')?.key ?? filterDims[0]?.key ?? '', op: 'in', values: [] }] })}>
                  <Plus className="inline h-3 w-3" /> Add filter</button>
              )}
              {allowedDims.some((d) => d.key === 'competitor') && (
                <p className="text-[11px] text-ink-muted">Competitor comparison: group by Competitor, or filter Competitor to “us” and the rivals you want to compare.</p>
              )}
            </div>
          </div>
        </div>
        <div className="mt-3 flex flex-wrap gap-2">
          <button type="button" className={primary} disabled={run.isPending}
            onClick={() => { setRec(null); run.mutate({ plan: { ...draft, filters: draft.filters.filter((f) => f.op === 'not_empty' || f.values.length) } }); }}>
            <Play className="inline h-3.5 w-3.5" /> {run.isPending ? 'Running…' : 'Run query'}</button>
          <button type="button" className={btn} onClick={() => setDraft(emptyPlan(m0))}>Reset</button>
        </div>
        <Err error={run.error} />
      </Card>
      {res && (
        <Card title="Result" actions={
          <div className="flex flex-wrap items-center gap-1.5">
            <input aria-label="Query title" className={`${input} w-48`} placeholder="Title" value={title} onChange={(e) => setTitle(e.target.value)} />
            <button type="button" className={btn} disabled={!title.trim() || saveQ.isPending} onClick={() => saveQ.mutate({ title, plan: res.plan })}>Save query</button>
            <button type="button" className={btn} onClick={() => { setWidgets([...widgets, { title: title || res.interpretation.slice(0, 80), plan: res.plan }]); go('charts'); }}>Add to report</button>
            {(['csv', 'json', 'pdf'] as const).map((f) => (
              <button key={f} type="button" className={btn} disabled={exp.isPending} onClick={() => exp.mutate({ kind: 'query', format: f, plan: res.plan, title: title || 'query' })}>
                <Download className="inline h-3 w-3" /> {f.toUpperCase()}</button>
            ))}
          </div>}>
          {saveQ.isSuccess && <p className="mb-2 text-[12px] text-status-ok" role="status">Saved “{saveQ.data.title}”.</p>}
          {exp.isSuccess && <p className="mb-2 text-[12px] text-status-ok" role="status">Export ready — <a className={link} href={downloadUrl(pid, exp.data.export_id)}>download {exp.data.filename}</a>.</p>}
          <Err error={saveQ.error ?? exp.error} />
          <ResultDetails res={res} onRow={res.plan.dimensions.length ? (r) => drillM.mutate(r) : undefined} />
          {rec && <div className="mt-3"><div className="text-[12px] font-medium text-ink-muted">Drill-down records</div>
            {rec.note && <p className="text-[11px] text-ink-muted">{rec.note}</p>}<Records records={rec.records} /></div>}
          <Err error={drillM.error} />
        </Card>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------ Chart Builder
export function ChartBuilderView({ pid, draft, widgets, setWidgets }: BiProps) {
  const cat = useCatalog();
  const queries = useQueries(pid);
  const save = useSaveReport(pid);
  const [i, setI] = useState(0);
  const [title, setTitle] = useState('');
  const [desc, setDesc] = useState('');
  const w = widgets[i];
  const preview = useMutation({ mutationFn: (p: Plan) => runQuery(pid, p, 'chart') });
  const { mutate } = preview;
  const key = w ? JSON.stringify(w.plan) : '';
  useEffect(() => { if (key) mutate(JSON.parse(key) as Plan); }, [key, mutate]);
  const upd = (p: Partial<Widget>) => setWidgets(widgets.map((x, j) => (j === i ? { ...x, ...p } : x)));
  const add = (wd: Widget) => { setWidgets([...widgets, wd]); setI(widgets.length); };
  const res: QueryResult | undefined = preview.data;
  return (
    <div className="grid gap-4 lg:grid-cols-[260px_1fr]">
      <Card title="Report draft">
        {!widgets.length && <Empty>Add charts from the Query Builder, a saved query, or the current builder query.</Empty>}
        <ol className="space-y-1">
          {widgets.map((x, j) => (
            <li key={j} className="flex items-center gap-1">
              <button type="button" className={`flex-1 truncate text-left text-[12px] ${j === i ? 'font-semibold text-accent' : ''}`} onClick={() => setI(j)}>{j + 1}. {x.title}</button>
              <button type="button" aria-label={`Remove ${x.title}`} className="text-ink-muted hover:text-status-failed" onClick={() => { setWidgets(widgets.filter((_, k) => k !== j)); setI(0); }}><Trash2 className="h-3 w-3" /></button>
            </li>
          ))}
        </ol>
        <div className="mt-3 space-y-1.5">
          <button type="button" className={btn} onClick={() => add({ title: metricLabel(cat.data, draft.metrics[0] ?? ''), plan: draft })}>Add current builder query</button>
          <select aria-label="Add saved query" className={`${sel} w-full`} value="" onChange={(e) => {
            const q = queries.data?.find((x) => x.query_id === e.target.value);
            if (q) add({ title: q.title, plan: q.plan });
          }}>
            <option value="">Add a saved query…</option>{queries.data?.map((q) => <option key={q.query_id} value={q.query_id}>{q.title}</option>)}
          </select>
        </div>
        <div className="mt-4 space-y-1.5 border-t border-line-subtle pt-3">
          <input aria-label="Report title" className={input} placeholder="Report title" value={title} onChange={(e) => setTitle(e.target.value)} />
          <textarea aria-label="Report description" className={input} rows={2} placeholder="Description (optional)" value={desc} onChange={(e) => setDesc(e.target.value)} />
          <button type="button" className={primary} disabled={!title.trim() || !widgets.length || save.isPending}
            onClick={() => save.mutate({ title, description: desc, widgets }, { onSuccess: () => { setWidgets([]); setTitle(''); setDesc(''); } })}>Save report</button>
          {save.isSuccess && <p className="text-[12px] text-status-ok" role="status">Report saved. Open it under Saved Reports.</p>}
          <Err error={save.error} />
        </div>
      </Card>
      <Card title={w ? 'Chart settings' : 'Chart preview'}>
        {!w && <Empty>Select or add a chart.</Empty>}
        {w && (
          <div className="space-y-3">
            <div className="flex flex-wrap gap-2 text-[12px]">
              <input aria-label="Chart title" className={`${input} max-w-sm`} value={w.title} onChange={(e) => upd({ title: e.target.value })} />
              <select aria-label="Visualisation" className={sel} value={w.plan.chart ?? 'auto'} onChange={(e) => upd({ plan: { ...w.plan, chart: e.target.value as ChartType } })}>
                {Object.entries(CHART_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
              <select aria-label="Chart dates" className={sel} value={w.plan.date_range.preset} onChange={(e) => upd({ plan: { ...w.plan, date_range: { preset: e.target.value } } })}>
                {(cat.data?.presets ?? []).filter((p) => p !== 'custom').map((p) => <option key={p} value={p}>{PRESET_LABELS[p] ?? p}</option>)}
                {w.plan.date_range.preset === 'custom' && <option value="custom">Custom range</option>}
              </select>
            </div>
            <textarea aria-label="Chart note" className={input} rows={2} placeholder="Note shown under the chart (optional)" value={w.note ?? ''} onChange={(e) => upd({ note: e.target.value })} />
            {preview.isPending && <LoadingSkeleton rows={3} />}
            <Err error={preview.error} />
            {res && !preview.isPending && (
              <>
                <p className="text-[12px] text-ink-secondary">{res.interpretation}</p>
                <Warnings items={res.warnings} />
                <ChartView chart={res.chart} rows={res.rows} columns={res.columns} totals={res.totals} />
                {(res.chart.type === 'table' || res.chart.x) && <ResultTable columns={res.columns} rows={res.rows} max={20} />}
              </>
            )}
          </div>
        )}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ Saved Reports
export function ReportsView({ pid, setDraft, setWidgets, go }: BiProps) {
  const reports = useReports(pid);
  const queries = useQueries(pid);
  const delR = useDeleteReport(pid);
  const delQ = useDeleteQuery(pid);
  const [open, setOpen] = useState<string | null>(null);
  const run = useMutation({ mutationFn: (id: string) => runReport(pid, id) });
  const r: ReportRun | undefined = run.data;
  return (
    <div className="space-y-4">
      <Card title="Saved reports">
        {reports.isLoading && <LoadingSkeleton rows={3} />}
        {!reports.isLoading && !reports.data?.length && <Empty>No reports yet. Build charts in the Chart Builder and save them as a report.</Empty>}
        {!!reports.data?.length && (
          <table className="w-full text-[12px]">
            <thead><tr><Th>Report</Th><Th>Charts</Th><Th>Updated</Th><Th /></tr></thead>
            <tbody>{reports.data.map((x: Report) => (
              <tr key={x.report_id} className="border-t border-line-subtle">
                <Td className="font-medium">{x.title}<div className="text-[11px] font-normal text-ink-muted">{x.description}</div></Td>
                <Td>{x.widgets.length}</Td><Td>{when(x.updated_at)}</Td>
                <Td className="whitespace-nowrap space-x-1">
                  <button type="button" className={btn} onClick={() => { setOpen(x.report_id); run.mutate(x.report_id); }}>Open</button>
                  <button type="button" className={btn} onClick={() => { setWidgets(x.widgets); go('charts'); }}>Edit copy</button>
                  <button type="button" className={btn} onClick={() => go('sharing')}>Share</button>
                  <button type="button" className={btn} onClick={() => { if (window.confirm(`Delete “${x.title}” and its share links?`)) delR.mutate(x.report_id); }}>Delete</button>
                </Td>
              </tr>))}
            </tbody>
          </table>
        )}
      </Card>
      {open && (
        <Card title={r?.title ?? 'Report'} actions={<button type="button" className={btn} onClick={() => setOpen(null)}>Close</button>}>
          {run.isPending && <LoadingSkeleton rows={4} />}
          <Err error={run.error} />
          {r && (
            <div className="space-y-5">
              {r.summary.length > 0 && <div><div className="text-[12px] font-medium text-ink-muted">Summary</div>
                <ul className="list-disc space-y-0.5 pl-4 text-[12px]">{r.summary.map((s, i) => <li key={i}><Rich text={s} /></li>)}</ul></div>}
              {r.widgets.map((w, i) => (
                <div key={i} className="space-y-1">
                  <h3 className="text-[13px] font-semibold">{w.title}</h3>
                  {w.note && <p className="text-[12px] text-ink-secondary">{w.note}</p>}
                  {w.error && <p className="text-[12px] text-status-failed">{w.error}</p>}
                  {w.result && <ResultDetails res={w.result} />}
                </div>
              ))}
            </div>
          )}
        </Card>
      )}
      <Card title="Saved queries">
        {!queries.data?.length && <Empty>No saved queries. Save one from the Query Builder or ask the analyst to “save this”.</Empty>}
        {!!queries.data?.length && (
          <table className="w-full text-[12px]">
            <thead><tr><Th>Query</Th><Th>Question</Th><Th>Saved by</Th><Th /></tr></thead>
            <tbody>{queries.data.map((q) => (
              <tr key={q.query_id} className="border-t border-line-subtle">
                <Td className="font-medium">{q.title}</Td><Td className="text-ink-secondary">{q.question ?? '—'}</Td><Td>{q.created_by}</Td>
                <Td className="whitespace-nowrap space-x-1">
                  <button type="button" className={btn} onClick={() => { setDraft(q.plan); go('builder'); }}>Open in builder</button>
                  <button type="button" className={btn} onClick={() => delQ.mutate(q.query_id)}>Delete</button>
                </Td>
              </tr>))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ Report Sharing
export function SharingView({ pid }: BiProps) {
  const reports = useReports(pid);
  const shares = useShares(pid);
  const share = useShare(pid);
  const revoke = useRevoke(pid);
  const [rid, setRid] = useState('');
  const [days, setDays] = useState(14);
  const [copied, setCopied] = useState<string | null>(null);
  const url = (t: string) => `${window.location.origin}/r/bi/${t}`;
  const embedSnippet = (t: string) =>
    `<iframe src="${url(t)}?embed=1" width="100%" height="680" style="border:0;border-radius:8px;" loading="lazy" referrerpolicy="no-referrer"></iframe>`;
  const copy = async (text: string, id: string) => { try { await navigator.clipboard.writeText(text); setCopied(id); } catch { setCopied(null); } };
  return (
    <div className="space-y-4">
      <Card title="Create a read-only link">
        <p className="mb-2 text-[12px] text-ink-secondary">A link shares a snapshot of the report as it is now: viewers see the frozen numbers, not live data, and nothing that identifies your
          workspace. Links expire and can be revoked at any time.</p>
        <div className="flex flex-wrap items-center gap-2 text-[12px]">
          <select aria-label="Report to share" className={sel} value={rid} onChange={(e) => setRid(e.target.value)}>
            <option value="">Choose a report…</option>{reports.data?.map((r) => <option key={r.report_id} value={r.report_id}>{r.title}</option>)}
          </select>
          <label>Expires after <input aria-label="Expiry days" type="number" min={1} max={90} className={`${sel} w-16`} value={days} onChange={(e) => setDays(Number(e.target.value))} /> days</label>
          <button type="button" className={primary} disabled={!rid || share.isPending} onClick={() => share.mutate({ id: rid, days })}>{share.isPending ? 'Creating…' : 'Create link'}</button>
        </div>
        {share.data?.token && (
          <div className="mt-2 space-y-1 text-[12px]" role="status">
            <p>
              Link created: <code className="break-all">{url(share.data.token)}</code>{' '}
              <button type="button" className={btn} onClick={() => copy(url(share.data!.token!), 'new')}><Copy className="inline h-3 w-3" /> {copied === 'new' ? 'Copied' : 'Copy link'}</button>{' '}
              <button type="button" className={btn} onClick={() => copy(embedSnippet(share.data!.token!), 'new-embed')}><Copy className="inline h-3 w-3" /> {copied === 'new-embed' ? 'Copied embed' : 'Copy <iframe>'}</button>
            </p>
          </div>
        )}
        <Err error={share.error} />
      </Card>
      <Card title="Share links">
        {!shares.data?.length && <Empty>No links yet.</Empty>}
        {!!shares.data?.length && (
          <table className="w-full text-[12px]">
            <thead><tr><Th>Report</Th><Th>Status</Th><Th>Views</Th><Th>Expires</Th><Th>Created</Th><Th /></tr></thead>
            <tbody>{shares.data.map((s) => (
              <tr key={s.share_id} className="border-t border-line-subtle">
                <Td className="font-medium">{s.title}</Td>
                <Td><Pill value={s.active ? 'active' : 'inactive'} text={s.revoked_at ? 'revoked' : s.active ? 'active' : 'expired'} /></Td>
                <Td>{s.views}{s.last_viewed_at ? <div className="text-[10px] text-ink-muted">last {when(s.last_viewed_at)}</div> : null}</Td>
                <Td>{when(s.expires_at)}</Td><Td>{s.created_by}<div className="text-[10px] text-ink-muted">{when(s.created_at)}</div></Td>
                <Td className="whitespace-nowrap space-x-1">
                  {s.active && s.token && <button type="button" className={btn} onClick={() => copy(url(s.token!), s.share_id)}>{copied === s.share_id ? 'Copied' : 'Copy link'}</button>}
                  {s.active && s.token && <button type="button" className={btn} onClick={() => copy(embedSnippet(s.token!), `embed-${s.share_id}`)}>{copied === `embed-${s.share_id}` ? 'Copied embed' : 'Embed <iframe>'}</button>}
                  {s.active && <button type="button" className={btn} onClick={() => revoke.mutate(s.share_id)}>Revoke</button>}
                </Td>
              </tr>))}
            </tbody>
          </table>
        )}
        <Err error={revoke.error} />
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ Export Center
export function ExportsView({ pid }: BiProps) {
  const exportsQ = useExports(pid);
  const reports = useReports(pid);
  const queries = useQueries(pid);
  const exp = useExport(pid);
  const [src, setSrc] = useState('');
  const [format, setFormat] = useState<'csv' | 'json' | 'pdf'>('csv');
  const start = () => {
    const [kind, id] = src.split(':');
    if (kind === 'report') exp.mutate({ kind: 'report', format, report_id: id });
    else { const q = queries.data?.find((x) => x.query_id === id); if (q) exp.mutate({ kind: 'query', format, plan: q.plan, title: q.title }); }
  };
  return (
    <div className="space-y-4">
      <Card title="New export">
        <div className="flex flex-wrap items-center gap-2 text-[12px]">
          <select aria-label="What to export" className={sel} value={src} onChange={(e) => setSrc(e.target.value)}>
            <option value="">Choose a report or saved query…</option>
            <optgroup label="Reports">{reports.data?.map((r) => <option key={r.report_id} value={`report:${r.report_id}`}>{r.title}</option>)}</optgroup>
            <optgroup label="Saved queries">{queries.data?.map((q) => <option key={q.query_id} value={`query:${q.query_id}`}>{q.title}</option>)}</optgroup>
          </select>
          <select aria-label="Format" className={sel} value={format} onChange={(e) => setFormat(e.target.value as 'csv')}>
            <option value="csv">CSV (spreadsheet)</option><option value="json">JSON (data)</option><option value="pdf">PDF (document)</option>
          </select>
          <button type="button" className={primary} disabled={!src || exp.isPending} onClick={start}>{exp.isPending ? 'Exporting…' : 'Export'}</button>
        </div>
        <p className="mt-1 text-[11px] text-ink-muted">Exports run the query now with your permissions, include the calculation notes, warnings and sources, and are kept for 7 days.</p>
        <Err error={exp.error} />
      </Card>
      <Card title="Exports">
        {!exportsQ.data?.length && <Empty>No exports in the last 7 days.</Empty>}
        {!!exportsQ.data?.length && (
          <table className="w-full text-[12px]">
            <thead><tr><Th>Export</Th><Th>Format</Th><Th>Status</Th><Th>Rows</Th><Th>Size</Th><Th>Created</Th><Th>Expires</Th><Th /></tr></thead>
            <tbody>{exportsQ.data.map((x) => (
              <tr key={x.export_id} className="border-t border-line-subtle">
                <Td className="font-medium">{x.title}<div className="text-[10px] text-ink-muted">{x.kind}</div></Td><Td>{x.format.toUpperCase()}</Td>
                <Td><Pill value={x.status} />{x.error && <div className="text-[10px] text-status-failed">{x.error}</div>}</Td>
                <Td>{x.rows ?? '—'}</Td><Td>{x.size_bytes ? `${Math.max(1, Math.round(x.size_bytes / 1024))} KB` : '—'}</Td>
                <Td>{x.created_by}<div className="text-[10px] text-ink-muted">{when(x.created_at)}</div></Td><Td>{when(x.expires_at)}</Td>
                <Td>{x.status === 'ready' && <a className={link} href={downloadUrl(pid, x.export_id)}><Download className="inline h-3 w-3" /> Download</a>}</Td>
              </tr>))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ Query History
export function HistoryView({ pid, setDraft, go }: BiProps) {
  const [mine, setMine] = useState(false);
  const h = useHistory(pid, mine);
  const cat = useCatalog();
  return (
    <Card title="Query history" actions={<label className="flex items-center gap-1 text-[12px]"><input type="checkbox" checked={mine} onChange={(e) => setMine(e.target.checked)} />Only mine</label>}>
      {h.isLoading && <LoadingSkeleton rows={4} />}
      {!h.isLoading && !h.data?.length && <Empty>No queries yet.</Empty>}
      {!!h.data?.length && (
        <table className="w-full text-[12px]">
          <thead><tr><Th>When</Th><Th>Who</Th><Th>From</Th><Th>Question or query</Th><Th>Status</Th><Th>Rows</Th><Th>Time</Th><Th /></tr></thead>
          <tbody>{h.data.map((x) => (
            <tr key={x.log_id} className="border-t border-line-subtle">
              <Td className="whitespace-nowrap">{when(x.created_at)}</Td><Td>{x.user_id}</Td><Td>{x.source}</Td>
              <Td className="max-w-md">{x.question ?? (x.plan ? `${x.plan.metrics.map((m) => metricLabel(cat.data, m)).join(', ')}${x.plan.dimensions.length ? ` by ${x.plan.dimensions.join(', ')}` : ''}` : '—')}
                {x.error && <div className="text-[10px] text-status-failed">{x.error}</div>}</Td>
              <Td><Pill value={x.status} /></Td><Td>{x.rows ?? '—'}</Td><Td>{x.duration_ms !== null ? `${fmt(x.duration_ms)} ms` : '—'}</Td>
              <Td>{x.plan && <button type="button" className={btn} onClick={() => { setDraft(x.plan!); go('builder'); }}>Re-run</button>}</Td>
            </tr>))}
          </tbody>
        </table>
      )}
    </Card>
  );
}

