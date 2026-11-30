import type { ReactNode } from 'react';
import {
  DonutBreakdownChart,
  HorizontalScoreBarChart,
  ImpactEffortScatterChart,
  NodeEdgeGraphView,
  PillarRadarChart,
  ScoreTrendChart,
  SEVERITY_COLORS,
  type ScatterPoint,
} from '@/components/charts/Charts';
import type { GeoSectionId } from './geoSections';
import type { GeoWorkspaceData } from './useGeoWorkspaceData';

function ChartCard({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-4">
      <h3 className="mb-2.5 text-[13px] font-semibold text-ink-primary">{title}</h3>
      {children}
    </section>
  );
}

function ChartGrid({ cards }: { cards: ReactNode[] }) {
  const valid = cards.filter(Boolean);
  if (valid.length === 0) return null;
  const cols =
    valid.length === 1
      ? 'grid-cols-1'
      : valid.length === 2
        ? 'grid-cols-1 lg:grid-cols-2'
        : 'grid-cols-1 md:grid-cols-2 xl:grid-cols-3';
  return <div className={`grid gap-4 ${cols}`}>{valid}</div>;
}

const PALETTE = [
  'var(--accent-primary)',
  'var(--prov-python)',
  'var(--prov-ai)',
  'var(--sev-high)',
  'var(--sev-medium)',
  'var(--status-ok)',
];

