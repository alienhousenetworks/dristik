import { useState } from 'react';
import { CheckCircle2, Eye, MinusCircle, Radio, CircleDashed } from 'lucide-react';
import { relativeTime } from '@/components/measurement/types';
import { cn } from '@/lib/cn';
import { useEngines } from '@/features/ai-visibility/api';
import { Card, Empty, Loading, MutationError, Td, Th, btn, input, link, primary, sel } from '@/features/brand-vault/ui';
import {
  CLASS_LABEL, useConversation, useConversations, useJMutation, useMeta, useSuggestions,
  type Journey, type Persistence, type SourceClass, type TurnDef,
} from './api';
import type { JViewProps } from './JourneysPage';

const CLASS_ICON = { PROVIDER_REPORTED: Radio, OBSERVED: Eye, MODEL_INFERRED: CircleDashed } as const;
/** Source class with icon and words; inferred is also shown in italics. Never colour alone. */
export function ClassBadge({ c }: { c: SourceClass }) {
  const Icon = CLASS_ICON[c];
  return (
    <span className={cn('inline-flex items-center gap-1 whitespace-nowrap rounded-control border border-line-subtle px-1.5 py-0.5 text-[11px]',
      c === 'MODEL_INFERRED' && 'border-dashed italic text-ink-secondary')}>
      <Icon className="h-3 w-3" aria-hidden />{CLASS_LABEL[c]}
    </span>
  );
}
const MODE_TEXT = { CONTEXTUAL: 'Contextual (engine saw earlier turns)', INDEPENDENT: 'Independent turns (no conversation API)' } as const;
const EFFECT_TEXT: Record<string, string> = { kept: 'kept', gained: 'gained', lost: 'lost', still_absent: 'still absent' };
const LINK_TEXT: Record<TurnDef['topic_link'], string> = { shared_topic: 'same topic', implicit: 'relies on earlier turns', new_subject: 'new subject' };

function Mentioned({ v, pos }: { v: boolean | null | undefined; pos?: number | null }) {
  if (v === null || v === undefined) return <span className="text-[11px] text-ink-muted">—</span>;
  return v ? <span className="inline-flex items-center gap-0.5 text-[12px] text-status-ok"><CheckCircle2 className="h-3.5 w-3.5" aria-hidden />{pos ? `#${pos}` : 'yes'}</span>
    : <span className="inline-flex items-center gap-0.5 text-[12px] text-ink-muted"><MinusCircle className="h-3.5 w-3.5" aria-hidden />no</span>;
}
function pct(v: number | null | undefined) { return v === null || v === undefined ? 'n/a' : `${v}%`; }

// ------------------------------------------------------------------------------ explorer
interface DraftTurn { prompt_text: string; parent_index: number | null }

