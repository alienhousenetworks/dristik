"""Search Console, DataForSEO, and on-page crawl topic seeds for the sealed audit.

Query-level search volume advice is allowed only when Search Console or DataForSEO
measured this domain. When neither provider is configured/connected, status is
returned as NOT_CONFIGURED alongside the extracted on-page topic/intent clusters
(clearly distinguishing observed on-page topic targeting from unmeasured external search volume).
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

logger = logging.getLogger("dristik.search_demand")


def _domain(value: str) -> str:
    raw = (value or "").strip().lower()
    if not raw:
        return ""
    if not raw.startswith(("http://", "https://")):
        raw = f"https://{raw}"
    return urlparse(raw).netloc.replace("www.", "").split(":")[0]


def _classify_intent(phrase: str) -> str:
    low = phrase.lower()
    if any(k in low for k in ("buy", "price", "pricing", "cost", "shop", "order", "bundle", "kit", "discount", "offer", "plan")):
        return "Transactional / Commercial"
    if any(k in low for k in ("vs", "compare", "alternative", "best", "top", "review", "rating")):
        return "Commercial Investigation"
    if any(k in low for k in ("how", "what", "why", "guide", "benefits", "ingredients", "instructions", "faq")):
        return "Informational"
    return "Commercial / Navigational"


def extract_crawl_topic_seeds(
    pages: Optional[List[Any]] = None,
    business_profile: Optional[Any] = None,
) -> Dict[str, Any]:
    """
    Extracts seed keywords and topic/intent clusters strictly from observed
    business_profile and crawled page titles, H1s, and H2s.
    Never fabricates external search volume.
    """
    seeds: List[str] = []
    topic_clusters: List[Dict[str, Any]] = []
    seen = set()

    def _add_seed(term: str, source: str, page_url: Optional[str] = None):
        cleaned = re.sub(r"\s+", " ", (term or "").strip())
        cleaned = cleaned.strip("|-–—:•· ")
        if not cleaned or len(cleaned) < 3 or len(cleaned) > 90:
            return
        norm = cleaned.lower()
        if norm in {"home", "welcome", "index", "untitled", "unknown", "unknown business"}:
            return
        if norm not in seen:
            seen.add(norm)
            seeds.append(cleaned)
            topic_clusters.append({
                "topic": cleaned,
                "intent": _classify_intent(cleaned),
                "source": source,
                "target_url": page_url,
                "search_volume": None,
                "volume_status": "UNMEASURED_EXTERNAL_VOLUME",
            })

    if business_profile:
        for attr in ("niche", "sub_niche", "industry"):
            val = getattr(business_profile, attr, None)
            if val:
                _add_seed(str(val), f"business_profile.{attr}")
        for list_attr in ("products", "services"):
            for item in (getattr(business_profile, list_attr, None) or []):
                if item:
                    _add_seed(str(item), f"business_profile.{list_attr}")

    for p in (pages or []):
        p_url = getattr(p, "url", None) if not isinstance(p, dict) else p.get("url")
        title = getattr(p, "title", None) if not isinstance(p, dict) else p.get("title")
        h1s = (getattr(p, "h1", None) if not isinstance(p, dict) else p.get("h1")) or []
        h2s = (getattr(p, "h2", None) if not isinstance(p, dict) else p.get("h2")) or []

        if title:
            # Split on separators only (" | ", " - ", " — ", ": "), not on hyphens inside words.
            for seg in re.split(r"\s+[|\-–—]\s+|\s*\|\s*|:\s+", str(title)):
                _add_seed(seg, "page_title", p_url)
        for h1 in h1s[:3]:
            _add_seed(str(h1), "page_h1", p_url)
        for h2 in h2s[:5]:
            _add_seed(str(h2), "page_h2", p_url)

    return {
        "seed_keywords": seeds[:25],
        "on_page_topic_clusters": topic_clusters[:25],
        "measurement_disclaimer": (
            "On-page topic clusters are observed from crawled DOM titles/headings and BusinessProfile. "
            "External monthly search volume is unmeasured unless Search Console or DataForSEO is connected."
        ),
    }


def _optional_number(value: Any) -> Any:
    if value is None or isinstance(value, bool) or value == "":
        return None
    if isinstance(value, (int, float)):
        return value
    try:
        number = float(str(value).strip().replace(",", ""))
    except (TypeError, ValueError):
        return None
    if number.is_integer():
        return int(number)
    return number


def _keyword_text(row: Dict[str, Any]) -> str:
    return str(row.get("keyword") or row.get("query") or "").strip()


def merge_measured_keywords(
    queries: Optional[List[Dict[str, Any]]] = None,
    serp_rows: Optional[List[Dict[str, Any]]] = None,
    keyword_metrics: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """One row per query. Fields a provider did not measure stay None."""
    merged: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []

    def slot(text: str) -> Optional[Dict[str, Any]]:
        key = re.sub(r"\s+", " ", (text or "").strip().lower())
        if not key:
            return None
        if key not in merged:
            merged[key] = {
                "keyword": text.strip(),
                "query": text.strip(),
                "url": "",
                "page": "",
                "impressions": None,
                "clicks": None,
                "ctr": None,
                "position": None,
                "search_volume": None,
                "difficulty": None,
                "keyword_difficulty": None,
                "cpc": None,
                "cpc_usd": None,
                "provider": None,
                "source": None,
                "sources": [],
            }
            order.append(key)
        return merged[key]

    def add_source(item: Dict[str, Any], name: str) -> None:
        label = str(name or "").strip()
        if label and label not in item["sources"]:
            item["sources"].append(label)

    def fill_page(item: Dict[str, Any], row: Dict[str, Any]) -> None:
        page = str(row.get("page") or row.get("url") or row.get("target_url") or "").strip()
        if page and not item["url"]:
            item["url"] = page
            item["page"] = page

    for row in queries or []:
        if not isinstance(row, dict):
            continue
        item = slot(_keyword_text(row))
        if item is None:
            continue
        fill_page(item, row)
        for field in ("impressions", "clicks", "ctr", "position"):
            number = _optional_number(row.get(field))
            if number is not None and item[field] is None:
                item[field] = number
        add_source(item, row.get("source") or "google_search_console")

    for row in keyword_metrics or []:
        if not isinstance(row, dict):
            continue
        item = slot(_keyword_text(row))
        if item is None:
            continue
        fill_page(item, row)
        volume = _optional_number(row.get("search_volume"))
        if volume is not None and item["search_volume"] is None:
            item["search_volume"] = volume
        difficulty = _optional_number(row.get("keyword_difficulty"))
        if difficulty is None:
            difficulty = _optional_number(row.get("difficulty"))
        if difficulty is not None and item["difficulty"] is None:
            item["difficulty"] = difficulty
            item["keyword_difficulty"] = difficulty
        cpc = _optional_number(row.get("cpc_usd"))
        if cpc is None:
            cpc = _optional_number(row.get("cpc"))
        if cpc is not None and item["cpc"] is None:
            item["cpc"] = cpc
            item["cpc_usd"] = cpc
        position = _optional_number(row.get("position"))
        if position is not None and item["position"] is None:
            item["position"] = position
        add_source(item, row.get("source") or row.get("provider") or "dataforseo")

    for row in serp_rows or []:
        if not isinstance(row, dict):
            continue
        item = slot(_keyword_text(row))
        if item is None:
            continue
        fill_page(item, row)
        position = _optional_number(row.get("position") if row.get("position") is not None else row.get("current_position"))
        if position is not None:
            item["position"] = position
        add_source(item, row.get("source") or "serp_tracker")

    rows: List[Dict[str, Any]] = []
    for key in order[:40]:
        item = merged[key]
        names = item.pop("sources")
        item["provider"] = names[0] if names else None
        item["source"] = " + ".join(names) if names else None
        rows.append(item)
    return rows


def build_search_demand(
    search_console: Optional[Dict[str, Any]] = None,
    serp_rows: Optional[List[Dict[str, Any]]] = None,
    dataforseo_keywords: Optional[List[Dict[str, Any]]] = None,
    crawl_topics: Optional[Dict[str, Any]] = None,
    connected_without_rows: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Assemble the blackboard payload from already-mapped provider rows and on-page topic clusters."""
    channel = search_console or {}
    queries: List[Dict[str, Any]] = []
    if channel.get("state") == "MEASURED":
        for row in channel.get("queries") or []:
            query = (row.get("query") or "").strip()
            if not query:
                continue
            queries.append({
                "query": query,
                "page": row.get("page") or "",
                "clicks": row.get("clicks"),
                "impressions": row.get("impressions"),
                "ctr": row.get("ctr"),
                "position": row.get("position"),
                "source": "google_search_console",
            })

    measured_serp = []
    for row in serp_rows or []:
        if row.get("position") is None and row.get("current_position") is None:
            continue
        measured_serp.append({
            "keyword": row.get("keyword") or row.get("query") or "",
            "position": row.get("position") if row.get("position") is not None else row.get("current_position"),
            "page": row.get("target_url") or row.get("page") or "",
            "source": row.get("source") or "serp_tracker",
        })
    measured_serp = [row for row in measured_serp if row["keyword"]]

    measured_keywords = list(dataforseo_keywords or [])

    sources = []
    if queries:
        sources.append("google_search_console")
    if measured_serp:
        sources.append("serp_tracker")
    if measured_keywords:
        sources.append("dataforseo")
    for name in connected_without_rows or []:
        label = str(name or "").strip()
        if label and label not in sources:
            sources.append(label)
    if str(channel.get("state") or "") == "NO_DATA" and "google_search_console" not in sources:
        sources.append("google_search_console")

    if str(channel.get("state") or "") == "PROPERTY_MISMATCH" and not (measured_serp or measured_keywords):
        topics_payload = crawl_topics or {"seed_keywords": [], "on_page_topic_clusters": []}
        return {
            "status": "PROPERTY_MISMATCH",
            "sources": [],
            "queries": [],
            "serp_rows": [],
            "keyword_metrics": [],
            "keywords": [],
            "seed_keywords": topics_payload.get("seed_keywords", []),
            "on_page_topic_clusters": topics_payload.get("on_page_topic_clusters", []),
            "note": str(channel.get("notice") or (
                "Google Search Console is connected, but this Google account has no property for the audited domain. "
                "No query rows were copied from another site."
            )),
        }

    has_rows = bool(queries or measured_serp or measured_keywords)
    if has_rows:
        status = "MEASURED"
        note = (
            "Query and rank rows from "
            + " and ".join(sources)
            + " are attached. Query-level advice may cite only these rows. "
            "Search volume, keyword difficulty, and CPC stay unmeasured when that source did not return them."
        )
    elif sources:
        status = "NO_DATA"
        note = (
            "A search provider is connected and returned no query rows for this audit. "
            "Search volume, keyword difficulty, CPC, and rank were not estimated."
        )
    else:
        status = "NOT_CONNECTED"
        note = (
            "Search Console and DataForSEO keyword volume providers are NOT_CONNECTED for this audit; "
            "query-level search volume advice is skipped. "
            "On-page topic clusters are extracted from crawled headings/titles; external search volume is unmeasured."
        )

    topics_payload = crawl_topics or {"seed_keywords": [], "on_page_topic_clusters": []}
    keywords = merge_measured_keywords(queries, measured_serp, measured_keywords)
    return {
        "status": status,
        "sources": sources,
        "queries": queries,
        "serp_rows": measured_serp,
        "keyword_metrics": measured_keywords,
        "keywords": keywords,
        "seed_keywords": topics_payload.get("seed_keywords", []),
        "on_page_topic_clusters": topics_payload.get("on_page_topic_clusters", []),
        "note": note,
    }


