import { useEffect } from 'react';
import { ChevronDown, ChevronRight, FolderPlus, PanelLeftClose, PanelLeftOpen, Sparkles } from 'lucide-react';
import { Link, useLocation } from 'react-router-dom';
import { toLogicalPath, toProjectPath } from '@/app/projectScope';
import { useActiveProject } from '@/stores/projectStore';
import { useUiStore } from '@/stores/uiStore';
import { cn } from '@/lib/cn';
import { APP_MODES, modeForPath, type AppMode } from './modes';
import { NAV_GROUPS, allGroupItems, type NavGroup, type NavItem, type NavSubgroup } from './navigation';

function isActive(logicalPath: string, to: string): boolean {
  const [path] = to.split(/[?#]/);
  return logicalPath === path || logicalPath.startsWith(`${path}/`);
}

function SectionLabel({ children, collapsed }: { children: string; collapsed: boolean }) {
  if (collapsed) return <li aria-hidden className="mx-2 my-2 h-px bg-line-subtle" />;
  return (
    <li className="px-2.5 pb-1 pt-3 font-mono text-[10px] font-medium uppercase tracking-[0.12em] text-ink-muted">
      {children}
    </li>
  );
}

function NavItemLink({ item, active, href }: { item: NavItem; active: boolean; href: (to: string) => string }) {
  return (
    <li>
      <Link
        to={href(item.to)}
        aria-current={active ? 'page' : undefined}
        className={cn(
          'flex items-center justify-between rounded-control px-2.5 py-1.5 text-[13px] transition-colors duration-micro',
          active ? 'bg-ink-primary font-medium text-surface' : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary',
        )}
      >
        <span className="truncate" title={item.label}>{item.label}</span>
        {item.badge ? (
          <span
            className={cn(
              'ml-2 rounded border px-1 font-mono text-[10px]',
              active ? 'border-transparent text-accent-lime' : 'border-line-subtle text-ink-muted',
            )}
          >
            {item.badge}
          </span>
        ) : null}
      </Link>
    </li>
  );
}

function NavSubgroupItem({
  groupId,
  subgroup,
  activeItem,
  href,
}: {
  groupId: string;
  subgroup: NavSubgroup;
  activeItem: NavItem | undefined;
  href: (to: string) => string;
}) {
  const key = `${groupId}:${subgroup.id}`;
  const stored = useUiStore((s) => s.expandedGroups[key]);
  const setGroupOpen = useUiStore((s) => s.setGroupOpen);
  const containsActive = Boolean(activeItem && subgroup.items.includes(activeItem));
  // Opening a page inside a sub-section opens it; after that the user's choice sticks.
  useEffect(() => {
    if (containsActive) setGroupOpen(key, true);
  }, [containsActive, activeItem, key, setGroupOpen]);
  const isOpen = stored ?? containsActive;

  return (
    <li>
      <button
        type="button"
        onClick={() => setGroupOpen(key, !isOpen)}
        aria-expanded={isOpen}
        className={cn(
          'flex w-full items-center gap-1.5 rounded-control px-2.5 py-1.5 text-left text-[11.5px] font-semibold uppercase tracking-[0.06em] transition-colors duration-micro',
          containsActive ? 'text-ink-primary' : 'text-ink-muted hover:bg-elevated hover:text-ink-primary',
        )}
      >
        {isOpen ? (
          <ChevronDown className="h-3 w-3 shrink-0" />
        ) : (
          <ChevronRight className="h-3 w-3 shrink-0" />
        )}
        <span className="flex-1 truncate">{subgroup.label}</span>
        <span className="font-mono text-[10px] font-normal text-ink-muted">{subgroup.items.length}</span>
      </button>
      {isOpen ? (
        <ul className="mb-1 ml-[13px] mt-0.5 space-y-0.5 border-l border-line-subtle pl-2">
          {subgroup.items.map((item) => (
            <NavItemLink key={item.to} item={item} active={item === activeItem} href={href} />
          ))}
        </ul>
      ) : null}
    </li>
  );
}

function NavGroupItem({
  group,
  logicalPath,
  collapsed,
  href,
}: {
  group: NavGroup;
  logicalPath: string;
  collapsed: boolean;
  href: (to: string) => string;
}) {
  const expandedGroups = useUiStore((s) => s.expandedGroups);
  const setGroupOpen = useUiStore((s) => s.setGroupOpen);
  const Icon = group.icon;
  // The most specific matching item is the active one (/dashboard/alerts over /dashboard).
  const activeItem = allGroupItems(group)
    .filter((i) => isActive(logicalPath, i.to))
    .sort((a, b) => b.to.length - a.to.length)[0];
  const isGroupActive = Boolean(activeItem) || logicalPath === group.entry;
  const isOpen = expandedGroups[group.id] ?? isGroupActive;

  if (collapsed) {
    return (
      <li>
        <Link
          to={href(group.entry)}
          title={group.label}
          aria-label={group.label}
          aria-current={isGroupActive ? 'page' : undefined}
          className={cn(
            'flex h-9 w-full items-center justify-center rounded-control transition-colors duration-micro',
            isGroupActive ? 'bg-accent-soft text-accent' : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary',
          )}
        >
          <Icon className="h-4 w-4" strokeWidth={1.6} />
        </Link>
      </li>
    );
  }

  return (
    <li>
      <button
        type="button"
        onClick={() => setGroupOpen(group.id, !isOpen)}
        aria-expanded={isOpen}
        className={cn(
          'flex w-full items-center justify-between rounded-control px-2.5 py-1.5 text-[13px] font-medium transition-colors duration-micro',
          isGroupActive ? 'text-ink-primary' : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary',
        )}
      >
        <span className="flex items-center gap-2.5 truncate">
          <Icon className={cn('h-4 w-4 shrink-0', isGroupActive ? 'text-accent' : 'text-ink-muted')} strokeWidth={1.6} />
          <span className="truncate">{group.label}</span>
        </span>
        {isOpen ? (
          <ChevronDown className="h-3.5 w-3.5 shrink-0 text-ink-muted" />
        ) : (
          <ChevronRight className="h-3.5 w-3.5 shrink-0 text-ink-muted" />
        )}
      </button>
      {isOpen ? (
        <ul className="mt-0.5 space-y-0.5 pl-7 pr-1">
          {group.items.map((item) => (
            <NavItemLink key={item.to} item={item} active={item === activeItem} href={href} />
          ))}
          {group.subgroups?.map((sub) => (
            <NavSubgroupItem key={sub.id} groupId={group.id} subgroup={sub} activeItem={activeItem} href={href} />
          ))}
        </ul>
      ) : null}
    </li>
  );
}

function ModeSwitch({ mode, collapsed, href }: { mode: AppMode; collapsed: boolean; href: (to: string) => string }) {
  return (
    <div
      role="group"
      aria-label="Mode"
      className={cn(
        'mx-2 mt-2 flex gap-0.5 rounded-control border border-line-subtle bg-canvas p-0.5',
        collapsed && 'flex-col',
      )}
    >
      {APP_MODES.map(({ id, label, entry, icon: Icon, hint }) => (
        <Link
          key={id}
          to={href(entry)}
          title={`${label}: ${hint}`}
          aria-label={`${label} mode`}
          aria-current={mode === id ? 'true' : undefined}
          className={cn(
            'flex flex-1 items-center justify-center gap-1 rounded px-1 py-1.5 text-[12px] font-medium transition-colors duration-micro',
            mode === id ? 'bg-accent text-white' : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary',
          )}
        >
          <Icon className="h-3.5 w-3.5 shrink-0" strokeWidth={1.8} />
          {!collapsed ? label : null}
        </Link>
      ))}
    </div>
  );
}

export function Sidebar({ isStaff }: { isStaff: boolean }) {
  const { pathname } = useLocation();
  const collapsed = useUiStore((s) => s.sidebarCollapsed);
  const toggleSidebar = useUiStore((s) => s.toggleSidebar);
  const { project, isLoading } = useActiveProject();

  const logicalPath = toLogicalPath(pathname);
  const visible = NAV_GROUPS.filter((g) => !g.staffOnly || isStaff);
  const pathMode = modeForPath(logicalPath);
  const storedMode = useUiStore((s) => s.appMode);
  const setAppMode = useUiStore((s) => s.setAppMode);
  const mode = pathMode ?? storedMode;
  useEffect(() => {
    if (pathMode) setAppMode(pathMode);
  }, [pathMode, setAppMode]);
  const projectGroups = visible.filter((g) => g.scope === 'project' && (!g.mode || g.mode === mode));
  const workspaceGroups = visible.filter((g) => g.scope === 'workspace');
  const projectHref = (to: string) => toProjectPath(to, project?.project_id);
  const workspaceHref = (to: string) => to;

  return (
    <aside
      aria-label="Primary navigation"
      className={cn(
        'flex h-full shrink-0 flex-col border-r border-line-subtle bg-sidebar transition-[width] duration-drawer',
        collapsed ? 'w-[60px]' : 'w-[248px]',
      )}
    >
      <div className="flex h-14 items-center justify-between border-b border-line-subtle px-3">
        <Link
          to="/"
          aria-label="Dristik home"
          className={cn('flex items-center gap-2.5 text-ink-primary', collapsed && 'mx-auto')}
        >
          <span
            aria-hidden
            className="flex h-[25px] w-[25px] -rotate-[25deg] items-center justify-center gap-[2px] rounded-full border-[1.5px] border-ink-primary"
          >
            <i className="block h-[11px] w-[2px] bg-accent" />
            <i className="block h-[15px] w-[2px] bg-accent" />
            <i className="block h-[7px] w-[2px] bg-accent" />
          </span>
          {!collapsed ? (
            <span className="font-display text-[15px] font-extrabold tracking-[0.14em]">
              DRISTIK<span className="text-accent-rust">.</span>
            </span>
          ) : null}
        </Link>
        {!collapsed ? (
          <button
            type="button"
            onClick={toggleSidebar}
            aria-label="Collapse sidebar"
            className="rounded-control p-1.5 text-ink-muted transition-colors duration-micro hover:bg-elevated hover:text-ink-primary"
          >
            <PanelLeftClose className="h-4 w-4" strokeWidth={1.6} />
          </button>
        ) : null}
      </div>

      {project ? <ModeSwitch mode={mode} collapsed={collapsed} href={projectHref} /> : null}

      <nav className="flex-1 overflow-y-auto px-2 pb-3 pt-2">
        <ul className="space-y-1">
          {project ? (
            <li>
              <Link
                to={projectHref('/ask-ai')}
                title="Ask AI"
                aria-label="Ask AI"
                aria-current={logicalPath === '/ask-ai' ? 'page' : undefined}
                className={cn(
                  'flex items-center gap-2.5 rounded-control px-2.5 py-2 text-[13px] font-medium transition-colors duration-micro',
                  collapsed && 'justify-center px-0',
                  logicalPath === '/ask-ai'
                    ? 'bg-ink-primary text-surface'
                    : 'text-ink-primary hover:bg-elevated',
                )}
              >
                <Sparkles
                  className={cn('h-4 w-4 shrink-0', logicalPath === '/ask-ai' ? 'text-accent-lime' : 'text-accent')}
                  strokeWidth={1.6}
                />
                {!collapsed ? 'Ask AI' : null}
              </Link>
            </li>
          ) : null}
          <SectionLabel collapsed={collapsed}>{project ? `Project · ${project.name}` : 'Project'}</SectionLabel>
          {project ? (
            projectGroups.map((group) => (
              <NavGroupItem key={group.id} group={group} logicalPath={logicalPath} collapsed={collapsed} href={projectHref} />
            ))
          ) : !isLoading ? (
            <li>
              <Link
                to="/projects?new=1"
                title="Create a project"
                className={cn(
                  'flex items-center gap-2.5 rounded-control border border-dashed border-line-strong px-2.5 py-2 text-[13px] text-ink-secondary hover:bg-elevated hover:text-ink-primary',
                  collapsed && 'justify-center px-0',
                )}
              >
                <FolderPlus className="h-4 w-4 shrink-0 text-accent" strokeWidth={1.6} />
                {!collapsed ? <span>Create your first project</span> : null}
              </Link>
            </li>
          ) : null}

          <SectionLabel collapsed={collapsed}>Workspace</SectionLabel>
          {workspaceGroups.map((group) => (
            <NavGroupItem key={group.id} group={group} logicalPath={logicalPath} collapsed={collapsed} href={workspaceHref} />
          ))}
        </ul>
      </nav>

      {collapsed ? (
        <div className="border-t border-line-subtle p-2">
          <button
            type="button"
            onClick={toggleSidebar}
            aria-label="Expand sidebar"
            className="flex h-9 w-full items-center justify-center rounded-control text-ink-muted hover:bg-elevated hover:text-ink-primary"
          >
            <PanelLeftOpen className="h-4 w-4" strokeWidth={1.6} />
          </button>
        </div>
      ) : null}
    </aside>
  );
}
