"""Citation and source analytics over stored per-source rows (``ai_visibility_citations``).

Every number is computed from stored rows and can be traced to observation IDs. Categories use the
domain's *current* classification (manual corrections apply to history too); the category recorded
at observation time stays on each row for audit. Rates carry numerator and denominator; when a
denominator is zero the value is ``None`` (not measured), never 0%.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from app.ai_visibility.metrics import mean, rate
from app.ai_visibility.store import CITED_STATES
from app.source_intel.domains import CATEGORIES

SOURCE_CLASSES = ("EDITORIAL", "UGC", "REFERENCE")


def category_of(row: Dict[str, Any], classes: Dict[str, Dict[str, Any]]) -> str:
    c = classes.get(row["domain"])
    return (c or {}).get("category") or row.get("category_at_observation") or "UNKNOWN"


def is_cited(row: Dict[str, Any]) -> bool:
    return row["state"] in CITED_STATES


def _slot(row: Dict[str, Any]) -> Tuple[str, str, str]:
    return row["prompt_id"], row["engine_key"], row["location_key"]


def _by_obs(rows: Iterable[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    out: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in rows:
        out[r["observation_id"]].append(r)
    return out


def _brand_present(rows: List[Dict[str, Any]], classes: Dict[str, Dict[str, Any]]) -> bool:
    """The brand appears in an answer when it is mentioned, or an owned source is cited."""
    return any(r.get("brand_mentioned") or r.get("brand_cited") for r in rows) or any(
        is_cited(r) and category_of(r, classes) == "OWNED" for r in rows)


def _competitors_present(rows: List[Dict[str, Any]]) -> set:
    present: set = set()
    for r in rows:
        present.update(r.get("competitors_mentioned") or [])
        present.update(r.get("competitors_cited") or [])
        if r.get("competitor_host") and is_cited(r):
            present.add(r["competitor_host"])
    return present


# ------------------------------------------------------------------------------ dashboard
def domain_stats(rows: List[Dict[str, Any]], classes: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    agg: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        d = agg.setdefault(r["domain"], {"domain": r["domain"], "cited": 0, "retrieved_only": 0, "answers": set(),
                                         "prompts": set(), "engines": set(), "positions": [], "first": 0,
                                         "influence": 0.0, "urls": set(), "last_observation_id": r["observation_id"],
                                         "last_seen": r["observed_at"]})
        if is_cited(r):
            d["cited"] += 1
            d["answers"].add(r["observation_id"])
            d["prompts"].add(r["prompt_id"])
            d["engines"].add(r["engine_key"])
            d["urls"].add(r["canonical_url"])
            if r.get("position"):
                d["positions"].append(r["position"])
                d["first"] += int(r["position"] == 1)
                d["influence"] += 1.0 / r["position"]
            else:
                d["influence"] += 0.5
        elif r["state"] == "retrieved_only":
            d["retrieved_only"] += 1
        if r["observed_at"] > d["last_seen"]:
            d["last_seen"], d["last_observation_id"] = r["observed_at"], r["observation_id"]
    out = []
    for d in agg.values():
        c = classes.get(d["domain"]) or {}
        out.append({
            "domain": d["domain"], "category": c.get("category") or "UNKNOWN", "method": c.get("method"),
            "confidence": c.get("confidence"), "needs_review": c.get("needs_review"),
            "cited": d["cited"], "retrieved_only": d["retrieved_only"], "answers": len(d["answers"]),
            "prompts": len(d["prompts"]), "engines": sorted(d["engines"]), "urls": len(d["urls"]),
            "avg_position": mean(d["positions"])["value"], "first_position": d["first"],
            "influence_score": round(d["influence"] * (1 + 0.1 * (len(d["prompts"]) - 1)) if d["prompts"] else 0.0, 2),
            "last_seen": d["last_seen"], "last_observation_id": d["last_observation_id"],
        })
    out.sort(key=lambda x: (-x["influence_score"], -x["cited"], x["domain"]))
    return out


def url_stats(rows: List[Dict[str, Any]], classes: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    agg: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        if not is_cited(r):
            continue
        u = agg.setdefault(r["canonical_url"], {"canonical_url": r["canonical_url"], "url": r["url"], "domain": r["domain"],
                                                "title": r.get("title") or "", "citations": 0, "answers": set(),
                                                "prompts": set(), "engines": set(), "positions": [],
                                                "last_observation_id": r["observation_id"], "last_seen": r["observed_at"]})
        u["citations"] += 1
        u["answers"].add(r["observation_id"])
        u["prompts"].add(r["prompt_id"])
        u["engines"].add(r["engine_key"])
        u["title"] = u["title"] or r.get("title") or ""
        if r.get("position"):
            u["positions"].append(r["position"])
        if r["observed_at"] > u["last_seen"]:
            u["last_seen"], u["last_observation_id"] = r["observed_at"], r["observation_id"]
    out = [{**{k: v for k, v in u.items() if k not in ("answers", "prompts", "engines", "positions")},
            "category": category_of({"domain": u["domain"]}, classes), "answers": len(u["answers"]),
            "prompts": len(u["prompts"]), "engines": sorted(u["engines"]), "avg_position": mean(u["positions"])["value"]}
           for u in agg.values()]
    out.sort(key=lambda x: (-x["citations"], x["avg_position"] or 99, x["canonical_url"]))
    return out


def dashboard(rows: List[Dict[str, Any]], prev_rows: List[Dict[str, Any]], classes: Dict[str, Dict[str, Any]],
              valid_answers: int, competitors: Sequence[Dict[str, Any]], *, limit: int = 50) -> Dict[str, Any]:
    cited = [r for r in rows if is_cited(r)]
    retrieved = [r for r in rows if r["state"] == "retrieved_only"]
    dist = Counter(category_of(r, classes) for r in cited)
    rdist = Counter(category_of(r, classes) for r in retrieved)
    by_obs = _by_obs(rows)
    telemetry = sum(1 for rs in by_obs.values() if any(r["retrieval_telemetry"] == "exposed" for r in rs))
    cur_domains = {r["domain"] for r in cited}
    prev_domains = {r["domain"] for r in prev_rows if is_cited(r)}
    cur_urls = {r["canonical_url"] for r in cited}
    prev_urls = {r["canonical_url"] for r in prev_rows if is_cited(r)}
    dstats = domain_stats(rows, classes)
    dmap = {d["domain"]: d for d in dstats}
    return {
        "totals": {"valid_answers": valid_answers, "answers_with_citations": len({r["observation_id"] for r in cited}),
                   "citations": len(cited), "retrieved_only": len(retrieved), "domains": len(cur_domains),
                   "urls": len(cur_urls), "legacy_rows": sum(1 for r in rows if r["provenance"] != "provider_structured")},
        "retrieval_telemetry_coverage": rate(telemetry, len(by_obs)),
        "category_distribution": [{"category": c, "citations": dist.get(c, 0), "share": rate(dist.get(c, 0), len(cited)),
                                   "retrieved_only": rdist.get(c, 0)} for c in CATEGORIES],
        "shares": {f"{c.lower()}_share": rate(dist.get(c, 0), len(cited)) for c in CATEGORIES},
        "influential_domains": dstats[:limit],
        "influence_formula": "Sum over citations of 1/position (0.5 when the engine exposes no position), "
                             "times 1 + 0.1 per additional prompt the domain is cited for.",
        "top_urls": url_stats(rows, classes)[:limit],
        "new_sources": {"domains": sorted(cur_domains - prev_domains)[:limit], "urls": sorted(cur_urls - prev_urls)[:limit],
                        "domain_rows": [dmap[d] for d in sorted(cur_domains - prev_domains)[:limit] if d in dmap]},
        "lost_sources": {"domains": sorted(prev_domains - cur_domains)[:limit], "urls": sorted(prev_urls - cur_urls)[:limit]},
        "competitor_exclusive": competitor_exclusive(rows, classes, competitors, limit=limit),
        "editorial_opportunities": editorial_opportunities(rows, classes, limit=limit),
    }


def competitor_exclusive(rows: List[Dict[str, Any]], classes: Dict[str, Dict[str, Any]],
                         competitors: Sequence[Dict[str, Any]], *, limit: int = 50) -> List[Dict[str, Any]]:
    """Per competitor: third-party sources cited in answers where the competitor appears and the
    brand does not, and never cited in any answer where the brand appears."""
    by_obs = _by_obs(rows)
    with_brand: set = set()
    for rs in by_obs.values():
        if _brand_present(rs, classes):
            with_brand.update(r["domain"] for r in rs if is_cited(r))
    out = []
    for c in competitors:
        host = c.get("hostname")
        found: Dict[str, Dict[str, Any]] = {}
        for oid, rs in by_obs.items():
            if host not in _competitors_present(rs) or _brand_present(rs, classes):
                continue
            for r in rs:
                cat = category_of(r, classes)
                if not is_cited(r) or cat in ("OWNED", "COMPETITOR") or r["domain"] in with_brand:
                    continue
                f = found.setdefault(r["domain"], {"domain": r["domain"], "category": cat, "answers": set(),
                                                   "prompts": set(), "urls": set(), "observation_ids": []})
                f["answers"].add(oid)
                f["prompts"].add(r["prompt_id"])
                f["urls"].add(r["canonical_url"])
                if oid not in f["observation_ids"]:
                    f["observation_ids"].append(oid)
        items = sorted(({**{k: v for k, v in f.items() if k not in ("answers", "prompts", "urls")},
                         "answers": len(f["answers"]), "prompts": len(f["prompts"]), "urls": sorted(f["urls"])[:10],
                         "observation_ids": f["observation_ids"][:10]} for f in found.values()),
                       key=lambda x: (-x["answers"], x["domain"]))
        out.append({"competitor": host, "name": c.get("name") or host, "sources": items[:limit]})
    return out


def editorial_opportunities(rows: List[Dict[str, Any]], classes: Dict[str, Dict[str, Any]], *,
                            categories: Sequence[str] = SOURCE_CLASSES, limit: int = 50) -> List[Dict[str, Any]]:
    """Editorial (and UGC/reference) sources cited in answers where the brand is absent, ranked by
    how many such answers cite them and how many competitors appear alongside."""
    by_obs = _by_obs(rows)
    found: Dict[str, Dict[str, Any]] = {}
    for oid, rs in by_obs.items():
        if _brand_present(rs, classes):
            continue
        comps = _competitors_present(rs)
        for r in rs:
            cat = category_of(r, classes)
            if not is_cited(r) or cat not in categories:
                continue
            f = found.setdefault(r["domain"], {"domain": r["domain"], "category": cat, "answers": set(), "prompts": set(),
                                               "engines": set(), "competitors": set(), "urls": Counter(),
                                               "observation_ids": []})
            f["answers"].add(oid)
            f["prompts"].add(r["prompt_id"])
            f["engines"].add(r["engine_key"])
            f["competitors"].update(comps)
            f["urls"][r["canonical_url"]] += 1
            if oid not in f["observation_ids"]:
                f["observation_ids"].append(oid)
    out = []
    for f in found.values():
        score = len(f["answers"]) * (1 + 0.5 * len(f["competitors"])) * (1.5 if f["category"] == "EDITORIAL" else 1.0)
        out.append({"domain": f["domain"], "category": f["category"], "answers_without_brand": len(f["answers"]),
                    "prompts": len(f["prompts"]), "engines": sorted(f["engines"]), "competitors": sorted(f["competitors"]),
                    "top_urls": [u for u, _ in f["urls"].most_common(5)], "score": round(score, 2),
                    "observation_ids": f["observation_ids"][:10]})
    out.sort(key=lambda x: (-x["score"], x["domain"]))
    return out[:limit]


# ------------------------------------------------------------------------------ retrieved vs cited
def retrieval_explorer(rows: List[Dict[str, Any]], classes: Dict[str, Dict[str, Any]],
                       competitors: Sequence[Dict[str, Any]], *, limit: int = 50) -> Dict[str, Any]:
    by_engine: Dict[str, Counter] = defaultdict(Counter)
    answers_by_engine: Dict[str, Dict[str, set]] = defaultdict(lambda: {"all": set(), "telemetry": set()})
    for r in rows:
        by_engine[r["engine_key"]][r["state"]] += 1
        by_engine[r["engine_key"]][f"retrieval_{r['retrieval_state']}"] += 1
        answers_by_engine[r["engine_key"]]["all"].add(r["observation_id"])
        if r["retrieval_telemetry"] == "exposed":
            answers_by_engine[r["engine_key"]]["telemetry"].add(r["observation_id"])
    engines = [{"engine_key": e, "states": dict(c),
                "telemetry_coverage": rate(len(answers_by_engine[e]["telemetry"]), len(answers_by_engine[e]["all"]))}
               for e, c in sorted(by_engine.items())]

    owned_retrieved: Dict[str, Dict[str, Any]] = {}
    cited_owned_urls = {r["canonical_url"] for r in rows if is_cited(r) and category_of(r, classes) == "OWNED"}
    for r in rows:
        if r["state"] == "retrieved_only" and category_of(r, classes) == "OWNED":
            o = owned_retrieved.setdefault(r["canonical_url"], {"canonical_url": r["canonical_url"], "title": r.get("title"),
                                                               "times_retrieved_not_cited": 0, "prompts": set(),
                                                               "engines": set(), "observation_ids": []})
            o["times_retrieved_not_cited"] += 1
            o["prompts"].add(r["prompt_id"])
            o["engines"].add(r["engine_key"])
            if r["observation_id"] not in o["observation_ids"]:
                o["observation_ids"].append(r["observation_id"])
    owned_list = sorted(({**{k: v for k, v in o.items() if k not in ("prompts", "engines")},
                          "prompts": len(o["prompts"]), "engines": sorted(o["engines"]),
                          "cited_in_other_answers": o["canonical_url"] in cited_owned_urls,
                          "observation_ids": o["observation_ids"][:10]} for o in owned_retrieved.values()),
                        key=lambda x: -x["times_retrieved_not_cited"])

    no_retrieval: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        if is_cited(r) and r["retrieval_state"] == "not_observed":
            n = no_retrieval.setdefault(r["domain"], {"domain": r["domain"], "category": category_of(r, classes),
                                                      "citations": 0, "observation_ids": []})
            n["citations"] += 1
            if r["observation_id"] not in n["observation_ids"]:
                n["observation_ids"].append(r["observation_id"])

    # Conversion only where retrieval is observable: of answers that retrieved a domain, how many cited it.
    conv: Dict[str, Dict[str, set]] = defaultdict(lambda: {"retrieved": set(), "cited": set()})
    for r in rows:
        if r["retrieval_telemetry"] != "exposed":
            continue
        if r["retrieval_state"] == "observed":
            conv[r["domain"]]["retrieved"].add(r["observation_id"])
            if is_cited(r):
                conv[r["domain"]]["cited"].add(r["observation_id"])
    conversion = sorted(({"domain": d, "category": category_of({"domain": d}, classes),
                          "answers_retrieved": len(v["retrieved"]), "answers_cited": len(v["cited"]),
                          "citation_conversion": rate(len(v["cited"]), len(v["retrieved"]))}
                         for d, v in conv.items()), key=lambda x: -x["answers_retrieved"])

    def side(match) -> Dict[str, Any]:
        ret = {r["observation_id"] for r in rows if match(r) and r["retrieval_telemetry"] == "exposed"
               and r["retrieval_state"] == "observed"}
        cit = {r["observation_id"] for r in rows if match(r) and is_cited(r)}
        cit_t = {r["observation_id"] for r in rows if match(r) and is_cited(r) and r["retrieval_telemetry"] == "exposed"}
        return {"answers_retrieved": len(ret), "answers_cited": len(cit),
                "citation_conversion": rate(len(ret & cit_t), len(ret)),
                "retrieved_not_cited": len(ret - cit)}

    comparison = [{"entity": "brand", "name": "You", **side(lambda r: category_of(r, classes) == "OWNED")}]
    for c in competitors:
        host = c.get("hostname")
        comparison.append({"entity": host, "name": c.get("name") or host,
                           **side(lambda r, h=host: category_of(r, classes) == "COMPETITOR" and r.get("competitor_host") == h)})
    return {
        "states": dict(Counter(r["state"] for r in rows)),
        "retrieval_states": dict(Counter(r["retrieval_state"] for r in rows)),
        "engines": engines,
        "owned_retrieved_not_cited": owned_list[:limit],
        "cited_without_observed_retrieval": sorted(no_retrieval.values(), key=lambda x: -x["citations"])[:limit],
        "retrieval_to_citation": conversion[:limit],
        "brand_vs_competitors": comparison,
        "note": "Retrieval is shown only where the engine exposes it. 'Unknown' means the provider gave no retrieval "
                "telemetry for that answer; Dristik does not infer hidden retrieval.",
    }


# ------------------------------------------------------------------------------ history
def _latest_per_slot(observations: Iterable[Dict[str, Any]]) -> Dict[tuple, Dict[str, Any]]:
    out: Dict[tuple, Dict[str, Any]] = {}
    for o in observations:
        key = (o["prompt_id"], o["engine_key"], o["location_key"])
        if key not in out or o["observed_at"] > out[key]["observed_at"]:
            out[key] = o
    return out


def history(cur_obs: List[Dict[str, Any]], prev_obs: List[Dict[str, Any]], rows: List[Dict[str, Any]],
            classes: Dict[str, Dict[str, Any]], competitors: Sequence[Dict[str, Any]],
            prompt_text: Dict[str, str]) -> Dict[str, Any]:
    """Like-for-like changes between two windows, per (prompt, engine, location) slot: the latest
    valid answer in each window is compared. Slots observed in only one window are counted, not
    compared."""
    cur, prev = _latest_per_slot(cur_obs), _latest_per_slot(prev_obs)
    by_obs = _by_obs(r for r in rows if is_cited(r))
    comp_names = {c.get("hostname"): c.get("name") or c.get("hostname") for c in competitors}
    out: Dict[str, List[Dict[str, Any]]] = {k: [] for k in (
        "acquired", "lost", "improved", "declined", "competitor_gains", "competitor_losses", "url_changes",
        "domain_changes")}

    def base(slot: tuple, a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, Any]:
        return {"prompt_id": slot[0], "prompt_text": prompt_text.get(slot[0], slot[0]), "engine_key": slot[1],
                "location_key": slot[2], "previous_observation_id": a["observation_id"],
                "current_observation_id": b["observation_id"], "previous_at": a["observed_at"], "current_at": b["observed_at"]}

    for slot in sorted(set(cur) & set(prev)):
        a, b = prev[slot], cur[slot]
        ra, rb = by_obs.get(a["observation_id"], []), by_obs.get(b["observation_id"], [])
        own_a = {r["canonical_url"]: r for r in ra if category_of(r, classes) == "OWNED"}
        own_b = {r["canonical_url"]: r for r in rb if category_of(r, classes) == "OWNED"}
        for url in sorted(set(own_b) - set(own_a)):
            out["acquired"].append({**base(slot, a, b), "url": url, "position": own_b[url].get("position")})
        for url in sorted(set(own_a) - set(own_b)):
            out["lost"].append({**base(slot, a, b), "url": url, "previous_position": own_a[url].get("position")})
        for url in sorted(set(own_a) & set(own_b)):
            pa, pb = own_a[url].get("position"), own_b[url].get("position")
            if pa and pb and pa != pb:
                out["improved" if pb < pa else "declined"].append(
                    {**base(slot, a, b), "url": url, "previous_position": pa, "position": pb})
        if own_a and own_b and set(own_a) != set(own_b):
            out["url_changes"].append({**base(slot, a, b), "from_urls": sorted(own_a), "to_urls": sorted(own_b)})
        comp_a = {r.get("competitor_host") for r in ra if category_of(r, classes) == "COMPETITOR" and r.get("competitor_host")}
        comp_b = {r.get("competitor_host") for r in rb if category_of(r, classes) == "COMPETITOR" and r.get("competitor_host")}
        for h in sorted(comp_b - comp_a):
            out["competitor_gains"].append({**base(slot, a, b), "competitor": h, "name": comp_names.get(h, h)})
        for h in sorted(comp_a - comp_b):
            out["competitor_losses"].append({**base(slot, a, b), "competitor": h, "name": comp_names.get(h, h)})
        top_a = min((r for r in ra if r.get("position")), key=lambda r: r["position"], default=None)
        top_b = min((r for r in rb if r.get("position")), key=lambda r: r["position"], default=None)
        if top_a and top_b and top_a["domain"] != top_b["domain"]:
            out["domain_changes"].append({**base(slot, a, b), "from_domain": top_a["domain"], "to_domain": top_b["domain"]})
    return {"matched_slots": len(set(cur) & set(prev)), "current_only": len(set(cur) - set(prev)),
            "previous_only": len(set(prev) - set(cur)), "counts": {k: len(v) for k, v in out.items()}, **out,
            "basis": "Latest valid answer per prompt × engine × location in each window."}


# ------------------------------------------------------------------------------ timeline
def _bucket(ts: str, granularity: str) -> str:
    d = datetime.fromisoformat(ts)
    if granularity == "week":
        iso = d.isocalendar()
        return f"{iso[0]}-W{iso[1]:02d}"
    if granularity == "month":
        return d.strftime("%Y-%m")
    return d.strftime("%Y-%m-%d")


def timeline(rows: List[Dict[str, Any]], observations: List[Dict[str, Any]], classes: Dict[str, Dict[str, Any]], *,
             target: str, value: str = "", granularity: str = "day") -> Dict[str, Any]:
    """Citation position over time for a URL, a domain, the brand (owned sources) or a competitor."""
    if granularity not in ("day", "week", "month"):
        raise ValueError("granularity must be day, week or month")
    if target not in ("url", "domain", "brand", "competitor"):
        raise ValueError("target must be url, domain, brand or competitor")

    def match(r: Dict[str, Any]) -> bool:
        if target == "url":
            return r["canonical_url"] == value
        if target == "domain":
            return r["domain"] == value or r["domain"].endswith("." + value)
        if target == "brand":
            return category_of(r, classes) == "OWNED"
        if target == "competitor":
            return category_of(r, classes) == "COMPETITOR" and r.get("competitor_host") == value
        raise ValueError("target must be url, domain, brand or competitor")

    answers: Dict[str, set] = defaultdict(set)
    for o in observations:
        answers[_bucket(o["observed_at"], granularity)].add(o["observation_id"])
    hits: Dict[str, Dict[str, Any]] = defaultdict(lambda: {"answers": set(), "positions": [], "observation_ids": [],
                                                           "by_engine": defaultdict(list)})
    for r in rows:
        if not is_cited(r) or not match(r):
            continue
        h = hits[_bucket(r["observed_at"], granularity)]
        h["answers"].add(r["observation_id"])
        if r.get("position"):
            h["positions"].append(r["position"])
            h["by_engine"][r["engine_key"]].append(r["position"])
        if r["observation_id"] not in h["observation_ids"]:
            h["observation_ids"].append(r["observation_id"])
    points = []
    for b in sorted(set(answers) | set(hits)):
        h = hits.get(b) or {"answers": set(), "positions": [], "observation_ids": [], "by_engine": {}}
        points.append({"bucket": b, "answers": len(answers.get(b, set())), "answers_citing": len(h["answers"]),
                       "citation_rate": rate(len(h["answers"]), len(answers.get(b, set()))),
                       "avg_position": mean(h["positions"])["value"],
                       "best_position": min(h["positions"]) if h["positions"] else None,
                       "by_engine": {e: mean(p)["value"] for e, p in (h["by_engine"] or {}).items()},
                       "observation_ids": h["observation_ids"][:20]})
    return {"target": target, "value": value, "granularity": granularity, "points": points,
            "note": "Position is the engine-reported order of visible citations; answers without a position are "
                    "counted in the citation rate but not in the average."}


# ------------------------------------------------------------------------------ domain explorer
def domain_detail(domain: str, rows: List[Dict[str, Any]], classes: Dict[str, Dict[str, Any]],
                  events: List[Dict[str, Any]], profile: Optional[Dict[str, Any]], override: Optional[Dict[str, Any]],
                  observations: List[Dict[str, Any]]) -> Dict[str, Any]:
    mine = [r for r in rows if r["domain"] == domain]
    stats = (domain_stats(mine, classes) or [{"domain": domain, "cited": 0, "retrieved_only": 0}])[0]
    comps = Counter()
    segments: List[Dict[str, Any]] = []
    for r in mine:
        comps.update(set(r.get("competitors_mentioned") or []) | set(r.get("competitors_cited") or []))
        for seg in r.get("answer_segments") or []:
            if len(segments) < 8:
                segments.append({"segment": seg, "observation_id": r["observation_id"], "engine_key": r["engine_key"],
                                 "prompt_id": r["prompt_id"], "url": r["canonical_url"]})
    return {
        "domain": domain, "classification": classes.get(domain), "manual_override": override,
        "classification_history": events, "profile": profile, "stats": stats,
        "urls": url_stats(mine, classes), "states": dict(Counter(r["state"] for r in mine)),
        "retrieval_states": dict(Counter(r["retrieval_state"] for r in mine)),
        "co_cited_with_competitors": dict(comps.most_common(10)),
        "answer_segments": segments,
        "timeline": timeline(rows, observations, classes, target="domain", value=domain,
                             granularity="week" if len(observations) > 200 else "day"),
        "recent": [{k: r.get(k) for k in ("observation_id", "observed_at", "engine_key", "prompt_id", "state",
                                           "position", "canonical_url", "retrieval_state", "citation_type",
                                           "citation_role")} for r in mine[:50]],
    }


def domains_list(rows: List[Dict[str, Any]], classes: Dict[str, Dict[str, Any]], *, search: str = "",
                 category: str = "") -> List[Dict[str, Any]]:
    out = domain_stats(rows, classes)
    if search:
        out = [d for d in out if search.lower() in d["domain"]]
    if category:
        out = [d for d in out if d["category"] == category.upper()]
    return out


# ------------------------------------------------------------------------------ competitor sources
def competitor_sources(rows: List[Dict[str, Any]], classes: Dict[str, Dict[str, Any]],
                       competitors: Sequence[Dict[str, Any]], *, limit: int = 25) -> Dict[str, Any]:
    by_obs = _by_obs(rows)
    brand_answers = {oid for oid, rs in by_obs.items() if _brand_present(rs, classes)}

    def profile(present) -> Dict[str, Any]:
        oids = [oid for oid, rs in by_obs.items() if present(oid, rs)]
        cats: Counter = Counter()
        doms: Counter = Counter()
        for oid in oids:
            for r in by_obs[oid]:
                if is_cited(r):
                    cats[category_of(r, classes)] += 1
                    doms[r["domain"]] += 1
        total = sum(cats.values())
        return {"answers": len(oids), "citations": total,
                "category_mix": {c: rate(cats.get(c, 0), total) for c in CATEGORIES},
                "top_sources": [{"domain": d, "category": category_of({"domain": d}, classes), "citations": n}
                                for d, n in doms.most_common(limit)]}

    brand = profile(lambda oid, rs: oid in brand_answers)
    brand_sources = {s["domain"] for s in brand["top_sources"]}
    out = []
    for c in competitors:
        host = c.get("hostname")
        own = [r for r in rows if category_of(r, classes) == "COMPETITOR" and r.get("competitor_host") == host]
        p = profile(lambda oid, rs, h=host: h in _competitors_present(rs))
        theirs = {s["domain"] for s in p["top_sources"]}
        out.append({"competitor": host, "name": c.get("name") or host,
                    "own_site": {"citations": sum(1 for r in own if is_cited(r)),
                                 "retrieved_only": sum(1 for r in own if r["state"] == "retrieved_only"),
                                 "answers": len({r["observation_id"] for r in own if is_cited(r)}),
                                 "avg_position": mean([r["position"] for r in own if is_cited(r) and r.get("position")])["value"],
                                 "top_urls": url_stats(own, classes)[:10]},
                    "answers_present": p, "shared_sources_with_brand": sorted(theirs & brand_sources),
                    "sources_brand_lacks": sorted(theirs - brand_sources)})
    return {"brand": brand, "competitors": out}
