import { useMemo, useState } from 'react';
import { EmptyState } from '@/components/states/DataStates';
import { NotMeasured } from '@/components/trust/NotMeasured';
import { DonutBreakdownChart, HorizontalScoreBarChart } from '@/components/charts/Charts';
import type { GeoSectionMeta } from './geoSections';
import type { GeoAudit, GeoCitation, GeoMention, GeoRateBlock } from './geoTypes';
import type { GeoWorkspaceData } from './useGeoWorkspaceData';
import { AiFailureReason } from '@/components/trust/AiSource';
import { notConfiguredReason, usePlatformFailureReasons } from './GeoAiStatusPanel';
import {
  Card,
  DataTableCard,
  GeoSectionHeader,
  KpiGrid,
  ModeBadge,
  ObservedAnswer,
  Pill,
  QueryGate,
  RateBar,
  Url,
  fmtDate,
  fmtNum,
  fmtPct,
  isSimulated,
} from './GeoSectionLayout';

export interface GeoSectionProps {
  section: GeoSectionMeta;
  data: GeoWorkspaceData;
  audit: GeoAudit;
}

const NM = 'Not measured';
/** Stable empty array so memo dependencies don't change every render. */
const NONE: never[] = [];

function rateRows(map: Record<string, GeoRateBlock> | undefined) {
  return Object.entries(map ?? {}).map(([k, v]) => [
    <span key="k" className="font-medium">{k.replace(/_/g, ' ')}</span>,
    <span key="r" className="font-mono">{v.runs ?? '—'}</span>,
    <span key="m" className="font-mono">{fmtPct(v.mention_rate_pct) ?? NM}</span>,
    <span key="c" className="font-mono">{fmtPct(v.citation_rate_pct) ?? NM}</span>,
    <span key="re" className="font-mono">{fmtPct(v.recommendation_rate_pct) ?? NM}</span>,
  ]);
}

// ─── 03 Observed Visibility ─────────────────────────────────────────────────

export function VisibilitySection({ section, data }: GeoSectionProps) {
  const vis = data.visibilityQuery.data?.visibility;
  const responses = data.responsesQuery.data;
  const promptText = useMemo(
    () => Object.fromEntries((data.promptsQuery.data?.prompts ?? []).map((p) => [p.prompt_id, p.question])),
    [data.promptsQuery.data],
  );
  const [platformFilter, setPlatformFilter] = useState<string>('all');
  const mentionsByResponse = useMemo(() => {
    const m: Record<string, GeoMention[]> = {};
    for (const x of responses?.mentions ?? []) (m[x.response_id] ||= []).push(x);
    return m;
  }, [responses]);
  const rows = (responses?.responses ?? []).filter((r) => platformFilter === 'all' || r.platform_id === platformFilter);
  const platforms = Array.from(new Set((responses?.responses ?? []).map((r) => r.platform_id)));
  const simulatedCount = (responses?.responses ?? []).filter((r) =>
    isSimulated(r.testing_mode, r.data_quality_state),
  ).length;

  return (
    <div className="space-y-4">
      <GeoSectionHeader
        section={section}
        note="Every rate below is computed from captured AI answers. It is never derived from readiness scores."
      />
      <QueryGate queries={[data.visibilityQuery, data.responsesQuery]}>
        {vis?.status && vis.status !== 'OBSERVED' ? (
          <NotMeasured status="NOT_CONFIGURED" reason="No successful live AI answers were captured for this audit, so observed visibility is unmeasured." />
        ) : null}
        <KpiGrid
          stats={[
            { label: 'Answers captured', value: vis?.tested_runs ?? null },
            { label: 'Brand mention rate', value: fmtPct(vis?.overall?.mention_rate_pct) },
            { label: 'Website citation rate', value: fmtPct(vis?.overall?.citation_rate_pct), hint: 'Separate from mentions' },
            { label: 'Recommendation rate', value: fmtPct(vis?.overall?.recommendation_rate_pct) },
          ]}
        />
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <Card title="Branded vs non-branded">
            <div className="space-y-3">
              <RateBar label="Branded prompts · mention" value={vis?.branded?.mention_rate_pct} />
              <RateBar label="Non-branded prompts · mention" value={vis?.non_branded?.mention_rate_pct} />
              <RateBar label="Branded prompts · citation" value={vis?.branded?.citation_rate_pct} />
              <RateBar label="Non-branded prompts · citation" value={vis?.non_branded?.citation_rate_pct} />
            </div>
          </Card>
          <Card title="Topics with zero brand presence">
            {vis?.absent_topics && vis.absent_topics.length > 0 ? (
              <div className="flex flex-wrap gap-1.5">
                {vis.absent_topics.map((t) => (
                  <Pill key={t} tone="warn">{t.replace(/_/g, ' ')}</Pill>
                ))}
              </div>
            ) : (
              <p className="text-[12px] text-ink-muted">No prompt category was fully absent in observed answers.</p>
            )}
            {vis?.repeat_summary?.note ? <p className="mt-3 text-[11px] text-ink-muted">{vis.repeat_summary.note}</p> : null}
          </Card>
        </div>
        <DataTableCard
          title="Visibility by prompt category"
          columns={['Category', 'Runs', 'Mention', 'Citation', 'Recommendation']}
          rows={rateRows(vis?.by_category)}
          emptyTitle="No category breakdown"
          emptyDescription="Category-level rates appear once prompts have been executed."
        />
        <Card
          title={`Observed answers (${rows.length})`}
          action={
            <div className="flex items-center gap-2">
              {simulatedCount > 0 ? <Pill tone="ai">{simulatedCount} simulated · excluded from observed claims</Pill> : null}
              <select
                aria-label="Filter answers by platform"
                value={platformFilter}
                onChange={(e) => setPlatformFilter(e.target.value)}
                className="rounded-control border border-line-subtle bg-surface px-2 py-1 font-mono text-[12px]"
              >
                <option value="all">All platforms</option>
                {platforms.map((p) => (
                  <option key={p} value={p}>{p}</option>
                ))}
              </select>
            </div>
          }
        >
          {rows.length === 0 ? (
            <EmptyState title="No AI answers captured" description="Run a GEO audit with live provider calls enabled to record answers." />
          ) : (
            <ul className="divide-y divide-line-subtle">
              {rows.slice(0, 100).map((r) => (
                <ObservedAnswer
                  key={r.response_id}
                  response={r}
                  run={responses?.runs_by_id?.[r.run_id]}
                  prompt={promptText[r.prompt_id]}
                  mentions={mentionsByResponse[r.response_id]}
                />
              ))}
            </ul>
          )}
        </Card>
      </QueryGate>
    </div>
  );
}

