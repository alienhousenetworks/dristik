"""Perception aggregates over stored claims.

Rules for every number here:

* A score is the mean of the 0-100 scores of real passage claims. ``uncertain`` claims carry no
  score and are counted separately; they never pull a score toward 50.
* Every aggregate returns ``claim_ids`` (the passages behind it) so the UI can open them.
* With no scored passage the value is ``None`` / NOT_MEASURED, never 50.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any, Callable, Dict, Iterable, List, Optional

from app.ai_visibility.perception import ATTRIBUTE_LABELS, ATTRIBUTES, LABELS, OVERALL, band
from app.ai_visibility.source_metrics import _bucket

MEASURED, NOT_MEASURED = "MEASURED", "NOT_MEASURED"
MIN_REPEAT = 2          # distinct answers before a negative description counts as repeated
SHIFT_PTS = 15.0        # competitor attribute change that counts as a positioning change
LOW_SAMPLE = 3          # fewer scored passages than this are flagged as a low sample
MAX_IDS = 200


def stats(claims: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    cl = list(claims)
    scored = [c for c in cl if c["sentiment"] != "uncertain" and c["score"] is not None]
    value = round(sum(c["score"] for c in scored) / len(scored), 1) if scored else None
    dist = Counter(c["sentiment"] for c in cl)
    return {"value": value, "band": band(value), "n": len(scored), "uncertain": dist.get("uncertain", 0),
            "passages": len(cl), "answers": len({c["observation_id"] for c in cl}),
            "distribution": {k: dist.get(k, 0) for k in LABELS},
            "status": MEASURED if scored else NOT_MEASURED, "low_sample": 0 < len(scored) < LOW_SAMPLE,
            "claim_ids": [c["claim_id"] for c in cl][:MAX_IDS]}


def _evidence(c: Dict[str, Any]) -> Dict[str, Any]:
    return {k: c[k] for k in ("claim_id", "observation_id", "engine_key", "location_key", "observed_at", "entity",
                              "entity_name", "attribute", "sentiment", "score", "confidence", "passage",
                              "uncertain_reason", "tags")}


def _group(claims: Iterable[Dict[str, Any]], key: Callable[[Dict[str, Any]], Any]) -> Dict[Any, List[Dict[str, Any]]]:
    out: Dict[Any, List[Dict[str, Any]]] = defaultdict(list)
    for c in claims:
        out[key(c)].append(c)
    return out


def entities_of(competitors: List[Dict[str, Any]], brand_name: str) -> List[Dict[str, str]]:
    return [{"entity": "brand", "name": brand_name or "Your brand"}] + [
        {"entity": c["hostname"], "name": c.get("name") or c["hostname"]} for c in competitors if c.get("hostname")]


def attributes() -> List[Dict[str, str]]:
    return [{"key": OVERALL, "label": "Overall"}] + [{"key": k, "label": v[0]} for k, v in ATTRIBUTES.items()]


# ------------------------------------------------------------------------------ dashboard
def dashboard(cur: List[Dict[str, Any]], prev: List[Dict[str, Any]], obs: List[Dict[str, Any]],
              alerts_open: int) -> Dict[str, Any]:
    brand = [c for c in cur if c["entity"] == "brand"]
    overall = [c for c in brand if c["attribute"] == OVERALL]
    prev_overall = [c for c in prev if c["entity"] == "brand" and c["attribute"] == OVERALL]
    s, ps = stats(overall), stats(prev_overall)
    valid = [o for o in obs if o["status"] == "SUCCESS"]
    mentioned = [o for o in valid if o.get("brand_mentioned")]
    by_attr = _group([c for c in brand if c["attribute"] != OVERALL], lambda c: c["attribute"])
    attr_rows = [{"attribute": k, "label": ATTRIBUTE_LABELS[k], **stats(by_attr.get(k, [])),
                  "previous": stats([c for c in prev if c["entity"] == "brand" and c["attribute"] == k])["value"]}
                 for k in ATTRIBUTES]
    attr_rows.sort(key=lambda r: (-r["passages"], r["attribute"]))
    scored = [c for c in overall if c["score"] is not None and c["sentiment"] != "uncertain"]
    return {
        "overall": s,
        "previous": {"value": ps["value"], "n": ps["n"]},
        "delta": round(s["value"] - ps["value"], 1) if s["value"] is not None and ps["value"] is not None else None,
        "coverage": {"valid_answers": len(valid), "answers_mentioning_brand": len(mentioned),
                     "answers_with_brand_passages": s["answers"]},
        "attributes": attr_rows,
        "strongest_positive": [_evidence(c) for c in sorted(scored, key=lambda c: (-c["score"], -c["confidence"]))[:5]
                               if c["score"] >= 60],
        "strongest_negative": [_evidence(c) for c in sorted(scored, key=lambda c: (c["score"], -c["confidence"]))[:5]
                               if c["score"] < 40],
        "uncertain_examples": [_evidence(c) for c in overall if c["sentiment"] == "uncertain"][:5],
        "open_alerts": alerts_open,
    }


# ------------------------------------------------------------------------------ trends / history
_BY = {"engine": lambda c: c["engine_key"], "attribute": lambda c: c["attribute"], "location": lambda c: c["location_key"],
       "entity": lambda c: c["entity"]}


def trends(claims: List[Dict[str, Any]], *, granularity: str = "day", by: str = "", entity: str = "brand",
           attribute: str = OVERALL) -> Dict[str, Any]:
    if granularity not in ("day", "week", "month"):
        raise ValueError("granularity must be day, week or month")
    if by and by not in _BY:
        raise ValueError("by must be engine, attribute, location or entity")
    pool = [c for c in claims if (by == "entity" or c["entity"] == entity)
            and (by == "attribute" and c["attribute"] != OVERALL or by != "attribute" and c["attribute"] == attribute)]
    groups = _group(pool, _BY[by]) if by else {"all": pool}
    buckets = sorted({_bucket(c["observed_at"], granularity) for c in pool})
    series = []
    for key, items in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        per = _group(items, lambda c: _bucket(c["observed_at"], granularity))
        pts = []
        for b in buckets:
            st = stats(per.get(b, []))
            pts.append({"bucket": b, "value": st["value"], "n": st["n"], "uncertain": st["uncertain"],
                        "distribution": st["distribution"], "claim_ids": st["claim_ids"][:50]})
        series.append({"key": key, "label": ATTRIBUTE_LABELS.get(key, key) if by == "attribute" else key,
                       "points": pts, "total": stats(items)})
    return {"granularity": granularity, "by": by or None, "entity": entity, "attribute": attribute,
            "buckets": buckets, "series": series}


# ------------------------------------------------------------------------------ heatmap
def heatmap(claims: List[Dict[str, Any]], *, rows: str = "entity", entity: str = "brand",
            entities: Optional[List[Dict[str, str]]] = None) -> Dict[str, Any]:
    if rows not in ("entity", "engine", "location"):
        raise ValueError("rows must be entity, engine or location")
    pool = claims if rows == "entity" else [c for c in claims if c["entity"] == entity]
    grouped = _group(pool, _BY[rows])
    if rows == "entity":
        order = [e["entity"] for e in entities or []] or sorted(grouped)
        names = {e["entity"]: e["name"] for e in entities or []}
    else:
        order = sorted(grouped, key=lambda k: -len(grouped[k]))
        names = {}
    cols = [a["key"] for a in attributes()]
    out_rows = []
    for key in order:
        items = grouped.get(key, [])
        by_attr = _group(items, lambda c: c["attribute"])
        cells = {}
        for a in cols:
            st = stats(by_attr.get(a, []))
            cells[a] = {k: st[k] for k in ("value", "band", "n", "uncertain", "passages", "status", "low_sample")}
            cells[a]["claim_ids"] = st["claim_ids"][:50]
        out_rows.append({"key": key, "label": names.get(key, key), "cells": cells})
    used = [a for a in cols if any(r["cells"][a]["passages"] for r in out_rows)]
    return {"rows_by": rows, "entity": entity if rows != "entity" else None, "rows": out_rows,
            "attributes": [a for a in attributes() if a["key"] in used]}


# ------------------------------------------------------------------------------ competitor perception
def competitor_perception(claims: List[Dict[str, Any]], entities: List[Dict[str, str]]) -> Dict[str, Any]:
    by = _group(claims, lambda c: (c["entity"], c["attribute"]))
    rows = []
    for a in attributes():
        cells = {}
        for e in entities:
            st = stats(by.get((e["entity"], a["key"]), []))
            cells[e["entity"]] = {k: st[k] for k in ("value", "band", "n", "uncertain", "status", "low_sample")}
            cells[e["entity"]]["claim_ids"] = st["claim_ids"][:50]
        mine = cells["brand"]["value"]
        gaps = {k: round(mine - v["value"], 1) for k, v in cells.items()
                if k != "brand" and mine is not None and v["value"] is not None}
        if any(v["n"] or v["uncertain"] for v in cells.values()):
            rows.append({"attribute": a["key"], "label": a["label"], "cells": cells, "gap_vs": gaps})
    return {"entities": entities, "rows": rows,
            "note": "Scores are means of real passage scores; a gap is shown only where both sides were scored."}


# ------------------------------------------------------------------------------ engine comparison
def engine_comparison(claims: List[Dict[str, Any]], obs: List[Dict[str, Any]], entity: str = "brand") -> Dict[str, Any]:
    mine = [c for c in claims if c["entity"] == entity]
    by_engine = _group(mine, lambda c: c["engine_key"])
    valid = Counter(o["engine_key"] for o in obs if o["status"] == "SUCCESS")
    out = []
    for eng in sorted(set(by_engine) | set(valid)):
        items = by_engine.get(eng, [])
        overall = stats([c for c in items if c["attribute"] == OVERALL])
        attrs = []
        for k, cl in _group([c for c in items if c["attribute"] != OVERALL], lambda c: c["attribute"]).items():
            st = stats(cl)
            if st["n"]:
                attrs.append({"attribute": k, "label": ATTRIBUTE_LABELS[k], "value": st["value"], "n": st["n"],
                              "claim_ids": st["claim_ids"][:50]})
        attrs.sort(key=lambda r: -r["value"])
        out.append({"engine_key": eng, "valid_answers": valid.get(eng, 0), "overall": overall,
                    "best_attributes": attrs[:3], "worst_attributes": list(reversed(attrs[-3:])) if len(attrs) > 3 else
                    [a for a in reversed(attrs) if a["value"] < 60]})
    return {"entity": entity, "engines": out}


# ------------------------------------------------------------------------------ narratives
_PRICE = re.compile(r"(?:[$€£₹]|rs\.?\s?|inr\s?|usd\s?)\s?\d[\d,]*(?:\.\d+)?(?:\s?(?:k|lakh|crore|million))?", re.I)


def _norm(t: str) -> str:
    return re.sub(r"[\s,]", "", t.lower())


def _alert(kind: str, key: str, severity: str, title: str, detail: str, claims: List[Dict[str, Any]],
           **extra: Any) -> Dict[str, Any]:
    cl = sorted(claims, key=lambda c: c["observed_at"])
    return {"key": key, "type": kind, "severity": severity, "title": title, "detail": detail,
            "entity": cl[0]["entity"] if cl else None, "entity_name": cl[0]["entity_name"] if cl else None,
            "attribute": cl[0]["attribute"] if cl else None,
            "passages": len(cl), "answers": len({c["observation_id"] for c in cl}),
            "engines": sorted({c["engine_key"] for c in cl}), "locations": sorted({c["location_key"] for c in cl}),
            "first_seen": cl[0]["observed_at"] if cl else None, "last_seen": cl[-1]["observed_at"] if cl else None,
            "claim_ids": [c["claim_id"] for c in cl][:MAX_IDS],
            "evidence": [_evidence(c) for c in list(reversed(cl))[:5]], **extra}


_TYPE_META = {
    "pricing_criticism": ("high", "Pricing criticism", "pricing"),
    "support_complaint": ("high", "Customer-support complaints", "customer_support"),
    "trust_concern": ("critical", "Trust concerns", "trust"),
}


def narratives(cur: List[Dict[str, Any]], prev: List[Dict[str, Any]], *, rules: List[Dict[str, Any]],
               customer_pages: Optional[List[Dict[str, Any]]], statuses: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    brand = [c for c in cur if c["entity"] == "brand"]
    alerts: List[Dict[str, Any]] = []

    # 1. Tagged negative themes about the brand.
    for tag, (sev, title, _attr) in _TYPE_META.items():
        hits = [c for c in brand if tag in c["tags"] and c["sentiment"] != "uncertain"]
        if hits:
            n = len({c["observation_id"] for c in hits})
            alerts.append(_alert(tag, f"{tag}:brand", sev if n >= MIN_REPEAT else "medium", title,
                                 f"{n} answer(s) describe your brand this way.", hits))

    # 2. Repeated negative descriptions (other attributes; the themes above are not repeated here).
    covered = {"pricing", "value_for_money", "customer_support", "trust"}
    neg = [c for c in brand if c["sentiment"] == "negative" and c["attribute"] not in covered]
    for attr, cl in _group(neg, lambda c: c["attribute"]).items():
        answers = {c["observation_id"] for c in cl}
        if len(answers) >= MIN_REPEAT:
            cues = Counter(x for c in cl for x in c["cues"].get("negative", []))
            label = ATTRIBUTE_LABELS[attr]
            alerts.append(_alert("repeated_negative", f"repeated_negative:{attr}", "high" if len(answers) >= 3 else "medium",
                                 f"Repeated negative description: {label.lower()}",
                                 f"{len(answers)} answers describe your brand negatively on {label.lower()}"
                                 + (f" ({', '.join(k for k, _ in cues.most_common(3))})." if cues else "."), cl,
                                 common_terms=[k for k, _ in cues.most_common(5)]))

    # 3. Incorrect descriptions: user rules, risky factual statements, prices not on the site.
    for r in [r for r in rules if r["kind"] == "incorrect"]:
        rx = re.compile(r"(?<!\w)" + re.escape(r["phrase"]) + r"(?!\w)", re.I)
        hits = [c for c in brand if c["attribute"] == OVERALL and rx.search(c["passage"])]
        if hits:
            alerts.append(_alert("incorrect_description", f"incorrect:rule:{r['rule_id']}", "critical",
                                 f"Known incorrect description: “{r['phrase']}”",
                                 ("Correct fact: " + r["correct_fact"]) if r["correct_fact"] else
                                 "Matches a phrase you marked as incorrect.", hits, rule_id=r["rule_id"],
                                 verification="matches_user_rule"))
    risky = [c for c in brand if c["attribute"] == OVERALL and "possible_inaccuracy" in c["tags"]]
    if risky:
        alerts.append(_alert("incorrect_description", "incorrect:factual_claims", "medium",
                             "Factual claims to check",
                             "Answers state facts that are often wrong or out of date (discontinued, acquired, "
                             "no free plan, does not offer...). Check each passage; Dristik has not verified them.",
                             risky, verification="needs_review"))
    if customer_pages is not None:
        site = _norm(" ".join(f"{p.get('title', '')} {p.get('text', '')}" for p in customer_pages))
        priced = []
        for c in brand:
            if c["attribute"] != "pricing":
                continue
            amounts = [m.group(0) for m in _PRICE.finditer(c["passage"])]
            missing = [a for a in amounts if re.sub(r"[^\d.]", "", a) and _norm(re.sub(r"[^\d.,]", "", a)) not in site]
            if missing:
                priced.append((c, missing))
        if priced:
            alerts.append(_alert("incorrect_description", "incorrect:prices_not_on_site", "high",
                                 "Prices that do not appear on your site",
                                 f"AI answers quote {len({a for _, m in priced for a in m})} price figure(s) for your "
                                 f"brand that none of {len(customer_pages)} crawled pages contains: "
                                 + ", ".join(sorted({a for _, m in priced for a in m})[:6]) + ".",
                                 [c for c, _ in priced], verification="not_found_on_site"))

    # 4. Outdated narratives.
    out_hits = [c for c in brand if c["attribute"] == OVERALL and "outdated_cue" in c["tags"]]
    for r in [r for r in rules if r["kind"] == "outdated"]:
        rx = re.compile(r"(?<!\w)" + re.escape(r["phrase"]) + r"(?!\w)", re.I)
        out_hits += [c for c in brand if c["attribute"] == OVERALL and rx.search(c["passage"]) and c not in out_hits]
    if out_hits:
        alerts.append(_alert("outdated_narrative", "outdated:brand", "medium", "Possibly outdated descriptions",
                             "Answers describe your brand in the past tense, by an old name or with old dates, or use a "
                             "term you marked as outdated.", out_hits))

    # 5. New positive associations: attributes scored positive now that were not positive before.
    before = {c["attribute"] for c in prev if c["entity"] == "brand" and c["sentiment"] == "positive"}
    for attr, cl in _group([c for c in brand if c["sentiment"] == "positive" and c["attribute"] != OVERALL],
                           lambda c: c["attribute"]).items():
        if attr not in before:
            alerts.append(_alert("new_positive_association", f"new_positive:{attr}", "info",
                                 f"New positive association: {ATTRIBUTE_LABELS[attr].lower()}",
                                 "Not described positively on this attribute in the previous period.", cl))

    # 6. Competitor positioning changes.
    comp_cur = _group([c for c in cur if c["entity"] != "brand" and c["attribute"] != OVERALL],
                      lambda c: (c["entity"], c["attribute"]))
    comp_prev = _group([c for c in prev if c["entity"] != "brand" and c["attribute"] != OVERALL],
                       lambda c: (c["entity"], c["attribute"]))
    for (ent, attr), cl in comp_cur.items():
        now, then = stats(cl), stats(comp_prev.get((ent, attr), []))
        name = cl[0]["entity_name"]
        if now["n"] >= 2 and then["n"] >= 2 and abs(now["value"] - then["value"]) >= SHIFT_PTS:
            up = now["value"] > then["value"]
            alerts.append(_alert("competitor_positioning", f"competitor:{ent}:{attr}", "medium",
                                 f"{name} {'gained' if up else 'lost'} on {ATTRIBUTE_LABELS[attr].lower()}",
                                 f"{then['value']} → {now['value']} (n {then['n']} → {now['n']}).", cl,
                                 previous=then["value"], current=now["value"]))
        elif now["n"] >= 2 and then["passages"] == 0 and prev:
            alerts.append(_alert("competitor_positioning", f"competitor:{ent}:{attr}:new", "info",
                                 f"{name} newly associated with {ATTRIBUTE_LABELS[attr].lower()}",
                                 f"Described on this attribute in {now['answers']} answer(s) now, none before "
                                 f"(score {now['value']}).", cl, previous=None, current=now["value"]))

    order = {"critical": 0, "high": 1, "medium": 2, "info": 3}
    for a in alerts:
        st = statuses.get(a["key"])
        a["status"] = st["status"] if st else "open"
        a["status_detail"] = st
    alerts.sort(key=lambda a: (a["status"] != "open", order[a["severity"]], -a["answers"]))
    counts = Counter(a["type"] for a in alerts if a["status"] == "open")
    return {"alerts": alerts, "open": sum(1 for a in alerts if a["status"] == "open"), "counts_by_type": dict(counts),
            "customer_pages_checked": None if customer_pages is None else len(customer_pages),
            "thresholds": {"repeated_min_answers": MIN_REPEAT, "competitor_shift_pts": SHIFT_PTS}}
