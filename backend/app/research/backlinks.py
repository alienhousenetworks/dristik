"""Backlinks: inventory, referring domains, anchors, gap and audit (DataForSEO Backlinks index).

All figures come from a third-party link index (``ESTIMATED_THIRD_PARTY``): an index sees a
sample of the web, so counts are estimates and differ between providers.

Audit flags are rule-based and every flag names its rule. A flag is a reason to review a domain,
not a verdict; nothing is disavowed unless a person marks it. The disavow file is generated
only from explicit "disavow" decisions, in Google's documented format, and is never uploaded
automatically (Google offers no API for it).
"""
from __future__ import annotations

import re
import sqlite3
from app.db.compat import connect as db_connect
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.research import client
from app.workspace.hostnames import normalize_hostname

MAX_COMPETITORS = 4
DECISIONS = ("keep", "disavow", "review")
SUSPICIOUS_TLDS = {"xyz", "top", "loan", "click", "gq", "tk", "ml", "cf", "ga", "work", "icu", "buzz", "rest", "cyou", "monster"}
GENERIC_ANCHORS = {"click here", "here", "website", "read more", "this", "link", "visit", "visit site", "more", "source",
                   "learn more", "this site", "homepage", "home", "web", "site", "url", ""}
RULES = {
    "spam_high": ("high", "Link index spam score ≥ 60"),
    "spam_moderate": ("medium", "Link index spam score 30–59"),
    "suspicious_tld": ("medium", "Top-level domain commonly used for low-quality sites"),
    "sitewide": ("low", "≥ 200 links from one domain (sitewide/footer pattern)"),
    "low_authority_many_links": ("medium", "Domain rank < 50 with ≥ 50 links to you"),
    "nofollow_only": ("info", "All links from this domain are nofollow"),
}
SEVERITY = {"high": 3, "medium": 2, "low": 1, "info": 0}


def _num(v: Any) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) else None


def _int(v: Any) -> Optional[int]:
    return int(v) if isinstance(v, (int, float)) else None


def _target(domain: str) -> str:
    return normalize_hostname(domain)


# ------------------------------------------------------------------ inventory
def summary(org_id: str, domain: str, *, refresh: bool = False, cache_only: bool = False) -> Dict[str, Any]:
    target = _target(domain)
    res = client.call(org_id, "/v3/backlinks/summary/live",
                      [{"target": target, "include_subdomains": True, "backlinks_status_type": "live"}], refresh=refresh,
                      cache_only=cache_only)
    meta = client.envelope_meta(res, "DataForSEO Backlinks summary (live links)")
    blocks = res.get("result") or []
    row = blocks[0] if blocks and isinstance(blocks[0], dict) else None
    if res["status"] == "ESTIMATED" and not row:
        meta.update(status="UNAVAILABLE", evidence_class="NONE", reason="The link index has no data for this domain.")
    metrics = None
    if row:
        attrs = row.get("referring_links_attributes") or {}
        total = _int(row.get("backlinks"))
        nofollow = _int(attrs.get("nofollow"))
        metrics = {
            "backlinks": total,
            "referring_domains": _int(row.get("referring_domains")),
            "referring_main_domains": _int(row.get("referring_main_domains")),
            "referring_ips": _int(row.get("referring_ips")),
            "referring_subnets": _int(row.get("referring_subnets")),
            "domain_rank": _int(row.get("rank")),
            "broken_backlinks": _int(row.get("broken_backlinks")),
            "broken_pages": _int(row.get("broken_pages")),
            "spam_score": _int(row.get("backlinks_spam_score")),
            "dofollow_share": (round(1 - nofollow / total, 3) if total and nofollow is not None else None),
            "first_seen": row.get("first_seen"),
            "top_tlds": sorted(({"tld": k, "count": v} for k, v in (row.get("referring_links_tld") or {}).items()
                                if isinstance(v, (int, float))), key=lambda x: -x["count"])[:10],
            "link_types": row.get("referring_links_types") or {},
        }
    return {"domain": target, **meta, "metrics": metrics,
            "note": "Domain rank is DataForSEO's 0–1000 link-graph rank, not Google's ranking."}


