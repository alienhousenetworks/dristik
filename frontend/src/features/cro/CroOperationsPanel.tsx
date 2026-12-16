import { useEffect, useState, type FormEvent, type ReactNode } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, API_BASE } from '@/api/client';
import { cn } from '@/lib/cn';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';

/**
 * Everything around one CRO audit that a team sets up and operates: conversion goals and whether
 * analytics really fires them, the business profile, segment and channel results, live browser
 * checks, client reports, monitoring and the permission to submit forms in a test environment.
 */

interface Goal {
  goal_id: string;
  profile_id?: string | null;
  name: string;
  goal_type: string;
  target_action: string;
  analytics_event_name?: string | null;
  required_event_params: string[];
  value_per_conversion?: number | null;
  validation_status: string;
  validation_notes?: string | null;
}
interface AnalyticsEvent {
  event_name: string;
  observed_parameters: string[];
  event_count?: number | null;
}
interface BrowserTest {
  test_id: string;
  url: string;
  scenario: string;
  viewport_name: string;
  execution_mode: string;
  passed?: boolean | null;
  result_status: string;
  console_errors: string[];
  observations: string[];
}
interface MonitoringSchedule {
  schedule_id: string;
  domain: string;
  cadence: string;
  active: boolean;
  last_run_at?: string | null;
  target_urls: string[];
}
interface MonitoringAlert {
  alert_id: string;
  title: string;
  description: string;
  severity: string;
  suggested_action: string;
  created_at?: string;
}
interface Authorization {
  authorization_id: string;
  domain: string;
  status: string;
  journeys: string[];
  expires_at: string;
  created_by: string;
  note?: string | null;
}

const input = 'w-full rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[13px] text-ink-primary';
const btn = 'rounded-control bg-accent px-3 py-1.5 text-[13px] font-medium text-white hover:bg-accent-hover disabled:opacity-50';
const btnQuiet = 'rounded-control border border-line-subtle px-3 py-1.5 text-[13px] text-ink-primary hover:bg-elevated disabled:opacity-50';
const words = (s: string) => s.replace(/_/g, ' ').toLowerCase();
const list = (s: string) => s.split(',').map((x) => x.trim()).filter(Boolean);

function Card({ title, help, children, className }: { title: string; help?: string; children: ReactNode; className?: string }) {
  return (
    <section className={cn('rounded-card border border-line-subtle bg-surface p-5', className)} aria-label={title}>
      <h2 className="text-[14px] font-semibold text-ink-primary">{title}</h2>
      {help ? <p className="text-[12px] text-ink-secondary">{help}</p> : null}
      <div className="mt-3 space-y-3">{children}</div>
    </section>
  );
}

export function CroOperationsPanel({ auditId, domain, targetUrl }: { auditId: string; domain: string; targetUrl: string }) {
  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
      <Goals auditId={auditId} />
      <Segments auditId={auditId} />
      <BrowserTests auditId={auditId} targetUrl={targetUrl} />
      <Reports auditId={auditId} />
      <Monitoring domain={domain} targetUrl={targetUrl} />
      <TestPermissions domain={domain} />
    </div>
  );
}

// ------------------------------------------------------------------ goals + profile

