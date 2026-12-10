import { useMemo, useState } from 'react';
import { Pause, Play, Plus, Sparkles, Trash2, Upload, X } from 'lucide-react';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { relativeTime } from '@/components/measurement/types';
import { cn } from '@/lib/cn';
import type { ViewProps } from '../AiVisibilityPage';
import {
  useAivMutation, usePromptDetail, usePromptPerformance, usePrompts, useRunNow, useSuggestions,
  type Location, type Prompt, type PromptsPayload,
} from '../api';
import { Card, Delta, Flag, MeanText, ObsStatus, PercentLines, RateText, locationLabel, trendSeries } from '../components';

const input = 'rounded-control border border-line-subtle bg-surface px-2 py-1 text-[12px]';
const btn = 'inline-flex items-center gap-1 rounded-control border border-line-subtle bg-surface px-2.5 py-1 text-[12px] hover:bg-elevated disabled:opacity-50';
const primary = 'inline-flex items-center gap-1 rounded-control bg-accent px-3 py-1.5 text-[12px] font-medium text-white hover:bg-accent-hover disabled:opacity-50';

function errText(e: unknown): string | null {
  return e ? (e as { detail?: string }).detail || String(e) : null;
}

interface Draft {
  prompt_text: string;
  category: string;
  priority: string;
  tags: string;
  campaign: string;
  tracking_frequency: string;
  engines: string[];
  locations: Location[];
  variants: { language: string; text: string }[];
}

function toDraft(p?: Prompt): Draft {
  return {
    prompt_text: p?.prompt_text ?? '', category: p?.category ?? 'commercial_investigation', priority: p?.priority ?? 'medium',
    tags: (p?.tags ?? []).join(', '), campaign: p?.campaign ?? '', tracking_frequency: p?.tracking_frequency ?? 'weekly',
    engines: p?.engines ?? [], locations: (p?.locations ?? []).map((l) => ({ ...l, region: l.region ?? '' })),
    variants: Object.entries(p?.variants ?? {}).map(([language, text]) => ({ language, text })),
  };
}

function fromDraft(d: Draft) {
  return {
    ...d, tags: d.tags.split(',').map((t) => t.trim()).filter(Boolean),
    locations: d.locations.filter((l) => l.country.trim().length === 2).map((l) => ({ ...l, country: l.country.toUpperCase() })),
    variants: Object.fromEntries(d.variants.filter((v) => v.language.trim() && v.text.trim()).map((v) => [v.language.trim().toLowerCase(), v.text.trim()])),
  };
}

