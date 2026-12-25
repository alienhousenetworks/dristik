import { useState, type FormEvent, type ReactNode } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Check, Copy } from 'lucide-react';
import { api } from '@/api/client';
import { cn } from '@/lib/cn';
import { useActiveAudit } from '@/lib/useActiveAudit';
import { ErrorState } from '@/components/states/DataStates';
import type { ForensicFinding } from './FindingDetailContent';

/**
 * Actions on one finding of the active audit: assign it, verify the fix on the live page,
 * see every earlier re-test, and copy a ready-made Jira / Linear ticket.
 */

interface RetestHistory {
  total_retests: number;
  latest_status: string | null;
  assignee_id: string | null;
  assigned_by: string | null;
  assigned_at: string | null;
  due_date: string | null;
  retest_history: Array<{ status?: string; verified_at?: string; timestamp?: string; target_url?: string; notes?: string; passed_checks_count?: number; total_checks_count?: number }>;
}

interface VerificationReport {
  status: string;
  target_url: string;
  checks: { name: string; passed: boolean; detail: string }[];
  passed_checks_count: number;
  total_checks_count: number;
  technical_verification: string;
  visibility_verification: string;
  business_verification: string;
  verification_scope_note: string;
  verified_at: string;
}

interface TicketPreview {
  summary?: string;
  title?: string;
  description: string;
  priority?: string | number;
  note?: string;
}

const input = 'w-full rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[13px] text-ink-primary';
const btn = 'rounded-control bg-accent px-3 py-1.5 text-[13px] font-medium text-white hover:bg-accent-hover disabled:opacity-50';
const btnQuiet = 'rounded-control border border-line-subtle px-3 py-1.5 text-[13px] text-ink-primary hover:bg-elevated disabled:opacity-50';

const GOOD = new Set(['RESOLVED', 'VERIFIED', 'PASSED']);
const BAD = new Set(['FAILED_RECHECK', 'FAILED_RECRAWL', 'FAILED', 'REGRESSED']);

function statusTone(s: string | null | undefined) {
  const v = String(s ?? '').toUpperCase();
  return GOOD.has(v) ? 'text-status-ok' : BAD.has(v) ? 'text-status-failed' : 'text-ink-secondary';
}
const words = (s: string | null | undefined) => String(s ?? '').replace(/_/g, ' ').toLowerCase();

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-2">
      <h3 className="text-[13px] font-medium text-ink-primary">{title}</h3>
      {children}
    </section>
  );
}

export function FindingWorkPanel({ finding, auditId: findingAuditId }: { finding: ForensicFinding; auditId?: string | null }) {
  const { auditId: activeAuditId } = useActiveAudit(null, 50);
  const auditId = findingAuditId ?? activeAuditId;
  const fid = finding.finding_id ?? finding.id ?? '';
  if (!auditId || !fid) return null;
  return <PanelBody finding={finding} fid={fid} auditId={auditId} />;
}

function PanelBody({ finding, fid, auditId }: { finding: ForensicFinding; fid: string; auditId: string }) {
  const qc = useQueryClient();
  const histKey = ['findings', 'retest-history', auditId, fid];
  const history = useQuery({
    queryKey: histKey,
    queryFn: () => api.get<RetestHistory>(`/remediation/findings/${encodeURIComponent(auditId)}/${encodeURIComponent(fid)}/retest-history`),
    retry: false,
  });
  // 404 means this finding belongs to another audit's register; the panel then stays out of the way.
  if (history.error && (history.error as { status?: number }).status === 404) return null;

  const h = history.data;
  return (
    <div className="space-y-5 rounded-card border border-line-subtle bg-surface p-4" aria-label="Work on this finding">
      <div>
        <h2 className="text-[14px] font-semibold text-ink-primary">Work on this finding</h2>
        <p className="text-[12px] text-ink-secondary">
          {h?.assignee_id ? `Assigned to ${h.assignee_id}${h.due_date ? `, due ${h.due_date}` : ''}. ` : 'Not assigned. '}
          {h?.latest_status ? <>Last check: <span className={statusTone(h.latest_status)}>{words(h.latest_status)}</span>.</> : 'Not re-tested yet.'}
        </p>
      </div>
      {history.error ? <ErrorState error={history.error} /> : null}
      <AssignForm key={h ? 'loaded' : 'loading'} auditId={auditId} fid={fid} current={h ?? null} onDone={() => void qc.invalidateQueries({ queryKey: histKey })} />
      <VerifyForm auditId={auditId} finding={finding} fid={fid} onDone={() => void qc.invalidateQueries({ queryKey: histKey })} />
      {h && h.retest_history.length ? <History items={h.retest_history} /> : null}
      <TicketForm finding={finding} fid={fid} />
    </div>
  );
}