function Goals({ auditId }: { auditId: string }) {
  const qc = useQueryClient();
  const key = ['cro', 'audit', auditId, 'goals'];
  const goals = useQuery({ queryKey: key, queryFn: () => api.get<{ items: Goal[] }>(`/cro/audits/${auditId}/goals`) });
  const events = useQuery({
    queryKey: ['cro', 'analytics-events', auditId],
    queryFn: () => api.get<{ items: AnalyticsEvent[] }>('/cro/analytics/events', { audit_id: auditId }),
    retry: false,
  });
  const validate = useMutation({
    mutationFn: (goalId: string) => {
      const ev = events.data?.items ?? [];
      return api.post<Goal>(`/cro/goals/${encodeURIComponent(goalId)}/validate`, {
        observed_event_names: ev.map((e) => e.event_name),
        observed_parameters: Array.from(new Set(ev.flatMap((e) => e.observed_parameters))),
      });
    },
    onSuccess: () => void qc.invalidateQueries({ queryKey: key }),
  });
  const items = goals.data?.items ?? [];
  const profileId = items.find((g) => g.profile_id)?.profile_id ?? null;
  return (
    <Card title="Conversion goals" help="What counts as a conversion, and whether your analytics actually records it.">
      {goals.isLoading ? <LoadingSkeleton rows={2} /> : null}
      {goals.error ? <ErrorState error={goals.error} /> : null}
      {items.length === 0 && goals.data ? <p className="text-[13px] text-ink-secondary">No goals defined for this audit.</p> : null}
      <ul className="divide-y divide-line-subtle text-[13px]">
        {items.map((g) => (
          <li key={g.goal_id} className="flex flex-wrap items-baseline gap-x-3 gap-y-1 py-2">
            <span className="font-medium text-ink-primary">{g.name}</span>
            <span className="text-[12px] text-ink-muted">{g.goal_type}{g.analytics_event_name ? ` · event ${g.analytics_event_name}` : ' · no analytics event'}</span>
            <span className={cn('ml-auto text-[12px]', g.validation_status === 'verified' ? 'text-status-ok' : g.validation_status === 'failed' ? 'text-status-failed' : 'text-ink-secondary')}>
              {g.validation_status === 'verified' ? 'Tracking confirmed' : g.validation_status === 'failed' ? 'Tracking broken' : g.validation_status === 'unavailable' ? 'No analytics data' : 'Not checked'}
            </span>
            <button type="button" className="text-[12px] text-accent hover:underline disabled:opacity-50" disabled={validate.isPending || !g.analytics_event_name} onClick={() => validate.mutate(g.goal_id)}>
              Check tracking
            </button>
            {g.validation_notes ? <p className="w-full text-[12px] text-ink-muted">{g.validation_notes}</p> : null}
          </li>
        ))}
      </ul>
      {events.data ? <p className="text-[12px] text-ink-muted">Checked against {events.data.items.length} analytics events recorded for this audit.</p> : null}
      {validate.error ? <ErrorState error={validate.error} /> : null}
      <AddGoal auditId={auditId} profileId={profileId} onDone={() => void qc.invalidateQueries({ queryKey: key })} />
      {profileId ? <BusinessProfile profileId={profileId} /> : null}
    </Card>
  );
}

function AddGoal({ auditId, profileId, onDone }: { auditId: string; profileId: string | null; onDone: () => void }) {
  const [f, setF] = useState({ name: '', target_action: '', goal_type: 'primary', event: '', params: '', value: '' });
  const add = useMutation({
    mutationFn: () =>
      api.post('/cro/goals/create', {
        audit_id: auditId,
        profile_id: profileId ?? undefined,
        name: f.name.trim(),
        goal_type: f.goal_type,
        target_action: f.target_action.trim(),
        analytics_event_name: f.event.trim() || undefined,
        required_event_params: list(f.params),
        value_per_conversion: f.value ? Number(f.value) : undefined,
      }),
    onSuccess: () => {
      setF({ name: '', target_action: '', goal_type: 'primary', event: '', params: '', value: '' });
      onDone();
    },
  });
  return (
    <details className="rounded-control border border-line-subtle p-3 text-[13px]">
      <summary className="cursor-pointer font-medium text-ink-primary">Add a goal</summary>
      <form
        className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          add.mutate();
        }}
      >
        <input className={input} aria-label="Goal name" placeholder="Name, e.g. Demo request" required value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
        <input className={input} aria-label="Action" placeholder="Action, e.g. submits the demo form" required value={f.target_action} onChange={(e) => setF({ ...f, target_action: e.target.value })} />
        <select className={input} aria-label="Goal type" value={f.goal_type} onChange={(e) => setF({ ...f, goal_type: e.target.value })}>
          <option value="primary">Primary</option>
          <option value="secondary">Secondary</option>
          <option value="micro">Micro</option>
        </select>
        <input className={input} aria-label="Analytics event" placeholder="Analytics event name, e.g. generate_lead" value={f.event} onChange={(e) => setF({ ...f, event: e.target.value })} />
        <input className={input} aria-label="Required parameters" placeholder="Required parameters, comma separated" value={f.params} onChange={(e) => setF({ ...f, params: e.target.value })} />
        <input className={input} aria-label="Value per conversion" placeholder="Value per conversion" inputMode="decimal" value={f.value} onChange={(e) => setF({ ...f, value: e.target.value })} />
        <div className="sm:col-span-2">
          <button type="submit" className={btnQuiet} disabled={add.isPending}>{add.isPending ? 'Saving…' : 'Save goal'}</button>
        </div>
      </form>
      {add.error ? <ErrorState error={add.error} /> : null}
    </details>
  );
}

