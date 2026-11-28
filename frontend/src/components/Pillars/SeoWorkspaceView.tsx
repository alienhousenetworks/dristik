import React, { useEffect, useState } from 'react';
import { ExecutiveReport, Finding } from '../../types';
import { SearchConsoleAttributionView } from '../SearchConsoleAttributionView';
import { MetricGroup, StatusIndicator } from '../ui';
import { AiNarrativePanel } from '../ui/AiNarrativePanel';
import { SectionExportButtons } from '../ui/SectionExportButtons';
import { SeoExecutiveOverview } from './seo/SeoExecutiveOverview';
import { SeoExecutiveDashboard } from './seo/SeoExecutiveDashboard';
import { CrawlExplorerView } from './seo/CrawlExplorerView';
import { InternalLinkGraphView } from './seo/InternalLinkGraphView';
import { SeoIntegrationsView } from './seo/SeoIntegrationsView';
import { SeoFindingsWorkspace } from './seo/SeoFindingsWorkspace';
import { SeoRemediationCenter } from './seo/SeoRemediationCenter';
import { SeoIntelligenceWorkspace } from './seo/SeoIntelligenceWorkspace';
import { SeoCrawlArchitecture } from './seo/SeoCrawlArchitecture';
import { SeoOnPageExperience } from './seo/SeoOnPageExperience';
import { SeoMarketIntelligence } from './seo/SeoMarketIntelligence';
import { AuditIndex } from '../../report/auditIndex/AuditIndex';
import { EnterpriseSeoAssessment, EnterpriseSeoAudit } from './seo/EnterpriseSeoAudit';
import { DeltaAnalyticsDashboard } from '../DeltaAnalyticsDashboard';
import {
  seoApi,
  SeoAuditHistory,
  SeoConnectorStatus,
  SeoRemediationTask,
  SeoScorecardReport,
} from '../../services/seoApi';
import { cn } from '../../lib/cn';

interface SeoWorkspaceViewProps {
  report: ExecutiveReport;
  analysisId?: string;
  onSelectFinding?: (f: Finding) => void;
  onOpenConnectors?: (tabId?: string) => void;
}

export type EnterpriseSeoTab =
  | 'overview'
  | 'discovery'
  | 'linkgraph'
  | 'architecture'
  | 'onpage'
  | 'intelligence'
  | 'market'
  | 'gsc'
  | 'integrations'
  | 'issues'
  | 'remediation'
  | 'index'
  | 'enterprise'
  | 'history';

const SEO_CATEGORIES = new Set([
  'TECHNICAL_SEO',
  'ON_PAGE_SEO',
  'CONTENT',
  'STRUCTURED_DATA',
  'PERFORMANCE',
  'AUTHORITY',
  'LOCAL_SEO',
  'INTERNATIONAL_SEO',
  'ECOMMERCE_SEO',
]);

