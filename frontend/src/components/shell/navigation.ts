import {
  BookOpen,
  Building2,
  ClipboardCheck,
  FileSearch,
  Layers,
  LayoutDashboard,
  Plug,
  Wrench,
  type LucideIcon,
} from 'lucide-react';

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
  staffOnly?: boolean;
  items: NavItem[];
}

export const NAV_GROUPS: NavGroup[] = [
  {
    id: 'overview',
    label: 'Command Center',
    icon: LayoutDashboard,
    entry: '/dashboard',
    items: [
      { label: 'Overview', to: '/dashboard' },
      { label: 'Portfolio', to: '/dashboard/portfolio' },
      { label: 'Health Lanes', to: '/dashboard/health' },
      { label: 'Priorities', to: '/dashboard/priorities' },
      { label: 'Score Trends', to: '/dashboard/score-trends' },
      { label: 'Outcomes', to: '/dashboard/outcomes' },
      { label: 'Activity', to: '/dashboard/activity' },
    ],
  },
  {
    id: 'audits',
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
    id: 'pillars',
    label: 'Intelligence Pillars',
    icon: Layers,
    entry: '/seo',
    items: [
      { label: 'SEO Intelligence', to: '/seo' },
      { label: 'GEO AI Visibility', to: '/geo' },
      { label: 'AEO Answerability', to: '/aeo' },
      { label: 'CRO & Conversion', to: '/cro' },
      { label: 'Copywriting', to: '/copywriting' },
    ],
  },
  {
    id: 'findings',
    label: 'Findings & Agents',
    icon: FileSearch,
    entry: '/findings',
    items: [
      { label: 'Findings Explorer', to: '/findings' },
      { label: 'Critical Findings', to: '/findings/critical' },
      { label: 'Evidence Library', to: '/evidence' },
      { label: 'Evidence Graph', to: '/evidence/graph' },
      { label: 'AI Agents Workforce', to: '/agents' },
      { label: 'Agent Failures', to: '/agents/failures' },
      { label: 'Integrity & Verification', to: '/evidence/integrity' },
    ],
  },
  {
    id: 'reports',
    label: 'Reports & 5 PDFs',
    icon: BookOpen,
    entry: '/reports',
    items: [
      { label: '5 Main PDFs & Library', to: '/reports' },
      { label: 'Phase PDF Catalog', to: '/reports/catalog' },
      { label: 'Deliverable Manifest', to: '/reports/generate' },
    ],
  },
  {
    id: 'action',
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
    id: 'integrations',
    label: 'Integrations & Tools',
    icon: Plug,
    entry: '/integrations',
    items: [
      { label: 'Connectors & Providers', to: '/integrations' },
      { label: 'Diagnostic Tools', to: '/tools' },
      { label: 'Scoring Rubric', to: '/rubric' },
    ],
  },
  {
    id: 'settings',
    label: 'Organisation & Billing',
    icon: Building2,
    entry: '/organisation',
    items: [
      { label: 'Organisation', to: '/organisation' },
      { label: 'White-Label', to: '/organisation/white-label' },
      { label: 'Billing & Credits', to: '/billing' },
      { label: 'System Admin', to: '/admin' },
    ],
  },
];
