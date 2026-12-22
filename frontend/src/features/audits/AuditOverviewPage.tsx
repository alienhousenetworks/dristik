import { useEffect } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Activity, BookOpen, Bot, FileSearch, ShieldCheck } from 'lucide-react';
import { useParams } from 'react-router-dom';
import { Link } from '@/lib/projectRouting';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { auditStatusLabel } from '@/features/dashboard/api';
import { AuditInsightsPanel } from './AuditInsightsPanel';
import { AuditReviewPanel } from './AuditReviewPanel';
import { AuditUsagePanel } from '@/features/audits/AuditUsagePanel';
import { AuditDiagnosticsPanel } from '@/features/audits/AuditDiagnosticsPanel';
import { DeleteAuditButton } from '@/features/audits/DeleteAuditButton';
import { useUiStore } from '@/stores/uiStore';

interface AnalysisDetail {
  analysis_id: string;
  website_url?: string;
  status?: string;
  progress_percentage?: number | null;
  current_step?: string | null;
  created_at?: string | null;
  completed_at?: string | null;
  error?: string | null;
}

export function AuditOverviewPage() {
  const { id } = useParams<{ id: string }>();
  const setContext = useUiStore((s) => s.setContext);

  const query = useQuery({
    queryKey: ['analyses', 'detail', id],
    queryFn: () => api.get<AnalysisDetail>(`/analyses/${id}`),
    enabled: Boolean(id),
  });

  useEffect(() => {
    if (query.data && id) {
      setContext({
        auditId: id,
        domain: query.data.website_url ?? null,
        auditStatus: query.data.status ?? null,
      });
    }
  }, [query.data, id, setContext]);

  if (query.isLoading) return <LoadingSkeleton rows={4} />;
  if (query.error) return <ErrorState error={query.error} onRetry={() => void query.refetch()} />;

  const run = query.data;

  const cards = [
    { label: 'Live Audit Studio', desc: '3-panel execution, Playwright visuals, and live evidence', to: `/execution/${id}`, icon: Activity },
    { label: 'Audit Report Workspace', desc: 'HonestScores, executive summary, coverage, integrity', to: `/reports/${id}`, icon: BookOpen },
    { label: 'AI Agent Workforce', desc: 'Participating agents, claims, observations, and failures', to: `/agents?audit=${id}`, icon: Bot },
    { label: 'Findings & Evidence', desc: 'Forensic findings table, 15-section drawer, and hashes', to: `/findings?audit=${id}`, icon: FileSearch },
  ];

  return (
    <div className="space-y-6">
      <PageHeader
        title={run?.website_url || `Audit ${id}`}
        description={`Canonical audit identity hub · Status: ${auditStatusLabel(run?.status)}`}
        actions={
          id ? (
            <DeleteAuditButton
              analysisId={id}
              label={run?.website_url || id}
              redirectTo="/audits"
            />
          ) : null
        }
      />

      <div className="rounded-card border border-line-subtle bg-surface p-5">
        <div className="flex items-center gap-2 text-[13px] font-semibold text-ink-primary">
          <ShieldCheck className="h-4 w-4 text-accent" />
          <span>Run Metadata</span>
        </div>
        <dl className="mt-3 grid grid-cols-1 gap-3 text-[12px] sm:grid-cols-2 lg:grid-cols-4">
          <div>
            <dt className="text-ink-muted">Analysis ID</dt>
            <dd className="mt-0.5 font-mono text-ink-primary">{id}</dd>
          </div>
          <div>
            <dt className="text-ink-muted">Status</dt>
            <dd className="mt-0.5 font-mono text-ink-primary">{run?.status ?? 'Not provided'}</dd>
          </div>
          <div>
            <dt className="text-ink-muted">Current Step</dt>
            <dd className="mt-0.5 font-mono text-ink-primary">{run?.current_step ?? '—'}</dd>
          </div>
          <div>
            <dt className="text-ink-muted">Progress</dt>
            <dd className="mt-0.5 tabular-nums font-mono text-ink-primary">
              {typeof run?.progress_percentage === 'number' ? `${Math.round(run.progress_percentage)}%` : '—'}
            </dd>
          </div>
        </dl>
        {run?.error ? (
          <div className="mt-4 rounded-control border border-[var(--sev-critical)]/30 bg-[var(--sev-critical-bg)] p-3 font-mono text-[12px] text-[var(--sev-critical)]">
            {run.error}
          </div>
        ) : null}
      </div>

      {id ? <AuditReviewPanel analysisId={id} /> : null}
      {id ? <AuditInsightsPanel analysisId={id} domain={run?.website_url ?? null} /> : null}

      {id ? <AuditUsagePanel analysisId={id} /> : null}
      {id ? <AuditDiagnosticsPanel analysisId={id} /> : null}

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        {cards.map((c) => {
          const Icon = c.icon;
          return (
            <Link
              key={c.to}
              to={c.to}
              className="flex items-start gap-3 rounded-card border border-line-subtle bg-surface p-5 transition-colors duration-micro hover:border-accent"
            >
              <Icon className="mt-0.5 h-5 w-5 shrink-0 text-accent" strokeWidth={1.6} />
              <div>
                <div className="text-[15px] font-semibold text-ink-primary">{c.label}</div>
                <p className="mt-1 text-[13px] text-ink-secondary">{c.desc}</p>
              </div>
            </Link>
          );
        })}
      </div>
    </div>
  );
}
