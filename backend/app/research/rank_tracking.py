"""Position Tracking: scheduled live SERP checks for a project's tracked keywords.

Each check is one DataForSEO ``serp/google/organic/live/advanced`` call (top 100) in the
keyword's market and the project's tracking device. From the observed SERP we store, per
keyword and check:

* the project's best organic position and ranking URL (``None`` = not in the top 100);
* the SERP features present, and which of them the project owns (featured snippet, AI Overview
  citation, local pack, …);
* each configured competitor's best organic position.

A SERP observation is a live third-party fetch of a public results page, so positions are
``OBSERVED`` (sampled at one time, location and device), not estimates. Visibility is ``DERIVED``
from positions with a published CTR curve. Nothing is filled in for checks that did not run.
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
from app.db.compat import connect as db_connect
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

from app.research import client
from app.workspace import run_lease

logger = logging.getLogger(__name__)
SERP_PATH = "/v3/serp/google/organic/live/advanced"
FREQUENCIES = {"daily": timedelta(days=1), "weekly": timedelta(days=7)}
DEVICES = ("desktop", "mobile")
MAX_CHECKS_PER_RUN = 200
# Position -> expected click-through rate (organic, desktop; industry curve, used only for "visibility").
CTR = {1: 0.28, 2: 0.15, 3: 0.11, 4: 0.08, 5: 0.07, 6: 0.05, 7: 0.04, 8: 0.03, 9: 0.03, 10: 0.025}
CTR_METHOD = ("Visibility = mean expected CTR of your positions ÷ CTR of position 1 (28%). Curve: 1→28%, 2→15%, 3→11%, "
              "4→8%, 5→7%, 6→5%, 7→4%, 8–9→3%, 10→2.5%, 11–20→1%, below 20→0.")
FEATURE_TYPES = {"featured_snippet", "people_also_ask", "local_pack", "ai_overview", "video", "images", "top_stories",
                 "shopping", "knowledge_graph", "related_searches", "twitter", "carousel", "answer_box", "perspectives"}
MAX_DIGEST_RECIPIENTS = 10
EMAIL_RE = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[a-z]{2,}$", re.I)
NOT_RANKING = 101  # stand-in position for "not in the top 100" when computing a change


def _ctr(pos: Optional[int]) -> float:
    if pos is None:
        return 0.0
    if pos in CTR:
        return CTR[pos]
    return 0.01 if pos <= 20 else 0.0


class RankStore:
    def __init__(self, db_path: str):
        self.db_path = db_path
        with self._conn() as conn:
            conn.executescript("""
            CREATE TABLE IF NOT EXISTS project_rank_checks (
                check_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, keyword TEXT NOT NULL,
                country TEXT NOT NULL, device TEXT NOT NULL, checked_at TEXT NOT NULL, position INTEGER, url TEXT,
                features TEXT NOT NULL, owned_features TEXT NOT NULL, competitors TEXT NOT NULL,
                ai_overview_present INTEGER NOT NULL DEFAULT 0, ai_overview_cited INTEGER NOT NULL DEFAULT 0,
                results_count INTEGER
            );
            CREATE INDEX IF NOT EXISTS idx_rank_checks_kw ON project_rank_checks(org_id, project_id, keyword, country, checked_at);
            CREATE TABLE IF NOT EXISTS project_rank_settings (
                org_id TEXT NOT NULL, project_id TEXT NOT NULL, frequency TEXT NOT NULL DEFAULT 'weekly',
                device TEXT NOT NULL DEFAULT 'desktop', last_run_at TEXT, last_run_status TEXT, last_run_detail TEXT,
                PRIMARY KEY (org_id, project_id)
            );
            """)
            cols = {r[1] for r in conn.execute("PRAGMA table_info(project_rank_checks)")}
            if "ai_overview_refs" not in cols:
                conn.execute("ALTER TABLE project_rank_checks ADD COLUMN ai_overview_refs TEXT NOT NULL DEFAULT '[]'")
            if "ai_overview_text" not in cols:
                conn.execute("ALTER TABLE project_rank_checks ADD COLUMN ai_overview_text TEXT")
            scols = {r[1] for r in conn.execute("PRAGMA table_info(project_rank_settings)")}
            for col, ddl in (("digest_enabled", "INTEGER NOT NULL DEFAULT 0"), ("digest_recipients", "TEXT NOT NULL DEFAULT '[]'"),
                             ("last_digest_at", "TEXT"), ("last_digest_status", "TEXT")):
                if col not in scols:
                    conn.execute(f"ALTER TABLE project_rank_settings ADD COLUMN {col} {ddl}")

    def _conn(self):
        conn = db_connect(self.db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        return conn

    def settings(self, org_id: str, project_id: str) -> Dict[str, Any]:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM project_rank_settings WHERE org_id = ? AND project_id = ?",
                               (org_id, project_id)).fetchone()
        if row is None:
            return {"frequency": "weekly", "device": "desktop", "last_run_at": None, "last_run_status": None,
                    "last_run_detail": None}
        return {k: row[k] for k in ("frequency", "device", "last_run_at", "last_run_status", "last_run_detail")}

    def save_settings(self, org_id: str, project_id: str, *, frequency: str, device: str) -> Dict[str, Any]:
        if frequency not in FREQUENCIES:
            raise ValueError("frequency must be daily or weekly.")
        if device not in DEVICES:
            raise ValueError("device must be desktop or mobile.")
        with self._conn() as conn:
            conn.execute("INSERT INTO project_rank_settings (org_id, project_id, frequency, device) VALUES (?, ?, ?, ?) "
                         "ON CONFLICT(org_id, project_id) DO UPDATE SET frequency = excluded.frequency, device = excluded.device",
                         (org_id, project_id, frequency, device))
        return self.settings(org_id, project_id)

    def mark_run(self, org_id: str, project_id: str, status: str, detail: str) -> None:
        with self._conn() as conn:
            conn.execute("INSERT INTO project_rank_settings (org_id, project_id, last_run_at, last_run_status, last_run_detail) "
                         "VALUES (?, ?, ?, ?, ?) ON CONFLICT(org_id, project_id) DO UPDATE SET last_run_at = excluded.last_run_at, "
                         "last_run_status = excluded.last_run_status, last_run_detail = excluded.last_run_detail",
                         (org_id, project_id, datetime.now(timezone.utc).isoformat(), status, detail[:300]))

    # ------------------------------------------------------------ ranking update email
    def digest_settings(self, org_id: str, project_id: str) -> Dict[str, Any]:
        with self._conn() as conn:
            row = conn.execute("SELECT digest_enabled, digest_recipients, last_digest_at, last_digest_status "
                               "FROM project_rank_settings WHERE org_id = ? AND project_id = ?", (org_id, project_id)).fetchone()
        if row is None:
            return {"enabled": False, "recipients": [], "last_sent_at": None, "last_status": None}
        return {"enabled": bool(row["digest_enabled"]), "recipients": json.loads(row["digest_recipients"] or "[]"),
                "last_sent_at": row["last_digest_at"], "last_status": row["last_digest_status"]}

    def save_digest(self, org_id: str, project_id: str, *, enabled: bool, recipients: List[str]) -> Dict[str, Any]:
        clean = list(dict.fromkeys(r.strip().lower() for r in recipients if r and r.strip()))
        bad = [r for r in clean if not EMAIL_RE.match(r)]
        if bad:
            raise ValueError(f"Not a valid email address: {bad[0]}")
        if len(clean) > MAX_DIGEST_RECIPIENTS:
            raise ValueError(f"Up to {MAX_DIGEST_RECIPIENTS} recipients.")
        if enabled and not clean:
            raise ValueError("Add at least one recipient to turn on the ranking update email.")
        with self._conn() as conn:
            conn.execute("INSERT INTO project_rank_settings (org_id, project_id, digest_enabled, digest_recipients) VALUES (?, ?, ?, ?) "
                         "ON CONFLICT(org_id, project_id) DO UPDATE SET digest_enabled = excluded.digest_enabled, "
                         "digest_recipients = excluded.digest_recipients",
                         (org_id, project_id, int(enabled), json.dumps(clean)))
        return self.digest_settings(org_id, project_id)

    def mark_digest(self, org_id: str, project_id: str, status: str) -> None:
        with self._conn() as conn:
            conn.execute("UPDATE project_rank_settings SET last_digest_at = ?, last_digest_status = ? "
                         "WHERE org_id = ? AND project_id = ?",
                         (datetime.now(timezone.utc).isoformat(), status[:120], org_id, project_id))

    def projects_with_digest(self) -> List[Tuple[str, str]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT org_id, project_id FROM project_rank_settings WHERE digest_enabled = 1").fetchall()
        return [(r["org_id"], r["project_id"]) for r in rows]

    def latest_check_at(self, org_id: str, project_id: str) -> Optional[str]:
        with self._conn() as conn:
            row = conn.execute("SELECT MAX(checked_at) AS at FROM project_rank_checks WHERE org_id = ? AND project_id = ?",
                               (org_id, project_id)).fetchone()
        return row["at"] if row else None

    def record(self, org_id: str, project_id: str, keyword: str, country: str, device: str, obs: Dict[str, Any]) -> None:
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO project_rank_checks (check_id, org_id, project_id, keyword, country, device, checked_at, position, url, "
                "features, owned_features, competitors, ai_overview_present, ai_overview_cited, results_count, ai_overview_refs, "
                "ai_overview_text) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (f"rck_{uuid.uuid4().hex[:16]}", org_id, project_id, keyword, country, device, obs["checked_at"],
                 obs["position"], obs["url"], json.dumps(obs["features"]), json.dumps(obs["owned_features"]),
                 json.dumps(obs["competitors"]), int(obs["ai_overview_present"]), int(obs["ai_overview_cited"]),
                 obs.get("results_count"), json.dumps(obs.get("ai_overview_refs") or []), obs.get("ai_overview_text")))

    def history(self, org_id: str, project_id: str, since: str) -> List[sqlite3.Row]:
        with self._conn() as conn:
            return conn.execute("SELECT * FROM project_rank_checks WHERE org_id = ? AND project_id = ? AND checked_at >= ? "
                                "ORDER BY checked_at", (org_id, project_id, since)).fetchall()

    def last_checked(self, org_id: str, project_id: str, device: str) -> Dict[Tuple[str, str], str]:
        with self._conn() as conn:
            rows = conn.execute("SELECT keyword, country, MAX(checked_at) AS at FROM project_rank_checks WHERE org_id = ? "
                                "AND project_id = ? AND device = ? GROUP BY keyword, country", (org_id, project_id, device)).fetchall()
        return {(r["keyword"], r["country"]): r["at"] for r in rows}

    def projects_with_tracking(self) -> List[Tuple[str, str]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT DISTINCT org_id, project_id FROM project_keywords WHERE tracked = 1").fetchall()
        return [(r["org_id"], r["project_id"]) for r in rows]


def get_store() -> RankStore:
    from app.workspace.store import get_registry

    return RankStore(get_registry().db_path)


def _matches(host: str, hosts: Iterable[str]) -> bool:
    host = (host or "").lower().removeprefix("www.")
    return any(host == h or host.endswith("." + h) for h in hosts)


def parse_serp(items: List[Dict[str, Any]], own_hosts: List[str], competitor_hosts: List[str]) -> Dict[str, Any]:
    position = url = None
    competitors: Dict[str, Optional[int]] = {c: None for c in competitor_hosts}
    features: List[str] = []
    owned: List[str] = []
    ai_present = ai_cited = False
    ai_refs: List[Dict[str, Any]] = []
    ai_text: Optional[str] = None
    for item in items:
        kind = str(item.get("type") or "")
        if kind == "organic":
            rank = item.get("rank_group")
            if not isinstance(rank, int):
                continue
            domain = item.get("domain") or ""
            if _matches(domain, own_hosts) and (position is None or rank < position):
                position, url = rank, item.get("url")
            for c in competitor_hosts:
                if _matches(domain, [c]) and (competitors[c] is None or rank < competitors[c]):
                    competitors[c] = rank
            continue
        if kind in FEATURE_TYPES and kind not in features:
            features.append(kind)
        refs = [r.get("domain") or "" for r in (item.get("references") or []) if isinstance(r, dict)]
        if kind == "ai_overview":
            ai_present = True
            for ref in ai_references(item):
                if ref not in ai_refs:
                    ai_refs.append(ref)
            ai_text = ai_text or ai_overview_text(item)
            refs = [r["domain"] for r in ai_refs]
            ai_cited = ai_cited or any(_matches(d, own_hosts) for d in refs)
        elif _matches(item.get("domain") or "", own_hosts) or any(_matches(d, own_hosts) for d in refs):
            if kind not in owned:
                owned.append(kind)
    if ai_cited and "ai_overview" not in owned:
        owned.append("ai_overview")
    return {"position": position, "url": url, "competitors": competitors, "features": features, "owned_features": owned,
            "ai_overview_present": ai_present, "ai_overview_cited": ai_cited, "ai_overview_refs": ai_refs[:40],
            "ai_overview_text": ai_text}


def ai_references(item: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Cited sources of an AI answer block: top-level ``references`` and those of its sub-items."""
    raw = list(item.get("references") or [])
    for sub in item.get("items") or []:
        if isinstance(sub, dict):
            raw.extend(sub.get("references") or [])
    out: List[Dict[str, Any]] = []
    seen = set()
    for r in raw:
        if not isinstance(r, dict):
            continue
        domain = str(r.get("domain") or "").lower().removeprefix("www.")
        url = r.get("url")
        if not domain and isinstance(url, str) and "://" in url:
            domain = url.split("://", 1)[1].split("/", 1)[0].lower().removeprefix("www.")
        if not domain or (domain, url) in seen:
            continue
        seen.add((domain, url))
        out.append({"domain": domain, "url": url, "title": r.get("title") or r.get("source")})
    return out