// ─── 04 Platforms ───────────────────────────────────────────────────────────

export function PlatformsSection({ section, data, audit }: GeoSectionProps) {
  const platforms = data.platformsQuery.data?.platforms ?? [];
  const failureReasons = usePlatformFailureReasons(data);
  return (
    <div className="space-y-4">
      <GeoSectionHeader section={section} />
      <QueryGate queries={[data.platformsQuery]}>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
          {platforms.map((p) => {
            const tested = p.data_quality_state === 'OBSERVED';
            return (
              <Card key={p.platform_id}>
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="text-[14px] font-semibold text-ink-primary">{p.display_name || p.platform_id}</div>
                    <div className="font-mono text-[11px] text-ink-muted">{p.active_model || 'model unknown'}</div>
                  </div>
                  <div className="flex flex-col items-end gap-1">
                    <Pill tone={tested ? 'good' : p.data_quality_state === 'NOT_CONFIGURED' ? 'neutral' : 'bad'}>
                      {(p.data_quality_state ?? 'NOT_TESTED').replace(/_/g, ' ').toLowerCase()}
                    </Pill>
                    <ModeBadge mode={p.testing_mode} />
                  </div>
                </div>
                {tested ? (
                  <div className="mt-3 space-y-2">
                    <RateBar label="Brand mention" value={p.mention_rate_pct} />
                    <RateBar label="Website citation" value={p.citation_rate_pct} />
                    <RateBar label="Recommendation" value={p.recommendation_rate_pct} />
                    <div className="flex flex-wrap justify-between gap-2 pt-1 font-mono text-[11px] text-ink-muted">
                      <span>{p.prompts_succeeded ?? 0}/{p.prompts_attempted ?? 0} prompts ok</span>
                      <span>${(p.total_cost_usd ?? 0).toFixed(3)}</span>
                      <span>{fmtDate(p.last_tested_at) ?? '—'}</span>
                    </div>
                  </div>
                ) : (
                  <NotMeasured
                    className="mt-3"
                    status={p.data_quality_state === 'NOT_CONFIGURED' ? 'NOT_CONFIGURED' : 'DATA_UNAVAILABLE'}
                    reason={
                      p.data_quality_state === 'NOT_CONFIGURED'
                        ? notConfiguredReason(p.platform_id)
                        : `All ${p.prompts_attempted ?? 0} prompt executions failed for this platform.`
                    }
                  />
                )}
                {!tested && p.data_quality_state !== 'NOT_CONFIGURED' ? (
                  <div className="mt-2 space-y-1">
                    {(failureReasons[p.platform_id] ?? []).slice(0, 3).map(([r, n]) => (
                      <AiFailureReason key={r} prefix={`${n}× exact error`} reason={r} />
                    ))}
                    {(failureReasons[p.platform_id] ?? []).length === 0 ? (
                      <AiFailureReason prefix="Exact error" reason="Provider returned no error text for these runs." />
                    ) : null}
                  </div>
                ) : tested && (failureReasons[p.platform_id] ?? []).length > 0 ? (
                  <div className="mt-2 space-y-1">
                    {(failureReasons[p.platform_id] ?? []).slice(0, 2).map(([r, n]) => (
                      <AiFailureReason key={r} prefix={`${n}× partial failure`} reason={r} />
                    ))}
                  </div>
                ) : null}
              </Card>
            );
          })}
        </div>
        {platforms.length === 0 ? (
          <EmptyState title="No platforms recorded" description="This audit did not record any AI platform runs." />
        ) : null}
        {audit.platforms_unconfigured && audit.platforms_unconfigured.length > 0 ? (
          <NotMeasured
            status="NOT_CONFIGURED"
            reason={`Requested but not configured: ${audit.platforms_unconfigured.map(notConfiguredReason).join(' ')} Google AI Overviews, AI Mode and Bing Copilot are not queried directly.`}
          />
        ) : (
          <p className="text-[11px] text-ink-muted">Google AI Overviews, AI Mode and Bing Copilot surfaces are not queried directly by this engine.</p>
        )}
      </QueryGate>
    </div>
  );
}

