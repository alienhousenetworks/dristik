import { useEffect, useMemo, useRef, useState } from 'react';
import { Card, Empty, Loading, MutationError, Td, Th, btn, input, primary, sel } from '@/features/brand-vault/ui';
import { cn } from '@/lib/cn';
import {
  useFMutation, useMeta, usePolicy, usePreview,
  type Crawler, type CrawlerEntry, type MatrixRow, type Mode, type Policy, type PolicyEval, type Purpose, type Release,
} from './api';
import type { FViewProps } from './AiFilesPage';
import { AccessText, CodeBlock, IssueList } from './ui';

const lines = (s: string) => s.split(/\n|,/).map((x) => x.trim()).filter(Boolean);
const PRESETS: { id: string; label: string; modes: Partial<Record<Purpose, Mode>> }[] = [
  { id: 'search_not_training', label: 'Allow AI search, block training', modes: { search: 'allow', user_fetch: 'allow', training: 'block' } },
  { id: 'allow_all', label: 'Allow all AI crawlers', modes: { search: 'allow', user_fetch: 'allow', training: 'allow' } },
  { id: 'block_all', label: 'Block all AI crawlers', modes: { search: 'block', user_fetch: 'block', training: 'block' } },
  { id: 'reset', label: 'Follow the rules for all crawlers', modes: { search: 'inherit', user_fetch: 'inherit', training: 'inherit' } },
];

function PathsField({ label, value, onChange }: { label: string; value: string[]; onChange: (v: string[]) => void }) {
  const [text, setText] = useState(value.join('\n'));
  useEffect(() => { setText(value.join('\n')); }, [value.join('\n')]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <label className="block text-[11px] text-ink-secondary">{label}
      <textarea className={cn(input, 'mt-0.5 h-16 font-mono')} value={text} placeholder="/private/" onChange={(e) => setText(e.target.value)} onBlur={() => onChange(lines(text))} />
    </label>
  );
}

function CrawlerRow({ c, entry, modes, onChange }: { c: Crawler; entry: CrawlerEntry; modes: Record<Mode, string>; onChange: (e: CrawlerEntry) => void }) {
  return (
    <>
      <tr className="border-t border-line-subtle text-[12px]">
        <Td><span className="font-mono">{c.token}</span></Td>
        <Td className="text-ink-secondary">{c.purpose_label}</Td>
        <Td className="max-w-[24rem] text-ink-secondary">{c.effect}{c.note && <span className="block text-[11px] text-ink-muted">{c.note}</span>}</Td>
        <Td>
          <select aria-label={`Policy for ${c.token}`} className={sel} value={entry.mode}
            onChange={(e) => onChange({ mode: e.target.value as Mode, ...(e.target.value === 'restrict' ? { disallow: entry.disallow?.length ? entry.disallow : ['/private/'], allow: entry.allow ?? [] } : {}) })}>
            {(Object.keys(modes) as Mode[]).map((m) => <option key={m} value={m}>{modes[m]}</option>)}
          </select>
        </Td>
      </tr>
      {entry.mode === 'restrict' && (
        <tr><td colSpan={4} className="pb-2">
          <div className="grid gap-2 pl-4 md:grid-cols-2">
            <PathsField label={`Disallow for ${c.token} (one path per line)`} value={entry.disallow ?? []} onChange={(v) => onChange({ ...entry, disallow: v })} />
            <PathsField label="Allow exceptions" value={entry.allow ?? []} onChange={(v) => onChange({ ...entry, allow: v })} />
          </div>
        </td></tr>
      )}
    </>
  );
}

