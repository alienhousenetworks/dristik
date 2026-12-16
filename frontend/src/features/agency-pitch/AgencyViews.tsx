import { useState } from 'react';
import { API_BASE } from '@/api/client';
import { Card, Empty, Th, Td, Tile, input, sel, btn, primary, link } from '@/features/brand-vault/ui';
import { cn } from '@/lib/cn';
import {
  JOB_CAPS, JOB_LABELS, errText, shareUrl, useBranding, useCancelJob, useConversions, useConvert, useCreatePitch, useCreateReport, useExpire, useOverview,
  usePitch, usePitches, useReport, useReportPreview, useRevoke, useRotate, useSetBranding, useSetCaps, useSetMode, useStartJob, useUpdatePrompts,
  type Branding, type JobKind, type Overview, type PitchDetail, type PitchStatus, type QuotaKey, type ReportDetail,
} from './api';
import { BrandFooter, BrandHeader, Legend, Sections } from './ReportView';

export interface AViewProps { focus: string | null; open: (pitch: string | null, view?: string) => void }

const STATUS_TONE: Record<string, string> = {
  ACTIVE: 'bg-status-ok-bg text-status-ok', CONVERTED: 'bg-status-info-bg text-status-info', EXPIRED: 'bg-status-degraded-bg text-status-degraded',
  PURGED: 'bg-elevated text-ink-muted', succeeded: 'bg-status-ok-bg text-status-ok', running: 'bg-status-info-bg text-status-info',
  queued: 'bg-elevated text-ink-secondary', failed: 'bg-status-failed-bg text-status-failed', cancelled: 'bg-elevated text-ink-muted',
};
export function Status({ value }: { value: string }) {
  return <span className={cn('inline-block rounded px-1.5 py-0.5 text-[10px] font-semibold', STATUS_TONE[value] ?? 'bg-elevated')}>{value.toLowerCase()}</span>;
}
function Err({ e }: { e: unknown }) {
  return e ? <p role="alert" className="text-[12px] text-severity-critical">{errText(e)}</p> : null;
}
const date = (s: string | null | undefined) => (s ? new Date(s).toLocaleString() : '—');
const money = (v: number | null | undefined) => (v === null || v === undefined ? '—' : `$${v.toFixed(2)}`);

function NeedsAgency({ ov }: { ov: Overview | undefined }) {
  if (!ov || ov.agency.mode === 'AGENCY') return null;
  return (
    <p role="status" className="rounded border border-status-degraded bg-status-degraded-bg p-2 text-[12px] text-status-degraded">
      This organisation is in STANDARD mode. An organisation admin can turn on agency mode under White-Label Settings to create pitch workspaces.
    </p>
  );
}

function PitchPicker({ focus, open, view, filter }: AViewProps & { view: string; filter?: PitchStatus[] }) {
  const q = usePitches();
  const rows = (q.data ?? []).filter((p) => !filter || filter.includes(p.status));
  return (
    <label className="flex items-center gap-2 text-[12px]">
      Prospect
      <select aria-label="Prospect" className={sel} value={focus ?? ''} onChange={(e) => open(e.target.value || null, view)}>
        <option value="">Choose a prospect…</option>
        {rows.map((p) => <option key={p.pitch_id} value={p.pitch_id}>{p.prospect_name} ({p.status.toLowerCase()})</option>)}
      </select>
    </label>
  );
}

