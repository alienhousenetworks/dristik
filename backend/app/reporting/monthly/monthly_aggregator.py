"""Aggregates Dristik audit, connector, and GEO data into MonthlySeoReportData."""
from __future__ import annotations

import calendar
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.reporting.monthly.monthly_models import (
    ActionItem,
    AiVisibilityRow,
    AuditScorePoint,
    BacklinkDeltaRow,
    BacklinksSummary,
    ChannelRow,
    CtrOpportunityRow,
    DailyPoint,
    GbpSummary,
    KeywordRow,
    LandingPageRow,
    LeadSourceRow,
    MonthlyReportRequest,
    MonthlySeoReportData,
    MonthlyVisitsEventPoint,
    PagePerformanceRow,
    PeriodMetric,
    QuickWinRow,
    RankTrackingSummary,
    SiteHealthIssueRow,
    TechnicalHealthCheckRow,
    TrackedKeywordRow,
    WhiteLabelBrand,
    WinLossRiskRow,
)


def _num(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _pct_change(curr: Optional[float], prev: Optional[float]) -> Optional[float]:
    if curr is None or prev is None or prev == 0:
        return None
    return round(((curr - prev) / abs(prev)) * 100.0, 1)


def _make_metric(
    curr: Optional[float],
    prev: Optional[float] = None,
    last_year: Optional[float] = None,
    status_note: str = "",
) -> PeriodMetric:
    return PeriodMetric(
        current=curr,
        previous=prev,
        last_year=last_year,
        mom_pct=_pct_change(curr, prev),
        mom_delta=round(curr - prev, 2) if (curr is not None and prev is not None) else None,
        yoy_pct=_pct_change(curr, last_year),
        yoy_delta=round(curr - last_year, 2) if (curr is not None and last_year is not None) else None,
        status_note=status_note,
    )


def _resolve_period(period_start: Optional[str], period_end: Optional[str]) -> Tuple[str, str, str, str, str]:
    """Returns (period_label, comparison_label, month_name, prev_month_name, last_year_label)."""
    today = datetime.now(timezone.utc).date()
    if period_start and period_end:
        try:
            s = date.fromisoformat(period_start[:10])
            e = date.fromisoformat(period_end[:10])
        except ValueError:
            s = today.replace(day=1)
            e = today
    else:
        # Default to previous full calendar month
        first_this_month = today.replace(day=1)
        last_prev = date.fromordinal(first_this_month.toordinal() - 1)
        s = last_prev.replace(day=1)
        e = last_prev

    prev_end = date.fromordinal(s.toordinal() - 1)
    prev_start = prev_end.replace(day=1)
    last_year_month = date(s.year - 1, s.month, 1)

    period_label = f"{s.day}–{e.day} {calendar.month_name[s.month]} {s.year}"
    comparison_label = f"{prev_start.day}–{prev_end.day} {calendar.month_name[prev_start.month]} {prev_start.year}"
    return (
        period_label,
        comparison_label,
        calendar.month_name[s.month],
        calendar.month_name[prev_start.month],
        f"{calendar.month_abbr[last_year_month.month]} {last_year_month.year}",
    )


class MonthlyReportAggregator:
    """Builds a canonical MonthlySeoReportData from a Dristik audit bundle + connector overrides."""

    @classmethod
    def build(
        cls,
        bundle: Dict[str, Any],
        req: Optional[MonthlyReportRequest] = None,
    ) -> MonthlySeoReportData:
        req = req or MonthlyReportRequest()
        ov = req.overrides or {}
        domain = str(bundle.get("domain") or ov.get("domain") or "example.com")
        audit_id = str(bundle.get("audit_id") or bundle.get("analysis_id") or "")

        period_label, comparison_label, month_name, prev_month_name, last_year_label = _resolve_period(
            req.period_start, req.period_end
        )

        brand = req.brand.model_copy(deep=True)
        if not brand.client_domain:
            brand.client_domain = domain
        if not brand.prepared_for:
            brand.prepared_for = domain

        raw_report = bundle.get("raw_report") or {}
        gsc = ov.get("gsc") or raw_report.get("gsc") or raw_report.get("search_console") or {}
        ga4 = ov.get("ga4") or raw_report.get("ga4") or raw_report.get("analytics") or {}
        gbp_raw = ov.get("gbp") or raw_report.get("gbp") or raw_report.get("business_profile") or {}
        rank_raw = ov.get("rank_tracking") or raw_report.get("rank_tracking") or {}
        bl_raw = ov.get("backlinks") or raw_report.get("backlinks") or {}
        geo_raw = ov.get("ai_visibility") or raw_report.get("ai_visibility") or []
        leads_raw = ov.get("leads") or raw_report.get("leads") or {}

        # --- Core 6 KPIs ---
        organic_clicks = _make_metric(
            _num(gsc.get("clicks")),
            _num(gsc.get("prev_clicks")),
            _num(gsc.get("last_year_clicks")),
        )
        impressions = _make_metric(
            _num(gsc.get("impressions")),
            _num(gsc.get("prev_impressions")),
            _num(gsc.get("last_year_impressions")),
        )
        ctr = _make_metric(
            _num(gsc.get("ctr")),
            _num(gsc.get("prev_ctr")),
            _num(gsc.get("last_year_ctr")),
        )
        avg_position = _make_metric(
            _num(gsc.get("position") if gsc.get("position") is not None else gsc.get("avg_position")),
            _num(gsc.get("prev_position")),
            _num(gsc.get("last_year_position")),
        )
        website_visits = _make_metric(
            _num(ga4.get("visits") if ga4.get("visits") is not None else ga4.get("sessions")),
            _num(ga4.get("prev_visits") if ga4.get("prev_visits") is not None else ga4.get("prev_sessions")),
            _num(ga4.get("last_year_visits")),
        )

        # Leads
        leads_curr = _num(leads_raw.get("total"))
        leads_prev = _num(leads_raw.get("prev_total"))
        leads_metric = _make_metric(leads_curr, leads_prev)
        leads_by_source = [
            LeadSourceRow(**item) if isinstance(item, dict) else item
            for item in (leads_raw.get("by_source") or [])
        ]
        if not leads_by_source:
            leads_by_source = [
                LeadSourceRow(source="Contact form", count=int(leads_curr) if leads_curr is not None else None, status="measured" if leads_curr is not None else "not_tracked"),
                LeadSourceRow(source="Calls from Business Profile", count=int(gbp_raw["calls"]) if gbp_raw.get("calls") is not None else None, status="measured" if gbp_raw.get("calls") is not None else "not_connected"),
            ]

        # Site health score from scorecard or override
        scorecard = bundle.get("scorecard") or {}
        health_curr = _num(ov.get("site_health_score"))
        if health_curr is None:
            health_curr = _num(scorecard.get("overall_score") or scorecard.get("final_score") or raw_report.get("overall_score"))
        health_prev = _num(ov.get("prev_site_health_score"))
        site_health = _make_metric(health_curr, health_prev)
        latest_audit_date = str(ov.get("latest_audit_date") or datetime.now(timezone.utc).strftime("%-d %b %Y"))

        # --- Keywords, Quick Wins & CTR Opportunities ---
        top_keywords: List[KeywordRow] = []
        for row in (gsc.get("top_queries") or gsc.get("queries") or []):
            if isinstance(row, dict):
                top_keywords.append(KeywordRow(
                    query=str(row.get("query") or row.get("search") or ""),
                    page=str(row.get("page") or ""),
                    impressions=int(row.get("impressions") or 0),
                    impressions_mom_pct=_num(row.get("impressions_mom_pct")),
                    clicks=int(row.get("clicks") or 0),
                    ctr=float(row.get("ctr") or 0.0),
                    position=float(row.get("position") or 0.0),
                    position_change=_num(row.get("position_change")),
                    notes=str(row.get("notes") or ""),
                ))
        top_keywords.sort(key=lambda k: k.impressions, reverse=True)

        quick_wins: List[QuickWinRow] = []
        ctr_opps: List[CtrOpportunityRow] = []
        for kw in top_keywords:
            if 8.0 <= kw.position <= 20.0 and kw.impressions >= 100:
                extra = int(round(kw.impressions * max(0.0, 0.08 - kw.ctr)))
                if extra > 0:
                    quick_wins.append(QuickWinRow(
                        query=kw.query,
                        page=kw.page,
                        position=round(kw.position, 1),
                        impressions=kw.impressions,
                        clicks=kw.clicks,
                        ctr=kw.ctr,
                        extra_clicks=extra,
                    ))
            elif 0 < kw.position <= 5.0 and kw.impressions >= 200 and kw.ctr < 0.03:
                ctr_opps.append(CtrOpportunityRow(
                    query=kw.query,
                    page=kw.page,
                    position=round(kw.position, 1),
                    impressions=kw.impressions,
                    ctr=kw.ctr,
                    expected_ctr=0.08,
                    suggestion=f'Start the title with "{kw.query}", then the main benefit',
                ))
        quick_wins.sort(key=lambda q: q.extra_clicks, reverse=True)
        ctr_opps.sort(key=lambda c: c.impressions, reverse=True)

        # --- Pages from Search (Gainers & Losers) ---
        pages_from_search: List[PagePerformanceRow] = []
        for p in (gsc.get("top_pages") or gsc.get("pages") or []):
            if isinstance(p, dict):
                clicks_p = int(p.get("clicks") or 0)
                prev_p = int(p["prev_clicks"]) if p.get("prev_clicks") is not None else None
                delta_p = (clicks_p - prev_p) if prev_p is not None else (int(p["clicks_delta"]) if p.get("clicks_delta") is not None else None)
                pages_from_search.append(PagePerformanceRow(
                    page=str(p.get("page") or p.get("url") or "/"),
                    top_search=str(p.get("top_search") or ""),
                    clicks=clicks_p,
                    prev_clicks=prev_p,
                    clicks_delta=delta_p,
                    impressions=int(p.get("impressions") or 0),
                    ctr=float(p.get("ctr") or 0.0),
                    position=float(p.get("position") or 0.0),
                    is_new=bool(p.get("is_new") or (prev_p == 0 and clicks_p > 0)),
                    action=str(p.get("action") or ""),
                ))
        pages_from_search.sort(key=lambda r: r.clicks, reverse=True)
        biggest_gainers = sorted([p for p in pages_from_search if (p.clicks_delta or 0) > 0], key=lambda r: r.clicks_delta or 0, reverse=True)[:5]
        biggest_losers = sorted([p for p in pages_from_search if (p.clicks_delta or 0) < 0], key=lambda r: r.clicks_delta or 0)[:5]

        # --- Brand vs Non-Brand ---
        brand_clicks = gsc.get("brand_clicks")
        non_brand_clicks = gsc.get("non_brand_clicks")
        if brand_clicks is None and req.brand_terms and top_keywords:
            terms = [t.lower() for t in req.brand_terms if t.strip()]
            b_c = sum(k.clicks for k in top_keywords if any(t in k.query.lower() for t in terms))
            nb_c = sum(k.clicks for k in top_keywords if not any(t in k.query.lower() for t in terms))
            brand_clicks, non_brand_clicks = b_c, nb_c

        # --- GA4 ---
        people = _make_metric(_num(ga4.get("people") or ga4.get("users")), _num(ga4.get("prev_people") or ga4.get("prev_users")))
        engaged_pct = _make_metric(_num(ga4.get("engaged_visits_pct")), _num(ga4.get("prev_engaged_visits_pct")))
        bounce_rate = _make_metric(_num(ga4.get("bounce_rate")), _num(ga4.get("prev_bounce_rate")))
        avg_dur = _make_metric(_num(ga4.get("avg_session_duration_sec")), _num(ga4.get("prev_avg_session_duration_sec")))
        channels = [ChannelRow(**c) for c in (ga4.get("channels") or []) if isinstance(c, dict)]
        landing_pages = [LandingPageRow(**lp) for lp in (ga4.get("top_landing_pages") or []) if isinstance(lp, dict)]
        monthly_ve = [MonthlyVisitsEventPoint(**m) for m in (ga4.get("monthly_visits_events") or []) if isinstance(m, dict)]
        ga4_key_events = ga4.get("key_events_count")
        ga4_tracked = bool(ga4_key_events is not None and int(ga4_key_events) > 0)

        # --- GBP ---
        gbp = GbpSummary(
            connected=bool(gbp_raw.get("connected") or gbp_raw.get("views_maps") is not None or gbp_raw.get("views_search") is not None),
            views_maps=gbp_raw.get("views_maps"),
            views_maps_prev=gbp_raw.get("views_maps_prev"),
            views_maps_mom_pct=_pct_change(_num(gbp_raw.get("views_maps")), _num(gbp_raw.get("views_maps_prev"))),
            views_search=gbp_raw.get("views_search"),
            views_search_prev=gbp_raw.get("views_search_prev"),
            views_search_mom_pct=_pct_change(_num(gbp_raw.get("views_search")), _num(gbp_raw.get("views_search_prev"))),
            direction_requests=gbp_raw.get("direction_requests"),
            direction_requests_prev=gbp_raw.get("direction_requests_prev"),
            direction_requests_mom_pct=_pct_change(_num(gbp_raw.get("direction_requests")), _num(gbp_raw.get("direction_requests_prev"))),
            website_clicks=gbp_raw.get("website_clicks"),
            website_clicks_prev=gbp_raw.get("website_clicks_prev"),
            website_clicks_mom_pct=_pct_change(_num(gbp_raw.get("website_clicks")), _num(gbp_raw.get("website_clicks_prev"))),
            calls=gbp_raw.get("calls"),
            calls_prev=gbp_raw.get("calls_prev"),
            messages=gbp_raw.get("messages"),
            messages_prev=gbp_raw.get("messages_prev"),
            bookings=gbp_raw.get("bookings"),
            bookings_prev=gbp_raw.get("bookings_prev"),
            rating=_num(gbp_raw.get("rating")),
            review_count=gbp_raw.get("review_count"),
            reviews_note=str(gbp_raw.get("reviews_note") or "Google did not return rating and reviews for this profile."),
            daily_views=[DailyPoint(**d) for d in (gbp_raw.get("daily_views") or []) if isinstance(d, dict)],
            search_terms=list(gbp_raw.get("search_terms") or []),
        )
        if gbp.views_maps is not None or gbp.views_search is not None:
            gbp.views_total = int(gbp.views_maps or 0) + int(gbp.views_search or 0)
            prev_tot = (gbp.views_maps_prev or 0) + (gbp.views_search_prev or 0) if (gbp.views_maps_prev is not None or gbp.views_search_prev is not None) else None
            gbp.views_mom_pct = _pct_change(float(gbp.views_total), float(prev_tot) if prev_tot is not None else None)

        # --- Rank Tracking ---
        tracked_rows = [TrackedKeywordRow(**k) for k in (rank_raw.get("keywords") or []) if isinstance(k, dict)]
        rank_summary = RankTrackingSummary(
            total_tracked=int(rank_raw.get("total_tracked") or len(tracked_rows)),
            top_3=sum(1 for k in tracked_rows if k.position is not None and 1 <= k.position <= 3),
            pos_4_10=sum(1 for k in tracked_rows if k.position is not None and 4 <= k.position <= 10),
            pos_11_20=sum(1 for k in tracked_rows if k.position is not None and 11 <= k.position <= 20),
            pos_21_30=sum(1 for k in tracked_rows if k.position is not None and 21 <= k.position <= 30),
            pos_31_50=sum(1 for k in tracked_rows if k.position is not None and 31 <= k.position <= 50),
            not_in_top_50=int(rank_raw.get("not_in_top_50") or sum(1 for k in tracked_rows if k.position is None or k.position > 50)),
            location=str(rank_raw.get("location") or "United States"),
            has_prior_period=any(k.prev_position is not None for k in tracked_rows),
            keywords=sorted(tracked_rows, key=lambda k: k.position if k.position is not None else 9999),
        )
        ranked_only = [k for k in rank_summary.keywords if k.position is not None]
        if ranked_only:
            rank_summary.best_position = int(round(ranked_only[0].position or 0))
            rank_summary.best_keyword = ranked_only[0].keyword
        if rank_summary.has_prior_period:
            rank_summary.moved_up = sum(1 for k in tracked_rows if k.prev_position is not None and k.position is not None and k.position < k.prev_position)
            rank_summary.moved_down = sum(1 for k in tracked_rows if k.prev_position is not None and k.position is not None and k.position > k.prev_position)

        # --- Site Health Issues from Dristik Findings ---
        findings = bundle.get("findings") or []
        top_site_issues: List[SiteHealthIssueRow] = []
        problems_count = 0
        warnings_count = 0
        for f in findings:
            if not isinstance(f, dict):
                continue
            sev = str(f.get("severity") or "medium").lower()
            is_prob = sev in {"critical", "high", "error", "problem"}
            if is_prob:
                problems_count += 1
            else:
                warnings_count += 1
            if len(top_site_issues) < 8:
                top_site_issues.append(SiteHealthIssueRow(
                    level="Problem" if is_prob else "Warning",
                    issue=str(f.get("title") or f.get("issue") or "Technical SEO issue"),
                    how_to_fix=str(f.get("remediation") or f.get("recommendation") or f.get("how_to_fix") or ""),
                ))
        if ov.get("top_site_issues"):
            top_site_issues = [SiteHealthIssueRow(**i) for i in ov["top_site_issues"]]
        if ov.get("site_health_problems_count") is not None:
            problems_count = int(ov["site_health_problems_count"])
        if ov.get("site_health_warnings_count") is not None:
            warnings_count = int(ov["site_health_warnings_count"])

        audit_history = [AuditScorePoint(**a) for a in (ov.get("audit_score_history") or []) if isinstance(a, dict)]
        if not audit_history and health_curr is not None:
            audit_history = [AuditScorePoint(date_label=latest_audit_date, score=health_curr)]

        tech_checks = [TechnicalHealthCheckRow(**t) for t in (ov.get("technical_health_checks") or []) if isinstance(t, dict)]

        # --- Backlinks ---
        backlinks = BacklinksSummary(
            referring_domains=bl_raw.get("referring_domains"),
            backlinks_total=bl_raw.get("backlinks_total"),
            follow_pct=_num(bl_raw.get("follow_pct")),
            authority_score=bl_raw.get("authority_score"),
            authority_scale=int(bl_raw.get("authority_scale") or 1000),
            authority_source=str(bl_raw.get("authority_source") or "DataForSEO rank"),
            delta_rows=[BacklinkDeltaRow(**b) for b in (bl_raw.get("delta_rows") or []) if isinstance(b, dict)],
        )

        # --- AI Visibility ---
        ai_visibility = [AiVisibilityRow(**a) for a in geo_raw if isinstance(a, dict)]

        # --- Executive Narrative (strictly from numbers) ---
        wins, issues, next_steps, actions, wlr = cls._build_narrative(
            domain=domain,
            month_name=month_name,
            prev_month_name=prev_month_name,
            last_year_label=last_year_label,
            clicks=organic_clicks,
            impressions=impressions,
            avg_pos=avg_position,
            visits=website_visits,
            leads=leads_metric,
            gbp=gbp,
            ga4_tracked=ga4_tracked,
            ga4_last_key_event=ga4.get("last_key_event_label"),
            quick_wins=quick_wins,
            ctr_opps=ctr_opps,
            top_issues=top_site_issues,
            biggest_losers=biggest_losers,
        )

        headline = cls._build_headline(organic_clicks, website_visits, month_name, prev_month_name)
        summary_text = cls._build_summary_paragraph(
            domain, month_name, prev_month_name, organic_clicks, impressions, avg_position, website_visits, leads_metric, ga4_tracked, ga4.get("last_key_event_label")
        )

        return MonthlySeoReportData(
            domain=domain,
            audit_id=audit_id,
            period_label=period_label,
            comparison_label=comparison_label,
            month_name=month_name,
            prev_month_name=prev_month_name,
            last_year_label=last_year_label,
            date_prepared=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            brand=brand,
            headline=headline,
            executive_summary=summary_text,
            wins=wins,
            issues=issues,
            next_steps=next_steps,
            wins_losses_risks=wlr,
            organic_clicks=organic_clicks,
            impressions=impressions,
            ctr=ctr,
            avg_position=avg_position,
            website_visits=website_visits,
            leads=leads_metric,
            site_health=site_health,
            latest_audit_date=latest_audit_date,
            daily_clicks_current=[DailyPoint(**d) for d in (gsc.get("daily_clicks_current") or []) if isinstance(d, dict)],
            daily_clicks_previous=[DailyPoint(**d) for d in (gsc.get("daily_clicks_previous") or []) if isinstance(d, dict)],
            daily_impressions_current=[DailyPoint(**d) for d in (gsc.get("daily_impressions_current") or []) if isinstance(d, dict)],
            daily_impressions_previous=[DailyPoint(**d) for d in (gsc.get("daily_impressions_previous") or []) if isinstance(d, dict)],
            daily_impressions_last_year=[DailyPoint(**d) for d in (gsc.get("daily_impressions_last_year") or []) if isinstance(d, dict)],
            brand_clicks=brand_clicks,
            non_brand_clicks=non_brand_clicks,
            device_impressions=dict(gsc.get("device_impressions") or {}),
            top_keywords=top_keywords[:25],
            quick_wins=quick_wins[:8],
            ctr_opportunities=ctr_opps[:5],
            pages_from_search=pages_from_search[:10],
            biggest_gainers=biggest_gainers,
            biggest_losers=biggest_losers,
            organic_visits=int(ga4["organic_visits"]) if ga4.get("organic_visits") is not None else None,
            people=people,
            new_people=int(ga4["new_people"]) if ga4.get("new_people") is not None else None,
            engaged_visits_pct=engaged_pct,
            bounce_rate=bounce_rate,
            avg_session_duration_sec=avg_dur,
            channels=channels,
            top_landing_pages=landing_pages[:6],
            ga4_key_events_tracked=ga4_tracked,
            ga4_key_events_count=int(ga4_key_events) if ga4_key_events is not None else None,
            ga4_last_key_event_label=ga4.get("last_key_event_label"),
            monthly_visits_events=monthly_ve,
            leads_by_source=leads_by_source,
            priority_actions=actions[:5],
            gbp=gbp,
            rank_tracking=rank_summary,
            site_health_problems_count=problems_count,
            site_health_warnings_count=warnings_count,
            audit_score_history=audit_history,
            top_site_issues=top_site_issues[:5],
            technical_health_checks=tech_checks,
            backlinks=backlinks,
            ai_visibility=ai_visibility,
        )

    @staticmethod
    def _build_headline(clicks: PeriodMetric, visits: PeriodMetric, month_name: str, prev_month_name: str) -> str:
        if clicks.current is not None and clicks.mom_pct is not None:
            verb = "grew" if clicks.mom_pct >= 0 else "fell"
            return f"Organic clicks {verb} {abs(round(clicks.mom_pct))}% to {int(clicks.current):,}"
        if visits.current is not None and visits.mom_pct is not None:
            verb = "grew" if visits.mom_pct >= 0 else "fell"
            return f"Website visits {verb} {abs(round(visits.mom_pct))}% to {int(visits.current):,}"
        return f"Monthly SEO performance for {month_name}"

    @staticmethod
    def _build_summary_paragraph(
        domain: str,
        month_name: str,
        prev_month_name: str,
        clicks: PeriodMetric,
        impressions: PeriodMetric,
        avg_pos: PeriodMetric,
        visits: PeriodMetric,
        leads: PeriodMetric,
        ga4_tracked: bool,
        last_key_event: Optional[str],
    ) -> str:
        parts: List[str] = []
        if clicks.current is not None:
            delta_str = f", {abs(round(clicks.mom_pct))}% {'more' if clicks.mom_pct >= 0 else 'less'} than {prev_month_name}," if clicks.mom_pct is not None else ""
            imp_str = f" from {int(impressions.current):,} appearances" if impressions.current is not None else ""
            parts.append(f"Google sent {int(clicks.current):,} clicks to {domain} in {month_name}{delta_str}{imp_str}.")
        if visits.current is not None:
            v_delta = f" {'rose' if (visits.mom_pct or 0) >= 0 else 'fell'} {abs(round(visits.mom_pct))}%" if visits.mom_pct is not None else ""
            lead_str = f" and {int(leads.current):,} leads were recorded" if leads.current is not None else ""
            parts.append(f"Visits{v_delta} to {int(visits.current):,}{lead_str}.")
        if avg_pos.current is not None and avg_pos.previous is not None:
            direction = "improved" if avg_pos.current < avg_pos.previous else "slipped"
            parts.append(f"The average position {direction} from {avg_pos.previous:.1f} to {avg_pos.current:.1f}.")
        if not ga4_tracked:
            since = f" since {last_key_event}" if last_key_event else ""
            parts.append(f"Analytics has recorded no enquiry key events{since}.")
        return " ".join(parts) if parts else f"Monthly SEO snapshot for {domain} covering {month_name}."

    @staticmethod
    def _build_narrative(
        domain: str,
        month_name: str,
        prev_month_name: str,
        last_year_label: str,
        clicks: PeriodMetric,
        impressions: PeriodMetric,
        avg_pos: PeriodMetric,
        visits: PeriodMetric,
        leads: PeriodMetric,
        gbp: GbpSummary,
        ga4_tracked: bool,
        ga4_last_key_event: Optional[str],
        quick_wins: List[QuickWinRow],
        ctr_opps: List[CtrOpportunityRow],
        top_issues: List[SiteHealthIssueRow],
        biggest_losers: List[PagePerformanceRow],
    ) -> Tuple[List[str], List[str], List[str], List[ActionItem], List[WinLossRiskRow]]:
        wins: List[str] = []
        issues: List[str] = []
        next_steps: List[str] = []
        actions: List[ActionItem] = []
        wlr: List[WinLossRiskRow] = []

        if clicks.current is not None and (clicks.mom_pct or 0) > 0:
            msg = f"Organic clicks up {round(clicks.mom_pct)}%, to {int(clicks.current):,}"
            wins.append(msg)
            wlr.append(WinLossRiskRow(item_type="Win", what_happened=msg, next_step="Double down on top gaining pages"))
        if visits.current is not None and (visits.mom_pct or 0) > 0:
            msg = f"Website visits up {round(visits.mom_pct)}%, to {int(visits.current):,}"
            wins.append(msg)
            wlr.append(WinLossRiskRow(item_type="Win", what_happened=msg, next_step="Keep acquisition channels tagged"))
        if gbp.views_total is not None and (gbp.views_mom_pct or 0) > 0:
            msg = f"Business Profile views up {round(gbp.views_mom_pct)}%, to {gbp.views_total:,}"
            wins.append(msg)
            wlr.append(WinLossRiskRow(item_type="Win", what_happened=msg, next_step="Keep GBP profile updated"))

        if avg_pos.current is not None and avg_pos.previous is not None and avg_pos.current > avg_pos.previous:
            msg = f"Average position slipped from {avg_pos.previous:.1f} to {avg_pos.current:.1f}"
            issues.append(msg)
            wlr.append(WinLossRiskRow(item_type="Risk", what_happened=msg, next_step="Refresh decaying pages"))
        if not ga4_tracked:
            since = f" since {ga4_last_key_event}" if ga4_last_key_event else ""
            msg = f"Enquiries not tracked in Analytics{since}"
            issues.append(msg)
            wlr.append(WinLossRiskRow(item_type="Risk", what_happened=msg, next_step="Mark form sends and calls as GA4 key events"))
            actions.append(ActionItem(
                title="Set up enquiry tracking in Analytics",
                description="Analytics counted 0 key events. Mark form sends, calls, and chats as key events so every report shows where leads come from.",
                category="Tracking",
                effort="0.5 day",
                owner="Analytics / Eng",
            ))
        if clicks.yoy_pct is not None and clicks.yoy_pct < 0:
            msg = f"Clicks {abs(clicks.yoy_pct):.1f}% below {last_year_label}"
            issues.append(msg)
            wlr.append(WinLossRiskRow(item_type="Loss", what_happened=msg, next_step="Recover lost YoY traffic"))

        if quick_wins:
            qw = quick_wins[0]
            step = f'Push "{qw.query}" (position {qw.position:.1f}) onto page one'
            next_steps.append(step)
            actions.append(ActionItem(
                title=step,
                description=f"It has {qw.impressions:,} impressions on page two; page one could bring about {qw.extra_clicks:,} more clicks a month.",
                category="Search",
                effort="1 day",
                owner="SEO Team",
            ))
        if ctr_opps:
            co = ctr_opps[0]
            step = f'Rewrite the title for "{co.query}" (CTR {co.ctr * 100:.2f}% at position {co.position:.1f})'
            next_steps.append(step)
            actions.append(ActionItem(
                title=step,
                description=f"It ranks in the top 5 but gets low clicks from {co.impressions:,} impressions. A clearer title and description earn more clicks.",
                category="Search",
                effort="0.5 day",
                owner="SEO Team",
            ))
        if top_issues:
            ti = top_issues[0]
            step = f'Fix "{ti.issue}" on {domain}'
            next_steps.append(step)
            actions.append(ActionItem(
                title=step,
                description=ti.how_to_fix or "Resolve this technical site-health problem to improve crawlability and speed.",
                category="Site health",
                effort="1 day",
                owner="Eng Team",
            ))
        if biggest_losers:
            bl = biggest_losers[0]
            step = f"Win back clicks on {bl.page}"
            actions.append(ActionItem(
                title=step,
                description=f"It fell from {bl.prev_clicks} to {bl.clicks} clicks. Check rankings for \"{bl.top_search or bl.page}\" and refresh the page.",
                category="Search",
                effort="1 day",
                owner="SEO Team",
            ))

        return wins[:3], issues[:3], next_steps[:3], actions[:5], wlr