interface Profile {
  profile_id: string;
  domain: string;
  website_url: string;
  business_name?: string | null;
  business_type?: string | null;
  target_customers?: string | null;
  primary_conversion?: string | null;
  average_order_value?: number | null;
  currency?: string | null;
}

function BusinessProfile({ profileId }: { profileId: string }) {
  const q = useQuery({ queryKey: ['cro', 'profile', profileId], queryFn: () => api.get<Profile>(`/cro/business-profiles/${encodeURIComponent(profileId)}`), retry: false });
  const [f, setF] = useState<Record<string, string>>({});
  useEffect(() => {
    if (q.data) {
      setF({
        business_name: q.data.business_name ?? '',
        business_type: q.data.business_type ?? '',
        target_customers: q.data.target_customers ?? '',
        primary_conversion: q.data.primary_conversion ?? '',
        average_order_value: q.data.average_order_value != null ? String(q.data.average_order_value) : '',
        currency: q.data.currency ?? '',
      });
    }
  }, [q.data]);
  const save = useMutation({
    mutationFn: () =>
      api.put(`/cro/business-profiles/${encodeURIComponent(profileId)}/update`, {
        domain: q.data?.domain,
        website_url: q.data?.website_url,
        ...Object.fromEntries(Object.entries(f).filter(([, v]) => v !== '')),
        average_order_value: f.average_order_value ? Number(f.average_order_value) : undefined,
      }),
    onSuccess: () => void q.refetch(),
  });
  const fields: [string, string][] = [
    ['business_name', 'Business name'],
    ['business_type', 'Business type'],
    ['target_customers', 'Target customers'],
    ['primary_conversion', 'Primary conversion'],
    ['average_order_value', 'Average order value'],
    ['currency', 'Currency'],
  ];
  return (
    <details className="rounded-control border border-line-subtle p-3 text-[13px]">
      <summary className="cursor-pointer font-medium text-ink-primary">Business profile</summary>
      <p className="mt-1 text-[12px] text-ink-muted">Goals and revenue estimates are built from these answers. Correct them if the audit guessed wrong.</p>
      {q.error ? <ErrorState error={q.error} /> : null}
      <form
        className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        {fields.map(([k, label]) => (
          <label key={k} className="flex flex-col gap-1 text-[12px] text-ink-secondary">
            {label}
            <input className={input} value={f[k] ?? ''} onChange={(e) => setF({ ...f, [k]: e.target.value })} />
          </label>
        ))}
        <div className="flex items-center gap-2 sm:col-span-2">
          <button type="submit" className={btnQuiet} disabled={save.isPending || !q.data}>{save.isPending ? 'Saving…' : 'Save profile'}</button>
          {save.isSuccess ? <span className="text-[12px] text-status-ok">Saved</span> : null}
        </div>
      </form>
      {save.error ? <ErrorState error={save.error} /> : null}
    </details>
  );
}

// ------------------------------------------------------------------ segments + attribution

