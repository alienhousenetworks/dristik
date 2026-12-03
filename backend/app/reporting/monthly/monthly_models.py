"""Canonical data contract for the 13-page Monthly SEO Report PDF & CSV/XLSX exports."""
from __future__ import annotations

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class WhiteLabelBrand(BaseModel):
    prepared_for: str = ""
    client_domain: str = ""
    prepared_by: str = "Dristik SEO"
    agency_domain: str = "dristik.ai"
    agency_email: str = ""
    accent_color: str = "#3b49df"


class MonthlyReportRequest(BaseModel):
    period_start: Optional[str] = None  # YYYY-MM-DD
    period_end: Optional[str] = None    # YYYY-MM-DD
    brand: WhiteLabelBrand = Field(default_factory=WhiteLabelBrand)
    brand_terms: List[str] = Field(default_factory=list)
    overrides: Dict[str, Any] = Field(default_factory=dict)


class PeriodMetric(BaseModel):
    current: Optional[float] = None
    previous: Optional[float] = None
    last_year: Optional[float] = None
    mom_pct: Optional[float] = None
    mom_delta: Optional[float] = None
    yoy_pct: Optional[float] = None
    yoy_delta: Optional[float] = None
    status_note: str = ""


class DailyPoint(BaseModel):
    date: str
    value: float


class KeywordRow(BaseModel):
    query: str
    page: str = ""
    impressions: int = 0
    impressions_mom_pct: Optional[float] = None
    clicks: int = 0
    ctr: float = 0.0  # 0.0 - 1.0
    position: float = 0.0
    position_change: Optional[float] = None  # positive = improved (moved up)
    notes: str = ""


class QuickWinRow(BaseModel):
    query: str
    page: str = ""
    position: float
    impressions: int
    clicks: int
    ctr: float
    extra_clicks: int


class CtrOpportunityRow(BaseModel):
    query: str
    page: str = ""
    position: float
    impressions: int
    ctr: float
    expected_ctr: float = 0.08
    suggestion: str = ""


class PagePerformanceRow(BaseModel):
    page: str
    top_search: str = ""
    clicks: int = 0
    prev_clicks: Optional[int] = None
    clicks_delta: Optional[int] = None
    impressions: int = 0
    ctr: float = 0.0
    position: float = 0.0
    is_new: bool = False
    action: str = ""


class ChannelRow(BaseModel):
    channel: str
    visits: int
    share_pct: float


class LandingPageRow(BaseModel):
    page: str
    visits: int
    share_pct: float


class MonthlyVisitsEventPoint(BaseModel):
    month_label: str  # e.g. "Oct 2026"
    visits: int = 0
    key_events: int = 0


class LeadSourceRow(BaseModel):
    source: str
    count: Optional[int] = None
    status: str = "measured"  # measured | not_connected | not_tracked


class GbpSummary(BaseModel):
    connected: bool = False
    views_total: Optional[int] = None
    views_mom_pct: Optional[float] = None
    views_maps: Optional[int] = None
    views_maps_prev: Optional[int] = None
    views_maps_mom_pct: Optional[float] = None
    views_search: Optional[int] = None
    views_search_prev: Optional[int] = None
    views_search_mom_pct: Optional[float] = None
    direction_requests: Optional[int] = None
    direction_requests_prev: Optional[int] = None
    direction_requests_mom_pct: Optional[float] = None
    website_clicks: Optional[int] = None
    website_clicks_prev: Optional[int] = None
    website_clicks_mom_pct: Optional[float] = None
    calls: Optional[int] = None
    calls_prev: Optional[int] = None
    messages: Optional[int] = None
    messages_prev: Optional[int] = None
    bookings: Optional[int] = None
    bookings_prev: Optional[int] = None
    rating: Optional[float] = None
    review_count: Optional[int] = None
    reviews_note: str = "Google Business Profile reviews access is not connected."
    daily_views: List[DailyPoint] = Field(default_factory=list)
    search_terms: List[Dict[str, Any]] = Field(default_factory=list)
    search_terms_note: str = "Google shares profile search terms monthly above its privacy threshold."


class TrackedKeywordRow(BaseModel):
    keyword: str
    volume: Optional[int] = None
    position: Optional[float] = None
    prev_position: Optional[float] = None
    delta: Optional[float] = None
    difficulty: Optional[int] = None
    ranking_page: str = ""


class RankTrackingSummary(BaseModel):
    total_tracked: int = 0
    top_3: int = 0
    pos_4_10: int = 0
    pos_11_20: int = 0
    pos_21_30: int = 0
    pos_31_50: int = 0
    not_in_top_50: int = 0
    best_position: Optional[int] = None
    best_keyword: str = ""
    moved_up: Optional[int] = None
    moved_down: Optional[int] = None
    has_prior_period: bool = False
    location: str = "United States"
    keywords: List[TrackedKeywordRow] = Field(default_factory=list)


class SiteHealthIssueRow(BaseModel):
    level: str = "Problem"  # Problem | Warning
    issue: str
    how_to_fix: str = ""


class TechnicalHealthCheckRow(BaseModel):
    check: str
    current: Optional[float] = None
    previous: Optional[float] = None
    delta: Optional[float] = None
    unit: str = ""
    lower_is_better: bool = True


class AuditScorePoint(BaseModel):
    date_label: str
    score: float


class BacklinkDeltaRow(BaseModel):
    referring_domain: str
    authority: Optional[int] = None
    status: str = "New"  # New | Lost
    anchor_text: str = ""


