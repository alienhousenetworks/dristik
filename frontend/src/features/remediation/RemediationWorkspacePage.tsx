import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  CheckCircle2,
  Coins,
  Download,
  ExternalLink,
  Eye,
  Layers,
  Rocket,
  RotateCcw,
  ShieldCheck,
  XCircle,
} from 'lucide-react';
import { Link, useLogicalLocation } from '@/lib/projectRouting';
import { api, API_BASE } from '@/api/client';
import { integrationsApi } from '@/api/integrations';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { ConfirmDialog } from '@/components/states/ConfirmDialog';
import { PatchHistory } from './PatchHistory';
import { RoiEstimatorCard } from './RoiEstimatorCard';
import { ProvenanceBadge } from '@/components/trust/ProvenanceBadge';
import { useActiveAudit } from '@/lib/useActiveAudit';
import { RoadmapView } from './RoadmapView';
import { MonthlyGrowthBoard } from './MonthlyGrowthBoard';
import { ContentStudioPanel } from './ContentStudioPanel';
import { CROExperimentsPanel } from './CROExperimentsPanel';
import { AuthorityCampaignsPanel } from './AuthorityCampaignsPanel';
import { AgencyDeskPanel } from './AgencyDeskPanel';
import { TaskBoard } from './TaskBoard';
import { ShipPanel } from './ShipPanel';
import { FormattedData } from '@/components/data/DataView';

interface RemediationPatch {
  patch_id?: string;
  id?: string;
  title?: string;
  finding_id?: string;
  patch_type?: string;
  target_url?: string | null;
  operation?: string;
  risk_level?: string;
  status?: string;
  approval_status?: string;
  release_status?: string;
  applied_via?: string | null;
  pr_url?: string | null;
  pr_number?: number | null;
  ast_valid?: boolean | null;
  diff?: string | null;
  code?: string | null;
  before_snippet?: string | null;
  after_snippet?: string | null;
  rollback_recipe?: string | null;
  metadata_payload?: Record<string, unknown>;
}

interface PatchPriority {
  patch_id: string;
  rank: number;
  priority_score: number;
  lane?: string | null;
  why_first: string;
  blocked: boolean;
}

interface PatchesResponse {
  patches?: RemediationPatch[];
  priority?: PatchPriority[];
  ranking_basis?: string | null;
}

interface RemediationSprint {
  sprint_id: string;
  name: string;
  status: string;
  integration_id?: string | null;
  patch_ids: string[];
  credit_cost: number;
  deployment_summary?: {
    pr_url?: string;
    pr_number?: number;
    message?: string;
    committed_patch_ids?: string[];
  };
  created_at: string;
}

interface RemediationDeployment {
  deployment_id: string;
  patch_id: string;
  provider: string;
  status: string;
  target_resource?: string | null;
  pr_url?: string | null;
  credits_charged: number;
  message?: string;
  deployed_at: string;
}

interface SprintsResponse {
  analysis_id: string;
  sprints: RemediationSprint[];
  deployments: RemediationDeployment[];
  credit_balance: number;
}

interface PreviewResponse {
  patch_id: string;
  credit_cost: number;
  credit_balance: number;
  preview: Record<string, unknown>;
}

type RemTab = 'overview' | 'roadmap' | 'sprints' | 'growth' | 'content' | 'experiments' | 'authority' | 'agency' | 'kanban' | 'patches' | 'approvals' | 'verification' | 'ship';
type PatchAction = 'approve' | 'reject' | 'apply' | 'rollback' | 'verify';

const DEPLOYABLE_PROVIDERS = new Set(['github', 'wordpress', 'shopify', 'webflow', 'cloudflare_edge']);

function patchEffectiveStatus(p: RemediationPatch): string {
  return String(p.approval_status ?? p.status ?? 'PROPOSED').toUpperCase();
}

function patchCredits(p: RemediationPatch): number {
  const raw = p.metadata_payload?.execution_credits;
  return typeof raw === 'number' && Number.isFinite(raw) ? raw : 5;
}

