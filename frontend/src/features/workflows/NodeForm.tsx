import { input, sel } from '@/features/brand-vault/ui';
import type { Field, GNode, Meta, Problem, Tool } from './api';

interface Props {
  meta: Meta;
  node: GNode;
  upstream: GNode[];
  problems: Problem[];
  onChange: (config: Record<string, unknown>) => void;
  onRename: (name: string) => void;
  readOnly?: boolean;
}

const asList = (v: unknown): string[] => (Array.isArray(v) ? v.map(String) : []);

/** Configuration form for one step, generated from the step type's fields. */
export function NodeForm({ meta, node, upstream, problems, onChange, onRename, readOnly }: Props) {
  const type = meta.node_types[node.type];
  if (!type) return <p role="alert" className="text-[12px] text-severity-critical">Unknown step type “{node.type}”.</p>;
  const cfg = { ...Object.fromEntries(type.fields.filter((f) => f.default !== undefined).map((f) => [f.key, f.default])), ...node.config };
  const set = (k: string, v: unknown) => onChange({ ...node.config, [k]: v });
  const fieldErr = (k: string | null) => problems.filter((p) => p.node_id === node.id && p.field === k);
  const general = problems.filter((p) => p.node_id === node.id && !p.field);
  const visible = (f: Field) => !f.show_if || Object.entries(f.show_if).every(([k, v]) => cfg[k] === v);
  return (
    <fieldset disabled={readOnly} className="space-y-3">
      <label className="block text-[12px]">
        <span className="font-medium">Step name</span>
        <input className={input} value={node.name} onChange={(e) => onRename(e.target.value)} aria-label="Step name" />
      </label>
      <p className="text-[11px] text-ink-muted">{type.summary} · id <code>{node.id}</code></p>
      {general.map((p, i) => <p key={i} role="alert" className="text-[12px] text-severity-critical">{p.message}</p>)}
      {type.fields.filter(visible).map((f) => (
        <div key={f.key} className="text-[12px]">
          <label className="mb-0.5 block font-medium" htmlFor={`f-${node.id}-${f.key}`}>{f.label}{f.required ? ' *' : ''}</label>
          <Control meta={meta} f={f} value={cfg[f.key]} upstream={upstream} id={`f-${node.id}-${f.key}`} onChange={(v) => set(f.key, v)} />
          {f.help && <p className="mt-0.5 text-[11px] text-ink-muted">{f.help}</p>}
          {fieldErr(f.key).map((p, i) => <p key={i} role="alert" className="mt-0.5 text-[11px] text-severity-critical">{p.message}</p>)}
        </div>
      ))}
      {node.type === 'data_source' && Boolean(cfg.tool) && (
        <ToolArgs tool={meta.tools.find((t) => t.key === cfg.tool)} value={(cfg.args as Record<string, unknown>) ?? {}} onChange={(v) => set('args', v)} />
      )}
      {['template', 'textarea'].some((t) => type.fields.some((f) => f.type === t)) && (
        <p className="rounded-control bg-elevated p-2 text-[11px] text-ink-secondary">
          Insert values with <code>{'{{nodes.step_id.field}}'}</code>, <code>{'{{trigger.payload.…}}'}</code>, <code>{'{{inputs.name}}'}</code> or{' '}
          <code>{'{{project.name}}'}</code>. Earlier steps: {upstream.length ? upstream.map((u) => u.id).join(', ') : 'none'}.
        </p>
      )}
    </fieldset>
  );
}