def ai_overview_text(item: Dict[str, Any], limit: int = 1500) -> Optional[str]:
    """Verbatim excerpt of the AI answer (evidence; truncated)."""
    text = item.get("markdown") or item.get("text")
    if not text:
        parts = [str(sub.get("text") or sub.get("markdown") or "") for sub in item.get("items") or [] if isinstance(sub, dict)]
        text = "\n".join(p for p in parts if p)
    text = str(text or "").strip()
    return text[:limit] if text else None


def check_keyword(org_id: str, project: Dict[str, Any], keyword: str, country: str, device: str) -> Dict[str, Any]:
    market = client.market_params(project, country, None)
    res = client.call(org_id, SERP_PATH, [{"keyword": keyword, "location_code": market["location_code"],
                                           "language_code": market["language_code"], "device": device, "depth": 100}],
                      ttl=timedelta(hours=6), refresh=True)
    if res["status"] != "ESTIMATED":
        return {"status": res["status"], "reason": res.get("reason")}
    blocks = res.get("result") or []
    block = blocks[0] if blocks and isinstance(blocks[0], dict) else {}
    own = [d["hostname"] for d in project.get("domains") or []] or [project["primary_domain"]]
    rivals = [c["hostname"] for c in project.get("competitors") or []]
    obs = parse_serp([i for i in block.get("items") or [] if isinstance(i, dict)], own, rivals)
    obs.update(checked_at=datetime.now(timezone.utc).isoformat(), results_count=block.get("se_results_count"))
    get_store().record(org_id, project["project_id"], keyword, market["country"], device, obs)
    return {"status": "OBSERVED", **obs}


