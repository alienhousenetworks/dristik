"""AI PR & authority prospect discovery.

A prospect is a third-party site worth earning a mention or link from, because AI answers and
competitors already rely on it. Evidence comes only from data Dristik has observed or fetched:

* ``ai_overview`` / ``ai_mode`` — domains cited in Google's AI answers for your tracked keywords;
* ``ai_answers``  — domains AI engines cited in your audit's live answers (where you were not);
* ``backlink_gap`` — domains linking to competitors but not to you (third-party link index; optional,
  because it spends provider credits unless cached).

Score (documented, deterministic): 3 × AI answers citing the domain + 2 × competitors it links to
+ 1 if it is cited by more than one source type. Your domains and tracked competitors are excluded;
nothing about a site's contacts is guessed.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

EXCLUDE = {"google.com", "youtube.com", "bing.com", "wikipedia.org", "facebook.com", "instagram.com", "x.com", "twitter.com",
           "linkedin.com", "reddit.com"}
SCORE_METHOD = ("score = 3 × AI answers citing the domain + 2 × competitors it links to + 1 when more than one source "
                "type points to it. Search engines and large social platforms are listed separately as channels.")


def _norm(h: str) -> str:
    return (h or "").lower().strip().removeprefix("www.")


def discover(org_id: str, project: Dict[str, Any], *, include_backlink_gap: bool = False) -> Dict[str, Any]:
    from app.authority_growth.campaign_engine import authority_campaign_engine
    from app.research import ai_search
    from app.workspace import competitive

    own = {_norm(d["hostname"]) for d in project.get("domains") or []} | {_norm(project["primary_domain"])}
    rivals = {_norm(c["hostname"]) for c in project.get("competitors") or []}

    def excluded(d: str) -> bool:
        return any(d == x or d.endswith("." + x) for x in own | rivals)

    prospects: Dict[str, Dict[str, Any]] = {}
    sources: Dict[str, Dict[str, Any]] = {}

    def add(domain: str, source: str, weight_ai: int = 0, weight_links: int = 0, detail: str = "", url: Optional[str] = None):
        d = _norm(domain)
        if not d or excluded(d):
            return
        p = prospects.setdefault(d, {"domain": d, "ai_citations": 0, "competitor_links": 0, "evidence": [], "sources": set(),
                                     "channel": any(d == x or d.endswith("." + x) for x in EXCLUDE)})
        p["ai_citations"] += weight_ai
        p["competitor_links"] += weight_links
        p["sources"].add(source)
        if len(p["evidence"]) < 8:
            p["evidence"].append({"source": source, "detail": detail, "url": url})

    # 1. Google AI Overviews and AI Mode (latest check per tracked keyword)
    try:
        ais = ai_search.report(org_id, project)
    except Exception as exc:  # report must not fail discovery
        ais = {"status": "FAILED", "reason": type(exc).__name__}
    for key, label in (("ai_overviews", "ai_overview"), ("ai_mode", "ai_mode")):
        block = ais.get(key) or {}
        rows = [r for r in block.get("rows") or [] if r.get("present") and not r.get("cited")]
        for r in rows:
            for s in r.get("sources") or []:
                add(s["domain"], label, weight_ai=1, detail=f"Cited for “{r['keyword']}” where you are not", url=s.get("url"))
        sources[label] = {"status": ais.get("status"), "answers_without_you": len(rows)}

    # 2. AI engine answers stored by the latest audit
    try:
        share = competitive.choice_share(org_id, project)
    except Exception as exc:
        share = {"status": "FAILED", "reason": type(exc).__name__}
    for item in share.get("cited_elsewhere") or []:
        add(item["hostname"], "ai_answers", weight_ai=int(item.get("answers") or 1),
            detail=f"Cited in {item.get('answers')} live AI answers ({item.get('kind')})")
    sources["ai_answers"] = {"status": share.get("status"), "reason": share.get("reason"), "answers": share.get("answers")}

    # 2b. AI visibility monitoring: third-party sources cited where the brand is absent (last 30 days)
    classes: Dict[str, Dict[str, Any]] = {}
    try:
        from datetime import datetime, timedelta, timezone

        from app.ai_visibility import source_metrics
        from app.ai_visibility import store as aiv_store
        from app.source_intel import store as source_store

        since = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
        rows = aiv_store.query_citations(org_id, project["project_id"], since=since)
        classes = source_store.classes(org_id, project["project_id"])
        found = source_metrics.editorial_opportunities(rows, classes, limit=200)
        for item in found:
            add(item["domain"], "ai_visibility", weight_ai=item["answers_without_brand"],
                detail=f"Cited in {item['answers_without_brand']} monitored AI answers without you "
                       f"({', '.join(item['engines'])})", url=(item.get("top_urls") or [None])[0])
        sources["ai_visibility"] = {"status": "OBSERVED" if rows else "NOT_MEASURED",
                                    "answers_without_you": sum(i["answers_without_brand"] for i in found)}
    except Exception as exc:  # monitoring data is optional for discovery
        sources["ai_visibility"] = {"status": "FAILED", "reason": type(exc).__name__}

    # 3. Backlink gap (optional; spends provider credits unless cached)
    if include_backlink_gap and rivals:
        from app.research import backlinks

        try:
            gap = backlinks.gap(org_id, project["primary_domain"], sorted(rivals)[:4])
        except ValueError as exc:
            gap = {"status": "FAILED", "reason": str(exc)}
        for p in (gap.get("prospects") or [])[:300]:
            add(p["domain"], "backlink_gap", weight_links=p["competitor_count"],
                detail=f"Links to {', '.join(p['links_to'])} but not to you (domain rank {p.get('domain_rank')})")
            if p["domain"] in prospects:
                prospects[p["domain"]]["domain_rank"] = p.get("domain_rank")
                prospects[p["domain"]]["spam_score"] = p.get("spam_score")
        sources["backlink_gap"] = {"status": gap.get("status"), "reason": gap.get("reason")}
    else:
        sources["backlink_gap"] = {"status": "NOT_REQUESTED",
                                   "reason": "Include the backlink gap to add sites linking to competitors (uses credits)."}

    # Mark domains already on the campaign board
    on_board = set()
    try:
        latest = _latest_analysis(org_id, project)
        if latest:
            on_board = {t["target_domain"].lower() for t in authority_campaign_engine.list_targets(analysis_id=latest, org_id=org_id)}
    except Exception:
        latest = None
    from app.source_intel.domains import known_category

    out = []
    for p in prospects.values():
        score = 3 * p["ai_citations"] + 2 * p["competitor_links"] + (1 if len(p["sources"]) > 1 else 0)
        cls = classes.get(p["domain"])
        known = known_category(p["domain"])
        category = (cls or {}).get("category") or (known[0] if known else "UNKNOWN")
        out.append({**p, "sources": sorted(p["sources"]), "score": score, "on_campaign_board": p["domain"] in on_board,
                    "source_category": category})
    out.sort(key=lambda p: (p["channel"], -p["score"], p["domain"]))
    any_data = any(v.get("status") in ("OBSERVED", "DERIVED", "ESTIMATED", "MEASURED") for v in sources.values())
    return {
        "status": "DERIVED" if out else ("NOT_MEASURED" if not any_data else "DERIVED"),
        "reason": None if out else "No third-party domains found yet. Track keywords and run Position Tracking, run "
                                   "an audit with AI visibility, or include the backlink gap.",
        "prospects": out[:300], "sources": sources, "campaign_analysis_id": latest,
        "score_method": SCORE_METHOD, "pitch_material": _pitch_material(org_id, project),
    }


def _pitch_material(org_id: str, project: Dict[str, Any]) -> Dict[str, Any]:
    """Approved brand knowledge for outreach: positioning, differentiators and approved proof points only."""
    from app.brand_vault import knowledge

    k = knowledge.knowledge(org_id, project["project_id"], consumer="pr_outreach", actor="pr_prospects",
                            categories=["award", "customer_statistics", "performance", "certification", "partnership"],
                            reference_limit=0, claim_limit=20)
    p = k["profile"] or {}
    return {"profile_status": k["profile_status"], "profile_version": k["profile_version"],
            "positioning": p.get("brand_positioning"), "differentiators": p.get("differentiators") or [],
            "proof_points": [{"claim_id": c["claim_id"], "statement": c["statement"], "category": c["category"]}
                             for c in k["claims"]],
            "rules": "Pitch only approved proof points; anything else needs confirmation in the Brand Vault."}


def _latest_analysis(org_id: str, project: Dict[str, Any]) -> Optional[str]:
    from app.workspace.connections import audits_for_hosts

    hosts = [d["hostname"] for d in project.get("domains") or []] or [project["primary_domain"]]
    latest = next((a for a in audits_for_hosts(org_id, hosts, limit=5, project_id=project.get("project_id")) if str(a.get("status")).lower() == "completed"), None)
    return latest["analysis_id"] if latest else None


def add_to_campaign(org_id: str, project: Dict[str, Any], prospects: List[Dict[str, Any]], actor: str) -> Dict[str, Any]:
    from app.authority_growth.campaign_engine import authority_campaign_engine

    analysis_id = _latest_analysis(org_id, project)
    if not analysis_id:
        raise ValueError("Campaigns are attached to an audit. Run a site audit first.")
    existing = {t["target_domain"].lower() for t in authority_campaign_engine.list_targets(analysis_id=analysis_id, org_id=org_id)}
    created, skipped = [], []
    for p in prospects[:50]:
        d = _norm(p.get("domain", ""))
        if not d or d in existing:
            skipped.append(d)
            continue
        existing.add(d)
        ctype = "backlink_gap" if p.get("sources") == ["backlink_gap"] else "ai_citation_gap"
        created.append(authority_campaign_engine.create_target(
            analysis_id=analysis_id, org_id=org_id, campaign_type=ctype, target_domain=d,
            target_url=p.get("url") or f"https://{d}", target_query=(p.get("detail") or "")[:300] or None,
            authority_score=p.get("score"), created_by=actor))
    return {"analysis_id": analysis_id, "created": created, "skipped": skipped}
