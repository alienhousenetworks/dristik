import { useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import { cn } from '@/lib/cn';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';

/**
 * Check any draft against approved brand claims before it goes out, and see exactly what Dristik's AI
 * tools are told about the brand. Both read only approved, current claims.
 */

interface CheckResult {
  statement: string | null;
  status: string;
  category: string;
  explanation: string;
  claim_ids?: string[];
}
interface Knowledge {
  profile_status: string;
  profile_version: number | null;
  registry_hash: string;
  claims: { claim_id: string; subject: string; statement: string; category: string; validity: string }[];
  reference: { title?: string; text?: string; doc_id?: string }[];
  rules: string;
}

const CONSUMERS: [string, string][] = [
  ['content_studio', 'Content Studio writer'],
  ['factcheck', 'Fact checker'],
  ['marketing_agents', 'Marketing agents'],
  ['pr_outreach', 'PR outreach'],
  ['competitor_analysis', 'Competitor analysis'],
  ['product_optimization', 'Product optimisation'],
  ['analyst', 'Analyst'],
  ['mcp', 'External AI clients (MCP)'],
];
const TONE: Record<string, string> = { VERIFIED: 'text-status-ok', CONTRADICTED: 'text-status-failed', OUTDATED: 'text-status-failed', UNVERIFIED: 'text-status-degraded' };

export function BrandToolsView({ pid }: { pid: string }) {
  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
      <CheckText pid={pid} />
      <KnowledgePreview pid={pid} />
    </div>
  );
}

