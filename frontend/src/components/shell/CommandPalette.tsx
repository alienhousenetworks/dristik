import { useEffect, useMemo, useState } from 'react';
import * as Dialog from '@radix-ui/react-dialog';
import { Search } from 'lucide-react';
import { useNavigate } from '@/lib/projectRouting';
import { toProjectPath } from '@/app/projectScope';
import { useActiveProject } from '@/stores/projectStore';
import { NAV_GROUPS, allGroupItems } from './navigation';
import { useUiStore } from '@/stores/uiStore';

export function CommandPalette({ isStaff }: { isStaff: boolean }) {
  const open = useUiStore((s) => s.commandPaletteOpen);
  const setOpen = useUiStore((s) => s.setCommandPaletteOpen);
  const [query, setQuery] = useState('');
  const navigate = useNavigate();
  const { project } = useActiveProject();

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setOpen(!open);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, setOpen]);

  const routes = useMemo(() => {
    const all = NAV_GROUPS.filter((g) => (!g.staffOnly || isStaff) && (g.scope === 'workspace' || project)).flatMap((g) =>
      allGroupItems(g).map((item) => ({
        group: g.scope === 'project' && project ? `${project.name} · ${g.label}` : g.label,
        label: item.label,
        to: g.scope === 'project' ? toProjectPath(item.to, project?.project_id) : item.to,
      })),
    );
    if (project) all.unshift({ group: project.name, label: 'Ask AI', to: toProjectPath('/ask-ai', project.project_id) });
    const q = query.trim().toLowerCase();
    if (!q) return all.slice(0, 14);
    return all.filter(
      (r) =>
        r.label.toLowerCase().includes(q) ||
        r.group.toLowerCase().includes(q) ||
        r.to.toLowerCase().includes(q),
    );
  }, [isStaff, query, project]);

  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/30" />
        <Dialog.Content
          aria-describedby={undefined}
          className="fixed left-1/2 top-[16%] z-50 w-[92vw] max-w-xl -translate-x-1/2 overflow-hidden rounded-card border border-line-subtle bg-surface shadow-[var(--shadow-popover)]"
        >
          <Dialog.Title className="sr-only">Command palette</Dialog.Title>
          <div className="flex items-center gap-2 border-b border-line-subtle px-4 py-3">
            <Search className="h-4 w-4 text-ink-muted" />
            <input
              autoFocus
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Navigate routes (searches route index & loaded data only)…"
              className="w-full bg-transparent text-[14px] text-ink-primary placeholder:text-ink-muted focus:outline-none focus:shadow-none"
            />
          </div>
          <div className="max-h-80 overflow-y-auto p-2">
            {routes.length === 0 ? (
              <div className="px-3 py-6 text-center text-[13px] text-ink-muted">
                No matching routes in loaded index.
              </div>
            ) : (
              <ul className="space-y-0.5">
                {routes.map((r) => (
                  <li key={r.to}>
                    <button
                      type="button"
                      onClick={() => {
                        setOpen(false);
                        setQuery('');
                        navigate(r.to);
                      }}
                      className="flex w-full items-center justify-between rounded-control px-3 py-2 text-left text-[13px] text-ink-primary hover:bg-elevated"
                    >
                      <span>{r.label}</span>
                      <span className="font-mono text-[11px] text-ink-muted">{r.to}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
          <div className="border-t border-line-subtle bg-elevated px-4 py-2 text-[11px] text-ink-muted">
            Scope: Route definitions and loaded client data only (no server global-search endpoint).
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
