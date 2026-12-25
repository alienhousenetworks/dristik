import { lazy, Suspense, useEffect, type ReactNode } from 'react';
import { createBrowserRouter, Navigate, useLocation, useNavigate, type RouteObject } from 'react-router-dom';
import { RouteErrorPage } from '@/components/states/RouteErrorPage';
import { AppShell } from '@/components/shell/AppShell';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { ApiError } from '@/api/client';
import { claimDevice } from '@/lib/session';
import { LoginPage } from '@/features/auth-public/LoginPage';
import { useAuth } from '@/features/auth-public/useAuth';
import { ROUTE_REGISTRY } from './registry';
import { isProjectScoped, PROJECT_HOME } from './projectScope';
import { HomeRedirect, LegacyProjectRedirect, ProjectScope, ProjectSettingsRedirect } from './ProjectRoutes';
import { useUiStore } from '@/stores/uiStore';

const SignupPage = lazy(() =>
  import('@/features/auth-public/SignupPage').then((m) => ({ default: m.SignupPage })),
);
const VerifyEmailPage = lazy(() =>
  import('@/features/auth-public/VerifyEmailPage').then((m) => ({ default: m.VerifyEmailPage })),
);
const AcceptInvitePage = lazy(() =>
  import('@/features/auth-public/AcceptInvitePage').then((m) => ({ default: m.AcceptInvitePage })),
);
const TermsOfServicePage = lazy(() =>
  import('@/features/auth-public/LegalPages').then((m) => ({ default: m.TermsOfServicePage })),
);
const PrivacyPolicyPage = lazy(() =>
  import('@/features/auth-public/LegalPages').then((m) => ({ default: m.PrivacyPolicyPage })),
);
const PublicGraderPage = lazy(() =>
  import('@/features/auth-public/PublicGraderPage').then((m) => ({ default: m.PublicGraderPage })),
);
const PublicLlmsGeneratorPage = lazy(() =>
  import('@/features/auth-public/PublicLlmsGeneratorPage').then((m) => ({ default: m.PublicLlmsGeneratorPage })),
);
const ClientApprovalPortalPage = lazy(() =>
  import('@/features/remediation/ClientApprovalPortalPage').then((m) => ({
    default: m.ClientApprovalPortalPage,
  })),
);
const RubricPage = lazy(() =>
  import('@/features/tools/RubricPage').then((m) => ({ default: m.RubricPage })),
);
const ToolsPage = lazy(() =>
  import('@/features/tools/ToolsPage').then((m) => ({ default: m.ToolsPage })),
);
const DomainOverviewPage = lazy(() => import('@/features/seo/DomainOverviewPage').then((m) => ({ default: m.DomainOverviewPage })));
const AiVisibilityPage = lazy(() => import('@/features/ai-visibility/AiVisibilityPage').then((m) => ({ default: m.AiVisibilityPage })));
const BrandVaultPage = lazy(() => import('@/features/brand-vault/BrandVaultPage').then((m) => ({ default: m.BrandVaultPage })));
const JourneysPage = lazy(() => import('@/features/journeys/JourneysPage').then((m) => ({ default: m.JourneysPage })));
const CrawlerTelemetryPage = lazy(() => import('@/features/crawler-telemetry/CrawlerTelemetryPage').then((m) => ({ default: m.CrawlerTelemetryPage })));
const AiFilesPage = lazy(() => import('@/features/ai-files/AiFilesPage').then((m) => ({ default: m.AiFilesPage })));
const ContentStudioPage = lazy(() => import('@/features/geo-studio/ContentStudioPage').then((m) => ({ default: m.ContentStudioPage })));
const AgencyPitchPage = lazy(() => import('@/features/agency-pitch/AgencyPitchPage').then((m) => ({ default: m.AgencyPitchPage })));
const BiPage = lazy(() => import('@/features/bi/BiPage').then((m) => ({ default: m.BiPage })));
const AskAiPage = lazy(() => import('@/features/ask-ai/AskAiPage').then((m) => ({ default: m.AskAiPage })));
const IntegrationsCenterPage = lazy(() => import('@/features/integrations-center/IntegrationsCenterPage').then((m) => ({ default: m.IntegrationsCenterPage })));
const PlatformPage = lazy(() => import('@/features/platform/PlatformPage').then((m) => ({ default: m.PlatformPage })));
const OAuthConsentPage = lazy(() => import('@/features/integrations-center/OAuthConsentPage').then((m) => ({ default: m.OAuthConsentPage })));
const PublicBiReportPage = lazy(() => import('@/features/bi/PublicBiReportPage').then((m) => ({ default: m.PublicBiReportPage })));
const PublicPitchReportPage = lazy(() => import('@/features/agency-pitch/PublicPitchReportPage').then((m) => ({ default: m.PublicPitchReportPage })));
const OutreachPage = lazy(() => import('@/features/geo-studio/OutreachPage').then((m) => ({ default: m.OutreachPage })));
const WorkflowsPage = lazy(() => import('@/features/workflows/WorkflowsPage').then((m) => ({ default: m.WorkflowsPage })));
const ReadinessPage = lazy(() => import('@/features/readiness/ReadinessPage').then((m) => ({ default: m.ReadinessPage })));
const AgentPagesPage = lazy(() => import('@/features/agent-pages/AgentPagesPage').then((m) => ({ default: m.AgentPagesPage })));
const ShoppingPage = lazy(() => import('@/features/shopping/ShoppingPage').then((m) => ({ default: m.ShoppingPage })));
const GeoPromptLabPage = lazy(() => import('@/features/geo/GeoPromptLabPage').then((m) => ({ default: m.GeoPromptLabPage })));
const ContentOptimizerPage = lazy(() => import('@/features/content/ContentOptimizerPage').then((m) => ({ default: m.ContentOptimizerPage })));
const LocalWorkspacePage = lazy(() => import('@/features/local/LocalWorkspacePage').then((m) => ({ default: m.LocalWorkspacePage })));
const ClientPortfolioPage = lazy(() => import('@/features/organisation/ClientPortfolioPage').then((m) => ({ default: m.ClientPortfolioPage })));
const CustomReportsPage = lazy(() => import('@/features/reports/CustomReportsPage').then((m) => ({ default: m.CustomReportsPage })));
const CroExperimentCreatePage = lazy(() => import('@/features/cro/CroExperimentPages').then((m) => ({ default: m.CroExperimentCreatePage })));
const CroExperimentDetailPage = lazy(() => import('@/features/cro/CroExperimentPages').then((m) => ({ default: m.CroExperimentDetailPage })));
const CroAuditDetailPage = lazy(() => import('@/features/cro/CroAuditDetailPage').then((m) => ({ default: m.CroAuditDetailPage })));
const ExplorePage = lazy(() => import('@/features/explore/ExplorePage').then((m) => ({ default: m.ExplorePage })));
const CapabilityDetailPage = lazy(() => import('@/features/explore/CapabilityDetailPage').then((m) => ({ default: m.CapabilityDetailPage })));
const KeywordResearchPage = lazy(() => import('@/features/keyword-research/KeywordResearchPage').then((m) => ({ default: m.KeywordResearchPage })));
const PositionTrackingPage = lazy(() => import('@/features/position-tracking/PositionTrackingPage').then((m) => ({ default: m.PositionTrackingPage })));
const BacklinkResearchPage = lazy(() => import('@/features/backlink-research/BacklinkResearchPage').then((m) => ({ default: m.BacklinkResearchPage })));
const AiSearchPage = lazy(() => import('@/features/ai-search/AiSearchPage').then((m) => ({ default: m.AiSearchPage })));
const TopicFinderPage = lazy(() => import('@/features/topic-finder/TopicFinderPage').then((m) => ({ default: m.TopicFinderPage })));
const YoutubePage = lazy(() => import('@/features/youtube/YoutubePage').then((m) => ({ default: m.YoutubePage })));
const GbpChangesPage = lazy(() => import('@/features/local/GbpChangesPage').then((m) => ({ default: m.GbpChangesPage })));
const MediaMonitoringPage = lazy(() => import('@/features/media/MediaMonitoringPage').then((m) => ({ default: m.MediaMonitoringPage })));
const PrProspectsPage = lazy(() => import('@/features/pr-prospects/PrProspectsPage').then((m) => ({ default: m.PrProspectsPage })));
const GeoPagesPage = lazy(() => import('@/features/geo-pages/GeoPagesPage').then((m) => ({ default: m.GeoPagesPage })));
const AiTrafficPage = lazy(() => import('@/features/ai-traffic/AiTrafficPage').then((m) => ({ default: m.AiTrafficPage })));
const SearchPerformancePage = lazy(() =>
  import('@/features/search-performance/SearchPerformancePage').then((m) => ({ default: m.SearchPerformancePage })),
);
const ProjectsListPage = lazy(() =>
  import('@/features/projects/ProjectsPage').then((m) => ({ default: m.ProjectsListPage })),
);
const ProjectSettingsPage = lazy(() =>
  import('@/features/projects/ProjectsPage').then((m) => ({ default: m.ProjectSettingsPage })),
);
const CommandCenterPage = lazy(() =>
  import('@/features/dashboard/CommandCenterPage').then((m) => ({ default: m.CommandCenterPage })),
);
const PortfolioPage = lazy(() =>
  import('@/features/dashboard/PortfolioPage').then((m) => ({ default: m.PortfolioPage })),
);
const HealthLanesPage = lazy(() =>
  import('@/features/dashboard/DashboardSubPages').then((m) => ({ default: m.HealthLanesPage })),
);
const WorkspaceActivityPage = lazy(() =>
  import('@/features/dashboard/DashboardSubPages').then((m) => ({
    default: m.WorkspaceActivityPage,
  })),
);
const PrioritiesMatrixPage = lazy(() =>
  import('@/features/dashboard/DashboardSubPages').then((m) => ({
    default: m.PrioritiesMatrixPage,
  })),
);
const ScoreTrendsPage = lazy(() =>
  import('@/features/dashboard/DashboardSubPages').then((m) => ({ default: m.ScoreTrendsPage })),
);
const AlertsCenterPage = lazy(() =>
  import('@/features/monitoring/ProjectAlertsPage').then((m) => ({ default: m.ProjectAlertsPage })),
);
const OutcomesPage = lazy(() =>
  import('@/features/dashboard/DashboardSubPages').then((m) => ({ default: m.OutcomesPage })),
);
const AuditsListPage = lazy(() =>
  import('@/features/audits/AuditsListPage').then((m) => ({ default: m.AuditsListPage })),
);
const NewAuditWizardPage = lazy(() =>
  import('@/features/audits/NewAuditWizardPage').then((m) => ({ default: m.NewAuditWizardPage })),
);
const QuickScanPage = lazy(() =>
  import('@/features/audits/QuickScanPage').then((m) => ({ default: m.QuickScanPage })),
);
const AuditPresetsPage = lazy(() =>
  import('@/features/audits/AuditPresetsPage').then((m) => ({ default: m.AuditPresetsPage })),
);
const AuditOverviewPage = lazy(() =>
  import('@/features/audits/AuditOverviewPage').then((m) => ({ default: m.AuditOverviewPage })),
);
const RootCauseExplorerPage = lazy(() =>
  import('@/features/root-causes/RootCauseExplorerPage').then((m) => ({
    default: m.RootCauseExplorerPage,
  })),
);
const AuditAssurancePage = lazy(() =>
  import('@/features/assurance/AuditAssurancePage').then((m) => ({
    default: m.AuditAssurancePage,
  })),
);
const AuditComparePage = lazy(() =>
  import('@/features/audits/AuditCompareAndAgentsPages').then((m) => ({
    default: m.AuditComparePage,
  })),
);
const AgentOrchestrationPage = lazy(() =>
  import('@/features/audits/AuditCompareAndAgentsPages').then((m) => ({
    default: m.AgentOrchestrationPage,
  })),
);
const AgentVerificationPage = lazy(() =>
  import('@/features/audits/AuditCompareAndAgentsPages').then((m) => ({
    default: m.AgentVerificationPage,
  })),
);
const PipelineCanvasPage = lazy(() =>
  import('@/features/pipeline-canvas/PipelineCanvasPage').then((m) => ({ default: m.PipelineCanvasPage })),
);
const LiveAuditStudioPage = lazy(() =>
  import('@/features/live-audit/LiveAuditStudioPage').then((m) => ({ default: m.LiveAuditStudioPage })),
);
const AgentsWorkforcePage = lazy(() =>
  import('@/features/agents/AgentsWorkforcePage').then((m) => ({ default: m.AgentsWorkforcePage })),
);
const FindingsExplorerPage = lazy(() =>
  import('@/features/findings-evidence/FindingsExplorerPage').then((m) => ({
    default: m.FindingsExplorerPage,
  })),
);
const FindingDetailPage = lazy(() =>
  import('@/features/findings-evidence/FindingDetailPage').then((m) => ({
    default: m.FindingDetailPage,
  })),
);
const EvidenceLibraryPage = lazy(() =>
  import('@/features/findings-evidence/EvidenceLibraryPage').then((m) => ({
    default: m.EvidenceLibraryPage,
  })),
);
const FindingsVerificationPage = lazy(() =>
  import('@/features/findings-evidence/FindingsEvidenceSubPages').then((m) => ({
    default: m.FindingsVerificationPage,
  })),
);
const HypothesesPage = lazy(() =>
  import('@/features/findings-evidence/FindingsEvidenceSubPages').then((m) => ({
    default: m.HypothesesPage,
  })),
);
const IssueRegisterPage = lazy(() =>
  import('@/features/findings-evidence/FindingsEvidenceSubPages').then((m) => ({
    default: m.IssueRegisterPage,
  })),
);
const EvidenceGraphPage = lazy(() =>
  import('@/features/findings-evidence/FindingsEvidenceSubPages').then((m) => ({
    default: m.EvidenceGraphPage,
  })),
);
const EvidenceContradictionsAndIntegrityPage = lazy(() =>
  import('@/features/findings-evidence/FindingsEvidenceSubPages').then((m) => ({
    default: m.EvidenceContradictionsAndIntegrityPage,
  })),
);
const AuditReportWorkspacePage = lazy(() =>
  import('@/features/report-workspace/AuditReportWorkspacePage').then((m) => ({
    default: m.AuditReportWorkspacePage,
  })),
);
const SeoWorkspacePage = lazy(() =>
  import('@/features/seo/SeoWorkspacePage').then((m) => ({ default: m.SeoWorkspacePage })),
);
const GeoWorkspacePage = lazy(() =>
  import('@/features/geo/GeoWorkspacePage').then((m) => ({ default: m.GeoWorkspacePage })),
);
const AeoWorkspacePage = lazy(() =>
  import('@/features/aeo/AeoWorkspacePage').then((m) => ({ default: m.AeoWorkspacePage })),
);
const CroWorkspacePage = lazy(() =>
  import('@/features/cro/CroWorkspacePage').then((m) => ({ default: m.CroWorkspacePage })),
);
const CopywritingWorkspacePage = lazy(() =>
  import('@/features/copywriting/CopywritingWorkspacePage').then((m) => ({ default: m.CopywritingWorkspacePage })),
);
const CompetitorsWorkspacePage = lazy(() =>
  import('@/features/competitors/CompetitorsWorkspacePage').then((m) => ({
    default: m.CompetitorsWorkspacePage,
  })),
);
const RemediationWorkspacePage = lazy(() =>
  import('@/features/remediation/RemediationWorkspacePage').then((m) => ({
    default: m.RemediationWorkspacePage,
  })),
);
const DeliverablesWorkspacePage = lazy(() =>
  import('@/features/deliverables/DeliverablesWorkspacePage').then((m) => ({
    default: m.DeliverablesWorkspacePage,
  })),
);
const IntelligenceWorkspacePage = lazy(() =>
  import('@/features/intelligence/IntelligenceWorkspacePage').then((m) => ({
    default: m.IntelligenceWorkspacePage,
  })),
);
const IntegrationsWorkspacePage = lazy(() =>
  import('@/features/integrations/IntegrationsWorkspacePage').then((m) => ({
    default: m.IntegrationsWorkspacePage,
  })),
);
const AuditCopilotPage = lazy(() =>
  import('@/features/copilot/AuditCopilotPage').then((m) => ({ default: m.AuditCopilotPage })),
);
const OrganisationWorkspacePage = lazy(() =>
  import('@/features/organisation/OrganisationWorkspacePage').then((m) => ({
    default: m.OrganisationWorkspacePage,
  })),
);
const BillingWorkspacePage = lazy(() =>
  import('@/features/billing/BillingWorkspacePage').then((m) => ({
    default: m.BillingWorkspacePage,
  })),
);
const AdminIntegrationsPage = lazy(() =>
  import('@/features/admin/AdminIntegrationsPage').then((m) => ({ default: m.AdminIntegrationsPage })),
);
const AccountSecurityPage = lazy(() =>
  import('@/features/account/AccountSecurityPage').then((m) => ({ default: m.AccountSecurityPage })),
);
const ForgotPasswordPage = lazy(() =>
  import('@/features/auth-public/ForgotPasswordPage').then((m) => ({ default: m.ForgotPasswordPage })),
);
const ResetPasswordPage = lazy(() =>
  import('@/features/auth-public/ResetPasswordPage').then((m) => ({ default: m.ResetPasswordPage })),
);
const AdminWorkspacePage = lazy(() =>
  import('@/features/admin/AdminWorkspacePage').then((m) => ({ default: m.AdminWorkspacePage })),
);