function PromptForm({ meta, initial, onSubmit, onCancel, busy, error, submitLabel }: {
  meta: PromptsPayload; initial?: Prompt; onSubmit: (body: ReturnType<typeof fromDraft>) => void; onCancel: () => void;
  busy: boolean; error: string | null; submitLabel: string;
}) {
  const [d, setD] = useState<Draft>(toDraft(initial));
  const set = (patch: Partial<Draft>) => setD((x) => ({ ...x, ...patch }));
  const supported = meta.engines.filter((e) => e.supported);
  return (
    <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); onSubmit(fromDraft(d)); }}>
      <label className="block text-[12px] font-medium">Prompt
        <textarea required minLength={4} maxLength={500} rows={2} value={d.prompt_text} onChange={(e) => set({ prompt_text: e.target.value })} className={cn(input, 'mt-1 block w-full')} />
      </label>
      {initial && d.prompt_text.trim() !== initial.prompt_text && (
        <p className="text-[11px] text-status-degraded">Changing the wording creates version {initial.version + 1}. Older observations stay linked to version {initial.version} and are not compared with the new wording.</p>
      )}
      <div className="grid gap-3 md:grid-cols-4">
        <label className="text-[12px] font-medium">Category
          <select value={d.category} onChange={(e) => set({ category: e.target.value })} className={cn(input, 'mt-1 block w-full')}>
            {Object.entries(meta.categories).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
          </select>
        </label>
        <label className="text-[12px] font-medium">Priority
          <select value={d.priority} onChange={(e) => set({ priority: e.target.value })} className={cn(input, 'mt-1 block w-full')}>
            {meta.priorities.map((p) => <option key={p} value={p}>{p}</option>)}
          </select>
        </label>
        <label className="text-[12px] font-medium">Frequency
          <select value={d.tracking_frequency} onChange={(e) => set({ tracking_frequency: e.target.value })} className={cn(input, 'mt-1 block w-full')}>
            {meta.frequencies.map((f) => <option key={f} value={f}>{f}</option>)}
          </select>
        </label>
        <label className="text-[12px] font-medium">Campaign
          <input value={d.campaign} list="aiv-campaigns" onChange={(e) => set({ campaign: e.target.value })} className={cn(input, 'mt-1 block w-full')} />
          <datalist id="aiv-campaigns">{meta.campaigns.map((c) => <option key={c} value={c} />)}</datalist>
        </label>
      </div>
      <label className="block text-[12px] font-medium">Tags (comma separated)
        <input value={d.tags} onChange={(e) => set({ tags: e.target.value })} className={cn(input, 'mt-1 block w-full')} />
      </label>
      <fieldset>
        <legend className="text-[12px] font-medium">Engines <span className="font-normal text-ink-muted">(none selected = the project's monitored engines)</span></legend>
        <div className="mt-1 flex flex-wrap gap-3">
          {supported.map((e) => (
            <label key={e.key} className="inline-flex items-center gap-1 text-[12px]">
              <input type="checkbox" checked={d.engines.includes(e.key)}
                onChange={(ev) => set({ engines: ev.target.checked ? [...d.engines, e.key] : d.engines.filter((x) => x !== e.key) })} />
              {e.name}
            </label>
          ))}
        </div>
      </fieldset>
      <fieldset>
        <legend className="text-[12px] font-medium">Locations <span className="font-normal text-ink-muted">(none = the project's default market)</span></legend>
        <div className="mt-1 space-y-1">
          {d.locations.map((l, i) => (
            <div key={i} className="flex flex-wrap items-center gap-2">
              <input aria-label="Country code" placeholder="IN" maxLength={2} value={l.country} className={cn(input, 'w-14 uppercase')}
                onChange={(e) => set({ locations: d.locations.map((x, j) => (j === i ? { ...x, country: e.target.value } : x)) })} />
              <input aria-label="Region" placeholder="State / region (optional)" value={l.region ?? ''} className={cn(input, 'w-40')}
                onChange={(e) => set({ locations: d.locations.map((x, j) => (j === i ? { ...x, region: e.target.value } : x)) })} />
              <input aria-label="City" placeholder="City (optional)" value={l.city} className={cn(input, 'w-40')}
                onChange={(e) => set({ locations: d.locations.map((x, j) => (j === i ? { ...x, city: e.target.value } : x)) })} />
              <input aria-label="Language" placeholder="en" maxLength={5} value={l.language} className={cn(input, 'w-14')}
                onChange={(e) => set({ locations: d.locations.map((x, j) => (j === i ? { ...x, language: e.target.value } : x)) })} />
              <button type="button" className={btn} aria-label="Remove location" onClick={() => set({ locations: d.locations.filter((_, j) => j !== i) })}><X className="h-3 w-3" /></button>
            </div>
          ))}
          <button type="button" className={btn} onClick={() => set({ locations: [...d.locations, { country: '', region: '', city: '', language: 'en' }] })}><Plus className="h-3 w-3" /> Add location</button>
        </div>
        <p className="mt-1 text-[11px] text-ink-muted">Use {'{city}'}, {'{region}'}, {'{country}'} or {'{place}'} in the prompt to ask the same question for each location, e.g. “Best digital marketing agency in {'{city}'}”.</p>
      </fieldset>
      <fieldset>
        <legend className="text-[12px] font-medium">Language versions <span className="font-normal text-ink-muted">(asked in locations with that language)</span></legend>
        <div className="mt-1 space-y-1">
          {d.variants.map((v, i) => (
            <div key={i} className="flex flex-wrap items-center gap-2">
              <input aria-label="Variant language" placeholder="bn" maxLength={5} value={v.language} className={cn(input, 'w-14')}
                onChange={(e) => set({ variants: d.variants.map((x, j) => (j === i ? { ...x, language: e.target.value } : x)) })} />
              <input aria-label="Variant prompt" placeholder="The prompt, written in that language" value={v.text} className={cn(input, 'min-w-[280px] flex-1')}
                onChange={(e) => set({ variants: d.variants.map((x, j) => (j === i ? { ...x, text: e.target.value } : x)) })} />
              <button type="button" className={btn} aria-label="Remove language version" onClick={() => set({ variants: d.variants.filter((_, j) => j !== i) })}><X className="h-3 w-3" /></button>
            </div>
          ))}
          <button type="button" className={btn} onClick={() => set({ variants: [...d.variants, { language: '', text: '' }] })}><Plus className="h-3 w-3" /> Add language version</button>
        </div>
      </fieldset>
      {error && <p className="text-[12px] text-status-failed" role="alert">{error}</p>}
      <div className="flex gap-2">
        <button type="submit" disabled={busy} className={primary}>{submitLabel}</button>
        <button type="button" onClick={onCancel} className={btn}>Cancel</button>
      </div>
    </form>
  );
}

function SuggestPanel({ pid, onDone }: { pid: string; onDone: () => void }) {
  const q = useSuggestions(pid, true);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const add = useAivMutation<{ items: { prompt_text: string; category: string; tags: string[] }[] }, { created: Prompt[]; skipped: unknown[] }>(
    pid, 'post', () => '/prompts/import', (b) => ({ items: b.items, defaults: { source: 'suggested' } }));
  if (q.isLoading) return <LoadingSkeleton rows={3} />;
  if (q.error) return <ErrorState error={q.error} />;
  const items = q.data?.suggestions ?? [];
  return (
    <div className="space-y-2">
      {q.data?.missing_profile_fields.length ? (
        <p className="text-[12px] text-status-degraded">Better suggestions need a fuller brand profile: add {q.data.missing_profile_fields.join(' and ')} in project settings.</p>
      ) : null}
      <ul className="max-h-[320px] space-y-1 overflow-auto">
        {items.map((s, i) => (
          <li key={s.prompt_text}>
            <label className="flex items-start gap-2 text-[12px]">
              <input type="checkbox" checked={picked.has(i)} onChange={(e) => setPicked((p) => { const n = new Set(p); if (e.target.checked) n.add(i); else n.delete(i); return n; })} />
              <span>{s.prompt_text} <span className="text-ink-muted">· {s.category.replace(/_/g, ' ')}</span></span>
            </label>
          </li>
        ))}
      </ul>
      {!items.length && <p className="text-[12px] text-ink-muted">Every suggestion is already tracked.</p>}
      <div className="flex gap-2">
        <button type="button" className={primary} disabled={!picked.size || add.isPending}
          onClick={() => add.mutate({ items: items.filter((_, i) => picked.has(i)) }, { onSuccess: onDone })}>Track {picked.size || ''} selected</button>
        <button type="button" className={btn} onClick={() => setPicked(new Set(items.map((_, i) => i)))}>Select all</button>
        <button type="button" className={btn} onClick={onDone}>Close</button>
      </div>
    </div>
  );
}

function ImportPanel({ pid, onDone }: { pid: string; onDone: () => void }) {
  const [text, setText] = useState('');
  const imp = useAivMutation<{ text: string }, { created: Prompt[]; skipped: { row: number; prompt_text: string; reason: string }[] }>(pid, 'post', () => '/prompts/import');
  return (
    <div className="space-y-2">
      <p className="text-[12px] text-ink-secondary">One prompt per line, or CSV with a header: <code>prompt,category,tags,priority,campaign,frequency,country,city,language</code> (tags separated by “;”).</p>
      <textarea rows={8} value={text} onChange={(e) => setText(e.target.value)} className={cn(input, 'block w-full font-mono')} aria-label="Prompts to import" />
      {imp.data && (
        <div className="text-[12px]">
          <p>Imported {imp.data.created.length}; skipped {imp.data.skipped.length}.</p>
          <ul className="text-ink-muted">{imp.data.skipped.slice(0, 10).map((s) => <li key={s.row}>Row {s.row}: {s.reason}</li>)}</ul>
        </div>
      )}
      {imp.error ? <p className="text-[12px] text-status-failed" role="alert">{errText(imp.error)}</p> : null}
      <div className="flex gap-2">
        <button type="button" className={primary} disabled={!text.trim() || imp.isPending} onClick={() => imp.mutate({ text })}>Import</button>
        <button type="button" className={btn} onClick={onDone}>Close</button>
      </div>
    </div>
  );
}

function PromptDetail({ pid, prompt, meta, engineOrder, onClose, openEvidence }: {
  pid: string; prompt: Prompt; meta: PromptsPayload; engineOrder: string[]; onClose: () => void; openEvidence: (id: string) => void;
}) {
  const q = usePromptDetail(pid, prompt.prompt_id);
  const [editing, setEditing] = useState(false);
  const save = useAivMutation<Record<string, unknown>, Prompt>(pid, 'patch', () => `/prompts/${prompt.prompt_id}`);
  return (
    <Card title={<span>Prompt detail <span className="text-[11px] font-normal text-ink-muted">v{prompt.version} · {prompt.prompt_id}</span></span>}
      actions={<div className="flex gap-2"><button type="button" className={btn} onClick={() => setEditing((e) => !e)}>{editing ? 'Stop editing' : 'Edit'}</button><button type="button" className={btn} onClick={onClose} aria-label="Close detail"><X className="h-3 w-3" /></button></div>}>
      {editing ? (
        <PromptForm meta={meta} initial={prompt} busy={save.isPending} error={errText(save.error)} submitLabel="Save changes"
          onCancel={() => setEditing(false)} onSubmit={(b) => save.mutate(b, { onSuccess: () => setEditing(false) })} />
      ) : q.data ? (
        <div className="space-y-4">
          <p className="text-[14px] text-ink-primary">“{q.data.prompt.prompt_text}”</p>
          <div className="grid grid-cols-2 gap-3 text-[12px] md:grid-cols-4">
            <div>Mention rate<div className="text-[18px]"><RateText rate={q.data.summary.brand_mention_rate} /></div></div>
            <div>Share of voice<div className="text-[18px]"><RateText rate={q.data.summary.share_of_voice} compact /></div></div>
            <div>Citation freq.<div className="text-[18px]"><RateText rate={q.data.summary.citation_frequency} compact /></div></div>
            <div>Avg. position<div className="text-[18px]"><MeanText mean={q.data.summary.avg_brand_position} prefix="#" /></div></div>
          </div>
          <div>
            <h3 className="mb-1 text-[12px] font-semibold">Mention rate by engine</h3>
            <PercentLines series={trendSeries(q.data.trend, 'brand_mention_rate', engineOrder)} height={200} />
          </div>
          <div className="grid gap-4 lg:grid-cols-2">
            <div>
              <h3 className="mb-1 text-[12px] font-semibold">Recent observations</h3>
              <ul className="max-h-[260px] space-y-1 overflow-auto text-[12px]">
                {q.data.observations.map((o) => (
                  <li key={o.observation_id} className="flex flex-wrap items-center gap-2">
                    <span className="text-ink-muted">{relativeTime(o.observed_at)}</span><span>{o.engine_key}</span><span className="text-ink-muted">{locationLabel(o.location_key)}</span>
                    <ObsStatus status={o.status} />{o.status === 'SUCCESS' && <Flag value={o.brand_mentioned} yes="Mentioned" no="Not mentioned" />}
                    <span className="text-ink-muted">v{o.prompt_version}</span>
                    <button type="button" className="text-accent hover:underline" onClick={() => openEvidence(o.observation_id)}>Open</button>
                  </li>
                ))}
                {!q.data.observations.length && <li className="text-ink-muted">Not observed yet.</li>}
              </ul>
            </div>
            <div>
              <h3 className="mb-1 text-[12px] font-semibold">Change history</h3>
              <ul className="space-y-1 text-[12px]">
                {q.data.changes.map((c, i) => (
                  <li key={i}><span className="text-ink-muted">{relativeTime(c.changed_at)}</span> · v{c.version} · {c.changed_fields.join(', ')}{c.changed_fields.includes('prompt_text') && <span className="text-ink-muted"> → “{c.prompt_text}”</span>}</li>
                ))}
              </ul>
            </div>
          </div>
        </div>
      ) : <LoadingSkeleton rows={4} />}
    </Card>
  );
}

export function PromptExplorerView({ pid, engineOrder, openEvidence }: ViewProps) {
  const q = usePrompts(pid);
  const [panel, setPanel] = useState<'none' | 'create' | 'suggest' | 'import'>('none');
  const [selected, setSelected] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [category, setCategory] = useState('');
  const create = useAivMutation<Record<string, unknown>, Prompt>(pid, 'post', () => '/prompts');
  const toggle = useAivMutation<{ ids: string[]; enabled: boolean }>(pid, 'post', () => '/prompts/bulk-enable', (b) => ({ prompt_ids: b.ids, enabled: b.enabled }));
  const archive = useAivMutation<string>(pid, 'delete', (id) => `/prompts/${id}`);
  const run = useRunNow(pid);
  const prompts = useMemo(() => (q.data?.prompts ?? []).filter((p) =>
    (!category || p.category === category) && (!search || p.prompt_text.toLowerCase().includes(search.toLowerCase()) || p.tags.some((t) => t.includes(search.toLowerCase())))), [q.data, search, category]);
  if (q.isLoading) return <LoadingSkeleton rows={6} />;
  if (q.error || !q.data) return <ErrorState error={q.error} />;
  const meta = q.data;
  const detail = meta.prompts.find((p) => p.prompt_id === selected);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" className={primary} onClick={() => setPanel('create')}><Plus className="h-3.5 w-3.5" /> New prompt</button>
        <button type="button" className={btn} onClick={() => setPanel('suggest')}><Sparkles className="h-3.5 w-3.5" /> Suggest from brand profile</button>
        <button type="button" className={btn} onClick={() => setPanel('import')}><Upload className="h-3.5 w-3.5" /> Import</button>
        <input aria-label="Search prompts" placeholder="Search prompts or tags" value={search} onChange={(e) => setSearch(e.target.value)} className={cn(input, 'ml-auto w-56')} />
        <select aria-label="Category" value={category} onChange={(e) => setCategory(e.target.value)} className={input}>
          <option value="">All categories</option>
          {Object.entries(meta.categories).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
      </div>
      {panel === 'create' && (
        <Card title="New monitoring prompt">
          <PromptForm meta={meta} busy={create.isPending} error={errText(create.error)} submitLabel="Track prompt"
            onCancel={() => setPanel('none')} onSubmit={(b) => create.mutate(b, { onSuccess: () => setPanel('none') })} />
        </Card>
      )}
      {panel === 'suggest' && <Card title="Suggested prompts"><SuggestPanel pid={pid} onDone={() => setPanel('none')} /></Card>}
      {panel === 'import' && <Card title="Import prompts"><ImportPanel pid={pid} onDone={() => setPanel('none')} /></Card>}
      {detail && <PromptDetail pid={pid} prompt={detail} meta={meta} engineOrder={engineOrder} onClose={() => setSelected(null)} openEvidence={openEvidence} />}
      {run.data && <p className="text-[12px] text-ink-secondary" role="status">{run.data.status === 'QUEUED' ? `Queued ${run.data.planned} observations.` : run.data.detail}</p>}

      <Card title={`Tracked prompts (${meta.prompts.length})`}>
        {prompts.length ? (
          <div className="overflow-x-auto">
            <table className="w-full text-[12px]">
              <thead><tr className="border-b border-line-subtle text-left text-[11px] uppercase tracking-wide text-ink-muted">
                <th className="py-2 pr-3">Prompt</th><th className="py-2 pr-3">Category</th><th className="py-2 pr-3">Priority</th><th className="py-2 pr-3">Schedule</th><th className="py-2 pr-3">Engines · Locations</th><th className="py-2 pr-3">Last run</th><th className="py-2 pr-3" />
              </tr></thead>
              <tbody>
                {prompts.map((p) => (
                  <tr key={p.prompt_id} className={cn('border-b border-line-subtle align-top', !p.enabled && 'opacity-60')}>
                    <td className="max-w-[380px] py-2 pr-3">
                      <button type="button" className="text-left text-ink-primary hover:text-accent" onClick={() => setSelected(p.prompt_id)}>{p.prompt_text}</button>
                      <div className="text-[11px] text-ink-muted">
                        v{p.version}{p.campaign && ` · ${p.campaign}`}{p.tags.map((t) => ` #${t}`).join('')}{p.source !== 'manual' && ` · ${p.source}`}
                      </div>
                    </td>
                    <td className="py-2 pr-3">{meta.categories[p.category] ?? p.category}</td>
                    <td className="py-2 pr-3">{p.priority}</td>
                    <td className="py-2 pr-3">{p.enabled ? p.tracking_frequency : 'paused'}</td>
                    <td className="py-2 pr-3">
                      <div>{p.engines.length ? p.engines.join(', ') : 'project engines'}</div>
                      <div className="text-[11px] text-ink-muted">{p.locations.map((l) => (l.city ? `${l.city}, ${l.country}` : l.region ? `${l.region}, ${l.country}` : l.country)).join(' · ')}</div>
                    </td>
                    <td className="py-2 pr-3">{p.last_run_at ? relativeTime(p.last_run_at) : <span className="text-ink-muted">never</span>}</td>
                    <td className="py-2 pr-3">
                      <div className="flex gap-1">
                        <button type="button" className={btn} title="Run now" aria-label="Run now" disabled={run.isPending} onClick={() => run.mutate({ prompt_ids: [p.prompt_id] })}><Play className="h-3 w-3" /></button>
                        <button type="button" className={btn} title={p.enabled ? 'Pause' : 'Resume'} aria-label={p.enabled ? 'Pause' : 'Resume'} onClick={() => toggle.mutate({ ids: [p.prompt_id], enabled: !p.enabled })}>{p.enabled ? <Pause className="h-3 w-3" /> : <Play className="h-3 w-3" />}</button>
                        <button type="button" className={btn} title="Stop tracking" aria-label="Stop tracking"
                          onClick={() => { if (window.confirm('Stop tracking this prompt? Its history is kept.')) archive.mutate(p.prompt_id); }}><Trash2 className="h-3 w-3" /></button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <p className="text-[12px] text-ink-muted">{meta.prompts.length ? 'No prompt matches the filters.' : 'No prompts yet. Create one, generate suggestions from your brand profile, or import a list.'}</p>}
      </Card>
    </div>
  );
}

export function PromptPerformanceView({ pid, filters, openEvidence }: ViewProps) {
  const q = usePromptPerformance(pid, filters);
  const [sort, setSort] = useState<'mention' | 'momentum' | 'priority'>('mention');
  if (q.isLoading) return <LoadingSkeleton rows={6} />;
  if (q.error || !q.data) return <ErrorState error={q.error} />;
  const engines = Array.from(new Set(q.data.prompts.flatMap((p) => Object.keys(p.engines)))).sort();
  const rows = [...q.data.prompts].sort((a, b) => {
    if (sort === 'momentum') return (a.momentum_pts ?? 0) - (b.momentum_pts ?? 0);
    if (sort === 'priority') return ['high', 'medium', 'low'].indexOf(a.priority) - ['high', 'medium', 'low'].indexOf(b.priority);
    return (b.brand_mention_rate.value ?? -1) - (a.brand_mention_rate.value ?? -1);
  });
  return (
    <Card title="Prompt performance" actions={
      <select aria-label="Sort" value={sort} onChange={(e) => setSort(e.target.value as typeof sort)} className={input}>
        <option value="mention">Highest mention rate</option><option value="momentum">Biggest decline first</option><option value="priority">Priority</option>
      </select>}>
      <div className="overflow-x-auto">
        <table className="w-full text-[12px]">
          <thead><tr className="border-b border-line-subtle text-left text-[11px] uppercase tracking-wide text-ink-muted">
            <th className="py-2 pr-3">Prompt</th><th className="py-2 pr-3">Mention rate</th><th className="py-2 pr-3">Momentum</th><th className="py-2 pr-3">SoV</th><th className="py-2 pr-3">Cited</th><th className="py-2 pr-3">Avg. pos.</th>
            {engines.map((e) => <th key={e} className="py-2 pr-3">{e}</th>)}<th className="py-2 pr-3">Top competitors</th>
          </tr></thead>
          <tbody>
            {rows.map((p) => (
              <tr key={p.prompt_id} className="border-b border-line-subtle align-top">
                <td className="max-w-[320px] py-2 pr-3">{p.prompt_text}<div className="text-[11px] text-ink-muted">{p.category.replace(/_/g, ' ')} · {p.priority}{p.observations.scheduled ? ` · ${p.observations.valid}/${p.observations.scheduled} valid` : ''}</div></td>
                <td className="py-2 pr-3"><RateText rate={p.brand_mention_rate} /></td>
                <td className="py-2 pr-3"><Delta pts={p.momentum_pts} /></td>
                <td className="py-2 pr-3"><RateText rate={p.share_of_voice} compact /></td>
                <td className="py-2 pr-3"><RateText rate={p.citation_frequency} compact /></td>
                <td className="py-2 pr-3"><MeanText mean={p.avg_brand_position} prefix="#" /></td>
                {engines.map((e) => {
                  const c = p.engines[e];
                  return (
                    <td key={e} className="py-2 pr-3">
                      {c ? (
                        <button type="button" className="text-left hover:underline" onClick={() => openEvidence(c.observation_id)} title="Open the latest response">
                          {c.status === 'SUCCESS' ? <Flag value={c.mentioned} yes={c.position ? `#${c.position}` : 'Yes'} no="No" /> : <ObsStatus status={c.status} />}
                        </button>
                      ) : <span className="text-ink-muted">—</span>}
                    </td>
                  );
                })}
                <td className="py-2 pr-3">{p.top_competitors.map((c) => `${c.name} ${c.mention_rate}%`).join(', ') || <span className="text-ink-muted">—</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-2 text-[11px] text-ink-muted">Momentum compares the newer half of each prompt's observations with the older half. Engine cells show the latest observation; click to read the response.</p>
    </Card>
  );
}
