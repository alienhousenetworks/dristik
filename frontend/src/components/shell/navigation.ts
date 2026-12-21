import {
  Bot,
  BookOpen,
  Building2,
  ClipboardCheck,
  FileSearch,
  FolderKanban,
  Globe,
  LayoutDashboard,
  Plug,
  Search,
  Settings2,
  TrendingUp,
  type LucideIcon,
} from 'lucide-react';
import type { AppMode } from './modes';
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
  /** The mode whose menu shows this group; project groups without one are in every mode. */
  mode?: AppMode;
  staffOnly?: boolean;
  items: NavItem[];
}

const sectionItems = (sections: { label: string; path: string }[]): NavItem[] =>
  sections.map((s) => ({ label: s.label, to: s.path }));

export const NAV_GROUPS: NavGroup[] = [
  {
    id: 'overview',
    label: 'Overview',
    icon: LayoutDashboard,
    entry: '/dashboard',
    scope: 'project',
    mode: 'analysis',
    items: [
      { label: 'Command Center', to: '/dashboard' },
      { label: 'Priorities', to: '/dashboard/priorities' },
      { label: 'Alerts & Monitoring', to: '/dashboard/alerts' },
      { label: 'Activity', to: '/dashboard/activity' },
    ],
  },
  {
    id: 'audits',
    scope: 'project',
    mode: 'audit',
    label: 'Audits',
    icon: ClipboardCheck,
    entry: '/audits',
    items: [
      { label: 'All Audits', to: '/audits' },
      { label: 'New Audit Wizard', to: '/audits/new' },
      { label: 'Quick Scan', to: '/audits/quick-scan' },
      { label: 'Running Audits', to: '/audits/running' },
      { label: 'Compare Runs', to: '/audits/compare' },
      { label: 'Scheduled Audits', to: '/audits/scheduled' },
      { label: 'Presets', to: '/audits/templates' },
    ],
  },
  {
    id: 'agents',
    scope: 'project',
    mode: 'audit',
    label: 'Audit Agents',
    icon: Bot,
    entry: '/agents',
    items: [
      { label: 'AI Agents Workforce', to: '/agents' },
      { label: 'Pipeline Canvas', to: '/agents/pipeline-canvas' },
      { label: 'Agent Failures', to: '/agents/failures' },
    ],
  },
  {
    id: 'seo',
    scope: 'project',
    mode: 'analysis',
    label: 'Search & SEO',
    icon: Search,
    entry: '/seo',
    items: [
      { label: 'Domain Overview', to: '/seo/domain-overview' },
      { label: 'Search Performance', to: '/seo/performance' },
      { label: 'Keyword Research', to: '/seo/keyword-research' },
      { label: 'Position Tracking', to: '/seo/position-tracking' },
      { label: 'Backlinks', to: '/seo/backlink-research' },
      { label: 'Local & Geo-Grid', to: '/local' },
      { label: 'Business Profile Changes', to: '/local/profile-changes' },
      ...sectionItems(SEO_SECTIONS),
    ],
  },
  {
    id: 'geo',
    scope: 'project',
    mode: 'analysis',
    label: 'AI Visibility (GEO & AEO)',
    icon: Globe,
    entry: '/geo',
    items: [
      { label: 'AI Visibility Monitoring', to: '/geo/ai-visibility' },
      { label: 'AI Overviews & AI Mode', to: '/geo/ai-overviews' },
      { label: 'Brand Knowledge Vault', to: '/geo/brand-vault' },
      { label: 'Conversations & Query Fanout', to: '/geo/conversations' },
      { label: 'Prompt Lab & Shopping', to: '/geo/prompt-lab' },
      { label: 'AI Shopping', to: '/geo/shopping' },
      { label: 'Agent Pages', to: '/geo/agent-pages' },
      { label: 'AI Crawler Telemetry', to: '/geo/ai-crawlers' },
      { label: 'Pages & Crawlers', to: '/geo/pages' },
      { label: 'AI Traffic & Revenue', to: '/geo/ai-traffic' },
      { label: 'AI PR Prospects', to: '/geo/pr-prospects' },
      { label: 'Citation & PR Outreach', to: '/geo/outreach' },
      { label: 'Media Monitoring', to: '/geo/media-monitoring' },
      ...sectionItems(GEO_SECTIONS),
      ...sectionItems(AEO_SECTIONS),
    ],
  },
  {
    id: 'cro',
    scope: 'project',
    mode: 'analysis',
    label: 'Conversion & Content',
    icon: TrendingUp,
    entry: '/cro',
    items: [
      { label: 'GEO Content Studio', to: '/content/geo-studio' },
      { label: 'Content Optimizer & Decay', to: '/content/studio' },
      { label: 'Topic Finder', to: '/content/topics' },
      { label: 'YouTube SEO', to: '/content/youtube' },
      ...sectionItems(CRO_SECTIONS),
      ...sectionItems(COPY_SECTIONS),
    ],
  },
  {
    id: 'findings',
    scope: 'project',
    mode: 'analysis',
    label: 'Investigate & Fix',
    icon: FileSearch,
    entry: '/findings',
    items: [
      { label: 'Findings Explorer', to: '/findings' },
      { label: 'Critical Findings', to: '/findings/critical' },
      { label: 'Unverified Hypotheses', to: '/findings/hypotheses' },
      { label: 'Evidence Library', to: '/evidence' },
      { label: 'Evidence Graph', to: '/evidence/graph' },
      { label: 'Competitors', to: '/competitors' },
      { label: 'Remediation & Patches', to: '/remediation' },
      { label: 'Monitoring & Schedules', to: '/intelligence' },
    ],
  },
  {
    id: 'reports',
    scope: 'project',
    mode: 'report',
    label: 'Reports & PDFs',
    icon: BookOpen,
    entry: '/reports',
    items: [
      { label: 'All PDFs & Summaries', to: '/reports' },
      { label: 'Phase PDF Catalog', to: '/reports/catalog' },
      { label: 'Deliverable Manifest', to: '/reports/generate' },
      { label: 'Custom Report Builder', to: '/reports/builder' },
      { label: 'BI Explorer & Analyst', to: '/bi' },
    ],
  },
  {
    id: 'report_scorecards',
    scope: 'project',
    mode: 'report',
    label: 'Scorecards & Progress',
    icon: TrendingUp,
    entry: '/dashboard/score-trends',
    items: [
      { label: 'Health Lanes', to: '/dashboard/health' },
      { label: 'Score Trends', to: '/dashboard/score-trends' },
      { label: 'Outcomes', to: '/dashboard/outcomes' },
      { label: '7/30/90-Day Roadmap', to: '/remediation/roadmap' },
    ],
  },
  {
    id: 'report_appendices',
    scope: 'project',
    mode: 'report',
    label: 'Verification & Appendices',
    icon: ClipboardCheck,
    entry: '/findings/register',
    items: [
      { label: 'Complete Issue Register', to: '/findings/register' },
      { label: 'Integrity & Verification', to: '/evidence/integrity' },
    ],
  },
  {
    id: 'project',
    scope: 'project',
    label: 'Project Setup',
    icon: Settings2,
    entry: '/settings',
    items: [
      { label: 'Project Settings', to: '/settings' },
      { label: 'More capabilities', to: '/explore' },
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
