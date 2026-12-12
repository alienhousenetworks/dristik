import { useState } from 'react';
import { Link, useNavigate } from '@/lib/projectRouting';
import { Megaphone } from 'lucide-react';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { MeasurementBadge } from '@/components/measurement/MetricCard';
import type { MeasurementStatus } from '@/components/measurement/types';
import { cn } from '@/lib/cn';
import { useActiveProject } from '@/stores/projectStore';
import { useAddProspects, usePrProspects, usePrProspectsWithLinks, type PrProspect } from '@/features/projects/api';

const SOURCE_LABEL: Record<string, string> = { ai_overview: 'AI Overview', ai_mode: 'AI Mode', ai_answers: 'AI engines', backlink_gap: 'Links to competitors' };

export function PrProspectsPage() {
  const navigate = useNavigate();
  const { project, isLoading } = useActiveProject();
  const pid = project?.project_id ?? '';
  const q = usePrProspects(project?.project_id);
  const withLinks = usePrProspectsWithLinks(pid);
  const add = useAddProspects(pid);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [showChannels, setShowChannels] = useState(false);

  if (isLoading) return <LoadingSkeleton rows={4} />;
  if (!project) return <EmptyState title="No project yet" description="Create a project to find PR prospects." actionLabel="Create project" onAction={() => navigate('/projects?new=1')} />;
  if (q.isLoading) return <LoadingSkeleton rows={6} />;
  if (q.error) return <ErrorState error={q.error} />;
  const d = q.data!;
  const rows = d.prospects.filter((p) => showChannels || !p.channel);
  const toggle = (dom: string) => setSelected((s) => { const n = new Set(s); if (n.has(dom)) n.delete(dom); else n.add(dom); return n; });
  const addSelected = () => {
    const picks: PrProspect[] = d.prospects.filter((p) => selected.has(p.domain));
    add.mutate(picks.map((p) => ({ domain: p.domain, url: p.evidence[0]?.url ?? null, detail: p.evidence[0]?.detail, score: p.score, sources: p.sources })),
      { onSuccess: () => setSelected(new Set()) });
  };

  return (
    <div className="space-y-4">
      <PageHeader
        title="AI PR prospects"
        description="Third-party sites that AI answers cite instead of you, and sites that link to your competitors — ranked by evidence."
        actions={<Link to="/remediation/authority" className="text-[12px] text-accent">Open campaign board →</Link>}
      />
      <div className="flex flex-wrap gap-2 text-[12px]">
        {Object.entries(d.sources).map(([key, s]) => (
          <span key={key} className="rounded-control border border-line-subtle px-2 py-1" title={s.reason ?? undefined}>
            {SOURCE_LABEL[key] ?? key}: <span className="text-ink-muted">{s.status === 'NOT_REQUESTED' ? 'not included' : s.status ?? '—'}</span>
          </span>
        ))}
        <button type="button" disabled={withLinks.isPending} onClick={() => withLinks.mutate()} className="rounded-control border border-line-subtle px-2 py-1 hover:bg-elevated disabled:opacity-50">
          {withLinks.isPending ? 'Comparing links…' : 'Include sites linking to competitors (uses credits)'}
        </button>
      </div>
      {withLinks.error ? <ErrorState error={withLinks.error} /> : null}
      {!d.prospects.length ? (
        <div className="surface-hatched rounded-card border border-line-subtle p-4 text-[13px] text-ink-secondary">
          <MeasurementBadge status={d.status as MeasurementStatus} /> <span className="ml-1">{d.reason}</span>
        </div>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-3 text-[12px]">
            <label className="flex items-center gap-1"><input type="checkbox" checked={showChannels} onChange={(e) => setShowChannels(e.target.checked)} /> Show platforms (Reddit, Wikipedia, YouTube…)</label>
            <button type="button" disabled={!selected.size || add.isPending} onClick={addSelected} className="ml-auto inline-flex items-center gap-1 rounded-control bg-accent px-3 py-1.5 font-medium text-white hover:bg-accent-hover disabled:opacity-50">
              <Megaphone className="h-3 w-3" /> Add {selected.size || ''} to campaign
            </button>
          </div>
          {add.error ? <ErrorState error={add.error} /> : null}
          {add.data ? <p className="text-[12px] text-status-ok">Added {add.data.created.length} to the campaign board{add.data.skipped.length ? ` (${add.data.skipped.length} already there)` : ''}.</p> : null}
          <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface">
            <table className="w-full text-[12px]">
              <thead className="text-left text-[11px] uppercase text-ink-muted">
                <tr><th className="w-6 px-2 py-2" /><th className="px-2 py-2 font-medium">Site</th><th className="px-2 py-2 text-right font-medium">Score</th><th className="px-2 py-2 text-right font-medium">AI citations</th><th className="px-2 py-2 text-right font-medium">Competitors linked</th><th className="px-2 py-2 font-medium">Evidence</th></tr>
              </thead>
              <tbody>
                {rows.map((p) => (
                  <tr key={p.domain} className="border-t border-line-subtle align-top">
                    <td className="px-2 py-1.5"><input type="checkbox" aria-label={`Select ${p.domain}`} disabled={p.on_campaign_board} checked={selected.has(p.domain)} onChange={() => toggle(p.domain)} /></td>
                    <td className="px-2 py-1.5">
                      <div className="font-medium text-ink-primary">{p.domain}</div>
                      <div className="flex flex-wrap gap-1">{p.sources.map((s) => <span key={s} className="rounded bg-elevated px-1 text-[10px] text-ink-muted">{SOURCE_LABEL[s] ?? s}</span>)}{p.on_campaign_board ? <span className="rounded bg-status-ok/15 px-1 text-[10px] text-status-ok">on board</span> : null}</div>
                    </td>
                    <td className={cn('px-2 py-1.5 text-right font-semibold')}>{p.score}</td>
                    <td className="px-2 py-1.5 text-right">{p.ai_citations}</td>
                    <td className="px-2 py-1.5 text-right">{p.competitor_links}</td>
                    <td className="px-2 py-1.5">
                      <ul className="space-y-0.5 text-ink-secondary">
                        {p.evidence.slice(0, 3).map((e, i) => <li key={i}>{e.url ? <a href={e.url} target="_blank" rel="noreferrer noopener" className="hover:text-accent">{e.detail}</a> : e.detail}</li>)}
                      </ul>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-[11px] text-ink-muted">{d.score_method} Contacts are not guessed; find the right editor on each site before outreach.</p>
        </>
      )}
    </div>
  );
}
