"""The semantic layer: datasets, dimensions and metrics, each documented.

Every metric states its definition, source, aggregation, allowed dimensions and freshness requirement, and every
query result repeats them. Aggregations are fixed and implemented in ``engine``:

* ``rate``      numerator rows ÷ denominator rows × 100 (None when the denominator is 0, never 0)
* ``share``     the group's numerator ÷ the numerator across all entities in the same group (share of voice)
* ``mean``      arithmetic mean of a field over rows where it is present
* ``wmean``     weighted mean (e.g. impression-weighted position)
* ``sum``       sum of a field
* ``count``     rows matching the metric's condition
* ``distinct``  distinct values of a field among matching rows
* ``distinct_rate`` distinct values meeting a condition ÷ distinct values overall × 100
* ``last``      the value at the latest date in the group (snapshot series such as backlink counts)
* ``ratio``     composite: one metric ÷ another (possibly from another dataset) on the same grouping
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

# ------------------------------------------------------------------------------ dimensions
DIMENSIONS: Dict[str, Dict[str, Any]] = {
    "date": {"label": "Date", "kind": "time", "description": "When it was observed; bucketed by day, week or month."},
    "ai_engine": {"label": "AI engine", "kind": "category", "description": "The AI assistant or answer engine (ChatGPT, Gemini, Perplexity…)."},
    "prompt": {"label": "Prompt", "kind": "category", "description": "The tracked buyer prompt asked of AI engines."},
    "prompt_tag": {"label": "Prompt tag", "kind": "category", "multi": True, "description": "Tags on the tracked prompt; a prompt with two tags counts in both."},
    "country": {"label": "Country", "kind": "category", "description": "Two-letter country of the observation or visitor market."},
    "city": {"label": "City", "kind": "category", "description": "City requested for a location-targeted AI observation."},
    "language": {"label": "Language", "kind": "category", "description": "Language of the observation."},
    "competitor": {"label": "Competitor", "kind": "category", "description": "Your brand or a tracked competitor."},
    "domain": {"label": "Domain", "kind": "category", "description": "Website domain (a cited source, or a domain whose backlinks are counted)."},
    "page": {"label": "Page", "kind": "category", "description": "A URL or landing-page path."},
    "product": {"label": "Product", "kind": "category", "description": "A product from your catalogue or as shown by an AI shopping surface."},
    "campaign": {"label": "Campaign", "kind": "category", "description": "UTM campaign of the visit, or the campaign set on a tracked prompt."},
    "workflow": {"label": "Workflow", "kind": "category", "description": "A marketing workflow from the workflow builder."},
    "keyword": {"label": "Keyword", "kind": "category", "description": "A search keyword (rank tracking) or Search Console query."},
    "device": {"label": "Device", "kind": "category", "description": "Desktop, mobile or tablet."},
    "channel": {"label": "Channel", "kind": "category", "description": "Traffic channel derived from referrer and UTM: ai, organic_search, paid, social, email, referral, direct."},
    "source_category": {"label": "Source category", "kind": "category", "description": "Category of a cited source domain (owned, competitor, news, review, forum…)."},
    "ownership": {"label": "Source ownership", "kind": "category", "description": "owned, competitor or third_party."},
    "conversion_event": {"label": "Conversion event", "kind": "category", "description": "Name of the conversion event (purchase, lead, signup…)."},
    "issue_category": {"label": "Issue category", "kind": "category", "description": "Category of a technical audit finding."},
    "severity": {"label": "Severity", "kind": "category", "description": "Severity of a technical audit finding."},
    "status": {"label": "Status", "kind": "category", "description": "Outcome status (e.g. a workflow run)."},
    "source_system": {"label": "Connected system", "kind": "category", "description": "The connected platform a row came from (Adobe Analytics, HubSpot, Salesforce)."},
    "crm_stage": {"label": "CRM stage", "kind": "category", "description": "Lifecycle stage of a lead or the stage of a deal in the connected CRM."},
    "source_type": {"label": "Fan-out source", "kind": "category", "description": "Where a prompt fan-out query was observed."},
}

# ------------------------------------------------------------------------------ datasets
DATASETS: Dict[str, Dict[str, Any]] = {
    "ai_visibility": {
        "label": "AI Visibility", "group": "AI Visibility",
        "description": "Answers from AI engines to your tracked prompts: whether your brand and each competitor is mentioned, recommended and cited, "
                       "the position in the answer, and sentiment. One row per answer per brand/competitor.",
        "source": "AI visibility monitor observations (ai_visibility_observations)", "evidence": "MEASURED", "freshness_hours": 24 * 8,
        "dimensions": ["date", "ai_engine", "prompt", "prompt_tag", "country", "city", "language", "competitor", "campaign"],
        "link": "/geo/ai-visibility",
    },
    "ai_citations": {
        "label": "AI Citations", "group": "GEO",
        "description": "Every source URL an AI answer cited, with its domain, owner (you, a competitor or a third party), source category and position.",
        "source": "AI visibility citations (ai_visibility_citations)", "evidence": "MEASURED", "freshness_hours": 24 * 8,
        "dimensions": ["date", "ai_engine", "prompt", "country", "city", "language", "competitor", "domain", "page", "source_category", "ownership"],
        "link": "/geo/ai-visibility",
    },
    "prompt_fanouts": {
        "label": "Prompt Fan-outs", "group": "GEO",
        "description": "Follow-up search queries AI engines were observed running for a prompt (query fan-out).",
        "source": "Journey fan-out observations (jrn_fanouts)", "evidence": "MEASURED", "freshness_hours": 24 * 30,
        "dimensions": ["date", "prompt", "ai_engine", "source_type"], "link": "/geo/journeys",
    },
    "rankings": {
        "label": "Rankings", "group": "SEO",
        "description": "Live Google rank checks of your tracked keywords: position, ranking URL, and whether an AI Overview appeared and cited you.",
        "source": "Rank tracking checks (project_rank_checks)", "evidence": "MEASURED", "freshness_hours": 24 * 8,
        "dimensions": ["date", "keyword", "country", "device", "page"], "link": "/seo/positions",
    },
    "search_console": {
        "label": "Organic Search (Search Console)", "group": "SEO",
        "description": "Google Search Console clicks, impressions, CTR and position for your site. Stored as 7, 28 or 90-day windows with the "
                       "previous window of equal length; rows are the top rows Google returned (capped).",
        "source": "Google Search Console snapshots", "evidence": "MEASURED", "freshness_hours": 72, "windowed": True,
        "dimensions": ["keyword", "page", "country", "device"], "link": "/seo/search-performance",
    },
    "ga4_organic": {
        "label": "Organic Landing Pages (GA4)", "group": "CRO and Revenue",
        "description": "Google Analytics 4 organic-search landing pages: sessions, conversions and revenue. 7, 28 or 90-day windows.",
        "source": "Google Analytics 4 snapshots", "evidence": "MEASURED", "freshness_hours": 72, "windowed": True,
        "dimensions": ["page"], "link": "/seo/search-performance", "sensitive": True,
    },
    "backlinks": {
        "label": "Backlinks", "group": "SEO",
        "description": "Backlink and referring-domain counts for your domain and your competitors' domains, as observed over time from the link index.",
        "source": "Link index history (DataForSEO pulls stored in the research warehouse)", "evidence": "ESTIMATED", "freshness_hours": 24 * 35,
        "dimensions": ["date", "domain"], "link": "/seo/backlink-research",
    },
    "technical_issues": {
        "label": "Technical Issues", "group": "SEO",
        "description": "Findings from your latest completed site audit in the period, by category and severity, with affected pages.",
        "source": "Site audit findings (audit_findings)", "evidence": "MEASURED", "freshness_hours": 24 * 35,
        "dimensions": ["issue_category", "severity", "page"], "link": "/seo",
    },
    "traffic": {
        "label": "Sessions", "group": "CRO and Revenue",
        "description": "Visits measured by the Dristik site snippet (consented, bots excluded), with AI referrer, channel, landing page, campaign and device.",
        "source": "First-party site sessions (visitor_sessions)", "evidence": "MEASURED", "freshness_hours": 48,
        "dimensions": ["date", "ai_engine", "page", "campaign", "channel", "device", "product"], "link": "/geo/ai-traffic",
    },
    "conversions": {
        "label": "Conversions and Revenue", "group": "CRO and Revenue",
        "description": "Conversion events reported by your site, attributed to the converting session (last touch): its AI referrer, channel, "
                       "landing page and campaign. Revenue is the reported value in your base currency.",
        "source": "First-party conversion events (conversion_events) joined to sessions", "evidence": "MEASURED", "freshness_hours": 48,
        "dimensions": ["date", "ai_engine", "page", "campaign", "channel", "device", "conversion_event", "product"], "link": "/geo/ai-traffic",
        "sensitive": True,
    },
    "products": {
        "label": "AI Shopping Products", "group": "AI Visibility",
        "description": "Products shown by AI shopping surfaces for your shopping prompts: which products appear, whose they are, and at what position.",
        "source": "AI shopping observations (shp_obs_products)", "evidence": "MEASURED", "freshness_hours": 24 * 8,
        "dimensions": ["date", "product", "ai_engine", "prompt", "competitor"], "link": "/geo/shopping",
    },
    "workflows": {
        "label": "Workflows", "group": "Operations",
        "description": "Runs of your marketing workflows: outcome and cost.",
        "source": "Workflow runs (wf_runs)", "evidence": "MEASURED", "freshness_hours": 24 * 30,
        "dimensions": ["date", "workflow", "status"], "link": "/automation/workflows",
    },
    "connected_analytics": {
        "label": "Connected Analytics", "group": "CRO and Revenue",
        "description": "Daily visits, conversions (orders or the chosen success event), revenue and page views from connected analytics platforms, "
                       "as totals or by landing page, campaign (tracking code) or channel (referrer type), one breakdown at a time.",
        "source": "Adobe Analytics report suites synchronised in the Integrations Center", "evidence": "MEASURED", "freshness_hours": 48,
        "dimensions": ["date", "page", "campaign", "channel", "source_system"], "link": "/integrations/center", "sensitive": True,
        "dim_dependent": True,
    },
    "crm": {
        "label": "CRM Leads and Revenue", "group": "CRO and Revenue",
        "description": "Leads (by creation date) and won deals (by close date) from the connected CRM, attributed to the first touch: channel, AI "
                       "engine, landing page and campaign. Deal amounts are in the CRM's currency.",
        "source": "HubSpot contacts and deals, Salesforce leads and opportunities, synchronised in the Integrations Center", "evidence": "MEASURED",
        "freshness_hours": 24, "dimensions": ["date", "channel", "ai_engine", "page", "campaign", "source_system", "crm_stage"],
        "link": "/integrations/center", "sensitive": True,
    },
}

GROUPS = ["AI Visibility", "SEO", "GEO", "CRO and Revenue", "Operations"]


def _m(key: str, label: str, dataset: str, agg: str, definition: str, *, unit: str = "", lower_is_better: bool = False,
       dims: Optional[List[str]] = None, exclude_dims: Optional[List[str]] = None, entity: bool = False, aliases: Optional[List[str]] = None,
       **spec: Any) -> Dict[str, Any]:
    ds = DATASETS[dataset]
    allowed = list(dims if dims is not None else ds["dimensions"])
    allowed = [d for d in allowed if d not in (exclude_dims or [])]
    return {"key": key, "label": label, "dataset": dataset, "aggregation": agg, "definition": definition, "unit": unit,
            "lower_is_better": lower_is_better, "dimensions": allowed, "entity_scoped": entity, "aliases": aliases or [],
            "source": ds["source"], "evidence": ds["evidence"], "freshness_hours": ds["freshness_hours"], **spec}


VALID = {"field": "status", "eq": "SUCCESS"}

METRICS_LIST: List[Dict[str, Any]] = [
    # ---- AI visibility
    _m("ai_visibility_pct", "AI Visibility %", "ai_visibility", "rate",
       "Share of valid AI answers that mention the brand (or the competitor, when grouped or filtered by competitor). Failed or unavailable "
       "answers are excluded from the denominator.", unit="%", entity=True, num={"field": "mentioned", "eq": 1}, den=VALID,
       aliases=["brand visibility", "visibility", "mention rate", "mentions", "mentioned", "brand mentions", "ai visibility"]),
    _m("share_of_voice", "Share of Voice", "ai_visibility", "share",
       "The brand's mentions as a share of all mentions of the brand and tracked competitors in the same valid answers.",
       unit="%", entity=True, num={"field": "mentioned", "eq": 1}, filter=VALID, aliases=["share of voice", "sov", "voice share"]),
    _m("recommendation_rate", "Recommendation Rate", "ai_visibility", "rate",
       "Share of valid AI answers that recommend the brand (or competitor).", unit="%", entity=True,
       num={"field": "recommended", "eq": 1}, den=VALID, aliases=["recommendation", "recommended", "recommend"]),
    _m("ai_citation_rate", "AI Citation Rate", "ai_visibility", "rate",
       "Share of valid AI answers that cite (link to) the brand's — or competitor's — website.", unit="%", entity=True,
       num={"field": "cited", "eq": 1}, den=VALID, aliases=["citation rate", "cited rate"]),
    _m("avg_brand_position", "Average Answer Position", "ai_visibility", "mean",
       "Average position at which the brand (or competitor) is first named in answers that mention it (1 = named first).",
       lower_is_better=True, entity=True, field="position", filter={"field": "mentioned", "eq": 1}, aliases=["answer position", "brand position"]),
    _m("avg_ai_citation_position", "Average Citation Position", "ai_visibility", "mean",
       "Average position of the brand's (or competitor's) citation among an answer's sources, in answers that cite it (1 = first source).",
       lower_is_better=True, entity=True, field="citation_position", filter={"field": "cited", "eq": 1},
       aliases=["citation position", "average citation position"]),
    _m("sentiment_score", "Sentiment Score", "ai_visibility", "mean",
       "Average sentiment toward the brand on a 0–100 scale (50 = neutral) in answers that mention it. Not measured for competitors.",
       field="sentiment_100", filter={"field": "mentioned", "eq": 1}, exclude_dims=["competitor"], own_only=True,
       aliases=["sentiment", "tone", "positivity"]),
    _m("prompt_coverage", "Prompt Coverage", "ai_visibility", "distinct_rate",
       "Share of tracked prompts with at least one valid answer mentioning the brand (or competitor) in the period.", unit="%", entity=True,
       field="prompt", num={"field": "mentioned", "eq": 1}, den=VALID, exclude_dims=["prompt"], aliases=["prompt coverage", "coverage of prompts"]),
    _m("valid_answers", "Valid AI Answers", "ai_visibility", "count",
       "Number of successful AI answers observed (the denominator of the visibility rates).", filter=VALID, own_only=True,
       exclude_dims=["competitor"], aliases=["answers", "observations", "responses"]),
    _m("response_coverage", "Response Coverage", "ai_visibility", "rate",
       "Valid answers as a share of all scheduled observations; low coverage means engines failed or were unavailable.",
       unit="%", num=VALID, den=None, own_only=True, exclude_dims=["competitor"]),
    # ---- AI citations (GEO)
    _m("citation_count", "Citation Count", "ai_citations", "count", "Number of source citations in AI answers.",
       aliases=["citations", "sources cited", "ai citations"]),
    _m("own_citation_count", "Citations of Your Pages", "ai_citations", "count",
       "Number of times AI answers cited a page on your own domains.", filter={"field": "ownership", "eq": "owned"},
       aliases=["our citations", "own citations", "citations of our pages", "page citations"]),
    _m("competitor_citation_count", "Competitor Citations", "ai_citations", "count",
       "Number of times AI answers cited a page on a tracked competitor's domain. Group by competitor to compare them.",
       filter={"field": "ownership", "eq": "competitor"}, aliases=["competitor citations"]),
    _m("avg_own_citation_position", "Average Position of Your Citations", "ai_citations", "mean",
       "Average position of your pages among an answer's cited sources (1 = first source).", lower_is_better=True, field="position",
       filter={"field": "ownership", "eq": "owned"}),
    _m("citing_domains", "Citing Domains", "ai_citations", "distinct", "Number of distinct domains cited.", field="domain",
       exclude_dims=["domain", "page"], aliases=["cited domains", "source domains"]),
    _m("competitor_only_citations", "Citations in Answers Without You", "ai_citations", "count",
       "Third-party citations in answers that mention or cite a competitor but do not mention your brand: the sources AI uses for competitors "
       "and not for you.", filter={"field": "competitor_gap", "eq": 1},
       aliases=["cite competitors but not us", "competitor only", "gap citations"]),
    # ---- fan-outs
    _m("fanout_queries", "Fan-out Queries", "prompt_fanouts", "distinct", "Distinct follow-up search queries AI engines ran for prompts.",
       field="query", aliases=["fanouts", "fan-outs", "fan out queries", "query fanout"]),
    _m("fanout_observations", "Fan-out Observations", "prompt_fanouts", "sum", "Times fan-out queries were observed.", field="times_seen"),
    # ---- rankings
    _m("avg_rank_position", "Average Ranking Position", "rankings", "mean",
       "Average Google position across rank checks where the site ranked (1 = top). Checks where it did not rank are excluded; see Ranked Share.",
       lower_is_better=True, field="position", aliases=["rankings", "ranking", "rank", "position", "google position", "average position"]),
    _m("ranked_share", "Ranked Share", "rankings", "rate", "Share of rank checks where the site ranked in the top 100 results.",
       unit="%", num={"field": "ranked", "eq": 1}, den=None),
    _m("top10_share", "Top-10 Share", "rankings", "rate", "Share of rank checks where the site ranked in the top 10.", unit="%",
       num={"field": "top10", "eq": 1}, den=None, aliases=["top 10", "first page"]),
    _m("keywords_tracked", "Keywords Checked", "rankings", "distinct", "Distinct keywords with a rank check.", field="keyword",
       exclude_dims=["keyword"], aliases=["keywords"]),
    _m("ai_overview_rate", "AI Overview Presence", "rankings", "rate", "Share of rank checks where Google showed an AI Overview.",
       unit="%", num={"field": "ai_overview", "eq": 1}, den=None, aliases=["ai overview"]),
    _m("ai_overview_citation_rate", "AI Overview Citation Rate", "rankings", "rate",
       "Share of rank checks with an AI Overview where the overview cited your site.", unit="%",
       num={"field": "ai_overview_cited", "eq": 1}, den={"field": "ai_overview", "eq": 1}),
    # ---- Search Console
    _m("organic_clicks", "Organic Clicks", "search_console", "sum", "Clicks from Google organic search (Search Console).", field="clicks",
       aliases=["clicks", "organic clicks"]),
    _m("organic_impressions", "Organic Impressions", "search_console", "sum", "Impressions in Google organic search (Search Console).",
       field="impressions", aliases=["impressions"]),
    _m("organic_ctr", "Organic CTR", "search_console", "ratio_fields", "Clicks ÷ impressions × 100.", unit="%", num_field="clicks",
       den_field="impressions", aliases=["ctr", "click-through rate", "click through rate"]),
    _m("organic_avg_position", "Search Console Average Position", "search_console", "wmean",
       "Impression-weighted average position in Google results (Search Console).", lower_is_better=True, field="position", weight="impressions"),
    # ---- GA4
    _m("ga4_organic_sessions", "Organic Sessions (GA4)", "ga4_organic", "sum", "Sessions from organic search landing on the page (GA4).",
       field="sessions"),
    _m("ga4_organic_revenue", "Organic Revenue (GA4)", "ga4_organic", "sum", "Revenue from organic-search sessions (GA4).", field="revenue",
       unit="currency"),
    # ---- backlinks
    _m("backlink_count", "Backlink Count", "backlinks", "last", "Live backlinks to the domain at the latest observation in the period.",
       field="backlinks", aliases=["backlinks", "links"]),
    _m("referring_domains", "Referring Domains", "backlinks", "last", "Distinct referring domains at the latest observation in the period.",
       field="referring_domains", aliases=["referring domains"]),
    _m("domain_rank", "Domain Rank", "backlinks", "last", "Link-index domain rank (0–1000) at the latest observation in the period.",
       field="domain_rank", aliases=["domain rating", "domain authority", "authority"]),
    # ---- technical issues
    _m("issue_count", "Technical Issues", "technical_issues", "count", "Number of findings in the latest completed audit.",
       aliases=["issues", "technical issues", "errors", "audit issues"]),
    _m("affected_pages", "Affected Pages", "technical_issues", "distinct", "Distinct pages affected by findings.", field="page",
       exclude_dims=["page"]),
    # ---- traffic
    _m("sessions", "Sessions", "traffic", "count", "Consented, non-bot visits measured by the Dristik snippet.",
       aliases=["sessions", "traffic", "visits", "visitors", "organic traffic"]),
    _m("ai_referral_sessions", "AI Referral Sessions", "traffic", "count", "Sessions referred by an AI assistant (by referrer or UTM).",
       filter={"field": "is_ai", "eq": 1}, aliases=["ai referrals", "ai referral", "ai traffic", "ai sessions", "referrals from ai"]),
    _m("ai_referral_share", "AI Referral Share", "traffic", "rate", "AI referral sessions as a share of all sessions.", unit="%",
       num={"field": "is_ai", "eq": 1}, den=None, exclude_dims=["ai_engine"]),
    # ---- conversions and revenue
    _m("conversions", "Conversions", "conversions", "count", "Conversion events reported by your site.", aliases=["conversions", "sales", "orders"]),
    _m("leads", "Leads", "conversions", "count", "Conversion events of the lead funnel (lead, signup, contact, demo, form submissions).",
       filter={"field": "is_lead", "eq": 1}, aliases=["leads", "signups", "sign ups", "demo requests"]),
    _m("revenue", "Revenue", "conversions", "sum", "Reported conversion value in the base currency, attributed to the converting session.",
       field="revenue", unit="currency", aliases=["revenue", "sales value", "income", "money"]),
    _m("conversion_rate", "Conversion Rate", "conversions", "ratio", "Conversions ÷ sessions × 100 for the same grouping.", unit="%",
       num_metric="conversions", den_metric="sessions", dims=["date", "ai_engine", "page", "campaign", "channel", "device", "product"],
       aliases=["conversion rate", "cvr"]),
    # ---- products
    _m("product_appearances", "Product Appearances", "products", "count", "Times a product was shown by an AI shopping surface.",
       aliases=["product appearances", "product mentions"]),
    _m("own_product_appearances", "Your Product Appearances", "products", "count", "Times one of your products was shown.",
       filter={"field": "is_own", "eq": 1}),
    _m("avg_product_position", "Average Product Position", "products", "mean", "Average position of the product in the shopping result.",
       lower_is_better=True, field="position"),
    # ---- workflows
    _m("workflow_runs", "Workflow Runs", "workflows", "count", "Workflow runs started.", aliases=["workflow runs", "runs"]),
    _m("failed_workflow_runs", "Failed Workflow Runs", "workflows", "count", "Workflow runs that failed.", filter={"field": "status", "eq": "failed"},
       exclude_dims=["status"]),
    _m("workflow_cost", "Workflow Cost", "workflows", "sum", "Model and API cost of workflow runs (USD, as recorded).", field="cost_usd", unit="USD"),
    # ---- connected analytics (Adobe Analytics)
    _m("ext_sessions", "Visits (connected analytics)", "connected_analytics", "sum", "Visits reported by the connected analytics platform.",
       field="sessions", aliases=["adobe visits", "adobe sessions", "adobe traffic"]),
    _m("ext_conversions", "Conversions (connected analytics)", "connected_analytics", "sum",
       "Orders, or the success event chosen on the connection, reported by the connected analytics platform.", field="conversions",
       aliases=["adobe orders", "adobe conversions"]),
    _m("ext_revenue", "Revenue (connected analytics)", "connected_analytics", "sum", "Revenue reported by the connected analytics platform.",
       field="revenue", unit="currency", aliases=["adobe revenue"]),
    _m("ext_pageviews", "Page Views (connected analytics)", "connected_analytics", "sum", "Page views reported by the connected analytics platform.",
       field="pageviews", aliases=["adobe page views", "adobe pageviews"]),
    # ---- CRM
    _m("crm_leads", "CRM Leads", "crm", "count", "Leads created in the CRM (HubSpot contacts, Salesforce leads), on their creation date.",
       filter={"field": "kind", "eq": "lead"}, aliases=["crm leads", "hubspot leads", "salesforce leads", "new contacts"]),
    _m("crm_converted_leads", "Converted CRM Leads", "crm", "count",
       "Leads that converted (HubSpot: a first conversion or customer stage; Salesforce: IsConverted).", filter={"field": "converted", "eq": 1},
       aliases=["converted leads", "crm conversions"]),
    _m("crm_won_deals", "Won Deals", "crm", "count", "Deals closed-won in the CRM, on their close date.", filter={"field": "kind", "eq": "deal_won"},
       aliases=["won deals", "closed won deals", "deals won", "closed deals"]),
    _m("crm_revenue", "CRM Revenue (closed-won)", "crm", "sum",
       "Amount of closed-won deals, attributed to the first touch of the associated contact or converted lead.", field="amount", unit="currency",
       aliases=["crm revenue", "closed won revenue", "deal revenue", "pipeline revenue", "sales revenue"]),
]
METRICS: Dict[str, Dict[str, Any]] = {m["key"]: m for m in METRICS_LIST}


def metric_datasets(key: str) -> List[str]:
    m = METRICS[key]
    if m["aggregation"] == "ratio":
        return sorted({METRICS[m["num_metric"]]["dataset"], METRICS[m["den_metric"]]["dataset"]})
    return [m["dataset"]]


def describe() -> Dict[str, Any]:
    """The catalogue as shown to people (and to the analyst model)."""
    return {
        "groups": GROUPS,
        "datasets": [{"key": k, **{f: v[f] for f in ("label", "group", "description", "source", "evidence", "freshness_hours", "dimensions", "link")},
                      "windowed": bool(v.get("windowed")), "sensitive": bool(v.get("sensitive")),
                      "metrics": [m["key"] for m in METRICS_LIST if m["dataset"] == k]} for k, v in DATASETS.items()],
        "dimensions": [{"key": k, **v} for k, v in DIMENSIONS.items()],
        "metrics": [{k: m[k] for k in ("key", "label", "dataset", "aggregation", "definition", "unit", "lower_is_better", "dimensions",
                                       "source", "evidence", "freshness_hours", "entity_scoped")} for m in METRICS_LIST],
    }