function withSuspense(node: ReactNode) {
  return <Suspense fallback={<LoadingSkeleton rows={6} />}>{node}</Suspense>;
}

function ProtectedShell() {
  const { user, isLoading, error, refetch, logout } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const setContext = useUiStore((s) => s.setContext);

  useEffect(() => {
    if (!user) return;
    claimDevice(user);
    const organizationName = user.org_name ?? user.organization_name;
    if (organizationName) setContext({ organizationName });
  }, [user, setContext]);

  if (isLoading) {
    return (
      <div className="mx-auto max-w-workspace p-8">
        <LoadingSkeleton rows={6} />
      </div>
    );
  }

  // The server could not be reached (a deploy, a dropped connection): the session may still be good.
  const refused = error instanceof ApiError && error.status < 500;
  if (!user && error && !refused) {
    return (
      <div className="mx-auto max-w-workspace p-8">
        <ErrorState error={error} onRetry={() => void refetch()} />
      </div>
    );
  }

  if (!user) {
    return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;
  }

  // The organisation requires two-factor and this member has not set it up: only the setup screen works.
  if (user.mfa_setup_required && location.pathname !== '/account/security') {
    return <Navigate to="/account/security" replace />;
  }

  return (
    <>
      <AppShell
        user={user}
        onLogout={() => {
          logout.mutate(undefined, { onSuccess: () => navigate('/login', { replace: true }) });
        }}
      />
      {logout.error ? (
        <div role="alert" className="fixed inset-x-0 top-0 z-50 bg-status-failed px-4 py-2 text-center text-[13px] font-medium text-white">
          You are still signed in: signing out failed. Check your connection and try again.
        </div>
      ) : null}
    </>
  );
}