export function PolicyView({ pid, goTo }: FViewProps) {
  const meta = useMeta(pid);
  const [reimport, setReimport] = useState(false);
  const loaded = usePolicy(pid, reimport);
  const preview = usePreview(pid);
  const [draft, setDraft] = useState<Policy | null>(null);
  const [result, setResult] = useState<PolicyEval | null>(null);
  const [newAgent, setNewAgent] = useState('');
  const create = useFMutation<{ policy: Policy; note?: string }, Release>(pid, 'post', () => '/releases');
  const timer = useRef<ReturnType<typeof setTimeout>>();
  useEffect(() => {
    if (loaded.data) { setDraft(loaded.data.policy); setResult(loaded.data); }
  }, [loaded.data]);
  const update = (p: Policy) => {
    setDraft(p);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => preview.mutate(p, { onSuccess: setResult }), 350);
  };
  const byOperator = useMemo(() => {
    const out: Record<string, Crawler[]> = {};
    for (const c of meta.data?.crawlers ?? []) (out[c.operator] ??= []).push(c);
    return out;
  }, [meta.data]);
  if (!loaded.data || !meta.data || !draft) return <Loading q={loaded.data ? meta : loaded} />;
  const setEntry = (token: string, e: CrawlerEntry) => update({ ...draft, crawlers: { ...draft.crawlers, [token]: e } });
  const applyPreset = (modes: Partial<Record<Purpose, Mode>>) => {
    const next = { ...draft.crawlers };
    for (const c of meta.data!.crawlers) if (modes[c.purpose]) next[c.token] = { mode: modes[c.purpose]! };
    update({ ...draft, crawlers: next });
  };
  const errors = (result?.syntax.issues ?? []).filter((i) => i.severity === 'error').length + (result?.conflicts ?? []).filter((c) => c.severity === 'error').length;
  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,28rem)]">
      <div className="space-y-4">
        <Card title="Crawler policies" actions={
          <div className="flex flex-wrap gap-1">
            {PRESETS.map((p) => <button key={p.id} type="button" className={btn} onClick={() => applyPreset(p.modes)}>{p.label}</button>)}
          </div>}>
          <p className="mb-2 text-[11px] text-ink-muted">
            Search and training crawlers are separate identities: blocking a training crawler does not remove the site from that company's AI search, and the other way round.
            Classic search engines are listed because blocking them removes the site from search and from the AI answers built on it.
            {loaded.data.source === 'live_robots' && ' Imported from your live robots.txt.'}
          </p>
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead><tr><Th>Crawler</Th><Th>Purpose</Th><Th>What it controls</Th><Th>Policy</Th></tr></thead>
              {Object.entries(byOperator).map(([op, list]) => (
                <tbody key={op}>
                  <tr><td colSpan={4} className="pt-3 text-[11px] font-semibold uppercase tracking-wide text-ink-muted">{op}</td></tr>
                  {list.map((c) => <CrawlerRow key={c.token} c={c} entry={draft.crawlers[c.token] ?? { mode: 'inherit' }} modes={meta.data!.modes} onChange={(e) => setEntry(c.token, e)} />)}
                </tbody>
              ))}
            </table>
          </div>
        </Card>
        <Card title="Other crawler identities">
          {draft.custom_agents.length === 0 && <Empty>None. Add any other user-agent token you want to manage here.</Empty>}
          <table className="w-full"><tbody>
            {draft.custom_agents.map((a, i) => (
              <CrawlerRow key={a.token} c={{ token: a.token, operator: 'Custom', purpose: 'training', purpose_label: 'Custom', effect: 'Custom user agent', note: null }}
                entry={a} modes={meta.data!.modes}
                onChange={(e) => update({ ...draft, custom_agents: draft.custom_agents.map((x, n) => (n === i ? { ...e, token: a.token } : x)) })} />
            ))}
          </tbody></table>
          <div className="mt-2 flex gap-2">
            <input className={cn(input, 'max-w-xs')} placeholder="ExampleBot" value={newAgent} onChange={(e) => setNewAgent(e.target.value)} aria-label="New crawler token" />
            <button type="button" className={btn} disabled={!newAgent.trim()} onClick={() => { update({ ...draft, custom_agents: [...draft.custom_agents, { token: newAgent.trim(), mode: 'block' }] }); setNewAgent(''); }}>Add crawler</button>
            {draft.custom_agents.length > 0 && <button type="button" className={btn} onClick={() => update({ ...draft, custom_agents: draft.custom_agents.slice(0, -1) })}>Remove last</button>}
          </div>
        </Card>
        <Card title="Paths and rules for all crawlers">
          <div className="grid gap-3 md:grid-cols-2">
            <PathsField label="Paths closed to every managed AI crawler" value={draft.global_disallow} onChange={(v) => update({ ...draft, global_disallow: v })} />
            <PathsField label="Sitemaps (absolute URLs)" value={draft.sitemaps} onChange={(v) => update({ ...draft, sitemaps: v })} />
          </div>
          <label className="mt-2 flex items-start gap-2 text-[12px]">
            <input type="checkbox" checked={draft.inherit_default_rules} onChange={(e) => update({ ...draft, inherit_default_rules: e.target.checked })} />
            <span>Keep rules for all crawlers. A crawler with its own group ignores the <code>User-agent: *</code> rules, so they are repeated in each managed group (recommended).</span>
          </label>
          <label className="mt-3 block text-[12px]">Your other robots.txt rules (kept as written; managed crawlers cannot appear here)
            <textarea className={cn(input, 'mt-1 h-36 font-mono')} value={draft.base} onChange={(e) => setDraft({ ...draft, base: e.target.value })} onBlur={() => update(draft)} />
          </label>
        </Card>
      </div>
      <div className="space-y-4">
        <Card title="Final robots.txt" actions={<button type="button" className={btn} onClick={() => setReimport(true)} title="Discard edits and import the live file again">Re-import live file</button>}>
          {preview.isPending && <p className="text-[11px] text-ink-muted">Updating…</p>}
          <MutationError error={preview.error} />
          {result && <CodeBlock label="robots.txt preview">{result.robots_txt}</CodeBlock>}
        </Card>
        <Card title={`Syntax${result ? (result.syntax.valid ? ': valid' : ': errors') : ''}`}><IssueList items={result?.syntax.issues ?? []} /></Card>
        <Card title="Conflicts"><IssueList items={result?.conflicts ?? []} /></Card>
        <div className="space-y-2">
          <button type="button" className={cn(primary, 'w-full')} disabled={create.isPending || Boolean(preview.error)}
            onClick={() => create.mutate({ policy: draft }, { onSuccess: (r) => goTo('rollback', r.release_id) })}>
            {create.isPending ? 'Generating…' : 'Create release with this policy'}
          </button>
          {errors > 0 && <p className="text-[11px] text-severity-critical">{errors} blocking issue(s): the release can be created but needs an explicit acknowledgement to approve.</p>}
          <MutationError error={create.error} />
        </div>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------ permission matrix
