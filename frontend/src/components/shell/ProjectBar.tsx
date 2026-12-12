import { useEffect, useMemo, useRef, useState } from 'react';
import * as DropdownMenu from '@radix-ui/react-dropdown-menu';
import { Check, ChevronDown, FolderKanban, Globe2, Loader2, Plus, Search, Settings2 } from 'lucide-react';
import { useLocation } from 'react-router-dom';
import { useNavigate } from '@/lib/projectRouting';
import { switchProjectUrl, toProjectPath, PROJECT_HOME } from '@/app/projectScope';
import { cn } from '@/lib/cn';
import { useMarketCatalogue, useUniversalSearch, type SearchResult } from '@/features/projects/api';
import { useActiveProject, useProjectStore } from '@/stores/projectStore';

export function ProjectSwitcher() {
  const navigate = useNavigate();
  const { pathname, search } = useLocation();
  const { project, projects, isLoading } = useActiveProject();

  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger asChild>
        <button
          type="button"
          className="inline-flex max-w-[220px] items-center gap-1.5 rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[12px] font-medium text-ink-primary hover:bg-elevated"
          aria-label="Switch project"
        >
          <FolderKanban className="h-3.5 w-3.5 shrink-0 text-ink-muted" />
          <span className="truncate">
            {isLoading ? 'Loading…' : project ? project.primary_domain : 'No project'}
          </span>
          <ChevronDown className="h-3 w-3 shrink-0 text-ink-muted" />
        </button>
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content
          align="start"
          sideOffset={6}
          className="z-50 min-w-[260px] rounded-card border border-line-subtle bg-surface p-1 shadow-[var(--shadow-popover)]"
        >
          <DropdownMenu.Label className="px-2 py-1.5 text-[11px] font-medium uppercase tracking-wide text-ink-muted">
            Projects
          </DropdownMenu.Label>
          {projects.length === 0 ? (
            <div className="px-2 py-2 text-[12px] text-ink-muted">No projects yet.</div>
          ) : (
            projects.map((p) => (
              <DropdownMenu.Item
                key={p.project_id}
                onSelect={() => navigate(switchProjectUrl(`${pathname}${search}`, p.project_id))}
                className="flex cursor-pointer items-center justify-between gap-2 rounded-control px-2 py-1.5 text-[13px] text-ink-primary outline-none data-[highlighted]:bg-elevated"
              >
                <span className="min-w-0">
                  <span className="block truncate">{p.name}</span>
                  <span className="block truncate text-[11px] text-ink-muted">
                    {p.primary_domain}
                    {p.is_default ? ' · default' : ''}
                  </span>
                </span>
                {project?.project_id === p.project_id ? <Check className="h-3.5 w-3.5 text-accent" /> : null}
              </DropdownMenu.Item>
            ))
          )}
          <DropdownMenu.Separator className="my-1 h-px bg-line-subtle" />
          <DropdownMenu.Item
            onSelect={() => navigate('/projects?new=1')}
            className="flex cursor-pointer items-center gap-2 rounded-control px-2 py-1.5 text-[13px] text-ink-primary outline-none data-[highlighted]:bg-elevated"
          >
            <Plus className="h-3.5 w-3.5" /> New project
          </DropdownMenu.Item>
          {project ? (
            <DropdownMenu.Item
              onSelect={() => navigate(toProjectPath('/settings', project.project_id))}
              className="flex cursor-pointer items-center gap-2 rounded-control px-2 py-1.5 text-[13px] text-ink-primary outline-none data-[highlighted]:bg-elevated"
            >
              <Settings2 className="h-3.5 w-3.5" /> Project settings
            </DropdownMenu.Item>
          ) : null}
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}

export function MarketSelector() {
  const { project, marketCountry } = useActiveProject();
  const setCountry = useProjectStore((s) => s.setMarketCountry);
  const { data } = useMarketCatalogue();
  const projectCountries = useMemo(() => new Set(project?.markets.map((m) => m.country) ?? []), [project]);
  const countries = data?.countries ?? [];
  const ordered = [
    ...countries.filter((c) => projectCountries.has(c.code)),
    ...countries.filter((c) => !projectCountries.has(c.code)),
  ];

  return (
    <label className="inline-flex items-center gap-1 rounded-control border border-line-subtle bg-surface px-2 py-1 text-[12px] text-ink-secondary">
      <Globe2 className="h-3.5 w-3.5 text-ink-muted" aria-hidden />
      <span className="sr-only">Market</span>
      <select
        value={marketCountry ?? ''}
        onChange={(e) => setCountry(e.target.value || null)}
        className="max-w-[120px] bg-transparent text-[12px] font-medium text-ink-primary focus:outline-none"
        aria-label="Market country"
      >
        {!marketCountry ? <option value="">Market</option> : null}
        {ordered.map((c) => (
          <option key={c.code} value={c.code}>
            {c.code} · {c.name}
            {projectCountries.has(c.code) ? ' ★' : ''}
          </option>
        ))}
      </select>
    </label>
  );
}

