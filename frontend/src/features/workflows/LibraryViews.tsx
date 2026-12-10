import { useState } from 'react';
import { Card, Empty, Loading, MutationError, Td, Th, btn, input, link, primary, sel } from '@/features/brand-vault/ui';
import { useMeta, useTemplates, useWorkflow, useWorkflows, useWMutation, usd, when, type Template, type Workflow } from './api';
import { NodeForm } from './NodeForm';
import type { WViewProps } from './WorkflowsPage';
import { Explain, StatusBadge } from './ui';

function startText(w: Workflow, events: Record<string, { label: string }> | undefined): string {
  const c = w.start?.config ?? {};
  if (w.start?.type === 'schedule') return `Every ${String(c.frequency).replace('ly', '').replace('dai', 'day')} at ${c.time} ${c.timezone}`;
  if (c.mode === 'event') return `When: ${events?.[String(c.event)]?.label ?? c.event}`;
  return 'Run by hand';
}

/** Workflow Gallery: every workflow with its status, trigger, last run and spend; start from a template or blank. */
export function GalleryView({ pid, goTo }: WViewProps) {
  const [archived, setArchived] = useState(false);
  const q = useWorkflows(pid, archived);
  const meta = useMeta(pid);
  const tpl = useTemplates(pid);
  const create = useWMutation<{ template_key?: string; template_id?: string; name?: string }, Workflow>(pid, 'post', () => '');
  const status = useWMutation<{ id: string; status: string }>(pid, 'post', (b) => `/${b.id}/status`, (b) => ({ status: b.status }));
  const run = useWMutation<{ id: string }, { run_id: string }>(pid, 'post', (b) => `/${b.id}/runs`, () => ({}));
  const clone = useWMutation<{ id: string }, Workflow>(pid, 'post', () => '', (b) => ({ clone_of: b.id }));
  const open = async (b: { template_key?: string; template_id?: string; name?: string }) => goTo('builder', (await create.mutateAsync(b)).workflow_id);
  const builtins = (tpl.data?.templates ?? []).filter((t) => t.builtin);
  return (
    <div className="space-y-4">
      <Card title="Start a workflow" actions={<button type="button" className={primary} onClick={() => void open({ name: 'Untitled workflow' })}>Blank workflow</button>}>
        <div className="grid gap-2 md:grid-cols-3">
          {builtins.map((t) => (
            <button key={t.key} type="button" onClick={() => void open({ template_key: t.key })} disabled={create.isPending}
              className="rounded-md border border-line-subtle p-3 text-left hover:bg-elevated">
              <p className="text-[13px] font-medium">{t.name}</p>
              <p className="mt-1 text-[11px] text-ink-secondary">{t.description}</p>
              <p className="mt-1 text-[10px] text-ink-muted">{t.node_count} steps · {t.category}</p>
            </button>
          ))}
        </div>
        <MutationError error={create.error} />
      </Card>
      <Card title="Your workflows" actions={<label className="text-[11px]"><input type="checkbox" checked={archived} onChange={(e) => setArchived(e.target.checked)} /> Show archived</label>}>
        <Loading q={q} />
        {q.data && q.data.workflows.length === 0 && <Empty>No workflows yet. Start from a template above.</Empty>}
        {q.data && q.data.workflows.length > 0 && (
          <table className="w-full text-[12px]">
            <thead><tr><Th>Workflow</Th><Th>Status</Th><Th>Starts</Th><Th>Runs</Th><Th>Last run</Th><Th>Spend</Th><Th /></tr></thead>
            <tbody>
              {q.data.workflows.map((w) => (
                <tr key={w.workflow_id} className="border-t border-line-subtle">
                  <Td>
                    <button type="button" className={link} onClick={() => goTo('builder', w.workflow_id)}>{w.name}</button>
                    <div className="text-[11px] text-ink-muted">{w.node_count} steps{w.has_unpublished_changes && w.published_version ? ' · unpublished changes' : ''}</div>
                  </Td>
                  <Td><StatusBadge status={w.status} />{w.published_version ? <span className="ml-1 text-[10px] text-ink-muted">v{w.published_version}</span> : null}</Td>
                  <Td>{startText(w, meta.data?.events)}{w.next_fire_at && w.status === 'active' ? <div className="text-[10px] text-ink-muted">next {when(w.next_fire_at)}</div> : null}</Td>
                  <Td>{w.stats?.runs ?? 0}{w.stats?.failed ? <span className="text-severity-critical"> · {w.stats.failed} failed</span> : null}</Td>
                  <Td>{when(w.stats?.last_run_at)}</Td>
                  <Td>{usd(w.stats?.cost_usd ?? 0)}</Td>
                  <Td className="space-x-1 whitespace-nowrap">
                    {w.published_version && w.status !== 'archived' && (
                      <button type="button" className={btn} onClick={async () => goTo('inspector', (await run.mutateAsync({ id: w.workflow_id })).run_id)}>Run</button>
                    )}
                    {w.status === 'active' && <button type="button" className={btn} onClick={() => status.mutate({ id: w.workflow_id, status: 'paused' })}>Pause</button>}
                    {w.status === 'paused' && <button type="button" className={btn} onClick={() => status.mutate({ id: w.workflow_id, status: 'active' })}>Activate</button>}
                    <button type="button" className={btn} onClick={async () => goTo('builder', (await clone.mutateAsync({ id: w.workflow_id })).workflow_id)}>Duplicate</button>
                    <button type="button" className={btn} onClick={() => goTo('history', w.workflow_id)}>History</button>
                    {w.status !== 'archived' && <button type="button" className={btn} onClick={() => status.mutate({ id: w.workflow_id, status: 'archived' })}>Archive</button>}
                  </Td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <MutationError error={status.error || run.error || clone.error} />
      </Card>
    </div>
  );
}

/** Template Manager: built-in templates and the organisation's own, saved from workflows. */
export function TemplatesView({ pid, goTo, focus }: WViewProps) {
  const q = useTemplates(pid);
  const wfs = useWorkflows(pid);
  const [from, setFrom] = useState(focus ?? '');
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [preview, setPreview] = useState<Template | null>(null);
  const save = useWMutation<void>(pid, 'post', () => `/${from}/save-as-template`, () => ({ name, description }));
  const del = useWMutation<{ id: string }>(pid, 'delete', (b) => `/templates/${b.id}`);
  const use = useWMutation<{ template_key?: string; template_id?: string }, Workflow>(pid, 'post', () => '');
  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_360px]">
      <Card title="Templates">
        <Loading q={q} />
        <table className="w-full text-[12px]">
          <thead><tr><Th>Template</Th><Th>Kind</Th><Th>Steps</Th><Th /></tr></thead>
          <tbody>
            {(q.data?.templates ?? []).map((t) => (
              <tr key={t.key} className="border-t border-line-subtle">
                <Td><button type="button" className={link} onClick={() => setPreview(t)}>{t.name}</button><div className="text-[11px] text-ink-muted">{t.description}</div></Td>
                <Td>{t.builtin ? 'Dristik' : `Yours · ${t.created_by ?? ''}`}</Td>
                <Td>{t.node_count}</Td>
                <Td className="space-x-1 whitespace-nowrap">
                  <button type="button" className={btn} onClick={async () => goTo('builder', (await use.mutateAsync(t.builtin ? { template_key: t.key } : { template_id: t.template_id })).workflow_id)}>Use</button>
                  {!t.builtin && <button type="button" className={btn} onClick={() => del.mutate({ id: t.template_id! })}>Delete</button>}
                </Td>
              </tr>
            ))}
          </tbody>
        </table>
        <MutationError error={use.error || del.error} />
        {preview && (
          <div className="mt-3 rounded-md border border-line-subtle p-2 text-[12px]" aria-label="Template steps">
            <p className="font-medium">{preview.name}: steps</p>
            <ol className="ml-4 list-decimal">{preview.graph.nodes.map((n) => <li key={n.id}>{n.name} <span className="text-ink-muted">({n.type.replace('_', ' ')})</span></li>)}</ol>
          </div>
        )}
      </Card>
      <Card title="Save a workflow as a template">
        <div className="space-y-2 text-[12px]">
          <select className={sel} aria-label="Workflow to save" value={from} onChange={(e) => setFrom(e.target.value)}>
            <option value="">Choose a workflow…</option>
            {(wfs.data?.workflows ?? []).map((w) => <option key={w.workflow_id} value={w.workflow_id}>{w.name}</option>)}
          </select>
          <input className={input} placeholder="Template name" aria-label="Template name" value={name} onChange={(e) => setName(e.target.value)} />
          <textarea className={input} rows={3} placeholder="What it does" aria-label="Template description" value={description} onChange={(e) => setDescription(e.target.value)} />
          <button type="button" className={primary} disabled={!from || save.isPending} onClick={() => save.mutate()}>Save template</button>
          {save.isSuccess && <p role="status" className="text-emerald-600">Saved. Everyone in your organisation can use it.</p>}
          <MutationError error={save.error} />
        </div>
      </Card>
    </div>
  );
}

/** Agent Configuration: every AI agent in a workflow, with objective, model, schemas, tools, vault access and limits. */
export function AgentsView({ pid, focus, goTo }: WViewProps) {
  const wfs = useWorkflows(pid);
  const wf = useWorkflow(pid, focus);
  const meta = useMeta(pid);
  const [draft, setDraft] = useState<Workflow | null>(null);
  const save = useWMutation<Workflow>(pid, 'put', (w) => `/${w.workflow_id}`, (w) => ({ graph: w.graph }));
  const current = draft && draft.workflow_id === focus ? draft : wf.data;
  if (!focus) {
    return (
      <Card title="Agent Configuration">
        <Explain>Choose a workflow to configure its AI agents.</Explain>
        <ul className="mt-2 space-y-1 text-[12px]">
          {(wfs.data?.workflows ?? []).map((w) => <li key={w.workflow_id}><button type="button" className={link} onClick={() => goTo('agents', w.workflow_id)}>{w.name}</button></li>)}
        </ul>
      </Card>
    );
  }
  if (!current || !meta.data) return <Loading q={wf} />;
  const agents = current.graph.nodes.filter((n) => n.type === 'ai_agent');
  const update = (id: string, patch: Record<string, unknown>) =>
    setDraft({ ...current, graph: { ...current.graph, nodes: current.graph.nodes.map((n) => (n.id === id ? { ...n, ...patch } : n)) } });
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2">
        <h3 className="text-[14px] font-medium">{current.name}: AI agents</h3>
        <span className="flex-1" />
        <button type="button" className={btn} onClick={() => goTo('builder', current.workflow_id)}>Open in builder</button>
        <button type="button" className={primary} disabled={!draft || save.isPending} onClick={async () => { await save.mutateAsync(current); setDraft(null); }}>Save draft</button>
      </div>
      <Explain>
        Agents can use only the tools ticked below. Every tool is a fixed, read-only Dristik query scoped to this project and checked against the permissions of
        whoever published the workflow; agents have no web, code or database access of their own. Token, cost and time limits are enforced on every model call.
      </Explain>
      <MutationError error={save.error} />
      {agents.length === 0 && <Empty>This workflow has no AI Agent steps. Add one in the builder.</Empty>}
      {agents.map((a) => {
        const ids = new Set<string>();
        const stack = current.graph.edges.filter((e) => e.target === a.id).map((e) => e.source);
        while (stack.length) { const x = stack.pop()!; if (!ids.has(x)) { ids.add(x); stack.push(...current.graph.edges.filter((e) => e.target === x).map((e) => e.source)); } }
        return (
          <Card key={a.id} title={a.name}>
            <NodeForm meta={meta.data!} node={a} upstream={current.graph.nodes.filter((n) => ids.has(n.id))} problems={[]}
              onChange={(config) => update(a.id, { config })} onRename={(name) => update(a.id, { name })} />
          </Card>
        );
      })}
    </div>
  );
}
