import { useId, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { cn } from '@/lib/cn';
import { contextValue, extractOptions, type WorkContext } from './context';
import { executeOperation, type ParamValues } from './execute';
import type { JsonSchema, Operation, OperationParam } from './types';

export const inputCls =
  'w-full rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[13px] text-ink-primary placeholder:text-ink-muted focus:border-accent focus:outline-none';

export function humanize(name: string): string {
  const s = name.replace(/[_-]+/g, ' ').replace(/([a-z])([A-Z])/g, '$1 $2').trim();
  return s.charAt(0).toUpperCase() + s.slice(1);
}

function Field({
  label,
  required,
  help,
  htmlFor,
  children,
}: {
  label: string;
  required?: boolean;
  help?: string;
  htmlFor: string;
  children: React.ReactNode;
}) {
  return (
    <div className="space-y-1">
      <label htmlFor={htmlFor} className="flex items-center gap-1 text-[12px] font-medium text-ink-secondary">
        {label}
        {required ? <span className="text-[var(--sev-critical)]" aria-label="required">*</span> : null}
      </label>
      {children}
      {help ? <p className="text-[11px] leading-snug text-ink-muted">{help}</p> : null}
    </div>
  );
}

/** One scalar value (string, number, boolean, enum, date). */
function ScalarInput({
  id,
  schema,
  value,
  onChange,
  placeholder,
}: {
  id: string;
  schema: JsonSchema;
  value: unknown;
  onChange: (v: unknown) => void;
  placeholder?: string;
}) {
  if (schema.enum?.length) {
    return (
      <select id={id} className={inputCls} value={value === undefined || value === null ? '' : String(value)} onChange={(e) => onChange(e.target.value === '' ? undefined : e.target.value)}>
        <option value="">—</option>
        {schema.enum.map((o) => (
          <option key={String(o)} value={String(o)}>
            {String(o)}
          </option>
        ))}
      </select>
    );
  }
  if (schema.type === 'boolean') {
    return (
      <select
        id={id}
        className={inputCls}
        value={value === true ? 'true' : value === false ? 'false' : ''}
        onChange={(e) => onChange(e.target.value === '' ? undefined : e.target.value === 'true')}
      >
        <option value="">—</option>
        <option value="true">Yes</option>
        <option value="false">No</option>
      </select>
    );
  }
  if (schema.type === 'integer' || schema.type === 'number') {
    return (
      <input
        id={id}
        type="number"
        className={inputCls}
        min={schema.minimum}
        max={schema.maximum}
        step={schema.type === 'integer' ? 1 : 'any'}
        value={value === undefined || value === null ? '' : String(value)}
        placeholder={placeholder}
        onChange={(e) => onChange(e.target.value === '' ? undefined : Number(e.target.value))}
      />
    );
  }
  const type = schema.format === 'date' ? 'date' : schema.format === 'date-time' ? 'datetime-local' : schema.format === 'email' ? 'email' : 'text';
  return (
    <input
      id={id}
      type={type}
      className={inputCls}
      maxLength={schema.maxLength}
      value={value === undefined || value === null ? '' : String(value)}
      placeholder={placeholder}
      onChange={(e) => onChange(e.target.value === '' ? undefined : e.target.value)}
    />
  );
}

function isScalar(s: JsonSchema): boolean {
  return Boolean(s.enum?.length) || ['string', 'number', 'integer', 'boolean'].includes(s.type ?? 'string') && !s.properties;
}

function isStringList(s: JsonSchema): boolean {
  return s.type === 'array' && Boolean(s.items) && isScalar(s.items!) && !s.items!.enum;
}

/** Dropdown of ids from the list endpoint behind a path parameter, with manual entry. */
function IdPicker({
  id,
  param,
  op,
  ctx,
  value,
  onChange,
}: {
  id: string;
  param: OperationParam & { source?: string };
  op: Operation;
  ctx: WorkContext;
  value: string;
  onChange: (v: string | undefined) => void;
}) {
  const [manual, setManual] = useState(false);
  const source = param.source!;
  const sourceOp: Operation = useMemo(
    () => ({ ...op, id: `GET ${source}`, method: 'GET', path: source, params: [], body: null }),
    [op, source],
  );
  const placeholders = [...source.matchAll(/\{([^}]+)\}/g)].map((m) => m[1]!);
  const pathValues: ParamValues = {};
  for (const name of placeholders) {
    const v = contextValue(name, op, ctx);
    if (typeof v === 'string') pathValues[name] = v;
  }
  const resolvable = placeholders.every((n) => pathValues[n]);
  const list = useQuery({
    queryKey: ['explore', 'options', source, pathValues],
    queryFn: ({ signal }) => executeOperation(sourceOp, pathValues, undefined, signal),
    enabled: resolvable && !manual,
    staleTime: 30_000,
    retry: false,
  });
  const options = list.data ? extractOptions(list.data.data, param.name) : [];

  if (manual || !resolvable || list.isError || (list.isSuccess && options.length === 0)) {
    return (
      <div className="space-y-1">
        <input id={id} className={inputCls} value={value} placeholder={param.name} onChange={(e) => onChange(e.target.value || undefined)} />
        {list.isSuccess && options.length === 0 && !manual ? (
          <p className="text-[11px] text-ink-muted">Nothing to choose from yet; enter an id.</p>
        ) : null}
        {manual ? (
          <button type="button" className="text-[11px] text-accent hover:underline" onClick={() => setManual(false)}>
            Choose from list
          </button>
        ) : null}
      </div>
    );
  }
  return (
    <div className="space-y-1">
      <select id={id} className={inputCls} value={value} disabled={list.isLoading} onChange={(e) => onChange(e.target.value || undefined)}>
        <option value="">{list.isLoading ? 'Loading…' : `Choose ${humanize(param.name).toLowerCase()}`}</option>
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
      <button type="button" className="text-[11px] text-accent hover:underline" onClick={() => setManual(true)}>
        Enter an id instead
      </button>
    </div>
  );
}