function AssignForm({ auditId, fid, current, onDone }: { auditId: string; fid: string; current: RetestHistory | null; onDone: () => void }) {
  const [assignee, setAssignee] = useState(current?.assignee_id ?? '');
  const [due, setDue] = useState(current?.due_date?.slice(0, 10) ?? '');
  const [notes, setNotes] = useState('');
  const assign = useMutation({
    mutationFn: () =>
      api.post(`/remediation/findings/${encodeURIComponent(auditId)}/${encodeURIComponent(fid)}/assign`, {
        assignee_id: assignee.trim(),
        due_date: due || undefined,
        notes: notes.trim() || undefined,
      }),
    onSuccess: onDone,
  });
  return (
    <Section title="Assign">
      <form
        className="grid grid-cols-1 gap-2 sm:grid-cols-[1fr_150px]"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          assign.mutate();
        }}
      >
        <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
          Owner
          <input className={input} value={assignee} onChange={(e) => setAssignee(e.target.value)} placeholder="Name or email" required />
        </label>
        <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
          Due
          <input className={input} type="date" value={due} onChange={(e) => setDue(e.target.value)} />
        </label>
        <label className="flex flex-col gap-1 text-[12px] text-ink-secondary sm:col-span-2">
          Note (optional)
          <input className={input} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </label>
        <div className="flex items-center gap-2 sm:col-span-2">
          <button type="submit" className={btnQuiet} disabled={assign.isPending || !assignee.trim()}>
            {assign.isPending ? 'Saving…' : 'Save assignment'}
          </button>
          {assign.isSuccess ? <span className="text-[12px] text-status-ok">Saved, and copied to linked patches</span> : null}
        </div>
      </form>
      {assign.error ? <ErrorState error={assign.error} /> : null}
    </Section>
  );
}

function VerifyForm({ auditId, finding, fid, onDone }: { auditId: string; finding: ForensicFinding; fid: string; onDone: () => void }) {
  const [url, setUrl] = useState(finding.url ?? finding.affected_urls?.[0] ?? '');
  const verify = useMutation({
    mutationFn: () =>
      api.post<VerificationReport>('/remediation/verify-finding', {
        finding_id: fid,
        analysis_id: auditId,
        target_url: url.trim() || undefined,
      }),
    onSuccess: onDone,
  });
  const r = verify.data;
  return (
    <Section title="Verify the fix">
      <p className="text-[12px] text-ink-secondary">Re-crawls the page now, re-runs the check that found this problem and compares before with after.</p>
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          verify.mutate();
        }}
      >
        <label className="flex min-w-[240px] flex-1 flex-col gap-1 text-[12px] text-ink-secondary">
          Page to check (defaults to where the problem was found)
          <input className={input} type="url" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://…" />
        </label>
        <button type="submit" className={btn} disabled={verify.isPending}>
          {verify.isPending ? 'Checking…' : 'Run check'}
        </button>
      </form>
      {verify.error ? <ErrorState error={verify.error} /> : null}
      {r ? (
        <div className="space-y-2 rounded-control border border-line-subtle bg-canvas p-3 text-[13px]">
          <p>
            <span className={cn('font-medium', statusTone(r.status))}>{words(r.status)}</span>
            <span className="text-ink-muted"> · {r.passed_checks_count}/{r.total_checks_count} checks passed · {r.target_url}</span>
          </p>
          <ul className="space-y-1">
            {r.checks.map((c, i) => (
              <li key={i} className="flex gap-2">
                <span className={c.passed ? 'text-status-ok' : 'text-status-failed'}>{c.passed ? 'Pass' : 'Fail'}</span>
                <span className="text-ink-primary">{c.name}</span>
                <span className="text-ink-muted">{c.detail}</span>
              </li>
            ))}
          </ul>
          <dl className="grid grid-cols-[150px_1fr] gap-x-3 gap-y-0.5 text-[12px]">
            <dt className="text-ink-muted">Technical</dt><dd>{words(r.technical_verification)}</dd>
            <dt className="text-ink-muted">Search / AI visibility</dt><dd>{words(r.visibility_verification)}</dd>
            <dt className="text-ink-muted">Business result</dt><dd>{words(r.business_verification)}</dd>
          </dl>
          <p className="text-[12px] text-ink-muted">{r.verification_scope_note}</p>
        </div>
      ) : null}
    </Section>
  );
}

