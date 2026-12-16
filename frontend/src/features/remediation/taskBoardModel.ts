/**
 * One board for every fix Dristik generates. Four backends produce fix work, each with its own
 * status words; this module maps them onto one task shape and five columns.
 *
 *   site  → /remediation/patches/{analysis}       (code/content patches, applied through connectors)
 *   seo   → /seo/audits/{analysis}/tasks           (SEO remediation tasks for the same audit)
 *   cro   → /cro/remediation/tasks?audit_id=…      (CRO audit tasks for this domain)
 *   geo   → /geo/remediation/tasks?audit_id=…      (GEO audit tasks for this domain)
 *
 * Deployed is never treated as fixed: a task reaches "Verified" only when the backend's
 * independent verification says so.
 */

export type Pillar = 'site' | 'seo' | 'cro' | 'geo';
export type Stage = 'approve' | 'progress' | 'deployed' | 'verified' | 'attention';

export const STAGES: { id: Stage; label: string; hint: string }[] = [
  { id: 'approve', label: 'To approve', hint: 'Proposed fixes waiting for a decision' },
  { id: 'progress', label: 'In progress', hint: 'Approved and being implemented' },
  { id: 'deployed', label: 'Deployed, not yet checked', hint: 'Shipped, waiting for independent verification' },
  { id: 'verified', label: 'Verified', hint: 'Independently confirmed on the live site' },
  { id: 'attention', label: 'Needs attention', hint: 'Blocked, failed verification or regressed' },
];

export const PILLAR_LABEL: Record<Pillar, string> = {
  site: 'Site fix',
  seo: 'SEO',
  cro: 'CRO',
  geo: 'GEO',
};

export interface BoardTask {
  key: string;
  pillar: Pillar;
  id: string;
  title: string;
  stage: Stage;
  status: string;
  priority: string | null;
  owner: string | null;
  department: string | null;
  urls: string[];
  change: string | null;
  instructions: string | null;
  criteria: string[];
  approved: boolean;
  /** SEO tasks that exist only in the audit bundle have to be created before they can be edited. */
  persisted: boolean;
  deploymentRef: string | null;
  findingId: string | null;
  auditId: string | null;
  raw: Record<string, unknown>;
}

// ------------------------------------------------------------------ raw shapes (only the fields we read)

export interface CroTaskRaw {
  task_id: string;
  title: string;
  status?: string;
  approval_status?: string;
  verification_status?: string;
  priority?: string;
  owner?: string;
  department?: string;
  affected_urls?: string[];
  proposed_change?: string;
  implementation_instructions?: string;
  acceptance_criteria?: string[];
  deployment_ref?: string | null;
  linked_finding_ids?: string[];
}

export interface GeoTaskRaw {
  task_id: string;
  title: string;
  status?: string;
  approval_status?: string;
  priority?: string;
  owner?: string;
  department?: string;
  affected_pages?: string[];
  proposed_change?: string;
  implementation_instructions?: string;
  acceptance_criteria?: string[];
  deployment_ref?: string | null;
  finding_ids?: string[];
  implementation_verified?: boolean | null;
  outcome_improved?: string | null;
}

export interface SeoTaskRaw {
  task_id: string;
  finding_id?: string;
  problem?: string;
  title?: string;
  status?: string;
  approval_status?: string;
  verification_status?: string;
  priority?: string;
  owner?: string;
  department?: string;
  acceptance_criteria?: string[] | string | null;
  affected_scope?: { sample_urls?: string[] };
  implementation?: { summary?: string; steps?: string[] } | Record<string, unknown>;
  fix_type?: string;
}

export interface PatchRaw {
  patch_id?: string;
  id?: string;
  title?: string;
  patch_type?: string;
  status?: string;
  approval_status?: string;
  risk_level?: string;
  finding_id?: string;
  target_url?: string | null;
  metadata_payload?: Record<string, unknown>;
}

// ------------------------------------------------------------------ helpers

const up = (s: string | null | undefined) => String(s ?? '').trim().toUpperCase();

