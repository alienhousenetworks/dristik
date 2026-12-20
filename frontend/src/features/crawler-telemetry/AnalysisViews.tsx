import { useState } from 'react';
import { relativeTime } from '@/components/measurement/types';
import { cn } from '@/lib/cn';
import { Card, Empty, Loading, MutationError, Td, Th, Tile, btn, input, link, primary } from '@/features/brand-vault/ui';
import {
  useBots, useCMutation, useCrawlVsCitations, usePerformance, useSettings, useSummary, useTimeline, useVerification,
  type CrawlVsCitationRow, type CtSettings, type Intent, type PerfGroup, type Verification,
} from './api';
import {
  EventLinks, INTENT_LABEL, IntentBadge, NoData, RateText, ShareBar, SERIES, StackedBars, VER, VER_ORDER, VerificationBadge,
  fmtBytes, ms, num, type CViewProps,
} from './ui';

const INTENT_ORDER: Intent[] = ['RETRIEVAL', 'INDEXER', 'TRAINING', 'SHOPPING_AGENT', 'OTHER', 'UNKNOWN'];
const INTENT_COLOR = Object.fromEntries(INTENT_ORDER.map((k, i) => [k, k === 'UNKNOWN' ? 'var(--sev-info)' : SERIES[i]])) as Record<Intent, string>;

