import React from 'react';
import { TabId, ExecutiveReport } from '../../types';
import { synthesizePillars } from '../../lib/pillarSynthesis';
import { buildDisplayedScore } from '../../lib/displayedAuditScore';
import { cn, ScorePill } from '../ui';
import { tabMatches } from '../../routes/navigation';
import {
  LayoutDashboard,
  Search,
  Sparkles,
  Bot,
  Zap,
  Swords,
  Landmark,
  FileSpreadsheet,
  FileCheck2,
  FileCode2,
  CalendarClock,
  ShieldCheck,
  FileText,
  PlusCircle,
  Coins,
  Compass,
  Wrench,
  Database,
  Plug,
  MessageSquareCode,
} from 'lucide-react';

interface PillarNavBarProps {
  tab: TabId;
  onSelectTab: (tab: TabId) => void;
  report?: ExecutiveReport;
  findingsCount?: number;
  pagesCount?: number;
  onNewAudit?: () => void;
  onOpenConnectors?: () => void;
  embedded?: boolean;
  collapsed?: boolean;
}

interface NavItem {
  id: TabId | '__connectors';
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  score?: number | null;
  badge?: string | number;
  onClick?: () => void;
}

export function PillarNavBar({
  tab,
  onSelectTab,
  report,
  findingsCount = 0,
  pagesCount = 0,
  onNewAudit,
  onOpenConnectors,
  embedded = false,
  collapsed = false,
}: PillarNavBarProps) {
  const rollup = synthesizePillars(report);
  const displayedOverall = report ? buildDisplayedScore(report).composite : null;
  const patchesCount = (report?.code_patches?.length || 0) + (report?.remediation_patches?.length || 0);
  const totalPages = pagesCount || report?.crawl_manifest?.pages?.length || undefined;
  const totalFindings = findingsCount || report?.findings?.length || undefined;

  // 1. WORKSPACE
  const workspaceItems: NavItem[] = [
    {
      id: 'overview',
      label: 'Overview',
      icon: LayoutDashboard,
      score: displayedOverall != null ? Math.round(displayedOverall) : undefined,
    },
    {
      id: 'discover',
      label: 'Discover',
      icon: Compass,
    },
    {
      id: 'execute',
      label: 'Execution',
      icon: Wrench,
      badge: patchesCount || undefined,
    },
    {
      id: 'report',
      label: 'Reports',
      icon: FileText,
    },
  ];

  // 2. INTELLIGENCE
  const intelligenceItems: NavItem[] = [
    {
      id: 'seo',
      label: 'Search Intelligence',
      icon: Search,
      score: report ? rollup.seo.score : undefined,
      badge: rollup.seo.findingsCount || undefined,
    },
    {
      id: 'geo',
      label: 'AI Search & Citations',
      icon: Sparkles,
      score: report ? rollup.geo.score : undefined,
      badge: rollup.geo.findingsCount || undefined,
    },
    {
      id: 'aeo',
      label: 'Answer & Entity',
      icon: Bot,
      score: report ? rollup.aeo.score : undefined,
      badge: rollup.aeo.findingsCount || undefined,
    },
    {
      id: 'cro',
      label: 'Conversion Intelligence',
      icon: Zap,
      score: report ? rollup.cro.score : undefined,
      badge: rollup.cro.findingsCount || undefined,
    },
    {
      id: 'competitors',
      label: 'Competitor Intelligence',
      icon: Swords,
      score: report ? rollup.competitors.score : undefined,
      badge: rollup.competitors.findingsCount || undefined,
    },
    {
      id: 'external_authority',
      label: 'Local & Authority',
      icon: Landmark,
    },
  ];

  // 3. DIAGNOSTICS & OPERATIONS
  const operationsItems: NavItem[] = [
    {
      id: 'data_room',
      label: 'Technical Diagnostics',
      icon: Database,
      badge: totalPages,
    },
    {
      id: 'pages',
      label: 'Page Inspector',
      icon: FileSpreadsheet,
      badge: totalPages,
    },
    {
      id: 'findings',
      label: 'Findings & Remediation',
      icon: FileCheck2,
      badge: totalFindings,
    },
    {
      id: 'patches',
      label: 'Dev Patch Pack',
      icon: FileCode2,
      badge: patchesCount || undefined,
    },
    {
      id: 'roadmap',
      label: 'Action Roadmap',
      icon: CalendarClock,
    },
    {
      id: 'verification',
      label: 'History & Regression',
      icon: ShieldCheck,
    },
  ];

  // 4. SYSTEM
  const systemItems: NavItem[] = [
    ...(onOpenConnectors
      ? [
          {
            id: '__connectors' as const,
            label: 'Settings & Integrations',
            icon: Plug,
            onClick: onOpenConnectors,
          },
        ]
      : []),
    {
      id: 'copilot',
      label: 'Audit Copilot',
      icon: MessageSquareCode,
    },
    {
      id: 'costing',
      label: 'Cost Ledger',
      icon: Coins,
      badge: report?.telemetry?.estimated_cost_usd
        ? `$${report.telemetry.estimated_cost_usd.toFixed(2)}`
        : undefined,
    },
  ];

  const isTabActive = (id: NavItem['id']) => {
    if (id === '__connectors') return false;
    if (id === 'execute' && (tab === 'decide' || tab === 'prove')) return true;
    return tabMatches(tab, id);
  };

  const renderItem = (item: NavItem) => {
    const Icon = item.icon;
    const active = isTabActive(item.id);
    return (
      <button
        key={item.id}
        type="button"
        onClick={() => {
          if (item.onClick) item.onClick();
          else if (item.id !== '__connectors') onSelectTab(item.id);
        }}
        aria-current={active ? 'page' : undefined}
        title={item.label}
        className={cn('workspace-link', active && 'is-active')}
      >
        <div className="flex items-center gap-2.5 min-w-0">
          <Icon className={cn('w-4 h-4 shrink-0', active ? 'text-pine' : 'text-ink-400')} />
          {!collapsed && <span className="truncate">{item.label}</span>}
        </div>
        {!collapsed && (
          <div className="flex items-center gap-1.5 shrink-0">
            {item.badge != null && (
              <span className="text-[11px] font-mono px-1.5 py-0.5 rounded bg-paper-200 text-ink-600 tabular-nums">
                {item.badge}
              </span>
            )}
            {item.score != null && <ScorePill score={item.score} />}
          </div>
        )}
      </button>
    );
  };

  const groupLabel = (label: string) =>
    !collapsed ? (
      <p className="text-[11px] font-semibold uppercase tracking-[0.06em] text-ink-400 px-2.5 pb-1 pt-0.5">
        {label}
      </p>
    ) : (
      <div className="mx-2 my-1.5 border-t border-line/70" aria-hidden />
    );

  const nav = (
    <nav className={cn('flex flex-col gap-4', !embedded && 'px-2.5 py-4')} aria-label="Audit sections">
      <div className="space-y-0.5">
        {!collapsed && (
          <p className="text-[11px] font-semibold uppercase tracking-[0.06em] text-ink-400 px-2.5 pb-1">
            Workspace
          </p>
        )}
        {workspaceItems.map(renderItem)}
      </div>

      <div className="space-y-0.5">
        {groupLabel('Intelligence')}
        {intelligenceItems.map(renderItem)}
      </div>

      <div className="space-y-0.5">
        {groupLabel('Diagnostics & Operations')}
        {operationsItems.map(renderItem)}
      </div>

      <div className="space-y-0.5">
        {groupLabel('System')}
        {systemItems.map(renderItem)}
      </div>

      {onNewAudit && (
        <div className="pt-3 border-t border-line">
          <button
            type="button"
            onClick={onNewAudit}
            className="workspace-link font-medium text-ink-700"
            title="Start new audit"
          >
            <span className="flex items-center gap-2.5 min-w-0">
              <PlusCircle className="w-4 h-4 text-pine shrink-0" />
              {!collapsed && <span className="truncate">New audit</span>}
            </span>
          </button>
        </div>
      )}
    </nav>
  );

  if (embedded) return nav;

  return (
    <aside className="no-print lg:w-60 shrink-0 border-b lg:border-b-0 lg:border-r border-line bg-paper-50">
      {nav}
    </aside>
  );
}