function list(v: unknown): string[] {
  if (Array.isArray(v)) return v.map((x) => String(x)).filter(Boolean);
  if (typeof v === 'string' && v.trim()) return v.split(/\n+/).map((x) => x.replace(/^[-*•]\s*/, '').trim()).filter(Boolean);
  return [];
}

/** Hosts compare without scheme and leading www. */
export function sameHost(url: string, domain: string | null): boolean {
  if (!domain) return true;
  const norm = (h: string) => h.toLowerCase().replace(/^https?:\/\//, '').replace(/^www\./, '').split('/')[0] ?? '';
  return norm(url) === norm(domain);
}

/** The domain variants an exact-match audit list might be stored under. */
export function domainVariants(domain: string | null): string[] {
  if (!domain) return [];
  const bare = domain.toLowerCase().replace(/^https?:\/\//, '').split('/')[0]!.replace(/^www\./, '');
  return [bare, `www.${bare}`];
}

// ------------------------------------------------------------------ stage mapping

export function croStage(t: CroTaskRaw): Stage {
  const s = up(t.status);
  const v = up(t.verification_status);
  if (v === 'FAILED' || v === 'REGRESSION_DETECTED' || s === 'BLOCKED' || s === 'REOPENED') return 'attention';
  if (s === 'VERIFIED' || v === 'VERIFIED') return 'verified';
  if (s === 'DEPLOYED' || s === 'AWAITING_VERIFICATION') return 'deployed';
  if (up(t.approval_status) === 'REJECTED') return 'attention';
  if (up(t.approval_status) !== 'APPROVED' && (s === 'BACKLOG' || s === '')) return 'approve';
  return 'progress';
}

export function geoStage(t: GeoTaskRaw): Stage {
  const s = up(t.status);
  if (s === 'FAILED_VERIFICATION' || s === 'BLOCKED' || s === 'REGRESSED') return 'attention';
  if (s === 'VERIFIED') return 'verified';
  if (s === 'DEPLOYED' || s === 'VERIFYING') return 'deployed';
  if (up(t.approval_status) === 'REJECTED') return 'attention';
  if (up(t.approval_status) !== 'APPROVED' && (s === 'OPEN' || s === '')) return 'approve';
  return 'progress';
}

export function seoStage(t: SeoTaskRaw): Stage {
  const s = up(t.status);
  const v = up(t.verification_status);
  if (s === 'VERIFIED_FIXED' || v === 'VERIFIED_FIXED') return 'verified';
  if (/FAIL|REGRESS|BLOCK|STILL_OPEN|REJECT/.test(s) || v === 'FAILED' || v === 'STILL_OPEN') return 'attention';
  if (/DEPLOY|APPLIED|RETEST|AWAITING|READY_FOR/.test(s)) return 'deployed';
  if (up(t.approval_status) !== 'APPROVED') return 'approve';
  return 'progress';
}

export function patchStage(p: PatchRaw): Stage {
  const s = up(p.approval_status ?? p.status ?? 'PROPOSED');
  if (s === 'VERIFIED' || s === 'FIXED') return 'verified';
  if (/FAIL|ROLLED_BACK|REJECT|BLOCK/.test(s)) return 'attention';
  if (/APPLIED|DEPLOY|RETEST|VERIFICATION_PENDING|MERGED|PR_OPEN/.test(s)) return 'deployed';
  if (s === 'APPROVED' || s === 'IN_PROGRESS' || s === 'TRIAGED') return 'progress';
  return 'approve';
}

// ------------------------------------------------------------------ normalisers

export function fromCro(t: CroTaskRaw, auditId: string): BoardTask {
  return {
    key: `cro:${t.task_id}`,
    pillar: 'cro',
    id: t.task_id,
    title: t.title,
    stage: croStage(t),
    status: t.status ?? 'backlog',
    priority: t.priority ?? null,
    owner: t.owner && t.owner !== 'Unassigned' ? t.owner : null,
    department: t.department ?? null,
    urls: t.affected_urls ?? [],
    change: t.proposed_change || null,
    instructions: t.implementation_instructions || null,
    criteria: list(t.acceptance_criteria),
    approved: up(t.approval_status) === 'APPROVED',
    persisted: true,
    deploymentRef: t.deployment_ref ?? null,
    findingId: t.linked_finding_ids?.[0] ?? null,
    auditId,
    raw: t as unknown as Record<string, unknown>,
  };
}

export function fromGeo(t: GeoTaskRaw, auditId: string): BoardTask {
  return {
    key: `geo:${t.task_id}`,
    pillar: 'geo',
    id: t.task_id,
    title: t.title,
    stage: geoStage(t),
    status: t.status ?? 'open',
    priority: t.priority ?? null,
    owner: t.owner && t.owner !== 'Unassigned' ? t.owner : null,
    department: t.department ?? null,
    urls: t.affected_pages ?? [],
    change: t.proposed_change || null,
    instructions: t.implementation_instructions || null,
    criteria: list(t.acceptance_criteria),
    approved: up(t.approval_status) === 'APPROVED',
    persisted: true,
    deploymentRef: t.deployment_ref ?? null,
    findingId: t.finding_ids?.[0] ?? null,
    auditId,
    raw: t as unknown as Record<string, unknown>,
  };
}

export function fromSeo(t: SeoTaskRaw, auditId: string): BoardTask {
  const impl = (t.implementation ?? {}) as { summary?: string; steps?: string[] };
  return {
    key: `seo:${t.task_id}`,
    pillar: 'seo',
    id: t.task_id,
    title: t.problem || t.title || t.fix_type || t.task_id,
    stage: seoStage(t),
    status: t.status ?? 'PLANNED',
    priority: t.priority ?? null,
    owner: t.owner ?? null,
    department: t.department ?? null,
    urls: t.affected_scope?.sample_urls ?? [],
    change: impl.summary ?? null,
    instructions: impl.steps?.length ? impl.steps.join('\n') : null,
    criteria: list(t.acceptance_criteria),
    approved: up(t.approval_status) === 'APPROVED',
    // approval_status only comes from the saved task row; bundle-only tasks lack it.
    persisted: t.approval_status !== undefined && t.approval_status !== null,
    deploymentRef: null,
    findingId: t.finding_id ?? (t.task_id.startsWith('REM_') ? t.task_id.slice(4) : null),
    auditId,
    raw: t as unknown as Record<string, unknown>,
  };
}

export function fromPatch(p: PatchRaw, auditId: string): BoardTask {
  const id = p.patch_id ?? p.id ?? '';
  const url = p.target_url || null;
  return {
    key: `site:${id}`,
    pillar: 'site',
    id,
    title: p.title || p.patch_type || id,
    stage: patchStage(p),
    status: p.approval_status ?? p.status ?? 'PROPOSED',
    priority: p.risk_level ? `risk ${p.risk_level.toLowerCase()}` : null,
    owner: null,
    department: null,
    urls: url ? [url] : [],
    change: null,
    instructions: null,
    criteria: [],
    approved: /APPROVED|APPLIED|VERIFIED/.test(up(p.approval_status ?? p.status)),
    persisted: true,
    deploymentRef: null,
    findingId: p.finding_id ?? null,
    auditId,
    raw: p as unknown as Record<string, unknown>,
  };
}

const PRIORITY_ORDER: Record<string, number> = { P0: 0, P1: 1, P2: 2, P3: 3 };

/** Highest priority first, then title, so each column reads top-down by urgency. */
export function sortTasks(tasks: BoardTask[]): BoardTask[] {
  return [...tasks].sort((a, b) => {
    const pa = PRIORITY_ORDER[up(a.priority)] ?? 9;
    const pb = PRIORITY_ORDER[up(b.priority)] ?? 9;
    return pa - pb || a.title.localeCompare(b.title);
  });
}

export function groupByStage(tasks: BoardTask[]): Record<Stage, BoardTask[]> {
  const out: Record<Stage, BoardTask[]> = { approve: [], progress: [], deployed: [], verified: [], attention: [] };
  for (const t of sortTasks(tasks)) out[t.stage].push(t);
  return out;
}