export function RemediationWorkspacePage({ initialTab = 'overview' }: { initialTab?: RemTab }) {
  const { pathname } = useLogicalLocation();
  const [tab, setTab] = useState<RemTab>(initialTab);

  useEffect(() => {
    const seg = pathname.split('/')[2] as RemTab | undefined;
    if (seg && ['roadmap', 'sprints', 'growth', 'content', 'experiments', 'authority', 'agency', 'kanban', 'patches', 'approvals', 'verification', 'ship'].includes(seg)) {
      setTab(seg);
    } else {
      setTab(initialTab);
    }
  }, [pathname, initialTab]);

  const [selectedPatch, setSelectedPatch] = useState<RemediationPatch | null>(null);
  const [selectedIntegrationId, setSelectedIntegrationId] = useState<string>('');
  const [pendingAction, setPendingAction] = useState<{ patchId: string; action: PatchAction } | null>(null);
  const [previewData, setPreviewData] = useState<PreviewResponse | null>(null);
  const [sprintName, setSprintName] = useState('Monthly Fix Sprint');
  const [selectedSprintPatchIds, setSelectedSprintPatchIds] = useState<string[]>([]);
  const [actionBanner, setActionBanner] = useState<string | null>(null);
  const queryClient = useQueryClient();

  const { auditId: selectedAuditId, analysesQuery } = useActiveAudit(null, 50);

  // Patch choices belong to one audit: never act on the previous audit's patches after switching.
  useEffect(() => {
    setSelectedPatch(null);
    setSelectedSprintPatchIds([]);
    setPendingAction(null);
    setPreviewData(null);
    setActionBanner(null);
  }, [selectedAuditId]);

  const patchesQuery = useQuery({
    queryKey: ['remediation', 'patches', selectedAuditId],
    queryFn: () => api.get<PatchesResponse | RemediationPatch[]>(`/remediation/patches/${selectedAuditId}`),
    enabled: Boolean(selectedAuditId),
  });

  const sprintsQuery = useQuery({
    queryKey: ['remediation', 'sprints', selectedAuditId],
    queryFn: () => api.get<SprintsResponse>(`/remediation/sprints/${selectedAuditId}`),
    enabled: Boolean(selectedAuditId),
  });

  const connectionsQuery = useQuery({
    queryKey: ['integrations', 'connections'],
    queryFn: () => integrationsApi.connections(),
  });

  const deployableConnections = (connectionsQuery.data?.connections ?? []).filter((c) =>
    DEPLOYABLE_PROVIDERS.has(String(c.provider).toLowerCase()),
  );

  useEffect(() => {
    if (!selectedIntegrationId && deployableConnections.length > 0) {
      setSelectedIntegrationId(deployableConnections[0]!.id);
    }
  }, [deployableConnections, selectedIntegrationId]);

  const invalidateAll = () => {
    // Patches also feed the growth board, the roadmap and (deploys) the credit balance.
    void queryClient.invalidateQueries({ queryKey: ['remediation'] });
    void queryClient.invalidateQueries({ queryKey: ['billing'] });
  };

  const patchActionMutation = useMutation({
    mutationFn: ({ patchId, action }: { patchId: string; action: PatchAction }) => {
      if (action === 'apply' || action === 'rollback') {
        return api.post<{ message?: string }>(`/remediation/patches/${patchId}/${action}`, {
          integration_id: selectedIntegrationId,
        });
      }
      if (action === 'approve' || action === 'reject') {
        return api.post<{ message?: string }>(`/remediation/patches/${patchId}/${action}`, {});
      }
      return api.post<{ message?: string }>(`/remediation/patches/${patchId}/${action}`);
    },
    onSuccess: (res) => {
      setPendingAction(null);
      setPreviewData(null);
      if (res && typeof res === 'object' && 'message' in res && typeof res.message === 'string') {
        setActionBanner(res.message);
      }
      invalidateAll();
    },
  });

  const previewMutation = useMutation({
    mutationFn: (patchId: string) =>
      api.post<PreviewResponse>(`/remediation/patches/${patchId}/preview`, {
        integration_id: selectedIntegrationId,
      }),
    onSuccess: (data) => setPreviewData(data),
  });

  const createSprintMutation = useMutation({
    mutationFn: () =>
      api.post('/remediation/sprints', {
        analysis_id: selectedAuditId,
        name: sprintName.trim() || 'Monthly Fix Sprint',
        patch_ids: selectedSprintPatchIds,
        integration_id: selectedIntegrationId || undefined,
      }),
    onSuccess: () => {
      setSelectedSprintPatchIds([]);
      setActionBanner('Remediation sprint created.');
      invalidateAll();
    },
  });

  const deploySprintMutation = useMutation({
    mutationFn: (sprintId: string) =>
      api.post<{ summary?: { message?: string } }>(`/remediation/sprints/${sprintId}/deploy`, {
        integration_id: selectedIntegrationId,
      }),
    onSuccess: (res) => {
      if (res?.summary?.message) setActionBanner(res.summary.message);
      invalidateAll();
    },
  });

  const verifyAllMutation = useMutation({
    mutationFn: () => api.post(`/remediation/verify-all/${selectedAuditId}`),
    onSuccess: () => invalidateAll(),
  });

  if (analysesQuery.isLoading || (tab !== 'roadmap' && patchesQuery.isLoading)) {
    return <LoadingSkeleton rows={6} />;
  }
  if (tab !== 'roadmap' && patchesQuery.error) {
    return <ErrorState error={patchesQuery.error} onRetry={() => void patchesQuery.refetch()} />;
  }

  const patches = Array.isArray(patchesQuery.data)
    ? patchesQuery.data
    : patchesQuery.data?.patches ?? [];

  const priorityById = new Map(
    (Array.isArray(patchesQuery.data) ? [] : patchesQuery.data?.priority ?? []).map((r) => [r.patch_id, r]),
  );
  const rankingBasis = Array.isArray(patchesQuery.data) ? null : patchesQuery.data?.ranking_basis ?? null;

  const visiblePatches =
    tab === 'approvals'
      ? patches.filter((p) => patchEffectiveStatus(p).includes('PENDING'))
      : patches;

  const activePatch = selectedPatch
    ? patches.find((p) => (p.patch_id ?? p.id) === (selectedPatch.patch_id ?? selectedPatch.id)) ??
      selectedPatch
    : visiblePatches[0] ?? null;
  const activePatchId = activePatch?.patch_id ?? activePatch?.id ?? '';
  const activeStatus = activePatch ? patchEffectiveStatus(activePatch) : '';
  const selectedAnalysis = (analysesQuery.data ?? []).find((a) => a.analysis_id === selectedAuditId) ?? null;
  const sprints = sprintsQuery.data?.sprints ?? [];
  const deployments = sprintsQuery.data?.deployments ?? [];
  const creditBalance = sprintsQuery.data?.credit_balance;

  const toggleSprintPatch = (pid: string) => {
    setSelectedSprintPatchIds((prev) =>
      prev.includes(pid) ? prev.filter((id) => id !== pid) : [...prev, pid],
    );
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title="Remediation & Live Fix Execution"
        description="Safe agency execution lifecycle: Finding → Patch Diff Review → Approval → Sprint / Live Deploy → Verification & Rollback."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {typeof creditBalance === 'number' ? (
              <Link
                to="/billing"
                className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle bg-surface px-3 py-1.5 font-mono text-[11.5px] text-ink-primary hover:bg-elevated"
                title="Execution credit balance"
              >
                <Coins className="h-3.5 w-3.5 text-accent" />
                {creditBalance} credits
              </Link>
            ) : null}

            {deployableConnections.length > 0 ? (
              <select
                aria-label="Target execution integration"
                value={selectedIntegrationId}
                onChange={(e) => {
                  setSelectedIntegrationId(e.target.value);
                  setPreviewData(null);
                }}
                className="rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[12px] text-ink-primary"
              >
                {deployableConnections.map((conn) => (
                  <option key={conn.id} value={conn.id}>
                    {conn.provider.toUpperCase()} · {conn.name || conn.target_url || conn.id}
                  </option>
                ))}
              </select>
            ) : (
              <Link
                to="/integrations"
                className="rounded-control border border-accent/50 bg-accent-soft px-3 py-1.5 text-[12px] font-medium text-accent hover:bg-elevated"
              >
                Connect GitHub / WordPress
              </Link>
            )}

            {selectedAuditId ? (
              <a
                href={`${API_BASE}/remediation/download-pack/${selectedAuditId}`}
                className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle bg-surface px-3 py-1.5 text-[12px] font-medium text-ink-primary hover:bg-elevated"
              >
                <Download className="h-3.5 w-3.5" />
                Download Patch Pack
              </a>
            ) : null}
          </div>
        }
      />

      {actionBanner ? (
        <div className="flex items-center justify-between rounded-card border border-[var(--status-ok)]/30 bg-[var(--status-ok)]/10 px-4 py-2.5 text-[12px] text-ink-primary">
          <span>{actionBanner}</span>
          <button
            type="button"
            onClick={() => setActionBanner(null)}
            className="text-[11px] text-ink-muted hover:text-ink-primary"
          >
            Dismiss
          </button>
        </div>
      ) : null}

      <div className="flex flex-wrap gap-1 border-b border-line-subtle pb-2" role="tablist">
        {(
          [
            ['overview', 'Command Centre'],
            ['sprints', `Fix Sprints (${sprints.length})`],
            ['growth', 'Growth & ROI'],
            ['content', 'Content & AEO Studio'],
            ['experiments', 'CRO Experiments'],
            ['authority', 'Authority & PR'],
            ['agency', 'Agency Desk'],
            ['roadmap', '7/30/90-Day Roadmap'],
            ['kanban', 'Task board'],
            ['patches', 'Patches & Diff Review'],
            ['approvals', 'Approvals Queue'],
            ['verification', 'Verification & Retests'],
            ['ship', 'Developer pack & re-index'],
          ] as const
        ).map(([id, label]) => (
          <button
            key={id}
            role="tab"
            type="button"
            aria-selected={tab === id}
            onClick={() => setTab(id)}
            className={`rounded-control px-3 py-1.5 text-[12px] font-medium ${
              tab === id
                ? 'bg-accent-soft text-accent'
                : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {patchActionMutation.error ? <ErrorState error={patchActionMutation.error} /> : null}
      {previewMutation.error ? <ErrorState error={previewMutation.error} /> : null}
      {createSprintMutation.error ? <ErrorState error={createSprintMutation.error} /> : null}
      {deploySprintMutation.error ? <ErrorState error={deploySprintMutation.error} /> : null}
      {verifyAllMutation.error ? <ErrorState error={verifyAllMutation.error} /> : null}

      {tab === 'roadmap' ? (
        <RoadmapView auditId={selectedAuditId} />
      ) : tab === 'growth' ? (
        <MonthlyGrowthBoard auditId={selectedAuditId} />
      ) : tab === 'content' ? (
        <ContentStudioPanel auditId={selectedAuditId} integrationId={selectedIntegrationId} />
      ) : tab === 'experiments' ? (
        <CROExperimentsPanel auditId={selectedAuditId} />
      ) : tab === 'authority' ? (
        <AuthorityCampaignsPanel auditId={selectedAuditId} />
      ) : tab === 'agency' ? (
        <AgencyDeskPanel auditId={selectedAuditId} />
      ) : tab === 'sprints' ? (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          <div className="space-y-3 rounded-card border border-line-subtle bg-surface p-4 lg:col-span-5">
            <div className="flex items-center gap-2">
              <Layers className="h-4 w-4 text-accent" />
              <h2 className="text-[14px] font-semibold text-ink-primary">
                Bundle Approved Fixes into a Monthly Sprint (20% Credit Discount)
              </h2>
            </div>
            <input
              type="text"
              value={sprintName}
              onChange={(e) => setSprintName(e.target.value)}
              placeholder="Sprint name (e.g., Dec SEO & Schema Sprint)"
              className="w-full rounded-control border border-line-subtle bg-canvas px-3 py-1.5 text-[12px] text-ink-primary"
            />
            <ul className="max-h-72 space-y-1.5 overflow-y-auto">
              {patches.map((p, idx) => {
                const pid = p.patch_id ?? p.id ?? String(idx);
                const checked = selectedSprintPatchIds.includes(pid);
                const st = patchEffectiveStatus(p);
                return (
                  <li key={pid}>
                    <label className="flex cursor-pointer items-center justify-between gap-2 rounded-control border border-line-subtle bg-canvas/60 px-3 py-2 text-[12px]">
                      <span className="flex min-w-0 items-center gap-2">
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleSprintPatch(pid)}
                          className="accent-[var(--accent)]"
                        />
                        <span className="truncate text-ink-primary">{p.title || pid}</span>
                      </span>
                      <span className="shrink-0 font-mono text-[10.5px] text-ink-muted">
                        {st} · {patchCredits(p)} cr
                      </span>
                    </label>
                  </li>
                );
              })}
            </ul>
            <button
              type="button"
              disabled={selectedSprintPatchIds.length === 0 || createSprintMutation.isPending}
              onClick={() => createSprintMutation.mutate()}
              className="w-full rounded-control bg-accent px-3 py-2 text-[12px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
            >
              {createSprintMutation.isPending
                ? 'Creating Sprint…'
                : `Create Fix Sprint (${selectedSprintPatchIds.length} selected)`}
            </button>
          </div>

          <div className="space-y-4 rounded-card border border-line-subtle bg-surface p-4 lg:col-span-7">
            <h2 className="text-[14px] font-semibold text-ink-primary">
              Active Sprints & Deployment Ledger
            </h2>
            {sprints.length === 0 ? (
              <p className="text-[12px] text-ink-muted">
                No sprints created for this audit yet. Bundle approved patches on the left to ship a single GitHub Sprint PR or sequential CMS deploy.
              </p>
            ) : (
              <div className="space-y-2.5">
                {sprints.map((sp) => (
                  <div
                    key={sp.sprint_id}
                    className="rounded-control border border-line-subtle bg-canvas/70 p-3"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <p className="text-[13px] font-semibold text-ink-primary">{sp.name}</p>
                        <p className="font-mono text-[10.5px] text-ink-muted">
                          {sp.sprint_id} · {sp.patch_ids.length} fixes · {sp.credit_cost} credits · {sp.status}
                        </p>
                      </div>
                      <div className="flex items-center gap-2">
                        {sp.deployment_summary?.pr_url ? (
                          <a
                            href={sp.deployment_summary.pr_url}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 rounded-control border border-line-subtle bg-surface px-2.5 py-1 text-[11.5px] text-accent hover:bg-elevated"
                          >
                            PR #{sp.deployment_summary.pr_number}
                            <ExternalLink className="h-3 w-3" />
                          </a>
                        ) : null}
                        {sp.status !== 'DEPLOYED' ? (
                          <button
                            type="button"
                            disabled={!selectedIntegrationId || deploySprintMutation.isPending}
                            onClick={() => deploySprintMutation.mutate(sp.sprint_id)}
                            className="inline-flex items-center gap-1.5 rounded-control bg-accent px-3 py-1 text-[12px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
                          >
                            <Rocket className="h-3.5 w-3.5" />
                            {deploySprintMutation.isPending ? 'Deploying…' : 'Deploy Sprint'}
                          </button>
                        ) : null}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}

            {deployments.length > 0 ? (
              <div className="border-t border-line-subtle pt-3">
                <h3 className="mb-2 text-[12px] font-semibold text-ink-secondary">
                  Recent Deployments ({deployments.length})
                </h3>
                <ul className="space-y-1.5 font-mono text-[11px]">
                  {deployments.slice(0, 10).map((d) => (
                    <li
                      key={d.deployment_id}
                      className="flex flex-wrap items-center justify-between gap-2 rounded border border-line-subtle bg-canvas/40 px-2.5 py-1.5"
                    >
                      <span className="text-ink-primary">
                        [{d.provider.toUpperCase()}] {d.patch_id} · {d.status}
                      </span>
                      <span className="text-ink-muted">
                        {d.credits_charged} cr · {new Date(d.deployed_at).toLocaleString()}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
          </div>
        </div>
      ) : tab === 'kanban' ? (
        <TaskBoard
          auditId={selectedAuditId}
          domain={selectedAnalysis?.domain ?? null}
          patches={patches}
          onOpenPatch={(patchId) => {
            const match = patches.find((p) => (p.patch_id ?? p.id) === patchId);
            if (match) setSelectedPatch(match);
            setPreviewData(null);
            setTab('patches');
          }}
        />
      ) : tab === 'ship' ? (
        <ShipPanel
          key={selectedAuditId ?? 'none'}
          auditId={selectedAuditId}
          domain={selectedAnalysis?.domain ?? null}
          deployedUrls={Array.from(
            new Set(
              patches
                .filter((p) => ['APPLIED', 'DEPLOYED', 'VERIFIED'].includes(String(patchEffectiveStatus(p)).toUpperCase()))
                .map((p) => p.target_url)
                .filter((u): u is string => typeof u === 'string' && u.startsWith('http')),
            ),
          )}
        />
      ) : tab === 'verification' ? (
        <div className="space-y-4 rounded-card border border-line-subtle bg-surface p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-[15px] font-semibold text-ink-primary">
                Remediation Verification & Retests
              </h2>
              <p className="text-[12px] text-ink-secondary">
                Running Verify All re-crawls affected URLs and certifies whether deployed fixes resolved each finding.
              </p>
            </div>
            <button
              type="button"
              disabled={!selectedAuditId || verifyAllMutation.isPending}
              onClick={() => verifyAllMutation.mutate()}
              className="inline-flex items-center gap-1.5 rounded-control bg-accent px-3.5 py-2 text-[12px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
            >
              <ShieldCheck className="h-4 w-4" />
              {verifyAllMutation.isPending ? 'Verifying…' : 'Verify All Fixes'}
            </button>
          </div>
          {verifyAllMutation.error ? <ErrorState error={verifyAllMutation.error} /> : null}
        </div>
      ) : visiblePatches.length === 0 ? (
        <EmptyState
          title="No remediation patches in this queue"
          description="Generated code and configuration patches appear here once an audit produces actionable remediation items."
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          <div className="rounded-card border border-line-subtle bg-surface p-3 lg:col-span-4">
            <div className="mb-2 text-[12px] font-semibold text-ink-primary">
              Patches ({visiblePatches.length}) · highest value first
            </div>
            {rankingBasis ? (
              <p className="mb-2 text-[10.5px] text-ink-muted">{rankingBasis}</p>
            ) : null}
            <ul className="space-y-1">
              {visiblePatches.map((p, idx) => {
                const pid = p.patch_id ?? p.id ?? String(idx);
                const selected = pid === activePatchId;
                return (
                  <li key={pid}>
                    <button
                      type="button"
                      onClick={() => {
                        setSelectedPatch(p);
                        setPreviewData(null);
                      }}
                      className={`w-full rounded-control border px-3 py-2 text-left text-[12px] ${
                        selected
                          ? 'border-accent bg-accent-soft text-accent'
                          : 'border-line-subtle bg-elevated/40 text-ink-primary hover:border-line-strong'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate font-medium">{p.title || p.patch_type || pid}</span>
                        <span className="shrink-0 font-mono text-[10px] opacity-80">
                          {patchCredits(p)} cr
                        </span>
                      </div>
                      <div className="mt-0.5 font-mono text-[10px] opacity-75">
                        {priorityById.get(pid) ? `#${priorityById.get(pid)?.rank} · ` : ''}
                        {patchEffectiveStatus(p)} · risk: {p.risk_level ?? 'unknown'}
                      </div>
                      {priorityById.get(pid)?.why_first ? (
                        <div className="mt-0.5 line-clamp-2 text-[10.5px] text-ink-secondary">
                          Why: {priorityById.get(pid)?.why_first}
                        </div>
                      ) : null}
                      {typeof p.metadata_payload?.learning_note === 'string' ? (
                        <div className="mt-0.5 line-clamp-2 text-[10.5px] text-ink-secondary">
                          {p.metadata_payload.learning_note}
                        </div>
                      ) : null}
                    </button>
                  </li>
                );
              })}
            </ul>
          </div>

          <div className="space-y-4 rounded-card border border-line-subtle bg-surface p-5 lg:col-span-8">
            {activePatch ? (
              <>
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <ProvenanceBadge epistemicClass="RECOMMENDATION" />
                      <span className="font-mono text-[11px] text-ink-muted">
                        status: {activeStatus}
                      </span>
                      <span className="rounded bg-elevated px-1.5 py-0.5 font-mono text-[10.5px] text-ink-secondary">
                        {patchCredits(activePatch)} execution credits
                      </span>
                      {activePatch.pr_url ? (
                        <a
                          href={activePatch.pr_url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 font-mono text-[11px] text-accent hover:underline"
                        >
                          PR #{activePatch.pr_number}
                          <ExternalLink className="h-3 w-3" />
                        </a>
                      ) : null}
                    </div>
                    <h2 className="mt-2 text-[16px] font-semibold text-ink-primary">
                      {activePatch.title || activePatchId}
                    </h2>
                  </div>

                  {activePatchId ? (
                    <div className="flex flex-wrap gap-1.5">
                      <button
                        type="button"
                        onClick={() => setPendingAction({ patchId: activePatchId, action: 'approve' })}
                        className="inline-flex items-center gap-1 rounded-control border border-line-subtle bg-surface px-2.5 py-1 text-[12px] font-medium text-ink-primary hover:bg-elevated"
                      >
                        <CheckCircle2 className="h-3.5 w-3.5 text-[var(--status-ok)]" />
                        Approve
                      </button>
                      <button
                        type="button"
                        onClick={() => setPendingAction({ patchId: activePatchId, action: 'reject' })}
                        className="inline-flex items-center gap-1 rounded-control border border-line-subtle bg-surface px-2.5 py-1 text-[12px] font-medium text-ink-primary hover:bg-elevated"
                      >
                        <XCircle className="h-3.5 w-3.5 text-[var(--sev-critical)]" />
                        Reject
                      </button>
                      <button
                        type="button"
                        disabled={!selectedIntegrationId || previewMutation.isPending}
                        onClick={() => previewMutation.mutate(activePatchId)}
                        className="inline-flex items-center gap-1 rounded-control border border-line-subtle bg-surface px-2.5 py-1 text-[12px] font-medium text-ink-primary hover:bg-elevated disabled:opacity-50"
                      >
                        <Eye className="h-3.5 w-3.5" />
                        {previewMutation.isPending ? 'Previewing…' : 'Dry-Run'}
                      </button>
                      <button
                        type="button"
                        disabled={!selectedIntegrationId}
                        onClick={() => setPendingAction({ patchId: activePatchId, action: 'apply' })}
                        className="rounded-control bg-accent px-2.5 py-1 text-[12px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
                        title={!selectedIntegrationId ? 'Connect GitHub or WordPress first' : 'Deploy patch'}
                      >
                        Deploy ({patchCredits(activePatch)} cr)
                      </button>
                      <button
                        type="button"
                        disabled={!selectedIntegrationId}
                        onClick={() => setPendingAction({ patchId: activePatchId, action: 'rollback' })}
                        className="inline-flex items-center gap-1 rounded-control border border-[var(--sev-critical)]/40 px-2.5 py-1 text-[12px] font-medium text-[var(--sev-critical)] hover:bg-[var(--sev-critical-bg)] disabled:opacity-50"
                      >
                        <RotateCcw className="h-3.5 w-3.5" />
                        Rollback
                      </button>
                    </div>
                  ) : null}
                </div>

                {previewData && previewData.patch_id === activePatchId ? (
                  <div className="rounded-control border border-accent/30 bg-accent-soft/30 p-3 text-[11.5px]">
                    <div className="flex items-center justify-between font-semibold text-ink-primary">
                      <span>Dry-Run Target Preview</span>
                      <span className="font-mono text-accent">
                        Cost: {previewData.credit_cost} cr (Balance: {previewData.credit_balance} cr)
                      </span>
                    </div>
                    <FormattedData data={previewData.preview} className="mt-1.5 max-h-60 overflow-auto" />
                  </div>
                ) : null}

                <pre className="max-h-80 overflow-auto rounded-control border border-line-subtle bg-elevated p-4 font-mono text-[12px] text-ink-primary">
                  {activePatch.diff || activePatch.after_snippet || activePatch.code || 'No patch diff returned.'}
                </pre>

                {activePatch.rollback_recipe ? (
                  <div className="rounded-control border border-line-subtle bg-elevated/60 p-3 text-[12px]">
                    <div className="font-semibold text-ink-primary">Rollback Recipe</div>
                    <pre className="mt-1 whitespace-pre-wrap font-mono text-[11px] text-ink-secondary">
                      {activePatch.rollback_recipe}
                    </pre>
                  </div>
                ) : null}

                {activePatchId ? <PatchHistory patchId={activePatchId} /> : null}
              </>
            ) : null}
          </div>
        </div>
      )}

      {tab === 'overview' || tab === 'patches' ? <RoiEstimatorCard /> : null}

      <ConfirmDialog
        open={Boolean(pendingAction)}
        title={`Confirm patch ${pendingAction?.action ?? ''}`}
        description={
          pendingAction?.action === 'apply'
            ? `Deploy patch ${pendingAction.patchId} to integration '${selectedIntegrationId}' for ${activePatch ? patchCredits(activePatch) : 5} execution credits? Credits are automatically refunded if remote deployment fails.`
            : `This will invoke POST /api/v1/remediation/patches/${pendingAction?.patchId}/${pendingAction?.action} and refresh backend state.`
        }
        confirmLabel={`Confirm ${pendingAction?.action ?? ''}`}
        destructive={pendingAction?.action === 'reject' || pendingAction?.action === 'rollback'}
        pending={patchActionMutation.isPending}
        onCancel={() => setPendingAction(null)}
        onConfirm={() => {
          if (pendingAction) patchActionMutation.mutate(pendingAction);
        }}
      />
    </div>
  );
}
