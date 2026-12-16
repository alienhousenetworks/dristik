import { useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, API_BASE } from '@/api/client';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { Card, Pill } from './GeoSectionLayout';
import type { GeoAudit } from './geoTypes';

/** Client reports for one GEO audit, plus its consolidated fix plan and cancelling a running audit. */

interface GeoReport {
  report_id: string;
  profile: string;
  format: string;
  title: string;
  qa_passed: boolean;
  publication_status: string;
  sections_omitted: { section?: string; reason?: string }[];
  created_at?: string;
}
interface Profile {
  title: string;
  audience: string;
}
interface Pack {
  executive_summary: string;
  root_cause_groups: { root_cause?: string; finding_ids?: string[] }[];
  tasks: { task_id: string; title: string; owner?: string; priority?: string; status?: string }[];
  remaining_risks: { risk?: string; description?: string }[];
}

export function GeoReportsPanel({ audit }: { audit: GeoAudit }) {
  const qc = useQueryClient();
  const key = ['geo', 'reports', audit.audit_id];
  const q = useQuery({ queryKey: key, queryFn: () => api.get<{ reports: GeoReport[]; profiles: Record<string, Profile> }>(`/geo/audits/${audit.audit_id}/reports`) });
  const profiles = Object.entries(q.data?.profiles ?? {});
  const [profile, setProfile] = useState('');
  const [format, setFormat] = useState('pdf');
  const gen = useMutation({
    mutationFn: () => api.post('/geo/reports/generate', { audit_id: audit.audit_id, profile: profile || profiles[0]?.[0], format }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: key }),
  });
  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
      <Card title="Client reports">
        <p className="text-[12px] text-ink-secondary">Each report is written for one reader. Sections without enough evidence are left out and listed, not filled in.</p>
        {q.isLoading ? <LoadingSkeleton rows={2} /> : null}
        {q.error ? <ErrorState error={q.error} /> : null}
        <form
          className="mt-2 flex flex-wrap items-end gap-2"
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            gen.mutate();
          }}
        >
          <label className="flex min-w-[200px] flex-1 flex-col gap-1 text-[12px] text-ink-secondary">
            Report for
            <select className="rounded-control border border-line-subtle bg-surface px-2 py-1.5 text-[13px]" value={profile || profiles[0]?.[0] || ''} onChange={(e) => setProfile(e.target.value)}>
              {profiles.map(([k, p]) => <option key={k} value={k}>{p.title} ({p.audience})</option>)}
            </select>
          </label>
          <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
            Format
            <select className="rounded-control border border-line-subtle bg-surface px-2 py-1.5 text-[13px]" value={format} onChange={(e) => setFormat(e.target.value)}>
              <option value="pdf">PDF</option>
              <option value="html">Web page</option>
              <option value="json">JSON</option>
            </select>
          </label>
          <button type="submit" className="rounded-control bg-accent px-3 py-1.5 text-[13px] font-medium text-white hover:bg-accent-hover disabled:opacity-50" disabled={gen.isPending || profiles.length === 0}>
            {gen.isPending ? 'Writing…' : 'Create report'}
          </button>
        </form>
        {gen.error ? <ErrorState error={gen.error} /> : null}
        <ul className="mt-3 divide-y divide-line-subtle text-[13px]">
          {(q.data?.reports ?? []).map((r) => (
            <li key={r.report_id} className="py-1.5">
              <div className="flex flex-wrap items-center gap-x-3">
                <span className="text-ink-primary">{r.title || r.profile}</span>
                <span className="text-[12px] text-ink-muted">{r.format}</span>
                <Pill tone={r.qa_passed ? 'good' : 'warn'}>{r.qa_passed ? 'Checks passed' : 'Checks failed'}</Pill>
                <a className="ml-auto text-accent hover:underline" href={`${API_BASE}/geo/reports/${encodeURIComponent(r.report_id)}/download`}>Download</a>
              </div>
              {r.sections_omitted.length ? <p className="text-[12px] text-ink-muted">{r.sections_omitted.length} sections left out for lack of evidence.</p> : null}
            </li>
          ))}
        </ul>
      </Card>
      <FixPlan auditId={audit.audit_id} />
    </div>
  );
}

function FixPlan({ auditId }: { auditId: string }) {
  const q = useQuery({ queryKey: ['geo', 'remediation', auditId], queryFn: () => api.get<{ remediation_pack: Pack | null; verifications: unknown[] }>(`/geo/audits/${auditId}/remediation`) });
  const pack = q.data?.remediation_pack;
  return (
    <Card title="Fix plan">
      {q.isLoading ? <LoadingSkeleton rows={3} /> : null}
      {q.error ? <ErrorState error={q.error} /> : null}
      {q.data && !pack ? <p className="text-[13px] text-ink-secondary">This audit did not produce a fix plan.</p> : null}
      {pack ? (
        <div className="space-y-3 text-[13px]">
          {pack.executive_summary ? <p className="text-ink-secondary">{pack.executive_summary}</p> : null}
          {pack.root_cause_groups.length ? (
            <div>
              <h3 className="font-medium text-ink-primary">Root causes</h3>
              <ul className="list-disc pl-5 text-ink-secondary">
                {pack.root_cause_groups.slice(0, 8).map((g, i) => (
                  <li key={i}>{g.root_cause}{g.finding_ids?.length ? ` (${g.finding_ids.length} findings)` : ''}</li>
                ))}
              </ul>
            </div>
          ) : null}
          <div>
            <h3 className="font-medium text-ink-primary">{pack.tasks.length} tasks</h3>
            <ul className="divide-y divide-line-subtle">
              {pack.tasks.slice(0, 12).map((t) => (
                <li key={t.task_id} className="flex flex-wrap gap-x-3 py-1">
                  <span className="text-ink-primary">{t.title}</span>
                  <span className="ml-auto text-[12px] text-ink-muted">{[t.owner, t.priority, t.status].filter(Boolean).join(' · ')}</span>
                </li>
              ))}
            </ul>
          </div>
          {pack.remaining_risks.length ? <p className="text-[12px] text-status-degraded">{pack.remaining_risks.length} risks remain after these fixes.</p> : null}
        </div>
      ) : null}
    </Card>
  );
}

/** Stop a GEO audit that is still asking AI platforms questions. */
export function GeoCancelAudit({ audit, onDone }: { audit: GeoAudit; onDone: () => void }) {
  const [confirm, setConfirm] = useState(false);
  const cancel = useMutation({ mutationFn: () => api.post(`/geo/audits/${audit.audit_id}/cancel`), onSuccess: onDone });
  if (!['queued', 'running'].includes(String(audit.status ?? '').toLowerCase())) return null;
  return (
    <span className="inline-flex items-center gap-2">
      {confirm ? (
        <>
          <span className="text-ink-secondary">Stop this audit? Answers collected so far are kept.</span>
          <button type="button" className="text-status-failed hover:underline" disabled={cancel.isPending} onClick={() => cancel.mutate()}>Stop</button>
          <button type="button" className="text-ink-secondary hover:underline" onClick={() => setConfirm(false)}>Keep running</button>
        </>
      ) : (
        <button type="button" className="text-ink-secondary hover:underline" onClick={() => setConfirm(true)}>Cancel audit</button>
      )}
      {cancel.error ? <span className="text-status-failed">{cancel.error instanceof Error ? cancel.error.message : 'Could not cancel.'}</span> : null}
    </span>
  );
}
