import { useEffect, useState } from 'react';
import { Archive, ArchiveRestore, ArrowRight, Plus, Star, Trash2, X } from 'lucide-react';
import { useParams, useSearchParams } from 'react-router-dom';
import { Link, useNavigate } from '@/lib/projectRouting';
import { PROJECT_HOME, toProjectPath } from '@/app/projectScope';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { cn } from '@/lib/cn';
import { useProjectStore } from '@/stores/projectStore';
import {
  useAddDomain,
  useAddMarket,
  useArchiveProject,
  useDefaultMarket,
  useMarketCatalogue,
  useProject,
  useProjectEvents,
  useProjects,
  useRemoveDomain,
  useRemoveMarket,
  useRestoreProject,
  useSetBrand,
  useSetCompetitors,
  useSetDefaultProject,
  useUpdateProject,
  type Project,
} from './api';
import { CreateProjectForm } from './CreateProjectForm';

const input = 'w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[13px]';
const primaryBtn =
  'rounded-control bg-accent px-3 py-1.5 text-[12px] font-medium text-white hover:bg-accent-hover disabled:opacity-60';
const ghostBtn = 'rounded-control border border-line-subtle px-3 py-1.5 text-[12px] text-ink-secondary hover:bg-elevated';

function Section({ title, description, children }: { title: string; description?: string; children: React.ReactNode }) {
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5">
      <h2 className="text-[15px] font-semibold text-ink-primary">{title}</h2>
      {description ? <p className="mt-0.5 text-[12px] text-ink-secondary">{description}</p> : null}
      <div className="mt-4">{children}</div>
    </section>
  );
}

function MutationError({ error }: { error: unknown }) {
  return error ? (
    <div className="mt-2">
      <ErrorState error={error} />
    </div>
  ) : null;
}

