"""SKU-level visibility and comparisons, computed from stored shopping observations.

Rates use only observations that returned an answer (OBSERVED / NO_PRODUCTS) on surfaces that can show
products. UNOBSERVABLE, FAILED and blocked observations are counted separately and never as "not shown".
Every price or position shown links back to the observation row that holds its evidence.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from statistics import mean
from typing import Any, Dict, List, Optional

from app.shopping import matching, monitor, store, surfaces

MATCHED = ("matched", "confirmed")
ANSWERED = ("OBSERVED", "NO_PRODUCTS")
DOMINANCE = 0.5


def _key(title: str) -> str:
    return " ".join(matching.tokens(title))[:120]


def _window(org: str, pid: str, days: int, surface: Optional[str] = None):
    since = monitor.recent_cutoff(days)
    obs = store.observations(org, pid, since=since, surface=surface, limit=20000)
    rows = [r for r in store.obs_products(org, pid, since=since) if not surface or r["surface"] == surface]
    return obs, rows


def _avg(xs: List[float]) -> Optional[float]:
    xs = [x for x in xs if x is not None]
    return round(mean(xs), 2) if xs else None


def _issue_flags(r: Dict[str, Any]) -> Dict[str, bool]:
    c = r.get("checks") or {}
    return {"price_incorrect": (c.get("price") or {}).get("status") == "mismatch",
            "link_incorrect": (c.get("link") or {}).get("status") in ("unapproved_merchant", "own_site_other_page", "no_link"),
            "image_missing": (c.get("image") or {}).get("status") == "missing",
            "variant_mismatch": (c.get("variant") or {}).get("status") in ("partial",),
            "availability_incorrect": (c.get("availability") or {}).get("status") == "mismatch"}


def overview(org: str, project: Dict[str, Any], days: int = 30) -> Dict[str, Any]:
    pid = project["project_id"]
    obs, rows = _window(org, pid, days)
    catalogue = store.products(org, pid)
    by_surface: Dict[str, Dict[str, Any]] = {}
    for key, s in surfaces.SURFACES.items():
        so = [o for o in obs if o["surface"] == key]
        latest = next((o for o in so if o["status"] in ANSWERED), None)
        sr = [r for r in rows if r["surface"] == key]
        answered = [o for o in so if o["status"] in ANSWERED]
        own_obs = {r["obs_id"] for r in sr if r["match_status"] in MATCHED or r["is_own_brand"]}
        by_surface[key] = {
            "name": s["name"], "observable": s["method"] is not None, "method": s["method"], "note": s["note"],
            "observations": len(so), "answered": len(answered),
            "statuses": dict(Counter(o["status"] for o in so)),
            "own_presence_rate": round(len(own_obs) / len(answered) * 100, 1) if answered else None,
            "products_displayed": len(sr), "field_status": (latest or {}).get("field_status") or (
                {f: surfaces.UNOBSERVABLE for f in surfaces.FIELDS} if s["method"] is None else {}),
        }
    matched = [r for r in rows if r["match_status"] in MATCHED]
    seen_keys = {r["matched_product_key"] for r in matched}
    flags = Counter(k for r in matched for k, v in _issue_flags(r).items() if v)
    comp = Counter(r["competitor"] for r in rows if r.get("competitor"))
    return {
        "window_days": days, "surfaces": by_surface, "fields": surfaces.FIELDS,
        "catalogue": {"active_products": len(catalogue), "groups": len({p["group_id"] for p in catalogue}),
                      "seen": len(seen_keys), "never_seen": len([p for p in catalogue if p["product_key"] not in seen_keys])},
        "rows": {"total": len(rows), "matched": len(matched), "possible": sum(r["match_status"] == "possible" for r in rows),
                 "unmatched": sum(r["match_status"] in ("unmatched", "rejected") for r in rows),
                 "competitor": sum(1 for r in rows if r.get("competitor"))},
        "issues": dict(flags), "top_competitors": [{"name": n, "rows": c} for n, c in comp.most_common(5)],
        "observations": {"total": len(obs), "answered": sum(o["status"] in ANSWERED for o in obs),
                         "unobservable": sum(o["status"] == "UNOBSERVABLE" for o in obs),
                         "failed_or_blocked": sum(o["status"] not in (*ANSWERED, "UNOBSERVABLE") for o in obs)},
        "last_run": (store.runs(org, pid, limit=1) or [None])[0],
        "prompts": len(store.prompts(org, pid)),
    }


def sku_visibility(org: str, project: Dict[str, Any], days: int = 30, surface: Optional[str] = None) -> Dict[str, Any]:
    pid = project["project_id"]
    obs, rows = _window(org, pid, days, surface)
    answered = [o for o in obs if o["status"] in ANSWERED]
    by_prod: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in rows:
        if r["match_status"] in MATCHED:
            by_prod[r["matched_product_key"]].append(r)
    out = []
    for p in store.products(org, pid):
        rs = by_prod.get(p["product_key"], [])
        flags = Counter(k for r in rs for k, v in _issue_flags(r).items() if v)
        obs_ids = {r["obs_id"] for r in rs}
        out.append({
            "product_key": p["product_key"], "title": p["title"], "sku": p["sku"], "gtin": p["gtin"], "group_id": p["group_id"],
            "variant_attrs": p["variant_attrs"], "price": p["price"], "currency": p["currency"], "image_url": p["image_url"],
            "appearances": len(rs), "observations_present": len(obs_ids),
            "appearance_rate": round(len(obs_ids) / len(answered) * 100, 1) if answered else None,
            "recommended": sum(1 for r in rs if (r.get("checks") or {}).get("recommended")),
            "avg_position": _avg([r["position"] for r in rs if r["display"] == "product_card"]),
            "surfaces": dict(Counter(r["surface"] for r in rs)),
            "last_seen": max((r["observed_at"] for r in rs), default=None),
            "issues": dict(flags), "never_appeared": not rs,
        })
    out.sort(key=lambda x: (-x["appearances"], x["title"]))
    # Which competitors dominate recommendations, per question.
    per_prompt: Dict[str, Dict[str, Any]] = {}
    for o in answered:
        e = per_prompt.setdefault(o["prompt_id"], {"prompt_id": o["prompt_id"], "prompt_text": o["prompt_text"], "answers": 0,
                                                   "own": 0, "competitors": Counter()})
        e["answers"] += 1
    for r in rows:
        e = per_prompt.get(r["prompt_id"])
        if not e or not (r.get("checks") or {}).get("recommended"):
            continue
        if r["match_status"] in MATCHED or r["is_own_brand"]:
            e["own"] += 1
        elif r.get("competitor"):
            e["competitors"][r["competitor"]] += 1
    dom = []
    for e in per_prompt.values():
        total = e["own"] + sum(e["competitors"].values())
        top = e["competitors"].most_common(1)
        dom.append({"prompt_id": e["prompt_id"], "prompt_text": e["prompt_text"], "answers": e["answers"],
                    "own_recommendations": e["own"], "competitor_recommendations": dict(e["competitors"]),
                    "dominated_by": top[0][0] if top and total and top[0][1] / total >= DOMINANCE and top[0][1] > e["own"] else None})
    return {"window_days": days, "answered_observations": len(answered), "products": out,
            "summary": {"appearing": sum(not x["never_appeared"] for x in out), "never_appeared": sum(x["never_appeared"] for x in out),
                        "with_price_issues": sum(1 for x in out if x["issues"].get("price_incorrect")),
                        "with_link_issues": sum(1 for x in out if x["issues"].get("link_incorrect")),
                        "with_missing_images": sum(1 for x in out if x["issues"].get("image_missing")),
                        "with_variant_mismatch": sum(1 for x in out if x["issues"].get("variant_mismatch"))},
            "prompts": sorted(dom, key=lambda d: (d["dominated_by"] is None, d["prompt_text"]))}


def product_detail(org: str, project: Dict[str, Any], product_key: str, days: int = 90) -> Dict[str, Any]:
    """One SKU: every appearance with its evidence, and the products shown alongside it."""
    pid = project["project_id"]
    p = store.get_product(org, pid, product_key)
    if p is None:
        raise KeyError(product_key)
    since = monitor.recent_cutoff(days)
    mine = [r for r in store.obs_products(org, pid, product_key=product_key, since=since) if r["match_status"] in MATCHED]
    obs_ids = {r["obs_id"] for r in mine}
    alongside: Dict[str, Dict[str, Any]] = {}
    for r in store.obs_products(org, pid, since=since):
        if r["obs_id"] not in obs_ids or r["matched_product_key"] == product_key:
            continue
        k = r["matched_product_key"] or _key(r["title"])
        a = alongside.setdefault(k, {"title": r["title"], "competitor": r.get("competitor"), "own": r["match_status"] in MATCHED,
                                     "times": 0, "positions": [], "prices": [], "surfaces": Counter()})
        a["times"] += 1
        a["positions"].append(r["position"])
        if r.get("price") is not None:
            a["prices"].append((r["price"], r.get("currency")))
        a["surfaces"][r["surface"]] += 1
    others = sorted(({"title": a["title"], "competitor": a["competitor"], "own": a["own"], "times": a["times"],
                      "avg_position": _avg(a["positions"]), "prices": sorted({f"{x[0]} {x[1] or ''}".strip() for x in a["prices"]})[:5],
                      "surfaces": dict(a["surfaces"])} for a in alongside.values()), key=lambda x: -x["times"])
    return {"product": p, "appearances": mine, "alongside": others[:40], "changes": store.changes(org, pid, product_key=product_key, limit=50)}


def product_comparison(org: str, project: Dict[str, Any], days: int = 30, prompt_id: Optional[str] = None) -> Dict[str, Any]:
    """Own and competitor products side by side: per product, how often and where each surface showed it."""
    pid = project["project_id"]
    obs, rows = _window(org, pid, days)
    if prompt_id:
        rows = [r for r in rows if r["prompt_id"] == prompt_id]
        obs = [o for o in obs if o["prompt_id"] == prompt_id]
    answered = {o["surface"]: 0 for o in obs}
    for o in obs:
        if o["status"] in ANSWERED:
            answered[o["surface"]] += 1
    groups: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        own = r["match_status"] in MATCHED
        k = f"own:{r['matched_product_key']}" if own else f"x:{_key(r['title'])}"
        g = groups.setdefault(k, {"title": r["title"], "own": own, "product_key": r["matched_product_key"] if own else None,
                                  "competitor": r.get("competitor"), "by_surface": defaultdict(lambda: {"times": 0, "positions": [], "prices": []}),
                                  "recommended": 0, "evidence": []})
        s = g["by_surface"][r["surface"]]
        s["times"] += 1
        if r.get("position"):
            s["positions"].append(r["position"])
        if r.get("price") is not None:
            s["prices"].append(r["price"])
        g["recommended"] += int(bool((r.get("checks") or {}).get("recommended")))
        if len(g["evidence"]) < 3:
            g["evidence"].append({"row_id": r["row_id"], "obs_id": r["obs_id"], "surface": r["surface"], "observed_at": r["observed_at"]})
    out = []
    for g in groups.values():
        total = sum(s["times"] for s in g["by_surface"].values())
        out.append({**{k: v for k, v in g.items() if k != "by_surface"}, "appearances": total,
                    "by_surface": {k: {"times": s["times"], "rate": round(s["times"] / answered[k] * 100, 1) if answered.get(k) else None,
                                       "avg_position": _avg(s["positions"]), "min_price": min(s["prices"]) if s["prices"] else None,
                                       "max_price": max(s["prices"]) if s["prices"] else None} for k, s in g["by_surface"].items()}})
    out.sort(key=lambda x: -x["appearances"])
    return {"window_days": days, "answered": answered, "products": out[:200],
            "prompts": [{"prompt_id": p["prompt_id"], "prompt_text": p["prompt_text"]} for p in store.prompts(org, pid)]}


def merchant_comparison(org: str, project: Dict[str, Any], days: int = 30) -> Dict[str, Any]:
    pid = project["project_id"]
    _, rows = _window(org, pid, days)
    merchants: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        name = r.get("merchant") or r.get("merchant_domain")
        if not name:
            continue
        m = merchants.setdefault(name.lower(), {"merchant": name, "domain": r.get("merchant_domain"), "class": r.get("merchant_class"),
                                                "rows": 0, "own_products": 0, "competitor_products": 0, "surfaces": Counter(),
                                                "price_diffs": [], "price_mismatches": 0})
        m["rows"] += 1
        m["surfaces"][r["surface"]] += 1
        if r["match_status"] in MATCHED:
            m["own_products"] += 1
            pc = (r.get("checks") or {}).get("price") or {}
            if pc.get("diff_pct") is not None:
                m["price_diffs"].append(pc["diff_pct"])
            m["price_mismatches"] += int(pc.get("status") == "mismatch")
        elif r.get("competitor"):
            m["competitor_products"] += 1
    total = sum(m["rows"] for m in merchants.values())
    out = [{**{k: v for k, v in m.items() if k != "price_diffs"}, "surfaces": dict(m["surfaces"]),
            "share": round(m["rows"] / total * 100, 1) if total else None, "avg_price_diff_pct": _avg(m["price_diffs"])}
           for m in merchants.values()]
    out.sort(key=lambda x: -x["rows"])
    no_merchant = sum(1 for r in rows if not (r.get("merchant") or r.get("merchant_domain")))
    return {"window_days": days, "merchants": out, "rows_with_merchant": total, "rows_without_merchant": no_merchant,
            "classes": dict(Counter(m["class"] for m in out))}


def competitor_intelligence(org: str, project: Dict[str, Any], days: int = 30) -> Dict[str, Any]:
    pid = project["project_id"]
    obs, rows = _window(org, pid, days)
    answered = sum(o["status"] in ANSWERED for o in obs)
    comps: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        if not r.get("competitor"):
            continue
        c = comps.setdefault(r["competitor"], {"competitor": r["competitor"], "rows": 0, "recommended": 0, "obs": set(),
                                               "products": {}, "surfaces": Counter(), "prompts": Counter()})
        c["rows"] += 1
        c["obs"].add(r["obs_id"])
        c["recommended"] += int(bool((r.get("checks") or {}).get("recommended")))
        c["surfaces"][r["surface"]] += 1
        c["prompts"][r["prompt_id"]] += 1
        pk = _key(r["title"])
        p = c["products"].setdefault(pk, {"title": r["title"], "times": 0, "positions": [], "prices": set(), "merchants": Counter(),
                                          "surfaces": Counter(), "evidence": r["row_id"]})
        p["times"] += 1
        if r.get("position"):
            p["positions"].append(r["position"])
        if r.get("price") is not None:
            p["prices"].add(f"{r['price']} {r.get('currency') or ''}".strip())
        if r.get("merchant"):
            p["merchants"][r["merchant"]] += 1
        p["surfaces"][r["surface"]] += 1
    prompts = {p["prompt_id"]: p["prompt_text"] for p in store.prompts(org, pid)}
    own_obs = {r["obs_id"] for r in rows if r["match_status"] in MATCHED or r["is_own_brand"]}
    out = []
    for c in comps.values():
        out.append({"competitor": c["competitor"], "rows": c["rows"], "recommended": c["recommended"],
                    "presence_rate": round(len(c["obs"]) / answered * 100, 1) if answered else None,
                    "surfaces": dict(c["surfaces"]),
                    "top_prompts": [{"prompt_text": prompts.get(k, k), "rows": n} for k, n in c["prompts"].most_common(5)],
                    "products": sorted(({"title": p["title"], "times": p["times"], "avg_position": _avg(p["positions"]),
                                         "prices": sorted(p["prices"])[:5], "merchants": dict(p["merchants"].most_common(3)),
                                         "surfaces": dict(p["surfaces"]), "evidence_row": p["evidence"]}
                                        for p in c["products"].values()), key=lambda x: -x["times"])[:25]})
    out.sort(key=lambda x: -x["rows"])
    return {"window_days": days, "answered_observations": answered,
            "own_presence_rate": round(len(own_obs) / answered * 100, 1) if answered else None, "competitors": out,
            "unattributed_products": sum(1 for r in rows if not r.get("competitor") and r["match_status"] not in MATCHED and not r["is_own_brand"])}


def history(org: str, project: Dict[str, Any], days: int = 90, surface: Optional[str] = None, prompt_id: Optional[str] = None) -> Dict[str, Any]:
    pid = project["project_id"]
    obs = store.observations(org, pid, since=monitor.recent_cutoff(days), surface=surface, prompt_id=prompt_id, limit=1000)
    rows = store.obs_products(org, pid, since=monitor.recent_cutoff(days))
    by_obs: Dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        by_obs[r["obs_id"]]["own" if r["match_status"] in MATCHED else ("competitor" if r.get("competitor") else "other")] += 1
    for o in obs:
        o["product_counts"] = dict(by_obs.get(o["obs_id"], {}))
        o["answer_excerpt"] = (o.pop("answer_text") or "")[:300]
    return {"observations": obs, "runs": store.runs(org, pid)}


def unmatched(org: str, project: Dict[str, Any], days: int = 90, status: str = "unmatched") -> List[Dict[str, Any]]:
    rows = store.obs_products(org, project["project_id"], since=monitor.recent_cutoff(days))
    want = {"unmatched": ("unmatched",), "possible": ("possible",), "rejected": ("rejected",)}.get(status, ("unmatched",))
    out = [r for r in rows if r["match_status"] in want]
    return [{k: r.get(k) for k in ("row_id", "obs_id", "surface", "prompt_id", "observed_at", "display", "position", "title",
                                   "brand", "price", "currency", "merchant", "url", "competitor", "is_own_brand",
                                   "matched_product_key", "match_score", "match_status")} for r in out[:500]]


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