def backlinks(org_id: str, domain: str, *, mode: str = "one_per_domain", dofollow_only: bool = False,
              status: str = "live", limit: int = 100, offset: int = 0, refresh: bool = False) -> Dict[str, Any]:
    target = _target(domain)
    if mode not in ("as_is", "one_per_domain", "one_per_anchor"):
        raise ValueError("mode must be as_is, one_per_domain or one_per_anchor.")
    if status not in ("live", "new", "lost", "all"):
        raise ValueError("status must be live, new, lost or all.")
    filters: List[Any] = []
    if dofollow_only:
        filters.append(["dofollow", "=", True])
    if status == "new":
        filters += (["and"] if filters else []) + [["is_new", "=", True]]
    elif status == "lost":
        filters += (["and"] if filters else []) + [["is_lost", "=", True]]
    body: Dict[str, Any] = {"target": target, "mode": mode, "limit": max(1, min(int(limit), 1000)),
                            "offset": max(0, min(int(offset), 20000)), "include_subdomains": True,
                            "backlinks_status_type": "all" if status in ("lost", "all") else "live",
                            "order_by": ["domain_from_rank,desc"]}
    if filters:
        body["filters"] = filters
    res = client.call(org_id, "/v3/backlinks/backlinks/live", [body], refresh=refresh)
    rows = [{
        "url_from": i.get("url_from"), "domain_from": i.get("domain_from"), "url_to": i.get("url_to"),
        "anchor": i.get("anchor"), "dofollow": bool(i.get("dofollow")), "type": i.get("item_type"),
        "domain_rank": _int(i.get("domain_from_rank")), "page_rank": _int(i.get("page_from_rank") or i.get("rank")),
        "spam_score": _int(i.get("backlink_spam_score")), "first_seen": i.get("first_seen"), "last_seen": i.get("last_seen"),
        "is_new": bool(i.get("is_new")), "is_lost": bool(i.get("is_lost")), "is_broken": bool(i.get("is_broken")),
        "url_to_status": _int(i.get("url_to_status_code")),
    } for i in client.first_items(res)]
    blocks = res.get("result") or []
    total = blocks[0].get("total_count") if blocks and isinstance(blocks[0], dict) else None
    return {"domain": target, **client.envelope_meta(res, "DataForSEO Backlinks backlinks"), "rows": rows,
            "total_count": total, "offset": body["offset"], "limit": body["limit"]}


def _ref_domain_row(i: Dict[str, Any]) -> Dict[str, Any]:
    attrs = i.get("referring_links_attributes") or {}
    links = _int(i.get("backlinks"))
    nofollow = _int(attrs.get("nofollow"))
    return {"domain": str(i.get("domain") or "").lower(), "domain_rank": _int(i.get("rank")), "backlinks": links,
            "referring_pages": _int(i.get("referring_pages")), "spam_score": _int(i.get("backlinks_spam_score")),
            "first_seen": i.get("first_seen"), "lost_date": i.get("lost_date"),
            "nofollow_only": bool(links and nofollow is not None and nofollow >= links)}