function Status({ value }: { value: unknown }) {
  if (value && typeof value === 'object' && 'status' in (value as Record<string, unknown>) && Object.keys(value as object).length <= 2) {
    return <p className="text-[13px] text-ink-secondary">Not measured ({words(String((value as Record<string, unknown>).status))}). Connect analytics to see this.</p>;
  }
  if (!value || typeof value !== 'object') return <p className="text-[13px] text-ink-secondary">Not measured.</p>;
  const rows = Object.entries(value as Record<string, unknown>).filter(([k]) => k !== 'status');
  return (
    <dl className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-4 gap-y-1 text-[13px]">
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-ink-secondary">{words(k)}</dt>
          <dd className="text-right tabular-nums text-ink-primary">{typeof v === 'number' ? v.toLocaleString() : typeof v === 'object' ? JSON.stringify(v) : String(v ?? '—')}</dd>
        </div>
      ))}
    </dl>
  );
}

function Segments({ auditId }: { auditId: string }) {
  const [lift, setLift] = useState('');
  const seg = useQuery({ queryKey: ['cro', 'segments', auditId], queryFn: () => api.get<{ device_performance: unknown }>('/cro/analytics/segments', { audit_id: auditId }), retry: false });
  const attr = useQuery({
    queryKey: ['cro', 'attribution', auditId, lift],
    queryFn: () =>
      api.get<{ channel_attribution: unknown; crm_pipeline: unknown; custom_scenario_estimate?: unknown }>('/cro/analytics/attribution', {
        audit_id: auditId,
        hypothetical_lift_pct: lift ? Number(lift) : undefined,
      }),
    retry: false,
  });
  return (
    <Card title="Segments and channels" help="Measured results by device and channel, from connected analytics and CRM.">
      {seg.error ? <ErrorState error={seg.error} /> : null}
      <h3 className="text-[13px] font-medium text-ink-primary">By device</h3>
      {seg.data ? <Status value={seg.data.device_performance} /> : <LoadingSkeleton rows={1} />}
      <h3 className="text-[13px] font-medium text-ink-primary">By channel</h3>
      {attr.error ? <ErrorState error={attr.error} /> : null}
      {attr.data ? <Status value={attr.data.channel_attribution} /> : null}
      <h3 className="text-[13px] font-medium text-ink-primary">CRM pipeline</h3>
      {attr.data ? <Status value={attr.data.crm_pipeline} /> : null}
      <label className="flex items-center gap-2 text-[12px] text-ink-secondary">
        What if conversion rate rose by
        <input className="w-20 rounded-control border border-line-subtle bg-surface px-2 py-1 text-[13px]" inputMode="decimal" value={lift} onChange={(e) => setLift(e.target.value)} />%
      </label>
      {attr.data?.custom_scenario_estimate ? <Status value={attr.data.custom_scenario_estimate} /> : lift ? <p className="text-[12px] text-ink-muted">Needs a measured conversion rate and order value.</p> : null}
    </Card>
  );
}

// ------------------------------------------------------------------ browser tests

function BrowserTests({ auditId, targetUrl }: { auditId: string; targetUrl: string }) {
  const [url, setUrl] = useState(targetUrl);
  const [live, setLive] = useState(true);
  const run = useMutation({
    mutationFn: () => api.post<{ tests: BrowserTest[] }>('/cro/browser-tests/create', { audit_id: auditId, url, use_live_browser: live, safe_mode: true }),
  });
  const tests = run.data?.tests ?? [];
  return (
    <Card title="Browser check" help="Loads a page on desktop, tablet and mobile and tries its buttons, links and forms without submitting anything.">
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          run.mutate();
        }}
      >
        <label className="flex min-w-[220px] flex-1 flex-col gap-1 text-[12px] text-ink-secondary">
          Page
          <input className={input} type="url" required value={url} onChange={(e) => setUrl(e.target.value)} />
        </label>
        <label className="flex items-center gap-2 text-[12px] text-ink-secondary">
          <input type="checkbox" checked={live} onChange={(e) => setLive(e.target.checked)} /> Use a real browser
        </label>
        <button type="submit" className={btn} disabled={run.isPending}>{run.isPending ? 'Checking…' : 'Run check'}</button>
      </form>
      {run.error ? <ErrorState error={run.error} /> : null}
      {tests.length ? (
        <ul className="divide-y divide-line-subtle text-[13px]">
          {tests.map((t) => (
            <li key={t.test_id} className="py-2">
              <div className="flex flex-wrap gap-x-3">
                <span className="font-medium text-ink-primary">{words(t.scenario)}</span>
                <span className="text-ink-muted">{t.viewport_name}</span>
                <span className={cn('ml-auto', t.passed === true ? 'text-status-ok' : t.passed === false ? 'text-status-failed' : 'text-ink-secondary')}>{words(t.result_status)}</span>
              </div>
              {t.execution_mode !== 'playwright_live' ? <p className="text-[12px] text-ink-muted">Checked from the page source only; no browser was available.</p> : null}
              {t.console_errors.length ? <p className="text-[12px] text-status-failed">{t.console_errors.length} script errors: {t.console_errors.slice(0, 2).join('; ')}</p> : null}
              {t.observations.slice(0, 3).map((o, i) => <p key={i} className="text-[12px] text-ink-muted">{o}</p>)}
            </li>
          ))}
        </ul>
      ) : null}
    </Card>
  );
}