const TYPE_LABEL: Record<string, string> = {
  project: 'Project',
  competitor: 'Competitor',
  domain_overview: 'Domain',
  audit: 'Audit',
  create_project: 'Track',
  ai_visibility: 'AI',
  url_audit: 'URL',
  keyword_overview: 'Keyword',
  prompt_research: 'Prompts',
  topic_finder: 'Topics',
};

export function UniversalSearch() {
  const navigate = useNavigate();
  const { marketCountry } = useActiveProject();
  const [query, setQuery] = useState('');
  const [open, setOpen] = useState(false);
  const [cursor, setCursor] = useState(0);
  const [debounced, setDebounced] = useState('');
  const boxRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const t = window.setTimeout(() => setDebounced(query), 200);
    return () => window.clearTimeout(t);
  }, [query]);

  useEffect(() => {
    const onDown = (e: MouseEvent) => {
      if (boxRef.current && !boxRef.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, []);

  const { data, isFetching, error } = useUniversalSearch(debounced, marketCountry);
  const results: SearchResult[] = debounced.trim().length >= 2 ? data?.results ?? [] : [];

  const go = (r: SearchResult) => {
    if (r.type === 'project' && r.project_id) {
      navigate(toProjectPath(PROJECT_HOME, r.project_id));
    } else {
      navigate(r.route);
    }
    setOpen(false);
    setQuery('');
  };

  return (
    <div ref={boxRef} className="relative hidden w-full max-w-md md:block">
      <div className="flex items-center gap-2 rounded-control border border-line-subtle bg-elevated px-3 py-1.5 focus-within:border-line-strong">
        {isFetching ? (
          <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-ink-muted" />
        ) : (
          <Search className="h-3.5 w-3.5 shrink-0 text-ink-muted" />
        )}
        <input
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            setOpen(true);
            setCursor(0);
          }}
          onFocus={() => setOpen(true)}
          onKeyDown={(e) => {
            if (e.key === 'ArrowDown') {
              e.preventDefault();
              setCursor((c) => Math.min(c + 1, Math.max(results.length - 1, 0)));
            } else if (e.key === 'ArrowUp') {
              e.preventDefault();
              setCursor((c) => Math.max(c - 1, 0));
            } else if (e.key === 'Enter' && results[cursor]) {
              e.preventDefault();
              go(results[cursor]);
            } else if (e.key === 'Escape') {
              setOpen(false);
            }
          }}
          placeholder="Enter a domain, URL or keyword"
          className="w-full bg-transparent text-[13px] text-ink-primary placeholder:text-ink-muted focus:outline-none focus:shadow-none"
          aria-label="Search domains, URLs and keywords"
          role="combobox"
          aria-expanded={open && results.length > 0}
          aria-controls="universal-search-results"
        />
      </div>
      {open && debounced.trim().length >= 2 ? (
        <div
          id="universal-search-results"
          role="listbox"
          className="absolute left-0 right-0 top-full z-50 mt-1 overflow-hidden rounded-card border border-line-subtle bg-surface shadow-[var(--shadow-popover)]"
        >
          {error ? (
            <div className="px-3 py-3 text-[12px] text-status-failed">Search is unavailable right now.</div>
          ) : data?.classification.kind === 'invalid_domain' ? (
            <div className="px-3 py-3 text-[12px] text-ink-secondary">{data.classification.reason}</div>
          ) : results.length === 0 ? (
            <div className="px-3 py-3 text-[12px] text-ink-muted">{isFetching ? 'Searching…' : 'No matches.'}</div>
          ) : (
            <ul className="max-h-80 overflow-y-auto p-1">
              {results.map((r, i) => (
                <li key={`${r.type}-${r.route}`} role="option" aria-selected={i === cursor}>
                  <button
                    type="button"
                    onMouseEnter={() => setCursor(i)}
                    onClick={() => go(r)}
                    className={cn(
                      'flex w-full items-center gap-3 rounded-control px-2.5 py-2 text-left',
                      i === cursor ? 'bg-elevated' : '',
                    )}
                  >
                    <span className="w-16 shrink-0 rounded border border-line-subtle px-1 py-0.5 text-center text-[10px] font-semibold uppercase tracking-wide text-ink-muted">
                      {TYPE_LABEL[r.type] ?? r.type}
                    </span>
                    <span className="min-w-0">
                      <span className="block truncate text-[13px] text-ink-primary">{r.title}</span>
                      <span className="block truncate text-[11px] text-ink-muted">{r.subtitle}</span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          {data?.market ? (
            <div className="border-t border-line-subtle bg-elevated px-3 py-1.5 text-[11px] text-ink-muted">
              Market: {data.market}
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