// ─── 05 Prompts & Queries ───────────────────────────────────────────────────

export function PromptsSection({ section, data }: GeoSectionProps) {
  const prompts = data.promptsQuery.data?.prompts ?? [];
  const responses = data.responsesQuery.data?.responses ?? NONE;
  const byPrompt = useMemo(() => {
    const m: Record<string, { runs: number; mentioned: number; cited: number }> = {};
    for (const r of responses) {
      const s = (m[r.prompt_id] ||= { runs: 0, mentioned: 0, cited: 0 });
      s.runs += 1;
      if (r.brand_mentioned) s.mentioned += 1;
      if (r.brand_cited) s.cited += 1;
    }
    return m;
  }, [responses]);
  const branded = prompts.filter((p) => p.is_branded).length;
  const executed = prompts.filter((p) => byPrompt[p.prompt_id]).length;

  return (
    <div className="space-y-4">
      <GeoSectionHeader section={section} note="The prompt set defines the observation window. Share of voice and visibility rates are only comparable across runs that use the same prompt suite version." />
      <QueryGate queries={[data.promptsQuery, data.responsesQuery]}>
        <KpiGrid
          stats={[
            { label: 'Prompts in suite', value: prompts.length },
            { label: 'Executed', value: executed },
            { label: 'Branded', value: branded },
            { label: 'Non-branded', value: prompts.length - branded },
          ]}
        />
        <DataTableCard
          title="Prompt suite"
          count={prompts.length}
          columns={['Prompt', 'Category', 'Intent', 'Type', 'Market', 'Answers', 'Mentioned', 'Cited']}
          rows={prompts.map((p) => {
            const s = byPrompt[p.prompt_id];
            return [
              <span key="q" className="text-[12.5px]">{p.question}</span>,
              <span key="c" className="font-mono text-[11px]">{(p.category ?? '').replace(/_/g, ' ')}</span>,
              <span key="i" className="font-mono text-[11px]">{p.intent}</span>,
              <Pill key="b">{p.is_branded ? 'branded' : 'non-branded'}</Pill>,
              <span key="m" className="font-mono text-[11px]">{[p.market, p.language].filter(Boolean).join(' / ')}</span>,
              <span key="r" className="font-mono">{s?.runs ?? 0}</span>,
              <span key="me" className="font-mono">{s ? s.mentioned : '—'}</span>,
              <span key="ci" className="font-mono">{s ? s.cited : '—'}</span>,
            ];
          })}
          emptyTitle="No prompts"
          emptyDescription="No prompt suite has been generated for this audit."
        />
      </QueryGate>
    </div>
  );
}

// ─── 06 Citations & Sources ─────────────────────────────────────────────────

function ownershipTone(o?: string) {
  if (o === 'owned') return 'good' as const;
  if (o === 'competitor') return 'bad' as const;
  return 'neutral' as const;
}