// ------------------------------------------------------------------ reports

function Reports({ auditId }: { auditId: string }) {
  const qc = useQueryClient();
  const key = ['cro', 'audit', auditId, 'reports-list'];
  const reports = useQuery({
    queryKey: key,
    queryFn: () => api.get<{ available_profiles: Record<string, { title: string; audience: string }>; items: { report_id: string; profile?: string; title?: string; format?: string; published_at?: string; qa_passed?: boolean }[] }>(`/cro/audits/${auditId}/reports`),
  });
  const profiles = Object.entries(reports.data?.available_profiles ?? {});
  const [profile, setProfile] = useState('');
  const [format, setFormat] = useState('pdf');
  const create = useMutation({
    mutationFn: () => api.post<{ download_url: string }>('/cro/reports/create', { audit_id: auditId, profile: profile || profiles[0]?.[0], format }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: key }),
  });
  return (
    <Card title="Client reports" help="A report written for one audience, from the CEO brief to the developer handbook.">
      {reports.error ? <ErrorState error={reports.error} /> : null}
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          create.mutate();
        }}
      >
        <label className="flex min-w-[200px] flex-1 flex-col gap-1 text-[12px] text-ink-secondary">
          Report for
          <select className={input} value={profile || profiles[0]?.[0] || ''} onChange={(e) => setProfile(e.target.value)}>
            {profiles.map(([k, p]) => (
              <option key={k} value={k}>{p.title} ({p.audience})</option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
          Format
          <select className={input} value={format} onChange={(e) => setFormat(e.target.value)}>
            <option value="pdf">PDF</option>
            <option value="html">Web page</option>
            <option value="json">JSON</option>
          </select>
        </label>
        <button type="submit" className={btn} disabled={create.isPending || profiles.length === 0}>{create.isPending ? 'Writing…' : 'Create report'}</button>
      </form>
      {create.error ? <ErrorState error={create.error} /> : null}
      <ul className="divide-y divide-line-subtle text-[13px]">
        {(reports.data?.items ?? []).map((r) => (
          <li key={r.report_id} className="flex flex-wrap gap-x-3 py-1.5">
            <span className="text-ink-primary">{r.title ?? r.profile ?? r.report_id}</span>
            <span className="text-ink-muted">{r.format}{r.published_at ? ` · ${new Date(r.published_at).toLocaleString()}` : ''}{r.qa_passed === false ? ' · failed quality checks' : ''}</span>
            <a className="ml-auto text-accent hover:underline" href={`${API_BASE}/cro/reports/${encodeURIComponent(r.report_id)}/download`}>Download</a>
          </li>
        ))}
      </ul>
    </Card>
  );
}

// ------------------------------------------------------------------ monitoring

function Monitoring({ domain, targetUrl }: { domain: string; targetUrl: string }) {
  const qc = useQueryClient();
  const sched = useQuery({ queryKey: ['cro', 'monitoring', domain], queryFn: () => api.get<{ items: MonitoringSchedule[] }>('/cro/monitoring/schedules', { domain }) });
  const alerts = useQuery({ queryKey: ['cro', 'alerts', domain], queryFn: () => api.get<{ items: MonitoringAlert[] }>('/cro/monitoring/alerts', { domain }) });
  const history = useQuery({ queryKey: ['cro', 'monitoring-history', domain], queryFn: () => api.get<{ audits: { audit_id: string; started_at?: string; status: string; overall_score?: number | null }[]; comparison_disclosure: string }>('/cro/monitoring/history', { domain, limit: 10 }) });
  const [cadence, setCadence] = useState('daily');
  const create = useMutation({
    mutationFn: () => api.post('/cro/monitoring/schedules', { domain, cadence, target_urls: [targetUrl] }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['cro', 'monitoring', domain] }),
  });
  const items = sched.data?.items ?? [];
  return (
    <Card title="Monitoring" help={`Watches ${domain} for broken forms, dead buttons, lost tracking and slower pages.`}>
      {sched.error ? <ErrorState error={sched.error} /> : null}
      {items.map((s) => (
        <p key={s.schedule_id} className="text-[13px] text-ink-secondary">
          {s.active ? 'Active' : 'Paused'}, {s.cadence}. Last run {s.last_run_at ? new Date(s.last_run_at).toLocaleString() : 'not yet'}.
        </p>
      ))}
      {items.length === 0 && sched.data ? (
        <div className="flex flex-wrap items-center gap-2">
          <select className="rounded-control border border-line-subtle bg-surface px-2 py-1 text-[13px]" aria-label="How often" value={cadence} onChange={(e) => setCadence(e.target.value)}>
            <option value="hourly">Every hour</option>
            <option value="daily">Every day</option>
            <option value="weekly">Every week</option>
          </select>
          <button type="button" className={btnQuiet} disabled={create.isPending} onClick={() => create.mutate()}>{create.isPending ? 'Starting…' : 'Start monitoring'}</button>
        </div>
      ) : null}
      {create.error ? <ErrorState error={create.error} /> : null}
      <h3 className="text-[13px] font-medium text-ink-primary">Alerts</h3>
      {alerts.error ? <ErrorState error={alerts.error} /> : null}
      {(alerts.data?.items ?? []).length === 0 && alerts.data ? <p className="text-[13px] text-ink-secondary">No alerts.</p> : null}
      <ul className="space-y-2 text-[13px]">
        {(alerts.data?.items ?? []).slice(0, 8).map((a) => (
          <li key={a.alert_id}>
            <span className={cn('mr-2 text-[12px]', ['critical', 'high'].includes(a.severity.toLowerCase()) ? 'text-status-failed' : 'text-status-degraded')}>{words(a.severity)}</span>
            <span className="font-medium text-ink-primary">{a.title}</span>
            <p className="text-[12px] text-ink-muted">{a.suggested_action || a.description}</p>
          </li>
        ))}
      </ul>
      {history.data?.audits.length ? (
        <>
          <h3 className="text-[13px] font-medium text-ink-primary">Recent CRO audits of this site</h3>
          <ul className="text-[12px] text-ink-secondary">
            {history.data.audits.map((a) => (
              <li key={a.audit_id}>{a.started_at ? new Date(a.started_at).toLocaleDateString() : a.audit_id} · {words(a.status)}{a.overall_score != null ? ` · ${Math.round(a.overall_score)}` : ''}</li>
            ))}
          </ul>
          <p className="text-[12px] text-ink-muted">{history.data.comparison_disclosure}</p>
        </>
      ) : null}
    </Card>
  );
}

