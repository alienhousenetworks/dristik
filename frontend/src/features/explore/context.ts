import type { JsonSchema, Operation } from './types';
import type { ParamValues } from './execute';

/** What the app already knows about where the user is working. */
export interface WorkContext {
  projectId: string | null;
  domain: string | null;
  brandName: string | null;
  competitors: string[];
  auditId: string | null;
}

/** Tags whose `audit_id` path parameter is an analysis (audit run) id. */
const ANALYSIS_AUDIT_TAGS = new Set([
  'Analyses',
  'Executive Reports',
  'Progressive Reports',
  'Module Reports',
  'Enterprise Audit Contract',
  'Visual Intelligence & Events',
  'Visitor Behaviour & Heatmaps',
  'Deep Crawls',
]);

/** The value the context supplies for a parameter or body field of this name, if any. */
export function contextValue(name: string, op: Operation, ctx: WorkContext): string | string[] | undefined {
  const site = ctx.domain ? `https://${ctx.domain}` : undefined;
  switch (name) {
    case 'project_id':
      return ctx.projectId ?? undefined;
    case 'analysis_id':
      return ctx.auditId ?? undefined;
    case 'run_id': // workflow and monitoring runs use run_id too; only audit-run tags mean the audit
    case 'audit_id':
      return ANALYSIS_AUDIT_TAGS.has(op.tag) ? ctx.auditId ?? undefined : undefined;
    case 'domain':
    case 'target_domain':
    case 'hostname':
      return ctx.domain ?? undefined;
    case 'website_url':
    case 'site_url':
    case 'target_url':
      return site;
    case 'brand_name':
    case 'brand':
      return ctx.brandName ?? undefined;
    case 'competitors':
    case 'competitor_domains':
      return ctx.competitors.length ? ctx.competitors : undefined;
    default:
      return undefined;
  }
}

export function initialParams(op: Operation, ctx: WorkContext): ParamValues {
  const values: ParamValues = {};
  for (const p of op.params) {
    const fromContext = contextValue(p.name, op, ctx);
    if (typeof fromContext === 'string') values[p.name] = fromContext;
    else if (p.schema.default !== undefined && p.schema.default !== null) values[p.name] = p.schema.default as string;
  }
  return values;
}

/** A starting request body: schema defaults plus what the context knows. */
export function initialBody(schema: JsonSchema | null, op: Operation, ctx: WorkContext): unknown {
  if (!schema) return undefined;
  if (schema.type === 'array') return [];
  if (!schema.properties) return schema.type === 'object' ? {} : undefined;
  const out: Record<string, unknown> = {};
  for (const [key, prop] of Object.entries(schema.properties)) {
    const fromContext = contextValue(key, op, ctx);
    // A list from context (competitor domains) only fits a list of strings, not objects or a map.
    const fits = Array.isArray(fromContext)
      ? prop.type === 'array' && (prop.items?.type ?? 'string') === 'string'
      : prop.type !== 'array' || (prop.items?.type ?? 'string') === 'string';
    if (fromContext !== undefined && fits) {
      out[key] = prop.type === 'array' && typeof fromContext === 'string' ? [fromContext] : fromContext;
    } else if (prop.default !== undefined) {
      out[key] = prop.default;
    }
  }
  return out;
}

export interface IdOption {
  value: string;
  label: string;
}

const LABEL_KEYS = ['name', 'title', 'label', 'website_url', 'url', 'domain', 'hostname', 'prompt', 'keyword', 'status', 'created_at'];

function firstArray(data: unknown): unknown[] | null {
  if (Array.isArray(data)) return data;
  if (data && typeof data === 'object') {
    for (const v of Object.values(data as Record<string, unknown>)) {
      if (Array.isArray(v) && v.some((x) => x && typeof x === 'object')) return v;
    }
  }
  return null;
}

/** Turns a collection response into options for `param` (by key name, then `id`). */
export function extractOptions(data: unknown, param: string): IdOption[] {
  const rows = firstArray(data);
  if (!rows) return [];
  const out: IdOption[] = [];
  const seen = new Set<string>();
  for (const row of rows) {
    if (!row || typeof row !== 'object') continue;
    const r = row as Record<string, unknown>;
    const raw = r[param] ?? r.id ?? Object.entries(r).find(([k]) => k.endsWith('_id'))?.[1];
    if (raw === undefined || raw === null || typeof raw === 'object') continue;
    const value = String(raw);
    if (seen.has(value)) continue;
    seen.add(value);
    const parts = LABEL_KEYS.map((k) => r[k]).filter((v) => typeof v === 'string' || typeof v === 'number').slice(0, 2);
    out.push({ value, label: parts.length ? `${parts.join(' · ')} — ${value}` : value });
  }
  return out;
}
