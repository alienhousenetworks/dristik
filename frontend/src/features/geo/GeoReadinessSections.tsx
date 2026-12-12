import type { ScoreValue } from '@/api/types';
import { Link } from '@/lib/projectRouting';
import { EmptyState } from '@/components/states/DataStates';
import { NotMeasured } from '@/components/trust/NotMeasured';
import { ProvenanceBadge } from '@/components/trust/ProvenanceBadge';
import { ScoreRing } from '@/components/trust/ScoreRing';
import { SeverityBadge } from '@/components/trust/SeverityBadge';
import type { GeoSectionProps } from './GeoObservedSections';
import type { GeoCrawlerRow, GeoDataQualityState, GeoHistoryRow } from './geoTypes';
import {
  Callout,
  Card,
  DataTableCard,
  GeoSectionHeader,
  KpiGrid,
  Pill,
  QueryGate,
  RateBar,
  Url,
  YesNo,
  fmtDate,
  fmtNum,
  fmtPct,
  normalizeSeverity,
} from './GeoSectionLayout';

const NM = 'Not measured';

export function toScoreValue(
  score: number | null | undefined,
  grade: string | undefined,
  status: GeoDataQualityState | undefined,
  methodology?: string,
): ScoreValue {
  const measured = typeof score === 'number';
  return {
    score: measured ? score : null,
    grade: measured ? grade ?? null : null,
    status: measured ? 'MEASURED' : status === 'NOT_CONFIGURED' ? 'NOT_CONFIGURED' : 'NOT_MEASURED',
    reason: measured
      ? null
      : status === 'NOT_CONFIGURED'
        ? 'No AI provider configured — no live answers captured'
        : 'Not measured for this audit',
    formula_version: methodology ?? null,
  };
}

// ─── 01 Overview ────────────────────────────────────────────────────────────