function NotFoundPage() {
  const navigate = useNavigate();
  return (
    <div className="mx-auto max-w-lg py-16">
      <div className="rounded-card border border-line-subtle bg-surface p-6 text-center space-y-3">
        <div className="font-mono text-[12px] font-semibold uppercase text-ink-muted">404 Not Found</div>
        <h2 className="text-[18px] font-semibold text-ink-primary">Page not found</h2>
        <p className="text-[13px] text-ink-secondary">The requested route does not exist in Dristik Enterprise.</p>
        <button
          type="button"
          onClick={() => navigate('/')}
          className="rounded-control bg-accent px-4 py-2 text-[13px] font-medium text-white hover:bg-accent-hover"
        >
          Return home
        </button>
      </div>
    </div>
  );
}

const IMPLEMENTED_ROUTES: Record<string, ReactNode> = {
  '/dashboard': withSuspense(<CommandCenterPage />),
  '/projects': withSuspense(<ProjectsListPage />),
  '/seo/performance': withSuspense(<SearchPerformancePage />),
  '/seo/keyword-research': withSuspense(<KeywordResearchPage />),
  '/seo/position-tracking': withSuspense(<PositionTrackingPage />),
  '/seo/domain-overview': withSuspense(<DomainOverviewPage />),
  '/seo/backlink-research': withSuspense(<BacklinkResearchPage />),
  '/geo/ai-visibility': withSuspense(<AiVisibilityPage />),
  '/geo/brand-vault': withSuspense(<BrandVaultPage />),
  '/geo/conversations': withSuspense(<JourneysPage />),
  '/geo/shopping': withSuspense(<ShoppingPage />),
  '/geo/agent-pages': withSuspense(<AgentPagesPage />),
  '/geo/ai-files': withSuspense(<AiFilesPage />),
  '/geo/readiness': withSuspense(<ReadinessPage />),
  '/geo/ai-crawlers': withSuspense(<CrawlerTelemetryPage />),
  '/geo/prompt-lab': withSuspense(<GeoPromptLabPage />),
  '/geo/ai-traffic': withSuspense(<AiTrafficPage />),
  '/geo/pages': withSuspense(<GeoPagesPage />),
  '/geo/ai-overviews': withSuspense(<AiSearchPage />),
  '/geo/pr-prospects': withSuspense(<PrProspectsPage />),
  '/geo/outreach': withSuspense(<OutreachPage />),
  '/content/geo-studio': withSuspense(<ContentStudioPage />),
  '/agency/pitches': withSuspense(<AgencyPitchPage />),
  '/bi': withSuspense(<BiPage />),
  '/ask-ai': withSuspense(<AskAiPage />),
  '/integrations/center': withSuspense(<IntegrationsCenterPage />),
  '/platform': withSuspense(<PlatformPage />),
  '/geo/media-monitoring': withSuspense(<MediaMonitoringPage />),
  '/content/studio': withSuspense(<ContentOptimizerPage />),
  '/content/topics': withSuspense(<TopicFinderPage />),
  '/content/youtube': withSuspense(<YoutubePage />),
  '/local': withSuspense(<LocalWorkspacePage />),
  '/local/profile-changes': withSuspense(<GbpChangesPage />),
  '/reports/builder': withSuspense(<CustomReportsPage />),
  '/settings': withSuspense(<ProjectSettingsPage />),
  '/dashboard/portfolio': withSuspense(<PortfolioPage />),
  '/dashboard/health': withSuspense(<HealthLanesPage />),
  '/dashboard/activity': withSuspense(<WorkspaceActivityPage />),
  '/dashboard/priorities': withSuspense(<PrioritiesMatrixPage />),
  '/dashboard/score-trends': withSuspense(<ScoreTrendsPage />),
  '/dashboard/alerts': withSuspense(<AlertsCenterPage />),
  '/dashboard/outcomes': withSuspense(<OutcomesPage />),
  '/audits': withSuspense(<AuditsListPage />),
  '/audits/new': withSuspense(<NewAuditWizardPage />),
  '/audits/quick-scan': withSuspense(<QuickScanPage />),
  '/audits/running': withSuspense(<AuditsListPage />),
  '/audits/scheduled': withSuspense(<IntelligenceWorkspacePage initialTab="schedules" />),
  '/audits/history': withSuspense(<AuditsListPage />),
  '/audits/compare': withSuspense(<AuditComparePage />),
  '/audits/templates': withSuspense(<AuditPresetsPage />),
  '/audits/:id/overview': withSuspense(<AuditOverviewPage />),
  '/audits/:id/root-causes': withSuspense(<RootCauseExplorerPage />),
  '/audits/:id/assurance': withSuspense(<AuditAssurancePage />),
  '/execution/:id': withSuspense(<LiveAuditStudioPage />),
  '/execution/:id/canvas': withSuspense(<PipelineCanvasPage />),
  '/agents/pipeline-canvas': withSuspense(<PipelineCanvasPage />),
  '/agents': withSuspense(<AgentsWorkforcePage defaultFilter="all" />),
  '/agents/directory': withSuspense(<AgentsWorkforcePage defaultFilter="all" />),
  '/agents/orchestration': withSuspense(<AgentOrchestrationPage />),
  '/agents/failures': withSuspense(<AgentsWorkforcePage defaultFilter="failures" />),
  '/agents/verification': withSuspense(<AgentVerificationPage />),
  '/agents/providers': withSuspense(<IntegrationsWorkspacePage />),
  '/agents/workflows': withSuspense(<WorkflowsPage />),
  '/reports': withSuspense(<DeliverablesWorkspacePage mode="library" />),
  '/reports/catalog': withSuspense(<DeliverablesWorkspacePage mode="catalog" />),
  '/reports/generate': withSuspense(<DeliverablesWorkspacePage mode="generate" />),
  '/reports/:id': withSuspense(<AuditReportWorkspacePage />),
  '/findings': withSuspense(<FindingsExplorerPage defaultSeverity="all" />),
  '/findings/critical': withSuspense(<FindingsExplorerPage defaultSeverity="CRITICAL" />),
  '/findings/verification': withSuspense(<FindingsVerificationPage />),
  '/findings/hypotheses': withSuspense(<HypothesesPage />),
  '/findings/register': withSuspense(<IssueRegisterPage />),
  '/findings/:id': withSuspense(<FindingDetailPage />),
  '/evidence': withSuspense(<EvidenceLibraryPage />),
  '/evidence/graph': withSuspense(<EvidenceGraphPage />),
  '/evidence/contradictions': withSuspense(<EvidenceContradictionsAndIntegrityPage mode="contradictions" />),
  '/evidence/integrity': withSuspense(<EvidenceContradictionsAndIntegrityPage mode="integrity" />),
  '/seo': withSuspense(<SeoWorkspacePage initialTab="overview" />),
  '/geo': withSuspense(<GeoWorkspacePage />),
  '/aeo': withSuspense(<AeoWorkspacePage initialTab="overview" />),
  '/cro': withSuspense(<CroWorkspacePage initialTab="overview" />),
  '/copywriting': withSuspense(<CopywritingWorkspacePage />),
  '/competitors': withSuspense(<CompetitorsWorkspacePage />),
  '/remediation': withSuspense(<RemediationWorkspacePage initialTab="overview" />),
  '/intelligence': withSuspense(<IntelligenceWorkspacePage initialTab="overview" />),
  '/integrations': withSuspense(<IntegrationsWorkspacePage />),
  '/copilot': withSuspense(<AuditCopilotPage />),
  '/tools': withSuspense(<ToolsPage />),
  '/organisation': withSuspense(<OrganisationWorkspacePage initialTab="overview" />),
  '/organisation/sso': withSuspense(<OrganisationWorkspacePage initialTab="sso" />),
  '/billing': withSuspense(<BillingWorkspacePage initialTab="overview" />),
  '/admin': withSuspense(<AdminWorkspacePage />),
};

