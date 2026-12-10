import { useEffect, useState } from 'react';
import { relativeTime } from '@/components/measurement/types';
import { cn } from '@/lib/cn';
import { Card, Empty, Loading, MutationError, Td, Th, Tile, btn, input, link, primary, sel } from '@/features/brand-vault/ui';
import {
  useAMutation, useBotAccess, useCacheHealth, useDeployments, useKeys, useMeta, usePages, useScript, useSettings, useTokens,
  type Decision, type Settings,
} from './api';
import type { AViewProps } from './AgentPagesPage';
import { DeploymentLog, PagePicker, StateBadge, num, shortUrl } from './PageViews';

// ------------------------------------------------------------------------------ 4. token reduction
export function TokensView({ pid, goTo }: AViewProps) {
  const t = useTokens(pid);
  if (!t.data) return <Loading q={t} />;
  const d = t.data;
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Tile label="Pages measured" value={d.pages.length} />
        <Tile label="Original HTML tokens" value={num(d.total_original)} />
        <Tile label="Agent Page (Markdown) tokens" value={num(d.total_markdown)} />
        <Tile label="Token reduction" value={d.total_reduction_pct === null ? 'n/a' : `${d.total_reduction_pct}%`} />
      </div>
      <p className="text-[11px] text-ink-muted">Token counts are {d.method}. Each AI system tokenises differently, so treat them as comparable estimates, not billing figures. Content preservation counts the page's own words that reach the Agent Page, excluding navigation and widgets that were removed on purpose.</p>
      <Card title="Per page">
        {d.pages.length === 0 ? <Empty>No compiled pages yet.</Empty> : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead><tr><Th>Page</Th><Th>Original HTML</Th><Th>Main content HTML</Th><Th>Extracted text</Th><Th>Clean HTML</Th><Th>Markdown</Th><Th>Markup removed</Th><Th>Content : markup</Th><Th>Preserved</Th><Th>Reduction</Th></tr></thead>
              <tbody>{d.pages.map((r) => (
                <tr key={r.page_id} className="border-t border-line-subtle">
                  <Td><button type="button" className={cn(link, 'max-w-[16rem] truncate text-left')} title={r.url} onClick={() => goTo('versions', r.page_id)}>{shortUrl(r.url)}</button> <span className="text-[10px] text-ink-muted">v{r.version_no}</span></Td>
                  <Td>{num(r.original_html)}</Td><Td>{num(r.main_content_html)}</Td><Td>{num(r.extracted_content)}</Td><Td>{num(r.clean_html)}</Td>
                  <Td>{num(r.markdown)}</Td><Td>{num(r.removed_markup_overhead)}</Td>
                  <Td>{r.content_to_markup_ratio === null ? '—' : `${Math.round(r.content_to_markup_ratio * 100)}%`}</Td>
                  <Td className={r.content_preservation_pct < 90 ? 'text-severity-high' : ''}>{r.content_preservation_pct}%</Td>
                  <Td>
                    <div className="flex items-center gap-2">
                      <div className="h-2 w-20 rounded-full bg-elevated" aria-hidden>
                        <div className="h-2 rounded-full bg-accent" style={{ width: `${Math.max(0, Math.min(100, r.token_reduction_pct ?? 0))}%` }} />
                      </div>
                      <span>{r.token_reduction_pct === null ? '—' : `${r.token_reduction_pct}%`}</span>
                    </div>
                  </Td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ 5. edge deployment
export function EdgeView({ pid, focus }: AViewProps) {
  const meta = useMeta(pid);
  const st = useSettings(pid);
  const keys = useKeys(pid);
  const deps = useDeployments(pid);
  const [platform, setPlatform] = useState<string | null>(null);
  const plat = platform ?? st.data?.platform ?? null;
  const script = useScript(pid, plat);
  const [newKey, setNewKey] = useState<string | null>(null);
  const [verifyPage, setVerifyPage] = useState<string | null>(focus);
  const [origin, setOrigin] = useState('');
  useEffect(() => { setOrigin(st.data?.origin_url ?? ''); }, [st.data?.origin_url]);
  const save = useAMutation<Partial<Settings>>(pid, 'put', () => '/settings');
  const createKey = useAMutation<Record<string, never>, { key: string }>(pid, 'post', () => '/edge/keys', () => ({}));
  const revoke = useAMutation<{ id: string }>(pid, 'delete', (b) => `/edge/keys/${b.id}`);
  const verify = useAMutation<{ id: string }, { status: string; results: { check: string; status: string; detail?: string; agent_page_header?: string | null }[] }>(pid, 'post', (b) => `/pages/${b.id}/verify`, () => ({}));
  if (!st.data || !meta.data) return <Loading q={st.data ? meta : st} />;
  const s = st.data;
  const activeKeys = (keys.data?.keys ?? []).filter((k) => !k.revoked_at);
  const copy = (text: string) => void navigator.clipboard?.writeText(text);
  return (
    <div className="space-y-4">
      <MutationError error={save.error ?? createKey.error ?? revoke.error ?? verify.error} />
      <Card title="How delivery works">
        <ol className="list-decimal space-y-0.5 pl-5 text-[12px]">
          <li>A request arrives at your CDN. Only page requests whose user agent names a known AI crawler go any further; everything else reaches your site untouched.</li>
          <li>The edge asks Dristik. Dristik verifies the crawler against its operator's published IP ranges or DNS. Spoofed or unverifiable crawlers get your normal page.</li>
          <li>A verified, allowed crawler gets the published Agent Page, if it still matches your live page and was checked recently. Otherwise, the normal page.</li>
          <li>Any error or timeout serves the normal page. People never receive an Agent Page.</li>
        </ol>
      </Card>
      <Card title="1 · Edge key">
        {newKey && (
          <div className="mb-2 rounded-card border border-severity-high/40 p-2 text-[12px]">
            Copy this key now; it will not be shown again: <code className="break-all font-mono">{newKey}</code> <button type="button" className={btn} onClick={() => copy(newKey)}>Copy</button>
          </div>
        )}
        {activeKeys.length === 0 ? <p className="text-[12px] text-ink-muted">No edge key yet.</p> : (
          <ul className="text-[12px]">{activeKeys.map((k) => (
            <li key={k.key_id} className="flex items-center gap-2"><code>{k.prefix}…</code><span className="text-ink-muted">created {relativeTime(k.created_at)}{k.last_used_at ? `, last used ${relativeTime(k.last_used_at)}` : ', never used'}</span>
              <button type="button" className={btn} onClick={() => { if (window.confirm('Revoke this key? Edges using it fall back to the normal page.')) revoke.mutate({ id: k.key_id }); }}>Revoke</button></li>
          ))}</ul>
        )}
        <button type="button" className={cn(btn, 'mt-2')} disabled={createKey.isPending} onClick={() => createKey.mutate({}, { onSuccess: (r) => setNewKey(r.key) })}>Create edge key</button>
      </Card>
      <Card title="2 · Install on your CDN">
        <div className="flex flex-wrap gap-1" role="radiogroup" aria-label="Platform">
          {Object.entries(meta.data.platforms).map(([k, name]) => (
            <button key={k} type="button" role="radio" aria-checked={plat === k} className={cn(btn, plat === k && 'bg-elevated font-medium')}
              onClick={() => { setPlatform(k); save.mutate({ platform: k }); }}>{name}</button>
          ))}
        </div>
        {plat === 'cloudfront' && (
          <form className="mt-2 flex items-center gap-2" onSubmit={(e) => { e.preventDefault(); save.mutate({ origin_url: origin }); }}>
            <input className={cn(input, 'max-w-md')} placeholder="Origin URL, e.g. https://origin.example.com" value={origin} onChange={(e) => setOrigin(e.target.value)} aria-label="Origin URL" />
            <button type="submit" className={btn}>Save origin</button>
          </form>
        )}
        {script.data && (
          <div className="mt-3 space-y-2">
            <ol className="list-decimal space-y-0.5 pl-5 text-[12px]">{script.data.setup.map((x) => <li key={x}>{x}</li>)}</ol>
            <div className="flex items-center justify-between"><span className="font-mono text-[11px]">{script.data.filename}</span><button type="button" className={btn} onClick={() => copy(script.data!.code)}>Copy code</button></div>
            <pre className="max-h-96 overflow-auto rounded-control bg-elevated p-3 text-[11px]">{script.data.code}</pre>
            <ul className="list-disc pl-5 text-[11px] text-ink-secondary">{script.data.notes.map((n) => <li key={n}>{n}</li>)}</ul>
          </div>
        )}
      </Card>
      <Card title="3 · Verify delivery">
        <div className="flex flex-wrap items-center gap-2">
          <PagePicker pid={pid} value={verifyPage} onChange={setVerifyPage} />
          <button type="button" className={primary} disabled={!verifyPage || verify.isPending} onClick={() => verifyPage && verify.mutate({ id: verifyPage })}>{verify.isPending ? 'Checking the live site…' : 'Verify deployment'}</button>
        </div>
        <p className="mt-1 text-[11px] text-ink-muted">Fetches the live URL three ways: as a verified crawler (with a signed, short-lived probe header), as a crawler user agent from an unverified IP, and as a person. Works before delivery is turned on.</p>
        {verify.data && (
          <ul className="mt-2 space-y-0.5 text-[12px]">
            {verify.data.results.map((r) => <li key={r.check} className={r.status === 'pass' ? 'text-status-ok' : 'text-severity-critical'}>{r.status === 'pass' ? '✓' : '✗'} {r.check}{r.detail ? ` (${r.detail})` : ''}{r.agent_page_header ? ` · X-Agent-Page: ${r.agent_page_header}` : ''}</li>)}
          </ul>
        )}
      </Card>
      <Card title="4 · Turn delivery on">
        <label className="flex items-center gap-2 text-[12px]">
          <input type="checkbox" checked={s.enabled} disabled={save.isPending} onChange={(e) => save.mutate({ enabled: e.target.checked })} />
          Serve published Agent Pages to verified AI crawlers
        </label>
        <label className="mt-1 flex items-center gap-2 text-[12px]">
          <input type="checkbox" checked={s.serve_markdown_on_accept} onChange={(e) => save.mutate({ serve_markdown_on_accept: e.target.checked })} />
          Serve Markdown when a crawler asks for text/markdown
        </label>
        <label className="mt-1 flex items-center gap-2 text-[12px]">Edge timeout
          <input type="number" className={cn(input, 'w-24')} defaultValue={s.edge_timeout_ms} min={200} max={10000} onBlur={(e) => save.mutate({ edge_timeout_ms: Number(e.target.value) })} aria-label="Edge timeout in milliseconds" /> ms, then the normal page
        </label>
      </Card>
      <Card title="Deployment log"><DeploymentLog rows={deps.data?.deployments ?? []} /></Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ 6. cache health
export function CacheView({ pid, goTo }: AViewProps) {
  const ch = useCacheHealth(pid);
  const st = useSettings(pid);
  const check = useAMutation<{ id: string }, { result: string }>(pid, 'post', (b) => `/pages/${b.id}/check`, () => ({}));
  const inval = useAMutation<{ id: string }>(pid, 'post', (b) => `/pages/${b.id}/invalidate`, () => ({}));
  const save = useAMutation<Partial<Settings>>(pid, 'put', () => '/settings');
  if (!ch.data || !st.data) return <Loading q={ch.data ? st : ch} />;
  const s = st.data;
  const numField = (k: 'check_interval_hours' | 'freshness_max_hours' | 'min_preservation' | 'max_added_words', label: string, suffix: string) => (
    <label className="flex items-center gap-2 text-[12px]">{label}
      <input type="number" className={cn(input, 'w-20')} defaultValue={s[k]} onBlur={(e) => Number(e.target.value) !== s[k] && save.mutate({ [k]: Number(e.target.value) })} aria-label={label} />{suffix}
    </label>
  );
  return (
    <div className="space-y-4">
      <MutationError error={check.error ?? inval.error ?? save.error} />
      <Card title="Cache and freshness policy">
        <ul className="space-y-0.5 text-[12px]">{Object.entries(ch.data.policy).map(([k, v]) => <li key={k}><span className="text-ink-secondary">{k.replace(/_/g, ' ')}:</span> {String(v)}</li>)}</ul>
        <div className="mt-3 grid gap-2 md:grid-cols-2">
          {numField('check_interval_hours', 'Re-check each page every', 'hours')}
          {numField('freshness_max_hours', 'Stop serving if not confirmed within', 'hours')}
          {numField('min_preservation', 'Minimum text preserved', '%')}
          {numField('max_added_words', 'Maximum words not on the page', 'words')}
          <label className="flex items-center gap-2 text-[12px]"><input type="checkbox" checked={s.auto_update} onChange={(e) => save.mutate({ auto_update: e.target.checked })} />Recompile automatically when a page changes</label>
          <label className="flex items-center gap-2 text-[12px]"><input type="checkbox" checked={s.auto_publish} onChange={(e) => save.mutate({ auto_publish: e.target.checked })} />Publish automatically when every safety check passes</label>
          <label className="flex items-center gap-2 text-[12px]"><input type="checkbox" checked={s.require_separate_approver} onChange={(e) => save.mutate({ require_separate_approver: e.target.checked })} />Require a second person to approve</label>
        </div>
      </Card>
      <Card title="Pages">
        {ch.data.pages.length === 0 ? <Empty>No Agent Pages yet.</Empty> : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead><tr><Th>Page</Th><Th>State</Th><Th>Live version</Th><Th>Matches live page</Th><Th>Last confirmed</Th><Th>Next check</Th><Th>Last 7 days</Th><Th /></tr></thead>
              <tbody>{ch.data.pages.map((r) => (
                <tr key={r.page_id} className="border-t border-line-subtle align-top">
                  <Td><button type="button" className={cn(link, 'max-w-[14rem] truncate text-left')} title={r.url} onClick={() => goTo('versions', r.page_id)}>{shortUrl(r.url)}</button>
                    {r.source_status && r.source_status !== 200 && <div className="text-[10px] text-severity-critical">live page: HTTP {r.source_status || 'unreachable'}</div>}</Td>
                  <Td><StateBadge s={r.state} /></Td>
                  <Td>{r.deployed_version_no ? <>v{r.deployed_version_no}<div className="font-mono text-[10px] text-ink-muted">{r.edge_cache_key}</div></> : '—'}</Td>
                  <Td>{r.parity ? <span className={r.parity.status === 'match' ? 'text-status-ok' : 'text-severity-high'} title={r.parity.detail}>{r.parity.status === 'match' ? 'Yes' : 'No: changed'}</span> : '—'}</Td>
                  <Td className={r.fresh ? '' : 'text-severity-high'}>{r.checked_hours_ago === null ? 'never' : `${r.checked_hours_ago} h ago`}<div className="text-[10px] text-ink-muted">limit {r.freshness_max_hours} h</div></Td>
                  <Td>in {r.next_check_in_hours} h</Td>
                  <Td className="text-[11px]">{r.requests_7d.served} served · {r.requests_7d.fell_back} normal
                    {Object.entries(r.requests_7d.reasons).map(([k, n]) => <div key={k} className="text-ink-muted">{k.replace(/_/g, ' ')}: {n}</div>)}</Td>
                  <Td>
                    <div className="flex flex-col gap-1">
                      <button type="button" className={btn} disabled={check.isPending} onClick={() => check.mutate({ id: r.page_id })}>Check now</button>
                      {r.deployed_version_id && <button type="button" className={btn} disabled={inval.isPending} onClick={() => inval.mutate({ id: r.page_id })}>Invalidate</button>}
                    </div>
                  </Td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
        {check.data && <p className="mt-2 text-[12px]">Check result: {check.data.result.replace(/_/g, ' ')}.</p>}
        <p className="mt-2 text-[11px] text-ink-muted">Invalidate stops serving a page's Agent Page until the next check confirms it still matches the live page.</p>
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ 7. bot accessibility
const POLICY: Record<string, { text: string; cls: string }> = {
  eligible: { text: 'Eligible (if verified)', cls: 'text-status-ok' },
  blocked: { text: 'Blocked', cls: 'text-severity-critical' },
  operator_not_allowed: { text: 'Operator not allowed', cls: 'text-ink-secondary' },
  unverifiable: { text: 'Unverifiable: not served', cls: 'text-severity-high' },
};
const SAMPLE_UA: Record<string, string> = {
  GPTBot: 'Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); compatible; GPTBot/1.2; +https://openai.com/gptbot',
  'OAI-SearchBot': 'Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); compatible; OAI-SearchBot/1.0; +https://openai.com/searchbot',
  PerplexityBot: 'Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; PerplexityBot/1.0; +https://perplexity.ai/perplexitybot)',
  ClaudeBot: 'Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; ClaudeBot/1.0; +claudebot@anthropic.com)',
  Googlebot: 'Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)',
  Person: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36',
};

export function BotsView({ pid }: AViewProps) {
  const ba = useBotAccess(pid);
  const st = useSettings(pid);
  const pages = usePages(pid);
  const save = useAMutation<Partial<Settings>>(pid, 'put', () => '/settings');
  const sim = useAMutation<{ url: string; user_agent: string; ip: string; accept: string }, Decision>(pid, 'post', () => '/simulate');
  const [url, setUrl] = useState('');
  const [ua, setUa] = useState('GPTBot');
  const [ip, setIp] = useState('');
  const [md, setMd] = useState(false);
  if (!ba.data || !st.data) return <Loading q={ba.data ? st : ba} />;
  const s = st.data;
  const operators = [...new Set(ba.data.bots.map((b) => b.operator))];
  const toggleOp = (op: string) => save.mutate({ allowed_operators: s.allowed_operators.includes(op) ? s.allowed_operators.filter((x) => x !== op) : [...s.allowed_operators, op] });
  const toggleBlock = (t: string) => save.mutate({ blocked_bots: s.blocked_bots.includes(t) ? s.blocked_bots.filter((x) => x !== t) : [...s.blocked_bots, t] });
  const firstUrl = pages.data?.pages[0]?.url ?? '';
  return (
    <div className="space-y-4">
      <MutationError error={save.error ?? sim.error} />
      <Card title="Access policy">
        <p className="text-[12px] text-ink-secondary">Operators whose crawlers may receive Agent Pages:</p>
        <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
          {operators.map((op) => <label key={op} className="flex items-center gap-1 text-[12px]"><input type="checkbox" checked={s.allowed_operators.includes(op)} onChange={() => toggleOp(op)} />{op}</label>)}
        </div>
        <label className="mt-2 flex items-center gap-2 text-[12px]"><input type="checkbox" checked={s.allow_unverifiable} onChange={(e) => save.mutate({ allow_unverifiable: e.target.checked })} />
          Also serve crawlers whose operator publishes no way to verify them (anyone can claim to be one of them)</label>
        <p className="mt-2 text-[11px] text-ink-muted">robots.txt: {Object.entries(ba.data.robots).map(([h, v]) => `${shortUrl(h)} ${v}`).join(' · ') || 'no pages yet'}. Agent Pages do not override robots.txt: a crawler that respects it will not request disallowed pages.</p>
      </Card>
      <Card title="AI crawlers">
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead><tr><Th>Crawler</Th><Th>Operator</Th><Th>Purpose</Th><Th>How it is verified</Th><Th>Policy</Th><Th>robots.txt</Th><Th>Last 30 days</Th><Th /></tr></thead>
            <tbody>{ba.data.bots.map((b) => (
              <tr key={b.token} className="border-t border-line-subtle align-top">
                <Td className="font-medium">{b.token}</Td><Td>{b.operator}</Td><Td>{b.purpose.replace('_', ' ')}</Td>
                <Td className={b.verifiable || b.verification_method.startsWith('customer') ? '' : 'text-ink-muted'}>{b.verification_method}</Td>
                <Td className={POLICY[b.policy]?.cls}>{POLICY[b.policy]?.text ?? b.policy}</Td>
                <Td>{b.robots_disallowed_pages.length ? <span className="text-severity-high" title={b.robots_disallowed_pages.join('\n')}>{b.robots_disallowed_pages.length} pages disallowed</span> : 'allowed'}</Td>
                <Td className="text-[11px]">{Object.keys(b.requests_30d).length === 0 ? '—' : Object.entries(b.requests_30d).map(([k, n]) => <div key={k}>{k.replace(/_/g, ' ')}: {n}</div>)}</Td>
                <Td><button type="button" className={btn} onClick={() => toggleBlock(b.token)}>{s.blocked_bots.includes(b.token) ? 'Unblock' : 'Block'}</button></Td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      </Card>
      <Card title="Test a request">
        <form className="grid gap-2 md:grid-cols-[2fr_1fr_1fr_auto_auto]" onSubmit={(e) => { e.preventDefault(); sim.mutate({ url: url || firstUrl, user_agent: SAMPLE_UA[ua] ?? ua, ip, accept: md ? 'text/markdown' : 'text/html' }); }}>
          <input className={input} placeholder={firstUrl || 'https://…'} value={url} onChange={(e) => setUrl(e.target.value)} aria-label="URL" />
          <select className={sel} value={ua} onChange={(e) => setUa(e.target.value)} aria-label="User agent">{Object.keys(SAMPLE_UA).map((k) => <option key={k} value={k}>{k}</option>)}</select>
          <input className={input} placeholder="Client IP" value={ip} onChange={(e) => setIp(e.target.value)} aria-label="Client IP" />
          <label className="flex items-center gap-1 text-[12px]"><input type="checkbox" checked={md} onChange={(e) => setMd(e.target.checked)} />wants Markdown</label>
          <button type="submit" className={primary} disabled={sim.isPending}>Test</button>
        </form>
        {sim.data && (
          <div className="mt-2 text-[12px]">
            <p className={sim.data.decision === 'serve' ? 'text-status-ok' : 'text-ink-primary'}><b>{sim.data.decision === 'serve' ? `Agent Page v${sim.data.version_no} (${sim.data.format})` : 'Normal page'}</b>: {sim.data.reason_text}</p>
            {sim.data.verification && <p className="text-ink-secondary">Verification: {sim.data.verification}{sim.data.verification_detail ? `: ${sim.data.verification_detail}` : ''}</p>}
          </div>
        )}
        <p className="mt-1 text-[11px] text-ink-muted">Shows what the edge would do. Nothing is logged. Verification looks up the operator's published IP list and DNS for real.</p>
      </Card>
    </div>
  );
}