def due_keywords(org_id: str, project_id: str, *, force: bool = False) -> List[Dict[str, Any]]:
    from app.workspace.store import get_registry

    store = get_store()
    settings = store.settings(org_id, project_id)
    every = FREQUENCIES[settings["frequency"]]
    last = store.last_checked(org_id, project_id, settings["device"])
    cutoff = (datetime.now(timezone.utc) - every + timedelta(minutes=30)).isoformat()
    tracked = get_registry().list_keywords(org_id, project_id, tracked_only=True)
    return [k for k in tracked if force or (last.get((k["keyword"], k["country"])) or "") < cutoff]


def run_in_progress(org_id: str, project_id: str) -> bool:
    return run_lease.held(f"rank_tracking:{org_id}:{project_id}")


def run_project(org_id: str, project_id: str, *, force: bool = False, limit: int = MAX_CHECKS_PER_RUN) -> Dict[str, Any]:
    """Check due tracked keywords. Stops at the first budget/connection block, recording why."""
    from app.workspace.store import get_registry

    lease = run_lease.acquire(f"rank_tracking:{org_id}:{project_id}")
    if lease is None:
        return {"status": "ALREADY_RUNNING", "checked": 0}
    try:
        project = get_registry().get_project(org_id, project_id)
        if project.get("status") != "ACTIVE":
            return {"status": "SKIPPED", "checked": 0}
        store = get_store()
        device = store.settings(org_id, project_id)["device"]
        due = due_keywords(org_id, project_id, force=force)[:limit]
        checked = failed = 0
        blocked: Optional[Dict[str, Any]] = None
        for k in due:
            lease.renew()
            out = check_keyword(org_id, project, k["keyword"], k["country"], device)
            if out["status"] == "OBSERVED":
                checked += 1
            elif out["status"] in ("BUDGET_EXCEEDED", "NOT_CONNECTED"):
                blocked = out
                break
            else:
                failed += 1
        status = blocked["status"] if blocked else ("FAILED" if failed and not checked else "OK")
        detail = (blocked or {}).get("reason") or f"Checked {checked} of {len(due)} due keywords" + (f"; {failed} failed." if failed else ".")
        if due:
            store.mark_run(org_id, project_id, status, detail)
        return {"status": status, "checked": checked, "failed": failed, "due": len(due), "detail": detail}
    finally:
        lease.release()