// ------------------------------------------------------------------ live test permissions

const JOURNEYS: [string, string][] = [
  ['lead_forms', 'Lead forms'],
  ['booking', 'Booking'],
  ['login', 'Login'],
  ['checkout', 'Checkout'],
];

function TestPermissions({ domain }: { domain: string }) {
  const qc = useQueryClient();
  const key = ['cro', 'test-authorizations'];
  const q = useQuery({ queryKey: key, queryFn: () => api.get<{ authorizations: Authorization[] }>('/cro/test-authorizations'), retry: false });
  const [journeys, setJourneys] = useState<string[]>(['lead_forms']);
  const [endpoints, setEndpoints] = useState('');
  const [attest, setAttest] = useState(false);
  const [days, setDays] = useState('7');
  const [note, setNote] = useState('');
  const create = useMutation({
    mutationFn: () =>
      api.post('/cro/test-authorizations', {
        domain,
        journeys,
        sandbox_endpoints: endpoints.split(/\s+/).filter(Boolean),
        attest_test_environment: attest,
        valid_days: Number(days),
        note,
      }),
    onSuccess: () => {
      setAttest(false);
      void qc.invalidateQueries({ queryKey: key });
    },
  });
  const revoke = useMutation({
    mutationFn: (id: string) => api.delete(`/cro/test-authorizations/${encodeURIComponent(id)}`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: key }),
  });
  const mine = (q.data?.authorizations ?? []).filter((a) => a.domain.replace(/^www\./, '') === domain.replace(/^www\./, ''));
  return (
    <Card title="Permission to submit test forms" help="By default checks never submit forms. Allow it only against a test environment, for a limited time. Admins only.">
      {q.error ? <ErrorState error={q.error} /> : null}
      <ul className="divide-y divide-line-subtle text-[13px]">
        {mine.map((a) => (
          <li key={a.authorization_id} className="flex flex-wrap items-center gap-x-3 py-1.5">
            <span className={a.status === 'ACTIVE' ? 'text-status-ok' : 'text-ink-muted'}>{words(a.status)}</span>
            <span className="text-ink-primary">{a.journeys.map(words).join(', ')}</span>
            <span className="text-[12px] text-ink-muted">until {new Date(a.expires_at).toLocaleDateString()} · by {a.created_by}</span>
            {a.status === 'ACTIVE' ? (
              <button type="button" className="ml-auto text-[12px] text-ink-secondary hover:text-status-failed hover:underline" onClick={() => revoke.mutate(a.authorization_id)}>
                Revoke
              </button>
            ) : null}
          </li>
        ))}
      </ul>
      {revoke.error ? <ErrorState error={revoke.error} /> : null}
      <details className="rounded-control border border-line-subtle p-3 text-[13px]">
        <summary className="cursor-pointer font-medium text-ink-primary">Allow test submissions</summary>
        <form
          className="mt-2 space-y-2"
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            create.mutate();
          }}
        >
          <fieldset className="flex flex-wrap gap-3 text-[12px] text-ink-secondary">
            <legend className="sr-only">Journeys</legend>
            {JOURNEYS.map(([k, label]) => (
              <label key={k} className="flex items-center gap-1.5">
                <input type="checkbox" checked={journeys.includes(k)} onChange={(e) => setJourneys(e.target.checked ? [...journeys, k] : journeys.filter((j) => j !== k))} />
                {label}
              </label>
            ))}
          </fieldset>
          <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
            Test endpoints allowed to receive submissions (https, one per line)
            <textarea className={`${input} h-16 font-mono`} value={endpoints} onChange={(e) => setEndpoints(e.target.value)} />
          </label>
          <label className="flex items-center gap-2 text-[12px] text-ink-secondary">
            Valid for
            <input className="w-16 rounded-control border border-line-subtle bg-surface px-2 py-1 text-[13px]" inputMode="numeric" value={days} onChange={(e) => setDays(e.target.value)} />
            days
          </label>
          <input className={input} aria-label="Note" placeholder="Note (who approved, why)" value={note} onChange={(e) => setNote(e.target.value)} />
          <label className="flex items-start gap-2 text-[12px] text-ink-secondary">
            <input type="checkbox" className="mt-0.5" checked={attest} onChange={(e) => setAttest(e.target.checked)} />
            I confirm these endpoints are a test environment: no real customer, inbox or payment receives these submissions.
          </label>
          <button type="submit" className={btnQuiet} disabled={!attest || journeys.length === 0 || create.isPending}>{create.isPending ? 'Saving…' : 'Allow'}</button>
        </form>
        {create.error ? <ErrorState error={create.error} /> : null}
      </details>
    </Card>
  );
}
