import { useState, type FormEvent } from 'react';
import { useMutation } from '@tanstack/react-query';
import { api } from '@/api/client';
import { ErrorState } from '@/components/states/DataStates';

/** Add one outreach target by hand to an authority campaign. */
const CAMPAIGN_TYPES: [string, string][] = [
  ['ai_citation_gap', 'Cited by AI instead of you'],
  ['unlinked_mention', 'Mentions you without a link'],
  ['backlink_gap', 'Links to competitors, not you'],
  ['gbp_directory', 'Business directory'],
  ['entity_drift', 'Has wrong facts about you'],
];

export function AddAuthorityTarget({ auditId, onDone }: { auditId: string; onDone: () => void }) {
  const [type, setType] = useState('ai_citation_gap');
  const [domain, setDomain] = useState('');
  const [url, setUrl] = useState('');
  const [query, setQuery] = useState('');
  const add = useMutation({
    mutationFn: () => api.post(`/authority-growth/${encodeURIComponent(auditId)}/targets`, { campaign_type: type, target_domain: domain.trim(), target_url: url || undefined, target_query: query || undefined }),
    onSuccess: () => {
      setDomain('');
      setUrl('');
      setQuery('');
      onDone();
    },
  });
  return (
    <details className="rounded-card border border-line-subtle bg-surface p-3 text-[13px]">
      <summary className="cursor-pointer font-medium text-ink-primary">Add a target</summary>
      <form
        className="mt-2 flex flex-wrap gap-2"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          add.mutate();
        }}
      >
        <select className="rounded-control border border-line-subtle bg-surface px-2 py-1.5" aria-label="Kind of target" value={type} onChange={(e) => setType(e.target.value)}>
          {CAMPAIGN_TYPES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
        <input className="min-w-[160px] flex-1 rounded-control border border-line-subtle bg-surface px-2.5 py-1.5" aria-label="Site" placeholder="Site, e.g. g2.com" required minLength={3} value={domain} onChange={(e) => setDomain(e.target.value)} />
        <input className="min-w-[160px] flex-1 rounded-control border border-line-subtle bg-surface px-2.5 py-1.5" aria-label="Page" type="url" placeholder="Page (optional)" value={url} onChange={(e) => setUrl(e.target.value)} />
        <input className="min-w-[160px] flex-1 rounded-control border border-line-subtle bg-surface px-2.5 py-1.5" aria-label="Question" placeholder="Buyer question it answers (optional)" value={query} onChange={(e) => setQuery(e.target.value)} />
        <button type="submit" className="rounded-control border border-line-subtle px-3 py-1.5 hover:bg-elevated disabled:opacity-50" disabled={add.isPending}>Add</button>
      </form>
      {add.error ? <ErrorState error={add.error} /> : null}
    </details>
  );
}

/** Turn off a client approval link. The client sees that it was revoked. */
export function RevokePacket({ packetId, onDone }: { packetId: string; onDone: () => void }) {
  const [confirm, setConfirm] = useState(false);
  const revoke = useMutation({ mutationFn: () => api.post(`/agency-desk/packets/${encodeURIComponent(packetId)}/revoke`), onSuccess: onDone });
  if (!confirm) return <button type="button" className="rounded-control border border-line-subtle px-2 py-1 text-[11px] text-ink-secondary hover:text-status-failed" onClick={() => setConfirm(true)}>Revoke link</button>;
  return (
    <span className="inline-flex items-center gap-2 text-[11px]">
      <button type="button" className="text-status-failed hover:underline" disabled={revoke.isPending} onClick={() => revoke.mutate()}>Revoke now</button>
      <button type="button" className="text-ink-secondary hover:underline" onClick={() => setConfirm(false)}>Keep</button>
      {revoke.error ? <span className="text-status-failed">{revoke.error instanceof Error ? revoke.error.message : 'Failed'}</span> : null}
    </span>
  );
}