def referring_domains(org_id: str, domain: str, *, limit: int = 100, offset: int = 0, order: str = "rank",
                      refresh: bool = False) -> Dict[str, Any]:
    target = _target(domain)
    order_by = {"rank": "rank,desc", "backlinks": "backlinks,desc", "first_seen": "first_seen,desc",
                "spam": "backlinks_spam_score,desc"}.get(order)
    if order_by is None:
        raise ValueError("order must be rank, backlinks, first_seen or spam.")
    res = client.call(org_id, "/v3/backlinks/referring_domains/live",
                      [{"target": target, "limit": max(1, min(int(limit), 1000)), "offset": max(0, min(int(offset), 20000)),
                        "include_subdomains": True, "order_by": [order_by]}], refresh=refresh)
    rows = [_ref_domain_row(i) for i in client.first_items(res) if i.get("domain")]
    blocks = res.get("result") or []
    total = blocks[0].get("total_count") if blocks and isinstance(blocks[0], dict) else None
    return {"domain": target, **client.envelope_meta(res, "DataForSEO Backlinks referring_domains"), "rows": rows,
            "total_count": total}


def anchors(org_id: str, domain: str, *, limit: int = 100, refresh: bool = False) -> Dict[str, Any]:
    target = _target(domain)
    res = client.call(org_id, "/v3/backlinks/anchors/live",
                      [{"target": target, "limit": max(1, min(int(limit), 1000)), "include_subdomains": True,
                        "order_by": ["referring_domains,desc"]}], refresh=refresh)
    rows = [{"anchor": i.get("anchor") or "", "backlinks": _int(i.get("backlinks")),
             "referring_domains": _int(i.get("referring_domains")), "first_seen": i.get("first_seen")}
            for i in client.first_items(res)]
    return {"domain": target, **client.envelope_meta(res, "DataForSEO Backlinks anchors"), "rows": rows}


# ------------------------------------------------------------------ gap
def gap(org_id: str, domain: str, competitors: List[str], *, limit: int = 1000, refresh: bool = False) -> Dict[str, Any]:
    """Referring domains that link to competitors but not to you (link-building prospects)."""
    you = _target(domain)
    rivals: List[str] = []
    for c in competitors:
        h = _target(c)
        if h != you and h not in rivals:
            rivals.append(h)
    if not rivals:
        raise ValueError("Add at least one competitor domain.")
    if len(rivals) > MAX_COMPETITORS:
        raise ValueError(f"Compare at most {MAX_COMPETITORS} competitors at once.")
    limit = max(100, min(int(limit), 1000))
    data = {d: referring_domains(org_id, d, limit=limit, refresh=refresh) for d in [you, *rivals]}
    if data[you]["status"] != "ESTIMATED":
        m = data[you]
        return {"status": m["status"], "reason": m["reason"], "action": m.get("action"), "domains": [you, *rivals],
                "prospects": [], "counts": {}}
    ok = [r for r in rivals if data[r]["status"] == "ESTIMATED"]
    mine = {r["domain"] for r in data[you]["rows"]}
    prospects: Dict[str, Dict[str, Any]] = {}
    for r in ok:
        for row in data[r]["rows"]:
            d = row["domain"]
            if not d or d in mine or d == you or d in rivals:
                continue
            p = prospects.setdefault(d, {"domain": d, "domain_rank": row["domain_rank"], "spam_score": row["spam_score"],
                                         "links_to": {}, "competitor_count": 0})
            p["links_to"][r] = row["backlinks"]
            p["competitor_count"] += 1
            if (row["domain_rank"] or 0) > (p["domain_rank"] or 0):
                p["domain_rank"] = row["domain_rank"]
    ranked = sorted(prospects.values(), key=lambda p: (-p["competitor_count"], -(p["domain_rank"] or 0)))
    shared = len(mine & set().union(*({row["domain"] for row in data[r]["rows"]} for r in ok))) if ok else 0
    truncated = [d for d, v in data.items() if v.get("total_count") and v["total_count"] > limit]
    return {
        "status": "ESTIMATED", "reason": None, "evidence_class": "ESTIMATED_THIRD_PARTY",
        "method": f"DataForSEO referring_domains, top {limit} by domain rank per site", "domains": [you, *rivals],
        "counts": {"prospects": len(ranked), "linking_to_all_competitors": sum(1 for p in ranked if p["competitor_count"] == len(ok)),
                   "shared_with_you": shared,
                   "referring_domains": {d: v.get("total_count") for d, v in data.items()}},
        "prospects": ranked[:1000],
        "skipped_competitors": {d: data[d]["reason"] for d in rivals if d not in ok},
        "notes": [f"Only the top {limit} referring domains per site were compared: " + ", ".join(truncated) + "."] if truncated else [],
    }


