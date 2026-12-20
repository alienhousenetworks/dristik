"""Google AI Overviews and AI Mode visibility for a project's tracked keywords.

* **AI Overviews** come from the position-tracking SERP checks (no extra provider call): each check
  records whether Google showed an AI Overview, its cited sources and a verbatim excerpt.
* **AI Mode** is a separate Google surface. It is checked on demand through DataForSEO's
  ``serp/google/ai_mode`` endpoint and stored as its own observations.

Both are ``OBSERVED``: a live fetch of Google's answer for one keyword, market, device and time.
Answers vary between fetches, so every figure carries its sample size and check time. Keywords
that were never checked are reported as not checked, never as "not cited".
"""
from __future__ import annotations

import json
import sqlite3
from app.db.compat import connect as db_connect
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

from app.research import client
from app.research.rank_tracking import _matches, ai_overview_text, ai_references, get_store

AI_MODE_PATH = "/v3/serp/google/ai_mode/live/advanced"
MAX_AI_MODE_KEYWORDS = 25


def _db(path: str) -> sqlite3.Connection:
    conn = db_connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("""CREATE TABLE IF NOT EXISTS project_ai_mode_checks (
        check_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, keyword TEXT NOT NULL,
        country TEXT NOT NULL, checked_at TEXT NOT NULL, answer_present INTEGER NOT NULL, cited INTEGER NOT NULL,
        mentioned INTEGER NOT NULL, refs TEXT NOT NULL, answer_text TEXT)""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_ai_mode_kw ON project_ai_mode_checks(org_id, project_id, keyword, checked_at)")
    return conn


def _registry_db() -> str:
    from app.workspace.store import get_registry

    return get_registry().db_path


def _hosts(project: Dict[str, Any]) -> List[str]:
    return [d["hostname"] for d in project.get("domains") or []] or [project["primary_domain"]]


def _brand_terms(project: Dict[str, Any]) -> List[str]:
    brand = project.get("brand") or {}
    terms = [brand.get("brand_name") or "", *(brand.get("aliases") or [])]
    return [t.lower() for t in terms if t and len(t) > 2]


def _latest(rows: Iterable[sqlite3.Row]) -> Dict[tuple, sqlite3.Row]:
    out: Dict[tuple, sqlite3.Row] = {}
    for r in rows:
        out[(r["keyword"], r["country"])] = r  # rows are ordered by time; last wins
    return out


def _summarise_refs(entries: List[Dict[str, Any]], own: List[str], rivals: List[str]) -> Dict[str, Any]:
    domains: Counter = Counter()
    for e in entries:
        for d in {r["domain"] for r in e["refs"]}:
            domains[d] += 1
    top = [{"domain": d, "answers": n, "is_you": _matches(d, own),
            "competitor": next((c for c in rivals if _matches(d, [c])), None)} for d, n in domains.most_common(25)]
    return {"top_cited_domains": top,
            "competitor_citations": {c: sum(1 for e in entries if any(_matches(r["domain"], [c]) for r in e["refs"]))
                                     for c in rivals}}


# ------------------------------------------------------------------ AI Mode checks
def check_ai_mode(org_id: str, project: Dict[str, Any], keywords: List[Dict[str, str]]) -> Dict[str, Any]:
    """Fetch Google AI Mode answers for up to ``MAX_AI_MODE_KEYWORDS`` keywords (each one provider call)."""
    if not keywords:
        raise ValueError("Track keywords first, or pass keywords to check.")
    if len(keywords) > MAX_AI_MODE_KEYWORDS:
        raise ValueError(f"Check at most {MAX_AI_MODE_KEYWORDS} keywords at a time.")
    own, brand = _hosts(project), _brand_terms(project)
    checked, blocked = [], None
    for k in keywords:
        market = client.market_params(project, k.get("country"), None)
        res = client.call(org_id, AI_MODE_PATH, [{"keyword": k["keyword"], "location_code": market["location_code"],
                                                  "language_code": market["language_code"]}],
                          ttl=timedelta(hours=6), refresh=True)
        if res["status"] in ("BUDGET_EXCEEDED", "NOT_CONNECTED"):
            blocked = {"status": res["status"], "reason": res.get("reason"), "action": res.get("action")}
            break
        if res["status"] != "ESTIMATED":
            checked.append({"keyword": k["keyword"], "status": "FAILED", "reason": res.get("reason")})
            continue
        blocks = res.get("result") or []
        items = [i for i in ((blocks[0] or {}).get("items") or []) if isinstance(i, dict)] if blocks else []
        answer = next((i for i in items if str(i.get("type")) in ("ai_overview", "ai_mode", "ai_answer")), None)
        refs: List[Dict[str, Any]] = []
        text = None
        for i in items:
            for ref in ai_references(i):
                if ref not in refs:
                    refs.append(ref)
        if answer is not None:
            text = ai_overview_text(answer, limit=2000)
        present = answer is not None or bool(refs)
        cited = any(_matches(r["domain"], own) for r in refs)
        mentioned = bool(text) and any(t in text.lower() for t in brand)
        now = datetime.now(timezone.utc).isoformat()
        conn = _db(_registry_db())
        try:
            with conn:
                conn.execute("INSERT INTO project_ai_mode_checks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                             (f"aim_{uuid.uuid4().hex[:16]}", org_id, project["project_id"], k["keyword"], market["country"],
                              now, int(present), int(cited), int(mentioned), json.dumps(refs[:40]), text))
        finally:
            conn.close()
        checked.append({"keyword": k["keyword"], "status": "OBSERVED", "answer_present": present, "cited": cited,
                        "mentioned": mentioned})
    return {"checked": checked, "blocked": blocked}


# ------------------------------------------------------------------ report
def report(org_id: str, project: Dict[str, Any], *, days: int = 30) -> Dict[str, Any]:
    from app.workspace.store import get_registry

    pid = project["project_id"]
    own, rivals, brand = _hosts(project), [c["hostname"] for c in project.get("competitors") or []], _brand_terms(project)
    tracked = get_registry().list_keywords(org_id, pid, tracked_only=True)
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()

    latest = _latest(get_store().history(org_id, pid, since))
    aio_rows, aio_entries = [], []
    for k in tracked:
        r = latest.get((k["keyword"], k["country"]))
        if r is None:
            aio_rows.append({"keyword": k["keyword"], "country": k["country"], "checked": False})
            continue
        keys = r.keys()
        refs = json.loads(r["ai_overview_refs"]) if "ai_overview_refs" in keys and r["ai_overview_refs"] else []
        text = r["ai_overview_text"] if "ai_overview_text" in keys else None
        row = {"keyword": k["keyword"], "country": k["country"], "checked": True, "checked_at": r["checked_at"],
               "present": bool(r["ai_overview_present"]), "cited": bool(r["ai_overview_cited"]),
               "mentioned": bool(text) and any(t in text.lower() for t in brand),
               "your_urls": [x["url"] for x in refs if _matches(x["domain"], own)],
               "competitors_cited": [c for c in rivals if any(_matches(x["domain"], [c]) for x in refs)],
               "organic_position": r["position"], "sources": refs[:12], "excerpt": (text or "")[:600] or None}
        aio_rows.append(row)
        if row["present"]:
            aio_entries.append({"refs": refs})
    checked = [r for r in aio_rows if r["checked"]]
    present = [r for r in checked if r["present"]]
    opportunities = [
        {"keyword": r["keyword"], "country": r["country"], "organic_position": r["organic_position"],
         "competitors_cited": r["competitors_cited"],
         "why": ("You rank on page one but are not cited in the AI Overview." if r["organic_position"] and r["organic_position"] <= 10
                 else "A competitor is cited in the AI Overview and you are not.")}
        for r in present if not r["cited"] and ((r["organic_position"] or 99) <= 10 or r["competitors_cited"])
    ]

    conn = _db(_registry_db())
    try:
        mode_rows_raw = conn.execute("SELECT * FROM project_ai_mode_checks WHERE org_id = ? AND project_id = ? AND checked_at >= ? "
                                     "ORDER BY checked_at", (org_id, pid, since)).fetchall()
    finally:
        conn.close()
    mode_latest = _latest(mode_rows_raw)
    mode_rows, mode_entries = [], []
    for (kw, cc), r in mode_latest.items():
        refs = json.loads(r["refs"])
        mode_rows.append({"keyword": kw, "country": cc, "checked_at": r["checked_at"], "present": bool(r["answer_present"]),
                          "cited": bool(r["cited"]), "mentioned": bool(r["mentioned"]),
                          "competitors_cited": [c for c in rivals if any(_matches(x["domain"], [c]) for x in refs)],
                          "sources": refs[:12], "excerpt": (r["answer_text"] or "")[:600] or None})
        if r["answer_present"]:
            mode_entries.append({"refs": refs})

    def rate(n: int, d: int) -> Optional[float]:
        return round(100 * n / d, 1) if d else None

    if not tracked:
        status, reason = "NOT_CONFIGURED", "Track keywords in Keyword Research; their SERP checks record AI Overviews."
    elif not checked and not mode_rows:
        status, reason = "NOT_MEASURED", "No SERP checks yet. Run Position Tracking or check AI Mode."
    else:
        status, reason = "OBSERVED", None
    return {
        "status": status, "reason": reason, "days": days, "competitors": rivals,
        "ai_overviews": {
            "summary": {"tracked": len(tracked), "checked": len(checked), "with_ai_overview": len(present),
                        "cited": sum(1 for r in present if r["cited"]), "mentioned": sum(1 for r in present if r["mentioned"]),
                        "presence_rate": rate(len(present), len(checked)),
                        "citation_rate": rate(sum(1 for r in present if r["cited"]), len(present))},
            **_summarise_refs(aio_entries, own, rivals),
            "rows": aio_rows, "opportunities": opportunities,
            "source": "AI Overview block of the position-tracking Google SERP checks (DataForSEO live SERP)",
        },
        "ai_mode": {
            "summary": {"checked": len(mode_rows), "answered": len(mode_entries),
                        "cited": sum(1 for r in mode_rows if r["cited"]), "mentioned": sum(1 for r in mode_rows if r["mentioned"]),
                        "citation_rate": rate(sum(1 for r in mode_rows if r["cited"]), len(mode_entries))},
            **_summarise_refs(mode_entries, own, rivals),
            "rows": sorted(mode_rows, key=lambda r: r["checked_at"], reverse=True),
            "source": "Google AI Mode answers fetched on demand (DataForSEO serp/google/ai_mode)",
            "max_per_check": MAX_AI_MODE_KEYWORDS,
        },
        "evidence": {"class": "OBSERVED", "note": "Each answer is one live fetch; AI answers vary between fetches, "
                                                  "so rates are over the latest check per keyword."},
    }