def moves(org_id: str, project_id: str, *, days: int = 60) -> List[Dict[str, Any]]:
    """Per tracked keyword, its last two checks on the project's tracking device and the change between them.

    Only keywords with two observations count: a keyword checked once has no movement, and a keyword missing
    from both checks (not in the top 100 either time) has nothing to report. ``change`` is positive when the
    keyword moved up; "not in the top 100" counts as position 101.
    """
    from app.workspace.store import get_registry

    store = get_store()
    device = store.settings(org_id, project_id)["device"]
    tracked = {(k["keyword"], k["country"]) for k in get_registry().list_keywords(org_id, project_id, tracked_only=True)}
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    last2: Dict[Tuple[str, str], List[sqlite3.Row]] = {}
    for row in store.history(org_id, project_id, since):
        key = (row["keyword"], row["country"])
        if row["device"] != device or key not in tracked:
            continue
        pair = last2.setdefault(key, [])
        pair.append(row)
        if len(pair) > 2:
            pair.pop(0)
    out = []
    for (keyword, country), pair in last2.items():
        if len(pair) < 2:
            continue
        prev, cur = pair
        a, b = prev["position"], cur["position"]
        if a is None and b is None:
            continue
        out.append({
            "keyword": keyword, "country": country, "previous": a, "current": b,
            "change": (NOT_RANKING if a is None else a) - (NOT_RANKING if b is None else b),
            "url": cur["url"], "previous_checked_at": prev["checked_at"], "checked_at": cur["checked_at"],
            "previous_check_id": prev["check_id"], "check_id": cur["check_id"],
        })
    return out