/** Section pages with their own sub-routes (`/seo/<section>`, ...). Logical paths. */
const WILDCARD_ROUTES: { path: string; element: ReactNode }[] = [
  { path: '/explore', element: withSuspense(<ExplorePage scope="project" />) },
  { path: '/explore/tool/:slug', element: withSuspense(<CapabilityDetailPage scope="project" />) },
  { path: '/workspace/explore', element: withSuspense(<ExplorePage scope="workspace" />) },
  { path: '/workspace/explore/tool/:slug', element: withSuspense(<CapabilityDetailPage scope="workspace" />) },
  { path: '/seo/*', element: withSuspense(<SeoWorkspacePage />) },
  { path: '/geo/*', element: withSuspense(<GeoWorkspacePage />) },
  { path: '/aeo/*', element: withSuspense(<AeoWorkspacePage />) },
  { path: '/cro/audits/:auditId', element: withSuspense(<CroAuditDetailPage />) },
  { path: '/cro/experiments/new', element: withSuspense(<CroExperimentCreatePage />) },
  { path: '/cro/experiments/:experimentId', element: withSuspense(<CroExperimentDetailPage />) },
  { path: '/cro/pages', element: withSuspense(<CroWorkspacePage initialTab="pages" />) },
  { path: '/cro/*', element: withSuspense(<CroWorkspacePage />) },
  { path: '/copywriting/*', element: withSuspense(<CopywritingWorkspacePage />) },
  { path: '/competitors/*', element: withSuspense(<CompetitorsWorkspacePage />) },
  { path: '/remediation/*', element: withSuspense(<RemediationWorkspacePage />) },
  { path: '/intelligence/*', element: withSuspense(<IntelligenceWorkspacePage />) },
  { path: '/oauth/consent', element: withSuspense(<OAuthConsentPage />) },
  { path: '/integrations/*', element: withSuspense(<IntegrationsWorkspacePage />) },
  { path: '/organisation/white-label', element: withSuspense(<OrganisationWorkspacePage initialTab="white-label" />) },
  { path: '/organisation/security', element: withSuspense(<OrganisationWorkspacePage initialTab="security" />) },
  { path: '/organisation/clients', element: withSuspense(<ClientPortfolioPage />) },
  { path: '/organisation/*', element: withSuspense(<OrganisationWorkspacePage />) },
  { path: '/billing/plans', element: withSuspense(<BillingWorkspacePage initialTab="plans" />) },
  { path: '/billing/invoices', element: withSuspense(<BillingWorkspacePage initialTab="invoices" />) },
  { path: '/billing/*', element: withSuspense(<BillingWorkspacePage />) },
  { path: '/admin/integrations', element: withSuspense(<AdminIntegrationsPage />) },
  { path: '/account/security', element: withSuspense(<AccountSecurityPage />) },
  { path: '/admin/*', element: withSuspense(<AdminWorkspacePage />) },
];