export function CitationsSection({ section, data }: GeoSectionProps) {
  const payload = data.citationsQuery.data;
  const citations = payload?.citations ?? [];
  const summary = payload?.citation_graph?.summary;
  return (
    <div className="space-y-4">
      <GeoSectionHeader section={section} note={payload?.citation_graph?.methodology_note} />
      <QueryGate queries={[data.citationsQuery]}>
        <KpiGrid
          stats={[
            { label: 'Citations observed', value: summary?.total_citations ?? citations.length },
            { label: 'Unique domains', value: summary?.unique_domains ?? null },
            { label: 'Owned share', value: fmtPct(summary?.owned_share_pct) },
            { label: 'Independent share', value: fmtPct(summary?.independent_share_pct) },
          ]}
        />
        {(payload?.citation_graph?.top_domains?.length ?? 0) > 0 ||
        (summary?.owned_citations ?? 0) > 0 ||
        (summary?.competitor_citations ?? 0) > 0 ? (
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            {(summary?.owned_citations ?? 0) > 0 || (summary?.competitor_citations ?? 0) > 0 ? (
              <section className="rounded-card border border-line-subtle bg-surface p-4">
                <h3 className="mb-2 text-[13px] font-semibold text-ink-primary">Citation Ownership Split</h3>
                <DonutBreakdownChart
                  centerLabel="Citations"
                  height={170}
                  data={[
                    { name: 'Owned', value: summary?.owned_citations ?? 0, color: 'var(--status-ok)' },
                    { name: 'Competitor', value: summary?.competitor_citations ?? 0, color: 'var(--sev-high)' },
                    {
                      name: 'Other / Independent',
                      value: Math.max(
                        0,
                        (summary?.total_citations ?? 0) -
                          (summary?.owned_citations ?? 0) -
                          (summary?.competitor_citations ?? 0),
                      ),
                      color: 'var(--accent-primary)',
                    },
                  ]}
                />
              </section>
            ) : null}
            {(payload?.citation_graph?.top_domains?.length ?? 0) > 0 ? (
              <section className="rounded-card border border-line-subtle bg-surface p-4">
                <h3 className="mb-2 text-[13px] font-semibold text-ink-primary">Top Cited Domains</h3>
                <HorizontalScoreBarChart
                  data={(payload?.citation_graph?.top_domains ?? [])
                    .slice(0, 8)
                    .map((d) => ({
                      name: d.domain,
                      value: d.citation_count ?? 0,
                      color: 'var(--accent-primary)',
                    }))}
                  maxValue={Math.max(
                    1,
                    ...(payload?.citation_graph?.top_domains ?? []).map((d) => d.citation_count ?? 0),
                  )}
                  height={190}
                />
              </section>
            ) : null}
          </div>
        ) : null}
        <NotMeasured
          status="NOT_MEASURED"
          reason="Citation verification (HTTP resolution and claim support) is not run yet. Only URL syntax validity is checked. Original URLs are shown exactly as the provider returned them."
        />
        <DataTableCard
          title="Top cited domains"
          count={payload?.citation_graph?.top_domains?.length}
          columns={['Domain', 'Citations', 'Ownership', 'Category', 'Platforms', 'Competitors present']}
          rows={(payload?.citation_graph?.top_domains ?? []).map((d) => [
            <span key="d" className="font-mono text-[12px]">{d.domain}</span>,
            <span key="c" className="font-mono">{d.citation_count ?? '—'}</span>,
            <Pill key="o" tone={ownershipTone(d.ownership)}>{d.ownership ?? 'unknown'}</Pill>,
            <span key="cat" className="text-[11px]">{d.category}</span>,
            <span key="p" className="font-mono text-[11px]">{(d.platforms ?? []).join(', ')}</span>,
            <span key="cp" className="text-[11px]">{(d.competitors_present ?? []).join(', ') || '—'}</span>,
          ])}
          emptyTitle="No citations observed"
          emptyDescription="No AI answer in this audit returned citation URLs."
        />
        <DataTableCard
          title="All citations"
          count={citations.length}
          columns={['Original URL', 'Platform', 'Position', 'Ownership', 'URL syntax', 'Verification']}
          rows={citations.slice(0, 200).map((c) => [
            <Url key="u" href={c.cited_url} />,
            <span key="p" className="font-mono text-[11px]">{c.platform_id}</span>,
            <span key="pos" className="font-mono">#{c.citation_position ?? '—'}</span>,
            <Pill key="o" tone={ownershipTone(c.source_ownership)}>{c.source_ownership ?? 'unknown'}</Pill>,
            <Pill key="v" tone={c.url_valid === false ? 'bad' : 'good'}>{c.url_valid === false ? 'invalid' : 'valid'}</Pill>,
            typeof c.http_status === 'number' ? (
              <span key="h" className="font-mono">HTTP {c.http_status}</span>
            ) : (
              <Pill key="h">Not measured</Pill>
            ),
          ])}
          emptyTitle="No citations"
          emptyDescription="No citation URLs were captured."
        />
      </QueryGate>
    </div>
  );
}

// ─── 07 Citation Gaps ───────────────────────────────────────────────────────

