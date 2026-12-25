import { AuthorityDataPanel } from "./AuthorityDataPanel";
import { PageChangesCard } from "./PageChangesCard";
import { useState } from "react";
import { NotMeasured } from "@/components/trust/NotMeasured";
import { SeverityBadge } from "@/components/trust/SeverityBadge";
import type { ForensicFinding } from "@/components/drawers/FindingDetailContent";
import {
  DataTableCard,
  KpiGrid,
  SeoSectionLayout,
  normalizeSeverity,
} from "./SeoSectionLayout";
import type { SeoSectionMeta } from "./seoSections";
import type {
  AuditComparePayload,
  ExternalAuthorityReport,
  SeoConnectorStatus,
  SeoHistoryResponse,
  SeoRemediationTask,
  SeoReportPayload,
} from "./seoTypes";

export interface ExtendedSectionsProps {
  section: SeoSectionMeta;
  engineMode: "Core" | "SEO Engine";
  report: SeoReportPayload | undefined;
  findings: ForensicFinding[];
  onSelectFinding: (f: ForensicFinding) => void;
  tasks: SeoRemediationTask[];
  externalAuthority: ExternalAuthorityReport | undefined;
  connectors: SeoConnectorStatus[] | undefined;
  history: SeoHistoryResponse | undefined;
  compareData: AuditComparePayload | undefined;
  onNavigate: (path: string) => void;
  onSelectAudit: (auditId: string) => void;
}