def run_all_due() -> int:
    total = 0
    for org_id, project_id in get_store().projects_with_tracking():
        try:
            total += run_project(org_id, project_id)["checked"]
        except Exception as exc:  # one project must not stop the others
            logger.warning("Rank tracking failed for %s: %s", project_id, type(exc).__name__)
    return total


def report(org_id: str, project: Dict[str, Any], *, days: int = 30) -> Dict[str, Any]:
    from app.workspace.store import get_registry

    pid = project["project_id"]
    store = get_store()
    tracked = get_registry().list_keywords(org_id, pid, tracked_only=True)
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    by_kw: Dict[Tuple[str, str], List[sqlite3.Row]] = {}
    settings = store.settings(org_id, pid)
    for row in store.history(org_id, pid, since):
        if row["device"] == settings["device"]:  # desktop and mobile positions are not comparable
            by_kw.setdefault((row["keyword"], row["country"]), []).append(row)
    rivals = [c["hostname"] for c in project.get("competitors") or []]
    rows = []
    for k in tracked:
        hist = by_kw.get((k["keyword"], k["country"]), [])
        latest = hist[-1] if hist else None
        prev = hist[-2] if len(hist) > 1 else None
        pos = latest["position"] if latest else None
        change = None
        if latest and prev:
            a, b = prev["position"], latest["position"]
            change = (101 if a is None else a) - (101 if b is None else b) if (a is not None or b is not None) else 0
        distinct_urls = list(dict.fromkeys(h["url"] for h in hist if h["url"]))
        cannibalized = len(distinct_urls) > 1
        rows.append({
            "keyword": k["keyword"], "country": k["country"], "tags": k["tags"],
            "checked": latest is not None, "checked_at": latest["checked_at"] if latest else None,
            "position": pos, "url": latest["url"] if latest else None, "change": change,
            "best": min((h["position"] for h in hist if h["position"] is not None), default=None),
            "history": [{"at": h["checked_at"], "position": h["position"], "url": h["url"]} for h in hist],
            "features": json.loads(latest["features"]) if latest else [],
            "owned_features": json.loads(latest["owned_features"]) if latest else [],
            "ai_overview_present": bool(latest["ai_overview_present"]) if latest else None,
            "ai_overview_cited": bool(latest["ai_overview_cited"]) if latest else None,
            "competitors": json.loads(latest["competitors"]) if latest else {},
            "cannibalized": cannibalized,
            "competing_urls": distinct_urls if cannibalized else [],
        })
    checked = [r for r in rows if r["checked"]]
    if not tracked:
        status, reason = "NOT_CONFIGURED", "Track keywords from Keyword Research to start position tracking."
    elif not checked:
        status, reason = "NOT_MEASURED", settings.get("last_run_detail") or "No SERP checks have run yet."
    else:
        status, reason = "OBSERVED", None

    def visibility(positions: List[Optional[int]]) -> Optional[float]:
        return round(100 * sum(_ctr(p) for p in positions) / (len(positions) * CTR[1]), 1) if positions else None

    rival_vis = {c: visibility([r["competitors"].get(c) for r in checked]) for c in rivals}
    dist = {"top3": 0, "top10": 0, "top20": 0, "top100": 0, "not_ranking": 0}
    for r in checked:
        p = r["position"]
        key = "not_ranking" if p is None else "top3" if p <= 3 else "top10" if p <= 10 else "top20" if p <= 20 else "top100"
        dist[key] += 1
    ai_present = [r for r in checked if r["ai_overview_present"]]
    cannibalized_rows = [
        {"keyword": r["keyword"], "country": r["country"], "urls": r["competing_urls"], "current_position": r["position"]}
        for r in checked if r.get("cannibalized")
    ]
    return {
        "status": status, "reason": reason, "settings": settings, "days": days,
        "summary": {
            "tracked": len(tracked), "checked": len(checked),
            "visibility": {"value": visibility([r["position"] for r in checked]), "status": "DERIVED" if checked else "NOT_MEASURED",
                           "method": CTR_METHOD},
            "average_position": (round(sum(r["position"] for r in checked if r["position"]) /
                                       max(1, sum(1 for r in checked if r["position"])), 1)
                                 if any(r["position"] for r in checked) else None),
            "improved": sum(1 for r in checked if (r["change"] or 0) > 0),
            "declined": sum(1 for r in checked if (r["change"] or 0) < 0),
            "cannibalized_count": len(cannibalized_rows),
            "distribution": dist,
            "ai_overviews": {"present": len(ai_present), "cited": sum(1 for r in ai_present if r["ai_overview_cited"]),
                             "of_checked": len(checked)},
            "competitor_visibility": rival_vis,
        },
        "cannibalization": cannibalized_rows,
        "rows": rows, "competitors": rivals,
        "evidence": {"positions": "OBSERVED", "source": "DataForSEO live Google SERP (top 100)",
                     "scope": f"{settings['device']}, per keyword market"},
    }