export function CitationGapsSection({ section, data }: GeoSectionProps) {
  const citations = data.citationsQuery.data?.citations ?? NONE;
  const opportunities = data.citationsQuery.data?.citation_graph?.opportunities ?? [];
  const responses = data.responsesQuery.data?.responses ?? NONE;
  const mentions = data.responsesQuery.data?.mentions ?? NONE;
  const promptText = Object.fromEntries((data.promptsQuery.data?.prompts ?? []).map((p) => [p.prompt_id, p.question]));

  const gaps = useMemo(() => {
    const byPrompt: Record<string, { brandCited: boolean; competitors: Set<string>; platforms: Set<string>; compCitations: number }> = {};
    const ensure = (id: string) => (byPrompt[id] ||= { brandCited: false, competitors: new Set(), platforms: new Set(), compCitations: 0 });
    for (const r of responses) if (r.brand_cited) ensure(r.prompt_id).brandCited = true;
    for (const c of citations as GeoCitation[]) {
      if (!c.prompt_id) continue;
      const s = ensure(c.prompt_id);
      if (c.source_ownership === 'owned') s.brandCited = true;
      if (c.source_ownership === 'competitor' || (c.competitors_associated ?? []).length > 0) {
        s.compCitations += 1;
        s.platforms.add(c.platform_id);
        (c.competitors_associated ?? []).forEach((x) => s.competitors.add(x));
      }
    }
    for (const m of mentions) {
      if (m.entity_kind === 'competitor' && m.prompt_id) {
        ensure(m.prompt_id).competitors.add(m.entity_name);
      }
    }
    return Object.entries(byPrompt)
      .filter(([, s]) => !s.brandCited && (s.compCitations > 0 || s.competitors.size > 0))
      .sort((a, b) => b[1].compCitations - a[1].compCitations);
  }, [responses, citations, mentions]);

  return (
    <div className="space-y-4">
      <GeoSectionHeader section={section} note="A gap is a prompt where a competitor was cited or named and your website was not cited. Lost citations between runs are listed under Change Monitoring." />
      <QueryGate queries={[data.citationsQuery, data.responsesQuery]}>
        <KpiGrid
          stats={[
            { label: 'Prompts with a gap', value: gaps.length },
            { label: 'Source opportunities', value: opportunities.length },
            { label: 'Competitor citations', value: data.citationsQuery.data?.citation_graph?.summary?.competitor_citations ?? null },
            { label: 'Owned citations', value: data.citationsQuery.data?.citation_graph?.summary?.owned_citations ?? null },
          ]}
        />
        <DataTableCard
          title="Prompts where competitors are cited and you are not"
          count={gaps.length}
          columns={['Prompt', 'Competitors', 'Competitor citations', 'Platforms']}
          rows={gaps.map(([pid, s]) => [
            <span key="p" className="text-[12.5px]">{promptText[pid] ?? pid}</span>,
            <span key="c" className="text-[11.5px]">{Array.from(s.competitors).join(', ') || '—'}</span>,
            <span key="n" className="font-mono">{s.compCitations}</span>,
            <span key="pl" className="font-mono text-[11px]">{Array.from(s.platforms).join(', ') || '—'}</span>,
          ])}
          emptyTitle="No citation gaps observed"
          emptyDescription="No prompt in this audit cited a competitor without also citing your website."
        />
        <DataTableCard
          title="Domains citing competitors but not your brand"
          count={opportunities.length}
          columns={['Domain', 'Category', 'Citations', 'Competitors present', 'Why it matters']}
          rows={opportunities.map((o) => [
            <span key="d" className="font-mono text-[12px]">{o.domain}</span>,
            <span key="c" className="text-[11px]">{o.category}</span>,
            <span key="n" className="font-mono">{o.citation_count ?? '—'}</span>,
            <span key="cp" className="text-[11px]">{(o.competitors_present ?? []).join(', ') || '—'}</span>,
            <span key="w" className="text-[11.5px] text-ink-secondary">{o.why_it_matters}</span>,
          ])}
          emptyTitle="No source opportunities"
          emptyDescription="No cited third-party domain mentioned competitors without your brand."
        />
      </QueryGate>
    </div>
  );
}

// ─── 10 Competitor Intelligence ─────────────────────────────────────────────

export function CompetitorsSection({ section, data }: GeoSectionProps) {
  const comp = data.competitorsQuery.data?.competitive;
  const rows = comp?.comparison_table ?? [];
  return (
    <div className="space-y-4">
      <GeoSectionHeader section={section} note={comp?.disclaimer} />
      <QueryGate queries={[data.competitorsQuery]}>
        {comp?.status !== 'OBSERVED' ? (
          <NotMeasured status="NOT_CONFIGURED" reason="No competitors were configured for this audit, or no answers were captured to compare against." />
        ) : null}
        <KpiGrid
          stats={[
            { label: 'Your rank', value: comp?.target_rank ? `#${comp.target_rank}` : null },
            { label: 'Leader', value: comp?.leader_entity ?? null },
            { label: 'Answers compared', value: comp?.tested_responses ?? null },
            { label: 'Competitive score', value: fmtNum(comp?.competitive_score) },
          ]}
        />
        <DataTableCard
          title="Entity comparison on identical prompt suite"
          count={rows.length}
          columns={['Entity', 'Mention', 'Recommendation', 'Website citation', 'Shortlisted', 'Independent sources']}
          rows={rows.map((r) => [
            <span key="e" className="font-medium">
              {r.entity_name} {r.is_target_brand ? <Pill tone="good">you</Pill> : null}
            </span>,
            <span key="m" className="font-mono">{fmtPct(r.mention_rate_pct) ?? NM}</span>,
            <span key="r" className="font-mono">{fmtPct(r.recommendation_rate_pct) ?? NM}</span>,
            <span key="c" className="font-mono">{fmtPct(r.citation_rate_pct) ?? NM}</span>,
            <span key="s" className="font-mono">{r.shortlist_inclusions ?? '—'}</span>,
            <span key="i" className="font-mono">{r.independent_sources_cited ?? '—'}</span>,
          ])}
          emptyTitle="No competitor comparison"
          emptyDescription="Add competitors to the GEO audit scope to compare visibility."
        />
      </QueryGate>
    </div>
  );
}

