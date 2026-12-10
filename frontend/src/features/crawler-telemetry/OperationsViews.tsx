import { useState } from 'react';
import { relativeTime } from '@/components/measurement/types';
import { cn } from '@/lib/cn';
import { Card, Empty, Loading, MutationError, Td, Th, Tile, btn, input, link, primary } from '@/features/brand-vault/ui';
import {
  useAlerts, useBatches, useCMutation, useErrors, useMeta, useSettings, useSources, useUrlDetail, useUrls,
  type Alert, type CreatedSource, type CtSettings, type Provider, type Source,
} from './api';
import { EventLinks, IntentBadge, NoData, RateText, StackedBars, VerificationBadge, fmtBytes, num, type CViewProps } from './ui';

// ------------------------------------------------------------------------------ 4. provider integrations
const BATCH_CLS: Record<string, string> = { accepted: 'text-status-ok', partial: 'text-severity-high', rejected: 'text-severity-critical', duplicate: 'text-ink-secondary' };

function SetupSteps({ s }: { s: Source['setup'] }) {
  return (
    <div className="space-y-1 text-[12px]">
      <ol className="list-decimal space-y-0.5 pl-4">{s.steps.map((x, i) => <li key={i} className="break-all">{x}</li>)}</ol>
      {s.log_format && <details><summary className="cursor-pointer text-ink-secondary">Log format</summary><pre className="mt-1 overflow-x-auto rounded-control bg-elevated p-2 text-[11px]">{s.log_format}</pre></details>}
      {s.iam_policy != null && <details><summary className="cursor-pointer text-ink-secondary">IAM policy</summary><pre className="mt-1 overflow-x-auto rounded-control bg-elevated p-2 text-[11px]">{JSON.stringify(s.iam_policy, null, 2)}</pre></details>}
    </div>
  );
}

