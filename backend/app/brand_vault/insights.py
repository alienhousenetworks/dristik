"""FactCheck dashboard, contradiction / outdated alerts, and the brand overview."""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any, Dict, List

from app.brand_vault import facts
from app.brand_vault.factcheck import STATUSES

CHECKABLE = ("VERIFIED", "CONTRADICTED", "OUTDATED", "PARTIALLY_SUPPORTED")


def _rate(n: int, d: int) -> Dict[str, Any]:
    return {"value": round(n / d * 100, 1) if d else None, "numerator": n, "denominator": d,
            "status": "MEASURED" if d else "NOT_MEASURED"}


def dashboard(results: List[Dict[str, Any]], claims_by_id: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    st = Counter(r["status"] for r in results)
    checkable = sum(st[s] for s in CHECKABLE)
    by_engine: Dict[str, Counter] = defaultdict(Counter)
    for r in results:
        by_engine[r["engine_key"]][r["status"]] += 1
    issues = Counter(r["issue_type"] for r in results if r["issue_type"])
    contested = Counter(cid for r in results if r["status"] in ("CONTRADICTED", "OUTDATED") for cid in r["claim_ids"][:1])
    return {
        "results": len(results), "answers_checked": len({r["observation_id"] for r in results}),
        "statuses": {s: st.get(s, 0) for s in STATUSES},
        "accuracy": _rate(st["VERIFIED"], checkable),
        "error_rate": _rate(st["CONTRADICTED"] + st["OUTDATED"], checkable),
        "unverifiable_share": _rate(st["UNVERIFIABLE"], len([r for r in results if r["status"] != "OMITTED"])),
        "accuracy_basis": "VERIFIED among statements that approved claims can judge (verified, contradicted, outdated, "
                          "partly supported). UNVERIFIABLE statements are excluded: missing evidence is not an error.",
        "issues": [{"issue_type": k, "label": facts.ISSUE_LABELS.get(k, k), "count": v} for k, v in issues.most_common()],
        "engines": [{"engine_key": e, "statuses": dict(c), "accuracy": _rate(c["VERIFIED"], sum(c[s] for s in CHECKABLE))}
                    for e, c in sorted(by_engine.items())],
        "most_contested_claims": [{"claim_id": cid, "subject": claims_by_id.get(cid, {}).get("subject"),
                                   "statement": claims_by_id.get(cid, {}).get("statement"), "results": n}
                                  for cid, n in contested.most_common(8)],
        "recent_problems": [r for r in results if r["status"] in ("CONTRADICTED", "OUTDATED", "IMPERSONATION_RISK")][:10],
    }


def alerts(results: List[Dict[str, Any]], status: str, statuses: Dict[str, Dict[str, Any]],
           claims_by_id: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in results:
        if r["status"] != status:
            continue
        values = ",".join(sorted({v["norm"] for v in r["ai_values"] if v.get("outcome") in ("conflict", "outdated")}))
        key = f"{status}:{r['issue_type']}:{(r['claim_ids'] or ['-'])[0]}:{values or r['statement'] or ''}"[:300]
        groups[key].append(r)
    out = []
    for key, rs in groups.items():
        rs.sort(key=lambda r: r["observed_at"], reverse=True)
        claim = claims_by_id.get((rs[0]["claim_ids"] or [None])[0] or "", {})
        answers = len({r["observation_id"] for r in rs})
        sev = "critical" if rs[0]["issue_type"] in ("incorrect_pricing", "incorrect_certification", "false_partnership",
                                                     "impersonation") or answers >= 3 else "high" if answers >= 2 else "medium"
        st = statuses.get(key)
        out.append({"key": key, "status_type": status, "issue_type": rs[0]["issue_type"],
                    "issue_label": facts.ISSUE_LABELS.get(rs[0]["issue_type"] or "", rs[0]["issue_type"]),
                    "severity": sev, "claim": {k: claim.get(k) for k in ("claim_id", "subject", "statement", "value",
                                                                         "status", "version")} if claim else None,
                    "ai_values": [v for v in rs[0]["ai_values"] if v.get("outcome") in ("conflict", "outdated")],
                    "explanation": rs[0]["explanation"], "answers": answers,
                    "engines": sorted({r["engine_key"] for r in rs}), "first_seen": rs[-1]["observed_at"],
                    "last_seen": rs[0]["observed_at"], "results": rs[:10],
                    "status": st["status"] if st else "open", "status_detail": st})
    order = {"critical": 0, "high": 1, "medium": 2}
    out.sort(key=lambda a: (a["status"] not in ("open",), order[a["severity"]], -a["answers"]))
    return {"alerts": out, "open": sum(1 for a in out if a["status"] == "open")}


def overview(profile_view: Dict[str, Any], claims: List[Dict[str, Any]], docs: List[Dict[str, Any]],
             fc: Dict[str, Any], candidates: List[Dict[str, Any]], access: List[Dict[str, Any]]) -> Dict[str, Any]:
    st = Counter(c["status"] for c in claims)
    approved = [c for c in claims if c["status"] == "approved"]
    by_cat = Counter(c["category"] for c in approved)
    validity = Counter(c["validity"] for c in approved)
    return {
        "profile": {"approved_version": (profile_view["approved"] or {}).get("version"),
                    "approved_at": (profile_view["approved"] or {}).get("approved_at"),
                    "draft_pending": profile_view["draft"] is not None},
        "claims": {"by_status": {s: st.get(s, 0) for s in ("proposed", "approved", "rejected", "superseded", "retired")},
                   "approved_by_category": {k: by_cat.get(k, 0) for k in facts.CATEGORIES},
                   "validity": dict(validity),
                   "awaiting_review": st.get("proposed", 0),
                   "review_overdue": validity.get("review_overdue", 0), "expired": validity.get("expired", 0)},
        "documents": {"count": len(docs), "chunks": sum(d["chunks"] for d in docs),
                      "claims_proposed": sum(d["claims_proposed"] for d in docs),
                      "embeddings": dict(Counter(d["embeddings"] for d in docs))},
        "factcheck": {k: fc[k] for k in ("answers_checked", "statuses", "accuracy", "error_rate")},
        "impersonation": {"candidates": len(candidates),
                          "high": sum(1 for c in candidates if c["risk"] == "high" and c["review_status"] in ("open", "confirmed")),
                          "medium": sum(1 for c in candidates if c["risk"] == "medium" and c["review_status"] in ("open", "confirmed")),
                          "unchecked": sum(1 for c in candidates if c["checked_at"] is None)},
        "consumers": dict(Counter(a["consumer"] for a in access)),
    }
