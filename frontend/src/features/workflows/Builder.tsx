import { Background, Controls, MiniMap, ReactFlow, ReactFlowProvider, type Connection, type EdgeChangeset, type Edge, type NodeChangeset } from '@xyflow/react';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { api } from '@/api/client';
import { Card, Empty, Loading, btn, input, primary } from '@/features/brand-vault/ui';
import { base, defaults, errorText, problems as apiProblems, useMeta, useWorkflow, useWMutation, type GEdge, type GNode, type Graph, type Meta,
  type Problem, type Validation, type Workflow, num } from './api';
import { nodeTypes, toFlowEdge, type StepNode } from './Canvas';
import { NodeForm } from './NodeForm';
import type { WViewProps } from './WorkflowsPage';
import { NODE_COLOR, StatusBadge } from './ui';
import { WorkflowVersions } from './WorkflowExtras';

const CATEGORY_ORDER = ['start', 'data', 'analysis', 'ai', 'logic', 'output'];
const CATEGORY_LABEL: Record<string, string> = { start: 'Start', data: 'Data', analysis: 'Analysis', ai: 'AI', logic: 'Logic', output: 'Output' };

function newId(type: string, taken: Set<string>): string {
  const stem = type.replace(/[^a-z0-9_]/g, '_');
  let i = 1;
  while (taken.has(`${stem}_${i}`)) i += 1;
  return `${stem}_${i}`;
}

export function BuilderView(props: WViewProps) {
  const meta = useMeta(props.pid);
  const wf = useWorkflow(props.pid, props.focus);
  if (!props.focus) return <Empty>Open a workflow from the Workflow Gallery, or create one from a template.</Empty>;
  if (!meta.data || !wf.data?.graph) return <Loading q={meta.isLoading ? meta : wf} />;
  return (
    <div className="space-y-4">
      <ReactFlowProvider>
        <Editor key={wf.data.workflow_id} {...props} meta={meta.data} wf={wf.data} />
      </ReactFlowProvider>
      <WorkflowVersions pid={props.pid} wf={wf.data} />
    </div>
  );
}

