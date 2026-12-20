import { useState } from 'react';
import {
  Bot,
  FolderKanban,
  LayoutDashboard,
  ShieldCheck,
  Sparkles,
  Trash2,
} from 'lucide-react';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, LoadingSkeleton } from '@/components/states/DataStates';
import { cn } from '@/lib/cn';
import { useActiveProject } from '@/stores/projectStore';
import {
  type ArtifactSpec,
  useAskAiArtifacts,
  useDeleteAskAiArtifact,
  useRefreshAskAiArtifact,
  useSaveAskAiArtifact,
} from './api';
import { AskAiChat } from './AskAiChat';
import { DynamicArtifactCanvas } from './DynamicArtifactCanvas';
import { AgentDelegationPanel, OperationsAndMonitoringPanel } from './AskAiOpsPanels';

type Mode = 'workspace' | 'artifacts' | 'agents' | 'operations';

export function AskAiPage() {
  const { project, isLoading: projectLoading } = useActiveProject();
  const pid = project?.project_id ?? null;

  const [mode, setMode] = useState<Mode>('workspace');
  const [activeArtifact, setActiveArtifact] = useState<ArtifactSpec | null>(null);
  const [expandedCanvas, setExpandedCanvas] = useState(false);

  const artifactsQuery = useAskAiArtifacts(pid);

  const saveArtifact = useSaveAskAiArtifact(pid ?? '');
  const refreshArtifact = useRefreshAskAiArtifact(pid ?? '');
  const deleteArtifact = useDeleteAskAiArtifact(pid ?? '');

  if (projectLoading) return <LoadingSkeleton rows={6} />;
  if (!project || !pid) {
    return (
      <EmptyState
        title="Select a project to use Ask AI"
        description="Ask AI analyzes your active project's audits, findings, trends, and connected data."
      />
    );
  }

  const handleSave = () => {
    if (!activeArtifact) return;
    saveArtifact.mutate(
      { title: activeArtifact.title, spec: activeArtifact },
      {
        onSuccess: (saved) => setActiveArtifact(saved.spec),
      },
    );
  };

  const handleRefresh = () => {
    if (!activeArtifact?.artifact_id) return;
    refreshArtifact.mutate(activeArtifact.artifact_id, {
      onSuccess: (saved) => setActiveArtifact(saved.spec),
    });
  };

  return (
    <div className="space-y-4">
      <PageHeader
        title="Ask AI"
        description={`Your assistant for ${project.name} (${project.primary_domain}). It checks first, then gives you options.`}
        actions={
          <div className="flex flex-wrap items-center gap-1.5">
            {(
              [
                ['workspace', 'Chat', Sparkles],
                ['artifacts', `Saved Artifacts (${artifactsQuery.data?.artifacts.length ?? 0})`, LayoutDashboard],
                ['agents', 'Specialist Agents', Bot],
                ['operations', 'Ops & Monitoring', ShieldCheck],
              ] as const
            ).map(([id, label, Icon]) => (
              <button
                key={id}
                type="button"
                onClick={() => setMode(id)}
                className={cn(
                  'inline-flex items-center gap-1.5 rounded-control px-3 py-1.5 text-[12px] font-medium transition',
                  mode === id
                    ? 'bg-accent text-white'
                    : 'border border-line-subtle text-ink-secondary hover:bg-elevated',
                )}
              >
                <Icon className="h-3.5 w-3.5" /> {label}
              </button>
            ))}
          </div>
        }
      />

      {mode === 'workspace' ? (
        <div className={cn('grid gap-4', expandedCanvas && activeArtifact ? 'grid-cols-1' : 'lg:grid-cols-12')}>
          {!(expandedCanvas && activeArtifact) ? (
            <AskAiChat
              projectId={pid}
              projectName={project.name}
              activeArtifact={activeArtifact}
              onArtifact={setActiveArtifact}
              onNewChat={() => setActiveArtifact(null)}
              className={cn(
                'h-[calc(100vh-230px)] min-h-[520px] overflow-hidden rounded-card border border-line-subtle',
                activeArtifact ? 'lg:col-span-5' : 'lg:col-span-12',
              )}
            />
          ) : null}

          {/* Right Pane: Interactive Dashboard / Artifact Canvas */}
          {activeArtifact ? (
            <div className={cn(expandedCanvas ? 'col-span-1' : 'lg:col-span-7')}>
              <DynamicArtifactCanvas
                artifact={activeArtifact}
                onSave={handleSave}
                onRefresh={activeArtifact.artifact_id ? handleRefresh : undefined}
                isSaving={saveArtifact.isPending}
                isRefreshing={refreshArtifact.isPending}
                expanded={expandedCanvas}
                onToggleExpand={() => setExpandedCanvas((v) => !v)}
              />
            </div>
          ) : null}
        </div>
      ) : mode === 'artifacts' ? (
        <div className="space-y-3">
          {artifactsQuery.isLoading ? (
            <LoadingSkeleton rows={4} />
          ) : (artifactsQuery.data?.artifacts.length ?? 0) === 0 ? (
            <EmptyState
              title="No saved AI artifacts yet"
              description="Ask AI to create a KPI dashboard, executive report, or 90-day plan, then click Save."
              actionLabel="Back to Ask AI"
              onAction={() => setMode('workspace')}
            />
          ) : (
            <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
              {artifactsQuery.data!.artifacts.map((art) => (
                <div key={art.artifact_id} className="flex flex-col justify-between rounded-card border border-line-subtle bg-surface p-4">
                  <div>
                    <div className="flex items-center justify-between text-[11px] text-ink-muted">
                      <span className="uppercase">{art.type} · v{art.version}</span>
                      <span>{new Date(art.updated_at).toLocaleDateString()}</span>
                    </div>
                    <h3 className="mt-1 text-[14px] font-semibold text-ink-primary">{art.title}</h3>
                    <p className="mt-1 line-clamp-2 text-[12px] text-ink-secondary">{art.spec.executive_summary}</p>
                  </div>
                  <div className="mt-3 flex items-center justify-between border-t border-line-subtle pt-2.5">
                    <button
                      type="button"
                      onClick={() => {
                        setActiveArtifact(art.spec);
                        setMode('workspace');
                      }}
                      className="inline-flex items-center gap-1 text-[12px] font-medium text-accent hover:underline"
                    >
                      <FolderKanban className="h-3.5 w-3.5" /> Open in Canvas
                    </button>
                    <button
                      type="button"
                      onClick={() => deleteArtifact.mutate(art.artifact_id)}
                      className="text-ink-muted hover:text-rose-500"
                      title="Delete artifact"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      ) : mode === 'agents' ? (
        <AgentDelegationPanel projectId={pid} />
      ) : (
        <OperationsAndMonitoringPanel projectId={pid} />
      )}
    </div>
  );
}