export function ProjectsListPage() {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const [showArchived, setShowArchived] = useState(false);
  const { data, isLoading, error, refetch } = useProjects(showArchived);
  const setActive = useProjectStore((s) => s.setActiveProject);
  const archive = useArchiveProject();
  const restore = useRestoreProject();
  const setDefault = useSetDefaultProject();
  const creating = params.get('new') === '1';

  return (
    <div className="space-y-5">
      <PageHeader
        title="Projects"
        description="Each project is one website with its competitors and markets. Every workspace reads from it."
        actions={
          <>
            <label className="inline-flex items-center gap-1.5 text-[12px] text-ink-secondary">
              <input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} />
              Show archived
            </label>
            <button type="button" className={primaryBtn} onClick={() => setParams({ new: '1' })}>
              <Plus className="mr-1 inline h-3.5 w-3.5" /> New project
            </button>
          </>
        }
      />
      {creating ? (
        <Section title="New project">
          <CreateProjectForm initialDomain={params.get('domain') ?? ''} />
          <button type="button" className={cn(ghostBtn, 'mt-3')} onClick={() => setParams({})}>
            Cancel
          </button>
        </Section>
      ) : null}
      {isLoading ? (
        <LoadingSkeleton rows={4} />
      ) : error ? (
        <ErrorState error={error} onRetry={() => void refetch()} />
      ) : (data?.projects.length ?? 0) === 0 ? (
        <EmptyState title="No projects yet" description="Create a project to start tracking a website." actionLabel="New project" onAction={() => setParams({ new: '1' })} />
      ) : (
        <div className="overflow-hidden rounded-card border border-line-subtle bg-surface">
          <table className="w-full text-[13px]">
            <thead className="bg-elevated text-left text-[11px] uppercase tracking-wide text-ink-muted">
              <tr>
                <th className="px-4 py-2 font-medium">Project</th>
                <th className="px-4 py-2 font-medium">Domains</th>
                <th className="px-4 py-2 font-medium">Competitors</th>
                <th className="px-4 py-2 font-medium">Markets</th>
                <th className="px-4 py-2 font-medium">Status</th>
                <th className="px-4 py-2" />
              </tr>
            </thead>
            <tbody>
              {data!.projects.map((p) => (
                <tr key={p.project_id} className="border-t border-line-subtle">
                  <td className="px-4 py-2.5">
                    <Link to={`/projects/${p.project_id}`} className="font-medium text-ink-primary hover:text-accent">
                      {p.name}
                    </Link>
                    <div className="text-[11px] text-ink-muted">
                      {p.primary_domain}
                      {p.is_default ? ' · default' : ''}
                    </div>
                  </td>
                  <td className="px-4 py-2.5 text-ink-secondary">{p.domains.length}</td>
                  <td className="px-4 py-2.5 text-ink-secondary">{p.competitors.length}</td>
                  <td className="px-4 py-2.5 text-ink-secondary">{p.markets.map((m) => m.country).join(', ')}</td>
                  <td className="px-4 py-2.5 text-ink-secondary">{p.status === 'ACTIVE' ? 'Active' : 'Archived'}</td>
                  <td className="px-4 py-2.5 text-right">
                    <div className="inline-flex gap-1.5">
                      {p.status === 'ACTIVE' ? (
                        <>
                          <button
                            type="button"
                            className={ghostBtn}
                            onClick={() => {
                              setActive(p.project_id);
                              navigate(toProjectPath(PROJECT_HOME, p.project_id));
                            }}
                          >
                            Open
                          </button>
                          {!p.is_default ? (
                            <button type="button" title="Make default" className={ghostBtn} onClick={() => setDefault.mutate(p.project_id)}>
                              <Star className="h-3.5 w-3.5" />
                            </button>
                          ) : null}
                          <button
                            type="button"
                            title="Archive"
                            className={ghostBtn}
                            onClick={() => {
                              if (window.confirm(`Archive ${p.primary_domain}? Its data is kept and it can be restored.`)) archive.mutate(p.project_id);
                            }}
                          >
                            <Archive className="h-3.5 w-3.5" />
                          </button>
                        </>
                      ) : (
                        <button type="button" className={ghostBtn} onClick={() => restore.mutate(p.project_id)}>
                          <ArchiveRestore className="mr-1 inline h-3.5 w-3.5" /> Restore
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <MutationError error={archive.error ?? restore.error ?? setDefault.error} />
    </div>
  );
}

function GeneralSection({ project }: { project: Project }) {
  const update = useUpdateProject(project.project_id);
  const [name, setName] = useState(project.name);
  useEffect(() => setName(project.name), [project.name]);
  return (
    <Section title="General">
      <form
        className="flex flex-wrap items-end gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          update.mutate({ name });
        }}
      >
        <label className="block min-w-[240px] flex-1">
          <span className="text-[12px] font-medium text-ink-secondary">Project name</span>
          <input value={name} onChange={(e) => setName(e.target.value)} className={cn(input, 'mt-1')} maxLength={120} />
        </label>
        <button type="submit" className={primaryBtn} disabled={update.isPending || name.trim() === project.name}>
          Save
        </button>
      </form>
      <MutationError error={update.error} />
    </Section>
  );
}

function DomainsSection({ project }: { project: Project }) {
  const add = useAddDomain(project.project_id);
  const remove = useRemoveDomain(project.project_id);
  const [host, setHost] = useState('');
  return (
    <Section title="Domains" description="The primary domain plus subdomains or other sites that belong to this project.">
      <ul className="divide-y divide-line-subtle rounded-control border border-line-subtle">
        {project.domains.map((d) => (
          <li key={d.domain_id} className="flex items-center justify-between px-3 py-2 text-[13px]">
            <span>
              <span className="font-medium text-ink-primary">{d.hostname}</span>
              <span className="ml-2 text-[11px] text-ink-muted">
                {d.role.toLowerCase()} ·{' '}
                {d.verification_status === 'VERIFIED' ? `verified via ${d.verification_method}` : 'ownership not verified'}
              </span>
            </span>
            {d.role !== 'PRIMARY' ? (
              <button type="button" aria-label={`Remove ${d.hostname}`} className="text-ink-muted hover:text-status-failed" onClick={() => remove.mutate(d.domain_id)}>
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            ) : null}
          </li>
        ))}
      </ul>
      <form
        className="mt-3 flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          add.mutate(host, { onSuccess: () => setHost('') });
        }}
      >
        <input value={host} onChange={(e) => setHost(e.target.value)} placeholder="blog.example.com" className={input} />
        <button type="submit" className={primaryBtn} disabled={!host.trim() || add.isPending}>
          Add
        </button>
      </form>
      <MutationError error={add.error ?? remove.error} />
    </Section>
  );
}

function CompetitorsSection({ project }: { project: Project }) {
  const save = useSetCompetitors(project.project_id);
  const [rows, setRows] = useState(project.competitors.map((c) => ({ domain: c.hostname, name: c.name })));
  const [draft, setDraft] = useState('');
  useEffect(() => setRows(project.competitors.map((c) => ({ domain: c.hostname, name: c.name }))), [project.competitors]);
  const dirty = JSON.stringify(rows) !== JSON.stringify(project.competitors.map((c) => ({ domain: c.hostname, name: c.name })));
  return (
    <Section
      title="Competitors"
      description="Shared by keyword gap, AI Choice Share, citation gap, traffic benchmarks and content gap. Up to 10."
    >
      <div className="flex flex-wrap gap-2">
        {rows.map((r) => (
          <span key={r.domain} className="inline-flex items-center gap-1 rounded-full border border-line-subtle bg-elevated px-2.5 py-1 text-[12px]">
            {r.domain}
            <button type="button" aria-label={`Remove ${r.domain}`} onClick={() => setRows(rows.filter((x) => x.domain !== r.domain))}>
              <X className="h-3 w-3 text-ink-muted hover:text-status-failed" />
            </button>
          </span>
        ))}
        {rows.length === 0 ? <span className="text-[12px] text-ink-muted">No competitors yet.</span> : null}
      </div>
      <div className="mt-3 flex gap-2">
        <input
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && draft.trim()) {
              e.preventDefault();
              setRows([...rows, { domain: draft.trim(), name: '' }]);
              setDraft('');
            }
          }}
          placeholder="competitor.com, then Enter"
          className={input}
          disabled={rows.length >= 10}
        />
        <button type="button" className={ghostBtn} disabled={!draft.trim() || rows.length >= 10} onClick={() => { setRows([...rows, { domain: draft.trim(), name: '' }]); setDraft(''); }}>
          Add
        </button>
        <button type="button" className={primaryBtn} disabled={!dirty || save.isPending} onClick={() => save.mutate(rows.map((r) => ({ domain: r.domain, name: r.name || undefined })))}>
          {save.isPending ? 'Saving…' : 'Save'}
        </button>
      </div>
      <MutationError error={save.error} />
    </Section>
  );
}

