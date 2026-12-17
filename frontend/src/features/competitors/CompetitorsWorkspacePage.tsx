import { useState } from 'react';
import { Link, useNavigate } from '@/lib/projectRouting';
import { Plus, Settings2, X } from 'lucide-react';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { MeasurementBadge, actionLink } from '@/components/measurement/MetricCard';
import type { MeasurementStatus } from '@/components/measurement/types';
import { cn } from '@/lib/cn';
import { useActiveProject } from '@/stores/projectStore';
import { CompetitorsPanel } from '@/features/intelligence/CompetitorsPanel';
import {
  useBattlecards,
  useChoiceShare,
  useCompetitorSuggestions,
  useRejectSuggestion,
  useSetCompetitors,
  type Battlecard,
  type ChoiceSharePayload,
  type Project,
} from '@/features/projects/api';

const pct = (v: number | null | undefined) => (v === null || v === undefined ? '—' : `${v}%`);

function NotMeasuredPanel({ status, reason, action }: { status: string; reason: string | null; action?: ChoiceSharePayload['action'] }) {
  const link = actionLink(action ?? null);
  return (
    <div className="border-dashed bg-elevated rounded-card border border-line-subtle p-5">
      <div className="flex items-center gap-2">
        <MeasurementBadge status={status as MeasurementStatus} />
      </div>
      <p className="mt-2 text-[13px] text-ink-secondary">{reason}</p>
      {link ? (
        <Link to={link.to} className="mt-2 inline-block text-[12px] font-medium text-accent hover:text-accent-hover">
          {link.label} →
        </Link>
      ) : null}
    </div>
  );
}

