"""Question index, competitor fanout comparison, topic map and content opportunities.

Visibility for a question is *measured* only when Dristik asked an engine that question (a tracked
prompt or a conversation turn with the same words). Fanout questions nobody asked have visibility
``NOT_MEASURED``: they are never assumed invisible.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.journeys import demand as demand_mod
from app.journeys import fanout
from app.journeys import intent as intent_mod
from app.journeys import store

PAGE_MATCH = 0.6
HIGH_DEMAND = {"MEASURED": 100, "ESTIMATED": 100}  # impressions per 28 days / monthly volume
NEW_DAYS = 14
OPP_TYPES = {
    "high_demand_no_visibility": "High-demand question where AI engines do not mention you",
    "high_demand_unmeasured": "High-demand question nobody is tracking in AI engines yet",
    "competitor_dominated": "Question where competitors are named and you are not",
    "missing_content_topic": "Topic with no page on your site",
    "no_owned_page": "Question without a relevant page on your site",
    "weak_topical_coverage": "Parent question whose sub-questions your site mostly does not cover",
    "new_supporting_question": "New sub-question recently seen in engine or search data",
    "changing_intent": "Search intent around this question is shifting",
    "content_refresh": "You have a page for this, but AI engines do not mention you",
}


def _since(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


# ------------------------------------------------------------------------------ inputs
def owned_pages(org_id: str, project: Dict[str, Any]) -> Dict[str, Any]:
    from app.research.strategy import _page_index
    from app.workspace.connections import audits_for_hosts

    hosts = [d["hostname"] for d in project.get("domains") or []] or [project["primary_domain"]]
    try:
        latest = next((a for a in audits_for_hosts(org_id, hosts, limit=5, project_id=project.get("project_id")) if str(a.get("status")).lower() == "completed"), None)
        if not latest:
            return {"status": "NOT_MEASURED", "reason": "Run an audit of your site to match questions to your pages.", "pages": []}
        from app.workspace.geo_pages import _crawl_pages

        return {"status": "MEASURED", "analysis_id": latest["analysis_id"], "pages": _page_index(_crawl_pages(latest["analysis_id"]))}
    except Exception:  # noqa: BLE001
        return {"status": "NOT_MEASURED", "reason": "Crawled pages could not be read.", "pages": []}


def page_for(question: str, pages: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    subject = intent_mod.topic_tokens(question)
    if not subject or not pages:
        return None
    best, score = None, 0.0
    for p in pages:
        s = len(subject & p["tokens"]) / len(subject)
        if s > score:
            best, score = p, s
    return {"url": best["url"], "title": best["title"], "match": round(score, 2)} if best and score >= PAGE_MATCH else None


def visibility(org_id: str, project: Dict[str, Any], days: int = 90) -> Dict[str, Dict[str, Any]]:
    """Measured visibility by question key, from AI visibility observations and conversation turns."""
    from app.ai_visibility import store as aiv

    pid = project["project_id"]
    acc: Dict[str, Dict[str, Any]] = defaultdict(lambda: {"n": 0, "brand": 0, "competitors": Counter(), "names": {}})
    for o in aiv.query_observations(org_id, pid, since=_since(days), statuses=["SUCCESS"]):
        a = acc[intent_mod.key(o["prompt_text"])]
        a["n"] += 1
        a["brand"] += bool(o["brand_mentioned"])
        for c in o["competitors"]:
            if c.get("mentioned"):
                a["competitors"][c["hostname"]] += 1
                a["names"][c["hostname"]] = c.get("name") or c["hostname"]
    for r in store.results(org_id, pid, since=_since(days)):
        if r["status"] != "SUCCESS":
            continue
        a = acc[intent_mod.key(r["prompt_text"])]
        a["n"] += 1
        a["brand"] += bool(r["brand_mentioned"])
        for c in r["competitors"]:
            if c.get("mentioned"):
                a["competitors"][c["hostname"]] += 1
                a["names"][c["hostname"]] = c.get("name") or c["hostname"]
    return {k: {"status": "MEASURED", "answers": v["n"], "brand_mentions": v["brand"],
                "brand_rate": round(v["brand"] / v["n"] * 100, 1),
                "competitors": [{"hostname": h, "name": v["names"][h], "mentions": n, "rate": round(n / v["n"] * 100, 1)}
                                for h, n in v["competitors"].most_common()]}
            for k, v in acc.items() if v["n"]}


NOT_MEASURED_VIS = {"status": "NOT_MEASURED", "answers": 0, "brand_mentions": 0, "brand_rate": None, "competitors": []}


def question_index(org_id: str, project: Dict[str, Any], *, days: int = 90, country: Optional[str] = None,
                   parent_key: Optional[str] = None) -> Dict[str, Any]:
    fanout.harvest(org_id, project["project_id"])
    names = fanout._names(project)
    parents = fanout.parents(org_id, project)
    if parent_key:
        parents = [p for p in parents if p["parent_key"] == parent_key]
    rows: Dict[str, Dict[str, Any]] = {}
    for p in parents:
        rows.setdefault(p["parent_key"], {"query_text": p["parent_text"], "origin": p["origin"], "prompt_id": p.get("prompt_id"),
                                          "source_classes": [], "parents": [], "first_seen": None, "is_parent": True})
        for ch in fanout.children(org_id, project, p["parent_key"]):
            r = rows.setdefault(ch["query_key"], {"query_text": ch["query_text"], "origin": "fanout", "prompt_id": None,
                                                  "source_classes": [], "parents": [], "first_seen": ch["first_seen"],
                                                  "is_parent": False})
            r["source_classes"] = sorted(set(r["source_classes"]) | set(ch["source_classes"]), key=list(fanout.CLASSES).index)
            r["parents"].append(p["parent_key"])
            if ch["first_seen"] and (not r["first_seen"] or ch["first_seen"] < r["first_seen"]):
                r["first_seen"] = ch["first_seen"]
    market = demand_mod.market_for(project, country)
    assessed = demand_mod.assess(org_id, project, [{"query_text": r["query_text"], "origin": r["origin"],
                                                    "source_classes": r["source_classes"]} for r in rows.values()], market)
    dem = {a["query_key"]: a for a in assessed}
    vis = visibility(org_id, project, days)
    pages = owned_pages(org_id, project)
    out = []
    for k, r in rows.items():
        cls = intent_mod.classify(r["query_text"], brand_names=names["brand"], competitor_names=names["competitors"])
        d = dem[k]
        out.append({**r, "query_key": k, "intent": cls["intent"], "facets": cls["facets"],
                    "subject": sorted(intent_mod.topic_tokens(r["query_text"])),
                    "demand": {kk: d[kk] for kk in ("demand_class", "demand_value", "demand_metric", "signals", "note")},
                    "visibility": vis.get(k, NOT_MEASURED_VIS),
                    "owned_page": page_for(r["query_text"], pages["pages"]) if pages["status"] == "MEASURED" else None})
    return {"questions": out, "market": market, "pages": {k: v for k, v in pages.items() if k != "pages"},
            "page_count": len(pages["pages"]), "parents": parents}


# ------------------------------------------------------------------------------ competitor fanout comparison
def competitor_comparison(index: Dict[str, Any], parent_key: str, competitors: List[Dict[str, Any]]) -> Dict[str, Any]:
    qs = [q for q in index["questions"] if parent_key in q["parents"] or q["query_key"] == parent_key]
    measured = [q for q in qs if q["visibility"]["status"] == "MEASURED"]
    hosts = [c["hostname"] for c in competitors]
    rows = []
    for q in qs:
        v = q["visibility"]
        comp = {c["hostname"]: c["rate"] for c in v["competitors"]}
        leader = max(comp.items(), key=lambda x: x[1], default=(None, 0))
        rows.append({"query_text": q["query_text"], "query_key": q["query_key"], "is_parent": q["query_key"] == parent_key,
                     "source_classes": q["source_classes"], "visibility_status": v["status"], "answers": v["answers"],
                     "brand_rate": v["brand_rate"], "competitor_rates": {h: comp.get(h, 0.0 if v["status"] == "MEASURED" else None)
                                                                         for h in hosts},
                     "dominated_by": leader[0] if v["status"] == "MEASURED" and leader[1] >= 50 and (v["brand_rate"] or 0) < 20 else None})
    totals = []
    for c in competitors:
        h = c["hostname"]
        present = [r for r in rows if r["visibility_status"] == "MEASURED" and (r["competitor_rates"].get(h) or 0) > 0]
        totals.append({"hostname": h, "name": c.get("name") or h, "questions_present": len(present),
                       "questions_dominated": sum(1 for r in rows if r["dominated_by"] == h)})
    return {"rows": rows, "competitors": totals,
            "brand": {"questions_present": sum(1 for r in rows if (r["brand_rate"] or 0) > 0)},
            "measured": len(measured), "unmeasured": len(qs) - len(measured)}


# ------------------------------------------------------------------------------ opportunities
def _key(t: str, *parts: str) -> str:
    return (t + ":" + ":".join(parts))[:300]


def _high(q: Dict[str, Any]) -> bool:
    d = q["demand"]
    return d["demand_class"] in HIGH_DEMAND and (d["demand_value"] or 0) >= HIGH_DEMAND[d["demand_class"]]


def opportunities(org_id: str, project: Dict[str, Any], index: Dict[str, Any]) -> Dict[str, Any]:
    qs = index["questions"]
    pages_measured = index["pages"].get("status") == "MEASURED"
    by_key = {q["query_key"]: q for q in qs}
    out: List[Dict[str, Any]] = []

    def add(t: str, key: str, q: Optional[Dict[str, Any]], detail: str, action: str, score: float, **extra: Any) -> None:
        out.append({"key": key, "type": t, "label": OPP_TYPES[t], "question": q["query_text"] if q else None,
                    "query_key": q["query_key"] if q else None, "detail": detail, "action": action, "score": round(score, 1),
                    "demand": q["demand"] if q else None, "visibility": q["visibility"] if q else None,
                    "owned_page": q.get("owned_page") if q else None, **extra})

    def dscore(q: Dict[str, Any]) -> float:
        d = q["demand"]
        v = d["demand_value"] or 0
        return {"MEASURED": 3, "ESTIMATED": 2, "CUSTOMER_SUPPLIED": 1.5}.get(d["demand_class"], 1) * (1 + min(v, 10000) / 1000)

    for q in qs:
        v = q["visibility"]
        measured = v["status"] == "MEASURED"
        if _high(q) and measured and v["brand_rate"] == 0:
            add("high_demand_no_visibility", _key("hdnv", q["query_key"]), q,
                f"{q['demand']['demand_value']} ({q['demand']['demand_class'].lower()}); you were mentioned in 0 of {v['answers']} AI answers.",
                "Create or improve the page that answers this question, then track it.", 50 + dscore(q))
        elif _high(q) and not measured:
            add("high_demand_unmeasured", _key("hdu", q["query_key"]), q,
                f"{q['demand']['demand_value']} ({q['demand']['demand_class'].lower()}); no engine has been asked this yet.",
                "Track it as a prompt to measure AI visibility.", 30 + dscore(q))
        if measured:
            top = v["competitors"][0] if v["competitors"] else None
            if top and top["rate"] >= 50 and (v["brand_rate"] or 0) < 20:
                add("competitor_dominated", _key("comp", q["query_key"]), q,
                    f"{top['name']} named in {top['rate']}% of {v['answers']} answers; you in {v['brand_rate']}%.",
                    "Publish a page that answers this sub-question with your own evidence.", 40 + top["rate"] / 10,
                    competitor=top)
        if pages_measured and not q["owned_page"] and (q["demand"]["demand_class"] != "NOT_MEASURED" or "OBSERVED" in q["source_classes"]
                                                         or "PROVIDER_REPORTED" in q["source_classes"]):
            add("no_owned_page", _key("nopage", q["query_key"]), q, "No page on your site covers the question's subject words.",
                "Add a section or page that answers it.", 20 + dscore(q))
        if q["owned_page"] and measured and (v["brand_rate"] or 0) < 20 and v["answers"] >= 2:
            add("content_refresh", _key("refresh", q["query_key"]), q,
                f"{q['owned_page']['url']} matches, but you were mentioned in {v['brand_rate']}% of {v['answers']} answers.",
                "Refresh the page: answer the question directly, add evidence and structured data.", 25 + dscore(q))
        if (not q["is_parent"] and q["first_seen"] and q["first_seen"] >= _since(NEW_DAYS)
                and set(q["source_classes"]) & {"OBSERVED", "PROVIDER_REPORTED"}):
            add("new_supporting_question", _key("new", q["query_key"]), q,
                f"First seen {q['first_seen'][:10]} in {', '.join(c.lower().replace('_', ' ') for c in q['source_classes'] if c != 'MODEL_INFERRED')} data.",
                "Check whether your content answers it.", 15 + dscore(q))

    # Per parent: coverage, changing intent. Per topic: missing content.
    kids: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for q in qs:
        for p in q["parents"]:
            kids[p].append(q)
    for pk, ch in kids.items():
        parent = by_key.get(pk)
        if pages_measured and len(ch) >= 3:
            covered = sum(1 for c in ch if c["owned_page"])
            if covered / len(ch) < 0.5:
                add("weak_topical_coverage", _key("weak", pk), parent,
                    f"Your site covers {covered} of {len(ch)} sub-questions.",
                    "Build out the topic: one page per uncovered sub-question, linked from a hub page.", 30 + len(ch) - covered,
                    uncovered=[c["query_text"] for c in ch if not c["owned_page"]][:15])
        real = [c for c in ch if set(c["source_classes"]) & {"OBSERVED", "PROVIDER_REPORTED"} and c["first_seen"]]
        cut = _since(30)
        new, old = [c for c in real if c["first_seen"] >= cut], [c for c in real if c["first_seen"] < cut]
        if len(new) >= 3 and len(old) >= 3:
            ni, oi = Counter(c["intent"] for c in new).most_common(1)[0][0], Counter(c["intent"] for c in old).most_common(1)[0][0]
            if ni != oi:
                add("changing_intent", _key("intent", pk), parent,
                    f"Sub-questions first seen in the last 30 days are mostly {intent_mod.INTENTS[ni].lower()}; earlier ones were "
                    f"mostly {intent_mod.INTENTS[oi].lower()}.", "Review whether your page still matches what people ask now.", 20,
                    intent_shift={"from": oi, "to": ni})
    for t in topic_map(index)["topics"]:
        if pages_measured and t["questions"] >= 3 and t["owned_coverage"] == 0:
            add("missing_content_topic", _key("topic", t["topic"]), None, f"{t['questions']} questions about “{t['topic']}”; no page on your site covers them.",
                "Plan a hub page for this topic.", 35 + t["questions"], topic=t["topic"], examples=t["examples"])
    statuses = store.opp_statuses(org_id, project["project_id"])
    for o in out:
        st = statuses.get(o["key"])
        o["status"] = st["status"] if st else "open"
        o["content_item_id"] = (st or {}).get("content_item_id")
    out.sort(key=lambda o: (o["status"] != "open", -o["score"]))
    return {"opportunities": out, "by_type": dict(Counter(o["type"] for o in out if o["status"] == "open")),
            "pages": index["pages"], "types": OPP_TYPES}


# ------------------------------------------------------------------------------ topic map
def topic_map(index: Dict[str, Any]) -> Dict[str, Any]:
    groups: List[Dict[str, Any]] = []
    for q in index["questions"]:
        subj = set(q["subject"])
        if not subj:
            continue
        home = next((g for g in groups if len(g["terms"] & subj) / max(1, min(len(g["terms"]), len(subj))) >= 0.5), None)
        if home is None:
            home = {"terms": set(subj), "qs": []}
            groups.append(home)
        home["qs"].append(q)
    out = []
    for g in groups:
        qs = g["qs"]
        label = intent_mod.topic_of([q["query_text"] for q in qs])["topic"] or " ".join(sorted(g["terms"])[:2])
        measured = [q for q in qs if q["visibility"]["status"] == "MEASURED"]
        answers = sum(q["visibility"]["answers"] for q in measured)
        demand_by_class: Dict[str, Any] = {}
        for c in ("MEASURED", "ESTIMATED"):
            vals = [q["demand"]["demand_value"] for q in qs if q["demand"]["demand_class"] == c and q["demand"]["demand_value"] is not None]
            if vals:
                demand_by_class[c] = {"questions": len(vals), "total": sum(vals)}
        owned = sum(1 for q in qs if q["owned_page"])
        out.append({"topic": label, "questions": len(qs), "demand": demand_by_class,
                    "demand_classes": dict(Counter(q["demand"]["demand_class"] for q in qs)),
                    "source_classes": dict(Counter(c for q in qs for c in q["source_classes"])),
                    "visibility": {"measured_questions": len(measured), "answers": answers,
                                   "brand_rate": round(sum(q["visibility"]["brand_mentions"] for q in measured) / answers * 100, 1) if answers else None},
                    "owned_coverage": round(owned / len(qs) * 100, 1),
                    "intents": dict(Counter(q["intent"] for q in qs)),
                    "examples": [q["query_text"] for q in sorted(qs, key=lambda q: -(q["demand"]["demand_value"] or 0))[:6]]})
    out.sort(key=lambda t: (-(t["demand"].get("ESTIMATED", {}).get("total", 0) + t["demand"].get("MEASURED", {}).get("total", 0)), -t["questions"]))
    return {"topics": out[:100], "pages": index["pages"],
            "note": "Demand totals are shown per class and never added across classes."}