// ------------------------------------------------------------------------------ 1. dashboard
export function DashboardView({ pid, filters, openEvent, goTo }: CViewProps) {
  const q = useSummary(pid, filters);
  if (!q.data) return <Loading q={q} />;
  const s = q.data;
  const t = s.totals;
  if (!s.has_data) {
    return (
      <NoData>
        {s.sources === 0
          ? <>No traffic source is connected. <button type="button" className={link} onClick={() => goTo('integrations')}>Connect Cloudflare, CloudFront, Fastly or Vercel</button> to see which AI crawlers visit the site.</>
          : <>No crawler requests in the last {filters.days} days for these filters. Check the source's <button type="button" className={link} onClick={() => goTo('integrations')}>ingestion history</button>.</>}
      </NoData>
    );
  }
  return (
    <div className="space-y-4">
      <div className="grid gap-3 md:grid-cols-4">
        <Tile label="Crawler requests" value={num(t.requests)} sub={<>{num(t.ai_crawler_requests)} by AI-operated crawlers · {t.requests_per_day}/day</>} />
        <Tile label="Verified (IP)" value={num(t.verified_requests)} sub={<>AI crawlers verified: <RateText r={t.ai_verified_share} /></>} />
        <Tile label="Not verified" value={num(t.unverified_ip_requests + t.user_agent_only_requests)}
          sub={<>{num(t.unverified_ip_requests)} failed IP check · {num(t.user_agent_only_requests)} user agent only</>} />
        <Tile label="Unique URLs crawled" value={num(t.unique_urls)} sub={<>{num(t.ai_unique_urls)} by AI crawlers · {fmtBytes(t.bytes)} served</>} />
      </div>
      <div className="grid gap-3 md:grid-cols-4">
        <Tile label="403 responses" value={num(t.errors['403'])} sub={<button type="button" className={link} onClick={() => goTo('errors')}>Error analytics</button>} />
        <Tile label="404 responses" value={num(t.errors['404'])} sub="not found" />
        <Tile label="5xx responses" value={num(t.errors['5xx'])} sub="server errors" />
        <Tile label="WAF blocks" value={t.errors.waf_reporting.reported_by.length ? num(t.errors.waf_blocks) : '—'}
          sub={t.errors.waf_reporting.reported_by.length ? `reported by ${t.errors.waf_reporting.reported_by.join(', ')}` : 'not reported by your providers'} />
      </div>
      <Card title="Daily crawler requests by verification status">
        <StackedBars data={s.trend} x="day" keys={['verified', 'unverified', 'unverifiable']} ariaLabel="Daily crawler requests by verification status"
          labels={{ verified: 'Verified IP', unverified: 'Failed IP check', unverifiable: 'Not verifiable' }}
          colors={{ verified: VER.VERIFIED_IP.color, unverified: VER.UNVERIFIED_IP.color, unverifiable: VER.USER_AGENT_ONLY.color }} />
        <p className="mt-1 text-[11px] text-ink-muted">Crawlers are {t.share_of_all_traffic.value ?? '—'}% of all requests received from your CDN in this period. Latency p50 {ms(t.latency_ms.p50)} · p95 {ms(t.latency_ms.p95)}.</p>
      </Card>
      <div className="grid gap-4 md:grid-cols-2">
        <Card title="Bot intent">
          <ShareBar parts={INTENT_ORDER.map((k) => ({ key: k, label: INTENT_LABEL[k], value: s.intents.find((i) => i.intent === k)?.requests ?? 0, color: INTENT_COLOR[k] }))} />
          <ul className="mt-2 space-y-0.5 text-[11px]">
            {s.intents.map((i) => <li key={i.intent} className="flex items-center justify-between gap-2"><span>{i.label} · avg confidence {Math.round(i.avg_confidence * 100)}%</span><EventLinks ids={i.sample_event_ids} openEvent={openEvent} /></li>)}
          </ul>
        </Card>
        <Card title="Verification">
          <ShareBar parts={VER_ORDER.map((v) => ({ key: v, label: VER[v].label, value: s.verification.find((x) => x.verification === v)?.requests ?? 0, color: VER[v].color }))} />
          <p className="mt-2 text-[11px] text-ink-muted">Only requests whose IP passed the operator's published ranges or DNS check are verified. A matching user agent alone never is.</p>
        </Card>
      </div>
      <Card title="Crawlers" actions={<button type="button" className={btn} onClick={() => goTo('bots')}>Bot classification</button>}>
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead><tr><Th>Crawler</Th><Th>Requests</Th><Th>Verified</Th><Th>Failed IP</Th><Th>URLs</Th><Th>Errors</Th><Th>Bytes</Th><Th>Last seen</Th></tr></thead>
            <tbody>
              {s.bots.map((b) => (
                <tr key={b.bot} className="border-t border-line-subtle">
                  <Td><button type="button" className={link} onClick={() => goTo('bots', null, { bot: b.bot })}>{b.bot}</button> <span className="text-[11px] text-ink-muted">{b.operator}{b.ai ? ' · AI' : ''}</span></Td>
                  <Td>{num(b.requests)}</Td><Td><RateText r={b.verified_share} /></Td>
                  <Td className={b.unverified ? 'text-severity-critical' : ''}>{num(b.unverified)}</Td><Td>{num(b.urls)}</Td><Td>{num(b.errors)}</Td>
                  <Td>{fmtBytes(b.bytes)}</Td><Td>{relativeTime(b.last_seen)}</Td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
      <div className="grid gap-4 md:grid-cols-2">
        <Card title="Crawl frequency">
          <table className="w-full"><thead><tr><Th>Crawler</Th><Th>URLs</Th><Th>Revisited</Th><Th>Median days between visits</Th></tr></thead>
            <tbody>{s.crawl_frequency.slice(0, 12).map((c) => <tr key={c.bot} className="border-t border-line-subtle"><Td>{c.bot}</Td><Td>{num(c.urls)}</Td><Td>{num(c.revisited_urls)}</Td><Td>{c.median_days_between_visits ?? '—'}</Td></tr>)}</tbody></table>
        </Card>
        <Card title="Product-page coverage">
          {s.product_coverage.status === 'MEASURED' ? (
            <div className="space-y-1 text-[12px]">
              <p>{num(s.product_coverage.products)} catalogue products.</p>
              <p>Crawled by any crawler: <RateText r={s.product_coverage.crawled_any} /></p>
              <p>Crawled by AI crawlers: <RateText r={s.product_coverage.crawled_by_ai} /></p>
              <p>Crawled by verified crawlers: <RateText r={s.product_coverage.crawled_by_verified} /></p>
              {s.product_coverage.never_crawled.length > 0 && <p className="text-ink-secondary">Never crawled: {s.product_coverage.never_crawled.slice(0, 5).join(', ')}{s.product_coverage.never_crawled.length > 5 ? '…' : ''}</p>}
            </div>
          ) : <p className="text-[12px] text-ink-muted">{s.product_coverage.reason}</p>}
        </Card>
      </div>
      <Card title="Most crawled URLs" actions={<button type="button" className={btn} onClick={() => goTo('urls')}>URL explorer</button>}>
        <ul className="space-y-0.5 text-[12px]">
          {s.top_urls.map((u) => (
            <li key={u.url_key} className="flex justify-between gap-2"><button type="button" className={cn(link, 'truncate text-left')} onClick={() => goTo('urls', u.url_key)}>{u.url_key}</button>
              <span className="whitespace-nowrap text-ink-secondary">{num(u.requests)} · {u.bots} crawlers{u.errors ? ` · ${u.errors} errors` : ''}</span></li>
          ))}
        </ul>
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ 2. bot classification explorer
export function BotsView({ pid, filters, openEvent, goTo }: CViewProps) {
  const q = useBots(pid, filters);
  if (!q.data) return <Loading q={q} />;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-1 text-[12px]" role="group" aria-label="Filter by intent">
        <button type="button" className={cn(btn, !filters.intent && 'bg-elevated')} onClick={() => goTo('bots', null, { intent: '' })}>All intents</button>
        {INTENT_ORDER.map((i) => <button key={i} type="button" className={cn(btn, filters.intent === i && 'bg-elevated')} aria-pressed={filters.intent === i} onClick={() => goTo('bots', null, { intent: i })}>{INTENT_LABEL[i]}</button>)}
      </div>
      {q.data.bots.length === 0 ? <Empty>No crawler traffic for these filters.</Empty> : q.data.bots.map((b) => (
        <Card key={b.bot} title={<>{b.bot} <span className="text-[11px] font-normal text-ink-muted">{b.operator}{b.ai ? ' · AI-operated' : ''}</span></>}
          actions={<IntentBadge i={b.intent} confidence={b.intents[0]?.avg_confidence} />}>
          <div className="grid gap-3 text-[12px] md:grid-cols-3">
            <div>
              <p className="text-ink-secondary">Traffic</p>
              <p>{num(b.requests)} requests · {num(b.urls)} URLs · {num(b.ips)} IPs</p>
              <p className="text-ink-muted">First {relativeTime(b.first_seen)} · last {relativeTime(b.last_seen)}</p>
              {b.registry && <p className="mt-1 text-ink-secondary">{b.registry.note}</p>}
            </div>
            <div>
              <p className="text-ink-secondary">Classification</p>
              <ul>{b.intents.map((i) => <li key={i.intent}>{i.label}: {num(i.requests)} · confidence {Math.round(i.avg_confidence * 100)}%</li>)}</ul>
              <p className="mt-1 text-ink-secondary">Verification</p>
              <ul>{VER_ORDER.filter((v) => b.verification[v]).map((v) => <li key={v}><VerificationBadge v={v} /> {num(b.verification[v])}</li>)}</ul>
            </div>
            <div>
              <p className="text-ink-secondary">Evidence</p>
              <ul className="list-disc pl-4">{b.evidence.map((e) => <li key={e.text}>{e.text}</li>)}</ul>
              <EventLinks ids={b.sample_event_ids} openEvent={openEvent} label="source events" />
            </div>
          </div>
          {b.top_urls.length > 0 && <p className="mt-2 text-[11px] text-ink-secondary">Top URLs: {b.top_urls.map((u) => `${u.url_key} (${u.requests})`).join(' · ')}</p>}
        </Card>
      ))}
    </div>
  );
}

// ------------------------------------------------------------------------------ 3. IP verification status
export function VerificationView({ pid, filters, openEvent }: CViewProps) {
  const q = useVerification(pid, filters);
  const st = useSettings(pid);
  const [token, setToken] = useState('');
  const [cidrs, setCidrs] = useState('');
  const save = useCMutation<Partial<CtSettings>>(pid, 'put', () => '/settings');
  if (!q.data) return <Loading q={q} />;
  const v = q.data;
  const custom = st.data?.custom_ranges ?? {};
  const addRanges = () => {
    const list = cidrs.split(/[\s,]+/).filter(Boolean);
    save.mutate({ custom_ranges: { ...custom, [token]: list } }, { onSuccess: () => { setCidrs(''); } });
  };
  return (
    <div className="space-y-4">
      <p className="text-[12px] text-ink-secondary">{v.rule}</p>
      <Card title="Verification by crawler">
        {v.bots.length === 0 ? <Empty>No crawler requests in this period.</Empty> : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead><tr><Th>Crawler</Th>{VER_ORDER.map((s) => <Th key={s}>{VER[s].label}</Th>)}<Th>Method</Th></tr></thead>
              <tbody>
                {v.bots.map((b) => (
                  <tr key={b.bot} className="border-t border-line-subtle align-top">
                    <Td><b>{b.bot}</b><div className="text-[10px] text-ink-muted">{b.registry?.verification_method}</div></Td>
                    {VER_ORDER.map((s) => (
                      <Td key={s} className={b.states[s] && s === 'UNVERIFIED_IP' ? 'text-severity-critical' : ''}>
                        {num(b.states[s])}{b.sample_event_ids[s] && <div><EventLinks ids={b.sample_event_ids[s]} openEvent={openEvent} label="see" /></div>}
                      </Td>
                    ))}
                    <Td className="text-[11px]">{Object.keys(b.methods).join(', ') || '—'}</Td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      {v.bots.some((b) => b.spoofed_ips.length) && (
        <Card title="IPs that claimed a crawler and failed verification">
          <table className="w-full"><thead><tr><Th>Claimed</Th><Th>IP</Th><Th>Requests</Th><Th>Last seen</Th><Th>Why</Th></tr></thead>
            <tbody>{v.bots.flatMap((b) => b.spoofed_ips.map((s) => (
              <tr key={`${b.bot}${s.ip}`} className="border-t border-line-subtle"><Td>{b.bot}</Td><Td className="font-mono">{s.ip}</Td><Td>{num(s.requests)}</Td><Td>{relativeTime(s.last_seen)}</Td><Td className="text-[11px]">{s.detail}</Td></tr>
            )))}</tbody></table>
        </Card>
      )}
      <Card title="Crawler registry">
        <div className="overflow-x-auto">
          <table className="w-full"><thead><tr><Th>Crawler</Th><Th>Operator</Th><Th>Intent</Th><Th>How it is verified</Th><Th>Your ranges</Th></tr></thead>
            <tbody>{v.registry.map((r) => (
              <tr key={r.token} className="border-t border-line-subtle"><Td>{r.token}{r.robots_token_only && <div className="text-[10px] text-ink-muted">robots.txt token only</div>}</Td><Td>{r.operator}</Td>
                <Td><IntentBadge i={r.intent} /></Td><Td className="text-[11px]">{r.verification_method}</Td><Td className="font-mono text-[11px]">{(custom[r.token] ?? []).join(', ') || '—'}</Td></tr>
            ))}</tbody></table>
        </div>
        <div className="mt-3 flex flex-wrap items-end gap-2 text-[12px]">
          <label className="flex flex-col">Crawler<select className={input} value={token} onChange={(e) => setToken(e.target.value)} aria-label="Crawler for custom ranges">
            <option value="">Choose…</option>{v.registry.filter((r) => !r.robots_token_only).map((r) => <option key={r.token} value={r.token}>{r.token}</option>)}</select></label>
          <label className="flex flex-1 flex-col">IP ranges from the operator (CIDR, comma separated)<input className={input} value={cidrs} onChange={(e) => setCidrs(e.target.value)} placeholder="160.79.104.0/23" /></label>
          <button type="button" className={primary} disabled={!token || save.isPending} onClick={addRanges}>Save ranges</button>
        </div>
        <MutationError error={save.error} />
        <p className="mt-1 text-[11px] text-ink-muted">Ranges apply to newly received logs. Requests from these ranges become verified; others claiming the crawler become unverified.</p>
      </Card>
      <Card title="Published range lists">
        <ul className="space-y-0.5 text-[11px]">{v.range_lists.map((l) => <li key={`${l.token}${l.url}`}>{l.token}: <span className="font-mono">{l.url}</span> · {l.loaded_at ? `${l.prefixes} prefixes, loaded ${relativeTime(l.loaded_at)}` : 'loaded on first use'}</li>)}</ul>
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ 5. crawl timeline
export function TimelineView({ pid, filters }: CViewProps) {
  const [gran, setGran] = useState<'day' | 'hour'>('day');
  const [group, setGroup] = useState('bot');
  const q = useTimeline(pid, filters, gran, group);
  const colors = group === 'verification' ? Object.fromEntries(VER_ORDER.map((v) => [v, VER[v].color]))
    : group === 'intent' ? INTENT_COLOR : undefined;
  const labels = group === 'verification' ? Object.fromEntries(VER_ORDER.map((v) => [v, VER[v].label])) : group === 'intent' ? INTENT_LABEL : undefined;
  return (
    <Card title="Crawl timeline" actions={
      <div className="flex gap-2 text-[12px]">
        <select className={input} value={group} onChange={(e) => setGroup(e.target.value)} aria-label="Group by">
          <option value="bot">By crawler</option><option value="intent">By intent</option><option value="verification">By verification</option><option value="status">By HTTP status</option>
        </select>
        <select className={input} value={gran} onChange={(e) => setGran(e.target.value as 'day' | 'hour')} aria-label="Granularity"><option value="day">Daily</option><option value="hour">Hourly</option></select>
      </div>}>
      {!q.data ? <Loading q={q} /> : q.data.points.length === 0 ? <Empty>No crawler requests in this period.</Empty> : (
        <>
          <StackedBars data={q.data.points} keys={[...q.data.groups, ...(q.data.points.some((p) => p.other) ? ['other'] : [])]} colors={colors as Record<string, string> | undefined}
            labels={labels as Record<string, string> | undefined} height={300} ariaLabel={`Crawler requests ${gran === 'day' ? 'per day' : 'per hour'} grouped by ${group}`} />
          <details className="mt-2 text-[12px]"><summary className="cursor-pointer text-ink-secondary">Table view</summary>
            <div className="max-h-64 overflow-auto"><table className="w-full"><thead><tr><Th>{gran === 'day' ? 'Day' : 'Hour'}</Th>{q.data.groups.map((g) => <Th key={g}>{labels?.[g as Verification & Intent] ?? g}</Th>)}<Th>Other</Th></tr></thead>
              <tbody>{q.data.points.map((p) => <tr key={p.bucket} className="border-t border-line-subtle"><Td>{p.bucket}</Td>{q.data!.groups.map((g) => <Td key={g}>{num(p[g] as number)}</Td>)}<Td>{num(p.other)}</Td></tr>)}</tbody></table></div>
          </details>
        </>
      )}
    </Card>
  );
}

// ------------------------------------------------------------------------------ 9. CDN performance
function PerfTable<R extends PerfGroup>({ rows, k, label }: { rows: R[]; k: keyof R & string; label: string }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full"><thead><tr><Th>{label}</Th><Th>Requests</Th><Th>p50</Th><Th>p95</Th><Th>p99</Th><Th>Cache hit</Th><Th>Bytes</Th></tr></thead>
        <tbody>{rows.map((r) => (
          <tr key={String(r[k])} className="border-t border-line-subtle"><Td>{String(r[k])}</Td><Td>{num(r.requests)}</Td><Td>{ms(r.latency_ms.p50)}</Td><Td>{ms(r.latency_ms.p95)}</Td>
            <Td>{ms(r.latency_ms.p99)}</Td><Td><RateText r={r.cache_hit_ratio} /></Td><Td>{fmtBytes(r.bytes)}</Td></tr>
        ))}</tbody></table>
    </div>
  );
}

export function PerformanceView({ pid, filters }: CViewProps) {
  const q = usePerformance(pid, filters);
  if (!q.data) return <Loading q={q} />;
  const p = q.data;
  if (!p.requests) return <Empty>No crawler requests in this period.</Empty>;
  return (
    <div className="space-y-4">
      <div className="grid gap-3 md:grid-cols-4">
        <Tile label="Latency p50" value={ms(p.latency_ms.p50)} sub={`${num(p.latency_ms.n)} requests with timing`} />
        <Tile label="Latency p95" value={ms(p.latency_ms.p95)} sub={`p99 ${ms(p.latency_ms.p99)}`} />
        <Tile label="Cache hit ratio" value={p.cache_hit_ratio.value == null ? '—' : `${p.cache_hit_ratio.value}%`} sub="of requests with a cache status" />
        <Tile label="Bytes served to crawlers" value={fmtBytes(p.bytes)} sub={`${num(p.requests)} requests`} />
      </div>
      <Card title="Bandwidth to crawlers per day">
        <StackedBars data={p.bandwidth.map((b) => ({ ...b, MB: Math.round((b.bytes / 1048576) * 10) / 10 }))} x="day" keys={['MB']} ariaLabel="Megabytes served to crawlers per day" />
      </Card>
      <Card title="By provider"><PerfTable rows={p.by_provider} k="provider" label="Provider" /></Card>
      <Card title="By crawler"><PerfTable rows={p.by_bot} k="bot" label="Crawler" /></Card>
      <Card title="By edge location"><PerfTable rows={p.by_edge} k="edge" label="Edge" /></Card>
      <p className="text-[11px] text-ink-muted">{p.latency_basis}</p>
    </div>
  );
}

const BUCKET_META: Record<CrawlVsCitationRow['bucket'], { label: string; cls: string }> = {
  cited_with_crawl_errors: { label: 'Cited + crawl errors', cls: 'bg-red-500/15 text-red-700 dark:text-red-300' },
  crawled_and_cited: { label: 'Crawled & cited', cls: 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300' },
  cited_not_crawled: { label: 'Cited, not crawled', cls: 'bg-amber-500/15 text-amber-700 dark:text-amber-300' },
  crawled_not_cited: { label: 'Crawled, not cited', cls: 'bg-elevated text-ink-secondary' },
};

export function CitationsLinkView({ pid, filters, goTo }: CViewProps) {
  const [bucket, setBucket] = useState<string>('');
  const q = useCrawlVsCitations(pid, filters);
  if (!q.data) return <Loading q={q} />;
  const d = q.data;
  if (!d.has_crawl_data && !d.has_citation_data) {
    return <Empty>Connect a crawler log source or run AI Visibility checks to join crawl logs with citations.</Empty>;
  }
  const rows = bucket ? d.rows.filter((r) => r.bucket === bucket) : d.rows;
  return (
    <div className="space-y-4">
      <div className="grid gap-3 md:grid-cols-4">
        <Tile label="Crawled & cited" value={num(d.totals.crawled_and_cited)} sub={`${d.totals.citation_rate_of_crawled.value ?? '—'}% of crawled URLs cited`} />
        <Tile label="Cited with crawl errors" value={num(d.totals.cited_with_crawl_errors)} sub="Access risk on cited pages" />
        <Tile label="Crawled, not cited" value={num(d.totals.crawled_not_cited)} sub="Content / authority gap" />
        <Tile label="Cited, not crawled" value={num(d.totals.cited_not_crawled)} sub={`${d.totals.crawl_coverage_of_cited.value ?? '—'}% of cited URLs crawled`} />
      </div>
      <Card
        title="URL crawl-to-citation join"
        actions={
          <select className={input} value={bucket} onChange={(e) => setBucket(e.target.value)} aria-label="Filter status bucket">
            <option value="">All buckets ({d.rows.length})</option>
            {(Object.keys(BUCKET_META) as CrawlVsCitationRow['bucket'][]).map((k) => (
              <option key={k} value={k}>{BUCKET_META[k].label}</option>
            ))}
          </select>
        }
      >
        {rows.length === 0 ? (
          <Empty>No URLs match this bucket in the selected period.</Empty>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-[12px]">
              <thead>
                <tr>
                  <Th>URL</Th><Th>Status</Th><Th>Crawls (AI)</Th><Th>Errors</Th><Th>Citations</Th><Th>Engines</Th><Th>Lag (days)</Th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.url_key} className="border-t border-line-subtle">
                    <Td className="max-w-xs truncate font-mono text-[11px]">
                      <button type="button" className={link} onClick={() => goTo('urls', r.url_key)}>{r.url_key}</button>
                    </Td>
                    <Td>
                      <span className={cn('rounded-full px-2 py-0.5 text-[11px] font-medium', BUCKET_META[r.bucket].cls)}>
                        {BUCKET_META[r.bucket].label}
                      </span>
                    </Td>
                    <Td>{num(r.crawl_requests)} ({num(r.ai_crawl_requests)})</Td>
                    <Td>{num(r.crawl_errors)}</Td>
                    <Td>{num(r.citations)}</Td>
                    <Td className="text-[11px] text-ink-secondary">{r.engines.join(', ') || '—'}</Td>
                    <Td>{r.crawl_to_citation_lag_days == null ? '—' : r.crawl_to_citation_lag_days}</Td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