const pageRoutes = [
  ...ROUTE_REGISTRY.filter((r) => !r.public).map((entry) => ({
    path: entry.path,
    element: IMPLEMENTED_ROUTES[entry.path] ?? <NotFoundPage />,
  })),
  { path: '/settings', element: IMPLEMENTED_ROUTES['/settings'] },
  ...WILDCARD_ROUTES,
];

const projectPages = pageRoutes.filter((r) => isProjectScoped(r.path));
const workspacePages = pageRoutes.filter((r) => !isProjectScoped(r.path));

/** Every top-level route reports crashes and shows a recovery screen instead of React Router's default. */
const withErrorPages = (routes: RouteObject[]): RouteObject[] =>
  routes.map((r) => (r.errorElement ? r : { ...r, errorElement: <RouteErrorPage /> }));

export const router = createBrowserRouter(withErrorPages([
  { path: '/login', element: <LoginPage /> },
  { path: '/signup', element: withSuspense(<SignupPage />) },
  { path: '/verify-email', element: withSuspense(<VerifyEmailPage />) },
  { path: '/accept-invite', element: withSuspense(<AcceptInvitePage />) },
  { path: '/terms', element: withSuspense(<TermsOfServicePage />) },
  { path: '/privacy', element: withSuspense(<PrivacyPolicyPage />) },
  { path: '/forgot-password', element: withSuspense(<ForgotPasswordPage />) },
  { path: '/reset-password', element: withSuspense(<ResetPasswordPage />) },
  { path: '/grader', element: withSuspense(<PublicGraderPage />) },
  { path: '/grader/r/:gradeId', element: withSuspense(<PublicGraderPage />) },
  { path: '/llms-txt', element: withSuspense(<PublicLlmsGeneratorPage />) },
  { path: '/portal/:token', element: withSuspense(<ClientApprovalPortalPage />) },
  { path: '/r/pitch/:token', element: withSuspense(<PublicPitchReportPage />) },
  { path: '/r/bi/:token', element: withSuspense(<PublicBiReportPage />) },
  { path: '/rubric', element: withSuspense(<RubricPage />) },
  {
    path: '/',
    element: <ProtectedShell />,
    children: [
      { index: true, element: <HomeRedirect /> },
      {
        path: 'p/:projectId',
        element: <ProjectScope />,
        children: [
          { index: true, element: <Navigate to={PROJECT_HOME.slice(1)} replace /> },
          ...projectPages.map((r) => ({ path: r.path.slice(1), element: r.element })),
          { path: '*', element: <NotFoundPage /> },
        ],
      },
      // Old URLs without a project open in the active project.
      ...projectPages.map((r) => ({ path: r.path, element: <LegacyProjectRedirect /> })),
      { path: '/projects/:id', element: <ProjectSettingsRedirect /> },
      ...workspacePages.filter((r) => r.path !== '/projects/:id'),
      { path: '*', element: <NotFoundPage /> },
    ],
  },
]));