function MarketsSection({ project }: { project: Project }) {
  const { data: catalogue } = useMarketCatalogue();
  const add = useAddMarket(project.project_id);
  const makeDefault = useDefaultMarket(project.project_id);
  const remove = useRemoveMarket(project.project_id);
  const [country, setCountry] = useState('US');
  const [language, setLanguage] = useState('');
  const [device, setDevice] = useState('desktop');
  const [location, setLocation] = useState('');
  const name = (code: string) => catalogue?.countries.find((c) => c.code === code)?.name ?? code;
  return (
    <Section title="Markets" description="Country, language and device used for keyword data, rank tracking and AI prompts.">
      <ul className="divide-y divide-line-subtle rounded-control border border-line-subtle">
        {project.markets.map((m) => (
          <li key={m.market_id} className="flex items-center justify-between px-3 py-2 text-[13px]">
            <span>
              <span className="font-medium text-ink-primary">{name(m.country)}</span>
              <span className="ml-2 text-[11px] text-ink-muted">
                {m.language} · {m.device} · {m.search_engine}
                {m.location_name ? ` · ${m.location_name}` : ''} · location code {m.location_code}
              </span>
            </span>
            <span className="inline-flex items-center gap-2">
              {m.is_default ? (
                <span className="text-[11px] font-medium text-accent">Default</span>
              ) : (
                <>
                  <button type="button" className="text-[12px] text-accent" onClick={() => makeDefault.mutate(m.market_id)}>
                    Make default
                  </button>
                  <button type="button" aria-label="Remove market" className="text-ink-muted hover:text-status-failed" onClick={() => remove.mutate(m.market_id)}>
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </>
              )}
            </span>
          </li>
        ))}
      </ul>
      <form
        className="mt-3 grid gap-2 sm:grid-cols-5"
        onSubmit={(e) => {
          e.preventDefault();
          add.mutate({ country, language: language || undefined, device, location_name: location });
        }}
      >
        <select value={country} onChange={(e) => setCountry(e.target.value)} className={input} aria-label="Country">
          {(catalogue?.countries ?? []).map((c) => (
            <option key={c.code} value={c.code}>{c.name}</option>
          ))}
        </select>
        <select value={language} onChange={(e) => setLanguage(e.target.value)} className={input} aria-label="Language">
          <option value="">Default language</option>
          {(catalogue?.languages ?? []).map((l) => (
            <option key={l.code} value={l.code}>{l.name}</option>
          ))}
        </select>
        <select value={device} onChange={(e) => setDevice(e.target.value)} className={input} aria-label="Device">
          <option value="desktop">Desktop</option>
          <option value="mobile">Mobile</option>
        </select>
        <input value={location} onChange={(e) => setLocation(e.target.value)} placeholder="City (optional)" className={input} />
        <button type="submit" className={primaryBtn} disabled={add.isPending}>Add market</button>
      </form>
      <MutationError error={add.error ?? makeDefault.error ?? remove.error} />
    </Section>
  );
}