// ------------------------------------------------------------------------------ 1. Agency Dashboard
export function DashboardView({ open }: AViewProps) {
  const q = useOverview();
  if (q.isLoading) return <p className="text-[12px] text-ink-muted">Loading…</p>;
  if (q.error || !q.data) return <Err e={q.error} />;
  const d = q.data;
  return (
    <div className="space-y-4">
      <NeedsAgency ov={d} />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        <Tile label="Active pitches" value={d.active} sub={`limit ${d.agency.caps.max_active_pitches}`} />
        <Tile label="Running analyses" value={d.running_jobs} />
        <Tile label="Estimated API cost" value={money(d.estimated_cost_usd)} sub="all pitches, estimate" />
        <Tile label="Report views" value={d.report_views} />
        <Tile label="Conversion rate" value={d.conversion.conversion_rate === null ? 'n/a' : `${d.conversion.conversion_rate}%`}
          sub={`${d.conversion.converted} converted of ${d.conversion.pitches}`} />
      </div>
      {d.expiring_soon.length > 0 && (
        <Card title="Expiring within two days">
          <ul className="space-y-1 text-[12px]">
            {d.expiring_soon.map((p) => (
              <li key={p.pitch_id}><button type="button" className={link} onClick={() => open(p.pitch_id, 'prospects')}>{p.prospect_name}</button> — expires {date(p.expires_at)}</li>
            ))}
          </ul>
        </Card>
      )}
      <Card title="Recent pitch workspaces" actions={d.agency.mode === 'AGENCY' && <button type="button" className={primary} onClick={() => open(null, 'create')}>New pitch</button>}>
        {d.recent.length === 0 ? <Empty>No pitch workspaces yet.</Empty> : (
          <table className="w-full text-[12px]">
            <thead><tr><Th>Prospect</Th><Th>Status</Th><Th>Days left</Th><Th>Cost (est.)</Th><Th>Pages</Th><Th>Reports</Th></tr></thead>
            <tbody>
              {d.recent.map((p) => (
                <tr key={p.pitch_id}>
                  <Td><button type="button" className={link} onClick={() => open(p.pitch_id, 'prospects')}>{p.prospect_name}</button><div className="text-ink-muted">{p.website}</div></Td>
                  <Td><Status value={p.status} /></Td><Td>{p.status === 'ACTIVE' ? p.days_left : '—'}</Td>
                  <Td>{money(p.usage_summary?.cost_usd)}</Td><Td>{p.usage_summary?.pages ?? 0}</Td><Td>{p.usage_summary?.reports ?? 0}</Td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ 2. Pitch Workspace Creation
const lines = (s: string) => s.split('\n').map((x) => x.trim()).filter(Boolean);

export function CreateView({ open }: AViewProps) {
  const ov = useOverview();
  const create = useCreatePitch();
  const [f, setF] = useState({ prospect_name: '', website: '', contact_name: '', contact_email: '', notes: '', country: 'US', prompts: '', competitors: '' });
  const [caps, setCaps] = useState<string[]>(['ai_visibility', 'competitor_visibility', 'seo_audit']);
  const [engines, setEngines] = useState<string[]>([]);
  const [quotas, setQuotas] = useState<Partial<Record<QuotaKey, number>>>({});
  if (ov.isLoading) return <p className="text-[12px] text-ink-muted">Loading…</p>;
  if (!ov.data) return <Err e={ov.error} />;
  const { catalog, agency } = ov.data;
  const limits = agency.caps;
  const toggle = (list: string[], v: string) => (list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);
  const prompts = lines(f.prompts);
  const engineCount = engines.length;
  const answers = caps.includes('ai_visibility') ? prompts.length * engineCount : 0;
  const keys = Object.keys(catalog.quota_labels) as QuotaKey[];
  const submit = () => create.mutate({ ...f, prompts, competitors: lines(f.competitors), capabilities: caps, engines, quotas },
    { onSuccess: (p) => open(p.pitch_id, 'prospects') });
  return (
    <div className="space-y-4">
      <NeedsAgency ov={ov.data} />
      <Card title="Prospect">
        <div className="grid gap-2 md:grid-cols-2">
          {([['prospect_name', 'Company name'], ['website', 'Website'], ['contact_name', 'Contact name'], ['contact_email', 'Contact email']] as const).map(([k, l]) => (
            <label key={k} className="text-[12px]">{l}<input aria-label={l} className={input} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></label>
          ))}
          <label className="text-[12px]">Market (country)<input aria-label="Market" className={input} maxLength={2} value={f.country} onChange={(e) => setF({ ...f, country: e.target.value.toUpperCase() })} /></label>
          <label className="text-[12px]">Notes<input aria-label="Notes" className={input} value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} /></label>
        </div>
      </Card>
      <Card title="Permitted analyses">
        <div className="grid gap-2 md:grid-cols-2">
          {catalog.capabilities.map((c) => (
            <label key={c.key} className="flex gap-2 text-[12px]">
              <input type="checkbox" checked={caps.includes(c.key)} onChange={() => setCaps(toggle(caps, c.key))} aria-label={c.label} />
              <span><strong>{c.label}</strong> — {c.summary}{c.requires.length > 0 && <span className="text-ink-muted"> (needs {c.requires.join(', ').replace(/_/g, ' ')})</span>}</span>
            </label>
          ))}
        </div>
      </Card>
      {caps.includes('ai_visibility') && (
        <Card title="AI engines and prompts">
          <div className="mb-2 flex flex-wrap gap-3">
            {ov.data.engines.map((e) => (
              <label key={e.id} className={cn('flex items-center gap-1 text-[12px]', !e.configured && 'text-ink-muted')}>
                <input type="checkbox" aria-label={e.name} checked={engines.includes(e.id)} onChange={() => setEngines(toggle(engines, e.id))} />
                {e.name}{!e.configured && ' (not connected)'}
              </label>
            ))}
          </div>
          <div className="grid gap-2 md:grid-cols-2">
            <label className="text-[12px]">Buyer prompts (one per line)<textarea aria-label="Buyer prompts" rows={5} className={input} value={f.prompts} onChange={(e) => setF({ ...f, prompts: e.target.value })} /></label>
            <label className="text-[12px]">Competitor domains (one per line, up to 5)<textarea aria-label="Competitors" rows={5} className={input} value={f.competitors} onChange={(e) => setF({ ...f, competitors: e.target.value })} /></label>
          </div>
          <p className="mt-1 text-[11px] text-ink-muted">{prompts.length} prompts × {engineCount} engines = {answers} AI answers per run, about {money(answers * catalog.cost_per_answer_usd)} (estimate).</p>
        </Card>
      )}
      <Card title="Limits for this pitch">
        <div className="grid gap-2 md:grid-cols-4">
          {keys.map((k) => (
            <label key={k} className="text-[12px]">{catalog.quota_labels[k]}
              <input type="number" aria-label={catalog.quota_labels[k]} className={input} min={1} max={limits[k]} step={k === 'max_cost_usd' ? 0.5 : 1}
                placeholder={String(limits[k])} value={quotas[k] ?? ''} onChange={(e) => setQuotas({ ...quotas, [k]: e.target.value === '' ? undefined : Number(e.target.value) })} />
              <span className="text-[10px] text-ink-muted">agency limit {limits[k]}</span>
            </label>
          ))}
        </div>
        <p className="mt-2 text-[11px] text-ink-muted">The workspace expires after {catalog.duration_days} days. Empty fields use your agency limit.</p>
      </Card>
      <Err e={create.error} />
      <button type="button" className={primary} disabled={create.isPending || agency.mode !== 'AGENCY'} onClick={submit}>
        {create.isPending ? 'Creating…' : 'Create pitch workspace'}
      </button>
    </div>
  );
}

// ------------------------------------------------------------------------------ 3. Prospect Manager
export function ProspectsView(props: AViewProps) {
  const { focus, open } = props;
  const list = usePitches();
  if (!focus) {
    return (
      <Card title="Prospects">
        {list.isLoading ? <p className="text-[12px] text-ink-muted">Loading…</p> : !list.data?.length ? <Empty>No prospects yet. Create a pitch workspace first.</Empty> : (
          <table className="w-full text-[12px]">
            <thead><tr><Th>Prospect</Th><Th>Status</Th><Th>Analyses</Th><Th>Created</Th><Th>Expires</Th></tr></thead>
            <tbody>
              {list.data.map((p) => (
                <tr key={p.pitch_id}>
                  <Td><button type="button" className={link} onClick={() => open(p.pitch_id, 'prospects')}>{p.prospect_name}</button><div className="text-ink-muted">{p.website}</div></Td>
                  <Td><Status value={p.status} /></Td><Td>{p.capabilities.length}</Td><Td>{date(p.created_at)}</Td><Td>{p.status === 'ACTIVE' ? date(p.expires_at) : '—'}</Td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    );
  }
  return <PitchManager {...props} id={focus} />;
}

function PitchManager({ id, open }: AViewProps & { id: string }) {
  const q = usePitch(id);
  const start = useStartJob(id);
  const cancel = useCancelJob(id);
  const expire = useExpire(id);
  const upd = useUpdatePrompts(id);
  const [pages, setPages] = useState<Record<string, number>>({});
  const [edit, setEdit] = useState<string | null>(null);
  if (q.isLoading) return <p className="text-[12px] text-ink-muted">Loading…</p>;
  if (!q.data) return <Err e={q.error} />;
  const p = q.data;
  const active = p.status === 'ACTIVE';
  const kinds = (Object.keys(JOB_CAPS) as JobKind[]).filter((k) => JOB_CAPS[k].some((c) => p.capabilities.includes(c)));
  const busy = new Set(p.jobs.filter((j) => j.status === 'queued' || j.status === 'running').map((j) => j.capability));
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" className={btn} onClick={() => open(null, 'prospects')}>← All prospects</button>
        <h2 className="text-[15px] font-semibold text-ink-primary">{p.prospect_name}</h2><Status value={p.status} />
        <span className="text-[12px] text-ink-muted">{p.website} · {active ? `expires ${date(p.expires_at)}` : p.status === 'EXPIRED' ? `data purged after ${date(p.purge_after)}` : ''}</span>
        <span className="ml-auto flex gap-2">
          <button type="button" className={btn} onClick={() => open(id, 'sharing')}>Reports</button>
          <button type="button" className={btn} onClick={() => open(id, 'usage')}>Usage</button>
          {(active || p.status === 'EXPIRED') && <button type="button" className={btn} onClick={() => open(id, 'conversions')}>Convert</button>}
          {active && <button type="button" className={btn} disabled={expire.isPending}
            onClick={() => window.confirm('End this pitch now? Share links are revoked and no further analyses can run.') && expire.mutate()}>End pitch</button>}
        </span>
      </div>
      <Err e={expire.error} />
      <Card title="Analyses">
        <p className="mb-2 text-[11px] text-ink-muted">Permitted: {Object.values(p.capability_labels).join(', ')}. Every run is checked against this pitch's limits first.</p>
        <table className="w-full text-[12px]">
          <tbody>
            {kinds.map((k) => (
              <tr key={k}>
                <Td>{JOB_LABELS[k]}</Td>
                <Td>{(k === 'audit' || k === 'ai_readiness') && (
                  <label className="flex items-center gap-1">Pages
                    <input type="number" aria-label={`Pages for ${JOB_LABELS[k]}`} className={cn(input, 'w-20')} min={1} max={p.quotas.max_pages}
                      value={pages[k] ?? p.quotas.max_pages} onChange={(e) => setPages({ ...pages, [k]: Number(e.target.value) })} />
                  </label>
                )}</Td>
                <Td><button type="button" className={primary} disabled={!active || busy.has(k) || start.isPending}
                  onClick={() => start.mutate({ kind: k, pages: k === 'audit' || k === 'ai_readiness' ? pages[k] ?? p.quotas.max_pages : undefined })}>
                  {busy.has(k) ? 'Running…' : 'Run'}</button></Td>
              </tr>
            ))}
          </tbody>
        </table>
        <Err e={start.error} />
      </Card>
      <Card title="Execution">
        {p.jobs.length === 0 ? <Empty>No analyses have run yet.</Empty> : (
          <table className="w-full text-[12px]">
            <thead><tr><Th>Analysis</Th><Th>Status</Th><Th>Started</Th><Th>Finished</Th><Th>Est. cost</Th><Th>Result</Th><Th /></tr></thead>
            <tbody>
              {p.jobs.map((j) => (
                <tr key={j.job_id}>
                  <Td>{JOB_LABELS[j.capability] ?? j.capability}</Td><Td><Status value={j.status} /></Td><Td>{date(j.started_at ?? j.created_at)}</Td><Td>{date(j.finished_at)}</Td>
                  <Td>{money(j.est_cost_usd)}</Td>
                  <Td className="max-w-xs">{j.error ? <span className="text-severity-critical">{j.error}</span> : <JobResult r={j.result} />}</Td>
                  <Td>{(j.status === 'running' || j.status === 'queued') && <button type="button" className={btn} onClick={() => cancel.mutate(j.job_id)}>Cancel</button>}</Td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      <Card title="Prompts and competitors" actions={active && edit === null && <button type="button" className={btn} onClick={() => setEdit(p.prompts.join('\n'))}>Edit prompts</button>}>
        {edit !== null ? (
          <div className="space-y-2">
            <textarea aria-label="Edit prompts" rows={6} className={input} value={edit} onChange={(e) => setEdit(e.target.value)} />
            <p className="text-[11px] text-ink-muted">{lines(edit).length} / {p.quotas.max_prompts} prompts</p>
            <Err e={upd.error} />
            <div className="flex gap-2">
              <button type="button" className={primary} onClick={() => upd.mutate({ prompts: lines(edit) }, { onSuccess: () => setEdit(null) })}>Save</button>
              <button type="button" className={btn} onClick={() => setEdit(null)}>Cancel</button>
            </div>
          </div>
        ) : (
          <div className="grid gap-2 text-[12px] md:grid-cols-2">
            <ul className="list-disc pl-5">{p.prompts.map((x) => <li key={x}>{x}</li>)}</ul>
            <div>Engines: {p.engines.join(', ') || '—'}<br />Competitors: {p.competitors.join(', ') || '—'}</div>
          </div>
        )}
      </Card>
      <Card title="Activity">
        <ul className="max-h-64 space-y-1 overflow-y-auto text-[11px]">
          {p.events.map((e, i) => <li key={i}><span className="text-ink-muted">{date(e.at)}</span> · {e.action} · {e.actor}</li>)}
        </ul>
      </Card>
    </div>
  );
}

function JobResult({ r }: { r: Record<string, unknown> | null }) {
  if (!r) return <span className="text-ink-muted">—</span>;
  if (typeof r.answers === 'number') return <span>{String(r.answers)} answers · mentioned in {String(r.mentioned)} · cited in {String(r.cited)}</span>;
  if (r.scores) return <span>Overall {String((r.scores as Record<string, unknown>).score_overall ?? 'n/a')} · {String(r.page_count ?? '?')} pages</span>;
  if (r.analysis_id) return <span>Audit {String(r.analysis_id)} running</span>;
  if (r.summary) return <span>{String((r.summary as Record<string, unknown>).pages)} pages graded</span>;
  if (Array.isArray(r.prospects)) return <span>{r.prospects.length} citation opportunities{r.reason ? ` — ${String(r.reason)}` : ''}</span>;
  return <span className="text-ink-muted">Done</span>;
}

// ------------------------------------------------------------------------------ 4. Usage and Quota
export function UsageView(props: AViewProps) {
  const q = usePitch(props.focus);
  return (
    <div className="space-y-4">
      <PitchPicker {...props} view="usage" />
      {!props.focus ? <Empty>Choose a prospect to see its usage.</Empty> : q.isLoading ? <p className="text-[12px] text-ink-muted">Loading…</p> : !q.data ? <Err e={q.error} /> : <UsageTable p={q.data} />}
    </div>
  );
}

function UsageTable({ p }: { p: PitchDetail }) {
  return (
    <Card title={`Usage — ${p.prospect_name}`}>
      <table className="w-full text-[12px]">
        <thead><tr><Th>Limit</Th><Th>Used</Th><Th>Limit</Th><Th className="w-1/3">Consumed</Th></tr></thead>
        <tbody>
          {p.usage.quotas.map((r) => (
            <tr key={r.key}>
              <Td>{r.label}{r.estimate && <span className="ml-1 text-[10px] text-ink-muted">(estimate)</span>}</Td>
              <Td>{r.kind === 'setting' ? <span className="text-ink-muted">setting</span> : r.key === 'max_cost_usd' ? money(r.used) : r.used}</Td>
              <Td>{r.key === 'max_cost_usd' ? money(r.limit) : r.limit}</Td>
              <Td>{r.kind === 'consumable' && (
                <div className="h-2 rounded bg-elevated" role="progressbar" aria-label={`${r.label} used`} aria-valuenow={r.pct ?? 0} aria-valuemin={0} aria-valuemax={100}>
                  <div className={cn('h-2 rounded', (r.pct ?? 0) >= 90 ? 'bg-status-failed' : (r.pct ?? 0) >= 70 ? 'bg-status-degraded' : 'bg-status-ok')} style={{ width: `${Math.min(100, r.pct ?? 0)}%` }} />
                </div>
              )}</Td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-2 text-[11px] text-ink-muted">AI answers used: {p.usage.used.ai_answers ?? 0}. {p.usage.cost_note}</p>
    </Card>
  );
}

// ------------------------------------------------------------------------------ 5. White-Label Settings
const BRAND_FIELDS: [keyof Branding, string][] = [
  ['agency_name', 'Agency name'], ['logo_url', 'Logo URL (https)'], ['primary_color', 'Primary colour'], ['accent_color', 'Accent colour'],
  ['contact_name', 'Contact name'], ['contact_email', 'Contact email'], ['contact_phone', 'Contact phone'], ['website', 'Agency website (https)'], ['footer_text', 'Report footer'],
];

export function WhiteLabelView(_: AViewProps) {
  const ov = useOverview();
  const b = useBranding();
  if (!ov.data || !b.data) return ov.error || b.error ? <Err e={ov.error ?? b.error} /> : <p className="text-[12px] text-ink-muted">Loading…</p>;
  return <WhiteLabelForm key={JSON.stringify(b.data.branding)} ov={ov.data} branding={b.data.branding} />;
}

function WhiteLabelForm({ ov, branding }: { ov: Overview; branding: Branding }) {
  const setB = useSetBranding();
  const setMode = useSetMode();
  const setCaps = useSetCaps();
  const [f, setF] = useState<Branding>(branding);
  const [caps, setC] = useState<Record<string, number>>(ov.agency.caps);
  return (
    <div className="space-y-4">
      <Card title="Agency mode">
        <p className="mb-2 text-[12px]">This organisation is <strong>{ov.agency.mode}</strong>. Agency mode lets you create temporary, restricted pitch workspaces for prospects.</p>
        <button type="button" className={primary} disabled={setMode.isPending} onClick={() => setMode.mutate(ov.agency.mode === 'AGENCY' ? 'STANDARD' : 'AGENCY')}>
          {ov.agency.mode === 'AGENCY' ? 'Turn off agency mode' : 'Turn on agency mode'}
        </button>
        <Err e={setMode.error} />
      </Card>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Report branding">
          <div className="grid gap-2">
            {BRAND_FIELDS.map(([k, l]) => (
              <label key={k} className="text-[12px]">{l}
                <input aria-label={l} className={input} type={k.endsWith('color') ? 'text' : 'text'} value={String(f[k] ?? '')} onChange={(e) => setF({ ...f, [k]: e.target.value })} />
              </label>
            ))}
            <label className="flex items-center gap-2 text-[12px]">
              <input type="checkbox" checked={f.hide_platform_branding} onChange={(e) => setF({ ...f, hide_platform_branding: e.target.checked })} /> Hide “Analysis by Dristik AI”
            </label>
          </div>
          <Err e={setB.error} />
          <button type="button" className={cn(primary, 'mt-2')} disabled={setB.isPending} onClick={() => setB.mutate(f)}>{setB.isSuccess && !setB.isPending ? 'Saved' : 'Save branding'}</button>
        </Card>
        <Card title="Preview">
          <div className="space-y-3 rounded border border-line-subtle p-3">
            <BrandHeader branding={f} title="AI Visibility Opportunity Report" prospect="Example Prospect" />
            <p className="text-[12px] text-ink-secondary">Report sections appear here, each labelled measured, derived, estimated or not available.</p>
            <BrandFooter branding={f} />
          </div>
        </Card>
      </div>
      <Card title="Agency limits (per pitch)">
        <div className="grid gap-2 md:grid-cols-3">
          {Object.keys(ov.catalog.default_caps).map((k) => (
            <label key={k} className="text-[12px]">{ov.catalog.quota_labels[k as QuotaKey] ?? 'Active pitches'}
              <input type="number" aria-label={`Cap ${k}`} className={input} value={caps[k] ?? ''} onChange={(e) => setC({ ...caps, [k]: Number(e.target.value) })} />
              <span className="text-[10px] text-ink-muted">platform maximum {ov.catalog.platform_max[k] ?? 50}</span>
            </label>
          ))}
        </div>
        <Err e={setCaps.error} />
        <button type="button" className={cn(primary, 'mt-2')} disabled={setCaps.isPending} onClick={() => setCaps.mutate(caps)}>Save limits</button>
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ 6. Report Sharing
export function SharingView(props: AViewProps) {
  return (
    <div className="space-y-4">
      <PitchPicker {...props} view="sharing" />
      {props.focus ? <SharingPanel id={props.focus} /> : <Empty>Choose a prospect to generate and share reports.</Empty>}
    </div>
  );
}

function SharingPanel({ id }: { id: string }) {
  const p = usePitch(id);
  const preview = useReportPreview(id);
  const create = useCreateReport(id);
  const revoke = useRevoke(id);
  const rotate = useRotate(id);
  const [form, setForm] = useState({ title: '', prospect_name: '', expires_days: 7 });
  const [selected, setSelected] = useState<string | null>(null);
  const [fresh, setFresh] = useState<ReportDetail | null>(null);
  const rep = useReport(id, selected);
  if (!p.data) return p.error ? <Err e={p.error} /> : <p className="text-[12px] text-ink-muted">Loading…</p>;
  const canCreate = p.data.status === 'ACTIVE' || p.data.status === 'CONVERTED';
  const token = fresh?.token ?? rep.data?.token ?? null;
  const shown = fresh ?? rep.data ?? null;
  return (
    <div className="space-y-4">
      <Card title="Generate a report">
        {!canCreate ? <p className="text-[12px] text-ink-muted">Reports cannot be generated for a {p.data.status.toLowerCase()} pitch workspace.</p> : (
          <div className="grid gap-2 md:grid-cols-4">
            <label className="text-[12px] md:col-span-2">Report title<input aria-label="Report title" className={input} value={form.title} placeholder={`AI visibility review for ${p.data.prospect_name}`}
              onChange={(e) => setForm({ ...form, title: e.target.value })} /></label>
            <label className="text-[12px]">Prospect name<input aria-label="Report prospect name" className={input} value={form.prospect_name} placeholder={p.data.prospect_name}
              onChange={(e) => setForm({ ...form, prospect_name: e.target.value })} /></label>
            <label className="text-[12px]">Link expires after (days)<input aria-label="Link expiry days" type="number" min={1} max={30} className={input} value={form.expires_days}
              onChange={(e) => setForm({ ...form, expires_days: Number(e.target.value) })} /></label>
            <div className="md:col-span-4">
              <button type="button" className={primary} disabled={create.isPending}
                onClick={() => create.mutate({ ...form, title: form.title || `AI visibility review for ${p.data.prospect_name}`, branding: {} },
                  { onSuccess: (r) => { setFresh(r); setSelected(r.report_id); } })}>
                {create.isPending ? 'Generating…' : 'Generate report and share link'}
              </button>
              <span className="ml-2 text-[11px] text-ink-muted">A frozen snapshot; links never outlive the pitch workspace.</span>
            </div>
          </div>
        )}
        <Err e={create.error} />
      </Card>
      <Card title="Reports and links">
        {p.data.reports.length === 0 ? <Empty>No reports yet.</Empty> : (
          <table className="w-full text-[12px]">
            <thead><tr><Th>Report</Th><Th>Link</Th><Th>Expires</Th><Th>Views</Th><Th /></tr></thead>
            <tbody>
              {p.data.reports.map((r) => (
                <tr key={r.report_id}>
                  <Td><button type="button" className={link} onClick={() => { setFresh(null); setSelected(r.report_id); }}>{r.title}</button><div className="text-ink-muted">{date(r.created_at)}</div></Td>
                  <Td>{r.link_active ? <Status value="succeeded" /> : <span className="text-ink-muted">{r.revoked_reason ?? 'expired'}</span>}</Td>
                  <Td>{date(r.expires_at)}</Td><Td>{r.views}{r.last_viewed_at && <div className="text-ink-muted">last {date(r.last_viewed_at)}</div>}</Td>
                  <Td className="space-x-1 whitespace-nowrap">
                    <a className={btn} href={`${API_BASE}/agency/pitches/${id}/reports/${r.report_id}/pdf`}>PDF</a>
                    {r.link_active && <button type="button" className={btn} onClick={() => revoke.mutate(r.report_id)}>Revoke</button>}
                    {canCreate && <button type="button" className={btn} onClick={() => rotate.mutate(r.report_id, { onSuccess: (x) => { setFresh(x); setSelected(x.report_id); } })}>New link</button>}
                  </Td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <Err e={revoke.error ?? rotate.error} />
        {shown && token && shown.link_active && (
          <div className="mt-3 rounded border border-line-subtle p-2 text-[12px]">
            Read-only link for <strong>{shown.title}</strong>:
            <input aria-label="Share link" readOnly className={cn(input, 'mt-1')} value={shareUrl(token)} onFocus={(e) => e.currentTarget.select()} />
            <button type="button" className={cn(btn, 'mt-1')} onClick={() => void navigator.clipboard?.writeText(shareUrl(token))}>Copy link</button>
          </div>
        )}
        {shown && !token && shown.link_active && <p className="mt-2 text-[11px] text-ink-muted">The link was shown once when it was created. Use “New link” to issue a fresh one.</p>}
      </Card>
      <Card title={shown ? `Report: ${shown.title}` : 'Live preview of the next report'}>
        {shown ? (
          <div className="space-y-3">
            <BrandHeader branding={shown.branding} title={shown.title} prospect={shown.prospect_name} date={shown.created_at} />
            <Legend legend={shown.legend} />
            <Sections sections={shown.sections} color={shown.branding.primary_color} />
            <BrandFooter branding={shown.branding} />
          </div>
        ) : preview.data ? (
          <div className="space-y-3"><Legend legend={preview.data.legend} /><Sections sections={preview.data.sections} color={preview.data.branding.primary_color} /></div>
        ) : <Err e={preview.error} />}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ 7. Conversion Tracking
export function ConversionView(props: AViewProps) {
  const s = useConversions();
  const p = usePitch(props.focus);
  const convert = useConvert(props.focus ?? '');
  const [f, setF] = useState({ plan: '', deal_value: '', currency: 'USD', notes: '', project_name: '' });
  const pitch = p.data;
  return (
    <div className="space-y-4">
      {s.data && (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <Tile label="Pitches" value={s.data.pitches} />
          <Tile label="Converted" value={s.data.converted} />
          <Tile label="Conversion rate" value={s.data.conversion_rate === null ? 'n/a' : `${s.data.conversion_rate}%`} sub="finished pitches only" />
          <Tile label="Deal value" value={Object.entries(s.data.deal_value).map(([c, v]) => `${c} ${v.toLocaleString()}`).join(' · ') || '—'} />
        </div>
      )}
      <Card title="Convert a prospect to a customer">
        <PitchPicker {...props} view="conversions" filter={['ACTIVE', 'EXPIRED']} />
        {pitch && (pitch.status === 'ACTIVE' || pitch.status === 'EXPIRED') && (
          <div className="mt-3 space-y-2">
            <p className="text-[12px] text-ink-secondary">
              {pitch.prospect_name} becomes a standard client project in this organisation. Its prompts, AI answers, audits, grades and reports are kept; the pitch
              restrictions are lifted{pitch.status === 'EXPIRED' ? ' and the archived workspace is restored' : ''}.
            </p>
            <div className="grid gap-2 md:grid-cols-4">
              <label className="text-[12px]">Project name<input aria-label="Project name" className={input} placeholder={pitch.prospect_name} value={f.project_name} onChange={(e) => setF({ ...f, project_name: e.target.value })} /></label>
              <label className="text-[12px]">Plan<input aria-label="Plan" className={input} value={f.plan} onChange={(e) => setF({ ...f, plan: e.target.value })} /></label>
              <label className="text-[12px]">Deal value<input aria-label="Deal value" type="number" min={0} className={input} value={f.deal_value} onChange={(e) => setF({ ...f, deal_value: e.target.value })} /></label>
              <label className="text-[12px]">Currency<input aria-label="Currency" maxLength={3} className={input} value={f.currency} onChange={(e) => setF({ ...f, currency: e.target.value.toUpperCase() })} /></label>
              <label className="text-[12px] md:col-span-4">Notes<input aria-label="Conversion notes" className={input} value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} /></label>
            </div>
            <Err e={convert.error} />
            <button type="button" className={primary} disabled={convert.isPending}
              onClick={() => convert.mutate({ plan: f.plan, deal_value: f.deal_value === '' ? null : Number(f.deal_value), currency: f.currency, notes: f.notes,
                project_name: f.project_name || undefined })}>
              {convert.isPending ? 'Converting…' : 'Convert to customer'}
            </button>
          </div>
        )}
        {pitch?.conversion && <p role="status" className="mt-2 text-[12px] text-status-ok">Converted {date(pitch.conversion.at)}. Kept: {Object.entries(pitch.conversion.kept).map(([k, v]) => `${v} ${k.replace(/_/g, ' ')}`).join(', ')}.</p>}
      </Card>
      <Card title="Conversions">
        {!s.data?.conversions?.length ? <Empty>No conversions yet.</Empty> : (
          <table className="w-full text-[12px]">
            <thead><tr><Th>Prospect</Th><Th>Plan</Th><Th>Deal value</Th><Th>Days to convert</Th><Th>Converted</Th><Th>By</Th></tr></thead>
            <tbody>
              {s.data.conversions.map((c) => (
                <tr key={c.pitch_id}>
                  <Td>{c.prospect_name}<div className="text-ink-muted">{c.website}</div></Td><Td>{c.plan || '—'}</Td>
                  <Td>{c.deal_value === null ? '—' : `${c.currency} ${c.deal_value.toLocaleString()}`}</Td><Td>{c.days_to_convert ?? '—'}</Td><Td>{date(c.at)}</Td><Td>{c.converted_by}</Td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {s.data && <p className="mt-2 text-[11px] text-ink-muted">{s.data.note}</p>}
      </Card>
    </div>
  );
}
