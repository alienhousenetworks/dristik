import { useState, type FormEvent } from 'react';
import { useMutation } from '@tanstack/react-query';
import { api } from '@/api/client';
import { ErrorState } from '@/components/states/DataStates';

/** Add a content item by hand, or straight from a buyer question, and plan when it goes out. */

const input = 'rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[13px]';

export function AddContentItem({ auditId, onDone }: { auditId: string; onDone: (message: string) => void }) {
  const [mode, setMode] = useState<'question' | 'article'>('question');
  const [title, setTitle] = useState('');
  const [query, setQuery] = useState('');
  const [url, setUrl] = useState('');
  const add = useMutation({
    mutationFn: () =>
      mode === 'question'
        ? api.post(`/content-studio/${encodeURIComponent(auditId)}/from-aeo-question`, { question: query.trim(), target_url: url || undefined, auto_draft: true })
        : api.post(`/content-studio/${encodeURIComponent(auditId)}/items`, { title: title.trim(), target_query: query.trim(), target_url: url || undefined }),
    onSuccess: () => {
      onDone(mode === 'question' ? 'Question added with a first draft.' : 'Content item added.');
      setTitle('');
      setQuery('');
      setUrl('');
    },
  });
  return (
    <details className="rounded-card border border-line-subtle bg-surface p-3 text-[13px]">
      <summary className="cursor-pointer font-medium text-ink-primary">Add an item</summary>
      <div className="mt-2 flex gap-3 text-[12px] text-ink-secondary" role="radiogroup" aria-label="Kind of item">
        <label className="flex items-center gap-1.5"><input type="radio" checked={mode === 'question'} onChange={() => setMode('question')} /> Answer a buyer question</label>
        <label className="flex items-center gap-1.5"><input type="radio" checked={mode === 'article'} onChange={() => setMode('article')} /> Article</label>
      </div>
      <form
        className="mt-2 flex flex-wrap gap-2"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          add.mutate();
        }}
      >
        {mode === 'article' ? <input className={`${input} min-w-[200px] flex-1`} aria-label="Title" placeholder="Title" required minLength={3} value={title} onChange={(e) => setTitle(e.target.value)} /> : null}
        <input className={`${input} min-w-[220px] flex-1`} aria-label={mode === 'question' ? 'Question' : 'Target search'} placeholder={mode === 'question' ? 'What buyers ask, e.g. How long does setup take?' : 'Search it should rank for'} required minLength={mode === 'question' ? 4 : 2} value={query} onChange={(e) => setQuery(e.target.value)} />
        <input className={`${input} min-w-[200px] flex-1`} type="url" aria-label="Page it belongs on" placeholder="Page it belongs on (optional)" value={url} onChange={(e) => setUrl(e.target.value)} />
        <button type="submit" className="rounded-control border border-line-subtle px-3 py-1.5 hover:bg-elevated disabled:opacity-50" disabled={add.isPending}>{add.isPending ? 'Adding…' : 'Add'}</button>
      </form>
      {add.error ? <ErrorState error={add.error} /> : null}
    </details>
  );
}

export function ScheduleContentItem({ itemId, scheduledFor, assignee, onDone }: { itemId: string; scheduledFor?: string | null; assignee?: string | null; onDone: () => void }) {
  const [date, setDate] = useState((scheduledFor ?? '').slice(0, 10));
  const [who, setWho] = useState(assignee ?? '');
  const save = useMutation({
    mutationFn: () => api.patch(`/content-studio/items/${encodeURIComponent(itemId)}/schedule`, { scheduled_for: date || null, assignee: who || null }),
    onSuccess: onDone,
  });
  return (
    <form
      className="flex flex-wrap items-end gap-2 text-[12px] text-ink-secondary"
      onSubmit={(e: FormEvent) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <label className="flex flex-col gap-1">Publish on<input className={input} type="date" value={date} onChange={(e) => setDate(e.target.value)} /></label>
      <label className="flex flex-col gap-1">Owner<input className={input} value={who} placeholder="Name or email" onChange={(e) => setWho(e.target.value)} /></label>
      <button type="submit" className="rounded-control border border-line-subtle px-3 py-1.5 text-[13px] text-ink-primary hover:bg-elevated disabled:opacity-50" disabled={save.isPending}>Save plan</button>
      {save.isSuccess ? <span className="text-status-ok">Saved</span> : null}
      {save.error ? <ErrorState error={save.error} /> : null}
    </form>
  );
}