function NewSource({ pid, onCreated }: { pid: string; onCreated: (s: CreatedSource) => void }) {
  const meta = useMeta(pid);
  const [f, setF] = useState<Record<string, string>>({ provider: 'cloudflare', name: '' });
  const create = useCMutation<Record<string, unknown>, CreatedSource>(pid, 'post', () => '/sources');
  const set = (k: string) => (e: { target: { value: string } }) => setF((x) => ({ ...x, [k]: e.target.value }));
  const p = f.provider as Provider;
  const submit = () => {
    const body: Record<string, unknown> = { provider: p, name: f.name || meta.data?.providers[p] };
    if (p === 'fastly') body.service_ids = (f.service_ids || '').split(/[\s,]+/).filter(Boolean);
    if (p === 'cloudfront' && f.s3_bucket) Object.assign(body, { s3_bucket: f.s3_bucket, s3_prefix: f.s3_prefix, aws_region: f.aws_region, aws_access_key_id: f.aws_access_key_id, aws_secret_access_key: f.aws_secret_access_key });
    if (p === 'vercel') Object.assign(body, { vercel_secret: f.vercel_secret, vercel_verify_token: f.vercel_verify_token || undefined });
    if (p === 'generic') body.require_signature = f.require_signature === 'yes';
    create.mutate(body, { onSuccess: (s) => { onCreated(s); setF({ provider: p, name: '' }); } });
  };
  const field = (k: string, label: string, type = 'text') => (
    <label className="flex flex-col text-[12px]">{label}<input className={input} type={type} value={f[k] || ''} onChange={set(k)} aria-label={label} autoComplete="off" /></label>
  );
  return (
    <Card title="Connect a traffic source">
      <div className="grid gap-2 md:grid-cols-3">
        <label className="flex flex-col text-[12px]">Provider
          <select className={input} value={p} onChange={set('provider')} aria-label="Provider">
            {Object.entries(meta.data?.providers ?? {}).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select></label>
        {field('name', 'Name')}
        {p === 'fastly' && field('service_ids', 'Fastly service ids')}
        {p === 'vercel' && <>{field('vercel_secret', 'Drain signature secret', 'password')}{field('vercel_verify_token', 'Verification token (optional)')}</>}
        {p === 'generic' && <label className="flex flex-col text-[12px]">Request signing<select className={input} value={f.require_signature || 'no'} onChange={set('require_signature')} aria-label="Request signing"><option value="no">Optional</option><option value="yes">Required</option></select></label>}
      </div>
      {p === 'cloudfront' && (
        <div className="mt-2 grid gap-2 md:grid-cols-3">
          {field('s3_bucket', 'S3 bucket (optional: leave empty to upload files)')}{field('s3_prefix', 'Prefix')}{field('aws_region', 'Region (e.g. ap-south-1)')}
          {field('aws_access_key_id', 'Access key id (read-only IAM user)')}{field('aws_secret_access_key', 'Secret access key', 'password')}
        </div>
      )}
      <button type="button" className={cn(primary, 'mt-3')} disabled={create.isPending || (p === 'vercel' && !f.vercel_secret)} onClick={submit}>Create source</button>
      <MutationError error={create.error} />
    </Card>
  );
}

function History({ pid, sourceId }: { pid: string; sourceId: string }) {
  const q = useBatches(pid, sourceId);
  if (!q.data) return <Loading q={q} />;
  if (!q.data.batches.length) return <p className="text-[12px] text-ink-muted">Nothing received yet.</p>;
  return (
    <div className="max-h-72 overflow-auto">
      <table className="w-full"><thead><tr><Th>Received</Th><Th>Status</Th><Th>Auth</Th><Th>Lines</Th><Th>Stored</Th><Th>Duplicates</Th><Th>People</Th><Th>Rejected</Th><Th>Errors</Th></tr></thead>
        <tbody>{q.data.batches.map((b) => (
          <tr key={b.batch_id} className="border-t border-line-subtle align-top">
            <Td>{relativeTime(b.received_at)}</Td><Td className={BATCH_CLS[b.status]}>{b.status}</Td><Td className="text-[11px]">{b.auth_method.split(':')[0]}</Td>
            <Td>{num(b.lines)}</Td><Td>{num(b.stored)}</Td><Td>{num(b.duplicates)}</Td><Td>{num(b.human)}</Td><Td>{num(b.rejected + b.foreign_host)}</Td>
            <Td className="text-[11px]">{b.detail && b.status === 'duplicate' ? b.detail : b.errors.slice(0, 3).map((e, i) => <div key={i}>{e.line ? `line ${e.line}: ` : ''}{e.error}</div>)}</Td>
          </tr>
        ))}</tbody></table>
    </div>
  );
}

export function IntegrationsView({ pid }: CViewProps) {
  const q = useSources(pid);
  const [created, setCreated] = useState<CreatedSource | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [secret, setSecret] = useState<{ id: string; token: string } | null>(null);
  const patch = useCMutation<{ id: string; status: string }>(pid, 'patch', (b) => `/sources/${b.id}`, (b) => ({ status: b.status }));
  const rotate = useCMutation<{ id: string }, { token: string }>(pid, 'post', (b) => `/sources/${b.id}/rotate`, () => ({}));
  const del = useCMutation<{ id: string }>(pid, 'delete', (b) => `/sources/${b.id}`);
  const pull = useCMutation<{ id: string }, { files: number; errors: string[]; status: string }>(pid, 'post', (b) => `/sources/${b.id}/pull`, () => ({}));
  const upload = useCMutation<{ id: string; file: File }, { status: string; stored: number }>(pid, 'post', (b) => `/sources/${b.id}/upload`, (b) => b.file);
  if (!q.data) return <Loading q={q} />;
  return (
    <div className="space-y-4">
      {created && (
        <Card title={`${created.name} is connected`} className="border-status-ok">
          <p className="text-[12px] font-medium text-severity-high">{created.notice}</p>
          <p className="mt-1 font-mono text-[12px]">Token: <span className="select-all break-all">{created.token}</span></p>
          {created.signing_secret && <p className="font-mono text-[12px]">Signing secret: <span className="select-all break-all">{created.signing_secret}</span></p>}
          <div className="mt-2"><SetupSteps s={created.setup} /></div>
          <button type="button" className={cn(btn, 'mt-2')} onClick={() => setCreated(null)}>I have saved them</button>
        </Card>
      )}
      {secret && <Card title="New token"><p className="font-mono text-[12px] select-all break-all">{secret.token}</p><p className="text-[11px] text-ink-muted">The old token no longer works. Update your CDN configuration.</p><button type="button" className={cn(btn, 'mt-1')} onClick={() => setSecret(null)}>Done</button></Card>}
      <MutationError error={patch.error ?? rotate.error ?? del.error ?? pull.error ?? upload.error} />
      {q.data.sources.length === 0 ? <NoData>No traffic source yet. Connect one below.</NoData> : q.data.sources.map((s) => (
        <Card key={s.source_id} title={<>{s.name} <span className="text-[11px] font-normal text-ink-muted">{q.data!.providers[s.provider]}</span></>}
          actions={<span className={cn('text-[12px]', s.status === 'active' ? 'text-status-ok' : 'text-ink-muted')}>{s.status === 'active' ? 'Active' : 'Paused'}</span>}>
          <div className="grid gap-3 text-[12px] md:grid-cols-4">
            <div><p className="text-ink-secondary">Last delivery</p><p>{s.last_received_at ? relativeTime(s.last_received_at) : 'never'} {s.last_status && <span className={BATCH_CLS[s.last_status]}>· {s.last_status}</span>}</p>
              {s.last_error && <p className="text-[11px] text-severity-high">{s.last_error}</p>}</div>
            <div><p className="text-ink-secondary">Recent deliveries</p><p>{num(s.recent?.batches)} · {num(s.recent?.stored)} events stored · {num(s.recent?.duplicates)} duplicates · {num(s.recent?.rejected)} rejected lines</p></div>
            <div><p className="text-ink-secondary">Credentials</p><p>Token …{s.token_hint}{s.has_secret ? ' · secret stored encrypted' : ''}{s.rotated_at ? ` · rotated ${relativeTime(s.rotated_at)}` : ''}</p></div>
            <div className="flex flex-wrap items-start gap-1">
              <button type="button" className={btn} onClick={() => setOpen(open === s.source_id ? null : s.source_id)}>{open === s.source_id ? 'Hide' : 'Setup & history'}</button>
              <button type="button" className={btn} onClick={() => patch.mutate({ id: s.source_id, status: s.status === 'active' ? 'paused' : 'active' })}>{s.status === 'active' ? 'Pause' : 'Resume'}</button>
              <button type="button" className={btn} onClick={() => { if (window.confirm('Issue a new token? The current one stops working immediately.')) rotate.mutate({ id: s.source_id }, { onSuccess: (r) => setSecret({ id: s.source_id, token: r.token }) }); }}>Rotate token</button>
              {s.provider === 'cloudfront' && Boolean(s.config.s3_bucket) && <button type="button" className={btn} disabled={pull.isPending} onClick={() => pull.mutate({ id: s.source_id })}>Pull from S3 now</button>}
              <label className={cn(btn, 'cursor-pointer')}>Upload log file
                <input type="file" className="sr-only" accept=".gz,.log,.txt,.json,.ndjson" onChange={(e) => { const file = e.target.files?.[0]; if (file) upload.mutate({ id: s.source_id, file }); e.target.value = ''; }} aria-label={`Upload a log file to ${s.name}`} />
              </label>
              <button type="button" className={cn(btn, 'text-severity-critical')} onClick={() => { if (window.confirm('Remove this source? Stored events are kept until retention ends.')) del.mutate({ id: s.source_id }); }}>Remove</button>
            </div>
          </div>
          {pull.data && pull.variables?.id === s.source_id && <p className="mt-1 text-[12px]">Pulled {pull.data.files} file(s).{pull.data.errors.length ? ` ${pull.data.errors.join('; ')}` : ''}</p>}
          {upload.data && upload.variables?.id === s.source_id && <p className="mt-1 text-[12px]">Upload {upload.data.status}: {upload.data.stored} events stored.</p>}
          {open === s.source_id && <div className="mt-3 space-y-3"><SetupSteps s={s.setup} /><History pid={pid} sourceId={s.source_id} /></div>}
        </Card>
      ))}
      <NewSource pid={pid} onCreated={setCreated} />
    </div>
  );
}

// ------------------------------------------------------------------------------ 6. crawled URL explorer
export function UrlsView({ pid, filters, focus, openEvent, goTo }: CViewProps) {
  const [search, setSearch] = useState('');
  const [sort, setSort] = useState('requests');
  const list = useUrls(pid, filters, search, sort);
  const d = useUrlDetail(pid, focus, filters);
  if (focus) {
    return (
      <div className="space-y-4">
        <div className="flex items-center justify-between gap-2"><h3 className="break-all text-[14px] font-semibold">{focus}</h3><button type="button" className={btn} onClick={() => goTo('urls', null)}>All URLs</button></div>
        {!d.data ? <Loading q={d} /> : d.data.never_crawled ? <NoData>No crawler requested this URL in the last {filters.days} days.</NoData> : (
          <>
            <Card title="Crawlers that accessed it">
              <div className="overflow-x-auto">
                <table className="w-full"><thead><tr><Th>Crawler</Th><Th>Requests</Th><Th>Per day</Th><Th>First</Th><Th>Last</Th><Th>Responses</Th><Th>Failures</Th><Th>Bytes</Th><Th>Verification</Th></tr></thead>
                  <tbody>{d.data.crawlers.map((c) => (
                    <tr key={c.bot} className="border-t border-line-subtle align-top">
                      <Td><b>{c.bot}</b><div className="text-[10px] text-ink-muted">{c.operator}</div></Td><Td>{num(c.requests)}</Td><Td>{c.requests_per_day}</Td>
                      <Td>{relativeTime(c.first_seen)}</Td><Td>{relativeTime(c.last_seen)}</Td>
                      <Td className="text-[11px]">{Object.entries(c.statuses).map(([k, v]) => `${k}×${v}`).join(' ')}</Td>
                      <Td className={c.failures ? 'text-severity-critical' : ''}>{num(c.failures)}</Td><Td>{fmtBytes(c.bytes)}</Td>
                      <Td className="text-[11px]">{c.verified ? <div><VerificationBadge v="VERIFIED_IP" /> {c.verified}</div> : null}{c.unverified ? <div><VerificationBadge v="UNVERIFIED_IP" /> {c.unverified}</div> : null}{c.unverifiable ? <div><VerificationBadge v="USER_AGENT_ONLY" /> {c.unverifiable}</div> : null}</Td>
                    </tr>
                  ))}</tbody></table>
              </div>
            </Card>
            <Card title="Daily history">
              <StackedBars ariaLabel="Requests to this URL per day by crawler" x="day"
                data={Object.values(d.data.history.reduce<Record<string, Record<string, number | string>>>((acc, h) => { (acc[h.day] ??= { day: h.day })[h.bot] = h.n; return acc; }, {}))}
                keys={Array.from(new Set(d.data.history.map((h) => h.bot))).slice(0, 8)} />
            </Card>
            <Card title="Response changes">
              <ul className="space-y-0.5 text-[12px]">{d.data.status_changes.map((s) => (
                <li key={s.event_id}>{relativeTime(s.at)}: {s.from ?? 'first seen'} → <b>{s.to}</b> ({s.bot ?? 'unidentified'}) <EventLinks ids={[s.event_id]} openEvent={openEvent} label="event" /></li>
              ))}</ul>
            </Card>
            <Card title="Recent requests">
              <table className="w-full"><thead><tr><Th>When</Th><Th>Crawler</Th><Th>Status</Th><Th>Verification</Th><Th>Intent</Th><Th>IP</Th><Th /></tr></thead>
                <tbody>{d.data.recent_events.map((e) => (
                  <tr key={e.event_id} className="border-t border-line-subtle"><Td>{relativeTime(e.ts)}</Td><Td>{e.bot ?? '—'}</Td><Td>{e.status}</Td><Td><VerificationBadge v={e.verification} /></Td>
                    <Td><IntentBadge i={e.intent} confidence={e.confidence} /></Td><Td className="font-mono text-[11px]">{e.ip}</Td><Td><button type="button" className={link} onClick={() => openEvent(e.event_id)}>Source event</button></Td></tr>
                ))}</tbody></table>
            </Card>
          </>
        )}
      </div>
    );
  }
  return (
    <Card title={`Crawled URLs${list.data ? ` (${num(list.data.total)})` : ''}`} actions={
      <div className="flex gap-2"><input className={input} placeholder="Search URLs" value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Search URLs" />
        <select className={input} value={sort} onChange={(e) => setSort(e.target.value)} aria-label="Sort URLs"><option value="requests">Most requested</option><option value="errors">Most errors</option><option value="last_seen">Most recent</option><option value="bots">Most crawlers</option></select></div>}>
      {!list.data ? <Loading q={list} /> : list.data.urls.length === 0 ? <Empty>No URLs match.</Empty> : (
        <div className="overflow-x-auto">
          <table className="w-full"><thead><tr><Th>URL</Th><Th>Requests</Th><Th>Crawlers</Th><Th>Verified</Th><Th>Errors</Th><Th>First</Th><Th>Last</Th><Th>Bytes</Th></tr></thead>
            <tbody>{list.data.urls.map((u) => (
              <tr key={u.url_key} className="border-t border-line-subtle">
                <Td><button type="button" className={cn(link, 'max-w-md truncate text-left')} onClick={() => goTo('urls', u.url_key)}>{u.url_key}</button>{u.is_product ? <span className="ml-1 text-[10px] text-ink-muted">product</span> : null}</Td>
                <Td>{num(u.requests)}</Td><Td>{u.bots}</Td><Td>{num(u.verified)}</Td><Td className={u.errors ? 'text-severity-critical' : ''}>{num(u.errors)}</Td>
                <Td>{relativeTime(u.first_seen)}</Td><Td>{relativeTime(u.last_seen)}</Td><Td>{fmtBytes(u.bytes)}</Td>
              </tr>
            ))}</tbody></table>
        </div>
      )}
    </Card>
  );
}

// ------------------------------------------------------------------------------ 7. error analytics
export function ErrorsView({ pid, filters, openEvent, goTo }: CViewProps) {
  const q = useErrors(pid, filters);
  if (!q.data) return <Loading q={q} />;
  const e = q.data;
  return (
    <div className="space-y-4">
      <div className="grid gap-3 md:grid-cols-4">
        <Tile label="Error rate" value={e.error_rate.value == null ? '—' : `${e.error_rate.value}%`} sub={<RateText r={e.error_rate} />} />
        {e.by_status.slice(0, 3).map((s) => <Tile key={s.status} label={`HTTP ${s.status}`} value={num(s.n)} sub={<EventLinks ids={s.sample_event_ids} openEvent={openEvent} />} />)}
      </div>
      <Card title="Errors per day">
        <StackedBars data={e.trend} x="day" keys={['s403', 's404', 's5xx', 'waf']} labels={{ s403: '403', s404: '404', s5xx: '5xx', waf: 'WAF block' }} ariaLabel="Crawler errors per day" />
        {e.waf_reporting.not_reported_by.length > 0 && <p className="mt-1 text-[11px] text-ink-muted">WAF blocks are not reported by: {e.waf_reporting.not_reported_by.join(', ')}. Their blocked requests show as plain 403s.</p>}
      </Card>
      <Card title="By crawler">
        {e.by_bot.length === 0 ? <Empty>No errors.</Empty> : (
          <table className="w-full"><thead><tr><Th>Crawler</Th><Th>Verification</Th><Th>403</Th><Th>404</Th><Th>429</Th><Th>5xx</Th><Th>WAF</Th></tr></thead>
            <tbody>{e.by_bot.map((b) => (
              <tr key={`${b.bot}${b.verification}`} className="border-t border-line-subtle"><Td>{b.bot}</Td><Td><VerificationBadge v={b.verification} /></Td><Td>{num(b.s403)}</Td><Td>{num(b.s404)}</Td><Td>{num(b.s429)}</Td><Td>{num(b.s5xx)}</Td><Td>{num(b.waf)}</Td></tr>
            ))}</tbody></table>
        )}
      </Card>
      <Card title="Failing URLs">
        {e.by_url.length === 0 ? <Empty>No failing URLs.</Empty> : (
          <table className="w-full"><thead><tr><Th>URL</Th><Th>Errors</Th><Th>Statuses</Th><Th>Crawlers</Th><Th>Last</Th><Th /></tr></thead>
            <tbody>{e.by_url.map((u) => (
              <tr key={u.url_key} className="border-t border-line-subtle"><Td><button type="button" className={cn(link, 'max-w-sm truncate text-left')} onClick={() => goTo('urls', u.url_key)}>{u.url_key}</button>{u.is_product ? <span className="ml-1 text-[10px] text-ink-muted">product</span> : null}</Td>
                <Td>{num(u.n)}</Td><Td>{u.statuses}</Td><Td className="text-[11px]">{u.bots}</Td><Td>{relativeTime(u.last_seen)}</Td><Td><EventLinks ids={u.sample_event_ids} openEvent={openEvent} /></Td></tr>
            ))}</tbody></table>
        )}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ 8. alert manager
const SEV: Record<Alert['severity'], string> = { critical: 'text-severity-critical', high: 'text-severity-high', medium: 'text-severity-medium', low: 'text-ink-secondary' };

export function AlertsView({ pid, openEvent, goTo }: CViewProps) {
  const [status, setStatus] = useState<string>('');
  const q = useAlerts(pid, status || undefined);
  const st = useSettings(pid);
  const act = useCMutation<{ id: string; action: string }>(pid, 'post', (b) => `/alerts/${b.id}/${b.action}`, () => ({}));
  const evaluate = useCMutation<Record<string, never>>(pid, 'post', () => '/alerts/evaluate', () => ({}));
  const save = useCMutation<Partial<CtSettings>>(pid, 'put', () => '/settings');
  const [important, setImportant] = useState<string | null>(null);
  if (!q.data) return <Loading q={q} />;
  const muted = st.data?.muted_rules ?? [];
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2 text-[12px]">
        {['', 'open', 'acknowledged', 'resolved'].map((s) => <button key={s || 'all'} type="button" className={cn(btn, status === s && 'bg-elevated')} aria-pressed={status === s} onClick={() => setStatus(s)}>{s ? s.charAt(0).toUpperCase() + s.slice(1) : 'All'}</button>)}
        <button type="button" className={cn(btn, 'ml-auto')} disabled={evaluate.isPending} onClick={() => evaluate.mutate({})}>Check now</button>
      </div>
      <MutationError error={act.error ?? evaluate.error ?? save.error} />
      {q.data.alerts.length === 0 ? <NoData>No alerts. Rules run after each delivery and every hour.</NoData> : q.data.alerts.map((a) => (
        <Card key={a.alert_id} title={<span className={cn(a.status === 'resolved' && 'text-ink-muted')}><span className={cn('mr-1 uppercase', SEV[a.severity])}>{a.severity}</span>{a.title}</span>}
          actions={<span className="text-[11px] text-ink-secondary">{a.status}{a.occurrences > 1 ? ` · seen ${a.occurrences}×` : ''}</span>}>
          <div className="flex flex-wrap items-center justify-between gap-2 text-[12px]">
            <span className="text-ink-secondary">{q.data!.rules[a.rule]} · first {relativeTime(a.first_seen)} · last {relativeTime(a.last_seen)}{a.acknowledged_by ? ` · acknowledged by ${a.acknowledged_by}` : ''}{a.resolution ? ` · ${a.resolution}` : ''}</span>
            <span className="flex gap-1">
              {a.status === 'open' && <button type="button" className={btn} onClick={() => act.mutate({ id: a.alert_id, action: 'acknowledge' })}>Acknowledge</button>}
              {a.status !== 'resolved' ? <button type="button" className={btn} onClick={() => act.mutate({ id: a.alert_id, action: 'resolve' })}>Resolve</button>
                : <button type="button" className={btn} onClick={() => act.mutate({ id: a.alert_id, action: 'reopen' })}>Reopen</button>}
            </span>
          </div>
          {typeof a.detail.action === 'string' && <p className="mt-1 text-[12px]">{a.detail.action}</p>}
          {Array.isArray(a.detail.pages) && (
            <ul className="mt-1 max-h-32 overflow-auto text-[11px]">{(a.detail.pages as { url_key: string; why: string }[]).map((p) => <li key={p.url_key}><button type="button" className={link} onClick={() => goTo('urls', p.url_key)}>{p.url_key}</button> · {p.why}</li>)}</ul>
          )}
          <EventLinks ids={a.evidence} openEvent={openEvent} label="evidence" />
        </Card>
      ))}
      <Card title="Rules & thresholds">
        <ul className="space-y-1 text-[12px]">
          {Object.entries(q.data.rules).map(([k, label]) => (
            <li key={k} className="flex items-center justify-between gap-2"><span>{label}</span>
              <label className="flex items-center gap-1 text-[11px]"><input type="checkbox" checked={!muted.includes(k)} onChange={() => save.mutate({ muted_rules: muted.includes(k) ? muted.filter((m) => m !== k) : [...muted, k] })} aria-label={`Rule ${label} enabled`} />enabled</label></li>
          ))}
        </ul>
        <p className="mt-2 text-[11px] text-ink-muted">Thresholds: {Object.entries(q.data.thresholds).map(([k, v]) => `${k.replace(/_/g, ' ')} ${v}`).join(' · ')}</p>
      </Card>
      <Card title="Important pages">
        <p className="text-[12px] text-ink-secondary">Catalogue products, Agent Pages and the home page are always important. Add other URLs (one per line).</p>
        <textarea className={cn(input, 'mt-1 h-24 w-full')} value={important ?? (st.data?.important_urls ?? []).join('\n')} onChange={(e) => setImportant(e.target.value)} aria-label="Important URLs" />
        <button type="button" className={cn(primary, 'mt-1')} disabled={important == null || save.isPending} onClick={() => save.mutate({ important_urls: (important ?? '').split(/\s+/).filter(Boolean) }, { onSuccess: () => setImportant(null) })}>Save</button>
      </Card>
    </div>
  );
}