function BrandSection({ project }: { project: Project }) {
  const save = useSetBrand(project.project_id);
  const b = project.brand;
  const [brand, setBrand] = useState(b?.brand_name ?? '');
  const [aliases, setAliases] = useState((b?.aliases ?? []).join(', '));
  const [industry, setIndustry] = useState(b?.industry ?? '');
  const [focus, setFocus] = useState((b?.focus_areas ?? []).join(', '));
  const [description, setDescription] = useState(b?.description ?? '');
  const split = (s: string) => s.split(',').map((x) => x.trim()).filter(Boolean);
  return (
    <Section
      title="Brand profile"
      description="AI answers are matched against the brand name and aliases. Focus areas seed prompt and keyword research."
    >
      <form
        className="grid gap-3 sm:grid-cols-2"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate({ brand_name: brand, aliases: split(aliases), industry, focus_areas: split(focus), description });
        }}
      >
        <label className="block">
          <span className="text-[12px] font-medium text-ink-secondary">Brand name</span>
          <input required value={brand} onChange={(e) => setBrand(e.target.value)} className={cn(input, 'mt-1')} />
        </label>
        <label className="block">
          <span className="text-[12px] font-medium text-ink-secondary">Aliases (comma separated)</span>
          <input value={aliases} onChange={(e) => setAliases(e.target.value)} className={cn(input, 'mt-1')} />
        </label>
        <label className="block">
          <span className="text-[12px] font-medium text-ink-secondary">Industry</span>
          <input value={industry} onChange={(e) => setIndustry(e.target.value)} className={cn(input, 'mt-1')} />
        </label>
        <label className="block">
          <span className="text-[12px] font-medium text-ink-secondary">Focus areas (comma separated)</span>
          <input value={focus} onChange={(e) => setFocus(e.target.value)} placeholder="crm software, sales automation" className={cn(input, 'mt-1')} />
        </label>
        <label className="block sm:col-span-2">
          <span className="text-[12px] font-medium text-ink-secondary">Description</span>
          <textarea value={description} onChange={(e) => setDescription(e.target.value)} rows={3} maxLength={1000} className={cn(input, 'mt-1')} />
        </label>
        <div>
          <button type="submit" className={primaryBtn} disabled={save.isPending || !brand.trim()}>
            {save.isPending ? 'Saving…' : 'Save brand'}
          </button>
        </div>
      </form>
      <MutationError error={save.error} />
    </Section>
  );
}

function ActivitySection({ projectId }: { projectId: string }) {
  const { data, isLoading } = useProjectEvents(projectId);
  return (
    <Section title="Activity" description="Every change to this project, newest first.">
      {isLoading ? (
        <LoadingSkeleton rows={2} />
      ) : (
        <ul className="space-y-1.5 text-[12px]">
          {(data?.events ?? []).map((e) => (
            <li key={e.event_id} className="flex justify-between gap-3">
              <span className="font-mono text-ink-primary">{e.action}</span>
              <span className="text-ink-muted">{new Date(e.created_at).toLocaleString()}</span>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

export function ProjectSettingsPage() {
  const params = useParams<{ id?: string; projectId?: string }>();
  const [searchParams] = useSearchParams();
  const isSetup = searchParams.get('setup') === '1';
  const id = params.projectId ?? params.id;
  const { data: project, isLoading, error, refetch } = useProject(id);
  if (isLoading) return <LoadingSkeleton rows={6} />;
  if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
  if (!project) return null;
  const dashboardPath = toProjectPath(PROJECT_HOME, project.project_id);
  return (
    <div className="space-y-5">
      <PageHeader
        title={project.name}
        description={`${project.primary_domain} · ${project.status === 'ACTIVE' ? 'active' : 'archived'} project`}
        actions={
          <>
            <Link to="/projects" className={ghostBtn}>All projects</Link>
            <Link to={dashboardPath} className={cn(primaryBtn, 'inline-flex items-center gap-1.5')}>
              {isSetup ? 'Next: Go to Dashboard' : 'Go to Dashboard'}
              <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </>
        }
      />
      {isSetup ? (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-accent/30 bg-accent/5 px-4 py-3 text-[13px] text-ink-primary">
          <span>
            <strong>Step 2 of 2:</strong> Fill in your brand profile, competitors, markets, and domains below, then continue to the dashboard to run audits, view detailed reports, fixes, trends, and analysis.
          </span>
          <Link to={dashboardPath} className={cn(primaryBtn, 'inline-flex items-center gap-1.5 shrink-0')}>
            Next: Go to Dashboard
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </div>
      ) : null}
      <GeneralSection project={project} />
      <BrandSection project={project} />
      <CompetitorsSection project={project} />
      <MarketsSection project={project} />
      <DomainsSection project={project} />
      <div className="flex items-center justify-between rounded-card border border-line-subtle bg-surface px-5 py-4">
        <div className="text-[13px] text-ink-secondary">
          Ready to run audits, inspect detailed reports, track fixes, trends, and analysis?
        </div>
        <Link to={dashboardPath} className={cn(primaryBtn, 'inline-flex items-center gap-1.5 px-4 py-2 text-[13px]')}>
          {isSetup ? 'Next: Go to Dashboard' : 'Go to Dashboard'}
          <ArrowRight className="h-4 w-4" />
        </Link>
      </div>
      <ActivitySection projectId={project.project_id} />
    </div>
  );
}