// ─── 11 Content Influence ───────────────────────────────────────────────────

export function ContentInfluenceSection({ section, data }: GeoSectionProps) {
  const citations = data.citationsQuery.data?.citations ?? NONE;
  const pages = data.evidenceQuery.data?.pages ?? [];
  const pageByUrl = Object.fromEntries(pages.map((p) => [p.url.replace(/\/$/, ''), p]));
  const influence = useMemo(() => {
    const m: Record<string, { count: number; platforms: Set<string>; positions: number[]; prompts: Set<string> }> = {};
    for (const c of citations) {
      if (c.source_ownership !== 'owned') continue;
      const s = (m[c.cited_url] ||= { count: 0, platforms: new Set(), positions: [], prompts: new Set() });
      s.count += 1;
      s.platforms.add(c.platform_id);
      if (typeof c.citation_position === 'number') s.positions.push(c.citation_position);
      if (c.prompt_id) s.prompts.add(c.prompt_id);
    }
    return Object.entries(m).sort((a, b) => b[1].count - a[1].count);
  }, [citations]);
  const citedSet = new Set(influence.map(([u]) => u.replace(/\/$/, '')));
  const uncited = pages.filter((p) => !citedSet.has(p.url.replace(/\/$/, '')));

  return (
    <div className="space-y-4">
      <GeoSectionHeader section={section} note="Only pages on your own domain that AI answers actually cited. Readiness scores are shown next to each page for context and are not used to rank influence." />
      <QueryGate queries={[data.citationsQuery, data.evidenceQuery]}>
        <KpiGrid
          stats={[
            { label: 'Cited own pages', value: influence.length },
            { label: 'Owned citations', value: influence.reduce((a, [, s]) => a + s.count, 0) },
            { label: 'Analyzed pages', value: pages.length },
            { label: 'Analyzed, never cited', value: uncited.length },
          ]}
        />
        <DataTableCard
          title="Your pages cited in AI answers"
          count={influence.length}
          columns={['Page', 'Citations', 'Prompts', 'Platforms', 'Avg position', 'Readiness (A)']}
          rows={influence.map(([url, s]) => {
            const page = pageByUrl[url.replace(/\/$/, '')];
            const avg = s.positions.length ? s.positions.reduce((a, b) => a + b, 0) / s.positions.length : null;
            return [
              <Url key="u" href={url} />,
              <span key="c" className="font-mono">{s.count}</span>,
              <span key="p" className="font-mono">{s.prompts.size}</span>,
              <span key="pl" className="font-mono text-[11px]">{Array.from(s.platforms).join(', ')}</span>,
              <span key="a" className="font-mono">{avg !== null ? `#${fmtNum(avg)}` : '—'}</span>,
              <span key="r" className="font-mono">{fmtNum(page?.overall_readiness_score) ?? NM}</span>,
            ];
          })}
          emptyTitle="None of your pages were cited"
          emptyDescription="AI answers in this audit did not cite any URL on your domain."
        />
      </QueryGate>
    </div>
  );
}

// ─── 13 Source Authority ────────────────────────────────────────────────────

export function SourceAuthoritySection({ section, data }: GeoSectionProps) {
  const payload = data.sourcesQuery.data;
  const rep = payload?.reputation_summary;
  const sources = [...(payload?.sources ?? [])].sort((a, b) => (b.citation_count ?? 0) - (a.citation_count ?? 0));
  return (
    <div className="space-y-4">
      <GeoSectionHeader section={section} note={rep?.note ?? 'Sources are third-party domains that AI answers cited. Backlink volume is never turned into an authority score.'} />
      <QueryGate queries={[data.sourcesQuery]}>
        <KpiGrid
          stats={[
            { label: 'Reputation score', value: fmtNum(rep?.reputation_score) },
            { label: 'Independent sources', value: rep?.independent_sources_total ?? null },
            { label: 'Mention your brand', value: rep?.independent_sources_with_brand ?? null },
            { label: 'Negative / inaccurate', value: rep?.negative_or_inaccurate_mentions ?? null },
          ]}
        />
        <DataTableCard
          title="External sources influencing answers"
          count={sources.length}
          columns={['Domain', 'Category', 'Independent', 'AI citations', 'Brand present', 'Competitors present', 'Status']}
          rows={sources.map((s) => [
            <span key="d" className="font-mono text-[12px]">{s.domain}</span>,
            <span key="c" className="text-[11px]">{s.source_category}</span>,
            <Pill key="i" tone={s.is_independent ? 'good' : 'neutral'}>{s.is_independent ? 'yes' : 'no'}</Pill>,
            <span key="n" className="font-mono">{s.citation_count ?? 0}</span>,
            <Pill key="b" tone={s.brand_present ? 'good' : 'warn'}>{s.brand_present ? 'yes' : 'no'}</Pill>,
            <span key="cp" className="text-[11px]">{(s.competitors_present ?? []).join(', ') || '—'}</span>,
            <span key="st" className="font-mono text-[11px]">{s.opportunity_status}</span>,
          ])}
          emptyTitle="No external sources"
          emptyDescription="No third-party domains were cited in captured answers."
        />
      </QueryGate>
    </div>
  );
}