export function ConversationExplorerView({ pid, goTo }: JViewProps) {
  const q = useConversations(pid);
  const sug = useSuggestions(pid);
  const meta = useMeta(pid);
  const eng = useEngines(pid);
  const create = useJMutation<Record<string, unknown>, { conversation_id: string }>(pid, 'post', () => '/conversations');
  const run = useJMutation<string, { status: string; engine_calls?: number }>(pid, 'post', (id) => `/conversations/${id}/run`, () => ({}));
  const del = useJMutation<string>(pid, 'delete', (id) => `/conversations/${id}`);
  const [open, setOpen] = useState(false);
  const [name, setName] = useState('');
  const [turns, setTurns] = useState<DraftTurn[]>([{ prompt_text: '', parent_index: null }, { prompt_text: '', parent_index: 0 }]);
  const [engines, setEngines] = useState<string[]>([]);
  const [country, setCountry] = useState('');
  const maxTurns = meta.data?.limits.turns ?? 10;
  const available = (eng.data?.engines ?? []).filter((e) => e.supported);

  const startFrom = (texts: string[], topic: string | null) => {
    setName(topic ? `${topic} research journey` : 'Research journey');
    setTurns(texts.map((t, i) => ({ prompt_text: t, parent_index: i ? i - 1 : null })));
    setOpen(true);
  };
  const submit = () => create.mutate({
    name, engines, source: 'manual', locations: country ? [{ country: country.toUpperCase() }] : [],
    turns: turns.map((t, i) => ({ prompt_text: t.prompt_text, ...(i ? { parent_index: t.parent_index ?? i - 1 } : {}) })),
  }, { onSuccess: (d) => { setOpen(false); goTo('timeline', d.conversation_id); } });

  return (
    <div className="space-y-4">
      <Card title="Conversations" actions={<button type="button" className={primary} onClick={() => setOpen(!open)}>{open ? 'Cancel' : 'New conversation'}</button>}>
        <p className="mb-2 text-[12px] text-ink-secondary">A conversation is a sequence of related questions. Engines whose API accepts a conversation get the earlier questions and their own earlier answers; the others answer each turn on its own, and results say which.</p>
        {open && (
          <div className="mb-4 space-y-2 rounded-control border border-line-subtle p-3">
            <input aria-label="Conversation name" className={input} placeholder="Name, e.g. CRM research journey" value={name} onChange={(e) => setName(e.target.value)} />
            {turns.map((t, i) => (
              <div key={i} className="flex flex-wrap items-center gap-2">
                <span className="w-12 text-[11px] text-ink-muted">Turn {i + 1}</span>
                <input aria-label={`Turn ${i + 1}`} className={`${input} min-w-[240px] flex-1`} value={t.prompt_text}
                  placeholder={i ? 'Follow-up question' : 'Opening question'} onChange={(e) => setTurns(turns.map((x, j) => (j === i ? { ...x, prompt_text: e.target.value } : x)))} />
                {i > 0 && (
                  <select aria-label={`Turn ${i + 1} follows`} className={sel} value={t.parent_index ?? i - 1}
                    onChange={(e) => setTurns(turns.map((x, j) => (j === i ? { ...x, parent_index: Number(e.target.value) } : x)))}>
                    {turns.slice(0, i).map((_, k) => <option key={k} value={k}>follows turn {k + 1}</option>)}
                  </select>
                )}
                {turns.length > 2 && <button type="button" className={btn} onClick={() => setTurns(turns.filter((_, j) => j !== i).map((x, j) => ({ ...x, parent_index: j ? Math.min(x.parent_index ?? j - 1, j - 1) : null })))}>Remove</button>}
              </div>
            ))}
            {turns.length < maxTurns && <button type="button" className={btn} onClick={() => setTurns([...turns, { prompt_text: '', parent_index: turns.length - 1 }])}>Add turn</button>}
            <fieldset className="flex flex-wrap gap-3 text-[12px]"><legend className="mb-1 text-[11px] text-ink-secondary">Engines (up to {meta.data?.limits.engines ?? 5})</legend>
              {available.map((e) => (
                <label key={e.key} className="flex items-center gap-1"><input type="checkbox" checked={engines.includes(e.key)}
                  onChange={(ev) => setEngines(ev.target.checked ? [...engines, e.key] : engines.filter((x) => x !== e.key))} />{e.name}{!e.available && <span className="text-ink-muted"> (not connected)</span>}</label>
              ))}
            </fieldset>
            <input aria-label="Country" className={`${input} w-32`} maxLength={2} placeholder="Country, e.g. IN" value={country} onChange={(e) => setCountry(e.target.value)} />
            <div><button type="button" className={primary} disabled={!name || !engines.length || turns.some((t) => t.prompt_text.trim().length < 3) || create.isPending} onClick={submit}>Create</button></div>
            <MutationError error={create.error} />
          </div>
        )}
        {!q.data ? <Loading q={q} /> : !q.data.conversations.length ? <Empty>No conversations yet. Create one, or start from a suggestion below.</Empty> : (
          <table className="w-full text-[12px]">
            <thead><tr><Th>Conversation</Th><Th>Turns</Th><Th>Engines</Th><Th>Brand mentioned (latest runs)</Th><Th>Last run</Th><Th /></tr></thead>
            <tbody>{q.data.conversations.map((c) => (
              <tr key={c.conversation_id} className="border-t border-line-subtle">
                <Td><button type="button" className={link} onClick={() => goTo('timeline', c.conversation_id)}>{c.name}</button><span className="block text-[11px] text-ink-muted">topic: {c.topic.topic ?? '—'}</span></Td>
                <Td>{c.turns}</Td><Td>{c.engines.join(', ')}</Td><Td>{c.journeys ? `${pct(c.brand_mention_rate)} of turns` : <span className="text-ink-muted">not run yet</span>}</Td>
                <Td>{c.last_run ? `${relativeTime(c.last_run.started_at)} · ${c.last_run.status.toLowerCase()}` : '—'}</Td>
                <Td><div className="flex gap-1">
                  <button type="button" className={btn} disabled={run.isPending} onClick={() => run.mutate(c.conversation_id)}>Run</button>
                  <button type="button" className={btn} disabled={del.isPending} onClick={() => { if (window.confirm(`Delete “${c.name}” and its results?`)) del.mutate(c.conversation_id); }}>Delete</button>
                </div></Td>
              </tr>
            ))}</tbody>
          </table>
        )}
        {run.data && <p role="status" className="mt-2 text-[12px]">{run.data.status === 'QUEUED' ? `Queued ${run.data.engine_calls} engine calls. Results appear as each turn is answered.` : 'Nothing to run.'}</p>}
        <MutationError error={run.error ?? del.error} />
      </Card>
      <Card title="Suggested journeys from your tracked prompts">
        {!sug.data ? <Loading q={sug} /> : !sug.data.suggestions.length ? <Empty>Track at least two prompts on the same subject to get suggestions.</Empty> : (
          <ul className="space-y-3">{sug.data.suggestions.map((s, i) => (
            <li key={i} className="text-[12px]">
              <div className="flex items-center justify-between gap-2"><span className="font-medium">{s.topic}</span>
                <button type="button" className={btn} onClick={() => startFrom(s.turns.map((t) => t.prompt_text), s.topic)}>Use as conversation</button></div>
              <ol className="mt-1 list-decimal pl-5 text-ink-secondary">{s.turns.map((t) => <li key={t.prompt_id}>{t.prompt_text} <span className="text-ink-muted">({meta.data?.intents[t.intent] ?? t.intent})</span></li>)}</ol>
            </li>
          ))}</ul>
        )}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ timeline
function PersistenceRow({ label, p }: { label: string; p: Persistence }) {
  return (
    <tr className="border-t border-line-subtle">
      <Td className="font-medium">{label}</Td><Td>{p.turns_mentioned} of {p.answered_turns}</Td><Td>{p.first_mention_turn ? `turn ${p.first_mention_turn}` : 'never'}</Td>
      <Td>{pct(p.retained_after_first)}</Td><Td>{p.dropped_at_turn ? `turn ${p.dropped_at_turn}` : '—'}</Td>
    </tr>
  );
}

function JourneyCard({ j, turns }: { j: Journey; turns: TurnDef[] }) {
  const [open, setOpen] = useState<string | null>(null);
  const comps = j.competitors.filter((c) => c.turns_mentioned > 0);
  return (
    <Card title={<>{j.run.engine_key.replace(/_/g, ' ')} <span className="text-[11px] font-normal text-ink-muted">· {j.run.location_key.split('|')[0]} · {relativeTime(j.run.started_at)}</span></>}
      actions={<span className="text-[11px] text-ink-secondary">{j.run.conversation_mode ? MODE_TEXT[j.run.conversation_mode] : '—'}</span>}>
      <div className="overflow-x-auto">
        <table className="w-full text-[12px]">
          <thead><tr><Th>Turn</Th><Th>Question</Th><Th>You</Th><Th>vs previous turn</Th>{comps.map((c) => <Th key={c.hostname}>{c.name}</Th>)}<Th>Engine searched</Th></tr></thead>
          <tbody>{j.timeline.map((s) => {
            const def = turns.find((t) => t.turn_id === s.turn_id);
            return (
              <tr key={s.result_id} className="border-t border-line-subtle">
                <Td>{s.ordinal + 1}{def && def.depth > 0 && <span className="block text-[11px] text-ink-muted">follows {(turns.find((t) => t.turn_id === s.parent_turn_id)?.ordinal ?? 0) + 1}</span>}</Td>
                <Td><button type="button" className="text-left hover:underline" onClick={() => setOpen(open === s.result_id ? null : s.result_id)}>{s.prompt_text}</button>
                  {s.follow_up?.narrows_by.length ? <span className="block text-[11px] text-ink-muted">narrows by {s.follow_up.narrows_by.join(', ')}</span> : null}
                  {s.status !== 'SUCCESS' && <span className="block text-[11px] text-severity-medium">{s.status.toLowerCase()}: {s.error}</span>}
                  {open === s.result_id && <p className="mt-1 whitespace-pre-wrap rounded-control bg-elevated p-2 text-[12px]">{s.excerpt || 'No answer.'}</p>}</Td>
                <Td><Mentioned v={s.status === 'SUCCESS' ? s.brand_mentioned : null} pos={s.brand_position} /></Td>
                <Td>{s.brand_effect ? EFFECT_TEXT[s.brand_effect] : '—'}</Td>
                {comps.map((c) => {
                  const hit = s.competitors_mentioned.find((x) => x.hostname === c.hostname);
                  return <Td key={c.hostname}><Mentioned v={s.status === 'SUCCESS' ? Boolean(hit) : null} pos={hit?.position} /></Td>;
                })}
                <Td>{s.provider_queries.length ? <ul className="text-[11px]">{s.provider_queries.map((qq) => <li key={qq}>{qq}</li>)}</ul> : <span className="text-[11px] text-ink-muted">not reported</span>}</Td>
              </tr>
            );
          })}</tbody>
        </table>
      </div>
      <h3 className="mt-3 text-[12px] font-semibold">Persistence across turns</h3>
      <table className="w-full text-[12px]">
        <thead><tr><Th>Entity</Th><Th>Turns mentioned</Th><Th>First mentioned</Th><Th>Kept after first mention</Th><Th>First dropped</Th></tr></thead>
        <tbody><PersistenceRow label="You" p={j.brand} />{comps.map((c) => <PersistenceRow key={c.hostname} label={c.name} p={c} />)}</tbody>
      </table>
    </Card>
  );
}

export function TimelineView({ pid, focus, goTo }: JViewProps) {
  const list = useConversations(pid);
  const id = focus ?? list.data?.conversations[0]?.conversation_id ?? null;
  const q = useConversation(pid, id);
  const run = useJMutation<string, { status: string; engine_calls?: number }>(pid, 'post', (cid) => `/conversations/${cid}/run`, () => ({}));
  if (!list.data) return <Loading q={list} />;
  if (!list.data.conversations.length) return <Card><Empty>No conversations yet. Create one in the Conversation Explorer.</Empty></Card>;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <select aria-label="Conversation" className={sel} value={id ?? ''} onChange={(e) => goTo('timeline', e.target.value)}>
          {list.data.conversations.map((c) => <option key={c.conversation_id} value={c.conversation_id}>{c.name}</option>)}
        </select>
        {id && <button type="button" className={primary} disabled={run.isPending} onClick={() => run.mutate(id)}>Run again</button>}
        {run.data && <span role="status" className="text-[12px]">Queued {run.data.engine_calls} engine calls.</span>}
      </div>
      {!q.data ? <Loading q={q} /> : (
        <>
          <Card title={`Turns · topic “${q.data.topic.topic ?? '—'}”`}>
            <ol className="space-y-1 text-[12px]">
              {q.data.turns.map((t) => (
                <li key={t.turn_id} style={{ paddingLeft: `${t.depth * 16}px` }}>
                  <span className="font-medium">{t.ordinal + 1}.</span> {t.prompt_text}
                  <span className="ml-2 text-[11px] text-ink-muted">{t.intent_label}{t.intent_source === 'customer' ? ' (set by you)' : ''} · {LINK_TEXT[t.topic_link]}{Object.keys(t.facets).length ? ` · ${Object.keys(t.facets).join(', ')}` : ''}</span>
                </li>
              ))}
            </ol>
          </Card>
          {!q.data.journeys.length ? <Card><Empty>Not run yet.</Empty></Card> : q.data.journeys.map((j) => <JourneyCard key={j.run.run_id} j={j} turns={q.data.turns} />)}
          {q.data.journeys.some((j) => j.run.conversation_mode === 'INDEPENDENT') && <p className="text-[11px] text-ink-muted">{q.data.notes.independent}</p>}
          {q.data.follow_ups.length > 0 && (
            <Card title="Follow-up questions: what each did to your visibility">
              <table className="w-full text-[12px]">
                <thead><tr><Th>Follow-up</Th><Th>Change</Th><Th>Effect on your mention (count of runs)</Th></tr></thead>
                <tbody>{q.data.follow_ups.map((f) => (
                  <tr key={f.turn_id} className="border-t border-line-subtle">
                    <Td>{f.ordinal + 1}. {f.prompt_text}</Td>
                    <Td>{f.follow_up ? <>{f.follow_up.intent_changed ? `${f.follow_up.from.replace(/_/g, ' ')} → ${f.follow_up.to.replace(/_/g, ' ')}` : 'same intent'}{f.follow_up.narrows_by.length ? `; narrows by ${f.follow_up.narrows_by.join(', ')}` : ''}</> : '—'}</Td>
                    <Td>{Object.entries(f.brand_effect).map(([k, v]) => `${EFFECT_TEXT[k] ?? k}: ${v}`).join(' · ') || '—'}</Td>
                  </tr>
                ))}</tbody>
              </table>
            </Card>
          )}
          {q.data.history.length > 1 && (
            <Card title="Conversation history">
              <table className="w-full text-[12px]">
                <thead><tr><Th>Run</Th><Th>Engine</Th><Th>Mode</Th><Th>You mentioned</Th><Th>First mention</Th></tr></thead>
                <tbody>{q.data.history.map((h) => (
                  <tr key={h.run_id} className="border-t border-line-subtle"><Td>{new Date(h.started_at).toLocaleString()}</Td><Td>{h.engine_key.replace(/_/g, ' ')}</Td>
                    <Td>{h.conversation_mode?.toLowerCase() ?? '—'}</Td><Td>{h.brand.turns_mentioned} of {h.brand.answered_turns} turns</Td><Td>{h.brand.first_mention_turn ? `turn ${h.brand.first_mention_turn}` : 'never'}</Td></tr>
                ))}</tbody>
              </table>
            </Card>
          )}
        </>
      )}
    </div>
  );
}
