"""Keyword Strategy Builder: group keywords into pillar topics and clusters, and map them to pages.

Method (deterministic, documented in the response):

1. Keywords are normalised to content tokens (lower-case, stop words removed, light stemming).
2. Two keywords join one cluster when their token sets overlap by Jaccard ≥ ``CLUSTER_THRESHOLD``
   (average linkage), seeded from the highest-volume keyword.
3. Clusters sharing their most frequent head token form a pillar.
4. Each cluster is matched to an existing crawled page when the page's title/H1/URL tokens cover
   at least ``PAGE_MATCH_THRESHOLD`` of the cluster's head tokens; otherwise it is marked
   "create new page".

Volumes and difficulty come from the keyword rows passed in (third-party estimates).
"""
from __future__ import annotations
from app.db.compat import connect as db_connect

import re
from collections import Counter
from typing import Any, Dict, Iterable, List, Optional, Set

CLUSTER_THRESHOLD = 0.5
PAGE_MATCH_THRESHOLD = 0.6
MAX_KEYWORDS = 2000
STOP = set("a an and are as at be best by can do does for from how i in is it of on or the to top vs what when where which "
           "who why will with your you my our near me 2024 2025 2026 free online".split())


def _stem(w: str) -> str:
    for suf in ("ings", "ing", "ies", "es", "s"):
        if len(w) > len(suf) + 2 and w.endswith(suf):
            return w[: -len(suf)] + ("y" if suf == "ies" else "")
    return w


def tokens(text: str) -> Set[str]:
    return {_stem(w) for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if w not in STOP and len(w) > 1}


def _jaccard(a: Set[str], b: Set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def cluster(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    items = [(r, tokens(r["keyword"])) for r in rows if tokens(r["keyword"])]
    items.sort(key=lambda x: -(x[0].get("search_volume") or 0))
    clusters: List[Dict[str, Any]] = []
    for row, toks in items:
        best, best_score = None, 0.0
        for c in clusters:
            score = sum(_jaccard(toks, t) for t in c["_tokens"]) / len(c["_tokens"])
            if score > best_score:
                best, best_score = c, score
        if best is not None and best_score >= CLUSTER_THRESHOLD:
            best["keywords"].append(row)
            best["_tokens"].append(toks)
        else:
            clusters.append({"keywords": [row], "_tokens": [toks]})
    out = []
    for c in clusters:
        counts: Counter = Counter()
        for t in c["_tokens"]:
            counts.update(t)
        head = [w for w, _ in counts.most_common(3)]
        vols = [k.get("search_volume") or 0 for k in c["keywords"]]
        kds = [k["keyword_difficulty"] for k in c["keywords"] if isinstance(k.get("keyword_difficulty"), (int, float))]
        intents = Counter(k.get("intent") for k in c["keywords"] if k.get("intent"))
        out.append({
            "name": c["keywords"][0]["keyword"], "head_tokens": head,
            "keywords": c["keywords"], "keyword_count": len(c["keywords"]),
            "total_volume": sum(vols), "avg_difficulty": round(sum(kds) / len(kds)) if kds else None,
            "intent": intents.most_common(1)[0][0] if intents else None,
        })
    return out


def _page_index(pages: Iterable[Any]) -> List[Dict[str, Any]]:
    idx = []
    for p in pages:
        url = getattr(p, "url", None) or (p.get("url") if isinstance(p, dict) else None)
        if not url:
            continue
        title = getattr(p, "title", None) if not isinstance(p, dict) else p.get("title")
        h1 = getattr(p, "h1", None) if not isinstance(p, dict) else p.get("h1")
        text = " ".join([str(title or ""), " ".join(h1 or []), re.sub(r"[/_\-.]", " ", url.split("://")[-1].split("/", 1)[-1])])
        idx.append({"url": url, "title": title, "tokens": tokens(text)})
    return idx


def build(rows: List[Dict[str, Any]], pages: Iterable[Any] = ()) -> Dict[str, Any]:
    rows = [r for r in rows if r.get("keyword")][:MAX_KEYWORDS]
    clusters = cluster(rows)
    page_idx = _page_index(pages)
    for c in clusters:
        head = set(c["head_tokens"])
        best, score = None, 0.0
        for p in page_idx:
            s = len(head & p["tokens"]) / len(head) if head else 0.0
            if s > score:
                best, score = p, s
        c["page"] = ({"url": best["url"], "title": best["title"], "match": round(score, 2)}
                     if best and score >= PAGE_MATCH_THRESHOLD else None)
        c["recommendation"] = "optimise existing page" if c["page"] else "create new page"
    pillars: Dict[str, Dict[str, Any]] = {}
    for c in clusters:
        key = c["head_tokens"][0] if c["head_tokens"] else c["name"]
        p = pillars.setdefault(key, {"pillar": key, "clusters": [], "total_volume": 0, "keyword_count": 0})
        p["clusters"].append(c)
        p["total_volume"] += c["total_volume"]
        p["keyword_count"] += c["keyword_count"]
    ordered = sorted(pillars.values(), key=lambda p: -p["total_volume"])
    for p in ordered:
        p["clusters"].sort(key=lambda c: -c["total_volume"])
    return {
        "pillars": ordered,
        "cluster_count": len(clusters),
        "keyword_count": len(rows),
        "pages_considered": len(page_idx),
        "method": (f"Lexical clustering (token Jaccard ≥ {CLUSTER_THRESHOLD}, average linkage); pillars share a head "
                   f"token; page match when title/H1/URL cover ≥ {int(PAGE_MATCH_THRESHOLD * 100)}% of the cluster's "
                   "head tokens. SERP-overlap clustering is not used."),
    }


def _strategy_db():
    import sqlite3
    from app.workspace.store import get_registry

    conn = db_connect(get_registry().db_path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS project_keyword_strategies (
            strategy_id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            project_id TEXT NOT NULL,
            name TEXT NOT NULL,
            plan_json TEXT NOT NULL,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_proj_kw_strat ON project_keyword_strategies(org_id, project_id, created_at DESC)")
    return conn


def save_strategy(org_id: str, project_id: str, name: str, plan: Dict[str, Any], user_id: str) -> Dict[str, Any]:
    import json
    import uuid
    from datetime import datetime, timezone

    sid = f"strat_{uuid.uuid4().hex[:12]}"
    now = datetime.now(timezone.utc).isoformat()
    conn = _strategy_db()
    try:
        conn.execute(
            "INSERT INTO project_keyword_strategies (strategy_id, org_id, project_id, name, plan_json, created_by, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (sid, org_id, project_id, (name or "Keyword Strategy").strip()[:120], json.dumps(plan), user_id, now),
        )
        conn.commit()
    finally:
        conn.close()
    return {"strategy_id": sid, "project_id": project_id, "name": (name or "Keyword Strategy").strip()[:120],
            "created_by": user_id, "created_at": now, "plan": plan}


def list_strategies(org_id: str, project_id: str, limit: int = 20) -> List[Dict[str, Any]]:
    import json

    conn = _strategy_db()
    try:
        rows = conn.execute(
            "SELECT * FROM project_keyword_strategies WHERE org_id = ? AND project_id = ? ORDER BY created_at DESC LIMIT ?",
            (org_id, project_id, max(1, min(limit, 50))),
        ).fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        plan = json.loads(r["plan_json"] or "{}")
        out.append({
            "strategy_id": r["strategy_id"],
            "name": r["name"],
            "created_by": r["created_by"],
            "created_at": r["created_at"],
            "cluster_count": plan.get("cluster_count", 0),
            "keyword_count": plan.get("keyword_count", 0),
            "plan": plan,
        })
    return out