// ─── 14 Sentiment & Context ─────────────────────────────────────────────────

const SENTIMENTS = ['positive', 'neutral', 'negative', 'mixed'] as const;

export function SentimentSection({ section, data }: GeoSectionProps) {
  const mentions = data.responsesQuery.data?.mentions ?? NONE;
  const target = mentions.filter((m) => m.is_target_brand);
  const counts = Object.fromEntries(SENTIMENTS.map((s) => [s, target.filter((m) => m.sentiment === s).length]));
  const flagged = [...target]
    .filter((m) => m.sentiment === 'negative' || m.sentiment === 'mixed' || m.inaccuracy_note)
    .concat(target.filter((m) => m.sentiment === 'positive'))
    .slice(0, 30);
  const platforms = data.platformsQuery.data?.platforms ?? [];
  const compRows = data.competitorsQuery.data?.competitive?.comparison_table ?? [];

  return (
    <div className="space-y-4">
      <GeoSectionHeader
        section={section}
        note="Sentiment is classified with deterministic word-list rules on captured answer text. It is not an LLM judgment, and it is only computed where the brand is mentioned."
      />
      <QueryGate queries={[data.responsesQuery, data.platformsQuery]}>
        <KpiGrid
          stats={[
            { label: 'Brand mentions', value: target.length },
            { label: 'Positive', value: counts.positive },
            { label: 'Neutral', value: counts.neutral },
            { label: 'Negative / mixed', value: (counts.negative ?? 0) + (counts.mixed ?? 0) },
          ]}
        />
        <DataTableCard
          title="Sentiment by platform (all answers)"
          columns={['Platform', ...SENTIMENTS, 'Unmentioned']}
          rows={platforms
            .filter((p) => p.sentiment_breakdown && Object.keys(p.sentiment_breakdown).length > 0)
            .map((p) => [
              <span key="p" className="font-medium">{p.display_name || p.platform_id}</span>,
              ...SENTIMENTS.map((s) => (
                <span key={s} className="font-mono">{p.sentiment_breakdown?.[s] ?? 0}</span>
              )),
              <span key="u" className="font-mono">{p.sentiment_breakdown?.unmentioned ?? 0}</span>,
            ])}
          emptyTitle="No sentiment recorded"
          emptyDescription="Sentiment is only computed for successfully captured answers."
        />
        {compRows.length > 0 ? (
          <DataTableCard
            title="Brand vs competitor sentiment"
            columns={['Entity', 'Positive', 'Neutral', 'Negative']}
            rows={compRows.map((r) => [
              <span key="e" className="font-medium">{r.entity_name}</span>,
              <span key="p" className="font-mono">{r.sentiment?.positive ?? 0}</span>,
              <span key="n" className="font-mono">{r.sentiment?.neutral ?? 0}</span>,
              <span key="ng" className="font-mono">{r.sentiment?.negative ?? 0}</span>,
            ])}
            emptyTitle=""
            emptyDescription=""
          />
        ) : null}
        <Card title="How your brand is represented">
          {flagged.length === 0 ? (
            <EmptyState title="No brand mentions to review" description="Your brand was not mentioned in captured answers." />
          ) : (
            <ul className="divide-y divide-line-subtle">
              {flagged.map((m) => (
                <li key={m.mention_id} className="py-2.5">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Pill tone={m.sentiment === 'positive' ? 'good' : m.sentiment === 'negative' ? 'bad' : m.sentiment === 'mixed' ? 'warn' : 'neutral'}>
                      {m.sentiment ?? 'neutral'}
                    </Pill>
                    <Pill>{m.platform_id}</Pill>
                    {m.mention_type ? <Pill>{m.mention_type.replace(/_/g, ' ')}</Pill> : null}
                  </div>
                  <p className="mt-1 text-[12.5px] text-ink-primary">“{m.context_snippet || '(no snippet)'}”</p>
                  {m.inaccuracy_note ? <p className="mt-0.5 text-[11px] text-[var(--sev-high)]">{m.inaccuracy_note}</p> : null}
                </li>
              ))}
            </ul>
          )}
        </Card>
      </QueryGate>
    </div>
  );
}

// ─── 15 Share of Voice ──────────────────────────────────────────────────────

