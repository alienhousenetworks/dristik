"""One rank tracker: fold the legacy organisation-level tracker into Position Tracking.

Dristik had two trackers checking Google positions separately, so a keyword added to both was checked
and paid for twice:

* legacy: ``/intelligence/keywords`` (``ExternalStore.project_keywords`` keyed by organisation, history
  in ``keyword_serp_history`` / ``keyword_competitors``, daily ``_run_daily_serp_sync``);
* kept: Position Tracking, ``/projects/{id}/rankings`` (per project and market, provider budgets,
  rank-drop alerts, ranking update email).

``merge_all()`` moves every active legacy keyword into the project whose domain it tracks (``tracked``,
``source='legacy_tracker'``) and copies its history into ``project_rank_checks`` with deterministic ids
(``rck_lg_<history_id>``), so running it again changes nothing. A migrated legacy keyword is deactivated
(its rows are kept). A keyword whose domain matches no project of its organisation is left untouched and
reported: nothing is guessed. No provider call is made.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)
LEGACY_SOURCE = "legacy_tracker"


def _host(value: Optional[str]) -> str:
    v = (value or "").strip().lower()
    for p in ("https://", "http://"):
        if v.startswith(p):
            v = v[len(p):]
    return v.split("/")[0].removeprefix("www.")


def _project_for(projects: List[Dict[str, Any]], domain: str) -> Optional[Dict[str, Any]]:
    want = _host(domain)
    for p in projects:
        hosts = {_host(p.get("primary_domain"))} | {_host(d.get("hostname")) for d in p.get("domains") or []}
        if want in hosts:
            return p
    return None


def _legacy_store():
    from app.connectors.authority.store import ExternalStore

    return ExternalStore()


def merge_org(org_id: str, *, store=None) -> Dict[str, Any]:
    from app.research import client
    from app.research.rank_tracking import get_store
    from app.workspace.store import get_registry

    store = store or _legacy_store()
    reg = get_registry()
    with store._connect() as conn:
        conn.row_factory = __import__("sqlite3").Row
        legacy = [dict(r) for r in conn.execute(
            "SELECT * FROM project_keywords WHERE project_id = ? AND is_active = 1", (org_id,)).fetchall()]
    out = {"org_id": org_id, "keywords": len(legacy), "migrated": 0, "history_rows": 0, "unmapped": []}
    if not legacy:
        return out
    projects = reg.list_projects(org_id)
    rank_store = get_store()
    for kw in legacy:
        project = _project_for(projects, kw["domain"])
        if project is None:
            out["unmapped"].append({"keyword": kw["keyword"], "domain": kw["domain"]})
            continue
        pid = project["project_id"]
        country = client.market_params(project, None, None)["country"]
        existing = {(k["keyword"], k["country"]): k for k in reg.list_keywords(org_id, pid)}
        if (kw["keyword"], country) not in existing:
            tags = json.loads(kw.get("tags_json") or "[]") if kw.get("tags_json") else []
            reg.add_keywords(org_id, pid, [kw["keyword"]], country=country, tags=[t for t in tags if isinstance(t, str)],
                             source=LEGACY_SOURCE, track=True, actor="system:rank-merge")
        elif not existing[(kw["keyword"], country)]["tracked"]:
            reg.update_keywords(org_id, pid, [{"keyword": kw["keyword"], "country": country}], tracked=True,
                                actor="system:rank-merge")
        out["history_rows"] += _copy_history(store, rank_store, org_id, pid, kw, country)
        with store._connect() as conn:
            conn.execute("UPDATE project_keywords SET is_active = 0 WHERE keyword_id = ?", (kw["keyword_id"],))
            conn.commit()
        out["migrated"] += 1
    return out


def _copy_history(store, rank_store, org_id: str, pid: str, kw: Dict[str, Any], country: str) -> int:
    with store._connect() as conn:
        conn.row_factory = __import__("sqlite3").Row
        hist = [dict(r) for r in conn.execute(
            "SELECT * FROM keyword_serp_history WHERE keyword_id = ? ORDER BY snapshot_date", (kw["keyword_id"],)).fetchall()]
        comps = [dict(r) for r in conn.execute(
            "SELECT competitor_domain, position, snapshot_date FROM keyword_competitors WHERE keyword_id = ?",
            (kw["keyword_id"],)).fetchall()]
    by_date: Dict[str, Dict[str, Any]] = {}
    for c in comps:
        by_date.setdefault(c["snapshot_date"], {})[_host(c["competitor_domain"])] = c["position"]
    copied = 0
    with rank_store._conn() as conn:
        for h in hist:
            features = json.loads(h.get("serp_features_json") or "[]") if h.get("serp_features_json") else []
            if h.get("has_ai_overview") and "ai_overview" not in features:
                features.append("ai_overview")
            checked_at = f"{h['snapshot_date']}T00:00:00+00:00" if len(h["snapshot_date"]) == 10 else h["snapshot_date"]
            cur = conn.execute(
                "INSERT INTO project_rank_checks (check_id, org_id, project_id, keyword, country, device, checked_at, position, url, "
                "features, owned_features, competitors, ai_overview_present, ai_overview_cited, results_count, ai_overview_refs, "
                "ai_overview_text) VALUES (?, ?, ?, ?, ?, 'desktop', ?, ?, ?, ?, '[]', ?, ?, 0, NULL, '[]', NULL) "
                "ON CONFLICT(check_id) DO NOTHING",
                (f"rck_lg_{h['history_id']}", org_id, pid, kw["keyword"], country, checked_at, h.get("position"),
                 h.get("ranking_url"), json.dumps(features), json.dumps(by_date.get(h["snapshot_date"], {})),
                 int(bool(h.get("has_ai_overview")))))
            copied += max(0, cur.rowcount or 0)
        conn.commit()
    return copied


def merge_all(*, store=None) -> Dict[str, Any]:
    """Every organisation with active legacy keywords. Safe to run repeatedly (scheduler runs it daily)."""
    store = store or _legacy_store()
    with store._connect() as conn:
        orgs = [r[0] for r in conn.execute("SELECT DISTINCT project_id FROM project_keywords WHERE is_active = 1").fetchall()]
    results = []
    for org in orgs:
        try:
            results.append(merge_org(org, store=store))
        except Exception as exc:  # one organisation must not stop the others
            logger.warning("Rank tracker merge failed for %s: %s", org, type(exc).__name__, exc_info=True)
            results.append({"org_id": org, "error": type(exc).__name__})
    return {"organisations": len(orgs), "migrated": sum(r.get("migrated", 0) for r in results),
            "history_rows": sum(r.get("history_rows", 0) for r in results),
            "unmapped": sum(len(r.get("unmapped", [])) for r in results), "results": results}


if __name__ == "__main__":  # python -m app.research.rank_merge
    print(json.dumps(merge_all(), indent=2, default=str))