# ------------------------------------------------------------------ audit + disavow
def _flags(row: Dict[str, Any]) -> List[str]:
    out = []
    spam = row.get("spam_score")
    if spam is not None and spam >= 60:
        out.append("spam_high")
    elif spam is not None and spam >= 30:
        out.append("spam_moderate")
    if row["domain"].rsplit(".", 1)[-1] in SUSPICIOUS_TLDS:
        out.append("suspicious_tld")
    if (row.get("backlinks") or 0) >= 200:
        out.append("sitewide")
    if row.get("domain_rank") is not None and row["domain_rank"] < 50 and (row.get("backlinks") or 0) >= 50:
        out.append("low_authority_many_links")
    if row.get("nofollow_only"):
        out.append("nofollow_only")
    return out


def classify_anchor(anchor: str, brand_terms: List[str], money: set) -> str:
    a = re.sub(r"\s+", " ", (anchor or "").strip().lower())
    if a in GENERIC_ANCHORS:
        return "generic" if a else "empty"
    if re.match(r"^(https?://|www\.)", a) or re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}(/\S*)?", a):
        return "url"
    if any(t and t in a for t in brand_terms):
        return "branded"
    if a in money:
        return "exact_match"
    if any(m in a for m in money if len(m) > 3):
        return "partial_match"
    return "other"