const PURPOSE_ORDER = ['search', 'user_fetch', 'training', 'search_engine', 'custom'];

export function MatrixView({ pid, goTo }: FViewProps) {
  const p = usePolicy(pid);
  if (!p.data) return <Loading q={p} />;
  const rows = p.data.matrix;
  const ops = Array.from(new Set(rows.map((r) => r.operator)));
  const cell = (op: string, purpose: string) => rows.filter((r) => r.operator === op && r.purpose === purpose);
  const counts = { allowed: rows.filter((r) => r.access === 'allowed').length, partial: rows.filter((r) => r.access === 'partial').length, blocked: rows.filter((r) => r.access === 'blocked').length };
  const label: Record<string, string> = { search: 'AI search', user_fetch: 'User fetch', training: 'Training', search_engine: 'Search engine', custom: 'Custom' };
  return (
    <div className="space-y-4">
      <p className="text-[12px] text-ink-secondary">
        Effective access under {p.data.source === 'latest_release' ? 'the latest release' : 'your live robots.txt'}: {counts.allowed} allowed, {counts.partial} with some paths closed, {counts.blocked} blocked.
        Evaluated with RFC 9309 rules (most specific group, longest matching path).{' '}
        <button type="button" className="text-accent hover:underline" onClick={() => goTo('policy')}>Edit policy</button>
      </p>
      <Card title="By operator and purpose">
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead><tr><Th>Operator</Th>{PURPOSE_ORDER.map((x) => <Th key={x}>{label[x]}</Th>)}</tr></thead>
            <tbody>{ops.map((op) => (
              <tr key={op} className="border-t border-line-subtle text-[12px]">
                <Td className="font-medium">{op}</Td>
                {PURPOSE_ORDER.map((x) => (
                  <Td key={x}>{cell(op, x).map((r: MatrixRow) => (
                    <div key={r.token} className="mb-1"><span className="font-mono text-[11px]">{r.token}</span><br /><AccessText access={r.access} /></div>
                  ))}</Td>
                ))}
              </tr>
            ))}</tbody>
          </table>
        </div>
      </Card>
      <Card title="Why each crawler gets this answer">
        <table className="w-full">
          <thead><tr><Th>Crawler</Th><Th>Access</Th><Th>Decided by</Th><Th>Rule at /</Th><Th>Closed pages (of llms.txt sample)</Th></tr></thead>
          <tbody>{rows.map((r) => (
            <tr key={r.token} className="border-t border-line-subtle text-[12px]">
              <Td className="font-mono">{r.token}</Td><Td><AccessText access={r.access} /></Td><Td className="text-ink-secondary">{r.source}</Td>
              <Td className="font-mono text-[11px]">{r.matched_rule ?? '—'}</Td>
              <Td className="text-ink-secondary">{r.sampled ? `${r.blocked_count} of ${r.sampled}` : 'no sample'}{r.blocked_samples.length ? `: ${r.blocked_samples.slice(0, 3).join(', ')}` : ''}</Td>
            </tr>
          ))}</tbody>
        </table>
      </Card>
    </div>
  );
}