function ChoiceShare({ data }: { data: ChoiceSharePayload }) {
  const [view, setView] = useState<'engine' | 'category'>('engine');
  if (data.status !== 'DERIVED') return <NotMeasuredPanel status={data.status} reason={data.reason} action={data.action} />;
  const breakdown = view === 'engine' ? data.by_engine : data.by_category;
  return (
    <div className="space-y-4">
      <div className="overflow-hidden rounded-card border border-line-subtle bg-surface">
        <table className="w-full text-[13px]">
          <thead className="bg-elevated text-left text-[12px] text-ink-muted">
            <tr>
              <th className="px-4 py-2 font-medium">Brand</th>
              <th className="px-4 py-2 font-medium">Choice share</th>
              <th className="px-4 py-2 text-right font-medium">In answers</th>
              <th className="px-4 py-2 text-right font-medium">Cited (linked)</th>
              <th className="px-4 py-2 text-right font-medium">Named first</th>
            </tr>
          </thead>
          <tbody>
            {data.rows.map((r) => (
              <tr key={r.hostname} className={cn('border-t border-line-subtle', r.is_self && 'bg-accent-soft')}>
                <td className="px-4 py-2.5">
                  <div className="font-medium text-ink-primary">
                    {r.name}
                    {r.is_self ? <span className="ml-1.5 text-[12px] font-medium text-accent">You</span> : null}
                  </div>
                  <div className="text-[11px] text-ink-muted">{r.hostname}</div>
                </td>
                <td className="w-[30%] px-4 py-2.5">
                  <div className="flex items-center gap-2">
                    <div className="h-2 flex-1 overflow-hidden rounded-full bg-elevated">
                      <div className={cn('h-full rounded-full', r.is_self ? 'bg-accent' : 'bg-ink-muted')} style={{ width: `${r.choice_share_pct ?? 0}%` }} />
                    </div>
                    <span className="w-12 text-right font-medium">{pct(r.choice_share_pct)}</span>
                  </div>
                </td>
                <td className="px-4 py-2.5 text-right">
                  {r.answers_present}/{data.answers} <span className="text-ink-muted">({pct(r.presence_rate_pct)})</span>
                </td>
                <td className="px-4 py-2.5 text-right">{r.answers_cited}</td>
                <td className="px-4 py-2.5 text-right">{r.named_first}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="border-t border-line-subtle bg-elevated px-4 py-2 text-[11px] text-ink-muted">
          {data.answers} live answers from {data.engines?.join(', ')} · audit{' '}
          {data.audit ? (
            <Link to={`/audits/${data.audit.analysis_id}/overview`} className="text-accent hover:underline">
              {data.audit.completed_at ? new Date(data.audit.completed_at).toLocaleDateString() : data.audit.analysis_id}
            </Link>
          ) : null}
          . {data.method}
        </div>
      </div>

      <div className="rounded-card border border-line-subtle bg-surface p-4">
        <div className="mb-3 flex items-center justify-between">
          <h3 className="text-[13px] font-semibold text-ink-primary">Presence by {view === 'engine' ? 'AI engine' : 'question type'}</h3>
          <div className="inline-flex rounded-control border border-line-subtle p-0.5 text-[12px]">
            {(['engine', 'category'] as const).map((v) => (
              <button key={v} type="button" onClick={() => setView(v)} className={cn('rounded-[6px] px-2.5 py-1', view === v ? 'bg-elevated text-ink-primary' : 'text-ink-muted')}>
                {v === 'engine' ? 'Engine' : 'Question type'}
              </button>
            ))}
          </div>
        </div>
        <table className="w-full text-[12px]">
          <thead className="text-left text-ink-muted">
            <tr>
              <th className="py-1 pr-3 font-medium">{view === 'engine' ? 'Engine' : 'Type'}</th>
              <th className="py-1 pr-3 text-right font-medium">Answers</th>
              {data.rows.map((r) => (
                <th key={r.hostname} className="py-1 pr-3 text-right font-medium">{r.name}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {breakdown.map((b) => (
              <tr key={b.key} className="border-t border-line-subtle">
                <td className="py-1.5 pr-3 capitalize text-ink-primary">{b.key}</td>
                <td className="py-1.5 pr-3 text-right text-ink-muted">{b.answers}</td>
                {data.rows.map((r) => (
                  <td key={r.hostname} className={cn('py-1.5 pr-3 text-right', r.is_self && 'font-medium text-accent')}>
                    {pct(b.presence_pct[r.hostname])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function BattlecardView({ card }: { card: Battlecard }) {
  return (
    <div className="rounded-card border border-line-subtle bg-surface p-4">
      <div className="flex items-start justify-between gap-2">
        <div>
          <div className="text-[14px] font-semibold text-ink-primary">{card.competitor}</div>
          <div className="text-[11px] text-ink-muted">{card.hostname}</div>
        </div>
        <div className="flex gap-3 text-center text-[11px]">
          <div><div className="text-[16px] font-semibold text-ink-primary">{card.mention_count}</div>mentions</div>
          <div><div className="text-[16px] font-semibold text-status-failed">{card.win_count}</div>they win</div>
          <div><div className="text-[16px] font-semibold text-status-ok">{card.loss_count}</div>you win</div>
        </div>
      </div>
      <p className="mt-2 text-[12px] text-ink-secondary">{card.summary}</p>
      {card.winning_prompts.length ? (
        <div className="mt-3">
          <div className="text-[12px] font-medium text-ink-muted">Questions where they appear and you do not</div>
          <ul className="mt-1 space-y-0.5 text-[12px] text-ink-primary">
            {card.winning_prompts.map((p) => (
              <li key={p}>• {p}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {card.top_cited_domains.length ? (
        <p className="mt-2 text-[11px] text-ink-muted">Sources cited alongside them: {card.top_cited_domains.join(', ')}</p>
      ) : null}
    </div>
  );
}

function Suggestions({ project }: { project: Project }) {
  const { data } = useCompetitorSuggestions(project.project_id);
  const reject = useRejectSuggestion(project.project_id);
  const save = useSetCompetitors(project.project_id);
  if (!data || data.suggestions.length === 0) return null;
  const current = project.competitors.map((c) => ({ domain: c.hostname, name: c.name || undefined }));
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-4">
      <h3 className="text-[13px] font-semibold text-ink-primary">Suggested competitors</h3>
      <p className="text-[11px] text-ink-muted">{data.note}</p>
      <ul className="mt-2 divide-y divide-line-subtle">
        {data.suggestions.map((s) => (
          <li key={s.hostname} className="flex items-center justify-between py-2 text-[13px]">
            <span>
              <span className="font-medium text-ink-primary">{s.hostname}</span>
              <span className="ml-2 text-[11px] text-ink-muted">{s.evidence}</span>
            </span>
            <span className="flex gap-1.5">
              <button
                type="button"
                disabled={save.isPending || project.competitors.length >= 10}
                onClick={() => save.mutate([...current, { domain: s.hostname }])}
                className="inline-flex items-center gap-1 rounded-control border border-line-subtle px-2 py-1 text-[12px] hover:bg-elevated disabled:opacity-50"
              >
                <Plus className="h-3 w-3" /> Track
              </button>
              <button
                type="button"
                aria-label={`Dismiss ${s.hostname}`}
                onClick={() => reject.mutate(s.hostname)}
                className="rounded-control border border-line-subtle px-2 py-1 text-ink-muted hover:bg-elevated"
              >
                <X className="h-3 w-3" />
              </button>
            </span>
          </li>
        ))}
      </ul>
      {save.error ? <ErrorState error={save.error} /> : null}
    </section>
  );
}

export function CompetitorsWorkspacePage() {
  const navigate = useNavigate();
  const [tab, setTab] = useState<'visibility' | 'bakeoff'>('visibility');
  const { project, isLoading } = useActiveProject();
  const share = useChoiceShare(project?.project_id);
  const cards = useBattlecards(project?.project_id);

  if (isLoading) return <LoadingSkeleton rows={5} />;
  if (!project)
    return <EmptyState title="No project yet" description="Create a project and add competitors to compare against." actionLabel="Create project" onAction={() => navigate('/projects?new=1')} />;

  return (
    <div className="space-y-5">
      <PageHeader
        title="Competitors"
        description={`How often AI answers choose ${project.primary_domain} versus the competitors you track.`}
        actions={
          <Link to={`/projects/${project.project_id}`} className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle px-3 py-2 text-[13px] text-ink-secondary hover:bg-elevated">
            <Settings2 className="h-4 w-4" /> Edit competitors
          </Link>
        }
      />

      <nav aria-label="Competitor views" role="tablist" className="flex flex-wrap gap-1 border-b border-line-subtle pb-3">
        {(
          [
            ['visibility', 'AI Visibility & Battlecards'],
            ['bakeoff', 'Head-to-Head & Gaps'],
          ] as const
        ).map(([id, label]) => (
          <button
            key={id}
            role="tab"
            type="button"
            aria-selected={tab === id}
            onClick={() => setTab(id)}
            className={cn(
              'rounded-control px-3 py-1.5 text-[12px] font-medium transition-colors',
              tab === id ? 'bg-accent-soft text-accent' : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary'
            )}
          >
            {label}
          </button>
        ))}
      </nav>

      {tab === 'bakeoff' ? (
        <CompetitorsPanel analysisId={share.data?.audit?.analysis_id ?? null} domain={project.primary_domain} />
      ) : (
        <>
          {project.competitors.length === 0 ? (
            <EmptyState
              title="No competitors tracked"
              description="Add up to 10 competitor domains to this project. They are shared by every workspace."
              actionLabel="Add competitors"
              onAction={() => navigate(`/projects/${project.project_id}`)}
            />
          ) : null}

          <Suggestions project={project} />

          <section aria-label="Choice share">
            <h2 className="mb-2 text-[15px] font-semibold text-ink-primary">AI Choice Share</h2>
            {share.isLoading ? <LoadingSkeleton rows={3} /> : share.error ? <ErrorState error={share.error} /> : share.data ? <ChoiceShare data={share.data} /> : null}
          </section>

          {project.competitors.length ? (
            <section aria-label="Battlecards">
              <h2 className="mb-2 text-[15px] font-semibold text-ink-primary">Battlecards</h2>
              {cards.isLoading ? (
                <LoadingSkeleton rows={2} />
              ) : cards.error ? (
                <ErrorState error={cards.error} />
              ) : cards.data && cards.data.status === 'DERIVED' ? (
                <>
                  <div className="grid gap-3 lg:grid-cols-2">
                    {cards.data.battlecards.map((c) => (
                      <BattlecardView key={c.competitor} card={c} />
                    ))}
                  </div>
                  <p className="mt-2 text-[11px] text-ink-muted">{cards.data.method}</p>
                </>
              ) : cards.data ? (
                <NotMeasuredPanel status={cards.data.status} reason={cards.data.reason} />
              ) : null}
            </section>
          ) : null}
        </>
      )}
    </div>
  );
}
