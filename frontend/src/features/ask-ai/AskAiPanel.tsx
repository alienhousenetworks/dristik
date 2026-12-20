import { useEffect } from 'react';
import { Maximize2, Sparkles, X } from 'lucide-react';
import { useLocation } from 'react-router-dom';
import { toLogicalPath } from '@/app/projectScope';
import { Link, useNavigate } from '@/lib/projectRouting';
import { useActiveProject } from '@/stores/projectStore';
import { AskAiChat } from './AskAiChat';
import { useAskAiStore } from './askAiStore';

/** Ask AI on every page: a button that opens the conversation beside whatever the user is looking at. */
export function AskAiPanel() {
  const { pathname, search } = useLocation();
  const navigate = useNavigate();
  const { project } = useActiveProject();
  const open = useAskAiStore((s) => s.panelOpen);
  const setOpen = useAskAiStore((s) => s.setPanelOpen);
  const resumeAfterConnect = useAskAiStore((s) => s.resumeAfterConnect);

  // Provider sign-in pages return to /integrations?connector=connected (or ?external=connected).
  useEffect(() => {
    const params = new URLSearchParams(search);
    const outcome = params.get('connector') ?? params.get('external');
    if (outcome) resumeAfterConnect(outcome === 'connected');
  }, [search, resumeAfterConnect]);

  if (toLogicalPath(pathname) === '/ask-ai') return null;

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="fixed bottom-5 right-5 z-30 inline-flex items-center gap-2 rounded-full bg-ink-primary px-4 py-3 text-[13px] font-medium text-surface shadow-[var(--shadow-popover)] hover:bg-accent"
      >
        <Sparkles className="h-4 w-4 text-accent-lime" />
        Ask AI
      </button>
    );
  }

  return (
    <aside
      aria-label="Ask AI"
      className="fixed inset-y-0 right-0 z-30 flex w-full flex-col border-l border-line-subtle bg-surface shadow-[var(--shadow-popover)] sm:w-[420px] min-[1900px]:static min-[1900px]:z-auto min-[1900px]:shrink-0 min-[1900px]:shadow-none"
    >
      <div className="flex h-14 shrink-0 items-center justify-between border-b border-line-subtle px-4">
        <span className="inline-flex items-center gap-2 text-[14px] font-semibold text-ink-primary">
          <Sparkles className="h-4 w-4 text-accent" /> Ask AI
        </span>
        <span className="flex items-center gap-1">
          <Link
            to="/ask-ai"
            title="Open full screen"
            aria-label="Open Ask AI full screen"
            className="rounded-control p-1.5 text-ink-muted hover:bg-elevated hover:text-ink-primary"
          >
            <Maximize2 className="h-4 w-4" />
          </Link>
          <button
            type="button"
            onClick={() => setOpen(false)}
            aria-label="Close Ask AI"
            className="rounded-control p-1.5 text-ink-muted hover:bg-elevated hover:text-ink-primary"
          >
            <X className="h-4 w-4" />
          </button>
        </span>
      </div>
      {project ? (
        <AskAiChat
          key={project.project_id}
          projectId={project.project_id}
          projectName={project.name}
          onArtifact={() => navigate('/ask-ai')}
          className="flex-1"
        />
      ) : (
        <p className="p-4 text-[13px] text-ink-secondary">
          Ask AI works on a project.{' '}
          <Link to="/projects?new=1" className="font-medium text-accent hover:underline">
            Create your first project
          </Link>{' '}
          to start.
        </p>
      )}
    </aside>
  );
}