export function SeoExtendedSections(props: ExtendedSectionsProps) {
  const {
    section,
    engineMode,
    report,
    findings,
    onSelectFinding,
    tasks,
    externalAuthority,
    connectors,
    history,
    compareData,
    onNavigate,
    onSelectAudit,
  } = props;

  const [severityFilter, setSeverityFilter] = useState<string>("ALL");
  const navHistory = () => onNavigate("/seo/history");

  // 11. International SEO
  if (section.id === "international") {
    const intl = report?.international_seo;
    const isNotApplicable =
      !intl ||
      intl.status === "NOT_APPLICABLE" ||
      (!intl.is_multilingual && !intl.total_pages_with_hreflang);

    return (
      <SeoSectionLayout
        section={section}
        engineMode={engineMode}
        findings={findings}
        onSelectFinding={onSelectFinding}
        history={history}
        onNavigateHistory={navHistory}
        impactNote={intl?.summary}
        summary={
          <div className="space-y-3">
            <KpiGrid
              stats={[
                {
                  label: "Multilingual",
                  value: intl?.is_multilingual ? "Yes" : "No",
                },
                {
                  label: "Hreflang Locales",
                  value: intl?.locales_detected?.length ?? 0,
                },
                {
                  label: "Pages w/ Hreflang",
                  value: intl?.total_pages_with_hreflang ?? 0,
                },
                {
                  label: "x-default / Return Tags",
                  value: isNotApplicable
                    ? "N/A"
                    : intl
                      ? `${intl.has_x_default ? "Yes" : "No"} / ${intl.return_tags_healthy ? "Healthy" : "Issues"}`
                      : "—",
                },
              ]}
            />
            {isNotApplicable ? (
              <NotMeasured
                status="NOT_MEASURED"
                reason="No hreflang or multi-locale implementation was observed on the crawled pages. International SEO validation applies only when locale alternates are present."
              />
            ) : null}
          </div>
        }
        dataTable={
          <DataTableCard
            title="Hreflang Matrix & Validation"
            count={intl?.matrix?.length ?? 0}
            columns={[
              "URL",
              "Declared Lang",
              "Alternates",
              "x-default",
              "Return Tags",
              "Canonical Aligned",
            ]}
            rows={(intl?.matrix ?? []).slice(0, 30).map((m) => [
              <span key="u" className="font-mono text-[11px] break-all">
                {m.url}
              </span>,
              <span key="l" className="font-mono text-[11px]">
                {m.declared_lang || "—"}
              </span>,
              <span key="a" className="font-mono tabular-nums">
                {m.alternates_count}
              </span>,
              <span key="x">
                {m.alternates_count > 0
                  ? m.has_x_default
                    ? "Yes"
                    : "No"
                  : "N/A"}
              </span>,
              <span key="r">
                {m.alternates_count > 0
                  ? m.return_tags_valid
                    ? "Valid"
                    : "Missing"
                  : "N/A"}
              </span>,
              <span key="c">
                {m.canonical_aligned ? "Aligned" : "Conflict"}
              </span>,
            ])}
            emptyTitle="No hreflang entries detected"
            emptyDescription="Pages with link rel='alternate' hreflang tags will be audited here."
          />
        }
      />
    );
  }

  // 12. Images & Media
  if (section.id === "media") {
    const media = report?.media_assets;
    const total = media?.total_images_analyzed ?? 0;
    const modernPct =
      total > 0 && typeof media?.modern_format_count === "number"
        ? `${Math.round((media.modern_format_count / total) * 100)}%`
        : "—";

    const describeMediaIssues = (
      img: NonNullable<NonNullable<typeof media>["flagged_images"]>[number],
    ): string => {
      if (img.issue) return img.issue;
      const reasons: string[] = [];
      if (img.has_alt === false) reasons.push("Missing alt text");
      if (img.has_dimensions === false)
        reasons.push("Missing width/height (CLS)");
      if (img.is_modern_format === false) {
        reasons.push(
          `Legacy format (${(img.format || "non-modern").toUpperCase()})`,
        );
      }
      if (img.is_insecure_http) reasons.push("Insecure HTTP (mixed content)");
      return reasons.length > 0 ? reasons.join(" · ") : "Flagged";
    };

    const mediaRecommendations = [
      ...(media?.mixed_content_count
        ? [
            {
              title: `${media.mixed_content_count} image(s) served over insecure HTTP`,
              detail:
                "Update image URLs to HTTPS to eliminate mixed-content warnings and security downgrades.",
              priority: "HIGH",
            },
          ]
        : []),
      ...(media?.missing_dimensions_count
        ? [
            {
              title: `${media.missing_dimensions_count} image(s) missing width/height attributes (CLS risk)`,
              detail:
                "Add explicit width and height attributes (or CSS aspect-ratio) to reserve layout space and prevent Cumulative Layout Shift.",
              priority: "MEDIUM",
            },
          ]
        : []),
      ...(media?.non_modern_format_count
        ? [
            {
              title: `${media.non_modern_format_count} image(s) using legacy formats (PNG/JPEG)`,
              detail:
                "Serve WebP or AVIF via CDN image optimization or <picture> elements to reduce transfer size and improve LCP.",
              priority: "MEDIUM",
            },
          ]
        : []),
      ...(media?.missing_alt_count
        ? [
            {
              title: `${media.missing_alt_count} informative image(s) missing alt text`,
              detail:
                'Provide concise, descriptive alt text for informative images (or alt="" for purely decorative graphics).',
              priority: "MEDIUM",
            },
          ]
        : []),
    ];

    return (
      <SeoSectionLayout
        section={section}
        engineMode={engineMode}
        findings={findings}
        onSelectFinding={onSelectFinding}
        history={history}
        onNavigateHistory={navHistory}
        impactNote={media?.summary}
        recommendations={mediaRecommendations}
        summary={
          <KpiGrid
            stats={[
              { label: "Images Analyzed", value: media?.total_images_analyzed },
              { label: "Missing Alt Text", value: media?.missing_alt_count },
              {
                label: "Missing Dimensions (CLS)",
                value: media?.missing_dimensions_count,
              },
              {
                label: "Modern Formats",
                value: modernPct,
                hint: `${media?.modern_format_count ?? 0} modern / ${media?.non_modern_format_count ?? 0} legacy`,
              },
            ]}
          />
        }
        dataTable={
          <DataTableCard
            title="Flagged Images & Media Issues"
            count={
              media?.flagged_images?.length ??
              media?.missing_alt_images?.length ??
              0
            }
            columns={["Page URL", "Image Source", "Format", "Issue"]}
            rows={
              (media?.flagged_images ?? []).length > 0
                ? (media?.flagged_images ?? []).slice(0, 35).map((img) => [
                    <span key="p" className="font-mono text-[11px] break-all">
                      {img.page_url || "—"}
                    </span>,
                    <span
                      key="s"
                      className="font-mono text-[11px] break-all text-ink-secondary"
                    >
                      {img.url || img.image_url || img.src || "—"}
                    </span>,
                    <span key="f" className="font-mono text-[11px]">
                      {img.format || "—"}
                    </span>,
                    <span key="i" className="text-ink-secondary">
                      {describeMediaIssues(img)}
                    </span>,
                  ])
                : (media?.missing_alt_images ?? []).slice(0, 35).map((img) => [
                    <span key="p" className="font-mono text-[11px] break-all">
                      {img.page_url || img.url || "—"}
                    </span>,
                    <span
                      key="s"
                      className="font-mono text-[11px] break-all text-ink-secondary"
                    >
                      {img.src || "—"}
                    </span>,
                    <span key="f" className="font-mono text-[11px]">
                      —
                    </span>,
                    <span key="i" className="text-ink-secondary">
                      Missing alt text
                    </span>,
                  ])
            }
            emptyTitle="No flagged media assets"
            emptyDescription="All inspected images passed alt text, dimension, and mixed-content checks."
          />
        }
      />
    );
  }

  // 13. Mobile SEO
  if (section.id === "mobile") {
    const pages = report?.crawl_manifest?.pages ?? [];
    const withViewport = pages.filter((p) => Boolean(p.viewport)).length;
    const jsDiscrepancies = pages.filter((p) =>
      Boolean(p.rendering_discrepancy),
    ).length;
    const mobileViewport = report?.visual_ux?.viewports?.mobile;
    const mobileDefects = mobileViewport?.detected_defects ?? [];
    const allViewportDefects = Object.values(
      report?.visual_ux?.viewports ?? {},
    ).flatMap((vp) =>
      (vp.detected_defects ?? []).map((defect) => ({
        device: `${vp.device} (${vp.width}×${vp.height})`,
        defect,
      })),
    );

    return (
      <SeoSectionLayout
        section={section}
        engineMode={engineMode}
        findings={findings}
        onSelectFinding={onSelectFinding}
        history={history}
        onNavigateHistory={navHistory}
        impactNote={
          allViewportDefects.length > 0
            ? `Detected ${allViewportDefects.length} viewport UX defect(s) across tested devices (${mobileDefects.length} on mobile).`
            : undefined
        }
        recommendations={allViewportDefects.slice(0, 8).map((d) => ({
          title: `Fix viewport defect on ${d.device}`,
          detail: d.defect,
          priority: "HIGH",
        }))}
        summary={
          <div className="space-y-3">
            <KpiGrid
              stats={[
                {
                  label: "Viewport Coverage",
                  value:
                    pages.length > 0 ? `${withViewport}/${pages.length}` : "—",
                },
                { label: "Render Discrepancies", value: jsDiscrepancies },
                {
                  label: "Mobile UX Defects",
                  value: mobileViewport ? mobileDefects.length : "—",
                },
                {
                  label: "Tested Devices",
                  value:
                    report?.visual_ux?.tested_devices?.join(", ") ||
                    "Static HTML only",
                },
              ]}
            />
            {!mobileViewport ? (
              <NotMeasured
                status="NOT_MEASURED"
                reason="Headless mobile viewport visual inspection was not captured for this audit. Showing HTML viewport meta and rendering status from crawled pages."
              />
            ) : null}
          </div>
        }
        dataTable={
          <DataTableCard
            title="Mobile Viewport & Rendering Audit"
            count={pages.length}
            columns={["URL", "Viewport Meta", "Render Status", "Mobile Notes"]}
            rows={pages.slice(0, 30).map((p) => [
              <span key="u" className="font-mono text-[11px] break-all">
                {p.url}
              </span>,
              <span
                key="v"
                className="font-mono text-[11px] text-ink-secondary"
              >
                {p.viewport || "Missing"}
              </span>,
              <span key="r" className="font-mono text-[11px]">
                {p.render_status || "static_ok"}
              </span>,
              <span key="n" className="text-ink-secondary">
                {p.rendering_discrepancy
                  ? "Raw vs rendered DOM delta detected"
                  : "Consistent"}
              </span>,
            ])}
            emptyTitle="No crawled pages to inspect"
            emptyDescription="Run an audit to inspect mobile viewport configuration and rendering parity."
          />
        }
      />
    );
  }

  // 14. Security & HTTPS
  if (section.id === "security") {
    const sec = report?.security_audit;
    const headerRows = sec
      ? [
          [
            "Strict-Transport-Security (HSTS)",
            sec.hsts_enabled ? "Present" : "Missing",
            sec.hsts_header || "—",
          ],
          [
            "Content-Security-Policy (CSP)",
            sec.csp_enabled ? "Present" : "Missing",
            sec.csp_header || "—",
          ],
          [
            "X-Frame-Options",
            sec.x_frame_options ? "Present" : "Missing",
            sec.x_frame_options || "—",
          ],
          [
            "X-Content-Type-Options",
            sec.x_content_type_options ? "Present" : "Missing",
            sec.x_content_type_options || "—",
          ],
          [
            "Referrer-Policy",
            sec.referrer_policy ? "Present" : "Missing",
            sec.referrer_policy || "—",
          ],
          [
            "Permissions-Policy",
            sec.permissions_policy ? "Present" : "Missing",
            sec.permissions_policy || "—",
          ],
        ]
      : [];

    const presentHeaders = new Set<string>([
      ...(sec?.hsts_enabled ? ["strict-transport-security"] : []),
      ...(sec?.csp_enabled ? ["content-security-policy"] : []),
      ...(sec?.x_frame_options ? ["x-frame-options"] : []),
      ...(sec?.x_content_type_options ? ["x-content-type-options"] : []),
      ...(sec?.referrer_policy ? ["referrer-policy"] : []),
      ...(sec?.permissions_policy ? ["permissions-policy"] : []),
    ]);

    const recList = Object.entries(sec?.recommended_headers ?? {})
      .filter(([k]) => !presentHeaders.has(k.toLowerCase()))
      .map(([k, v]) => ({
        title: `Configure ${k}`,
        detail: v,
        priority: "MEDIUM",
      }));

    return (
      <SeoSectionLayout
        section={section}
        engineMode={engineMode}
        findings={findings}
        onSelectFinding={onSelectFinding}
        history={history}
        onNavigateHistory={navHistory}
        impactNote={sec?.summary}
        recommendations={recList}
        summary={
          <KpiGrid
            stats={[
              {
                label: "Security Score / Grade",
                value: sec ? `${sec.score ?? "—"} (${sec.grade ?? "—"})` : "—",
              },
              {
                label: "HSTS Enabled",
                value: sec ? (sec.hsts_enabled ? "Yes" : "No") : "—",
              },
              {
                label: "CSP Enabled",
                value: sec ? (sec.csp_enabled ? "Yes" : "No") : "—",
              },
              {
                label: "Insecure Cookies",
                value: sec?.insecure_cookies?.length ?? 0,
              },
            ]}
          />
        }
        dataTable={
          <DataTableCard
            title="HTTP Security Headers Matrix"
            count={headerRows.length}
            columns={["Header", "Status", "Observed Value"]}
            rows={headerRows.map(([name, st, val]) => [
              <span key="n" className="font-mono text-[11px] font-medium">
                {name}
              </span>,
              <span
                key="s"
                className={
                  st === "Present"
                    ? "text-ink-primary"
                    : "text-[var(--sev-high)]"
                }
              >
                {st}
              </span>,
              <span
                key="v"
                className="font-mono text-[11px] break-all text-ink-secondary"
              >
                {val}
              </span>,
            ])}
            emptyTitle="Security headers not measured"
            emptyDescription="Run an audit to inspect HTTPS and response security headers."
          />
        }
      />
    );
  }

  // 15. Competitor Intelligence
  if (section.id === "competitors") {
    const parity = report?.competitor_seo_parity;
    const peers = parity?.competitors ?? [];
    const rivalCount = peers.filter((p) => !p.is_target).length;

    return (
      <SeoSectionLayout
        section={section}
        engineMode={engineMode}
        findings={findings}
        onSelectFinding={onSelectFinding}
        history={history}
        onNavigateHistory={navHistory}
        impactNote={parity?.strategic_takeaway}
        recommendations={(parity?.critical_deficits ?? []).map((d) => ({
          title: "Close competitive SEO deficit",
          detail: d,
          priority: "HIGH",
        }))}
        summary={
          <div className="space-y-3">
            <KpiGrid
              stats={[
                { label: "Peers Compared", value: rivalCount },
                {
                  label: "Target Rank",
                  value:
                    rivalCount > 0 && parity?.target_rank
                      ? `#${parity.target_rank}`
                      : "—",
                },
                { label: "Peer Avg Score", value: parity?.peer_avg_seo_score },
                {
                  label: "Deficits Flagged",
                  value: parity?.critical_deficits?.length ?? 0,
                },
              ]}
            />
            {peers.length === 0 ? (
              <NotMeasured
                status="NOT_CONFIGURED"
                reason="No competitor domains were benchmarked in this audit. Add competitors in the Competitor Intelligence workspace to compare organic SEO parity."
                actionLabel="Open Competitor Workspace"
                onAction={() => onNavigate("/competitors")}
              />
            ) : null}
          </div>
        }
        dataTable={
          <DataTableCard
            title="Organic SEO Parity Matrix"
            count={peers.length}
            columns={[
              "Domain",
              "Overall SEO",
              "Technical",
              "On-Page",
              "Schema",
              "Avg TTFB",
              "Avg Words",
            ]}
            rows={peers.map((c) => [
              <span key="d" className="font-mono text-[11px] font-medium">
                {c.domain} {c.is_target ? "(Target)" : ""}
              </span>,
              <span key="o" className="font-mono font-semibold tabular-nums">
                {c.overall_seo_score ?? "—"}
              </span>,
              <span key="t" className="font-mono tabular-nums">
                {c.technical_health_score ?? "—"}
              </span>,
              <span key="p" className="font-mono tabular-nums">
                {c.onpage_score ?? "—"}
              </span>,
              <span key="s" className="font-mono tabular-nums">
                {c.schema_score ?? "—"}
              </span>,
              <span key="ms" className="font-mono tabular-nums">
                {typeof c.avg_ttfb_ms === "number"
                  ? `${Math.round(c.avg_ttfb_ms)} ms`
                  : "—"}
              </span>,
              <span key="w" className="font-mono tabular-nums">
                {c.avg_word_count ?? "—"}
              </span>,
            ])}
            emptyTitle="No competitor parity rows"
            emptyDescription="Supply competitor URLs when launching an audit to populate organic parity comparisons."
          />
        }
      />
    );
  }

  // 16. Backlink Intelligence
  if (section.id === "backlinks") {
    const auth = externalAuthority ?? report?.external_authority ?? undefined;
    const bl = auth?.backlinks;
    const connectedProviders = (connectors ?? []).filter(
      (c) =>
        c.connected || String(c.status ?? "").toUpperCase() === "CONNECTED",
    );
    const hasBacklinkData = Boolean(
      bl &&
      (typeof bl.referring_domains === "number" ||
        typeof bl.total_backlinks === "number"),
    );
    const envReadyBacklink = (connectors ?? []).find(
      (c) =>
        c.env_available &&
        !(
          c.connected || String(c.status ?? "").toUpperCase() === "CONNECTED"
        ) &&
        /backlink|ahrefs|semrush|moz|dataforseo/i.test(
          `${c.provider_id} ${c.label ?? ""}`,
        ),
    );

    return (
      <>
        <SeoSectionLayout
          section={section}
          engineMode={engineMode}
          findings={findings}
          onSelectFinding={onSelectFinding}
          history={history}
          onNavigateHistory={navHistory}
          impactNote={
            hasBacklinkData
              ? auth?.summary
              : "Backlink authority is NOT MEASURED — no authorized backlink provider is connected. Do not interpret 0 issues as a healthy backlink profile."
          }
          recommendations={
            !hasBacklinkData
              ? [
                  {
                    title: envReadyBacklink
                      ? `Activate ${envReadyBacklink.label ?? envReadyBacklink.provider_id} (Server .env Ready)`
                      : "Connect an authorized backlink provider (DataForSEO, Ahrefs, or Moz)",
                    detail: envReadyBacklink
                      ? "Server .env credentials are already available. Open Integrations to activate in 1 click and sync live referring domains and anchor distributions."
                      : "Backlink metrics are never fabricated. Connect an external authority provider in Integrations to measure referring domains, dofollow ratio, and link velocity.",
                    priority: "MEDIUM",
                  },
                ]
              : undefined
          }
          summary={
            <div className="space-y-3">
              <KpiGrid
                stats={[
                  { label: "Referring Domains", value: bl?.referring_domains },
                  { label: "Total Backlinks", value: bl?.total_backlinks },
                  {
                    label: "Dofollow Ratio",
                    value:
                      typeof bl?.dofollow_ratio === "number"
                        ? `${Math.round(bl.dofollow_ratio * 100)}%`
                        : "—",
                  },
                  {
                    label: "Connected SEO Providers",
                    value: connectedProviders.length,
                  },
                ]}
              />
              {!hasBacklinkData ? (
                <NotMeasured
                  status="NOT_CONFIGURED"
                  reason={
                    envReadyBacklink
                      ? `${envReadyBacklink.label ?? envReadyBacklink.provider_id} has server .env credentials ready for 1-click connection. Connect it in Integrations to stream live backlink data.`
                      : "No authorized backlink intelligence provider (DataForSEO, Ahrefs, or Moz) is connected for this workspace. Backlink metrics are never fabricated."
                  }
                  actionLabel={
                    envReadyBacklink
                      ? "Activate in Integrations"
                      : "Connect Provider"
                  }
                  onAction={() => onNavigate("/integrations")}
                />
              ) : null}
            </div>
          }
          dataTable={
            <DataTableCard
              title="Top Referring Domains"
              count={bl?.top_referring_domains?.length ?? 0}
              columns={["Referring Domain", "Backlinks", "Authority"]}
              rows={(bl?.top_referring_domains ?? []).slice(0, 30).map((d) => [
                <span key="d" className="font-mono text-[11px]">
                  {d.domain}
                </span>,
                <span key="l" className="font-mono tabular-nums">
                  {d.links ?? "—"}
                </span>,
                <span key="a" className="font-mono tabular-nums">
                  {d.authority ?? "—"}
                </span>,
              ])}
              emptyTitle="No referring domain records"
              emptyDescription="Connect an authorized backlink provider and sync to inspect referring domains and anchor distributions."
            />
          }
        />
        <AuthorityDataPanel
          domain={history?.domain || report?.domain || null}
        />
      </>
    );
  }

  // 17. Sitemaps & Robots
  if (section.id === "sitemaps-robots") {
    const manifest = report?.crawl_manifest;
    const orph = report?.orphan_pages;
    const idx = report?.indexation_intelligence;
    const exclusions = Object.entries(manifest?.exclusion_breakdown ?? {});

    return (
      <SeoSectionLayout
        section={section}
        engineMode={engineMode}
        findings={findings}
        onSelectFinding={onSelectFinding}
        history={history}
        onNavigateHistory={navHistory}
        impactNote={orph?.summary}
        summary={
          <KpiGrid
            stats={[
              {
                label: "robots.txt Found",
                value: manifest?.robots_txt_found ? "Yes" : "No",
              },
              {
                label: "XML Sitemap Found",
                value: manifest?.sitemap_found ? "Yes" : "No",
              },
              {
                label: "Sitemap URLs",
                value:
                  orph?.total_sitemap_urls ??
                  manifest?.sitemap_urls?.length ??
                  0,
              },
              {
                label: "Blocked by Robots",
                value: idx?.blocked_by_robots_count ?? 0,
              },
            ]}
          />
        }
        dataTable={
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <section className="rounded-card border border-line-subtle bg-surface p-5">
              <h3 className="text-[14px] font-semibold text-ink-primary">
                robots.txt Directives
              </h3>
              {manifest?.robots_txt_content ? (
                <pre className="mt-3 max-h-64 overflow-auto rounded bg-elevated p-3 font-mono text-[11px] text-ink-primary">
                  {manifest.robots_txt_content}
                </pre>
              ) : (
                <div className="mt-3">
                  <NotMeasured
                    status="DATA_UNAVAILABLE"
                    reason="No robots.txt body was captured for this domain during crawl."
                  />
                </div>
              )}
            </section>

            <DataTableCard
              title="Crawl Exclusions & Sitemap Orphans"
              count={exclusions.length + (manifest?.orphan_urls?.length ?? 0)}
              columns={["Category / URL", "Count / Status"]}
              rows={[
                ...exclusions.map(([k, v]) => [
                  <span key="k" className="font-mono text-[11px]">
                    {k}
                  </span>,
                  <span key="v" className="font-mono tabular-nums">
                    {v}
                  </span>,
                ]),
                ...(manifest?.orphan_urls ?? []).slice(0, 15).map((u) => [
                  <span key="u" className="font-mono text-[11px] break-all">
                    {u}
                  </span>,
                  <span key="s" className="text-ink-secondary">
                    Sitemap URL not linked internally
                  </span>,
                ]),
              ]}
              emptyTitle="No crawl exclusions or sitemap orphans"
              emptyDescription="Sitemap discovery and robots directives reported no blocked or orphan URLs."
            />
          </div>
        }
      />
    );
  }

  // 18. Change Monitoring
  if (section.id === "changes") {
    const reg = report?.regression_report;
    const regressions = compareData?.regressions ?? reg?.regressions ?? [];
    const driftAlerts = compareData?.alerts ?? [];
    const pageChanges = compareData?.page_changes;
    const hasBaseline = Boolean(
      history?.has_history || compareData || reg?.has_regression,
    );

    return (
      <SeoSectionLayout
        section={section}
        engineMode={engineMode}
        findings={findings}
        onSelectFinding={onSelectFinding}
        history={history}
        onNavigateHistory={navHistory}
        impactNote={compareData?.summary || reg?.summary}
        summary={
          <div className="space-y-3">
            <KpiGrid
              stats={[
                {
                  label: "Score Delta",
                  value:
                    typeof (
                      compareData?.score_delta ?? history?.score_delta
                    ) === "number"
                      ? `${(compareData?.score_delta ?? history?.score_delta ?? 0) >= 0 ? "+" : ""}${compareData?.score_delta ?? history?.score_delta}`
                      : "—",
                },
                {
                  label: "New Findings",
                  value: compareData?.new_findings_count,
                },
                {
                  label: "Resolved Findings",
                  value: compareData?.resolved_findings_count,
                },
                {
                  label: "Regressions / Drift Alerts",
                  value: regressions.length + driftAlerts.length,
                },
              ]}
            />
            {!hasBaseline ? (
              <NotMeasured
                status="INSUFFICIENT_DATA"
                reason="At least two completed audits for this domain are required to compute SEO regressions, metadata drift, and finding diffs."
              />
            ) : null}
          </div>
        }
        dataTable={
          <div className="space-y-4">
          <DataTableCard
            title="Detected Regressions & Structural Drift"
            count={regressions.length + driftAlerts.length}
            columns={[
              "Signal / Metric",
              "Previous",
              "Current",
              "Delta / Note",
              "Severity",
            ]}
            rows={[
              ...regressions.map((r) => [
                <span key="m" className="font-medium">
                  {r.title || r.metric || "Regression"}
                </span>,
                <span key="p" className="font-mono tabular-nums">
                  {r.previous ?? "—"}
                </span>,
                <span key="c" className="font-mono tabular-nums">
                  {r.current ?? "—"}
                </span>,
                <span key="d" className="font-mono tabular-nums">
                  {r.delta ?? "—"}
                </span>,
                r.severity ? (
                  <SeverityBadge
                    key="s"
                    severity={normalizeSeverity(r.severity)}
                  />
                ) : (
                  "—"
                ),
              ]),
              ...driftAlerts.map((a) => [
                <span key="m" className="font-medium">
                  {a.alert_type?.replaceAll("_", " ").toLowerCase() || "structural drift"}
                </span>,
                <span key="p" className="break-all">{a.previous_val ?? "—"}</span>,
                <span key="c" className="break-all">{a.current_val ?? "—"}</span>,
                <span key="d" className="text-ink-secondary">
                  {a.message || "Drift detected"}
                </span>,
                a.severity ? (
                  <SeverityBadge
                    key="s"
                    severity={normalizeSeverity(a.severity)}
                  />
                ) : (
                  "—"
                ),
              ]),
            ]}
            emptyTitle="No regressions detected"
            emptyDescription="No score drops or structural SEO regressions were detected against the baseline run."
          />
          {pageChanges ? <PageChangesCard data={pageChanges} /> : null}
          </div>
        }
      />
    );
  }

  // 19. Issues & Opportunities
  if (section.id === "issues") {
    const filtered =
      severityFilter === "ALL"
        ? findings
        : findings.filter(
            (f) => String(f.severity ?? "").toUpperCase() === severityFilter,
          );

    const critCount = findings.filter(
      (f) => String(f.severity ?? "").toUpperCase() === "CRITICAL",
    ).length;
    const highCount = findings.filter(
      (f) => String(f.severity ?? "").toUpperCase() === "HIGH",
    ).length;
    const opps = report?.growth_opportunities ?? [];

    return (
      <SeoSectionLayout
        section={section}
        engineMode={engineMode}
        findings={filtered}
        onSelectFinding={onSelectFinding}
        tasks={tasks}
        history={history}
        onNavigateHistory={navHistory}
        hideEvidenceAndRecommendations
        summary={
          <KpiGrid
            stats={[
              { label: "Total SEO Findings", value: findings.length },
              {
                label: "Critical / High",
                value: `${critCount} / ${highCount}`,
              },
              { label: "Remediation Tasks", value: tasks.length },
              { label: "Growth Opportunities", value: opps.length },
            ]}
          />
        }
        dataTable={
          <div className="space-y-4">
            <DataTableCard
              title="Prioritized SEO Issues"
              count={filtered.length}
              headerAction={
                <div className="flex items-center gap-1">
                  {(["ALL", "CRITICAL", "HIGH", "MEDIUM", "LOW"] as const).map(
                    (sev) => (
                      <button
                        key={sev}
                        type="button"
                        onClick={() => setSeverityFilter(sev)}
                        className={`rounded-control px-2 py-1 text-[11px] font-medium ${
                          severityFilter === sev
                            ? "bg-accent-soft text-accent"
                            : "text-ink-secondary hover:bg-elevated"
                        }`}
                      >
                        {sev}
                      </button>
                    ),
                  )}
                </div>
              }
              columns={["Issue", "Category", "Severity", "Action"]}
              rows={filtered.slice(0, 40).map((f) => [
                <span key="t" className="font-medium">
                  {f.title}
                </span>,
                <span
                  key="c"
                  className="font-mono text-[11px] text-ink-secondary"
                >
                  {f.category || f.pillar || "SEO"}
                </span>,
                f.severity ? (
                  <SeverityBadge key="s" severity={f.severity} />
                ) : (
                  "—"
                ),
                <button
                  key="a"
                  type="button"
                  onClick={() => onSelectFinding(f)}
                  className="text-[12px] font-medium text-accent hover:underline"
                >
                  Inspect Evidence →
                </button>,
              ])}
              emptyTitle="No matching SEO issues"
              emptyDescription="No findings match the selected severity filter."
            />

            <DataTableCard
              title="Remediation Tasks & Growth Opportunities"
              count={tasks.length + opps.length}
              columns={[
                "Item",
                "Priority / Impact",
                "Owner / Category",
                "Status",
              ]}
              rows={[
                ...tasks.slice(0, 20).map((t) => [
                  <span key="p" className="font-medium">
                    {t.problem || t.task_id}
                  </span>,
                  <span key="pr" className="font-mono text-[11px]">
                    {t.priority || "P1"}
                  </span>,
                  <span key="o" className="text-ink-secondary">
                    {t.owner || t.department || "Engineering"}
                  </span>,
                  <span key="st" className="font-mono text-[11px]">
                    {t.verification_status || t.status || "OPEN"}
                  </span>,
                ]),
                ...opps.slice(0, 15).map((o) => [
                  <span key="p" className="font-medium">
                    {o.title || "Opportunity"}
                  </span>,
                  <span key="pr" className="font-mono text-[11px]">
                    {o.impact || "—"}
                  </span>,
                  <span key="o" className="text-ink-secondary">
                    {o.category || "SEO"}
                  </span>,
                  <span key="st" className="text-ink-secondary">
                    {o.effort || "Proposed"}
                  </span>,
                ]),
              ]}
              emptyTitle="No remediation tasks generated"
              emptyDescription="Remediation tasks and growth opportunities appear once findings are prioritized."
            />
          </div>
        }
      />
    );
  }

  // 20. Audit History
  const runs = history?.historical_runs ?? [];
  return (
    <SeoSectionLayout
      section={section}
      engineMode={engineMode}
      findings={[]}
      onSelectFinding={onSelectFinding}
      history={history}
      hideEvidenceAndRecommendations
      hideHistoryStrip
      summary={
        <KpiGrid
          stats={[
            {
              label: "Domain",
              value: history?.domain || report?.domain || "—",
            },
            { label: "Prior Runs", value: runs.length },
            {
              label: "Baseline Audit",
              value: history?.baseline_audit_id
                ? history.baseline_audit_id.slice(0, 14)
                : "—",
            },
            {
              label: "Score Delta vs Baseline",
              value:
                typeof history?.score_delta === "number"
                  ? `${history.score_delta >= 0 ? "+" : ""}${history.score_delta}`
                  : "—",
            },
          ]}
        />
      }
      dataTable={
        <DataTableCard
          title="Historical SEO Audit Runs"
          count={runs.length}
          columns={[
            "Audit ID",
            "Status",
            "Overall Score",
            "Completed At",
            "Action",
          ]}
          rows={runs.map((r) => [
            <span key="id" className="font-mono text-[11px]">
              {r.audit_id}
            </span>,
            <span key="st" className="font-mono text-[11px]">
              {r.status}
            </span>,
            <span key="sc" className="font-mono font-semibold tabular-nums">
              {typeof r.overall_score === "number"
                ? Math.round(r.overall_score)
                : "—"}
            </span>,
            <span key="at" className="font-mono text-[11px] text-ink-secondary">
              {r.completed_at ? new Date(r.completed_at).toLocaleString() : "—"}
            </span>,
            <button
              key="act"
              type="button"
              onClick={() => onSelectAudit(r.audit_id)}
              className="text-[12px] font-medium text-accent hover:underline"
            >
              Load Audit →
            </button>,
          ])}
          emptyTitle="No historical runs found"
          emptyDescription="Run additional audits on this domain to track SEO health over time."
        />
      }
    />
  );
}