export function OverviewSection({ section, data, audit }: GeoSectionProps) {
  const sc = data.detailQuery.data?.scorecard ?? null;
  const obs = sc?.observed_metrics ?? {};
  const ready = sc?.readiness_metrics ?? {};
  const recs = [...(data.recommendationsQuery.data?.recommendations ?? [])]
    .sort((a, b) => (b.priority_score ?? 0) - (a.priority_score ?? 0))
    .slice(0, 5);

  return (
    <div className="space-y-4">
      <GeoSectionHeader section={section} note={sc?.methodology_disclosure} />
      <QueryGate queries={[data.detailQuery]}>
        {/* Mandatory System A | System B separation — never combined */}
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <Card>
            <div className="mb-2 flex items-center justify-between">
              <span className="text-[12px] font-semibold text-ink-primary">System A · Site AI Readiness (audit, deterministic)</span>
              <ProvenanceBadge epistemicClass="PYTHON_VERIFIED" />
            </div>
            <ScoreRing
              label="Site AI Readiness (audit)"
              value={toScoreValue(sc?.readiness_score, sc?.readiness_grade, sc?.readiness_status, sc?.methodology_version)}
            />
            <PerPageNote />
            <div className="mt-3 grid grid-cols-2 gap-2 text-[12px]">
              <Metric label="Entity consistency" value={fmtNum(ready.entity_consistency_score)} />
              <Metric label="Content quality" value={fmtNum(ready.content_quality_score)} />
              <Metric label="Technical readiness" value={fmtNum(ready.technical_readiness_score)} />
              <Metric label="Pages analyzed" value={fmtNum(ready.pages_analyzed)} />
            </div>
          </Card>
          <Card>
            <div className="mb-2 flex items-center justify-between">
              <span className="text-[12px] font-semibold text-ink-primary">System B · Observed AI Visibility (Live Engines)</span>
              <ProvenanceBadge epistemicClass="EXTERNALLY_VERIFIED" />
            </div>
            <ScoreRing
              label="Observed GEO Performance"
              value={toScoreValue(
                sc?.observed_performance_score,
                sc?.observed_performance_grade,
                sc?.observed_performance_status,
                sc?.methodology_version,
              )}
            />
            <div className="mt-3 grid grid-cols-2 gap-2 text-[12px]">
              <Metric label="Brand mention rate" value={fmtPct(obs.brand_mention_rate_pct)} />
              <Metric label="Website citation rate" value={fmtPct(obs.citation_observation_rate_pct)} />
              <Metric label="Recommendation rate" value={fmtPct(obs.recommendation_rate_pct)} />
              <Metric label="Share of mentions" value={fmtPct(obs.target_mention_share_pct)} />
            </div>
          </Card>
        </div>
        <Callout>
          Observed visibility is never calculated from readiness. A site can be fully ready and still get zero citations in observed answers.
        </Callout>
        <KpiGrid
          stats={[
            { label: 'Platforms tested', value: (audit.platforms_tested ?? []).length, hint: (audit.platforms_tested ?? []).join(', ') || undefined },
            { label: 'Prompts executed', value: `${audit.prompts_succeeded ?? 0}/${audit.prompts_planned ?? 0}` },
            { label: 'Citations observed', value: obs.total_citations_observed ?? null },
            { label: 'Spend (USD)', value: typeof audit.spent_usd === 'number' ? audit.spent_usd.toFixed(2) : null },
          ]}
        />
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <DataTableCard
            title="Scoring dimensions"
            count={sc?.dimensions?.length}
            columns={['Dimension', 'System', 'Score', 'Sample']}
            rows={(sc?.dimensions ?? []).map((d) => [
              <span key="n" className="text-[12px]">{d.dimension_name}</span>,
              <Pill key="g">{d.scorecard_group === 'observed_performance' ? 'B · observed' : 'A · readiness'}</Pill>,
              <span key="s" className="font-mono">{fmtNum(d.score) ?? NM}</span>,
              <span key="ss" className="font-mono">{d.sample_size ?? 0}</span>,
            ])}
            emptyTitle="No dimensions scored"
            emptyDescription="Dimensions are scored once the audit finishes."
          />
          <Card title="Top recommendations">
            {recs.length === 0 ? (
              <p className="text-[12px] text-ink-muted">No recommendations generated for this audit.</p>
            ) : (
              <ul className="space-y-2">
                {recs.map((r) => (
                  <li key={r.recommendation_id} className="rounded-control border border-line-subtle bg-elevated/40 px-3 py-2 text-[12px]">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-medium text-ink-primary">{r.title}</span>
                      <Pill>{r.expected_impact} impact</Pill>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
        {audit.limitations && audit.limitations.length > 0 ? (
          <Card title="Audit limitations">
            <ul className="list-disc space-y-1 pl-5 text-[12px] text-ink-secondary">
              {audit.limitations.map((l) => (
                <li key={l}>{l}</li>
              ))}
            </ul>
          </Card>
        ) : null}
      </QueryGate>
    </div>
  );
}

/** The audit score and the per-page grader measure different things; say so wherever the audit score appears. */
function PerPageNote() {
  return (
    <p className="mt-2 text-[11px] text-ink-muted">
      Whole-site score from this audit's crawl. For a reproducible grade of one page, a draft or a prompt, use the{' '}
      <Link to="/geo/readiness" className="text-accent hover:underline">AI Readiness grader</Link>.
    </p>
  );
}

function Metric({ label, value }: { label: string; value: string | null }) {
  return (
    <div className="rounded-control bg-elevated p-2.5">
      <div className="text-[11px] text-ink-muted">{label}</div>
      <div className="mt-0.5 font-mono tabular-nums text-ink-primary">{value ?? NM}</div>
    </div>
  );
}

// ─── 02 Readiness (On-Page) ─────────────────────────────────────────────────

export function ReadinessSection({ section, data }: GeoSectionProps) {
  const sc = data.detailQuery.data?.scorecard ?? null;
  const pages = data.evidenceQuery.data?.pages ?? [];
  const core = data.coreReportQuery.data?.geo_readiness;
  const dims = (sc?.dimensions ?? []).filter((d) => d.scorecard_group !== 'observed_performance');

  return (
    <div className="space-y-4">
      <GeoSectionHeader section={section} note="What your website makes available to AI systems. It does not show whether any AI platform retrieves or cites it." />
      <QueryGate queries={[data.detailQuery, data.evidenceQuery]}>
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          <Card>
            <ScoreRing
              label="Site AI Readiness (audit)"
              value={toScoreValue(sc?.readiness_score, sc?.readiness_grade, sc?.readiness_status, sc?.methodology_version)}
            />
            <PerPageNote />
          </Card>
          <Card title="Readiness dimensions" className="lg:col-span-2">
            {dims.length === 0 ? (
              <p className="text-[12px] text-ink-muted">No readiness dimensions scored.</p>
            ) : (
              <div className="space-y-2.5">
                {dims.map((d) => (
                  <RateBar key={d.dimension_key} label={`${d.dimension_name} · weight ${d.proposed_weight_pct ?? '—'}%`} value={d.score} />
                ))}
              </div>
            )}
          </Card>
        </div>
        <Card title="Core audit readiness signals">
          {core ? (
            <dl className="grid grid-cols-1 gap-3 text-[13px] sm:grid-cols-3">
              <Metric label="llms.txt" value={core.llms_txt_status ?? null} />
              <Metric label="AI crawler access" value={core.ai_crawler_access ?? null} />
              <Metric label="Extractability" value={fmtNum(core.extractability_score)} />
            </dl>
          ) : (
            <NotMeasured status="DATA_UNAVAILABLE" reason="No completed Core audit found for this domain. Core readiness signals are unavailable." />
          )}
        </Card>
        <DataTableCard
          title="Page readiness"
          count={pages.length}
          columns={['Page', 'Type', 'Overall', 'Extractability', 'Structure', 'Trust', 'Schema', 'FAQ', 'Author', 'Updated']}
          rows={pages.map((p) => [
            <Url key="u" href={p.url} />,
            <span key="t" className="font-mono text-[11px]">{p.page_type}</span>,
            <span key="o" className="font-mono">{fmtNum(p.overall_readiness_score) ?? NM}</span>,
            <span key="e" className="font-mono">{fmtNum(p.extractability_score) ?? NM}</span>,
            <span key="s" className="font-mono">{fmtNum(p.structure_score) ?? NM}</span>,
            <span key="tr" className="font-mono">{fmtNum(p.trust_score) ?? NM}</span>,
            <span key="sc" className="text-[11px]">{(p.schema_types ?? []).join(', ') || '—'}</span>,
            <YesNo key="f" value={p.has_faq_section} />,
            <YesNo key="a" value={p.has_author_attribution} />,
            <YesNo key="d" value={p.has_updated_date} />,
          ])}
          emptyTitle="No pages analyzed"
          emptyDescription="The GEO audit did not fetch any pages for readiness analysis."
        />
      </QueryGate>
    </div>
  );
}

// ─── 08 Entity Intelligence ─────────────────────────────────────────────────

export function EntitiesSection({ section, data }: GeoSectionProps) {
  const payload = data.entitiesQuery.data;
  const s = payload?.summary;
  const entities = payload?.entities ?? [];
  return (
    <div className="space-y-4">
      <GeoSectionHeader section={section} note="Brand facts are taken from your website crawl. AI statements that conflict with confirmed facts are flagged and never overwrite them." />
      <QueryGate queries={[data.entitiesQuery]}>
        <KpiGrid
          stats={[
            { label: 'Consistency score', value: fmtNum(s?.consistency_score) },
            { label: 'Facts captured', value: s?.total_facts ?? entities.length },
            { label: 'Confirmed', value: s?.confirmed_facts ?? null },
            { label: 'Conflicts', value: s?.conflicting_facts ?? null },
          ]}
        />
        <DataTableCard
          title="Brand knowledge profile"
          count={entities.length}
          columns={['Entity', 'Type', 'Attribute', 'Value', 'Status', 'Source', 'AI conflicts']}
          rows={entities.map((e) => [
            <span key="n" className="font-medium">{e.entity_name}</span>,
            <span key="t" className="font-mono text-[11px]">{e.entity_type}</span>,
            <span key="a" className="font-mono text-[11px]">{e.attribute}</span>,
            <span key="v" className="text-[12px]">{typeof e.value === 'string' ? e.value : JSON.stringify(e.value)}</span>,
            <Pill key="s" tone={e.fact_status === 'confirmed' ? 'good' : e.fact_status === 'conflicting' ? 'bad' : 'neutral'}>{e.fact_status ?? 'unknown'}</Pill>,
            e.source_url ? <Url key="u" href={e.source_url} /> : <span key="u" className="text-[11px]">{e.source}</span>,
            <span key="c" className="font-mono">{(e.conflicting_ai_observations ?? []).length}</span>,
          ])}
          emptyTitle="No entities extracted"
          emptyDescription="No brand entity facts were extracted from the crawled pages."
        />
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <Card title={`On-site inconsistencies (${s?.inconsistencies?.length ?? 0})`}>
            {(s?.inconsistencies ?? []).length === 0 ? (
              <p className="text-[12px] text-ink-muted">No conflicting entity attributes detected across pages.</p>
            ) : (
              <ul className="space-y-2">
                {(s?.inconsistencies ?? []).map((i, idx) => (
                  <li key={idx} className="rounded-control border border-line-subtle bg-elevated/40 px-3 py-2 text-[12px]">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-medium text-ink-primary">{i.title}</span>
                      <SeverityBadge severity={normalizeSeverity(i.severity)} />
                    </div>
                    {i.detail ? <p className="mt-1 text-[11px] text-ink-secondary">{i.detail}</p> : null}
                  </li>
                ))}
              </ul>
            )}
          </Card>
          <Card title={`AI answers conflicting with confirmed facts (${s?.ai_conflicts?.length ?? 0})`}>
            {(s?.ai_conflicts ?? []).length === 0 ? (
              <p className="text-[12px] text-ink-muted">No captured AI answer contradicted confirmed brand facts.</p>
            ) : (
              <ul className="space-y-2">
                {(s?.ai_conflicts ?? []).map((c, idx) => (
                  <li key={idx} className="rounded-control border border-line-subtle bg-elevated/40 px-3 py-2 text-[12px]">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Pill>{c.platform_id}</Pill>
                      <Pill tone="bad">{c.inaccurate_claims_count ?? 0} inaccurate claim(s)</Pill>
                      <ProvenanceBadge epistemicClass="EXTERNALLY_VERIFIED" />
                    </div>
                    {c.note ? <p className="mt-1 text-[11px] text-ink-secondary">{c.note}</p> : null}
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      </QueryGate>
    </div>
  );
}

// ─── 09 Knowledge Graph ─────────────────────────────────────────────────────

export function KnowledgeGraphSection({ section, data }: GeoSectionProps) {
  const s = data.entitiesQuery.data?.summary;
  const rels = s?.relationships ?? [];
  const graph = data.citationsQuery.data?.citation_graph as
    | { nodes?: Array<{ id: string; type: string; label: string }>; edges?: Array<{ source: string; target: string; relation: string }> }
    | undefined;
  const entityNodes = (graph?.nodes ?? []).filter((n) => ['brand', 'product', 'competitor'].includes(n.type));
  const label = Object.fromEntries((graph?.nodes ?? []).map((n) => [n.id, n.label]));
  const entityEdges = (graph?.edges ?? []).filter((e) => ['OFFERS', 'MENTIONS_COMPETITOR', 'OWNED_BY'].includes(e.relation));
  const byRelation = rels.reduce<Record<string, string[]>>((acc, r) => {
    (acc[r.relation] ||= []).push(r.to);
    return acc;
  }, {});

  return (
    <div className="space-y-4">
      <GeoSectionHeader section={section} note={s?.entity_graph_summary || 'Declared entity relationships and structured-data signals from your site, plus entity links observed in the citation graph.'} />
      <QueryGate queries={[data.entitiesQuery]}>
        <KpiGrid
          stats={[
            { label: 'Declared relationships', value: rels.length },
            { label: 'Schema types', value: (s?.schema_types ?? []).length },
            { label: 'Observed entity nodes', value: entityNodes.length },
            { label: 'Consistency', value: fmtNum(s?.consistency_score) },
          ]}
        />
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <Card title={`${s?.brand_name ?? 'Brand'} · declared relationships`}>
            {rels.length === 0 ? (
              <p className="text-[12px] text-ink-muted">No entity relationships declared.</p>
            ) : (
              <div className="space-y-3">
                {Object.entries(byRelation).map(([rel, targets]) => (
                  <div key={rel}>
                    <div className="font-mono text-[11px] uppercase tracking-wider text-ink-muted">{rel.replace(/_/g, ' ')}</div>
                    <div className="mt-1 flex flex-wrap gap-1.5">
                      {targets.map((t) => (
                        <Pill key={t}>{t}</Pill>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </Card>
          <Card title="Structured data types detected">
            {(s?.schema_types ?? []).length === 0 ? (
              <NotMeasured status="DATA_UNAVAILABLE" reason="No schema.org types were found on crawled pages." />
            ) : (
              <div className="flex flex-wrap gap-1.5">
                {(s?.schema_types ?? []).map((t) => (
                  <Pill key={t} tone="good">{t}</Pill>
                ))}
              </div>
            )}
          </Card>
        </div>
        <DataTableCard
          title="Observed entity links (citation graph)"
          count={entityEdges.length}
          columns={['From', 'Relation', 'To']}
          rows={entityEdges.slice(0, 100).map((e, i) => [
            <span key={`f${i}`} className="font-mono text-[11.5px]">{label[e.source] ?? e.source}</span>,
            <Pill key={`r${i}`}>{e.relation.replace(/_/g, ' ').toLowerCase()}</Pill>,
            <span key={`t${i}`} className="font-mono text-[11.5px]">{label[e.target] ?? e.target}</span>,
          ])}
          emptyTitle="No observed entity links"
          emptyDescription="Entity links appear when captured answers cite domains that mention your brand or competitors."
        />
      </QueryGate>
    </div>
  );
}

// ─── 12 AI Crawler Access ───────────────────────────────────────────────────

const PURPOSE_LABEL: Record<string, string> = {
  SEARCH_RETRIEVAL: 'Search retrieval',
  USER_REQUESTED_FETCH: 'User fetch',
  MODEL_TRAINING: 'Training',
  GENERAL_WEB_INDEX: 'Web index',
};

export function CrawlerAccessSection({ section, data }: GeoSectionProps) {
  const e = data.bundleQuery.data?.department_artifacts?.department_e;
  const directives = data.coreReportQuery.data?.per_engine_geo?.ai_bot_directives;
  const fallbackRows: GeoCrawlerRow[] = directives?.robots_measured
    ? [
        { bot_name: 'GPTBot', purpose: 'MODEL_TRAINING', is_allowed: Boolean(directives.gptbot_allowed) },
        { bot_name: 'PerplexityBot', purpose: 'SEARCH_RETRIEVAL', is_allowed: Boolean(directives.perplexitybot_allowed) },
        { bot_name: 'ClaudeBot', purpose: 'MODEL_TRAINING', is_allowed: Boolean(directives.claudebot_allowed) },
        { bot_name: 'Google-Extended', purpose: 'MODEL_TRAINING', is_allowed: Boolean(directives.google_extended_allowed) },
      ]
    : [];
  const rows = e?.crawlers_evaluated && e.crawlers_evaluated.length > 0 ? e.crawlers_evaluated : fallbackRows;
  const usingFallback = rows === fallbackRows && rows.length > 0;

  return (
    <div className="space-y-4">
      <GeoSectionHeader
        section={section}
        note={e?.disclaimer ?? 'Crawler access checks whether AI bots may fetch your site. It does not prove retrieval or citation by any AI platform.'}
      />
      <QueryGate queries={[data.bundleQuery]}>
        <Callout>
          A blocked crawler (System A) is not the same as an AI platform that chose not to cite you (System B). See Observed Visibility for actual citations.
        </Callout>
        <KpiGrid
          stats={[
            { label: 'Search retrieval', value: e?.search_retrieval_allowed == null ? null : e.search_retrieval_allowed ? 'Allowed' : 'Blocked' },
            { label: 'User fetch', value: e?.user_fetch_allowed == null ? null : e.user_fetch_allowed ? 'Allowed' : 'Blocked' },
            { label: 'Model training', value: e?.model_training_allowed == null ? null : e.model_training_allowed ? 'Allowed' : 'Blocked' },
            { label: 'JS rendering wall', value: e?.js_rendering_wall_detected == null ? null : e.js_rendering_wall_detected ? 'Detected' : 'None' },
          ]}
        />
        {usingFallback ? (
          <NotMeasured status="INSUFFICIENT_DATA" reason="GEO audit crawler details unavailable. Showing the Core audit's robots.txt directives (4 bots only; OAI-SearchBot not evaluated)." />
        ) : null}
        <DataTableCard
          title="AI crawler evaluation"
          count={rows.length}
          columns={['Bot', 'Purpose', 'Access', 'Restriction source', 'Disallowed paths', 'Impact']}
          rows={rows.map((r) => [
            <span key="b" className="font-mono text-[12px] font-medium">{r.bot_name}</span>,
            <Pill key="p">{PURPOSE_LABEL[r.purpose ?? ''] ?? r.purpose ?? '—'}</Pill>,
            <YesNo key="a" value={r.is_allowed} yes="Allowed" no="Blocked" />,
            <span key="s" className="font-mono text-[11px]">{r.restriction_source ?? '—'}</span>,
            <span key="d" className="font-mono text-[11px]">{(r.disallowed_paths ?? []).join(', ') || '—'}</span>,
            <span key="i" className="text-[11.5px] text-ink-secondary">{r.impact_note ?? '—'}</span>,
          ])}
          emptyTitle="Crawler access not evaluated"
          emptyDescription="robots.txt could not be fetched or evaluated for this audit."
        />
        {directives ? (
          <Card title="llms.txt">
            <div className="flex flex-wrap items-center gap-2 text-[12px]">
              <YesNo value={directives.llms_txt_found} yes="Found" no="Not found" />
              {directives.llms_txt_url ? <Url href={directives.llms_txt_url} /> : null}
            </div>
          </Card>
        ) : null}
        {e?.http_error_urls && e.http_error_urls.length > 0 ? (
          <Card title={`Pages returning HTTP errors (${e.http_error_urls.length})`}>
            <ul className="space-y-0.5">
              {e.http_error_urls.slice(0, 20).map((u) => (
                <li key={u}>
                  <Url href={u} />
                </li>
              ))}
            </ul>
          </Card>
        ) : null}
      </QueryGate>
    </div>
  );
}

// ─── 17 Recommendations ─────────────────────────────────────────────────────

export function RecommendationsSection({ section, data }: GeoSectionProps) {
  const recs = [...(data.recommendationsQuery.data?.recommendations ?? [])].sort(
    (a, b) => (b.priority_score ?? 0) - (a.priority_score ?? 0),
  );
  const findings = data.findingsQuery.data?.findings ?? [];
  const findingById = Object.fromEntries(findings.map((f) => [f.finding_id, f]));
  return (
    <div className="space-y-4">
      <GeoSectionHeader section={section} provenance="RECOMMENDATION" />
      <QueryGate queries={[data.recommendationsQuery, data.findingsQuery]}>
        <KpiGrid
          stats={[
            { label: 'Recommendations', value: recs.length },
            { label: 'High impact', value: recs.filter((r) => r.expected_impact === 'high').length },
            { label: 'Low effort', value: recs.filter((r) => r.effort === 'low').length },
            { label: 'Findings', value: findings.length },
          ]}
        />
        {recs.length === 0 ? (
          <EmptyState title="No recommendations" description="The GEO audit produced no prioritized improvements." />
        ) : (
          <div className="space-y-3">
            {recs.map((r) => (
              <Card key={r.recommendation_id}>
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <div className="text-[14px] font-semibold text-ink-primary">{r.title}</div>
                    <div className="font-mono text-[11px] text-ink-muted">
                      {(r.dimension ?? '').replace(/_/g, ' ')} · {r.owner_department} · priority {fmtNum(r.priority_score) ?? '—'}
                    </div>
                  </div>
                  <div className="flex gap-1.5">
                    <Pill tone={r.expected_impact === 'high' ? 'good' : 'neutral'}>{r.expected_impact} impact</Pill>
                    <Pill>{r.effort} effort</Pill>
                  </div>
                </div>
                {r.rationale ? <p className="mt-2 text-[12.5px] text-ink-secondary">{r.rationale}</p> : null}
                {r.action_steps && r.action_steps.length > 0 ? (
                  <ol className="mt-2 list-decimal space-y-0.5 pl-5 text-[12px] text-ink-primary">
                    {r.action_steps.map((s) => (
                      <li key={s}>{s}</li>
                    ))}
                  </ol>
                ) : null}
                {(r.finding_ids ?? []).length > 0 ? (
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {(r.finding_ids ?? []).map((id) => {
                      const f = findingById[id];
                      return f ? (
                        <span key={id} className="inline-flex items-center gap-1 text-[11px] text-ink-secondary">
                          <SeverityBadge severity={normalizeSeverity(f.severity === 'informational' ? 'INFO' : f.severity)} />
                          {f.title}
                          {f.is_hypothesis ? <ProvenanceBadge epistemicClass="HYPOTHESIS" /> : null}
                        </span>
                      ) : null;
                    })}
                  </div>
                ) : null}
              </Card>
            ))}
          </div>
        )}
      </QueryGate>
    </div>
  );
}

// ─── 18 Change Monitoring ───────────────────────────────────────────────────

function delta(a: number | null | undefined, b: number | null | undefined): string | null {
  if (typeof a !== 'number' || typeof b !== 'number') return null;
  const d = Math.round((b - a) * 10) / 10;
  return d >= 0 ? `+${d}` : String(d);
}

export function ChangesSection({ section, data }: GeoSectionProps) {
  const history = data.historyQuery.data?.history ?? [];
  const alerts = data.alertsQuery.data?.alerts ?? [];
  const schedules = data.schedulesQuery.data?.schedules ?? [];
  const [prev, curr] = history.length >= 2 ? [history[history.length - 2], history[history.length - 1]] : [null, null];
  const comparable =
    prev && curr ? prev.methodology_version === curr.methodology_version : true;

  return (
    <div className="space-y-4">
      <GeoSectionHeader section={section} />
      <QueryGate queries={[data.historyQuery, data.alertsQuery, data.schedulesQuery]}>
        {prev && curr ? (
          <>
            <KpiGrid
              stats={[
                { label: 'Readiness Δ (A)', value: delta(prev.readiness_score, curr.readiness_score) },
                { label: 'Observed Δ (B)', value: delta(prev.observed_performance_score, curr.observed_performance_score) },
                { label: 'Mention rate Δ', value: delta(prev.mention_rate_pct, curr.mention_rate_pct) },
                { label: 'Citation rate Δ', value: delta(prev.citation_rate_pct, curr.citation_rate_pct) },
              ]}
            />
            <p className="text-[11px] text-ink-muted">
              Comparing {fmtDate(prev.created_at)} → {fmtDate(curr.created_at)}. Platforms: {(prev.platforms_tested ?? []).join(', ') || '—'} →{' '}
              {(curr.platforms_tested ?? []).join(', ') || '—'}.
            </p>
            {!comparable ? (
              <NotMeasured status="INSUFFICIENT_DATA" reason="Methodology version changed between runs. These deltas are not strictly comparable." />
            ) : null}
          </>
        ) : (
          <NotMeasured status="INSUFFICIENT_DATA" reason="At least two GEO audits for this domain are needed to compute changes." />
        )}
        <DataTableCard
          title="Detected changes & alerts"
          count={alerts.length}
          columns={['Type', 'Change', 'Platform', 'Severity', 'Detected']}
          rows={alerts.map((a) => [
            <Pill key="t">{a.alert_type.replace(/_/g, ' ')}</Pill>,
            <div key="c">
              <div className="text-[12.5px] font-medium">{a.title}</div>
              {a.description ? <div className="text-[11px] text-ink-secondary">{a.description}</div> : null}
            </div>,
            <span key="p" className="font-mono text-[11px]">{a.platform_id ?? '—'}</span>,
            <SeverityBadge key="s" severity={normalizeSeverity(a.severity === 'informational' ? 'INFO' : a.severity)} />,
            <span key="d" className="font-mono text-[11px]">{fmtDate(a.created_at) ?? '—'}</span>,
          ])}
          emptyTitle="No changes detected"
          emptyDescription="Alerts are produced when an audit completes and differs from the previous run (new/lost mentions and citations, competitor shifts, misinformation)."
        />
        <Card title="Monitoring schedules">
          {schedules.length === 0 ? (
            <p className="text-[12px] text-ink-muted">No monitoring schedules saved for this domain.</p>
          ) : (
            <ul className="space-y-1.5 text-[12px]">
              {schedules.map((s) => (
                <li key={s.schedule_id} className="flex flex-wrap items-center gap-2">
                  <Pill>{s.cadence}</Pill>
                  <span className="font-mono text-[11px]">{(s.platforms ?? []).join(', ')}</span>
                  <span className="text-ink-muted">last run {fmtDate(s.last_run_at) ?? 'never'}</span>
                </li>
              ))}
            </ul>
          )}
          <p className="mt-2 text-[11px] text-ink-muted">Schedules are saved but not run automatically yet, so no next-run time is shown.</p>
        </Card>
      </QueryGate>
    </div>
  );
}

// ─── 19 Audit History ───────────────────────────────────────────────────────

export function HistorySection({ section, data, onSelectAudit }: GeoSectionProps & { onSelectAudit: (id: string) => void }) {
  const history: GeoHistoryRow[] = [...(data.historyQuery.data?.history ?? [])].reverse();
  return (
    <div className="space-y-4">
      <GeoSectionHeader
        section={section}
        note="Every GEO run for this domain. Prompt suite, providers, models and sampling can differ between runs, so compare with care."
      />
      <QueryGate queries={[data.historyQuery]}>
        <DataTableCard
          title="GEO audit runs"
          count={history.length}
          columns={['Run', 'Status', 'Readiness (A)', 'Observed (B)', 'Mention', 'Citation', 'Platforms', 'Methodology', '']}
          rows={history.map((h) => [
            <span key="d" className="font-mono text-[11.5px]">{fmtDate(h.created_at) ?? h.audit_id}</span>,
            <Pill key="s">{h.status ?? '—'}</Pill>,
            <span key="r" className="font-mono">{fmtNum(h.readiness_score) ?? NM}</span>,
            <span key="o" className="font-mono">{fmtNum(h.observed_performance_score) ?? NM}</span>,
            <span key="m" className="font-mono">{fmtPct(h.mention_rate_pct) ?? NM}</span>,
            <span key="c" className="font-mono">{fmtPct(h.citation_rate_pct) ?? NM}</span>,
            <span key="p" className="font-mono text-[11px]">{(h.platforms_tested ?? []).join(', ') || '—'}</span>,
            <span key="v" className="font-mono text-[11px]">{h.methodology_version ?? '—'}</span>,
            <button
              key="b"
              type="button"
              onClick={() => onSelectAudit(h.audit_id)}
              className="rounded-control border border-line-subtle bg-surface px-2 py-0.5 text-[11px] font-medium text-accent hover:bg-elevated"
            >
              Open
            </button>,
          ])}
          emptyTitle="No history"
          emptyDescription="No GEO audits recorded for this domain yet."
        />
      </QueryGate>
    </div>
  );
}
