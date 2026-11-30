"""
Applicability checks and deterministic measurements for the specialised SEO agents
(app, e-commerce, forecasting, governance, local, news, policy compliance, programmatic).

Each check decides from crawled pages whether the agent applies to this site. If it does, the
check records real measurements and code-proven claims, and the agent's AI step then runs with
that context. If it does not, the agent is reported as not applicable with a specific reason.
Before this, all eight were always marked not applicable and never ran.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlparse

AddFn = Callable[..., None]

_PRODUCT_TYPES = {"product", "productgroup", "offer", "aggregateoffer", "productmodel"}
_ARTICLE_TYPES = {"article", "newsarticle", "blogposting", "reportagenewsarticle", "techarticle"}
_APP_TYPES = {"softwareapplication", "mobileapplication", "webapplication"}
_LOCAL_TYPES = {
    "localbusiness", "store", "restaurant", "foodestablishment", "dentist", "medicalclinic",
    "legalservice", "attorney", "realestateagent", "autodealer", "homeandconstructionbusiness",
    "professionalservice", "lodgingbusiness", "hotel", "healthandbeautybusiness", "automotivebusiness",
}
_SHOP_URL = re.compile(r"/(products?|shop|store|collections?|cart|checkout|catalog)(/|$|\?)", re.I)
_ARTICLE_URL = re.compile(r"/(news|blog|articles?|press|insights|stories|posts?)/[^/?#]+", re.I)
_FACET_PARAMS = ("color", "colour", "size", "sort", "filter", "price", "brand", "page", "order", "variant")
_APP_STORE_HOSTS = ("apps.apple.com", "itunes.apple.com", "play.google.com")
_MAPS_HOSTS = ("google.com/maps", "maps.google.", "maps.app.goo.gl", "goo.gl/maps")


def _types(page: Any) -> set:
    return {str(t).lower() for t in (getattr(page, "schema_types", None) or [])}


def _schema_nodes(page: Any) -> List[Dict[str, Any]]:
    nodes: List[Dict[str, Any]] = []

    def walk(obj: Any) -> None:
        if isinstance(obj, dict):
            nodes.append(obj)
            for v in obj.values():
                walk(v)
        elif isinstance(obj, list):
            for v in obj:
                walk(v)

    for blob in (getattr(page, "raw_schema", None) or []) + (getattr(page, "structured_data", None) or []):
        walk(blob)
    return nodes


def _node_type(node: Dict[str, Any]) -> set:
    t = node.get("@type")
    vals = t if isinstance(t, list) else [t]
    return {str(v).lower() for v in vals if v}


def _pct(part: int, whole: int) -> float:
    return round(100.0 * part / whole, 1) if whole else 0.0


def _url(page: Any) -> str:
    return str(getattr(page, "url", "") or "")


# ---------------------------------------------------------------- e-commerce

def _ecommerce(pages: List[Any], obs: Dict[str, Any], add: AddFn, Severity: Any) -> Optional[str]:
    product_pages = [
        p for p in pages
        if _types(p) & _PRODUCT_TYPES
        or str(getattr(p, "page_type", "") or "").lower() in ("product", "ecommerce", "collection", "category")
        or _SHOP_URL.search(_url(p))
    ]
    if not product_pages:
        return "no_product_or_shop_pages"
    with_schema = [p for p in product_pages if _types(p) & {"product", "productgroup"}]
    offers_ok = 0
    offers_total = 0
    for p in with_schema:
        for node in _schema_nodes(p):
            if _node_type(node) & {"product", "productgroup"}:
                offers_total += 1
                offer = node.get("offers")
                offer = offer[0] if isinstance(offer, list) and offer else offer
                if isinstance(offer, dict) and offer.get("price") is not None and offer.get("availability"):
                    offers_ok += 1
    facet_links = sorted({
        link for p in pages for link in (getattr(p, "internal_links", None) or [])
        if "?" in link and any(f"{k}=" in link.lower() for k in _FACET_PARAMS)
    })
    obs.update({
        "product_pages": len(product_pages),
        "product_pages_with_product_schema": len(with_schema),
        "product_schema_with_price_and_availability": offers_ok,
        "product_schema_nodes": offers_total,
        "faceted_parameter_links": len(facet_links),
        "faceted_link_examples": facet_links[:5],
    })
    missing = len(product_pages) - len(with_schema)
    if missing:
        add(f"{missing} of {len(product_pages)} product or shop page(s) have no Product schema.",
            Severity.MEDIUM, "Add Product schema with name, image, offers (price, priceCurrency, availability) to each product page.")
    if offers_total and offers_ok < offers_total:
        add(f"{offers_total - offers_ok} of {offers_total} Product schema block(s) lack an offer with both price and availability.",
            Severity.MEDIUM, "Give every Product an Offer with price, priceCurrency and availability.")
    if len(facet_links) >= 10:
        add(f"{len(facet_links)} internal link(s) use filter or sort parameters, a faceted-navigation crawl-trap risk.",
            Severity.LOW, "Canonicalise filtered URLs to the base listing and keep crawl-only facets out of internal links.")
    return None


# ---------------------------------------------------------------- local

def _local(pages: List[Any], obs: Dict[str, Any], add: AddFn, Severity: Any) -> Optional[str]:
    local_schema = [p for p in pages if any(t in _LOCAL_TYPES or t.endswith("business") for t in _types(p))]
    phones: Counter = Counter()
    addresses: Counter = Counter()
    map_signals = 0
    for p in pages:
        nap = getattr(p, "nap_data", None) or {}
        for ph in nap.get("phone_numbers") or []:
            phones[re.sub(r"\D", "", str(ph))[-10:]] += 1
        for ad in nap.get("addresses") or []:
            addresses[" ".join(str(ad).lower().split())[:80]] += 1
        if nap.get("has_map_embed") or nap.get("gbp_links"):
            map_signals += 1
        elif any(h in link.lower() for link in (getattr(p, "external_links", None) or []) for h in _MAPS_HOSTS):
            map_signals += 1
    if not (local_schema or addresses or map_signals):
        return "no_local_business_signals"
    obs.update({
        "pages_with_local_business_schema": len(local_schema),
        "distinct_phone_numbers": len(phones),
        "distinct_addresses": len(addresses),
        "pages_with_map_or_profile_link": map_signals,
    })
    if addresses and not local_schema:
        add("The site publishes a street address but no page carries LocalBusiness (or subtype) schema.",
            Severity.MEDIUM, "Add LocalBusiness schema (the most specific subtype) with name, address, telephone and geo to the contact or location page.")
    if len(phones) > 2:
        add(f"{len(phones)} different phone numbers appear across the site, which weakens NAP consistency.",
            Severity.LOW, "Use one canonical phone number per location and keep it identical everywhere it appears.")
    return None


# ---------------------------------------------------------------- news / editorial

def _news(pages: List[Any], obs: Dict[str, Any], add: AddFn, Severity: Any) -> Optional[str]:
    by_schema = [p for p in pages if _types(p) & _ARTICLE_TYPES]
    by_url = [p for p in pages if _ARTICLE_URL.search(_url(p))]
    articles = {_url(p): p for p in by_schema + by_url}
    if not by_schema and len(by_url) < 3:
        return "no_editorial_or_article_pages"
    dated = authored = 0
    for p in articles.values():
        nodes = [n for n in _schema_nodes(p) if _node_type(n) & _ARTICLE_TYPES]
        if any(n.get("datePublished") or n.get("dateModified") for n in nodes):
            dated += 1
        if any(n.get("author") for n in nodes):
            authored += 1
    total = len(articles)
    no_schema = total - len({_url(p) for p in by_schema})
    obs.update({"article_pages": total, "article_schema_pages": len(by_schema),
                "articles_with_dates_in_schema": dated, "articles_with_author_in_schema": authored})
    if no_schema:
        add(f"{no_schema} of {total} article page(s) have no Article/NewsArticle/BlogPosting schema.",
            Severity.MEDIUM, "Add Article (or NewsArticle/BlogPosting) schema with headline, datePublished, dateModified and author.")
    if total and dated < total:
        add(f"{total - dated} of {total} article page(s) expose no datePublished or dateModified in schema.",
            Severity.LOW, "Publish datePublished and dateModified in Article schema so freshness is machine-readable.")
    if total and authored < total:
        add(f"{total - authored} of {total} article page(s) name no author in schema.",
            Severity.LOW, "Add an author (Person with name and profile URL) to each article's schema.")
    return None


# ---------------------------------------------------------------- app

def _app(pages: List[Any], obs: Dict[str, Any], add: AddFn, Severity: Any) -> Optional[str]:
    store_links = sorted({
        link for p in pages for link in (getattr(p, "external_links", None) or [])
        if any(h in link.lower() for h in _APP_STORE_HOSTS)
    })
    banner_pages = [
        p for p in pages
        if any(k.lower() in ("apple-itunes-app", "google-play-app") for k in (getattr(p, "meta_tags", None) or {}))
    ]
    app_schema = [p for p in pages if _types(p) & _APP_TYPES]
    if not (store_links or banner_pages or app_schema):
        return "no_mobile_app_signals"
    obs.update({"app_store_links": len(store_links), "app_store_link_examples": store_links[:4],
                "pages_with_smart_app_banner": len(banner_pages), "pages_with_app_schema": len(app_schema),
                "universal_links_checked": False})
    if store_links and not banner_pages:
        add("The site links to an app store listing but no page declares a smart app banner (apple-itunes-app meta).",
            Severity.LOW, "Add the apple-itunes-app meta tag (and an Android equivalent) to the app landing page.")
    if store_links and not app_schema:
        add("The app is linked from the site but no page carries SoftwareApplication or MobileApplication schema.",
            Severity.LOW, "Add MobileApplication schema with name, operatingSystem, applicationCategory and offers to the app page.")
    return None


# ---------------------------------------------------------------- programmatic

def _template_clusters(pages: List[Any]) -> Dict[str, List[Any]]:
    clusters: Dict[str, List[Any]] = defaultdict(list)
    for p in pages:
        path = urlparse(_url(p)).path.rstrip("/")
        parts = [s for s in path.split("/") if s]
        if len(parts) >= 2:
            clusters["/" + "/".join(parts[:-1]) + "/{slug}"].append(p)
    return clusters


def _programmatic(pages: List[Any], obs: Dict[str, Any], add: AddFn, Severity: Any) -> Optional[str]:
    if len(pages) < 20:
        return "fewer_than_20_pages"
    big = {k: v for k, v in _template_clusters(pages).items() if len(v) >= 10}
    if not big:
        return "no_url_template_with_10_or_more_pages"
    summary = []
    for pattern, members in sorted(big.items(), key=lambda kv: -len(kv[1]))[:5]:
        thin = sum(1 for p in members if getattr(p, "thin_content", False))
        titles = Counter(str(getattr(p, "title", "") or "").strip().lower() for p in members)
        dup_titles = sum(c for t, c in titles.items() if t and c > 1)
        summary.append({"pattern": pattern, "pages": len(members), "thin_pages": thin, "duplicate_title_pages": dup_titles})
        if _pct(thin, len(members)) >= 30:
            add(f"{thin} of {len(members)} pages under {pattern} are thin, a scaled low-value content risk.",
                Severity.MEDIUM, "Add unique, page-specific substance to each templated page, or noindex and consolidate the weakest ones.")
        if _pct(dup_titles, len(members)) >= 30:
            add(f"{dup_titles} of {len(members)} pages under {pattern} share a title with another page in the template.",
                Severity.MEDIUM, "Generate titles from each page's unique attribute (place, product, comparison) so no two pages share one.")
    obs["template_clusters"] = summary
    return None


# ---------------------------------------------------------------- policy compliance

def _policy(pages: List[Any], obs: Dict[str, Any], add: AddFn, Severity: Any) -> Optional[str]:
    cross_domain = []
    long_chains = []
    for p in pages:
        chain = getattr(p, "redirect_chain", None) or []
        if len(chain) > 2:
            long_chains.append(_url(p))
        start_host = urlparse(_url(p)).hostname or ""
        final_host = urlparse(str(getattr(p, "final_url", "") or "")).hostname or start_host
        if start_host and final_host and start_host.removeprefix("www.") != final_host.removeprefix("www."):
            cross_domain.append(_url(p))
    thin = sum(1 for p in pages if getattr(p, "thin_content", False))
    obs.update({"cross_domain_redirects": len(cross_domain), "redirect_chains_over_2_hops": len(long_chains),
                "thin_pages": thin, "thin_page_share_pct": _pct(thin, len(pages))})
    if cross_domain:
        add(f"{len(cross_domain)} crawled URL(s) redirect to a different domain; confirm each is intentional (sneaky-redirect review).",
            Severity.LOW, "Keep redirects same-site unless deliberate, and document any cross-domain redirect.")
    if long_chains:
        add(f"{len(long_chains)} URL(s) pass through redirect chains longer than 2 hops.",
            Severity.LOW, "Point links and redirects straight at the final URL.")
    if len(pages) >= 10 and _pct(thin, len(pages)) >= 40:
        add(f"{thin} of {len(pages)} crawled pages are thin; review for scaled low-value content.",
            Severity.MEDIUM, "Consolidate or expand thin pages so each offers unique value.")
    return None


# ---------------------------------------------------------------- governance

def _governance(pages: List[Any], obs: Dict[str, Any], add: AddFn, Severity: Any) -> Optional[str]:
    if len(pages) < 10:
        return "site_too_small_for_template_governance"
    clusters = _template_clusters(pages)
    page_types = Counter(str(getattr(p, "page_type", "") or "general") for p in pages)
    obs.update({"url_templates": len(clusters), "largest_templates": sorted(((k, len(v)) for k, v in clusters.items()), key=lambda kv: -kv[1])[:5],
                "page_types": dict(page_types.most_common(8))})
    return None


# ---------------------------------------------------------------- forecasting

def _forecasting(blackboard: Any, obs: Dict[str, Any]) -> Optional[str]:
    state = getattr(blackboard, "blackboard_state", None) or {}
    demand = state.get("search_demand") or {}
    keywords = demand.get("keywords") or []
    if str(demand.get("status") or "").upper() != "MEASURED" or not keywords:
        # Not "not applicable": the site may well benefit; the input data is missing.
        obs["measurement_state"] = "unmeasured"
        obs["unmeasured_reason"] = "search_console_keyword_data_required"
        return ""
    obs.update({"keywords_measured": len(keywords), "keyword_examples": [str(k.get("query") or k.get("keyword") or k)[:60] if isinstance(k, dict) else str(k)[:60] for k in keywords[:8]]})
    return None


CHECKS = {
    "seo.specialized.ecommerce.v3": _ecommerce,
    "seo.specialized.local.v3": _local,
    "seo.specialized.news.v3": _news,
    "seo.specialized.app.v3": _app,
    "seo.specialized.programmatic.v3": _programmatic,
    "seo.specialized.policy_compliance.v3": _policy,
    "seo.specialized.governance.v3": _governance,
}


def run_specialized_check(aid: str, pages: List[Any], blackboard: Any, observations: Dict[str, Any], add: AddFn, Severity: Any) -> None:
    """Set measurement_state (measured / not_applicable / unmeasured) and add code-proven claims."""
    if aid == "seo.specialized.forecasting.v3":
        if _forecasting(blackboard, observations) is None:
            observations["measurement_state"] = "measured"
        return
    if not pages:
        observations["measurement_state"] = "unmeasured"
        observations["unmeasured_reason"] = "no_pages"
        return
    check = CHECKS.get(aid)
    if check is None:
        observations["measurement_state"] = "not_applicable"
        observations["unmeasured_reason"] = "no_applicability_check"
        return
    reason = check(pages, observations, add, Severity)
    if reason:
        observations["measurement_state"] = "not_applicable"
        observations["unmeasured_reason"] = reason
    else:
        observations["measurement_state"] = "measured"


# =====================================================================================
# Live-data GEO/AEO specialists (run in the second specialist pass, after the AI search
# simulation, the live AI-visibility monitor, the citation tracker and the GA4 pull).
# =====================================================================================

_ANALYTICS_STATE_REASON = {
    "NOT_CONNECTED": "analytics_connector_not_configured",
    "NOT_AUTHORIZED": "analytics_authorization_expired",
    "FETCH_FAILED": "analytics_fetch_failed",
    "LOCKED_BY_TIER": "analytics_locked_by_tier",
}
_QUESTION = re.compile(r"^(who|what|when|where|why|how|which|is|are|can|does|do|should|will)\b", re.I)


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def live_visibility_summary(blackboard: Any) -> Optional[Dict[str, Any]]:
    """Compact view of the live AI answers for this audit, or None when nothing was measured."""
    state = getattr(blackboard, "blackboard_state", None) or {}
    card = getattr(blackboard, "ai_visibility_scorecard", None) or state.get("ai_visibility_scorecard")
    dash = state.get("ai_citation_dashboard") or {}
    bench = state.get("geo_benchmark_report") or {}
    evals = getattr(blackboard, "commercial_evaluations", None) or []
    card_measured = str(_get(card, "status") or "") == "MEASURED" and int(_get(card, "engines_measured", 0) or 0) > 0
    dash_live = bool(_get(dash, "is_live"))
    if not (card_measured or dash_live or evals):
        return None
    summary: Dict[str, Any] = {}
    if card_measured:
        summary["monitor"] = {k: _get(card, k) for k in (
            "engines_measured", "engines_requested", "engines_queried", "surfaces_not_queried", "queries", "repeats",
            "successful_runs", "failed_runs", "mention_rate_pct", "citation_rate_pct", "competitor_visibility_pct",
            "entity_accuracy_pct", "hallucination_rate_pct", "service_recognition_pct", "pricing_recognition_pct",
        )}
    if dash_live:
        competitors = Counter(
            str(_get(q, "primary_competitor_capturing") or "") for q in (_get(dash, "tracked_queries") or [])
        )
        summary["tracker"] = {
            "overall_ai_citation_score": _get(dash, "overall_ai_citation_score"),
            "discovery_citation_rate": _get(dash, "discovery_citation_rate"),
            "discovery_mention_rate": _get(dash, "discovery_mention_rate"),
            "branded_mention_rate": _get(dash, "branded_mention_rate"),
            "engines_breakdown": _get(dash, "engines_breakdown"),
            "competitors_capturing_queries": [c for c, _ in competitors.most_common(5) if c and not c.startswith(("None", "Unmeasured"))],
            "blindspots": list(_get(dash, "critical_ai_blindspots") or [])[:5],
        }
    if bench:
        summary["benchmark_blindspots"] = list(_get(bench, "critical_blindspots") or [])[:5]
    if evals:
        summary["simulated_buyer_queries"] = len(evals)
    return summary


def _live_evidence_id(blackboard: Any, summary: Dict[str, Any]) -> Optional[str]:
    """One evidence record for the live results, shared by every live-data specialist."""
    import json as _json

    state = getattr(blackboard, "blackboard_state", None)
    if isinstance(state, dict) and state.get("live_ai_visibility_evidence_id"):
        return state["live_ai_visibility_evidence_id"]
    store = getattr(blackboard, "evidence_store", None)
    if store is None:
        return None
    ev = store.add_evidence(
        source_type="live_ai_visibility",
        analyzer="live_ai_visibility_stage",
        url=getattr(blackboard, "website_url", None),
        selector="ai_visibility_scorecard+ai_citation_dashboard",
        text=_json.dumps(summary, default=str)[:4000],
        value=summary,
    )
    ev_id = getattr(ev, "id", None)
    if isinstance(state, dict) and ev_id:
        state["live_ai_visibility_evidence_id"] = ev_id
    return ev_id


def run_live_data_check(aid: str, blackboard: Any, observations: Dict[str, Any], add: AddFn, Severity: Any) -> None:
    if aid in ("aeo.business_attribution.v3", "geo.referral_analyst.v3"):
        _analytics_check(aid, blackboard, observations, add, Severity)
        return
    summary = live_visibility_summary(blackboard)
    if summary is None:
        observations["measurement_state"] = "unmeasured"
        observations["unmeasured_reason"] = "live_ai_citation_providers_not_configured"
        return
    observations["measurement_state"] = "measured"
    observations["live_ai_visibility"] = summary
    monitor = summary.get("monitor") or {}
    tracker = summary.get("tracker") or {}
    observations["engines_measured"] = monitor.get("engines_measured") or 0
    observations["evaluations_count"] = summary.get("simulated_buyer_queries") or 0
    ref = _live_evidence_id(blackboard, summary)
    refs = [ref] if ref else None

    if aid == "aeo.live_benchmark.v3" and monitor:
        mention = monitor.get("mention_rate_pct")
        cite = monitor.get("citation_rate_pct")
        if mention is not None:
            sev = Severity.HIGH if mention < 30 else Severity.MEDIUM if mention < 60 else Severity.LOW
            add(f"Live AI answers mentioned the brand in {mention:.0f}% and cited the site in {cite or 0:.0f}% of "
                f"{monitor.get('successful_runs')} search-grounded answers across {monitor.get('engines_measured')} engine(s).",
                sev, "Strengthen entity facts and answer-ready content for the buyer questions where engines leave the brand out.", refs=refs)
    elif aid == "aeo.citation_analysis.v3" and (tracker or monitor):
        disc = tracker.get("discovery_citation_rate")
        comps = tracker.get("competitors_capturing_queries") or []
        if disc is not None:
            sev = Severity.HIGH if disc < 10 else Severity.MEDIUM if disc < 40 else Severity.LOW
            add(f"Search-grounded AI answers cited the site in {disc:.0f}% of unbranded discovery queries"
                + (f"; the sources cited instead include {', '.join(comps[:3])}." if comps else "."),
                sev, "Publish citable comparison and category pages for those queries, and earn coverage on the sources engines already cite.", refs=refs)
    elif aid == "geo.measurement_analyst.v3" and monitor:
        req = monitor.get("engines_requested") or monitor.get("engines_measured")
        failed = monitor.get("failed_runs") or 0
        sev = Severity.MEDIUM if (req and monitor.get("engines_measured", 0) < req) or failed else Severity.INFO
        add(f"Live measurement covered {monitor.get('engines_measured')} of {req} engine(s), {monitor.get('queries')} queries × "
            f"{monitor.get('repeats')} repeat(s); {failed} run(s) failed or were not search-grounded.",
            sev, "Fix the failing engines' keys or quotas so every configured engine is measured.", refs=refs)


def _analytics_check(aid: str, blackboard: Any, observations: Dict[str, Any], add: AddFn, Severity: Any) -> None:
    state = getattr(blackboard, "blackboard_state", None) or {}
    ga = state.get("ga4_ai_referrals") or {}
    gp = state.get("google_performance") or {}
    gsc = gp.get("search_console") if isinstance(gp, dict) else None
    ga_measured = ga.get("state") == "MEASURED"
    gsc_measured = isinstance(gsc, dict) and gsc.get("state") == "MEASURED"
    if aid == "geo.referral_analyst.v3" and not ga_measured:
        observations["measurement_state"] = "unmeasured"
        observations["unmeasured_reason"] = _ANALYTICS_STATE_REASON.get(str(ga.get("state") or "NOT_CONNECTED"), "analytics_connector_not_configured")
        return
    if aid == "aeo.business_attribution.v3" and not (ga_measured or gsc_measured):
        observations["measurement_state"] = "unmeasured"
        observations["unmeasured_reason"] = _ANALYTICS_STATE_REASON.get(str(ga.get("state") or "NOT_CONNECTED"), "analytics_connector_not_configured")
        return
    observations["measurement_state"] = "measured"
    store = getattr(blackboard, "evidence_store", None)
    refs = None
    if ga_measured:
        assistants = [{"assistant": a.get("assistant"), "sessions": a.get("sessions"), "key_events": a.get("key_events")}
                      for a in (ga.get("assistants") or [])[:6]]
        total = float(ga.get("total_ai_sessions") or 0)
        key_events = sum(float(a.get("key_events") or 0) for a in ga.get("assistants") or [])
        observations["ga4_ai_referrals"] = {"total_ai_sessions": total, "ai_key_events": key_events, "assistants": assistants,
                                            "top_landing_pages": (ga.get("top_landing_pages") or [])[:5],
                                            "period_days": ga.get("period_days"), "limitation": ga.get("limitation")}
        if store is not None:
            ev = store.add_evidence(source_type="ga4_ai_referrals", analyzer=aid, url=getattr(blackboard, "website_url", None),
                                    selector=f"ga4:{ga.get('property_id')}", text=f"GA4 AI-referral sessions: {total:.0f}; assistants: {assistants}",
                                    value=observations["ga4_ai_referrals"])
            refs = [ev.id] if getattr(ev, "id", None) else None
        if total == 0:
            add(f"GA4 recorded no sessions referred by AI assistants in the last {ga.get('period_days') or 30} days.",
                Severity.MEDIUM, "Make key pages citable by AI answer engines and tag AI-referral links so visits are attributable.", refs=refs)
        else:
            named = ", ".join(f"{a['assistant']} {a['sessions']:.0f}" for a in assistants[:4])
            add(f"GA4 recorded {total:.0f} AI-referral session(s) in the last {ga.get('period_days') or 30} days ({named}), "
                f"with {key_events:.0f} key event(s). Figures are a floor: unattributed AI visits are not counted.",
                Severity.INFO, "Track AI-referral landing pages and conversions as their own segment in GA4.", refs=refs)
    if aid == "aeo.business_attribution.v3" and gsc_measured:
        queries = [q for q in (gsc.get("queries") or []) if isinstance(q, dict)]
        questions = [q for q in queries if _QUESTION.search(str(q.get("query") or ""))]
        observations["search_console_question_queries"] = {"top_queries": len(queries), "question_queries": len(questions),
                                                           "examples": [q.get("query") for q in questions[:5]]}
