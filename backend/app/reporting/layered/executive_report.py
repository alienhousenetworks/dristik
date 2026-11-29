"""Phase 11.1: Executive Report Builder.

Builds the 12-section canonical executive report:
1. Cover and audit identity
2. Executive summary
3. Business profile
4. Scope and coverage
5. Overall diagnostic status
6. Top critical risks
7. Top growth opportunities
8. Five-pillar scorecard
9. Cross-discipline analysis
10. Strategic priorities
11. 30/60/90-day roadmap
12. Data limitations
"""
from __future__ import annotations

import hashlib
from typing import Any, Optional

from app.reporting.layered.models import ExecutiveReportData, _utcnow


class ExecutiveReportBuilder:
    """Assembles the high-level strategic executive report."""

    def build_report(
        self,
        domain: str,
        audit_id: str,
        client_name: Optional[str] = None,
        industry: Optional[str] = None,
        primary_audience: Optional[str] = None,
        scores: Optional[dict[str, float]] = None,
        crawl_stats: Optional[dict[str, Any]] = None,
        findings: Optional[list[dict[str, Any]]] = None,
        opportunities: Optional[list[dict[str, Any]]] = None,
        priorities: Optional[list[str]] = None,
        roadmap: Optional[dict[str, list[str]]] = None,
        data_limitations: Optional[list[str]] = None,
        auditor_version: str = "Dristik Enterprise v3.0",
    ) -> ExecutiveReportData:
        now = _utcnow()
        client = client_name or domain.split(".")[0].capitalize()
        # Only measured values. Missing inputs stay missing; nothing is filled with sample numbers.
        scores = {k: float(v) for k, v in (scores or {}).items() if v is not None}
        stats = dict(crawl_stats or {})
        all_findings = findings or []

        # 1. Cover and audit identity
        cert_hash = hashlib.sha256(f"{domain}:{audit_id}:{now.isoformat()}".encode("utf-8")).hexdigest()[:16]
        cover_identity = {
            "audit_id": audit_id,
            "domain": domain,
            "client_name": client,
            "auditor_version": auditor_version,
            "certification_hash": cert_hash,
            "audit_date": now.strftime("%Y-%m-%d"),
            "security_tier": "CONFIDENTIAL // RESTRICTED ACCESS",
        }

        # 2. Executive summary
        avg_score = sum(scores.values()) / float(len(scores)) if scores else 0.0
        status_label = (
            "Robust / Market Leader"
            if avg_score >= 85
            else "Moderate / Competitive Growth Required"
            if avg_score >= 70
            else "Vulnerable / Critical Remediation Mandated"
        )
        if scores:
            weakest_key = min(scores, key=scores.get)
            weakest = weakest_key.replace("_score", "").upper()
            executive_summary = (
                f"Multi-discipline audit of {domain} yields a composite health index of {avg_score:.1f}/100 "
                f"({status_label}) across {len(scores)} measured pillar(s). The weakest measured pillar is "
                f"{weakest} at {scores[weakest_key]:.0f}/100."
            )
        else:
            executive_summary = f"No pillar scores were measured for {domain}, so no composite health index is reported."

        # 3. Business profile
        business_profile = {
            "industry": industry or "Not resolved",
            "primary_audience": primary_audience or "Not resolved",
            "commercial_model": "Not assessed",
            "competitive_tier": "Not assessed",
        }

        # 4. Scope and coverage
        scope_coverage = {
            "total_urls_crawled": stats.get("total_urls_crawled", 0),
            "sitemap_urls_discovered": stats.get("sitemap_urls_discovered", 0),
            "inspection_modes": stats.get("inspection_modes", []),
            "coverage_pct": stats.get("coverage_pct"),
            "crawl_depth_limit": stats.get("crawl_depth_limit", 5),
        }

        # 5. Overall diagnostic status
        overall_status = {
            "composite_score": round(avg_score, 1),
            "health_rating": "HEALTHY" if avg_score >= 80 else "ATTENTION_REQUIRED" if avg_score >= 65 else "CRITICAL",
            "primary_architectural_constraint": (
                f"Lowest measured pillar: {min(scores, key=scores.get).replace('_score', '').upper()}" if scores else "Not measured"
            ),
        }

        # 6. Top critical risks
        critical_risks = [
            {
                "risk_title": f.get("title", "High-Priority Structural Finding"),
                "severity": f.get("severity", "CRITICAL"),
                "affected_area": f.get("category", "Architecture"),
                "potential_impact": f.get("impact", "Immediate risk of traffic or conversion degradation."),
            }
            for f in all_findings
            if str(f.get("severity", "")).upper() in ("CRITICAL", "HIGH")
        ][:5]
        if not critical_risks:
            critical_risks.append({
                "risk_title": "Absence of High-Severity Deficiencies",
                "severity": "INFO",
                "affected_area": "Global Infrastructure",
                "potential_impact": "Zero immediate blockers identified; maintain preventive regression monitoring.",
            })

        # 7. Top growth opportunities
        # Opportunities come only from this audit's findings; no canned items or invented lift figures.
        growth_opps = list(opportunities or [])

        # 8. Five-pillar scorecard
        five_pillar_scorecard = {
            "seo": scores.get("seo_score"),
            "geo": scores.get("geo_score"),
            "aeo": scores.get("aeo_score"),
            "cro": scores.get("cro_score"),
            "technical": scores.get("tech_score"),
        }

        # 9. Cross-discipline analysis (stated only from measured scores)
        measured = ", ".join(f"{k.replace('_score', '').upper()} {v:.0f}" for k, v in sorted(scores.items()))
        cross_discipline_analysis = (
            f"Measured pillar scores: {measured}. Cross-pillar causes are listed in the findings and root-cause chains."
            if scores else "No pillar scores were measured."
        )

        # 10. Strategic priorities
        # Priorities, roadmap and limitations come from the audit; no generic boilerplate.
        strat_priorities = list(priorities or [])

        # 11. 30/60/90-day roadmap
        roadmap_30_60_90 = roadmap or {"30_day": [], "60_day": [], "90_day": []}

        # 12. Data limitations
        limitations = list(data_limitations or [])
        if not scores:
            limitations.append("No pillar scores were supplied to this report.")
        if not stats:
            limitations.append("Crawl statistics were not supplied; coverage is unknown.")

        return ExecutiveReportData(
            cover_and_identity=cover_identity,
            executive_summary=executive_summary,
            business_profile=business_profile,
            scope_and_coverage=scope_coverage,
            overall_diagnostic_status=overall_status,
            top_critical_risks=critical_risks,
            top_growth_opportunities=growth_opps,
            five_pillar_scorecard=five_pillar_scorecard,
            cross_discipline_analysis=cross_discipline_analysis,
            strategic_priorities=strat_priorities,
            roadmap_30_60_90=roadmap_30_60_90,
            data_limitations=limitations,
            generated_at=now,
        )