function Control({ meta, f, value, upstream, id, onChange }: { meta: Meta; f: Field; value: unknown; upstream: GNode[]; id: string; onChange: (v: unknown) => void }) {
  switch (f.type) {
    case 'textarea':
    case 'template': {
      const tokens = [
        '{{project.name}}',
        '{{project.primary_domain}}',
        '{{trigger.payload}}',
        ...upstream.map((u) => `{{nodes.${u.id}.summary}}`),
      ];
      const str = String(value ?? '');
      return (
        <div className="space-y-1">
          <textarea id={id} className={input} rows={f.type === 'textarea' ? 4 : 2} value={str} onChange={(e) => onChange(e.target.value)} />
          <div className="flex flex-wrap gap-1" aria-label={`Insert variable into ${f.label}`}>
            {tokens.map((tok) => (
              <button
                key={tok}
                type="button"
                onClick={() => onChange(str ? `${str}${str.endsWith(' ') ? '' : ' '}${tok}` : tok)}
                className="rounded-control border border-line-subtle bg-elevated px-1.5 py-0.5 font-mono text-[10px] text-ink-secondary hover:border-accent hover:text-ink-primary"
              >
                + {tok}
              </button>
            ))}
          </div>
        </div>
      );
    }
    case 'number':
      return <input id={id} type="number" className={input} min={f.min} max={f.max} step="any" value={value === undefined || value === null ? '' : String(value)}
        onChange={(e) => onChange(e.target.value === '' ? null : Number(e.target.value))} />;
    case 'boolean':
      return <input id={id} type="checkbox" checked={Boolean(value)} onChange={(e) => onChange(e.target.checked)} />;
    case 'select':
      return (
        <select id={id} className={sel} value={String(value ?? '')} onChange={(e) => onChange(e.target.value)}>
          {!f.required && <option value="">—</option>}
          {(f.options ?? []).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
      );
    case 'multiselect':
      return (
        <div id={id} className="flex flex-wrap gap-3">
          {(f.options ?? []).map(([v, l]) => (
            <label key={v} className="flex items-center gap-1">
              <input type="checkbox" checked={asList(value).includes(v)}
                onChange={(e) => onChange(e.target.checked ? [...asList(value), v] : asList(value).filter((x) => x !== v))} />{l}
            </label>
          ))}
        </div>
      );
    case 'time':
      return <input id={id} type="time" className={input} value={String(value ?? '')} onChange={(e) => onChange(e.target.value)} />;
    case 'list':
    case 'email_list':
      return <input id={id} className={input} placeholder="comma-separated" value={asList(value).join(', ')}
        onChange={(e) => onChange(e.target.value.split(',').map((s) => s.trim()).filter(Boolean))} />;
    case 'inputs':
      return (
        <div id={id} className="flex flex-wrap gap-3">
          {upstream.length === 0 && <span className="text-ink-muted">Connect earlier steps first.</span>}
          {upstream.map((u) => (
            <label key={u.id} className="flex items-center gap-1">
              <input type="checkbox" checked={asList(value).includes(u.id)}
                onChange={(e) => onChange(e.target.checked ? [...asList(value), u.id] : asList(value).filter((x) => x !== u.id))} />{u.name}
            </label>
          ))}
        </div>
      );
    case 'tool':
      return (
        <select id={id} className={sel} value={String(value ?? '')} onChange={(e) => onChange(e.target.value)}>
          <option value="">Choose data…</option>
          {meta.tools.map((t) => <option key={t.key} value={t.key}>{t.label}{t.external_cost ? ' (paid API)' : ''}</option>)}
        </select>
      );
    case 'tools':
      return (
        <div id={id} className="space-y-1">
          {meta.tools.map((t) => (
            <label key={t.key} className="flex items-start gap-2">
              <input type="checkbox" className="mt-0.5" checked={asList(value).includes(t.key)}
                onChange={(e) => onChange(e.target.checked ? [...asList(value), t.key] : asList(value).filter((x) => x !== t.key))} />
              <span><span className="font-medium">{t.label}</span>{t.external_cost && <span className="text-severity-high"> · paid API</span>}
                {t.vault && <span className="text-ink-muted"> · Brand Vault</span>}<br /><span className="text-ink-muted">{t.description}</span></span>
            </label>
          ))}
        </div>
      );
    case 'model':
      return (
        <select id={id} className={sel} value={String(value ?? 'platform')} onChange={(e) => onChange(e.target.value)}>
          {meta.models.map((m) => <option key={m.id} value={m.id} disabled={!m.available}>{m.label}{m.available ? '' : ' (unavailable)'}</option>)}
        </select>
      );
    case 'schema':
      return <SchemaInput id={id} value={value} onChange={onChange} />;
    case 'condition':
      return <RulesInput id={id} meta={meta} value={value} upstream={upstream} onChange={onChange} />;
    default:
      return <input id={id} className={input} value={String(value ?? '')} onChange={(e) => onChange(e.target.value)} />;
  }
}

function SchemaInput({ id, value, onChange }: { id: string; value: unknown; onChange: (v: unknown) => void }) {
  const text = value ? JSON.stringify(value, null, 2) : '';
  return (
    <textarea id={id} className={`${input} font-mono`} rows={value ? 6 : 2} defaultValue={text} placeholder='{"type": "object", "required": ["summary"], "properties": {"summary": {"type": "string"}}}'
      onBlur={(e) => {
        const t = e.target.value.trim();
        if (!t) return onChange(null);
        try { onChange(JSON.parse(t)); e.target.setCustomValidity(''); } catch { e.target.setCustomValidity('Not valid JSON'); e.target.reportValidity(); }
      }} />
  );
}

interface Rule { path: string; op: string; value: string }
function RulesInput({ id, meta, value, upstream, onChange }: { id: string; meta: Meta; value: unknown; upstream: GNode[]; onChange: (v: unknown) => void }) {
  const rules = (Array.isArray(value) ? value : []) as Rule[];
  const put = (i: number, r: Partial<Rule>) => onChange(rules.map((x, j) => (j === i ? { ...x, ...r } : x)));
  return (
    <div id={id} className="space-y-1">
      <datalist id={`${id}-paths`}>{upstream.map((u) => <option key={u.id} value={`nodes.${u.id}.`} />)}</datalist>
      {rules.map((r, i) => (
        <div key={i} className="flex gap-1">
          <input className={input} list={`${id}-paths`} placeholder="nodes.step.field" aria-label={`Rule ${i + 1} value to test`} value={r.path} onChange={(e) => put(i, { path: e.target.value })} />
          <select className={sel} aria-label={`Rule ${i + 1} operator`} value={r.op} onChange={(e) => put(i, { op: e.target.value })}>
            {Object.entries(meta.operators).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
          </select>
          {!['exists', 'empty', 'not_empty'].includes(r.op) && (
            <input className={input} aria-label={`Rule ${i + 1} compare with`} value={String(r.value ?? '')} onChange={(e) => put(i, { value: e.target.value })} />
          )}
          <button type="button" className="px-1 text-ink-muted" aria-label={`Remove rule ${i + 1}`} onClick={() => onChange(rules.filter((_, j) => j !== i))}>×</button>
        </div>
      ))}
      <button type="button" className="text-[11px] text-accent" onClick={() => onChange([...rules, { path: '', op: 'eq', value: '' }])}>+ Add rule</button>
    </div>
  );
}

function ToolArgs({ tool, value, onChange }: { tool?: Tool; value: Record<string, unknown>; onChange: (v: Record<string, unknown>) => void }) {
  if (!tool) return null;
  return (
    <div className="space-y-2 rounded-control border border-line-subtle p-2 text-[12px]">
      <p className="text-ink-muted">{tool.description}{tool.external_cost ? ' Each run calls a paid data provider.' : ''}</p>
      {tool.args.map((a) => (
        <label key={a.name} className="block">
          <span className="font-medium">{a.label}</span>
          {a.options ? (
            <select className={sel} value={String(value[a.name] ?? a.default ?? '')} onChange={(e) => onChange({ ...value, [a.name]: e.target.value })}>
              {a.options.map((o) => <option key={o} value={o}>{o || 'any'}</option>)}
            </select>
          ) : (
            <input className={input} type={a.type === 'number' ? 'number' : 'text'} value={String(value[a.name] ?? a.default ?? '')}
              onChange={(e) => onChange({ ...value, [a.name]: a.type === 'number' ? Number(e.target.value) : e.target.value })} />
          )}
        </label>
      ))}
    </div>
  );
}