export function SeoWorkspaceView({
  report,
  analysisId,
  onSelectFinding,
  onOpenConnectors,
}: SeoWorkspaceViewProps) {
  const [activeTab, setActiveTab] = useState<EnterpriseSeoTab>('overview');
  const [overviewMode, setOverviewMode] = useState<'dashboard' | 'briefing'>('dashboard');
  const [selectedProfile, setSelectedProfile] = useState<string>('complete_book');
  const [scorecard, setScorecard] = useState<SeoScorecardReport | null>(null);
  const [assessment, setAssessment] = useState<EnterpriseSeoAssessment | null>(null);
  const [tasks, setTasks] = useState<SeoRemediationTask[]>([]);
  const [connectors, setConnectors] = useState<SeoConnectorStatus[]>([]);
  const [history, setHistory] = useState<SeoAuditHistory | null>(null);
  const [backendGraph, setBackendGraph] = useState<Record<string, any> | null>(null);

  const effectiveAuditId = analysisId || report.analysis_id || report.report_id || '';

  const refreshBackendData = () => {
    if (!effectiveAuditId) return;
    seoApi.getOverview(effectiveAuditId).then((ov) => {
      if (ov?.scorecard) setScorecard(ov.scorecard);
      if (ov?.coverage) setAssessment((prev) => ({ ...(prev || ({} as any)), coverage: ov.coverage }));
    }).catch(() => {});
    seoApi.getTasks(effectiveAuditId).then((res) => {
      if (Array.isArray(res?.tasks)) setTasks(res.tasks);
    }).catch(() => {});
    seoApi.listConnectors().then((res) => {
      if (Array.isArray(res)) setConnectors(res);
    }).catch(() => {});
    seoApi.getHistory(effectiveAuditId).then((res) => {
      if (res) setHistory(res);
    }).catch(() => {});
    seoApi.getLinkGraph(effectiveAuditId).then((res) => {
      if (res && Array.isArray(res.nodes)) setBackendGraph(res);
    }).catch(() => {});
    seoApi.getAgents(effectiveAuditId).then((res) => {
      if (res && (Array.isArray(res.agent_results) || Array.isArray(res.agents))) {
        setAssessment((prev) => ({
          ...(prev || ({} as any)),
          agent_results: res.agent_results || res.agents,
        }));
      }
    }).catch(() => {});
  };

  useEffect(() => {
    refreshBackendData();
  }, [effectiveAuditId]);

  const seoFindings = (report.findings || []).filter(
    (f) => SEO_CATEGORIES.has(String(f.category || '').toUpperCase())
  );
  const priorityFindingsCount = seoFindings.filter(
    (f) => f.severity === 'CRITICAL' || f.severity === 'HIGH'
  ).length;

  const rawScore =
    scorecard?.overall_health_score ??
    report.scores?.category_scores?.['TECHNICAL_SEO']?.score ??
    report.honest_scores?.google_score;
  const seoScore = rawScore != null && Number.isFinite(rawScore) ? Math.round(rawScore) : null;

  const handleTabChange = (rawId: string) => {
    switch (rawId) {
      case 'crawl':
        setActiveTab('discovery');
        break;
      case 'security':
        setActiveTab('architecture');
        break;
      case 'assets':
      case 'links':
        setActiveTab('onpage');
        break;
      case 'local':
      case 'international':
      case 'competitors':
        setActiveTab('market');
        break;
      case 'findings':
      case 'appendix':
        setActiveTab('issues');
        break;
      case 'overview':
      case 'discovery':
      case 'linkgraph':
      case 'architecture':
      case 'onpage':
      case 'intelligence':
      case 'market':
      case 'gsc':
      case 'integrations':
      case 'issues':
      case 'remediation':
      case 'index':
      case 'enterprise':
      case 'history':
        setActiveTab(rawId as EnterpriseSeoTab);
        break;
      default:
        setActiveTab('overview');
    }
  };

  const analysisTabs: Array<{ id: EnterpriseSeoTab; label: string }> = [
    { id: 'overview', label: 'Overview' },
    { id: 'discovery', label: 'Crawl Explorer' },
    { id: 'architecture', label: 'Site Architecture' },
    { id: 'linkgraph', label: 'Internal Link Graph' },
    { id: 'onpage', label: 'On-Page & SERP' },
    { id: 'intelligence', label: 'Keywords & Content' },
    { id: 'market', label: 'Local & Global' },
    { id: 'gsc', label: 'Search Console' },
    { id: 'integrations', label: 'Integrations & Data' },
  ];

  const opsTabs: Array<{ id: EnterpriseSeoTab; label: string }> = [
    { id: 'issues', label: `Findings (${seoFindings.length})` },
    { id: 'remediation', label: `Remediation (${tasks.length})` },
    { id: 'index', label: 'Audit Index' },
    { id: 'enterprise', label: 'Enterprise Assessment' },
    { id: 'history', label: 'History & Regressions' },
  ];

  return (
    <div data-pillar-shell className="space-y-6">
      {/* Unified SEO Intelligence Header */}
      <section className="rounded-lg border border-line bg-paper-50 overflow-hidden">
        <div className="p-5 flex flex-col xl:flex-row xl:items-center xl:justify-between gap-4 border-b border-line">
          <div className="space-y-1.5 min-w-0">
            <div className="flex flex-wrap items-center gap-2.5">
              <span className="text-xs font-medium text-pine">Intelligence / Search Performance</span>
              <span className="text-xs font-mono text-ink-400">{report.domain}</span>
              <StatusIndicator tone="completed" label="Analysis complete" />
            </div>
            <h1 className="text-2xl font-semibold text-ink tracking-tight">SEO Intelligence</h1>
            <p className="text-[13px] text-ink-500 max-w-3xl leading-relaxed">
              Unified search diagnostics: crawl inventory, site architecture, on-page &amp; SERP analysis, keyword intelligence, verified findings, and live re-crawl remediation.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2 shrink-0">
            <SectionExportButtons analysisId={effectiveAuditId} sectionKey="seo" sectionLabel="SEO" />
            {effectiveAuditId && (
              <>
                <select
                  aria-label="SEO Report Publication Profile"
                  value={selectedProfile}
                  onChange={(e) => setSelectedProfile(e.target.value)}
                  className="px-2.5 py-1.5 text-xs rounded-md border border-line bg-paper-100 text-ink"
                >
                  <option value="complete_book">Complete SEO Audit Book</option>
                  <option value="executive">Executive SEO Brief</option>
                  <option value="technical">Technical SEO Report</option>
                  <option value="content">Content SEO Report</option>
                  <option value="remediation">Remediation Plan</option>
                  <option value="verification">Verification Report</option>
                  <option value="evidence">Evidence Appendix</option>
                </select>
                <a
                  href={`/api/v1/reports/${effectiveAuditId}/seo-report?profile=${encodeURIComponent(selectedProfile)}&format=pdf&download=true`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="btn-secondary text-xs py-1.5 px-3"
                  title="Download the canonical QA-gated SEO Audit Book PDF"
                >
                  SEO Book PDF
                </a>
                <a
                  href={`/api/v1/reports/${effectiveAuditId}/seo-report?profile=${encodeURIComponent(selectedProfile)}&format=print`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="btn-ghost text-xs py-1.5 px-2.5 border border-line"
                  title="Open the print-ready SEO Audit Book HTML"
                >
                  Print view
                </a>
              </>
            )}
          </div>
        </div>

        <MetricGroup
          className="border-0 rounded-none"
          columns={4}
          items={[
            {
              label: 'SEO health',
              value: seoScore != null ? seoScore : '—',
              unit: seoScore != null ? '/ 100' : 'Unmeasured',
              tone: seoScore == null ? 'default' : seoScore >= 75 ? 'good' : seoScore >= 50 ? 'warn' : 'bad',
            },
            {
              label: 'Flagged issues',
              value: seoFindings.length,
              tone: seoFindings.length > 0 ? 'warn' : 'good',
            },
            {
              label: 'Priority findings',
              value: priorityFindingsCount,
              tone: priorityFindingsCount > 0 ? 'bad' : 'good',
              hint: 'Critical & High severity',
            },
            {
              label: 'Remediation tasks',
              value: tasks.length,
              hint: `${connectors.filter((c) => c.status === 'CONNECTED').length} integrations live`,
            },
          ]}
        />
      </section>

      {/* Consistent Grouped Workspace Navigation */}
      <div className="space-y-2 border-b border-line pb-2">
        <div className="flex flex-wrap items-center gap-x-1 gap-y-1" role="tablist" aria-label="SEO Workspace">
          {analysisTabs.map((item) => {
            const active = activeTab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => handleTabChange(item.id)}
                className={cn(
                  'px-3 py-1.5 rounded-md text-xs font-medium transition-colors whitespace-nowrap',
                  active
                    ? 'bg-paper-200 text-ink font-semibold'
                    : 'text-ink-500 hover:text-ink hover:bg-paper-100',
                )}
              >
                {item.label}
              </button>
            );
          })}
          <span className="h-4 w-px bg-line mx-1.5 hidden sm:inline-block" aria-hidden />
          {opsTabs.map((item) => {
            const active = activeTab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => handleTabChange(item.id)}
                className={cn(
                  'px-3 py-1.5 rounded-md text-xs font-medium transition-colors whitespace-nowrap',
                  active
                    ? 'bg-pine/15 text-pine font-semibold border border-pine/30'
                    : 'text-ink-500 hover:text-ink hover:bg-paper-100 border border-transparent',
                )}
              >
                {item.label}
              </button>
            );
          })}
        </div>
      </div>

      {/* Active Functional Workspace */}
      {activeTab === 'overview' && (
        <div className="space-y-6">
          <AiNarrativePanel
            report={report}
            bundleKey="seo_pdf"
            title="SEO Enterprise AI Narrative & Finding Verification"
          />
          <div className="flex items-center justify-between border-b border-line pb-3">
            <span className="text-xs font-medium text-ink-500">Overview presentation mode</span>
            <div className="inline-flex items-center border border-line rounded-md p-0.5 bg-paper-100">
              <button
                type="button"
                onClick={() => setOverviewMode('dashboard')}
                className={`px-3 py-1 text-xs font-medium rounded ${overviewMode === 'dashboard' ? 'bg-paper-50 text-ink font-semibold' : 'text-ink-500 hover:text-ink'}`}
              >
                Operations Dashboard
              </button>
              <button
                type="button"
                onClick={() => setOverviewMode('briefing')}
                className={`px-3 py-1 text-xs font-medium rounded ${overviewMode === 'briefing' ? 'bg-paper-50 text-ink font-semibold' : 'text-ink-500 hover:text-ink'}`}
              >
                Executive Briefing
              </button>
            </div>
          </div>

          {overviewMode === 'dashboard' ? (
            <SeoExecutiveDashboard
              report={report}
              assessment={assessment}
              scorecard={scorecard}
              connectors={connectors}
              history={history}
              seoFindings={seoFindings}
              onNavigateTab={handleTabChange}
              onSelectFinding={onSelectFinding}
            />
          ) : (
            <SeoExecutiveOverview
              report={report}
              seoFindings={seoFindings}
              onNavigateTab={handleTabChange}
              onSelectFinding={onSelectFinding}
            />
          )}
        </div>
      )}

      {activeTab === 'discovery' && <CrawlExplorerView report={report} onSelectFinding={onSelectFinding} />}
      {activeTab === 'linkgraph' && (
        <InternalLinkGraphView report={report} backendGraph={backendGraph} onSelectFinding={onSelectFinding} />
      )}
      {activeTab === 'architecture' && <SeoCrawlArchitecture report={report} />}
      {activeTab === 'onpage' && <SeoOnPageExperience report={report} />}
      {activeTab === 'intelligence' && (
        <SeoIntelligenceWorkspace
          report={report}
          scorecard={scorecard}
          onOpenConnectors={() => setActiveTab('integrations')}
          onNavigateTab={handleTabChange}
        />
      )}
      {activeTab === 'market' && <SeoMarketIntelligence report={report} />}
      {activeTab === 'gsc' && (
        <SearchConsoleAttributionView
          domain={report.domain}
          analysisId={effectiveAuditId}
          report={report}
          onOpenConnectors={() => onOpenConnectors?.('google_search_console')}
        />
      )}
      {activeTab === 'integrations' && <SeoIntegrationsView onConnectorsUpdated={setConnectors} />}
      {activeTab === 'issues' && (
        <SeoFindingsWorkspace
          report={report}
          auditId={effectiveAuditId}
          seoFindings={seoFindings}
          tasks={tasks}
          onSelectFinding={onSelectFinding}
          onTasksChanged={refreshBackendData}
        />
      )}
      {activeTab === 'remediation' && (
        <SeoRemediationCenter auditId={effectiveAuditId} tasks={tasks} onTasksUpdated={refreshBackendData} />
      )}
      {activeTab === 'index' && <AuditIndex report={report} />}
      {activeTab === 'enterprise' && <EnterpriseSeoAudit analysisId={effectiveAuditId} report={report} />}
      {activeTab === 'history' && <DeltaAnalyticsDashboard />}
    </div>
  );
}
