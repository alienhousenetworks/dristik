import {
  BookOpen,
  Building2,
  ClipboardCheck,
  FileSearch,
  FolderKanban,
  Globe,
  LayoutDashboard,
  MessageSquareQuote,
  PenLine,
  Plug,
  Search,
  TrendingUp,
  Wrench,
  type LucideIcon,
} from 'lucide-react';
import { AEO_SECTIONS } from '@/features/aeo/aeoSections';
import { COPY_SECTIONS } from '@/features/copywriting/copySections';
import { CRO_SECTIONS } from '@/features/cro/croSections';
import { GEO_SECTIONS } from '@/features/geo/geoSections';
import { SEO_SECTIONS } from '@/features/seo/seoSections';

export interface NavItem {
  label: string;
  to: string;
  badge?: string;
}

export interface NavGroup {
  id: string;
  label: string;
  icon: LucideIcon;
  entry: string;
  /** `project`: pages of the active project (`/p/:projectId/...`); `workspace`: organization-wide. */
  scope: 'project' | 'workspace';
  staffOnly?: boolean;
  items: NavItem[];
}

const sectionItems = (sections: { label: string; path: string }[]): NavItem[] =>
  sections.map((s) => ({ label: s.label, to: s.path }));

export const NAV_GROUPS: NavGroup[] = [
  {
    id: 'overview',
    label: 'Project Overview',
    icon: LayoutDashboard,
    entry: '/dashboard',
    scope: 'project',
    items: [
      { label: 'Command Center', to: '/dashboard' },
      { label: 'Ask AI', to: '/ask-ai' },
      { label: 'Alerts & Monitoring', to: '/dashboard/alerts' },
      { label: 'Health Lanes', to: '/dashboard/health' },
      { label: 'Priorities', to: '/dashboard/priorities' },
      { label: 'Score Trends', to: '/dashboard/score-trends' },
      { label: 'Outcomes', to: '/dashboard/outcomes' },
      { label: 'Activity', to: '/dashboard/activity' },
      { label: 'More capabilities', to: '/explore' },
      { label: 'Project Settings', to: '/settings' },
    ],
  },
  {
    id: 'audits',
    scope: 'project',
    label: 'Audits',
    icon: ClipboardCheck,
    entry: '/audits',
    items: [
      { label: 'All Audits', to: '/audits' },
      { label: 'New Audit Wizard', to: '/audits/new' },
      { label: 'Quick Scan', to: '/audits/quick-scan' },
      { label: 'Running Audits', to: '/audits/running' },
      { label: 'Compare Runs', to: '/audits/compare' },
      { label: 'Presets', to: '/audits/templates' },
    ],
  },
  {
    id: 'seo',
    scope: 'project',
    label: 'SEO Intelligence',
    icon: Search,
    entry: '/seo',
    items: [{ label: 'Domain Overview', to: '/seo/domain-overview' }, { label: 'Local & Geo-Grid', to: '/local' }, { label: 'Business Profile changes', to: '/local/profile-changes' }, { label: 'Search Performance', to: '/seo/performance' }, { label: 'Keyword Research', to: '/seo/keyword-research' }, { label: 'Position Tracking', to: '/seo/position-tracking' }, { label: 'Backlinks', to: '/seo/backlink-research' }, ...sectionItems(SEO_SECTIONS)],
  },
  {
    id: 'geo',
    scope: 'project',
    label: 'GEO AI Visibility',
    icon: Globe,
    entry: '/geo',
    items: [...sectionItems(GEO_SECTIONS), { label: 'AI Visibility Monitoring', to: '/geo/ai-visibility' }, { label: 'Brand Knowledge Vault', to: '/geo/brand-vault' }, { label: 'Conversations & Query Fanout', to: '/geo/conversations' }, { label: 'AI Shopping', to: '/geo/shopping' }, { label: 'Agent Pages', to: '/geo/agent-pages' }, { label: 'AI Crawler Telemetry', to: '/geo/ai-crawlers' }, { label: 'Prompt Lab & Shopping', to: '/geo/prompt-lab' }, { label: 'AI Traffic & Revenue', to: '/geo/ai-traffic' }, { label: 'Pages & Crawlers', to: '/geo/pages' }, { label: 'AI Overviews & AI Mode', to: '/geo/ai-overviews' }, { label: 'AI PR prospects', to: '/geo/pr-prospects' }, { label: 'Citation & PR Outreach', to: '/geo/outreach' }, { label: 'Media monitoring', to: '/geo/media-monitoring' }],
  },
  {
    id: 'aeo',
    scope: 'project',
    label: 'AEO Answerability',
    icon: MessageSquareQuote,
    entry: '/aeo',
    items: sectionItems(AEO_SECTIONS),
  },
  {
    id: 'cro',
    scope: 'project',
    label: 'CRO & Conversion',
    icon: TrendingUp,
    entry: '/cro',
    items: sectionItems(CRO_SECTIONS),
  },
  {
    id: 'copywriting',
    scope: 'project',
    label: 'Copywriting',
    icon: PenLine,
    entry: '/copywriting',
    items: [{ label: 'GEO Content Studio', to: '/content/geo-studio' }, { label: 'Content Optimizer & Decay', to: '/content/studio' }, { label: 'Topic Finder', to: '/content/topics' }, { label: 'YouTube SEO', to: '/content/youtube' }, ...sectionItems(COPY_SECTIONS)],
  },
  {
    id: 'findings',
    scope: 'project',
    label: 'Findings & Agents',
    icon: FileSearch,
    entry: '/findings',
    items: [
      { label: 'Findings Explorer', to: '/findings' },
      { label: 'Critical Findings', to: '/findings/critical' },
      { label: 'Complete Issue Register', to: '/findings/register' },
      { label: 'Unverified Hypotheses', to: '/findings/hypotheses' },
      { label: 'Evidence Library', to: '/evidence' },
      { label: 'Evidence Graph', to: '/evidence/graph' },
      { label: 'AI Agents Workforce', to: '/agents' },
      { label: 'Pipeline Canvas', to: '/agents/pipeline-canvas' },
      { label: 'Agent Failures', to: '/agents/failures' },
      { label: 'Integrity & Verification', to: '/evidence/integrity' },
    ],
  },
  {
    id: 'reports',
    scope: 'project',
    label: 'Reports & 5 PDFs',
    icon: BookOpen,
    entry: '/reports',
    items: [
      { label: '5 Main PDFs & Library', to: '/reports' },
      { label: 'BI Explorer & Analyst', to: '/bi' },
      { label: 'Phase PDF Catalog', to: '/reports/catalog' },
      { label: 'Deliverable Manifest', to: '/reports/generate' },
    ],
  },
  {
    id: 'action',
    scope: 'project',
    label: 'Action & Monitoring',
    icon: Wrench,
    entry: '/remediation',
    items: [
      { label: 'Remediation & Patches', to: '/remediation' },
      { label: '7/30/90-Day Roadmap', to: '/remediation/roadmap' },
      { label: 'Competitors', to: '/competitors' },
      { label: 'Monitoring & Schedules', to: '/intelligence' },
      { label: 'Audit Copilot', to: '/copilot' },
    ],
  },
  {
    id: 'workspace',
    scope: 'workspace',
    label: 'Workspace',
    icon: FolderKanban,
    entry: '/projects',
    items: [
      { label: 'All Projects', to: '/projects' },
      { label: 'Portfolio', to: '/dashboard/portfolio' },
    ],
  },
  {
    id: 'integrations',
    scope: 'workspace',
    label: 'Integrations & Tools',
    icon: Plug,
    entry: '/integrations',
    items: [
      { label: 'Enterprise Integrations Center', to: '/integrations/center' },
      { label: 'Connectors & Providers', to: '/integrations' },
      { label: 'Connected', to: '/integrations/connected' },
      { label: 'Usage & Credits', to: '/integrations/usage' },
      { label: 'AI Cost, Executions & Evidence', to: '/platform' },
      { label: 'Diagnostic Tools', to: '/tools' },
      { label: 'Workspace capabilities', to: '/workspace/explore' },
      { label: 'Scoring Rubric', to: '/rubric' },
    ],
  },
  {
    id: 'settings',
    scope: 'workspace',
    label: 'Organisation & Billing',
    icon: Building2,
    entry: '/organisation',
    items: [
      { label: 'Organisation', to: '/organisation' },
      { label: 'White-Label', to: '/organisation/white-label' },
      { label: 'Client portfolio', to: '/organisation/clients' },
      { label: 'Agency pitch workspaces', to: '/agency/pitches' },
      { label: 'Billing & Credits', to: '/billing' },
      { label: 'Sign-in Methods', to: '/account/security' },
      { label: 'System Admin', to: '/admin' },
      { label: 'Platform Integrations', to: '/admin/integrations' },
    ],
  },
];