function CheckText({ pid }: { pid: string }) {
  const [text, setText] = useState('');
  const check = useMutation({ mutationFn: () => api.post<{ results: CheckResult[]; blocking: CheckResult[] }>(`/projects/${pid}/brand-vault/check-text`, { text }) });
  const r = check.data;
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5 text-[13px]" aria-label="Check a draft">
      <h2 className="text-[14px] font-semibold text-ink-primary">Check a draft</h2>
      <p className="text-[12px] text-ink-secondary">Paste copy, a press release or an AI answer. Each factual statement is compared with your approved claims.</p>
      <form
        className="mt-2 space-y-2"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          check.mutate();
        }}
      >
        <textarea className="h-40 w-full rounded-control border border-line-subtle bg-surface px-2.5 py-1.5" aria-label="Text to check" required value={text} onChange={(e) => setText(e.target.value)} />
        <button type="submit" className="rounded-control bg-accent px-3 py-1.5 font-medium text-white hover:bg-accent-hover disabled:opacity-50" disabled={check.isPending}>{check.isPending ? 'Checking…' : 'Check'}</button>
      </form>
      {check.error ? <ErrorState error={check.error} /> : null}
      {r ? (
        <div className="mt-3 space-y-2">
          <p className={r.blocking.length ? 'text-status-failed' : 'text-status-ok'}>
            {r.blocking.length ? `${r.blocking.length} statements contradict or misstate approved claims.` : r.results.length ? 'Nothing contradicts your approved claims.' : 'No factual statements found.'}
          </p>
          <ul className="divide-y divide-line-subtle">
            {r.results.map((x, i) => (
              <li key={i} className="py-1.5">
                <span className={cn('mr-2 text-[12px] font-medium', TONE[x.status] ?? 'text-ink-secondary')}>{x.status.toLowerCase().replace(/_/g, ' ')}</span>
                <span className="text-ink-primary">{x.statement ?? `Missing ${x.category}`}</span>
                <p className="text-[12px] text-ink-muted">{x.explanation}</p>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </section>
  );
}

function KnowledgePreview({ pid }: { pid: string }) {
  const [consumer, setConsumer] = useState('content_studio');
  const [query, setQuery] = useState('');
  const [submitted, setSubmitted] = useState('');
  const q = useQuery({
    queryKey: ['brand-vault', pid, 'knowledge', consumer, submitted],
    queryFn: () => api.get<Knowledge>(`/projects/${pid}/brand-vault/knowledge`, { consumer, query: submitted || undefined }),
  });
  const qc = useQueryClient();
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5 text-[13px]" aria-label="What AI tools are told">
      <h2 className="text-[14px] font-semibold text-ink-primary">What AI tools are told</h2>
      <p className="text-[12px] text-ink-secondary">The brand briefing each tool receives. Only approved, current claims are stated as facts. Each lookup is recorded in the access log.</p>
      <form
        className="mt-2 flex flex-wrap gap-2"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          setSubmitted(query);
          void qc.invalidateQueries({ queryKey: ['brand-vault', pid, 'access-log'] });
        }}
      >
        <select className="rounded-control border border-line-subtle bg-surface px-2 py-1.5" aria-label="Tool" value={consumer} onChange={(e) => setConsumer(e.target.value)}>
          {CONSUMERS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
        <input className="min-w-[180px] flex-1 rounded-control border border-line-subtle bg-surface px-2.5 py-1.5" aria-label="Topic" placeholder="Topic, e.g. pricing (optional)" value={query} onChange={(e) => setQuery(e.target.value)} />
        <button type="submit" className="rounded-control border border-line-subtle px-3 py-1.5 hover:bg-elevated">Show</button>
      </form>
      {q.isLoading ? <LoadingSkeleton rows={3} /> : null}
      {q.error ? <ErrorState error={q.error} /> : null}
      {q.data ? (
        <div className="mt-3 space-y-2">
          <p className="text-[12px] text-ink-muted">
            Profile {q.data.profile_status === 'APPROVED' ? `v${q.data.profile_version} approved` : 'not approved'} · {q.data.claims.length} claims · registry {q.data.registry_hash.slice(0, 10)}
          </p>
          <ul className="max-h-72 divide-y divide-line-subtle overflow-y-auto">
            {q.data.claims.map((c) => (
              <li key={c.claim_id} className="py-1">
                <span className="font-medium text-ink-primary">{c.subject}:</span> <span className="text-ink-secondary">{c.statement}</span>
                {c.validity === 'review_overdue' ? <span className="ml-2 text-[11px] text-status-degraded">review overdue</span> : null}
              </li>
            ))}
          </ul>
          {q.data.reference.length ? <p className="text-[12px] text-ink-muted">Plus {q.data.reference.length} unapproved reference passages, marked as not facts.</p> : null}
        </div>
      ) : null}
    </section>
  );
}

/** Edit a claim. A proposed claim changes in place; an approved one gets a new version to approve. */
export function EditClaim({ pid, claim, onDone }: { pid: string; claim: { claim_id: string; status: string; subject: string; statement: string; value?: string | null }; onDone: () => void }) {
  const [open, setOpen] = useState(false);
  const [subject, setSubject] = useState(claim.subject);
  const [statement, setStatement] = useState(claim.statement);
  const [value, setValue] = useState(claim.value ?? '');
  const save = useMutation({
    mutationFn: () => api.patch(`/projects/${pid}/brand-vault/claims/${encodeURIComponent(claim.claim_id)}`, { subject, statement, value: value || null }),
    onSuccess: () => {
      setOpen(false);
      onDone();
    },
  });
  if (!['proposed', 'approved'].includes(claim.status)) return null;
  if (!open) return <button type="button" className="rounded-control border border-line-subtle px-2 py-0.5 text-[11px] hover:bg-elevated" onClick={() => setOpen(true)}>Edit</button>;
  return (
    <div className="flex w-64 flex-col gap-1 text-[12px]">
      <input className="rounded-control border border-line-subtle bg-surface px-2 py-1" aria-label="Subject" value={subject} onChange={(e) => setSubject(e.target.value)} />
      <textarea className="h-16 rounded-control border border-line-subtle bg-surface px-2 py-1" aria-label="Statement" value={statement} onChange={(e) => setStatement(e.target.value)} />
      <input className="rounded-control border border-line-subtle bg-surface px-2 py-1" aria-label="Value" placeholder="Value" value={value} onChange={(e) => setValue(e.target.value)} />
      {claim.status === 'approved' ? <span className="text-ink-muted">Saves a new version for approval; the current one stays in force.</span> : null}
      <span className="flex gap-2">
        <button type="button" className="text-accent hover:underline disabled:opacity-50" disabled={save.isPending} onClick={() => save.mutate()}>Save</button>
        <button type="button" className="text-ink-secondary hover:underline" onClick={() => setOpen(false)}>Cancel</button>
      </span>
      {save.error ? <ErrorState error={save.error} /> : null}
    </div>
  );
}