class BacklinksSummary(BaseModel):
    referring_domains: Optional[int] = None
    backlinks_total: Optional[int] = None
    follow_pct: Optional[float] = None
    authority_score: Optional[int] = None
    authority_scale: int = 1000
    authority_source: str = "DataForSEO rank"
    delta_rows: List[BacklinkDeltaRow] = Field(default_factory=list)


class AiVisibilityRow(BaseModel):
    prompt: str
    chatgpt: str = "-"
    perplexity: str = "-"
    google_aio: str = "-"
    gemini: str = "-"
    cited_url: str = ""


class ActionItem(BaseModel):
    title: str
    description: str
    category: str = "Search"  # Tracking | Search | Site health | Content | Backlinks
    effort: str = "1 day"
    owner: str = "SEO Team"


class WinLossRiskRow(BaseModel):
    item_type: str  # Win | Loss | Risk
    what_happened: str
    next_step: str = ""


class MonthlySeoReportData(BaseModel):
    domain: str
    audit_id: str = ""
    period_label: str  # e.g. "1–31 October 2026"
    comparison_label: str  # e.g. "1–30 September 2026"
    month_name: str  # e.g. "October"
    prev_month_name: str  # e.g. "September"
    last_year_label: str  # e.g. "Oct 2025"
    date_prepared: str = ""
    next_report_due: str = ""
    brand: WhiteLabelBrand = Field(default_factory=WhiteLabelBrand)
    data_sources_summary: str = "Search Console, Analytics, Business Profile"
    data_sources_secondary: str = "plus rank tracking, site audit and AI visibility"

    # Executive Summary
    headline: str = ""
    executive_summary: str = ""
    wins: List[str] = Field(default_factory=list)
    issues: List[str] = Field(default_factory=list)
    next_steps: List[str] = Field(default_factory=list)
    wins_losses_risks: List[WinLossRiskRow] = Field(default_factory=list)

    # Core 6 KPIs
    organic_clicks: PeriodMetric = Field(default_factory=PeriodMetric)
    impressions: PeriodMetric = Field(default_factory=PeriodMetric)
    ctr: PeriodMetric = Field(default_factory=PeriodMetric)
    avg_position: PeriodMetric = Field(default_factory=PeriodMetric)
    website_visits: PeriodMetric = Field(default_factory=PeriodMetric)
    leads: PeriodMetric = Field(default_factory=PeriodMetric)
    site_health: PeriodMetric = Field(default_factory=PeriodMetric)
    latest_audit_date: str = ""

    # GSC Details
    daily_clicks_current: List[DailyPoint] = Field(default_factory=list)
    daily_clicks_previous: List[DailyPoint] = Field(default_factory=list)
    daily_impressions_current: List[DailyPoint] = Field(default_factory=list)
    daily_impressions_previous: List[DailyPoint] = Field(default_factory=list)
    daily_impressions_last_year: List[DailyPoint] = Field(default_factory=list)
    brand_clicks: Optional[int] = None
    non_brand_clicks: Optional[int] = None
    device_impressions: Dict[str, float] = Field(default_factory=dict)  # Desktop, Mobile, Tablet %
    top_keywords: List[KeywordRow] = Field(default_factory=list)
    quick_wins: List[QuickWinRow] = Field(default_factory=list)
    ctr_opportunities: List[CtrOpportunityRow] = Field(default_factory=list)
    pages_from_search: List[PagePerformanceRow] = Field(default_factory=list)
    biggest_gainers: List[PagePerformanceRow] = Field(default_factory=list)
    biggest_losers: List[PagePerformanceRow] = Field(default_factory=list)

    # GA4 Traffic & Conversions
    organic_visits: Optional[int] = None
    people: PeriodMetric = Field(default_factory=PeriodMetric)
    new_people: Optional[int] = None
    engaged_visits_pct: PeriodMetric = Field(default_factory=PeriodMetric)
    bounce_rate: PeriodMetric = Field(default_factory=PeriodMetric)
    avg_session_duration_sec: PeriodMetric = Field(default_factory=PeriodMetric)
    channels: List[ChannelRow] = Field(default_factory=list)
    top_landing_pages: List[LandingPageRow] = Field(default_factory=list)
    ga4_key_events_tracked: bool = False
    ga4_key_events_count: Optional[int] = None
    ga4_last_key_event_label: Optional[str] = None
    monthly_visits_events: List[MonthlyVisitsEventPoint] = Field(default_factory=list)

    # Leads & Priority Actions
    leads_by_source: List[LeadSourceRow] = Field(default_factory=list)
    priority_actions: List[ActionItem] = Field(default_factory=list)

    # GBP
    gbp: GbpSummary = Field(default_factory=GbpSummary)

    # Rank Tracking
    rank_tracking: RankTrackingSummary = Field(default_factory=RankTrackingSummary)

    # Site Health & Backlinks
    site_health_problems_count: int = 0
    site_health_warnings_count: int = 0
    audit_score_history: List[AuditScorePoint] = Field(default_factory=list)
    top_site_issues: List[SiteHealthIssueRow] = Field(default_factory=list)
    technical_health_checks: List[TechnicalHealthCheckRow] = Field(default_factory=list)
    backlinks: BacklinksSummary = Field(default_factory=BacklinksSummary)

    # AI Visibility (SEOJuice CSV parity)
    ai_visibility: List[AiVisibilityRow] = Field(default_factory=list)