function Editor({ pid, meta, wf, goTo }: WViewProps & { meta: Meta; wf: Workflow }) {
  const toNode = useCallback((g: GNode, p: Problem[] = []): StepNode => ({
    id: g.id, type: 'step', position: g.position ?? { x: 0, y: 0 },
    data: { g, meta, errors: p.filter((x) => x.node_id === g.id).length, warnings: 0 },
  }), [meta]);
  const [nodes, setNodes] = useState<StepNode[]>(() => wf.graph.nodes.map((g) => toNode(g)));
  const [edges, setEdges] = useState<Edge[]>(() => wf.graph.edges.map((e) => toFlowEdge(e)));
  const [settings, setSettings] = useState<NonNullable<Graph['settings']>>(wf.graph.settings ?? {});
  const [name, setName] = useState(wf.name);
  const [description, setDescription] = useState(wf.description);
  const [selected, setSelected] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);
  const [check, setCheck] = useState<Validation | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [note, setNote] = useState('');
  const [runInputs, setRunInputs] = useState<Record<string, string>>({});

  const graph = useMemo<Graph>(() => ({
    nodes: nodes.map((n) => ({ ...n.data.g, position: { x: Math.round(n.position.x), y: Math.round(n.position.y) } })),
    edges: edges.map((e): GEdge => ({ id: e.id, source: e.source, target: e.target, port: e.sourceHandle || 'out' })),
    settings,
  }), [nodes, edges, settings]);

  // live validation (no network check) as the graph changes
  useEffect(() => {
    const t = setTimeout(() => {
      api.post<Validation>(`${base(pid)}/validate`, { graph }).then(setCheck).catch(() => undefined);
    }, 400);
    return () => clearTimeout(t);
  }, [pid, graph]);
  const errs = useMemo(() => check?.errors ?? [], [check]);
  const warns = useMemo(() => check?.warnings ?? [], [check]);
  useEffect(() => {
    setNodes((ns) => ns.map((n) => {
      const e = errs.filter((x) => x.node_id === n.id).length;
      const w = warns.filter((x) => x.node_id === n.id).length;
      return e === n.data.errors && w === n.data.warnings ? n : { ...n, data: { ...n.data, errors: e, warnings: w } };
    }));
  }, [errs, warns]);

  const touch = () => { setDirty(true); setMessage(null); };
  const onNodesChange = useCallback((cs: NodeChangeset<StepNode>) => {
    const arr = cs.toArray();
    if (arr.some((c) => c.type === 'remove' || (c.type === 'position' && !c.dragging))) touch();
    for (const c of arr) if (c.type === 'select' && c.selected) setSelected(c.id);
    setNodes((ns) => cs.applyTo(ns));
  }, []);
  const onEdgesChange = useCallback((cs: EdgeChangeset<Edge>) => {
    if (cs.toArray().some((c) => c.type === 'remove')) touch();
    setEdges((es) => cs.applyTo(es));
  }, []);
  const onConnect = useCallback((c: Connection) => {
    if (!c.source || !c.target) return;
    const port = c.sourceHandle || 'out';
    setEdges((es) => (es.some((e) => e.source === c.source && e.target === c.target && (e.sourceHandle || 'out') === port) ? es
      : [...es, toFlowEdge({ id: `${c.source}__${c.target}__${port}`, source: c.source, target: c.target, port })]));
    touch();
  }, []);

  const add = (type: string, pos?: { x: number; y: number }) => {
    const t = meta.node_types[type];
    if (!t) return;
    const taken = new Set(nodes.map((n) => n.id));
    const id = newId(type, taken);
    const maxX = Math.max(0, ...nodes.map((n) => n.position.x));
    const position = pos ?? { x: maxX + 260, y: 80 + (nodes.length % 4) * 90 };
    const g: GNode = { id, type, name: t.label, position, config: defaults(meta, type) };
    const sel = nodes.find((n) => n.id === selected);
    setNodes((ns) => [...ns.map((n) => ({ ...n, selected: false })), { ...toNode(g), selected: true }]);
    if (sel && !t.start) {
      const port = meta.node_types[sel.data.g.type]?.ports[0] ?? 'out';
      setEdges((es) => [...es, toFlowEdge({ id: `${sel.id}__${id}__${port}`, source: sel.id, target: id, port })]);
    }
    setSelected(id);
    touch();
  };
  const updateNode = (id: string, patch: Partial<GNode>) => {
    setNodes((ns) => ns.map((n) => (n.id === id ? { ...n, data: { ...n.data, g: { ...n.data.g, ...patch } } } : n)));
    touch();
  };
  const remove = (id: string) => {
    setNodes((ns) => ns.filter((n) => n.id !== id));
    setEdges((es) => es.filter((e) => e.source !== id && e.target !== id));
    setSelected(null);
    touch();
  };

  const saveM = useWMutation<void, Workflow>(pid, 'put', () => `/${wf.workflow_id}`, () => ({ graph, name, description }));
  const publishM = useWMutation<void, Workflow>(pid, 'post', () => `/${wf.workflow_id}/publish`, () => ({ note }));
  const runM = useWMutation<{ test: boolean }, { run_id: string }>(pid, 'post', () => `/${wf.workflow_id}/runs`, (b) => ({ test: b.test, inputs: runInputs }));
  const busy = saveM.isPending || publishM.isPending || runM.isPending;
  const failure = saveM.error || publishM.error || runM.error;
  const serverProblems = apiProblems(failure);
  const shown = serverProblems?.errors.length ? serverProblems.errors : errs;

  const save = async () => { if (dirty) { await saveM.mutateAsync(); setDirty(false); } };
  const doPublish = async () => {
    try { await save(); await publishM.mutateAsync(); setMessage('Published. The new version is live.'); } catch { /* shown below */ }
  };
  const doRun = async (test: boolean) => {
    try { await save(); const r = await runM.mutateAsync({ test }); goTo('inspector', r.run_id); } catch { /* shown below */ }
  };

  const sel = nodes.find((n) => n.id === selected)?.data.g;
  const upstream = useMemo(() => {
    if (!sel) return [];
    const parents = new Map<string, string[]>();
    edges.forEach((e) => parents.set(e.target, [...(parents.get(e.target) ?? []), e.source]));
    const seen = new Set<string>();
    const stack = [...(parents.get(sel.id) ?? [])];
    while (stack.length) { const x = stack.pop()!; if (!seen.has(x)) { seen.add(x); stack.push(...(parents.get(x) ?? [])); } }
    return nodes.filter((n) => seen.has(n.id)).map((n) => n.data.g);
  }, [sel, edges, nodes]);
  const start = graph.nodes.find((n) => meta.node_types[n.type]?.start);
  const manualInputs = start?.type === 'trigger' ? ((start.config.inputs as string[]) ?? []) : [];
  const grouped = CATEGORY_ORDER.map((c) => [c, Object.entries(meta.node_types).filter(([, t]) => t.category === c)] as const);

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <input className={`${input} max-w-xs text-[14px] font-medium`} aria-label="Workflow name" value={name} onChange={(e) => { setName(e.target.value); touch(); }} />
        <StatusBadge status={wf.status} />
        {wf.published_version && <span className="text-[11px] text-ink-muted">v{wf.published_version} live</span>}
        {(dirty || wf.has_unpublished_changes) && <span className="text-[11px] text-status-degraded">{dirty ? 'Unsaved changes' : 'Draft differs from the live version'}</span>}
        <span className="flex-1" />
        <button type="button" className={btn} disabled={busy || !dirty} onClick={() => void save()}>Save draft</button>
        <button type="button" className={btn} disabled={busy} onClick={() => void doRun(true)}>Test run</button>
        {wf.published_version && <button type="button" className={btn} disabled={busy} onClick={() => void doRun(false)}>Run live version</button>}
        <input className={`${input} max-w-[160px]`} placeholder="Version note" aria-label="Version note" value={note} onChange={(e) => setNote(e.target.value)} />
        <button type="button" className={primary} disabled={busy || (check ? !check.valid : false)} onClick={() => void doPublish()}>Publish</button>
      </div>
      {manualInputs.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 text-[12px]">
          <span className="text-ink-muted">Run inputs:</span>
          {manualInputs.map((k) => (
            <input key={k} className={`${input} max-w-[180px]`} placeholder={k} aria-label={`Input ${k}`} value={runInputs[k] ?? ''}
              onChange={(e) => setRunInputs({ ...runInputs, [k]: e.target.value })} />
          ))}
        </div>
      )}
      {message && <p role="status" className="text-[12px] text-status-ok">{message}</p>}
      {failure && <p role="alert" className="text-[12px] text-severity-critical">{errorText(failure)}</p>}

      <div className="grid gap-3 lg:grid-cols-[150px_1fr_340px]">
        <nav aria-label="Add a step" className="space-y-2">
          {grouped.map(([cat, types]) => (
            <div key={cat}>
              <p className="mb-1 text-[12px] text-ink-muted">{CATEGORY_LABEL[cat]}</p>
              {types.map(([key, t]) => (
                <button key={key} type="button" draggable title={`${t.summary} (click or drag onto canvas)`}
                  onDragStart={(e) => { e.dataTransfer.setData('application/x-dristik-step', key); e.dataTransfer.effectAllowed = 'copy'; }}
                  onClick={() => add(key)}
                  className="mb-1 flex w-full cursor-grab items-center gap-1.5 rounded-control border border-line-subtle bg-surface px-2 py-1 text-left text-[11px] hover:bg-elevated active:cursor-grabbing">
                  <span className="h-2 w-2 rounded-full" style={{ background: NODE_COLOR[t.category] }} />{t.label}
                </button>
              ))}
            </div>
          ))}
          <p className="text-[10px] text-ink-muted">Click or drag a step onto the canvas. Drag from a step’s right edge to connect; select and press Delete to remove.</p>
        </nav>

        <div
          className="h-[600px] rounded-md border border-line-subtle"
          aria-label="Workflow canvas"
          onDragOver={(e) => { e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; }}
          onDrop={(e) => {
            e.preventDefault();
            const stepType = e.dataTransfer.getData('application/x-dristik-step');
            if (!stepType) return;
            const rect = e.currentTarget.getBoundingClientRect();
            add(stepType, { x: Math.max(20, Math.round(e.clientX - rect.left - 80)), y: Math.max(20, Math.round(e.clientY - rect.top - 24)) });
          }}
        >
          <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} onNodesChange={onNodesChange} onEdgesChange={onEdgesChange} onConnect={onConnect}
            onPaneClick={() => setSelected(null)} fitView proOptions={{ hideAttribution: true }} deleteKeyCode={['Delete', 'Backspace']}>
            <Background /><Controls /><MiniMap pannable zoomable />
          </ReactFlow>
        </div>

        <aside className="space-y-3">
          {sel ? (
            <Card title={meta.node_types[sel.type]?.label ?? sel.type} actions={<button type="button" className={btn} onClick={() => remove(sel.id)}>Remove step</button>}>
              <NodeForm meta={meta} node={sel} upstream={upstream} problems={[...shown, ...warns]} onChange={(config) => updateNode(sel.id, { config })}
                onRename={(n) => updateNode(sel.id, { name: n })} />
            </Card>
          ) : (
            <Card title="Workflow settings">
              <div className="space-y-2 text-[12px]">
                <label className="block"><span className="font-medium">Description</span>
                  <textarea className={input} rows={3} value={description} onChange={(e) => { setDescription(e.target.value); touch(); }} /></label>
                <label className="block"><span className="font-medium">Steps that may run at the same time</span>
                  <input type="number" className={input} min={1} max={8} value={settings.max_parallel ?? 4}
                    onChange={(e) => { setSettings({ ...settings, max_parallel: Number(e.target.value) }); touch(); }} /></label>
                <label className="block"><span className="font-medium">Token limit per run (input + output)</span>
                  <input type="number" className={input} min={1000} step="1000" value={settings.max_run_tokens ?? ''}
                    placeholder={check ? `${num(check.plan_run_tokens)} (your plan's limit)` : "Your plan's limit"}
                    onChange={(e) => { setSettings({ ...settings, max_run_tokens: e.target.value === '' ? undefined : Number(e.target.value) }); touch(); }} /></label>
                <label className="block"><span className="font-medium">Time limit per run (minutes)</span>
                  <input type="number" className={input} min={1} value={settings.run_timeout_minutes ?? 120}
                    onChange={(e) => { setSettings({ ...settings, run_timeout_minutes: Number(e.target.value) }); touch(); }} /></label>
                <p className="text-ink-muted">Select a step on the canvas to configure it.</p>
              </div>
            </Card>
          )}
          <Card title={check ? (check.valid ? 'Ready to publish' : `${check.errors.length} problem${check.errors.length === 1 ? '' : 's'} to fix`) : 'Checking…'}>
            <div className="space-y-1 text-[12px]" aria-label="Validation">
              {shown.map((p, i) => (
                <button key={`e${i}`} type="button" className="block text-left text-severity-critical hover:underline" onClick={() => p.node_id && setSelected(p.node_id)}>
                  {p.node_id ? <b>{nodes.find((n) => n.id === p.node_id)?.data.g.name ?? p.node_id}: </b> : null}{p.message}
                </button>
              ))}
              {warns.map((p, i) => (
                <p key={`w${i}`} className="text-status-degraded">{p.node_id ? <b>{nodes.find((n) => n.id === p.node_id)?.data.g.name ?? p.node_id}: </b> : null}{p.message}</p>
              ))}
              {check && (
                <p className="pt-1 text-ink-muted">
                  {check.parallel_groups.length} stage{check.parallel_groups.length === 1 ? '' : 's'}
                  {check.parallel_groups.some((g) => g.length > 1) ? ', with steps running in parallel' : ''} · AI steps use at most {num(check.estimated_max_tokens)} tokens per run (with retries)
                  {check.permissions_needed.length ? ` · needs ${check.permissions_needed.join(', ')}` : ''}
                </p>
              )}
            </div>
          </Card>
        </aside>
      </div>
    </div>
  );
}