export function GeoSectionCharts({
  sectionId,
  data,
}: {
  sectionId: GeoSectionId;
  data: GeoWorkspaceData;
}) {
  const scorecard = data.detailQuery.data?.scorecard;
  const cards: ReactNode[] = [];

  switch (sectionId) {
    case 'overview': {
      const dims = (scorecard?.dimensions ?? [])
        .filter((d) => typeof d.score === 'number')
        .map((d) => ({ name: d.dimension_name, value: Math.round(d.score!) }))
        .sort((a, b) => b.value - a.value);
      if (dims.length > 0) {
        cards.push(
          <ChartCard key="ov-bars" title="GEO Dimension Scores">
            <HorizontalScoreBarChart data={dims.slice(0, 10)} />
          </ChartCard>,
        );
      }
      if (dims.length >= 3) {
        cards.push(
          <ChartCard key="ov-radar" title="GEO Dimension Balance">
            <PillarRadarChart
              data={dims.slice(0, 8).map((d) => ({ subject: d.name, value: d.value }))}
              primaryLabel="GEO"
              height={230}
            />
          </ChartCard>,
        );
      }
      const cov = scorecard?.coverage;
      if (cov && ((cov.successful_prompt_executions ?? 0) > 0 || (cov.failed_prompt_executions ?? 0) > 0)) {
        cards.push(
          <ChartCard key="ov-cov" title="Prompt Execution Coverage">
            <DonutBreakdownChart
              centerLabel="Prompts"
              height={175}
              data={[
                { name: 'Succeeded', value: cov.successful_prompt_executions ?? 0, color: 'var(--status-ok)' },
                { name: 'Failed', value: cov.failed_prompt_executions ?? 0, color: 'var(--status-failed)' },
              ]}
            />
          </ChartCard>,
        );
      }
      break;
    }

    case 'readiness': {
      const rm = scorecard?.readiness_metrics;
      if (rm) {
        const pillars = [
          { name: 'Entity Consistency', value: rm.entity_consistency_score },
          { name: 'Content Quality', value: rm.content_quality_score },
          { name: 'External Reputation', value: rm.external_reputation_score },
          { name: 'Technical Readiness', value: rm.technical_readiness_score },
        ]
          .filter((x): x is { name: string; value: number } => typeof x.value === 'number')
          .map((x) => ({ name: x.name, value: Math.round(x.value) }));
        if (pillars.length > 0) {
          cards.push(
            <ChartCard key="rd-pillars" title="Readiness Pillar Scores">
              <HorizontalScoreBarChart data={pillars} height={175} />
            </ChartCard>,
          );
        }
      }
      const pages = data.evidenceQuery.data?.pages ?? [];
      const ranked = pages
        .filter((p) => typeof p.overall_readiness_score === 'number')
        .sort((a, b) => (b.overall_readiness_score ?? 0) - (a.overall_readiness_score ?? 0))
        .slice(0, 8)
        .map((p) => ({
          name: p.url.replace(/^https?:\/\/[^/]+/, '') || '/',
          value: Math.round(p.overall_readiness_score!),
        }));
      if (ranked.length > 0) {
        cards.push(
          <ChartCard key="rd-pages" title="Page-Level Readiness Ranking">
            <HorizontalScoreBarChart data={ranked} height={190} />
          </ChartCard>,
        );
      }
      if (pages.length > 0) {
        const pct = (fn: (p: (typeof pages)[number]) => boolean | undefined) =>
          Math.round((pages.filter(fn).length / pages.length) * 100);
        const sigs = [
          { name: 'FAQ Section', value: pct((p) => p.has_faq_section) },
          { name: 'Pricing Info', value: pct((p) => p.has_pricing_info) },
          { name: 'Author Attribution', value: pct((p) => p.has_author_attribution) },
          { name: 'Updated Date', value: pct((p) => p.has_updated_date) },
        ];
        cards.push(
          <ChartCard key="rd-sigs" title="AI Signal Coverage (% of Pages)">
            <HorizontalScoreBarChart data={sigs} unit="%" height={175} />
          </ChartCard>,
        );
      }
      break;
    }

    case 'visibility': {
      const vis = data.visibilityQuery.data?.visibility;
      if (vis?.overall) {
        const funnel = [
          { name: 'Mention Rate', value: vis.overall.mention_rate_pct },
          { name: 'Shortlist Rate', value: vis.overall.shortlist_rate_pct },
          { name: 'Recommendation Rate', value: vis.overall.recommendation_rate_pct },
          { name: 'Citation Rate', value: vis.overall.citation_rate_pct },
        ]
          .filter((x): x is { name: string; value: number } => typeof x.value === 'number')
          .map((x) => ({ name: x.name, value: Math.round(x.value) }));
        if (funnel.length > 0) {
          cards.push(
            <ChartCard key="vis-funnel" title="AI Visibility Funnel (%)">
              <HorizontalScoreBarChart data={funnel} unit="%" height={175} />
            </ChartCard>,
          );
        }
      }
      if (vis?.branded || vis?.non_branded) {
        const comp = [
          { name: 'Branded Mention %', value: vis.branded?.mention_rate_pct, color: 'var(--accent-primary)' },
          { name: 'Non-Branded Mention %', value: vis.non_branded?.mention_rate_pct, color: 'var(--prov-python)' },
        ]
          .filter((x): x is { name: string; value: number; color: string } => typeof x.value === 'number')
          .map((x) => ({ ...x, value: Math.round(x.value) }));
        if (comp.length > 0) {
          cards.push(
            <ChartCard key="vis-brand" title="Branded vs. Non-Branded Visibility">
              <HorizontalScoreBarChart data={comp} unit="%" height={160} />
            </ChartCard>,
          );
        }
      }
      if (vis?.by_category) {
        const catBars = Object.entries(vis.by_category)
          .filter(([, b]) => typeof b.mention_rate_pct === 'number')
          .map(([k, b]) => ({ name: k, value: Math.round(b.mention_rate_pct!) }))
          .sort((a, b) => b.value - a.value)
          .slice(0, 8);
        if (catBars.length > 0) {
          cards.push(
            <ChartCard key="vis-cat" title="Mention Rate by Category (%)">
              <HorizontalScoreBarChart data={catBars} unit="%" height={185} />
            </ChartCard>,
          );
        }
      }
      break;
    }

    case 'platforms': {
      const plats = data.platformsQuery.data?.platforms ?? [];
      const mentionBars = plats
        .filter((p) => typeof p.mention_rate_pct === 'number')
        .map((p) => ({ name: p.display_name ?? p.platform_id, value: Math.round(p.mention_rate_pct!) }));
      if (mentionBars.length > 0) {
        cards.push(
          <ChartCard key="pl-men" title="Mention Rate by Platform (%)">
            <HorizontalScoreBarChart data={mentionBars} unit="%" height={180} />
          </ChartCard>,
        );
      }
      const citBars = plats
        .filter((p) => typeof p.citation_rate_pct === 'number')
        .map((p) => ({
          name: p.display_name ?? p.platform_id,
          value: Math.round(p.citation_rate_pct!),
          color: 'var(--prov-python)',
        }));
      if (citBars.length > 0) {
        cards.push(
          <ChartCard key="pl-cit" title="Citation Rate by Platform (%)">
            <HorizontalScoreBarChart data={citBars} unit="%" height={180} />
          </ChartCard>,
        );
      }
      const succ = plats.reduce((s, p) => s + (p.prompts_succeeded ?? 0), 0);
      const fail = plats.reduce((s, p) => s + (p.prompts_failed ?? 0), 0);
      if (succ > 0 || fail > 0) {
        cards.push(
          <ChartCard key="pl-exec" title="Platform Prompt Execution">
            <DonutBreakdownChart
              centerLabel="Runs"
              height={175}
              data={[
                { name: 'Succeeded', value: succ, color: 'var(--status-ok)' },
                { name: 'Failed', value: fail, color: 'var(--status-failed)' },
              ]}
            />
          </ChartCard>,
        );
      }
      break;
    }

    case 'prompts': {
      const prompts = data.promptsQuery.data?.prompts ?? [];
      if (prompts.length > 0) {
        const branded = prompts.filter((p) => p.is_branded).length;
        cards.push(
          <ChartCard key="pr-brand" title="Branded vs. Non-Branded Prompts">
            <DonutBreakdownChart
              centerLabel="Prompts"
              height={175}
              data={[
                { name: 'Branded', value: branded, color: 'var(--accent-primary)' },
                { name: 'Non-Branded', value: prompts.length - branded, color: 'var(--prov-python)' },
              ]}
            />
          </ChartCard>,
        );
        const byIntent: Record<string, number> = {};
        const byCat: Record<string, number> = {};
        for (const p of prompts) {
          if (p.intent) byIntent[p.intent] = (byIntent[p.intent] ?? 0) + 1;
          if (p.category) byCat[p.category] = (byCat[p.category] ?? 0) + 1;
        }
        const intBars = Object.entries(byIntent).map(([name, value]) => ({ name, value, color: 'var(--accent-primary)' }));
        if (intBars.length > 0) {
          cards.push(
            <ChartCard key="pr-int" title="Prompts by Intent">
              <HorizontalScoreBarChart data={intBars} maxValue={Math.max(1, ...intBars.map((b) => b.value))} height={175} />
            </ChartCard>,
          );
        }
        const catBars = Object.entries(byCat)
          .map(([name, value]) => ({ name, value, color: 'var(--prov-ai)' }))
          .sort((a, b) => b.value - a.value)
          .slice(0, 8);
        if (catBars.length > 0) {
          cards.push(
            <ChartCard key="pr-cat" title="Prompts by Category">
              <HorizontalScoreBarChart data={catBars} maxValue={Math.max(1, ...catBars.map((b) => b.value))} height={175} />
            </ChartCard>,
          );
        }
      }
      break;
    }

    case 'citations': {
      const pdist = data.citationsQuery.data?.citation_graph?.summary?.platform_distribution;
      if (pdist && Object.keys(pdist).length > 0) {
        const slices = Object.entries(pdist)
          .filter(([, v]) => v > 0)
          .map(([name, value], i) => ({ name, value, color: PALETTE[i % PALETTE.length] ?? 'var(--accent-primary)' }));
        if (slices.length > 0) {
          cards.push(
            <ChartCard key="cit-plat" title="Citations by AI Platform">
              <DonutBreakdownChart data={slices} centerLabel="Citations" height={175} />
            </ChartCard>,
          );
        }
      }
      break;
    }

    case 'citation-gaps': {
      const opps = data.citationsQuery.data?.citation_graph?.opportunities ?? [];
      if (opps.length > 0) {
        const topBars = [...opps]
          .sort((a, b) => (b.citation_count ?? 0) - (a.citation_count ?? 0))
          .slice(0, 8)
          .map((o) => ({ name: o.domain, value: o.citation_count ?? 1, color: 'var(--sev-high)' }));
        cards.push(
          <ChartCard key="cg-top" title="Top Citation Gap Domains">
            <HorizontalScoreBarChart data={topBars} maxValue={Math.max(1, ...topBars.map((b) => b.value))} height={185} />
          </ChartCard>,
        );
        const byCat: Record<string, number> = {};
        for (const o of opps) {
          const c = o.category ?? 'Uncategorized';
          byCat[c] = (byCat[c] ?? 0) + 1;
        }
        const slices = Object.entries(byCat).map(([name, value], i) => ({
          name,
          value,
          color: PALETTE[i % PALETTE.length] ?? 'var(--accent-primary)',
        }));
        cards.push(
          <ChartCard key="cg-cat" title="Gap Domains by Category">
            <DonutBreakdownChart data={slices} centerLabel="Domains" height={175} />
          </ChartCard>,
        );
      }
      break;
    }

    case 'entities': {
      const sum = data.entitiesQuery.data?.summary;
      const ents = data.entitiesQuery.data?.entities ?? [];
      if (sum && (sum.total_facts ?? 0) > 0) {
        const confirmed = sum.confirmed_facts ?? 0;
        const conflicting = sum.conflicting_facts ?? 0;
        const other = Math.max(0, (sum.total_facts ?? 0) - confirmed - conflicting);
        cards.push(
          <ChartCard key="ent-ver" title="Entity Fact Verification">
            <DonutBreakdownChart
              centerLabel="Facts"
              height={175}
              data={[
                { name: 'Confirmed', value: confirmed, color: 'var(--status-ok)' },
                { name: 'Conflicting', value: conflicting, color: 'var(--sev-critical)' },
                { name: 'Other / Unverified', value: other, color: 'var(--sev-info)' },
              ]}
            />
          </ChartCard>,
        );
      }
      if (ents.length > 0) {
        const byType: Record<string, number> = {};
        for (const e of ents) {
          const t = e.entity_type ?? 'entity';
          byType[t] = (byType[t] ?? 0) + 1;
        }
        const tBars = Object.entries(byType).map(([name, value]) => ({ name, value, color: 'var(--accent-primary)' }));
        cards.push(
          <ChartCard key="ent-type" title="Facts by Entity Type">
            <HorizontalScoreBarChart data={tBars} maxValue={Math.max(1, ...tBars.map((b) => b.value))} height={175} />
          </ChartCard>,
        );
      }
      break;
    }

    case 'knowledge-graph': {
      const rels = data.entitiesQuery.data?.summary?.relationships ?? [];
      if (rels.length > 0) {
        const nodeMap = new Map<string, { id: string; label: string; type: string }>();
        for (const r of rels) {
          if (!nodeMap.has(r.from)) nodeMap.set(r.from, { id: r.from, label: r.from, type: 'subject' });
          if (!nodeMap.has(r.to)) nodeMap.set(r.to, { id: r.to, label: r.to, type: 'object' });
        }
        cards.push(
          <ChartCard key="kg-graph" title="Entity Relationship Graph">
            <NodeEdgeGraphView
              nodes={[...nodeMap.values()]}
              edges={rels.map((r) => ({ source: r.from, target: r.to, relation: r.relation }))}
            />
          </ChartCard>,
        );
      }
      break;
    }

    case 'competitors': {
      const rows = data.competitorsQuery.data?.competitive?.comparison_table ?? [];
      const menBars = rows
        .filter((r) => typeof r.mention_rate_pct === 'number')
        .sort((a, b) => (b.mention_rate_pct ?? 0) - (a.mention_rate_pct ?? 0))
        .map((r) => ({
          name: r.is_target_brand ? `${r.entity_name} (You)` : r.entity_name,
          value: Math.round(r.mention_rate_pct!),
          color: r.is_target_brand ? 'var(--accent-primary)' : undefined,
        }));
      if (menBars.length > 0) {
        cards.push(
          <ChartCard key="cmp-men" title="Competitor Mention Rate (%)">
            <HorizontalScoreBarChart data={menBars} unit="%" />
          </ChartCard>,
        );
      }
      const recBars = rows
        .filter((r) => typeof r.recommendation_rate_pct === 'number')
        .sort((a, b) => (b.recommendation_rate_pct ?? 0) - (a.recommendation_rate_pct ?? 0))
        .map((r) => ({
          name: r.is_target_brand ? `${r.entity_name} (You)` : r.entity_name,
          value: Math.round(r.recommendation_rate_pct!),
          color: r.is_target_brand ? 'var(--accent-primary)' : 'var(--prov-python)',
        }));
      if (recBars.length > 0) {
        cards.push(
          <ChartCard key="cmp-rec" title="Competitor Recommendation Rate (%)">
            <HorizontalScoreBarChart data={recBars} unit="%" />
          </ChartCard>,
        );
      }
      break;
    }

    case 'content-influence': {
      const pages = data.evidenceQuery.data?.pages ?? [];
      if (pages.length > 0) {
        const extBars = pages
          .filter((p) => typeof p.extractability_score === 'number')
          .sort((a, b) => (b.extractability_score ?? 0) - (a.extractability_score ?? 0))
          .slice(0, 8)
          .map((p) => ({
            name: p.url.replace(/^https?:\/\/[^/]+/, '') || '/',
            value: Math.round(p.extractability_score!),
          }));
        if (extBars.length > 0) {
          cards.push(
            <ChartCard key="ci-ext" title="Top Pages by Extractability">
              <HorizontalScoreBarChart data={extBars} height={190} />
            </ChartCard>,
          );
        }
        const avg = (fn: (p: (typeof pages)[number]) => number | null | undefined) => {
          const vals = pages.map(fn).filter((v): v is number => typeof v === 'number');
          return vals.length > 0 ? Math.round(vals.reduce((a, b) => a + b, 0) / vals.length) : null;
        };
        const radar = [
          { subject: 'Extractability', value: avg((p) => p.extractability_score) },
          { subject: 'Structure', value: avg((p) => p.structure_score) },
          { subject: 'Trust', value: avg((p) => p.trust_score) },
          { subject: 'Freshness', value: avg((p) => p.freshness_score) },
        ].filter((r): r is { subject: string; value: number } => r.value !== null);
        if (radar.length >= 3) {
          cards.push(
            <ChartCard key="ci-radar" title="Average Page Quality Profile">
              <PillarRadarChart data={radar} primaryLabel="Avg Page" height={220} />
            </ChartCard>,
          );
        }
      }
      break;
    }

    case 'crawler-access': {
      const crawlers = data.bundleQuery.data?.department_artifacts?.department_e?.crawlers_evaluated ?? [];
      if (crawlers.length > 0) {
        const allowed = crawlers.filter((c) => c.is_allowed).length;
        cards.push(
          <ChartCard key="ca-donut" title="AI Bot Access Overview">
            <DonutBreakdownChart
              centerLabel="Bots"
              height={175}
              data={[
                { name: 'Allowed', value: allowed, color: 'var(--status-ok)' },
                { name: 'Blocked', value: crawlers.length - allowed, color: 'var(--sev-critical)' },
              ]}
            />
          </ChartCard>,
        );
        const byPurpose: Record<string, number> = {};
        for (const c of crawlers) {
          const p = (c.purpose ?? 'OTHER').replace(/_/g, ' ');
          byPurpose[p] = (byPurpose[p] ?? 0) + (c.is_allowed ? 1 : 0);
        }
        const pBars = Object.entries(byPurpose).map(([name, value]) => ({
          name,
          value,
          color: 'var(--accent-primary)',
        }));
        cards.push(
          <ChartCard key="ca-purp" title="Allowed Bots by Purpose">
            <HorizontalScoreBarChart data={pBars} maxValue={Math.max(1, ...pBars.map((b) => b.value))} height={175} />
          </ChartCard>,
        );
      }
      break;
    }

    case 'source-authority': {
      const rep = data.sourcesQuery.data?.reputation_summary;
      const srcs = data.sourcesQuery.data?.sources ?? [];
      if (rep && (rep.independent_sources_total ?? 0) > 0) {
        const present = rep.independent_sources_with_brand ?? 0;
        const missing = Math.max(0, (rep.independent_sources_total ?? 0) - present);
        cards.push(
          <ChartCard key="sa-pres" title="Brand Presence in Independent Sources">
            <DonutBreakdownChart
              centerLabel="Sources"
              height={175}
              data={[
                { name: 'Brand Present', value: present, color: 'var(--status-ok)' },
                { name: 'Not Present', value: missing, color: 'var(--sev-high)' },
              ]}
            />
          </ChartCard>,
        );
      }
      if (rep?.by_category && Object.keys(rep.by_category).length > 0) {
        const catBars = Object.entries(rep.by_category).map(([name, value]) => ({
          name,
          value,
          color: 'var(--accent-primary)',
        }));
        cards.push(
          <ChartCard key="sa-cat" title="External Sources by Category">
            <HorizontalScoreBarChart data={catBars} maxValue={Math.max(1, ...catBars.map((b) => b.value))} height={175} />
          </ChartCard>,
        );
      }
      if (srcs.length > 0) {
        const topBars = [...srcs]
          .sort((a, b) => (b.citation_count ?? 0) - (a.citation_count ?? 0))
          .slice(0, 8)
          .map((s) => ({ name: s.domain, value: s.citation_count ?? 0, color: 'var(--prov-python)' }))
          .filter((b) => b.value > 0);
        if (topBars.length > 0) {
          cards.push(
            <ChartCard key="sa-top" title="Top Authority Sources by Citations">
              <HorizontalScoreBarChart data={topBars} maxValue={Math.max(1, ...topBars.map((b) => b.value))} height={185} />
            </ChartCard>,
          );
        }
      }
      break;
    }

    case 'sentiment': {
      const resps = data.responsesQuery.data?.responses ?? [];
      if (resps.length > 0) {
        const counts = { positive: 0, neutral: 0, negative: 0 };
        for (const r of resps) {
          const s = String(r.sentiment ?? '').toLowerCase();
          if (s.includes('pos')) counts.positive += 1;
          else if (s.includes('neg')) counts.negative += 1;
          else if (s) counts.neutral += 1;
        }
        const slices = [
          { name: 'Positive', value: counts.positive, color: 'var(--status-ok)' },
          { name: 'Neutral', value: counts.neutral, color: 'var(--sev-info)' },
          { name: 'Negative', value: counts.negative, color: 'var(--sev-critical)' },
        ];
        if (slices.some((s) => s.value > 0)) {
          cards.push(
            <ChartCard key="sent-donut" title="Brand Sentiment Distribution">
              <DonutBreakdownChart data={slices} centerLabel="Answers" height={175} />
            </ChartCard>,
          );
        }
      }
      break;
    }

    case 'share-of-voice': {
      const rows = data.competitorsQuery.data?.competitive?.comparison_table ?? [];
      const sovSlices = rows
        .filter((r) => (r.mentioned_responses ?? 0) > 0)
        .map((r, i) => ({
          name: r.is_target_brand ? `${r.entity_name} (You)` : r.entity_name,
          value: r.mentioned_responses ?? 0,
          color: r.is_target_brand ? 'var(--accent-primary)' : PALETTE[(i + 1) % PALETTE.length] ?? 'var(--sev-info)',
        }));
      if (sovSlices.length > 0) {
        cards.push(
          <ChartCard key="sov-donut" title="AI Share of Voice (Mentions)">
            <DonutBreakdownChart data={sovSlices} centerLabel="Mentions" height={180} />
          </ChartCard>,
        );
      }
      const slBars = rows
        .filter((r) => (r.shortlist_inclusions ?? 0) > 0)
        .map((r) => ({
          name: r.is_target_brand ? `${r.entity_name} (You)` : r.entity_name,
          value: r.shortlist_inclusions ?? 0,
          color: r.is_target_brand ? 'var(--accent-primary)' : 'var(--prov-python)',
        }));
      if (slBars.length > 0) {
        cards.push(
          <ChartCard key="sov-sl" title="Shortlist Inclusions">
            <HorizontalScoreBarChart data={slBars} maxValue={Math.max(1, ...slBars.map((b) => b.value))} height={180} />
          </ChartCard>,
        );
      }
      break;
    }

    case 'platform-comparison': {
      const plats = data.platformsQuery.data?.platforms ?? [];
      if (plats.length >= 3) {
        const radar = plats
          .filter((p) => typeof p.mention_rate_pct === 'number')
          .map((p) => ({
            subject: p.display_name ?? p.platform_id,
            value: Math.round(p.mention_rate_pct!),
            secondary: typeof p.citation_rate_pct === 'number' ? Math.round(p.citation_rate_pct) : undefined,
          }));
        if (radar.length >= 3) {
          cards.push(
            <ChartCard key="pc-radar" title="Cross-Engine Mention vs. Citation (%)">
              <PillarRadarChart data={radar} primaryLabel="Mention %" secondaryLabel="Citation %" height={240} />
            </ChartCard>,
          );
        }
      }
      const accBars = plats
        .filter((p) => typeof p.accuracy_rate_pct === 'number')
        .map((p) => ({ name: p.display_name ?? p.platform_id, value: Math.round(p.accuracy_rate_pct!) }));
      if (accBars.length > 0) {
        cards.push(
          <ChartCard key="pc-acc" title="Factual Accuracy by Platform (%)">
            <HorizontalScoreBarChart data={accBars} unit="%" height={180} />
          </ChartCard>,
        );
      }
      break;
    }

    case 'recommendations': {
      const recs = data.recommendationsQuery.data?.recommendations ?? [];
      const parseLevel = (raw?: string | null): number | null => {
        const v = String(raw ?? '').toLowerCase();
        if (v.includes('low')) return 1;
        if (v.includes('med')) return 2;
        if (v.includes('high') || v.includes('crit')) return 3;
        return null;
      };
      const pts: ScatterPoint[] = [];
      recs.forEach((r, i) => {
        const imp = parseLevel(r.expected_impact);
        const eff = parseLevel(r.effort);
        if (imp !== null && eff !== null) {
          pts.push({
            title: r.title,
            impact: imp + ((Math.floor(i / 5) % 5) - 2) * 0.08,
            effort: eff + ((i % 5) - 2) * 0.08,
            severity: 'MEDIUM',
          });
        }
      });
      if (pts.length > 0) {
        cards.push(
          <ChartCard key="rec-quad" title="Recommendations (Impact vs. Effort)">
            <ImpactEffortScatterChart data={pts} height={220} />
          </ChartCard>,
        );
      }
      const findings = data.findingsQuery.data?.findings ?? [];
      if (findings.length > 0) {
        const sevCounts: Record<string, number> = { CRITICAL: 0, HIGH: 0, MEDIUM: 0, LOW: 0, INFO: 0 };
        for (const f of findings) {
          const s = String(f.severity ?? 'INFO').toUpperCase();
          sevCounts[s] = (sevCounts[s] ?? 0) + 1;
        }
        const slices = Object.entries(sevCounts)
          .filter(([, v]) => v > 0)
          .map(([name, value]) => ({ name, value, color: SEVERITY_COLORS[name] ?? 'var(--sev-info)' }));
        if (slices.length > 0) {
          cards.push(
            <ChartCard key="rec-sev" title="GEO Findings by Severity">
              <DonutBreakdownChart data={slices} centerLabel="Findings" height={175} />
            </ChartCard>,
          );
        }
      }
      break;
    }

    case 'changes': {
      const alerts = data.alertsQuery.data?.alerts ?? [];
      if (alerts.length > 0) {
        const bySev: Record<string, number> = {};
        const byType: Record<string, number> = {};
        for (const a of alerts) {
          const s = String(a.severity ?? 'INFO').toUpperCase();
          bySev[s] = (bySev[s] ?? 0) + 1;
          byType[a.alert_type] = (byType[a.alert_type] ?? 0) + 1;
        }
        cards.push(
          <ChartCard key="chg-sev" title="GEO Alerts by Severity">
            <DonutBreakdownChart
              centerLabel="Alerts"
              height={175}
              data={Object.entries(bySev).map(([name, value]) => ({
                name,
                value,
                color: SEVERITY_COLORS[name] ?? 'var(--sev-info)',
              }))}
            />
          </ChartCard>,
        );
        const tBars = Object.entries(byType).map(([name, value]) => ({ name, value, color: 'var(--sev-high)' }));
        cards.push(
          <ChartCard key="chg-type" title="GEO Alerts by Type">
            <HorizontalScoreBarChart data={tBars} maxValue={Math.max(1, ...tBars.map((b) => b.value))} height={175} />
          </ChartCard>,
        );
      }
      break;
    }

    case 'history': {
      const runs = [...(data.historyQuery.data?.history ?? [])].reverse();
      if (runs.length >= 2) {
        const scoreData = runs.map((r, i) => ({
          label: r.created_at
            ? new Date(r.created_at).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
            : `Run ${i + 1}`,
          observed: typeof r.observed_performance_score === 'number' ? Math.round(r.observed_performance_score) : null,
          readiness: typeof r.readiness_score === 'number' ? Math.round(r.readiness_score) : null,
        }));
        cards.push(
          <ChartCard key="hist-scores" title="Observed vs. Readiness Score Trend">
            <ScoreTrendChart
              data={scoreData}
              series={[
                { key: 'observed', name: 'Observed Score', color: 'var(--accent-primary)' },
                { key: 'readiness', name: 'Readiness Score', color: 'var(--prov-python)' },
              ]}
              height={220}
            />
          </ChartCard>,
        );
        const rateData = runs.map((r, i) => ({
          label: r.created_at
            ? new Date(r.created_at).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
            : `Run ${i + 1}`,
          mention: typeof r.mention_rate_pct === 'number' ? Math.round(r.mention_rate_pct) : null,
          recommendation: typeof r.recommendation_rate_pct === 'number' ? Math.round(r.recommendation_rate_pct) : null,
          citation: typeof r.citation_rate_pct === 'number' ? Math.round(r.citation_rate_pct) : null,
        }));
        cards.push(
          <ChartCard key="hist-rates" title="Mention, Recommendation & Citation Rate Trend (%)">
            <ScoreTrendChart
              data={rateData}
              series={[
                { key: 'mention', name: 'Mention %', color: 'var(--accent-primary)' },
                { key: 'recommendation', name: 'Recommendation %', color: 'var(--status-ok)' },
                { key: 'citation', name: 'Citation %', color: 'var(--prov-ai)' },
              ]}
              height={220}
            />
          </ChartCard>,
        );
      }
      break;
    }
  }

  return <ChartGrid cards={cards} />;
}