export function ShareOfVoiceSection({ section, data, audit }: GeoSectionProps) {
  const comp = data.competitorsQuery.data?.competitive;
  const rows = comp?.comparison_table ?? [];
  const total = rows.reduce((a, r) => a + (r.mentioned_responses ?? 0), 0);
  const promptCount = data.promptsQuery.data?.prompts.length ?? audit.prompts_planned ?? null;

  return (
    <div className="space-y-4">
      <GeoSectionHeader section={section} />
      <QueryGate queries={[data.competitorsQuery, data.promptsQuery]}>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-control border border-line-subtle bg-elevated/50 px-4 py-2.5 font-mono text-[11.5px] text-ink-secondary">
          <span>Prompt set: <b className="text-ink-primary">{promptCount ?? '—'}</b> prompts</span>
          <span>Answers: <b className="text-ink-primary">{comp?.tested_responses ?? '—'}</b></span>
          <span>Platforms: <b className="text-ink-primary">{(audit.platforms_tested ?? []).join(', ') || '—'}</b></span>
          <span>Window: <b className="text-ink-primary">{fmtDate(audit.started_at) ?? '—'} → {fmtDate(audit.completed_at) ?? '—'}</b></span>
        </div>
        {rows.length === 0 || total === 0 ? (
          <NotMeasured status="INSUFFICIENT_DATA" reason="Share of voice needs a configured competitor set and at least one captured answer that mentions any tracked entity." />
        ) : (
          <>
            <KpiGrid
              stats={[
                { label: 'Your share of mentions', value: fmtPct(comp?.target_mention_share_pct) },
                { label: 'Rank', value: comp?.target_rank ? `#${comp.target_rank}` : null },
                { label: 'Leader', value: comp?.leader_entity ?? null },
                { label: 'Entities tracked', value: rows.length },
              ]}
            />
            <Card title="Mention share across tracked entities">
              <div className="space-y-3">
                {[...rows]
                  .sort((a, b) => (b.mentioned_responses ?? 0) - (a.mentioned_responses ?? 0))
                  .map((r) => (
                    <RateBar
                      key={r.entity_name}
                      label={`${r.entity_name}${r.is_target_brand ? ' (you)' : ''} · ${r.mentioned_responses ?? 0} answers`}
                      value={((r.mentioned_responses ?? 0) / total) * 100}
                    />
                  ))}
              </div>
              <p className="mt-3 text-[11px] text-ink-muted">
                Share = entity's answers with a mention ÷ all tracked-entity mentions, within this prompt set and observation window only.
              </p>
            </Card>
          </>
        )}
      </QueryGate>
    </div>
  );
}

// ─── 16 Platform Comparison ─────────────────────────────────────────────────

export function PlatformComparisonSection({ section, data }: GeoSectionProps) {
  const platforms = (data.platformsQuery.data?.platforms ?? []).filter((p) => p.data_quality_state === 'OBSERVED');
  const metrics: Array<{ label: string; get: (p: (typeof platforms)[number]) => string | null }> = [
    { label: 'Model', get: (p) => p.active_model || null },
    { label: 'Testing mode', get: (p) => (p.testing_mode ?? '').replace(/_/g, ' ').toLowerCase() || null },
    { label: 'Answers', get: (p) => `${p.prompts_succeeded ?? 0}/${p.prompts_attempted ?? 0}` },
    { label: 'Brand mention', get: (p) => fmtPct(p.mention_rate_pct) },
    { label: 'Website citation', get: (p) => fmtPct(p.citation_rate_pct) },
    { label: 'Recommendation', get: (p) => fmtPct(p.recommendation_rate_pct) },
    { label: 'Accuracy', get: (p) => fmtPct(p.accuracy_rate_pct) },
    { label: 'Citations returned', get: (p) => String(p.citation_count ?? 0) },
    { label: 'Positive answers', get: (p) => String(p.sentiment_breakdown?.positive ?? 0) },
    { label: 'Negative answers', get: (p) => String(p.sentiment_breakdown?.negative ?? 0) },
    { label: 'Cost (USD)', get: (p) => (typeof p.total_cost_usd === 'number' ? p.total_cost_usd.toFixed(3) : null) },
  ];
  return (
    <div className="space-y-4">
      <GeoSectionHeader section={section} note="Only platforms with captured answers are compared. Different models and testing modes are not strictly comparable." />
      <QueryGate queries={[data.platformsQuery]}>
        {platforms.length < 2 ? (
          <NotMeasured status="INSUFFICIENT_DATA" reason="Cross-engine comparison needs captured answers from at least two platforms." />
        ) : null}
        <DataTableCard
          title="Cross-engine matrix"
          columns={['Metric', ...platforms.map((p) => p.display_name || p.platform_id)]}
          rows={
            platforms.length === 0
              ? []
              : metrics.map((m) => [
                  <span key="l" className="text-ink-secondary">{m.label}</span>,
                  ...platforms.map((p) => (
                    <span key={p.platform_id} className="font-mono">{m.get(p) ?? NM}</span>
                  )),
                ])
          }
          emptyTitle="No observed platforms"
          emptyDescription="No platform returned successful answers in this audit."
        />
      </QueryGate>
    </div>
  );
}