export function ParamFields({
  op,
  ctx,
  values,
  onChange,
}: {
  op: Operation;
  ctx: WorkContext;
  values: ParamValues;
  onChange: (next: ParamValues) => void;
}) {
  const base = useId();
  if (!op.params.length) return null;
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      {op.params.map((p) => {
        const id = `${base}-${p.in}-${p.name}`;
        const set = (v: unknown) => onChange({ ...values, [p.name]: v as ParamValues[string] });
        const param = p as OperationParam & { source?: string };
        const fromContext = typeof contextValue(p.name, op, ctx) === 'string';
        return (
          <Field
            key={`${p.in}:${p.name}`}
            label={humanize(p.name)}
            required={p.required}
            htmlFor={id}
            help={[p.description, fromContext ? 'Filled in from the current project.' : ''].filter(Boolean).join(' ')}
          >
            {p.in === 'path' && param.source && !fromContext ? (
              <IdPicker id={id} param={param} op={op} ctx={ctx} value={String(values[p.name] ?? '')} onChange={set} />
            ) : (
              <ScalarInput id={id} schema={p.schema} value={values[p.name]} onChange={set} placeholder={p.name} />
            )}
          </Field>
        );
      })}
    </div>
  );
}

function JsonField({
  id,
  value,
  onChange,
  onError,
  rows = 4,
}: {
  id: string;
  value: unknown;
  onChange: (v: unknown) => void;
  onError: (msg: string | null) => void;
  rows?: number;
}) {
  const [text, setText] = useState(() => (value === undefined ? '' : JSON.stringify(value, null, 2)));
  const [bad, setBad] = useState(false);
  return (
    <textarea
      id={id}
      rows={rows}
      spellCheck={false}
      className={cn(inputCls, 'font-mono text-[12px]', bad && 'border-[var(--sev-critical)]')}
      value={text}
      onChange={(e) => {
        setText(e.target.value);
        if (!e.target.value.trim()) {
          setBad(false);
          onError(null);
          onChange(undefined);
          return;
        }
        try {
          onChange(JSON.parse(e.target.value));
          setBad(false);
          onError(null);
        } catch {
          setBad(true);
          onError('Fix the JSON before running.');
        }
      }}
    />
  );
}

