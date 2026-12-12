"""Project competitor intelligence from stored observations.

Choice Share re-reads the live AI answers an audit already collected
(``geo_benchmark_report.evaluations``) and counts, for the project's own domain and each
competitor, the answers that cited the domain and the answers that named the brand. Nothing is
queried again and nothing is estimated: a competitor added after the audit is measured against the
same stored answers, and an audit without live answers yields NOT_MEASURED.

Battlecards come from the same answers through ``CompetitorBattlecardGenerator``. Suggested
competitors are the domains the answers cited most often that the project does not track yet.
"""
from __future__ import annotations

import json
import logging
import re
from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from app.workspace.connections import audits_for_hosts
from app.workspace.measurement import MeasurementStatus

logger = logging.getLogger(__name__)

# Reference and community sites are cited constantly; they are sources, not competitors.
NON_COMPETITOR_HOSTS = {
    "wikipedia.org", "en.wikipedia.org", "reddit.com", "youtube.com", "quora.com", "medium.com", "linkedin.com",
    "facebook.com", "x.com", "twitter.com", "instagram.com", "github.com", "google.com", "forbes.com",
    "nytimes.com", "bbc.com", "investopedia.com", "amazon.com", "apple.com", "microsoft.com",
}
REVIEW_HOSTS = {"g2.com", "capterra.com", "trustpilot.com", "gartner.com", "trustradius.com", "getapp.com",
                "softwareadvice.com", "clutch.co", "yelp.com", "tripadvisor.com"}
MAX_AUDITS_SCANNED = 10


def _host(value: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    return (urlsplit(raw if "://" in raw else f"https://{raw}").hostname or "").lower().removeprefix("www.")


def _matches(host: str, domain: str) -> bool:
    return bool(host) and (host == domain or host.endswith("." + domain))


def _name_pattern(names: List[str]) -> Optional[re.Pattern]:
    clean = sorted({n.strip() for n in names if n and len(n.strip()) >= 3}, key=len, reverse=True)
    if not clean:
        return None
    return re.compile(r"(?<!\w)(" + "|".join(re.escape(n) for n in clean) + r")(?!\w)", re.I)


def _entity_names(hostname: str, name: str = "", aliases: Optional[List[str]] = None) -> List[str]:
    root = hostname.split(".")[0]
    names = [name, *(aliases or [])]
    if len(root) >= 4:
        names.append(root)
    return [n for n in names if n]


# ------------------------------------------------------------------------------ audit lookup
def _load_report(org_id: str, analysis_id: str) -> Optional[Dict[str, Any]]:
    from app.orchestration.orchestrator import orchestrator

    try:
        row = orchestrator.repository.get_run(analysis_id, org_id=org_id)
    except Exception:
        logger.warning("Audit load failed %s", analysis_id, exc_info=True)
        return None
    if not row or not row.get("raw_report_json"):
        return None
    try:
        return json.loads(row["raw_report_json"])
    except (TypeError, ValueError):
        return None


def benchmarks(org_id: str, project: Dict[str, Any], count: int = 1) -> Tuple[List[Tuple[Dict[str, Any], Dict[str, Any]]], List[Dict[str, Any]]]:
    """Up to ``count`` ``(audit_row, geo_benchmark_report)`` pairs with live answers, newest first,
    plus the completed audit rows that were scanned."""
    hosts = [d["hostname"] for d in project.get("domains") or []] or [project["primary_domain"]]
    rows = [r for r in audits_for_hosts(org_id, hosts, limit=MAX_AUDITS_SCANNED, project_id=project.get("project_id"))
            if str(r.get("status") or "").lower() == "completed"]
    found: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
    for row in rows:
        report = _load_report(org_id, row["analysis_id"])
        bench = (report or {}).get("geo_benchmark_report") or None
        if bench and any(_is_live(e) for e in bench.get("evaluations") or []):
            found.append((row, bench))
            if len(found) >= count:
                break
    return found, rows


def latest_benchmark(org_id: str, project: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]], str]:
    """``(audit_row, geo_benchmark_report, reason)`` of the newest completed audit with live AI answers."""
    found, rows = benchmarks(org_id, project, 1)
    if found:
        return found[0][0], found[0][1], ""
    if not rows:
        return None, None, f"No completed audit for {project['primary_domain']} yet."
    return rows[0], None, ("The latest audits did not collect live AI answers (no engine configured, budget "
                           "reached or every call failed). Run an audit with AI engines enabled.")


