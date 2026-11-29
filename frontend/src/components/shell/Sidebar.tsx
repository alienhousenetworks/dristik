import { ChevronDown, ChevronRight, PanelLeftClose, PanelLeftOpen } from 'lucide-react';
import { Link, useLocation } from 'react-router-dom';
import { NAV_GROUPS } from './navigation';
import { useUiStore } from '@/stores/uiStore';
import { cn } from '@/lib/cn';

export function Sidebar({ isStaff }: { isStaff: boolean }) {
  const { pathname } = useLocation();
  const collapsed = useUiStore((s) => s.sidebarCollapsed);
  const expandedGroups = useUiStore((s) => s.expandedGroups);
  const toggleSidebar = useUiStore((s) => s.toggleSidebar);
  const toggleGroup = useUiStore((s) => s.toggleGroup);

  const visibleGroups = NAV_GROUPS.filter((g) => !g.staffOnly || isStaff);

  return (
    <aside
      aria-label="Primary navigation"
      className={cn(
        'flex h-full shrink-0 flex-col border-r border-line-subtle bg-sidebar transition-[width] duration-drawer',
        collapsed ? 'w-[60px]' : 'w-[248px]',
      )}
    >
      <div className="flex h-14 items-center justify-between border-b border-line-subtle px-3">
        {!collapsed ? (
          <Link to="/dashboard" className="flex items-center gap-2 text-ink-primary">
            <span className="flex h-7 w-7 items-center justify-center rounded-[8px] bg-accent text-[13px] font-bold text-white">
              D
            </span>
            <div className="leading-tight">
              <div className="text-[14px] font-semibold tracking-tight">DRISTIK</div>
              <div className="text-[10px] font-medium uppercase tracking-wider text-ink-muted">
                Enterprise Intelligence
              </div>
            </div>
          </Link>
        ) : (
          <Link
            to="/dashboard"
            aria-label="Dristik Home"
            className="mx-auto flex h-7 w-7 items-center justify-center rounded-[8px] bg-accent text-[13px] font-bold text-white"
          >
            D
          </Link>
        )}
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

      <nav className="flex-1 overflow-y-auto px-2 py-3">
        <ul className="space-y-1">
          {visibleGroups.map((group) => {
            const Icon = group.icon;
            const isGroupActive =
              pathname === group.entry ||
              group.items.some((i) => pathname === i.to || pathname.startsWith(`${i.to}/`));
            const isOpen = expandedGroups[group.id] ?? isGroupActive;

            if (collapsed) {
              return (
                <li key={group.id}>
                  <Link
                    to={group.entry}
                    title={group.label}
                    aria-label={group.label}
                    className={cn(
                      'flex h-9 w-full items-center justify-center rounded-control transition-colors duration-micro',
                      isGroupActive
                        ? 'bg-accent-soft text-accent'
                        : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary',
                    )}
                  >
                    <Icon className="h-4 w-4" strokeWidth={1.6} />
                  </Link>
                </li>
              );
            }

            return (
              <li key={group.id}>
                <button
                  type="button"
                  onClick={() => toggleGroup(group.id)}
                  aria-expanded={isOpen}
                  className={cn(
                    'flex w-full items-center justify-between rounded-control px-2.5 py-1.5 text-[13px] font-medium transition-colors duration-micro',
                    isGroupActive
                      ? 'text-ink-primary'
                      : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary',
                  )}
                >
                  <span className="flex items-center gap-2.5 truncate">
                    <Icon
                      className={cn('h-4 w-4 shrink-0', isGroupActive ? 'text-accent' : 'text-ink-muted')}
                      strokeWidth={1.6}
                    />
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
                    {group.items.map((item) => {
                      const active = pathname === item.to;
                      return (
                        <li key={item.to}>
                          <Link
                            to={item.to}
                            className={cn(
                              'relative flex items-center justify-between rounded-[7px] px-2.5 py-1.5 text-[13px] transition-colors duration-micro',
                              active
                                ? 'bg-accent-soft font-medium text-accent'
                                : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary',
                            )}
                          >
                            {active ? (
                              <span
                                aria-hidden="true"
                                className="absolute left-0 top-1.5 bottom-1.5 w-[2.5px] rounded-full bg-accent"
                              />
                            ) : null}
                            <span className="truncate">{item.label}</span>
                          </Link>
                        </li>
                      );
                    })}
                  </ul>
                ) : null}
              </li>
            );
          })}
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