/** Request body editor: fields for simple object schemas, JSON for everything else. */
export function BodyFields({
  schema,
  value,
  onChange,
  onError,
}: {
  schema: JsonSchema;
  value: unknown;
  onChange: (v: unknown) => void;
  onError: (msg: string | null) => void;
}) {
  const base = useId();
  const [asJson, setAsJson] = useState(!schema.properties);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string | null>>({});
  const obj = (value && typeof value === 'object' && !Array.isArray(value) ? value : {}) as Record<string, unknown>;
  const required = new Set(schema.required ?? []);

  const reportField = (key: string, msg: string | null) => {
    const next = { ...fieldErrors, [key]: msg };
    setFieldErrors(next);
    onError(Object.values(next).find(Boolean) ?? null);
  };

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <span className="text-[12px] font-semibold uppercase tracking-wide text-ink-muted">Request body</span>
        {schema.properties ? (
          <button type="button" className="text-[11px] text-accent hover:underline" onClick={() => setAsJson((v) => !v)}>
            {asJson ? 'Edit as fields' : 'Edit as JSON'}
          </button>
        ) : null}
      </div>
      {asJson || !schema.properties ? (
        <JsonField key="whole" id={`${base}-body`} value={value} onChange={onChange} onError={onError} rows={10} />
      ) : (
        <div className="grid gap-3 sm:grid-cols-2">
          {Object.entries(schema.properties).map(([key, prop]) => {
            const id = `${base}-${key}`;
            const set = (v: unknown) => {
              const next = { ...obj };
              if (v === undefined) delete next[key];
              else next[key] = v;
              onChange(next);
            };
            const help = prop.description ?? (prop.title && prop.title !== humanize(key) ? prop.title : '');
            if (isScalar(prop)) {
              return (
                <Field key={key} label={humanize(key)} required={required.has(key)} help={help} htmlFor={id}>
                  <ScalarInput id={id} schema={prop} value={obj[key]} onChange={set} />
                </Field>
              );
            }
            if (isStringList(prop)) {
              const list = Array.isArray(obj[key]) ? (obj[key] as unknown[]).map(String).join('\n') : '';
              return (
                <Field key={key} label={humanize(key)} required={required.has(key)} help={[help, 'One per line.'].filter(Boolean).join(' ')} htmlFor={id}>
                  <textarea
                    id={id}
                    rows={3}
                    className={inputCls}
                    value={list}
                    onChange={(e) => {
                      const items = e.target.value.split('\n').map((s) => s.trim()).filter(Boolean);
                      const num = prop.items?.type === 'integer' || prop.items?.type === 'number';
                      set(items.length ? (num ? items.map(Number) : items) : undefined);
                    }}
                  />
                </Field>
              );
            }
            return (
              <div key={key} className="sm:col-span-2">
                <Field label={humanize(key)} required={required.has(key)} help={[help, 'JSON.'].filter(Boolean).join(' ')} htmlFor={id}>
                  <JsonField id={id} value={obj[key]} onChange={set} onError={(m) => reportField(key, m)} />
                </Field>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

/** Required inputs that are still empty, by label. */
export function missingRequired(op: Operation, values: ParamValues, body: unknown): string[] {
  const missing = op.params.filter((p) => p.required && (values[p.name] === undefined || values[p.name] === '')).map((p) => humanize(p.name));
  if (op.body && op.bodyRequired && op.body.required && body && typeof body === 'object' && !Array.isArray(body)) {
    const b = body as Record<string, unknown>;
    for (const key of op.body.required) {
      const v = b[key];
      if (v === undefined || v === null || v === '' || (Array.isArray(v) && v.length === 0 && op.body.properties?.[key]?.type !== 'array')) {
        missing.push(humanize(key));
      }
    }
  }
  return missing;
}
