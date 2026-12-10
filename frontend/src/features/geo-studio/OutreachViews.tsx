import { useEffect, useState } from 'react';
import { btn, Card, Empty, input, link, primary, sel, Td, Th, Tile } from '@/features/brand-vault/ui';
import {
  label, useCampaigns, useGMutation, useOutreachApprovals, useOutreachMeta, useOutreachResults, useProspect, useProspects, when,
  type CampaignPerf, type Message, type OutreachMeta, type ProspectDetail,
} from './api';
import { Badge, Err, Score } from './ui';

export interface OViewProps { pid: string; focus: string | null; open: (prospectId: string | null, view?: string) => void }

// ------------------------------------------------------------------------------ 1. prospect discovery
export function DiscoveryView({ pid, open }: OViewProps) {
  const meta = useOutreachMeta(pid);
  const [status, setStatus] = useState('');
  const [kind, setKind] = useState('');
  const [gap, setGap] = useState(false);
  const list = useProspects(pid, { status, kind });
  const disc = useGMutation<Record<string, never>, { added: number; updated: number; reason?: string | null }>(pid, 'post', () => '/outreach/discover', () => ({ include_backlink_gap: gap }));
  return (
    <div className="space-y-3">
      <Card title="Discover prospects" actions={
        <span className="flex items-center gap-2 text-[12px]">
          <label className="flex items-center gap-1"><input type="checkbox" checked={gap} onChange={(e) => setGap(e.target.checked)} /> include backlink gap (uses provider credits)</label>
          <button type="button" className={primary} disabled={disc.isPending} onClick={() => disc.mutate({})}>{disc.isPending ? 'Discovering…' : 'Discover'}</button>
        </span>}>
        <p className="text-[12px] text-ink-secondary">Prospects come from sites AI answers and AI Overviews cite instead of you, monitored AI answers without you, and (optionally) sites linking to competitors but not to you. Each keeps the evidence it was selected on.</p>
        {disc.data && <p className="mt-1 text-[12px]">{disc.data.added} new, {disc.data.updated} updated.{disc.data.reason ? ` ${disc.data.reason}` : ''}</p>}
        <Err error={disc.error} />
      </Card>
      <Card title="Prospects" actions={
        <span className="flex gap-2">
          <select className={sel} aria-label="Status filter" value={status} onChange={(e) => setStatus(e.target.value)}><option value="">All statuses</option>{meta.data?.statuses.map((s) => <option key={s} value={s}>{label(s)}</option>)}</select>
          <select className={sel} aria-label="Kind filter" value={kind} onChange={(e) => setKind(e.target.value)}><option value="">All kinds</option>
            {['editorial', 'industry', 'comparison', 'review', 'resource', 'competitor_citer', 'community'].map((k) => <option key={k} value={k}>{label(k)}</option>)}</select>
        </span>}>
        {!list.data?.length ? <Empty>No prospects yet. Run discovery.</Empty> : (
          <table className="w-full text-[12px]"><thead><tr><Th>Domain</Th><Th>Kind</Th><Th>Score</Th><Th>Why selected</Th><Th>Eligible</Th><Th>Status</Th></tr></thead>
            <tbody>{list.data.map((p) => (
              <tr key={p.prospect_id}>
                <Td><button type="button" className={link} onClick={() => open(p.prospect_id, 'opportunities')}>{p.domain}</button>{p.do_not_contact ? <span className="ml-1 text-[10px] text-severity-critical">do not contact</span> : null}</Td>
                <Td>{label(p.kind)}</Td><Td><Score v={p.score} /></Td><Td className="max-w-md text-ink-secondary">{p.reasons[0] ?? '—'}{p.reasons.length > 1 ? ` (+${p.reasons.length - 1})` : ''}</Td>
                <Td>{p.factors.eligibility ? (p.factors.eligibility.eligible ? <Badge value="pass" text="yes" /> : <Badge value="warn" text="no" />) : '—'}</Td><Td><Badge value={p.status} /></Td>
              </tr>))}</tbody></table>
        )}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ 2. citation opportunities (one prospect: evidence, scoring, qualification)
function ProspectHeader({ p, open }: { p: ProspectDetail; open: OViewProps['open'] }) {
  return (
    <div className="flex flex-wrap items-center gap-2 text-[12px]">
      <button type="button" className={btn} onClick={() => open(null, 'discovery')}>← All prospects</button>
      <strong className="text-[14px]">{p.domain}</strong><Badge value={p.status} /><span className="text-ink-muted">{label(p.kind)} · score <Score v={p.score} /></span>
    </div>
  );
}

function useFocused(pid: string, focus: string | null) {
  return useProspect(pid, focus);
}

export function OpportunitiesView({ pid, focus, open }: OViewProps) {
  const meta = useOutreachMeta(pid);
  const q = useFocused(pid, focus);
  const camps = useCampaigns(pid);
  const [note, setNote] = useState('');
  const [campaign, setCampaign] = useState('');
  const [contact, setContact] = useState({ email: '', name: '', source: '' });
  const inspect = useGMutation<{ id: string }>(pid, 'post', (b) => `/outreach/prospects/${b.id}/inspect`, () => ({}));
  const decide = useGMutation<{ id: string; action: string }>(pid, 'post', (b) => `/outreach/prospects/${b.id}/decide`, (b) => ({ action: b.action, note, campaign_id: campaign || null }));
  const add = useGMutation<{ id: string }>(pid, 'post', (b) => `/outreach/prospects/${b.id}/contacts`, () => contact);
  if (!focus) return <DiscoveryView pid={pid} focus={null} open={open} />;
  const p = q.data;
  if (!p) return q.isLoading ? <p className="text-[12px] text-ink-muted">Loading…</p> : <Err error={q.error} />;
  const f = p.factors.factors ?? {};
  const insp = p.inspection;
  return (
    <div className="space-y-3">
      <ProspectHeader p={p} open={open} />
      <div className="grid gap-3 lg:grid-cols-2">
        <Card title="Why this prospect was selected">
          <ul className="space-y-1 text-[12px]">{p.evidence.map((e, i) => (
            <li key={i}><Badge value="pending" text={label(e.source)} /> {e.detail}{e.url ? <> — <a className={link} href={e.url} target="_blank" rel="noreferrer">{e.url}</a></> : null}</li>))}</ul>
          {!p.evidence.length && <p className="text-[12px] text-ink-muted">No recorded evidence.</p>}
        </Card>
        <Card title="Score" actions={<Score v={p.score} />}>
          <table className="w-full text-[12px]"><tbody>{meta.data?.score_method.factors.map((x) => (
            <tr key={x.key}><Td>{x.label} <span className="text-ink-muted">({Math.round(x.weight * 100)}%)</span></Td><Td><Score v={f[x.key]?.score} /></Td><Td className="text-ink-secondary">{f[x.key]?.detail ?? '—'}</Td></tr>))}</tbody></table>
          <p className="mt-1 text-[11px] text-ink-muted">{meta.data?.score_method.rule}</p>
          {p.factors.eligibility && (
            <p className="mt-2 text-[12px]">Outreach eligibility: {p.factors.eligibility.eligible ? <Badge value="pass" text="eligible" /> : <><Badge value="fail" text="not eligible" /> {p.factors.eligibility.blockers.join(' ')}</>}</p>
          )}
        </Card>
        <Card title="Page inspection" actions={<button type="button" className={btn} disabled={inspect.isPending} onClick={() => inspect.mutate({ id: p.prospect_id })}>{inspect.isPending ? 'Inspecting…' : insp ? 'Re-inspect' : 'Inspect page'}</button>}>
          {!insp ? <p className="text-[12px] text-ink-muted">Not inspected. Inspection reads the public page for its topic, author, public contact routes and links.</p> : insp.status !== 'ok' ? <p className="text-[12px] text-severity-high">Unavailable: {insp.reason}</p> : (
            <dl className="grid grid-cols-[140px_1fr] gap-1 text-[12px]">
              <dt className="text-ink-muted">Page</dt><dd><a className={link} href={insp.url} target="_blank" rel="noreferrer">{insp.title || insp.url}</a></dd>
              <dt className="text-ink-muted">Author</dt><dd>{insp.byline || '—'}</dd>
              <dt className="text-ink-muted">Public emails</dt><dd>{insp.emails?.join(', ') || 'none'}</dd>
              <dt className="text-ink-muted">Contact pages</dt><dd>{insp.contact_pages?.map((c) => <a key={c.url} className={`${link} mr-2`} href={c.url} target="_blank" rel="noreferrer">{c.text || c.url}</a>)}{!insp.contact_pages?.length && 'none'}</dd>
              <dt className="text-ink-muted">Links to you</dt><dd>{insp.links_to_you?.length ?? 0}{insp.mentions_brand ? ' · mentions your brand' : ''}</dd>
              <dt className="text-ink-muted">Competitor links</dt><dd>{Object.entries(insp.competitor_links ?? {}).map(([d, n]) => `${d} (${n})`).join(', ') || 'none'}</dd>
              <dt className="text-ink-muted">Checked</dt><dd>{when(insp.checked_at)}</dd>
            </dl>
          )}
          <Err error={inspect.error} />
        </Card>
        <Card title="Contacts">
          {p.contacts.length ? <ul className="space-y-1 text-[12px]">{p.contacts.map((c) => <li key={c.email}><strong>{c.email}</strong>{c.name ? ` (${c.name})` : ''} — {c.basis}; source {c.source}</li>)}</ul>
            : <p className="text-[12px] text-ink-muted">No recorded contacts.</p>}
          <form className="mt-2 grid gap-1 md:grid-cols-3" onSubmit={(e) => { e.preventDefault(); add.mutate({ id: p.prospect_id }, { onSuccess: () => setContact({ email: '', name: '', source: '' }) }); }}>
            <input className={input} placeholder="email" value={contact.email} onChange={(e) => setContact({ ...contact, email: e.target.value })} />
            <input className={input} placeholder="name (optional)" value={contact.name} onChange={(e) => setContact({ ...contact, name: e.target.value })} />
            <input className={input} placeholder="where it is published (URL)" value={contact.source} onChange={(e) => setContact({ ...contact, source: e.target.value })} />
            <div className="md:col-span-3"><button type="submit" className={btn}>Add contact</button> <span className="text-[11px] text-ink-muted">Only publicly listed contacts, with their source.</span></div>
          </form>
          <Err error={add.error} />
        </Card>
      </div>
      <Card title="Decision">
        <div className="flex flex-wrap items-center gap-2">
          <select className={sel} aria-label="Campaign" value={campaign} onChange={(e) => setCampaign(e.target.value)}><option value="">No campaign</option>{camps.data?.filter((c) => c.status === 'open').map((c) => <option key={c.campaign_id} value={c.campaign_id}>{c.name}</option>)}</select>
          <input className={`${input} max-w-sm`} placeholder="Note (required to reject)" value={note} onChange={(e) => setNote(e.target.value)} />
          {p.status === 'DISCOVERED' && <button type="button" className={primary} onClick={() => decide.mutate({ id: p.prospect_id, action: 'qualify' })}>Qualify</button>}
          {!['SENT', 'RESPONDED', 'PUBLISHED', 'REJECTED', 'CLOSED'].includes(p.status) && <button type="button" className={btn} onClick={() => decide.mutate({ id: p.prospect_id, action: 'reject' })}>Reject</button>}
          {['REJECTED', 'CLOSED'].includes(p.status) && <button type="button" className={btn} onClick={() => decide.mutate({ id: p.prospect_id, action: 'reopen' })}>Reopen</button>}
          {!['REJECTED', 'CLOSED'].includes(p.status) && <button type="button" className={btn} onClick={() => decide.mutate({ id: p.prospect_id, action: 'close' })}>Close</button>}
          {p.status !== 'DISCOVERED' && <button type="button" className={btn} onClick={() => decide.mutate({ id: p.prospect_id, action: 'assign' })}>Set campaign</button>}
          <button type="button" className={btn} onClick={() => decide.mutate({ id: p.prospect_id, action: p.do_not_contact ? 'allow_contact' : 'do_not_contact' })}>{p.do_not_contact ? 'Allow contact' : 'Do not contact'}</button>
          {['QUALIFIED', 'DRAFTED', 'AWAITING_APPROVAL', 'APPROVED', 'RESPONDED'].includes(p.status) && <button type="button" className={link} onClick={() => open(p.prospect_id, 'drafts')}>Draft outreach →</button>}
        </div>
        <Err error={decide.error} />
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ 3. draft editor
function MessageEditor({ pid, m, p }: { pid: string; m: Message; p: ProspectDetail }) {
  const [s, setS] = useState({ subject: m.subject, body: m.body, to_email: m.to_email ?? '' });
  useEffect(() => setS({ subject: m.subject, body: m.body, to_email: m.to_email ?? '' }), [m.message_id, m.subject, m.body, m.to_email]);
  const save = useGMutation<Record<string, never>>(pid, 'put', () => `/outreach/messages/${m.message_id}`, () => s);
  const editable = ['DRAFTED', 'AWAITING_APPROVAL', 'APPROVED'].includes(m.status);
  return (
    <div className="rounded-card border border-line-subtle p-3">
      <div className="mb-2 flex flex-wrap items-center gap-2 text-[12px]"><Badge value={m.status} /><span>{label(m.kind)} · {label(m.outreach_type)}</span>
        <span className="text-ink-muted">created {when(m.created_at)} by {m.created_by}{m.approved_by ? ` · approved by ${m.approved_by}` : ''}{m.sent_at ? ` · sent ${when(m.sent_at)}` : ''}</span>
        {m.delivery_status && <Badge value={m.delivery_status === 'sent' ? 'pass' : 'warn'} text={`delivery: ${m.delivery_status}`} />}</div>
      <label className="text-[11px] text-ink-secondary">To
        <select className={`${sel} block`} value={s.to_email} disabled={!editable} onChange={(e) => setS({ ...s, to_email: e.target.value })}>
          <option value="">Choose a recorded contact</option>{p.contacts.map((c) => <option key={c.email} value={c.email}>{c.email}</option>)}
        </select>
      </label>
      <label className="mt-1 block text-[11px] text-ink-secondary">Subject<input className={input} value={s.subject} disabled={!editable} onChange={(e) => setS({ ...s, subject: e.target.value })} /></label>
      <label className="mt-1 block text-[11px] text-ink-secondary">Body (evidence markers are removed when sending; the sender, address and opt-out line are added)
        <textarea aria-label="Message body" className={input} rows={9} value={s.body} disabled={!editable} onChange={(e) => setS({ ...s, body: e.target.value })} /></label>
      {editable && <button type="button" className={`${btn} mt-1`} disabled={save.isPending} onClick={() => save.mutate({})}>Save and re-validate</button>}
      <Err error={save.error} />
      <div className="mt-2 text-[12px]">
        Validation: <Badge value={m.validation.status ?? 'not_run'} />
        {m.validation.problems?.length ? <ul className="mt-1 list-disc pl-5 text-severity-critical">{m.validation.problems.map((x) => <li key={x}>{x}</li>)}</ul> : <span className="ml-1 text-ink-muted">{m.validation.note ?? 'Every factual statement is backed by an approved brand claim or the page itself.'}</span>}
      </div>
    </div>
  );
}

export function DraftsView({ pid, focus, open }: OViewProps) {
  const meta = useOutreachMeta(pid);
  const q = useFocused(pid, focus);
  const [d, setD] = useState({ outreach_type: 'product_inclusion', our_url: '', model: 'platform', instructions: '' });
  const draft = useGMutation<{ id: string }, Message>(pid, 'post', (b) => `/outreach/prospects/${b.id}/draft`, () => d);
  const ready = useProspects(pid, { status: 'QUALIFIED' });
  if (!focus) {
    return (
      <Card title="Draft editor">
        <p className="mb-2 text-[12px] text-ink-secondary">Pick a qualified prospect to draft outreach for.</p>
        {!ready.data?.length ? <Empty>No qualified prospects. Qualify one in Citation Opportunities.</Empty> : (
          <ul className="space-y-1 text-[12px]">{ready.data.map((p) => <li key={p.prospect_id}><button type="button" className={link} onClick={() => open(p.prospect_id, 'drafts')}>{p.domain}</button> — score <Score v={p.score} /></li>)}</ul>
        )}
      </Card>
    );
  }
  const p = q.data;
  if (!p) return q.isLoading ? <p className="text-[12px] text-ink-muted">Loading…</p> : <Err error={q.error} />;
  const types = meta.data?.types ?? {};
  return (
    <div className="space-y-3">
      <ProspectHeader p={p} open={open} />
      <Card title="New draft">
        <div className="grid gap-2 md:grid-cols-3">
          <label className="text-[11px] text-ink-secondary">Outreach type
            <select className={`${sel} w-full`} value={d.outreach_type} onChange={(e) => setD({ ...d, outreach_type: e.target.value })}>{Object.entries(types).map(([k, t]) => <option key={k} value={k}>{t.label}</option>)}</select>
          </label>
          <label className="text-[11px] text-ink-secondary">Your page to reference (optional)<input className={input} value={d.our_url} placeholder="https://yoursite.com/page" onChange={(e) => setD({ ...d, our_url: e.target.value })} /></label>
          <label className="text-[11px] text-ink-secondary">Model
            <select className={`${sel} w-full`} value={d.model} onChange={(e) => setD({ ...d, model: e.target.value })}>{meta.data?.models.map((m) => <option key={m.id} value={m.id} disabled={!m.available}>{m.label}</option>)}</select>
          </label>
          <p className="text-[11px] text-ink-muted md:col-span-3">{types[d.outreach_type]?.goal} The draft may only use approved brand claims; it is checked for unsupported statements, brand-fact conflicts and spam wording.</p>
          <label className="text-[11px] text-ink-secondary md:col-span-3">Extra instructions<textarea className={input} rows={2} value={d.instructions} onChange={(e) => setD({ ...d, instructions: e.target.value })} /></label>
        </div>
        <button type="button" className={`${primary} mt-2`} disabled={draft.isPending || Boolean(p.do_not_contact)} onClick={() => draft.mutate({ id: p.prospect_id })}>{draft.isPending ? 'Drafting…' : 'Draft and validate'}</button>
        <Err error={draft.error} />
      </Card>
      <Card title="Messages">
        {!p.messages.length ? <Empty>No drafts yet.</Empty> : <div className="space-y-3">{p.messages.map((m) => <MessageEditor key={m.message_id} pid={pid} m={m} p={p} />)}</div>}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ 4. campaign manager (incl. authorisation)
function Perf({ x }: { x: CampaignPerf }) {
  return (
    <div className="grid gap-2 md:grid-cols-4">
      <Tile label="Prospects" value={x.prospects} /><Tile label="Messages sent" value={x.messages_sent} sub={`${x.follow_ups_sent} follow-ups`} />
      <Tile label="Response rate" value={x.response_rate === null ? '—' : `${x.response_rate}%`} sub={`${x.responded} of ${x.contacted} contacted`} />
      <Tile label="Published" value={x.published} sub={`${x.verified_backlinks} verified links · ${x.ai_citations_of_published} AI citations`} />
    </div>
  );
}

function AuthorisationCard({ pid, meta }: { pid: string; meta: OutreachMeta }) {
  const a = meta.authorisation;
  const [f, setF] = useState({ sender_name: '', reply_to: '', postal_address: '', outreach_types: Object.keys(meta.types), daily_limit: 20, statement: '' });
  const save = useGMutation<Record<string, never>>(pid, 'post', () => '/outreach/authorisation', () => f);
  const revoke = useGMutation<Record<string, never>>(pid, 'delete', () => '/outreach/authorisation');
  return (
    <Card title="Outreach authorisation" actions={a ? <Badge value="pass" text="active" /> : <Badge value="fail" text="none" />}>
      <p className="mb-2 text-[12px] text-ink-secondary">No email is sent without the customer's explicit, recorded authorisation naming the sender, reply-to address, permitted outreach types and a daily limit, and approval of each message.</p>
      {a ? (
        <div className="text-[12px]">
          <p>Sender <strong>{a.sender_name}</strong>, replies to <strong>{a.reply_to}</strong>{a.postal_address ? `, ${a.postal_address}` : ''}. Up to {a.daily_limit} messages a day.</p>
          <p>Types: {a.outreach_types.map((t) => meta.types[t]?.label ?? t).join(', ')}</p>
          <p className="text-ink-secondary">“{a.statement}” — {a.authorised_by}, {when(a.authorised_at)}</p>
          <button type="button" className={`${btn} mt-1`} onClick={() => revoke.mutate({})}>Revoke</button>
        </div>
      ) : (
        <form className="grid gap-2 md:grid-cols-2" onSubmit={(e) => { e.preventDefault(); save.mutate({}); }}>
          <input className={input} placeholder="Sender name" value={f.sender_name} onChange={(e) => setF({ ...f, sender_name: e.target.value })} />
          <input className={input} placeholder="Reply-to email" value={f.reply_to} onChange={(e) => setF({ ...f, reply_to: e.target.value })} />
          <input className={input} placeholder="Postal address (for the footer)" value={f.postal_address} onChange={(e) => setF({ ...f, postal_address: e.target.value })} />
          <label className="text-[11px] text-ink-secondary">Daily limit<input type="number" min={1} max={200} className={input} value={f.daily_limit} onChange={(e) => setF({ ...f, daily_limit: Number(e.target.value) })} /></label>
          <fieldset className="md:col-span-2 text-[12px]"><legend className="text-[11px] text-ink-secondary">Permitted outreach types</legend>
            {Object.entries(meta.types).map(([k, t]) => (
              <label key={k} className="mr-3 inline-flex items-center gap-1"><input type="checkbox" checked={f.outreach_types.includes(k)}
                onChange={(e) => setF({ ...f, outreach_types: e.target.checked ? [...f.outreach_types, k] : f.outreach_types.filter((x) => x !== k) })} />{t.label}</label>))}
          </fieldset>
          <textarea className={`${input} md:col-span-2`} rows={2} placeholder="Authorisation statement, e.g. who approves outreach on whose behalf" value={f.statement} onChange={(e) => setF({ ...f, statement: e.target.value })} />
          <div><button type="submit" className={primary}>Record authorisation</button></div>
        </form>
      )}
      <Err error={save.error ?? revoke.error} />
    </Card>
  );
}

export function CampaignsView({ pid, open }: OViewProps) {
  const meta = useOutreachMeta(pid);
  const camps = useCampaigns(pid);
  const [f, setF] = useState({ name: '', outreach_type: 'product_inclusion', goal: '', our_url: '', follow_up_days: 7, max_follow_ups: 1 });
  const create = useGMutation<Record<string, never>>(pid, 'post', () => '/outreach/campaigns', () => f);
  const close = useGMutation<{ id: string }>(pid, 'post', (b) => `/outreach/campaigns/${b.id}/close`, () => ({ reason: 'Closed by user' }));
  const [openCamp, setOpenCamp] = useState<string | null>(null);
  const members = useProspects(pid, { campaign_id: openCamp ?? undefined });
  return (
    <div className="space-y-3">
      {meta.data && <AuthorisationCard pid={pid} meta={meta.data} />}
      <Card title="Campaigns">
        {!camps.data?.length ? <Empty>No campaigns yet.</Empty> : (
          <div className="space-y-3">{camps.data.map((c) => (
            <div key={c.campaign_id} className="rounded-card border border-line-subtle p-3">
              <div className="mb-2 flex flex-wrap items-center gap-2 text-[12px]"><strong className="text-[13px]">{c.name}</strong><Badge value={c.status === 'open' ? 'pass' : 'not_run'} text={c.status} />
                <span className="text-ink-muted">{c.type_label} · follow up after {c.follow_up_days} days, at most {c.max_follow_ups}{c.our_url ? ` · promotes ${c.our_url}` : ''}</span>
                <button type="button" className={btn} onClick={() => setOpenCamp(openCamp === c.campaign_id ? null : c.campaign_id)}>{openCamp === c.campaign_id ? 'Hide prospects' : 'Prospects'}</button>
                {c.status === 'open' && <button type="button" className={btn} onClick={() => close.mutate({ id: c.campaign_id })}>Close</button>}</div>
              {c.goal && <p className="mb-2 text-[12px] text-ink-secondary">{c.goal}</p>}
              <Perf x={c.performance} />
              {openCamp === c.campaign_id && (
                <ul className="mt-2 space-y-1 text-[12px]">{members.data?.map((p) => <li key={p.prospect_id}><button type="button" className={link} onClick={() => open(p.prospect_id, 'opportunities')}>{p.domain}</button> <Badge value={p.status} /></li>)}
                  {!members.data?.length && <li className="text-ink-muted">No prospects assigned.</li>}</ul>
              )}
            </div>))}</div>
        )}
        <Err error={close.error} />
      </Card>
      <Card title="New campaign">
        <form className="grid gap-2 md:grid-cols-3" onSubmit={(e) => { e.preventDefault(); create.mutate({}); }}>
          <input className={input} placeholder="Name" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
          <select className={sel} aria-label="Outreach type" value={f.outreach_type} onChange={(e) => setF({ ...f, outreach_type: e.target.value })}>{Object.entries(meta.data?.types ?? {}).map(([k, t]) => <option key={k} value={k}>{t.label}</option>)}</select>
          <input className={input} placeholder="Your page to promote (optional)" value={f.our_url} onChange={(e) => setF({ ...f, our_url: e.target.value })} />
          <textarea className={`${input} md:col-span-3`} rows={2} placeholder="Goal" value={f.goal} onChange={(e) => setF({ ...f, goal: e.target.value })} />
          <label className="text-[11px] text-ink-secondary">Follow up after (days)<input type="number" min={2} max={60} className={input} value={f.follow_up_days} onChange={(e) => setF({ ...f, follow_up_days: Number(e.target.value) })} /></label>
          <label className="text-[11px] text-ink-secondary">Max follow-ups<input type="number" min={0} max={3} className={input} value={f.max_follow_ups} onChange={(e) => setF({ ...f, max_follow_ups: Number(e.target.value) })} /></label>
          <div className="self-end"><button type="submit" className={primary}>Create campaign</button></div>
        </form>
        <Err error={create.error} />
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ 5. contact history
export function HistoryView({ pid, focus, open }: OViewProps) {
  const q = useFocused(pid, focus);
  const [r, setR] = useState({ outcome: 'positive', summary: '' });
  const resp = useGMutation<{ id: string }>(pid, 'post', (b) => `/outreach/prospects/${b.id}/response`, () => r);
  const contacted = useProspects(pid, {});
  if (!focus) {
    const rows = (contacted.data ?? []).filter((p) => ['SENT', 'RESPONDED', 'PUBLISHED', 'CLOSED'].includes(p.status));
    return (
      <Card title="Contact history">
        {!rows.length ? <Empty>No one has been contacted yet.</Empty> : (
          <ul className="space-y-1 text-[12px]">{rows.map((p) => <li key={p.prospect_id}><button type="button" className={link} onClick={() => open(p.prospect_id, 'history')}>{p.domain}</button> <Badge value={p.status} /></li>)}</ul>
        )}
      </Card>
    );
  }
  const p = q.data;
  if (!p) return q.isLoading ? <p className="text-[12px] text-ink-muted">Loading…</p> : <Err error={q.error} />;
  return (
    <div className="space-y-3">
      <ProspectHeader p={p} open={open} />
      <Card title="Record a response">
        <div className="flex flex-wrap items-center gap-2">
          <select className={sel} aria-label="Outcome" value={r.outcome} onChange={(e) => setR({ ...r, outcome: e.target.value })}>{['positive', 'question', 'negative', 'unsubscribe', 'bounced'].map((o) => <option key={o} value={o}>{label(o)}</option>)}</select>
          <input className={`${input} max-w-lg`} placeholder="Summary of the reply" value={r.summary} onChange={(e) => setR({ ...r, summary: e.target.value })} />
          <button type="button" className={primary} disabled={resp.isPending} onClick={() => resp.mutate({ id: p.prospect_id }, { onSuccess: () => setR({ outcome: 'positive', summary: '' }) })}>Record</button>
        </div>
        <p className="mt-1 text-[11px] text-ink-muted">Recording a response cancels pending follow-ups. “Unsubscribe” marks the prospect do not contact.</p>
        <Err error={resp.error} />
      </Card>
      <Card title="Timeline">
        <ol className="space-y-2">{p.history.map((h) => (
          <li key={h.event_id} className="text-[12px]"><span className="text-ink-muted">{when(h.at)}</span> <Badge value="pending" text={label(h.kind)} /> {h.summary} <span className="text-ink-muted">— {h.actor}</span></li>))}</ol>
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ 6. approval queue
export function OutreachApprovalsView({ pid, open }: OViewProps) {
  const q = useOutreachApprovals(pid);
  const [note, setNote] = useState('');
  const decide = useGMutation<{ id: string; action: string }>(pid, 'post', (b) => `/outreach/messages/${b.id}/decide`, (b) => ({ action: b.action, note }));
  const send = useGMutation<{ id: string }>(pid, 'post', (b) => `/outreach/messages/${b.id}/send`, () => ({}));
  return (
    <Card title="Outreach approval queue">
      <input className={`${input} mb-2 max-w-md`} placeholder="Note (required to reject)" value={note} onChange={(e) => setNote(e.target.value)} />
      {!q.data?.length ? <Empty>Nothing waiting.</Empty> : (
        <div className="space-y-3">{q.data.map((m) => (
          <div key={m.message_id} className="rounded-card border border-line-subtle p-3 text-[12px]">
            <div className="mb-1 flex flex-wrap items-center gap-2"><Badge value={m.status} /><button type="button" className={link} onClick={() => open(m.prospect_id, 'drafts')}>{m.domain}</button>
              <span className="text-ink-muted">{label(m.kind)} · {label(m.outreach_type)} · to {m.to_email ?? 'no recipient'} · validation</span><Badge value={m.validation.status ?? 'not_run'} /></div>
            <p className="font-semibold">{m.subject}</p>
            <pre className="mt-1 whitespace-pre-wrap text-ink-secondary">{m.body}</pre>
            {m.validation.problems?.length ? <ul className="mt-1 list-disc pl-5 text-severity-critical">{m.validation.problems.map((x) => <li key={x}>{x}</li>)}</ul> : null}
            {m.delivery_status && m.status === 'APPROVED' && <p className="mt-1 text-severity-high">Last send attempt: {m.delivery_status} {m.delivery_detail ? `(${m.delivery_detail})` : ''}</p>}
            <div className="mt-2 flex gap-2">
              {m.status === 'AWAITING_APPROVAL' && <button type="button" className={primary} onClick={() => decide.mutate({ id: m.message_id, action: 'approve' })}>Approve</button>}
              {m.status === 'APPROVED' && <button type="button" className={primary} disabled={send.isPending} onClick={() => send.mutate({ id: m.message_id })}>Send</button>}
              <button type="button" className={btn} onClick={() => decide.mutate({ id: m.message_id, action: 'reject' })}>Reject</button>
            </div>
          </div>))}</div>
      )}
      <Err error={decide.error ?? send.error} />
    </Card>
  );
}

// ------------------------------------------------------------------------------ 7. outreach results
export function ResultsView({ pid, open }: OViewProps) {
  const q = useOutreachResults(pid);
  const [url, setUrl] = useState<Record<string, string>>({});
  const verify = useGMutation<{ id: string }>(pid, 'post', (b) => `/outreach/prospects/${b.id}/verify`, (b) => ({ url: url[b.id] || null }));
  if (!q.data) return q.isLoading ? <p className="text-[12px] text-ink-muted">Loading…</p> : <Err error={q.error} />;
  const o = q.data.overall;
  return (
    <div className="space-y-3">
      <Perf x={o} />
      {(o.delivery_not_configured > 0 || o.delivery_failed > 0) && <p className="text-[12px] text-severity-high">{o.delivery_not_configured} message(s) could not be sent because email delivery is not configured; {o.delivery_failed} failed.</p>}
      <Card title="Contacted prospects">
        {!q.data.prospects.length ? <Empty>No outreach has been sent yet.</Empty> : (
          <table className="w-full text-[12px]"><thead><tr><Th>Prospect</Th><Th>Status</Th><Th>Published at</Th><Th>Verification</Th><Th /></tr></thead>
            <tbody>{q.data.prospects.map((p) => (
              <tr key={p.prospect_id}>
                <Td><button type="button" className={link} onClick={() => open(p.prospect_id, 'history')}>{p.domain}</button></Td><Td><Badge value={p.status} /></Td>
                <Td>{p.published_url ? <a className={link} href={p.published_url} target="_blank" rel="noreferrer">{p.published_url}</a> : '—'}</Td>
                <Td>{p.verification ? <><Badge value={p.verification.status} /> <span className="text-ink-muted">{p.verification.detail} · {when(p.verification.checked_at)}</span></> : '—'}</Td>
                <Td className="whitespace-nowrap"><input className={`${input} w-56`} placeholder="Published URL" value={url[p.prospect_id] ?? ''} onChange={(e) => setUrl({ ...url, [p.prospect_id]: e.target.value })} />{' '}
                  <button type="button" className={btn} onClick={() => verify.mutate({ id: p.prospect_id })}>Verify</button></Td>
              </tr>))}</tbody></table>
        )}
        <p className="mt-1 text-[11px] text-ink-muted">A placement counts as published only when the page is live on the prospect's site and links to or mentions you; AI citations of that page are counted from tracked answers. Published pages are re-checked weekly.</p>
        <Err error={verify.error} />
      </Card>
    </div>
  );
}
