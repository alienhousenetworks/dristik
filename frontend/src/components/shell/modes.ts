import { BookOpen, ClipboardCheck, LineChart, type LucideIcon } from 'lucide-react';

/** The three ways of working in a project. Each shows only its own menu. */
export type AppMode = 'audit' | 'report' | 'analysis';

export const APP_MODES: { id: AppMode; label: string; entry: string; icon: LucideIcon; hint: string }[] = [
  { id: 'audit', label: 'Audit', entry: '/audits', icon: ClipboardCheck, hint: 'Run audits and watch them live' },
  { id: 'report', label: 'Report', entry: '/reports', icon: BookOpen, hint: 'PDFs, reports and summaries' },
  { id: 'analysis', label: 'Analysis', entry: '/dashboard', icon: LineChart, hint: 'Every detail on screen' },
];

const MODE_PATHS: [AppMode, string[]][] = [
  ['audit', ['/audits', '/execution', '/agents']],
  [
    'report',
    [
      '/reports',
      '/bi',
      '/dashboard/score-trends',
      '/dashboard/outcomes',
      '/dashboard/health',
      '/remediation/roadmap',
      '/findings/register',
      '/evidence/integrity',
    ],
  ],
  [
    'analysis',
    ['/dashboard', '/seo', '/geo', '/aeo', '/cro', '/copywriting', '/content', '/local', '/findings', '/evidence',
      '/competitors', '/remediation', '/intelligence', '/copilot'],
  ],
];

/** Workspace pages that share a prefix with a project page and belong to no mode. */
const NO_MODE = ['/dashboard/portfolio', '/agents/providers'];

const under = (path: string, prefix: string) => path === prefix || path.startsWith(`${prefix}/`);

/** The mode a logical path belongs to, or null for pages shown in every mode (Ask AI, settings, billing). */
export function modeForPath(path: string): AppMode | null {
  if (NO_MODE.some((p) => under(path, p))) return null;
  return MODE_PATHS.find(([, prefixes]) => prefixes.some((p) => under(path, p)))?.[0] ?? null;
}