def load_search_demand(
    domain: str,
    pages: Optional[List[Any]] = None,
    business_profile: Optional[Any] = None,
    org_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Read connected providers and extract on-page topic clusters."""
    crawl_topics = extract_crawl_topic_seeds(pages=pages, business_profile=business_profile)
    channel: Dict[str, Any] = {"state": "NOT_CONNECTED"}
    try:
        from app.integrations.google_report import load_search_console, map_search_console
        channel = map_search_console(load_search_console(domain, org_id=org_id))
    except Exception as exc:
        logger.info("Search Console demand was not loaded: %s", exc)
        channel = {"state": "NOT_CONNECTED"}

    serp_rows: List[Dict[str, Any]] = []
    dataforseo_rows: List[Dict[str, Any]] = []
    connected_without_rows: List[str] = []
    host = _domain(domain)
    if host:
        # Two organisations can track the same domain, so without an organisation there is nothing to read.
        if org_id:
            try:
                from app.connectors.authority.store import ExternalStore
                serp_rows = ExternalStore().list_measured_keywords_for_domain(host, org_id=org_id)
            except Exception as exc:
                logger.info("SERP demand was not loaded: %s", exc)
                serp_rows = []

        try:
            from app.connectors.dataforseo.dataforseo_provider import KeywordAndBacklinkProvider
            dfs_provider = KeywordAndBacklinkProvider(org_id=org_id)
            if dfs_provider.is_connected:
                seeds = crawl_topics.get("seed_keywords") or None
                dfs_res = dfs_provider.fetch_keywords(host, seed_keywords=seeds)
                if dfs_res and dfs_res.keywords:
                    dataforseo_rows = [
                        k.model_dump() if hasattr(k, "model_dump") else dict(k)
                        for k in dfs_res.keywords
                    ]
                if not dataforseo_rows:
                    connected_without_rows.append("dataforseo")
        except Exception as exc:
            logger.info("DataForSEO keyword fetch skipped: %s", exc)
            dataforseo_rows = []

    return build_search_demand(
        search_console=channel,
        serp_rows=serp_rows,
        dataforseo_keywords=dataforseo_rows,
        crawl_topics=crawl_topics,
        connected_without_rows=connected_without_rows,
    )


def attach_search_demand(blackboard: Any, domain: str, org_id: Optional[str] = None) -> Dict[str, Any]:
    """Put provider rows and on-page topic clusters on the blackboard before the specialist waves."""
    pages = getattr(blackboard, "pages", None)
    business_profile = getattr(blackboard, "business_profile", None)
    demand = load_search_demand(domain, pages=pages, business_profile=business_profile, org_id=org_id)
    state = getattr(blackboard, "blackboard_state", None)
    if isinstance(state, dict):
        state["search_demand"] = demand
    return demand


def _report_value(report: Any, key: str) -> Any:
    if isinstance(report, dict):
        return report.get(key)
    return getattr(report, key, None)


def demand_from_report(report: Any) -> Dict[str, Any]:
    """Read sealed search demand, or rebuild it from rows already stored on the report.

    This does not call Search Console or DataForSEO. A finished audit keeps the
    measurements it already saved.
    """
    sealed = _report_value(report, "search_demand")
    sealed = sealed if isinstance(sealed, dict) else {}
    if "keywords" in sealed and sealed.get("status") in {"MEASURED", "NO_DATA", "NOT_CONNECTED", "LOCKED_BY_TIER"}:
        return sealed

    performance = _report_value(report, "google_performance")
    performance = performance if isinstance(performance, dict) else {}
    channel = performance.get("search_console") if isinstance(performance.get("search_console"), dict) else {}
    if str(channel.get("state") or "") != "MEASURED" and sealed.get("queries"):
        channel = {"state": "MEASURED", "queries": list(sealed.get("queries") or [])}
    return build_search_demand(
        search_console=channel,
        serp_rows=list(sealed.get("serp_rows") or []),
        dataforseo_keywords=list(sealed.get("keyword_metrics") or []),
        crawl_topics={
            "seed_keywords": list(sealed.get("seed_keywords") or []),
            "on_page_topic_clusters": list(sealed.get("on_page_topic_clusters") or []),
        },
    )


def seal_search_demand(
    blackboard: Any,
    google_performance: Optional[Dict[str, Any]] = None,
    *,
    tier_locked: bool = False,
) -> Dict[str, Any]:
    """Fold the late Search Console channel into the blackboard demand and return the report field."""
    if tier_locked:
        demand = {
            "status": "LOCKED_BY_TIER",
            "sources": [],
            "queries": [],
            "serp_rows": [],
            "keyword_metrics": [],
            "keywords": [],
            "seed_keywords": [],
            "on_page_topic_clusters": [],
            "note": (
                "GA4/GSC connector enrichment is locked by this audit tier. "
                "No search volume, difficulty, CPC, or rank was estimated."
            ),
        }
    else:
        prior: Dict[str, Any] = {}
        state = getattr(blackboard, "blackboard_state", None) if blackboard is not None else None
        if isinstance(state, dict) and isinstance(state.get("search_demand"), dict):
            prior = state["search_demand"]
        performance = google_performance if isinstance(google_performance, dict) else {}
        channel = performance.get("search_console") if isinstance(performance.get("search_console"), dict) else {}
        if str(channel.get("state") or "") != "MEASURED" and prior.get("queries"):
            channel = {"state": "MEASURED", "queries": list(prior.get("queries") or [])}
        demand = build_search_demand(
            search_console=channel,
            serp_rows=list(prior.get("serp_rows") or []),
            dataforseo_keywords=list(prior.get("keyword_metrics") or []),
            crawl_topics={
                "seed_keywords": list(prior.get("seed_keywords") or []),
                "on_page_topic_clusters": list(prior.get("on_page_topic_clusters") or []),
            },
        )
    state = getattr(blackboard, "blackboard_state", None) if blackboard is not None else None
    if isinstance(state, dict):
        state["search_demand"] = demand
    return demand


DEMAND_TABLE_COLUMNS = [
    "Keyword",
    "Search Volume",
    "Difficulty",
    "CPC",
    "Position",
    "Impressions",
    "Clicks",
    "Source",
]


def _fmt_count(value: Any) -> str:
    number = _optional_number(value)
    if number is None:
        return "Unmeasured"
    if isinstance(number, float) and not float(number).is_integer():
        return f"{float(number):,.1f}"
    return f"{int(number):,}"


def _fmt_money(value: Any) -> str:
    number = _optional_number(value)
    if number is None:
        return "Unmeasured"
    return f"${float(number):,.2f}"


def _fmt_position(value: Any) -> str:
    number = _optional_number(value)
    if number is None:
        return "Unmeasured"
    return f"{float(number):.1f}"


def _fmt_difficulty(value: Any) -> str:
    number = _optional_number(value)
    if number is None:
        return "Unmeasured"
    return f"{int(round(float(number)))}/100"


def keyword_demand_table(report: Any) -> Optional[Dict[str, Any]]:
    """PDF table for a connected provider. None when nothing was connected."""
    demand = demand_from_report(report)
    status = str(demand.get("status") or "")
    if status not in {"MEASURED", "NO_DATA"}:
        return None
    sources = ", ".join(str(name) for name in (demand.get("sources") or []) if name) or "connected provider"
    keywords = [row for row in (demand.get("keywords") or []) if isinstance(row, dict) and _keyword_text(row)]
    if not keywords:
        return {
            "title": "Measured Search Demand",
            "note": (
                f"{sources} is connected and returned no query rows. "
                "Search volume, keyword difficulty, CPC, and rank were not estimated."
            ),
            "columns": list(DEMAND_TABLE_COLUMNS),
            "rows": [[
                "No query rows",
                "Unmeasured",
                "Unmeasured",
                "Unmeasured",
                "Unmeasured",
                "Unmeasured",
                "Unmeasured",
                sources,
            ]],
        }
    rows = []
    for row in keywords:
        difficulty = row.get("difficulty") if row.get("difficulty") is not None else row.get("keyword_difficulty")
        cpc = row.get("cpc") if row.get("cpc") is not None else row.get("cpc_usd")
        rows.append([
            _keyword_text(row),
            _fmt_count(row.get("search_volume")),
            _fmt_difficulty(difficulty),
            _fmt_money(cpc),
            _fmt_position(row.get("position")),
            _fmt_count(row.get("impressions")),
            _fmt_count(row.get("clicks")),
            str(row.get("source") or row.get("provider") or sources),
        ])
    return {
        "title": "Measured Search Demand",
        "note": (
            f"Rows from {sources}. Search volume, difficulty, and CPC stay Unmeasured when that provider did not return them. "
            "Impressions and clicks are Search Console measurements when that row includes them."
        ),
        "columns": list(DEMAND_TABLE_COLUMNS),
        "rows": rows,
    }
