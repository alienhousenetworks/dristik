import { Command, Contrast, LogOut, Moon, Rows3, Sparkles, Sun } from 'lucide-react';
import type { ThemeMode, UserIdentity } from '@/api/types';
import { Link } from '@/lib/projectRouting';
import { useUiStore } from '@/stores/uiStore';
import { AuditSelector } from './AuditSelector';
import { MarketSelector, ProjectSwitcher, UniversalSearch } from './ProjectBar';

const NEXT_THEME: Record<ThemeMode, ThemeMode> = {
  light: 'dark',
  dark: 'high-contrast',
  'high-contrast': 'light',
};

export function TopBar({
  user,
  onLogout,
}: {
  user: UserIdentity | null;
  onLogout: () => void;
}) {
  const theme = useUiStore((s) => s.theme);
  const density = useUiStore((s) => s.density);
  const setTheme = useUiStore((s) => s.setTheme);
  const setDensity = useUiStore((s) => s.setDensity);
  const setCommandPaletteOpen = useUiStore((s) => s.setCommandPaletteOpen);

  return (
    <header className="flex h-14 shrink-0 items-center justify-between gap-4 border-b border-line-subtle bg-canvas/90 px-4 backdrop-blur-sm lg:px-6">
      <div className="flex min-w-0 flex-1 items-center gap-2">
        <ProjectSwitcher />
        <MarketSelector />
        <UniversalSearch />
        <div className="hidden min-w-0 items-center gap-2 xl:flex">
          <span className="shrink-0 font-mono text-[10px] font-medium uppercase tracking-[0.1em] text-ink-muted">
            Audit
          </span>
          <AuditSelector />
        </div>
        <button
          type="button"
          onClick={() => setCommandPaletteOpen(true)}
          title="Jump to a page (⌘K)"
          aria-label="Open command palette"
          className="hidden items-center gap-1 rounded-control border border-line-subtle bg-elevated px-2 py-1.5 text-ink-muted transition-colors duration-micro hover:border-line-strong hover:text-ink-secondary lg:flex"
        >
          <Command className="h-3 w-3" />
          <span className="font-mono text-[10px]">K</span>
        </button>
      </div>

      <div className="flex items-center gap-2">
        <Link
          to="/ask-ai"
          className="inline-flex items-center gap-1.5 rounded-control bg-ink-primary px-3 py-1.5 text-[12px] font-medium text-surface transition-colors duration-micro hover:bg-accent"
        >
          <Sparkles className="h-3.5 w-3.5 text-accent-lime" />
          <span className="hidden sm:inline">Ask AI</span>
        </Link>
        <button
          type="button"
          onClick={() => setDensity(density === 'comfortable' ? 'compact' : 'comfortable')}
          title={`Density: ${density}`}
          className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[12px] font-medium text-ink-secondary hover:bg-elevated hover:text-ink-primary"
        >
          <Rows3 className="h-3.5 w-3.5" />
          <span className="hidden sm:inline capitalize">{density}</span>
        </button>

        <button
          type="button"
          onClick={() => setTheme(NEXT_THEME[theme])}
          title={`Theme: ${theme}`}
          aria-label={`Switch theme (current: ${theme})`}
          className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[12px] font-medium text-ink-secondary hover:bg-elevated hover:text-ink-primary"
        >
          {theme === 'light' ? (
            <Sun className="h-3.5 w-3.5" />
          ) : theme === 'dark' ? (
            <Moon className="h-3.5 w-3.5" />
          ) : (
            <Contrast className="h-3.5 w-3.5" />
          )}
          <span className="hidden md:inline capitalize">{theme}</span>
        </button>

        {user ? (
          <div className="flex items-center gap-2 border-l border-line-subtle pl-3">
            <Link
              to="/account/security"
              title="Account and sign-in methods"
              className="hidden rounded-control px-1 text-right leading-tight hover:bg-elevated sm:block"
            >
              <div className="text-[12px] font-medium text-ink-primary">
                {user.full_name || user.email}
              </div>
              <div className="text-[11px] text-ink-muted">
                {user.organization_name || user.org_name || user.role || 'Member'}
              </div>
            </Link>
            <button
              type="button"
              onClick={onLogout}
              title="Sign out"
              aria-label="Sign out"
              className="rounded-control border border-line-subtle p-1.5 text-ink-secondary hover:bg-elevated hover:text-ink-primary"
            >
              <LogOut className="h-3.5 w-3.5" />
            </button>
          </div>
        ) : null}
      </div>
    </header>
  );
}
