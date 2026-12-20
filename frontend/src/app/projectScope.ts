/**
 * Project-scoped URLs.
 *
 * Everything that reads or writes one project's data lives under `/p/:projectId/...`, so a link
 * always opens the same project for whoever follows it. Workspace pages (projects list,
 * organisation, billing, integrations, admin, public pages) stay at the root.
 *
 * Paths in code and navigation are written as *logical* paths (`/seo/keyword-research`);
 * `toProjectPath` turns them into real URLs for the active project.
 */

export const PROJECT_ROUTE_PREFIX = '/p';
/** A project's home page (its command center). */
export const PROJECT_HOME = '/dashboard';
/** Where people land after signing in. */
export const START_PAGE = '/ask-ai';
const PROJECT_URL = /^\/p\/([^/?#]+)(\/[^?#]*)?([?#].*)?$/;

/** Workspace-level paths. Checked first, so they win over a broader project prefix. */
const WORKSPACE_PREFIXES = [
  '/projects',
  '/workspace',
  '/dashboard/portfolio',
  '/agency',
  '/integrations',
  '/platform',
  '/tools',
  '/rubric',
  '/organisation',
  '/billing',
  '/admin',
  '/account',
  '/oauth',
  '/agents/providers',
  '/login',
  '/signup',
  '/forgot-password',
  '/reset-password',
  '/grader',
  '/portal',
  '/r',
  '/api',
  '/openapi',
  '/docs',
];

/** Paths whose data belongs to one project. */
const PROJECT_PREFIXES = [
  '/settings',
  '/dashboard',
  '/audits',
  '/execution',
  '/seo',
  '/geo',
  '/aeo',
  '/cro',
  '/copywriting',
  '/content',
  '/local',
  '/agents',
  '/findings',
  '/evidence',
  '/reports',
  '/bi',
  '/ask-ai',
  '/competitors',
  '/remediation',
  '/intelligence',
  '/copilot',
  '/explore',
];

function hasPrefix(path: string, prefix: string): boolean {
  return path === prefix || path.startsWith(`${prefix}/`);
}

function splitSuffix(path: string): [string, string] {
  const i = path.search(/[?#]/);
  return i === -1 ? [path, ''] : [path.slice(0, i), path.slice(i)];
}

/** True when a logical path (no `/p/:id` prefix) shows one project's data. */
export function isProjectScoped(path: string): boolean {
  const [pathname] = splitSuffix(path);
  if (!pathname.startsWith('/') || pathname.startsWith('//')) return false;
  if (WORKSPACE_PREFIXES.some((p) => hasPrefix(pathname, p))) return false;
  return PROJECT_PREFIXES.some((p) => hasPrefix(pathname, p));
}

/** Splits `/p/:projectId/rest` into its parts; `null` for workspace URLs. */
export function parseProjectUrl(url: string): { projectId: string; path: string; suffix: string } | null {
  const m = PROJECT_URL.exec(url);
  if (!m || !m[1]) return null;
  let projectId: string;
  try {
    projectId = decodeURIComponent(m[1]);
  } catch {
    return null; // malformed escape: not a project URL
  }
  return { projectId, path: m[2] || PROJECT_HOME, suffix: m[3] || '' };
}

/**
 * The real URL for a logical path in a project. Workspace paths, external URLs and URLs that
 * already carry a project are returned unchanged; without a project, project paths are too
 * (the router sends them to the active project or to project setup).
 */
export function toProjectPath(path: string, projectId: string | null | undefined): string {
  if (!projectId || parseProjectUrl(path) || !isProjectScoped(path)) return path;
  return `${PROJECT_ROUTE_PREFIX}/${encodeURIComponent(projectId)}${path}`;
}

/** The logical path of a URL (drops `/p/:projectId`). */
export function toLogicalPath(url: string): string {
  const parsed = parseProjectUrl(url);
  return parsed ? `${parsed.path}${parsed.suffix}` : url;
}

/** Path segments that identify a single record of the old project. */
const RECORD_ROUTES: { pattern: RegExp; listPath: string }[] = [
  { pattern: /^\/audits\/(?!new$|quick-scan$|running$|scheduled$|history$|compare$|templates$)[^/]+(\/.*)?$/, listPath: '/audits' },
  { pattern: /^\/execution\/[^/]+$/, listPath: '/audits' },
  { pattern: /^\/reports\/(?!catalog$|generate$|builder$)[^/]+$/, listPath: '/reports' },
  { pattern: /^\/findings\/(?!critical$|verification$|hypotheses$|register$)[^/]+$/, listPath: '/findings' },
  { pattern: /^\/cro\/audits\/[^/]+$/, listPath: '/cro/history' },
  { pattern: /^\/cro\/experiments\/(?!new$)[^/]+$/, listPath: '/cro/experiments' },
];

/**
 * Where to go when switching project from `currentUrl`: the same page in the other project,
 * except pages of one record (an audit, a report, a finding), which belong to the old project
 * and fall back to their list.
 */
export function switchProjectUrl(currentUrl: string, nextProjectId: string): string {
  const parsed = parseProjectUrl(currentUrl);
  if (!parsed) return toProjectPath(PROJECT_HOME, nextProjectId);
  const record = RECORD_ROUTES.find((r) => r.pattern.test(parsed.path));
  const path = record ? record.listPath : parsed.path;
  // Query strings often carry the old project's ids (?audit=, ?finding=): drop them.
  return toProjectPath(path, nextProjectId);
}