function History({ items }: { items: RetestHistory['retest_history'] }) {
  const sorted = [...items].sort((a, b) => String(b.verified_at ?? b.timestamp ?? '').localeCompare(String(a.verified_at ?? a.timestamp ?? '')));
  return (
    <Section title={`Earlier checks (${items.length})`}>
      <ul className="divide-y divide-line-subtle rounded-control border border-line-subtle text-[12px]">
        {sorted.slice(0, 10).map((it, i) => {
          const at = it.verified_at ?? it.timestamp;
          return (
            <li key={i} className="flex flex-wrap gap-x-3 px-3 py-1.5">
              <span className="text-ink-muted">{at ? new Date(at).toLocaleString() : 'Unknown time'}</span>
              <span className={statusTone(it.status)}>{words(it.status)}</span>
              {it.total_checks_count ? <span className="tabular-nums text-ink-muted">{it.passed_checks_count}/{it.total_checks_count} checks</span> : null}
              {it.target_url ? <span className="truncate text-ink-muted">{it.target_url}</span> : null}
            </li>
          );
        })}
      </ul>
    </Section>
  );
}

function TicketForm({ finding, fid }: { finding: ForensicFinding; fid: string }) {
  const [tracker, setTracker] = useState<'jira' | 'linear'>('jira');
  const [project, setProject] = useState('');
  const [copied, setCopied] = useState(false);
  const make = useMutation({
    mutationFn: () =>
      api.post<TicketPreview>(`/remediation/${tracker}/create-issue`, {
        project_key: project.trim() || 'WEB',
        finding_id: fid,
        title: finding.title,
        severity: String(finding.severity ?? 'medium'),
        impact_explanation: finding.why_it_matters ?? finding.impact ?? finding.title,
        remediation_advice: finding.recommended_solution ?? (finding.implementation_steps ?? []).join('\n') ?? '',
        suggested_patch: finding.code_patch ?? undefined,
      }),
  });
  const t = make.data;
  const text = t ? `${t.summary ?? t.title ?? ''}\n\n${t.description}` : '';
  return (
    <Section title="Ticket for your tracker">
      <p className="text-[12px] text-ink-secondary">Builds the ticket text from this finding. Dristik does not post it; copy it into Jira or Linear.</p>
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          setCopied(false);
          make.mutate();
        }}
      >
        <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
          Tracker
          <select className={input} value={tracker} onChange={(e) => setTracker(e.target.value as 'jira' | 'linear')}>
            <option value="jira">Jira</option>
            <option value="linear">Linear</option>
          </select>
        </label>
        <label className="flex w-32 flex-col gap-1 text-[12px] text-ink-secondary">
          Project key
          <input className={input} value={project} onChange={(e) => setProject(e.target.value)} placeholder="WEB" />
        </label>
        <button type="submit" className={btnQuiet} disabled={make.isPending}>
          {make.isPending ? 'Building…' : 'Build ticket'}
        </button>
      </form>
      {make.error ? <ErrorState error={make.error} /> : null}
      {t ? (
        <div className="rounded-control border border-line-subtle bg-canvas">
          <div className="flex items-center justify-between border-b border-line-subtle px-3 py-1.5 text-[12px] text-ink-muted">
            <span>Priority {String(t.priority ?? '—')}</span>
            <button
              type="button"
              className="inline-flex items-center gap-1 text-accent hover:underline"
              onClick={() => {
                void navigator.clipboard?.writeText(text);
                setCopied(true);
              }}
            >
              {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
              {copied ? 'Copied' : 'Copy'}
            </button>
          </div>
          <pre className="max-h-64 overflow-auto whitespace-pre-wrap p-3 font-mono text-[12px] text-ink-primary">{text}</pre>
        </div>
      ) : null}
    </Section>
  );
}