class DecisionStore:
    def __init__(self, db_path: str):
        self.db_path = db_path
        with self._conn() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS project_backlink_decisions (
                org_id TEXT NOT NULL, project_id TEXT NOT NULL, domain TEXT NOT NULL, decision TEXT NOT NULL,
                note TEXT, decided_by TEXT, decided_at TEXT NOT NULL, PRIMARY KEY (org_id, project_id, domain))""")

    def _conn(self):
        conn = db_connect(self.db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        return conn

    def all(self, org_id: str, project_id: str) -> Dict[str, Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM project_backlink_decisions WHERE org_id = ? AND project_id = ?",
                                (org_id, project_id)).fetchall()
        return {r["domain"]: {"decision": r["decision"], "note": r["note"], "decided_by": r["decided_by"],
                              "decided_at": r["decided_at"]} for r in rows}

    def set(self, org_id: str, project_id: str, domains: List[str], decision: Optional[str], note: Optional[str],
            actor: Optional[str]) -> Dict[str, Dict[str, Any]]:
        if decision is not None and decision not in DECISIONS:
            raise ValueError(f"decision must be one of {DECISIONS} or null to clear.")
        clean = sorted({_target(d) for d in domains})
        now = datetime.now(timezone.utc).isoformat()
        with self._conn() as conn:
            for d in clean:
                if decision is None:
                    conn.execute("DELETE FROM project_backlink_decisions WHERE org_id = ? AND project_id = ? AND domain = ?",
                                 (org_id, project_id, d))
                else:
                    conn.execute("INSERT INTO project_backlink_decisions VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(org_id, "
                                 "project_id, domain) DO UPDATE SET decision = excluded.decision, note = excluded.note, "
                                 "decided_by = excluded.decided_by, decided_at = excluded.decided_at",
                                 (org_id, project_id, d, decision, (note or "")[:500] or None, actor, now))
        return self.all(org_id, project_id)


def decision_store() -> DecisionStore:
    from app.workspace.store import get_registry

    return DecisionStore(get_registry().db_path)


def audit(org_id: str, project: Dict[str, Any], *, refresh: bool = False) -> Dict[str, Any]:
    from app.workspace.store import get_registry

    target = project["primary_domain"]
    refs = referring_domains(org_id, target, limit=1000, order="spam", refresh=refresh)
    if refs["status"] != "ESTIMATED":
        return {"status": refs["status"], "reason": refs["reason"], "action": refs.get("action"), "domains": [],
                "summary": None, "anchors": None}
    decisions = decision_store().all(org_id, project["project_id"])
    rows = []
    for r in refs["rows"]:
        flags = _flags(r)
        sev = max((RULES[f][0] for f in flags), key=lambda s: SEVERITY[s], default="none")
        rows.append({**r, "flags": [{"rule": f, "severity": RULES[f][0], "description": RULES[f][1]} for f in flags],
                     "risk": sev, "decision": decisions.get(r["domain"])})
    rows.sort(key=lambda r: (-SEVERITY.get(r["risk"], -1), -(r["spam_score"] or 0)))

    brand = project.get("brand") or {}
    label = target.split(".")[0]
    brand_terms = [t.lower() for t in [brand.get("brand_name") or "", *(brand.get("aliases") or []), label] if t]
    money = {k["keyword"] for k in get_registry().list_keywords(org_id, project["project_id"])}
    anc = anchors(org_id, target, limit=500, refresh=refresh)
    anchor_profile: Optional[Dict[str, Any]] = None
    if anc["status"] == "ESTIMATED":
        buckets: Dict[str, int] = {}
        for a in anc["rows"]:
            kind = classify_anchor(a["anchor"], brand_terms, money)
            buckets[kind] = buckets.get(kind, 0) + (a["referring_domains"] or 0)
        total = sum(buckets.values()) or 0
        exact = buckets.get("exact_match", 0) / total if total else None
        anchor_profile = {
            "distribution": {k: {"referring_domains": v, "share": round(v / total, 3) if total else None} for k, v in buckets.items()},
            "exact_match_share": round(exact, 3) if exact is not None else None,
            "warning": ("Exact-match commercial anchors exceed 10% of referring domains — a pattern search engines may "
                        "treat as manipulative.") if exact is not None and exact > 0.10 else None,
            "method": "Anchors classified as branded (brand/aliases/domain label), URL, generic, exact/partial match "
                      "(your saved keywords) or other; weighted by referring domains.",
        }
    counts = {s: sum(1 for r in rows if r["risk"] == s) for s in ("high", "medium", "low", "info", "none")}
    reviewed = sum(1 for r in rows if r["decision"])
    return {
        "status": "ESTIMATED", "reason": None, "evidence_class": "ESTIMATED_THIRD_PARTY",
        "method": "Rule-based flags over DataForSEO referring domains (top 1000 by spam score). Flags mean review, not disavow.",
        "rules": [{"rule": k, "severity": v[0], "description": v[1]} for k, v in RULES.items()],
        "summary": {"referring_domains_analysed": len(rows), "total_referring_domains": refs["total_count"],
                    "risk_counts": counts, "reviewed": reviewed,
                    "disavowed": sum(1 for r in rows if (r["decision"] or {}).get("decision") == "disavow")},
        "domains": rows, "anchors": anchor_profile, "fetched_at": refs.get("fetched_at"),
    }


def disavow_file(org_id: str, project: Dict[str, Any]) -> str:
    decisions = decision_store().all(org_id, project["project_id"])
    disavowed = sorted(d for d, v in decisions.items() if v["decision"] == "disavow")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines = [f"# Disavow file for {project['primary_domain']}", f"# Generated by Dristik on {now}",
             f"# {len(disavowed)} domains, each reviewed and marked 'disavow' by a person.",
             "# Upload manually in Google Search Console > Disavow links. Review before uploading."]
    for d in disavowed:
        note = (decisions[d].get("note") or "").replace("\n", " ").strip()
        if note:
            lines.append(f"# {note}")
        lines.append(f"domain:{d}")
    return "\n".join(lines) + "\n"