def _is_live(evaluation: Dict[str, Any]) -> bool:
    return bool(evaluation.get("is_live")) and str(evaluation.get("status") or "SUCCESS").upper() == "SUCCESS"


def _sources(evaluation: Dict[str, Any]) -> List[str]:
    hosts = [_host(s) for s in (evaluation.get("source_domains") or [])]
    hosts += [_host(s) for s in (evaluation.get("citations") or [])]
    seen: List[str] = []
    for h in hosts:
        if h and h not in seen:
            seen.append(h)
    return seen


# ------------------------------------------------------------------------------ choice share
def choice_share(org_id: str, project: Dict[str, Any], *, loaded: Optional[Tuple[Dict[str, Any], Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Choice share for the newest benchmark, or for ``loaded`` = ``(audit_row, benchmark)``."""
    if loaded is not None:
        audit, bench, reason = loaded[0], loaded[1], ""
    else:
        audit, bench, reason = latest_benchmark(org_id, project)
    brand = project.get("brand") or {}
    competitors = project.get("competitors") or []
    entities = [{
        "key": project["primary_domain"], "hostname": project["primary_domain"], "is_self": True,
        "name": brand.get("brand_name") or project["primary_domain"],
        "names": _entity_names(project["primary_domain"], brand.get("brand_name") or "", brand.get("aliases")),
    }] + [{
        "key": c["hostname"], "hostname": c["hostname"], "is_self": False, "name": c.get("name") or c["hostname"],
        "names": _entity_names(c["hostname"], c.get("name") or ""),
    } for c in competitors]

    base = {
        "project_id": project["project_id"],
        "domain": project["primary_domain"],
        "audit": ({"analysis_id": audit["analysis_id"], "completed_at": audit.get("completed_at")} if audit else None),
        "entities": [{"hostname": e["hostname"], "name": e["name"], "is_self": e["is_self"]} for e in entities],
    }
    if bench is None:
        return {**base, "status": MeasurementStatus.NOT_MEASURED.value, "reason": reason,
                "action": {"type": "start_audit", "url": f"https://{project['primary_domain']}"},
                "answers": 0, "rows": [], "by_engine": [], "by_category": [], "cited_elsewhere": []}

    answers = [e for e in bench.get("evaluations") or [] if _is_live(e)]
    patterns = {e["key"]: _name_pattern(e["names"]) for e in entities}
    tracked = {e["hostname"] for e in entities}
    per: Dict[str, Dict[str, int]] = {e["key"]: {"cited": 0, "named": 0, "present": 0, "first": 0} for e in entities}
    engine_counts: Dict[str, Dict[str, Dict[str, int]]] = defaultdict(lambda: defaultdict(lambda: {"present": 0}))
    engine_totals: Counter = Counter()
    category_counts: Dict[str, Dict[str, Dict[str, int]]] = defaultdict(lambda: defaultdict(lambda: {"present": 0}))
    category_totals: Counter = Counter()
    elsewhere: Counter = Counter()

    for ev in answers:
        sources = _sources(ev)
        text = str(ev.get("raw_response") or "")
        engine = str(ev.get("engine_name") or ev.get("engine_id") or "unknown")
        category = str(ev.get("category") or "uncategorised")
        engine_totals[engine] += 1
        category_totals[category] += 1
        positions = []
        for ent in entities:
            cited = any(_matches(h, ent["hostname"]) for h in sources)
            match = patterns[ent["key"]].search(text) if patterns[ent["key"]] else None
            counts = per[ent["key"]]
            counts["cited"] += int(cited)
            counts["named"] += int(bool(match))
            present = cited or bool(match)
            counts["present"] += int(present)
            if present:
                engine_counts[engine][ent["key"]]["present"] += 1
                category_counts[category][ent["key"]]["present"] += 1
                positions.append((match.start() if match else len(text) + 1, ent["key"]))
        if positions:
            per[min(positions)[1]]["first"] += 1
        for h in sources:
            if not any(_matches(h, t) for t in tracked) and h not in NON_COMPETITOR_HOSTS:
                elsewhere[h] += 1

    total_presence = sum(c["present"] for c in per.values())
    n = len(answers)
    rows = []
    for ent in entities:
        c = per[ent["key"]]
        rows.append({
            "hostname": ent["hostname"], "name": ent["name"], "is_self": ent["is_self"],
            "answers_present": c["present"], "answers_cited": c["cited"], "answers_named": c["named"],
            "named_first": c["first"],
            "presence_rate_pct": round(c["present"] / n * 100, 1) if n else None,
            "citation_rate_pct": round(c["cited"] / n * 100, 1) if n else None,
            "choice_share_pct": round(c["present"] / total_presence * 100, 1) if total_presence else None,
        })
    rows.sort(key=lambda r: (-(r["answers_present"]), not r["is_self"]))

    def breakdown(counts, totals):
        out = []
        for key, total in totals.most_common():
            present = {e["hostname"]: counts[key][e["key"]]["present"] for e in entities}
            out.append({"key": key, "answers": total,
                        "presence_pct": {h: round(v / total * 100, 1) for h, v in present.items()}})
        return out

    return {
        **base,
        "status": MeasurementStatus.DERIVED.value,
        "reason": None,
        "answers": n,
        "engines": sorted(engine_totals),
        "observed_at": audit.get("completed_at") if audit else None,
        "rows": rows,
        "by_engine": breakdown(engine_counts, engine_totals),
        "by_category": breakdown(category_counts, category_totals),
        "cited_elsewhere": [{"hostname": h, "answers": k, "kind": "review_site" if h in REVIEW_HOSTS else "domain"}
                            for h, k in elsewhere.most_common(15)],
        "method": ("Choice share = answers where the brand was cited or named, divided by all such appearances of "
                   "the tracked brands. Presence rate = share of all live answers. Re-computed from the answers "
                   "stored by the audit; no new AI calls."),
    }


# ------------------------------------------------------------------------------ battlecards
def battlecards(org_id: str, project: Dict[str, Any]) -> Dict[str, Any]:
    from app.geo.battlecards import CompetitorBattlecardGenerator

    audit, bench, reason = latest_benchmark(org_id, project)
    competitors = project.get("competitors") or []
    if not competitors:
        return {"status": MeasurementStatus.NOT_CONFIGURED.value, "reason": "Add competitors to the project first.",
                "battlecards": [], "responses_analyzed": 0}
    if bench is None:
        return {"status": MeasurementStatus.NOT_MEASURED.value, "reason": reason, "battlecards": [],
                "responses_analyzed": 0}
    answers = [e for e in bench.get("evaluations") or [] if _is_live(e)]
    brand = (project.get("brand") or {}).get("brand_name") or project["primary_domain"].split(".")[0]
    names = {(c.get("name") or c["hostname"].split(".")[0]): c["hostname"] for c in competitors}
    report = CompetitorBattlecardGenerator.generate(
        brand_name=brand,
        competitors=list(names),
        responses=[{"prompt": e.get("query_text"), "answer": e.get("raw_response") or "",
                    "sources": e.get("citations") or e.get("source_domains") or []} for e in answers],
    )
    cards = []
    for card in report.battlecards:
        data = card.model_dump(mode="json")
        data["hostname"] = names.get(card.competitor)
        cards.append(data)
    return {"status": "DERIVED" if report.status == "OBSERVED" else report.status, "reason": None,
            "brand_name": brand, "responses_analyzed": report.responses_analyzed, "battlecards": cards,
            "audit": {"analysis_id": audit["analysis_id"], "completed_at": audit.get("completed_at")} if audit else None,
            "method": "Counts come from the stored live AI answers. A 'win' is an answer naming the competitor "
                      "but not your brand; a 'loss' is the reverse."}


# ------------------------------------------------------------------------------ suggestions
def suggestions(org_id: str, project: Dict[str, Any], rejected: List[str]) -> Dict[str, Any]:
    """Domains AI answers cited for this project's prompts that are not tracked yet."""
    share = choice_share(org_id, project)
    tracked = {project["primary_domain"], *(c["hostname"] for c in project.get("competitors") or [])}
    out = []
    for item in share.get("cited_elsewhere") or []:
        host = item["hostname"]
        if host in rejected or host in tracked or item["kind"] == "review_site":
            continue
        out.append({"hostname": host, "evidence": f"Cited in {item['answers']} of {share['answers']} live AI answers",
                    "source": "ai_answers", "answers": item["answers"]})
    return {"status": share["status"] if out or share["status"] != "DERIVED" else "DERIVED",
            "reason": share.get("reason") if not out else None, "suggestions": out[:10],
            "note": "Suggestions are unconfirmed. They are domains AI engines cited for your audit prompts."}
