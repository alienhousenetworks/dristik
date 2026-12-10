"""AI visibility metrics over stored observations.

Denominator rules (the same for every metric, engine, location and period):

* scheduled = every recorded attempt (SUCCESS, FAILED, UNAVAILABLE, EMPTY)
* valid     = SUCCESS only. Every visibility rate divides by *valid*. A failed or unavailable
              attempt is never a zero; it lowers coverage instead.
* A rate with no valid observations is ``None`` / NOT_MEASURED, never 0.

Period comparisons are like-for-like by default: only (prompt, prompt version, engine, location)
slots with valid observations in *both* periods are compared, so a change in what was asked, which
engines answered, or which runs failed cannot masquerade as a change in visibility. The unmatched
("all observations") figures are returned alongside.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

from app.ai_visibility import store
from app.ai_visibility.engines import ENGINES, SUCCESS

MEASURED, NOT_MEASURED = "MEASURED", "NOT_MEASURED"
DECLINE_THRESHOLD_PTS = 10.0
MIN_MATCHED_FOR_DECLINE = 3


def rate(num: int, den: int) -> Dict[str, Any]:
    return {"value": round(num / den * 100.0, 1) if den else None, "numerator": num, "denominator": den,
            "status": MEASURED if den else NOT_MEASURED}


def mean(values: Iterable[Optional[float]], digits: int = 2) -> Dict[str, Any]:
    vals = [float(v) for v in values if v is not None]
    return {"value": round(sum(vals) / len(vals), digits) if vals else None, "n": len(vals),
            "status": MEASURED if vals else NOT_MEASURED}


def slot(o: Dict[str, Any]) -> Tuple[str, int, str, str]:
    return (o["prompt_id"], int(o["prompt_version"]), o["engine_key"], o["location_key"])


def summarize(obs: List[Dict[str, Any]], competitors: List[Dict[str, Any]]) -> Dict[str, Any]:
    statuses = Counter(o["status"] for o in obs)
    valid = [o for o in obs if o["status"] == SUCCESS]
    n = len(valid)
    mentioned = [o for o in valid if o.get("brand_mentioned")]
    cited = [o for o in valid if o.get("brand_cited")]

    comp_rows = []
    comp_presence_total = 0
    comp_cites_total = 0
    for c in competitors:
        host = c["hostname"]
        hits = [x for o in valid for x in o.get("competitors") or [] if x.get("hostname") == host]
        m = [x for x in hits if x.get("mentioned")]
        comp_presence_total += len(m)
        cites = sum(1 for o in valid for x in o.get("citations") or [] if x.get("competitor") == host)
        comp_cites_total += cites
        comp_rows.append({"hostname": host, "name": c.get("name") or host,
                          "mention_rate": rate(len(m), n),
                          "recommendation_rate": rate(sum(1 for x in hits if x.get("recommended")), n),
                          "citation_rate": rate(sum(1 for x in hits if x.get("cited")), n),
                          "avg_position": mean(x.get("position") for x in m),
                          "citations": cites, "_presence": len(m)})
    brand_presence = len(mentioned)
    sov_den = brand_presence + comp_presence_total
    own_cites = sum(1 for o in valid for x in o.get("citations") or [] if x.get("ownership") == "owned")
    cite_den = own_cites + comp_cites_total
    for r in comp_rows:
        r["share_of_voice"] = rate(r.pop("_presence"), sov_den)
        r["citation_share"] = rate(r["citations"], cite_den)

    sentiments = Counter(o.get("sentiment") or "neutral" for o in mentioned)
    return {
        "observations": {"scheduled": len(obs), "valid": n, "failed": statuses.get("FAILED", 0),
                         "unavailable": statuses.get("UNAVAILABLE", 0), "empty": statuses.get("EMPTY", 0)},
        "response_coverage": rate(n, len(obs)),
        "brand_mention_rate": rate(brand_presence, n),
        "recommendation_rate": rate(sum(1 for o in valid if o.get("brand_recommended")), n),
        "share_of_voice": rate(brand_presence, sov_den),
        "citation_frequency": rate(len(cited), n),
        "citation_share": rate(own_cites, cite_den),
        "avg_citation_position": mean(o.get("brand_citation_position") for o in cited),
        "avg_brand_position": mean(o.get("brand_position") for o in mentioned),
        "avg_list_rank": mean(o.get("brand_list_rank") for o in mentioned),
        "answer_present_rate": rate(sum(1 for o in valid if o.get("answer_present")), n),
        "sentiment": {"distribution": {k: sentiments.get(k, 0) for k in ("positive", "neutral", "mixed", "negative",
                                                                           "uncertain")},
                      "avg_score": mean(o.get("sentiment_score") for o in mentioned),
                      "score_100": mean(None if o.get("sentiment_score") is None else 50 + 50 * o["sentiment_score"]
                                        for o in mentioned),
                      "basis": "Responses that mention the brand. Uncertain answers have no score."},
        "competitors": comp_rows,
    }


HEADLINE = ("brand_mention_rate", "share_of_voice", "citation_frequency", "citation_share", "recommendation_rate",
            "response_coverage")


def _delta(cur: Dict[str, Any], prev: Dict[str, Any]) -> Optional[float]:
    if cur.get("value") is None or prev.get("value") is None:
        return None
    return round(cur["value"] - prev["value"], 1)


# ------------------------------------------------------------------------------ windows
def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def period_windows(period: str, now: Optional[datetime] = None) -> Dict[str, Any]:
    """Calendar periods in UTC: today vs yesterday, this week (Mon) vs last week, this month vs last month."""
    now = now or _utc_now()
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "day":
        cur, prev, labels = day, day - timedelta(days=1), ("Today", "Yesterday")
        end = day + timedelta(days=1)
    elif period == "week":
        cur = day - timedelta(days=day.weekday())
        prev, end, labels = cur - timedelta(days=7), cur + timedelta(days=7), ("This week", "Last week")
    elif period == "month":
        cur = day.replace(day=1)
        prev = (cur - timedelta(days=1)).replace(day=1)
        end = (cur + timedelta(days=32)).replace(day=1)
        labels = ("This month", "Last month")
    else:
        raise ValueError("period must be day, week or month.")
    return {"current": {"start": cur.isoformat(), "end": end.isoformat(), "label": labels[0]},
            "previous": {"start": prev.isoformat(), "end": cur.isoformat(), "label": labels[1]}}


def _latest_valid_by_slot(obs: List[Dict[str, Any]]) -> Dict[tuple, Dict[str, Any]]:
    out: Dict[tuple, Dict[str, Any]] = {}
    for o in obs:  # newest first
        if o["status"] == SUCCESS and slot(o) not in out:
            out[slot(o)] = o
    return out


def compare(org_id: str, project: Dict[str, Any], period: str, *, engines: Optional[List[str]] = None,
            location_keys: Optional[List[str]] = None, prompt_ids: Optional[List[str]] = None,
            now: Optional[datetime] = None) -> Dict[str, Any]:
    w = period_windows(period, now)
    comps = project.get("competitors") or []
    filt = dict(engines=engines, location_keys=location_keys, prompt_ids=prompt_ids)
    cur = store.query_observations(org_id, project["project_id"], since=w["current"]["start"],
                                   until=w["current"]["end"], **filt)
    prev = store.query_observations(org_id, project["project_id"], since=w["previous"]["start"],
                                    until=w["previous"]["end"], **filt)
    cur_slots = {slot(o) for o in cur if o["status"] == SUCCESS}
    prev_slots = {slot(o) for o in prev if o["status"] == SUCCESS}
    matched = cur_slots & prev_slots
    cur_m = [o for o in cur if slot(o) in matched]
    prev_m = [o for o in prev if slot(o) in matched]
    s_cur, s_prev = summarize(cur_m, comps), summarize(prev_m, comps)
    all_cur, all_prev = summarize(cur, comps), summarize(prev, comps)
    # Coverage is about scheduling, not matching: compare it on all observations.
    s_cur["response_coverage"], s_prev["response_coverage"] = all_cur["response_coverage"], all_prev["response_coverage"]

    deltas = {k: {"current": s_cur[k], "previous": s_prev[k], "change_pts": _delta(s_cur[k], s_prev[k])} for k in HEADLINE}

    # Gained / lost: same slot, latest valid observation in each period.
    latest_cur, latest_prev = _latest_valid_by_slot(cur), _latest_valid_by_slot(prev)
    gained, lost = [], []
    for key in sorted(matched):
        a, b = latest_prev[key], latest_cur[key]
        item = {"prompt_id": key[0], "prompt_text": b["prompt_text"], "engine_key": key[2], "location_key": key[3],
                "previous_observation_id": a["observation_id"], "current_observation_id": b["observation_id"],
                "previous_position": a.get("brand_position"), "current_position": b.get("brand_position")}
        if b.get("brand_mentioned") and not a.get("brand_mentioned"):
            gained.append(item)
        elif a.get("brand_mentioned") and not b.get("brand_mentioned"):
            lost.append(item)
    citations_gained = [{"prompt_id": k[0], "engine_key": k[2], "location_key": k[3],
                         "current_observation_id": latest_cur[k]["observation_id"]}
                        for k in sorted(matched) if latest_cur[k].get("brand_cited") and not latest_prev[k].get("brand_cited")]
    citations_lost = [{"prompt_id": k[0], "engine_key": k[2], "location_key": k[3],
                       "previous_observation_id": latest_prev[k]["observation_id"],
                       "current_observation_id": latest_cur[k]["observation_id"]}
                      for k in sorted(matched) if latest_prev[k].get("brand_cited") and not latest_cur[k].get("brand_cited")]

    competitor_growth = []
    prev_c = {c["hostname"]: c for c in s_prev["competitors"]}
    for c in s_cur["competitors"]:
        p = prev_c.get(c["hostname"]) or {}
        competitor_growth.append({"hostname": c["hostname"], "name": c["name"],
                                  "mention_rate": {"current": c["mention_rate"], "previous": p.get("mention_rate"),
                                                   "change_pts": _delta(c["mention_rate"], p.get("mention_rate") or {})},
                                  "share_of_voice": {"current": c["share_of_voice"], "previous": p.get("share_of_voice"),
                                                     "change_pts": _delta(c["share_of_voice"], p.get("share_of_voice") or {})}})
    competitor_growth.sort(key=lambda r: -(r["mention_rate"]["change_pts"] or 0))

    engines_out = []
    for ek in sorted({k[2] for k in matched}):
        ec = summarize([o for o in cur_m if o["engine_key"] == ek], comps)["brand_mention_rate"]
        ep = summarize([o for o in prev_m if o["engine_key"] == ek], comps)["brand_mention_rate"]
        change = _delta(ec, ep)
        engines_out.append({"engine_key": ek, "name": ENGINES[ek].name if ek in ENGINES else ek,
                            "current": ec, "previous": ep, "change_pts": change,
                            "declining": bool(change is not None and change <= -DECLINE_THRESHOLD_PTS
                                              and ec["denominator"] >= MIN_MATCHED_FOR_DECLINE)})
    engines_out.sort(key=lambda r: r["change_pts"] if r["change_pts"] is not None else 0)

    v_cur: Dict[str, set] = defaultdict(set)
    v_prev: Dict[str, set] = defaultdict(set)
    for k in cur_slots:
        v_cur[k[0]].add(k[1])
    for k in prev_slots:
        v_prev[k[0]].add(k[1])
    versions_changed = sorted(p for p in v_cur.keys() & v_prev.keys() if v_cur[p] != v_prev[p])
    return {
        "period": period, "windows": w, "basis": "like_for_like",
        "matched_slots": len(matched), "unmatched": {"current_only": len(cur_slots - prev_slots),
                                                     "previous_only": len(prev_slots - cur_slots)},
        "metrics": deltas, "current": s_cur, "previous": s_prev,
        "all_observations": {"current": all_cur, "previous": all_prev},
        "gained_visibility": gained, "lost_visibility": lost,
        "citations_gained": citations_gained, "citations_lost": citations_lost,
        "competitor_growth": competitor_growth, "engines": engines_out,
        "prompts_edited_between_periods": versions_changed,
        "notes": ([f"{len(versions_changed)} prompt(s) were edited between periods; their old and new wording are "
                   "not compared with each other."] if versions_changed else []) +
                 ([] if matched else ["No prompt/engine/location slot has valid observations in both periods."]),
    }


# ------------------------------------------------------------------------------ trends
def _bucket(ts: str, granularity: str) -> str:
    d = datetime.fromisoformat(ts).astimezone(timezone.utc)
    if granularity == "week":
        return (d - timedelta(days=d.weekday())).date().isoformat()
    if granularity == "month":
        return d.date().replace(day=1).isoformat()
    return d.date().isoformat()


def trend(obs: List[Dict[str, Any]], competitors: List[Dict[str, Any]], granularity: str = "day",
          by: Optional[str] = None) -> Dict[str, Any]:
    if granularity not in ("day", "week", "month"):
        raise ValueError("granularity must be day, week or month.")
    group_key = {"engine": "engine_key", "location": "location_key", "prompt": "prompt_id", None: None}.get(by, "__bad__")
    if group_key == "__bad__":
        raise ValueError("by must be engine, location or prompt.")
    groups: Dict[str, Dict[str, List[Dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for o in obs:
        g = o[group_key] if group_key else "all"
        groups[g][_bucket(o["observed_at"], granularity)].append(o)
    series = []
    for g, buckets in sorted(groups.items()):
        points = []
        for b in sorted(buckets):
            s = summarize(buckets[b], competitors)
            points.append({"bucket": b, **{k: s[k]["value"] for k in HEADLINE},
                           "avg_brand_position": s["avg_brand_position"]["value"],
                           "valid": s["observations"]["valid"], "scheduled": s["observations"]["scheduled"],
                           "competitors": {c["hostname"]: c["mention_rate"]["value"] for c in s["competitors"]}})
        series.append({"key": g, "label": ENGINES[g].name if by == "engine" and g in ENGINES else g, "points": points})
    return {"granularity": granularity, "by": by, "series": series,
            "note": "Rates per bucket divide by valid observations in that bucket; empty buckets are omitted, not zero."}


# ------------------------------------------------------------------------------ breakdowns
def by_engine(obs: List[Dict[str, Any]], competitors: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    from app.ai_visibility.engines import availability

    groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for o in obs:
        groups[o["engine_key"]].append(o)
    out = []
    for a in availability():
        rows = groups.get(a["key"], [])
        s = summarize(rows, competitors)
        last = rows[0] if rows else None
        out.append({"engine_key": a["key"], "name": a["name"], "vendor": a["vendor"], "supported": a["supported"],
                    "available": a["available"], "active_method": a["active_method"],
                    "unavailable_reasons": a["unavailable_reasons"], "note": a["note"],
                    "models_seen": sorted({o["model_version"] for o in rows if o.get("model_version")}),
                    "collections_seen": sorted({o["collection"] for o in rows if o.get("collection")}),
                    "last_observed_at": last["observed_at"] if last else None,
                    "last_status": last["status"] if last else None,
                    "last_error": next((o["error"] for o in rows if o.get("error")), None),
                    **{k: s[k] for k in ("observations", "response_coverage", "brand_mention_rate", "share_of_voice",
                                         "citation_frequency", "citation_share", "avg_citation_position",
                                         "avg_brand_position", "recommendation_rate", "sentiment", "competitors")}})
    return out


def by_location(obs: List[Dict[str, Any]], competitors: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for o in obs:
        groups[o["location_key"]].append(o)
    out = []
    for key, rows in sorted(groups.items()):
        s = summarize(rows, competitors)
        first = rows[0]
        loc = {"country": first["req_country"], "city": first.get("req_city") or "", "language": first.get("req_language")}
        if first.get("req_region"):
            loc["region"] = first["req_region"]
        leader = max(s["competitors"], key=lambda c: c["mention_rate"]["value"] or -1, default=None)
        out.append({"location_key": key, "label": store.location_label(loc), "requested": loc,
                    "geo_status": dict(Counter(o["geo_status"] for o in rows)),
                    "verified_countries": dict(Counter((o.get("verified_geo") or {}).get("country") for o in rows
                                                       if o.get("verified_geo"))),
                    "engines": sorted({o["engine_key"] for o in rows}),
                    "top_competitor": leader if leader and leader["mention_rate"]["value"] else None,
                    **{k: s[k] for k in ("observations", "response_coverage", "brand_mention_rate", "share_of_voice",
                                         "citation_frequency", "citation_share", "avg_brand_position", "competitors")}})
    return out


def by_prompt(obs: List[Dict[str, Any]], prompts: List[Dict[str, Any]], competitors: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for o in obs:
        groups[o["prompt_id"]].append(o)
    out = []
    for p in prompts:
        rows = groups.get(p["prompt_id"], [])
        s = summarize(rows, competitors)
        latest: Dict[str, Dict[str, Any]] = {}
        for o in rows:
            latest.setdefault(o["engine_key"], o)
        half = len(rows) // 2
        recent, older = summarize(rows[:half], competitors), summarize(rows[half:], competitors)
        out.append({"prompt_id": p["prompt_id"], "prompt_text": p["prompt_text"], "category": p["category"],
                    "priority": p["priority"], "tags": p["tags"], "campaign": p["campaign"], "enabled": p["enabled"],
                    "version": p["version"], "tracking_frequency": p["tracking_frequency"],
                    "last_run_at": p.get("last_run_at"),
                    **{k: s[k] for k in ("observations", "brand_mention_rate", "share_of_voice", "citation_frequency",
                                         "avg_brand_position", "recommendation_rate", "sentiment")},
                    "momentum_pts": _delta(recent["brand_mention_rate"], older["brand_mention_rate"]) if half else None,
                    "engines": {ek: {"status": o["status"], "mentioned": o.get("brand_mentioned"),
                                     "position": o.get("brand_position"), "cited": o.get("brand_cited"),
                                     "observation_id": o["observation_id"], "observed_at": o["observed_at"]}
                                for ek, o in latest.items()},
                    "top_competitors": sorted(({"name": c["name"], "mention_rate": c["mention_rate"]["value"]}
                                               for c in s["competitors"] if c["mention_rate"]["value"]),
                                              key=lambda c: -c["mention_rate"])[:3]})
    return out


def citations(obs: List[Dict[str, Any]]) -> Dict[str, Any]:
    valid = [o for o in obs if o["status"] == SUCCESS]
    domains: Dict[str, Dict[str, Any]] = {}
    owned_urls: Dict[str, Dict[str, Any]] = {}
    positions = Counter()
    total = 0
    for o in valid:
        for c in o.get("citations") or []:
            total += 1
            d = domains.setdefault(c["host"], {"domain": c["host"], "ownership": c["ownership"], "competitor": c.get("competitor"),
                                               "citations": 0, "responses": set(), "engines": set(), "positions": []})
            d["citations"] += 1
            d["responses"].add(o["observation_id"])
            d["engines"].add(o["engine_key"])
            d["positions"].append(c["position"])
            if c["ownership"] == "owned":
                positions[min(c["position"], 10)] += 1
                u = owned_urls.setdefault(c["url"], {"url": c["url"], "citations": 0, "engines": set(), "prompts": set(),
                                                     "positions": [], "last_observation_id": o["observation_id"]})
                u["citations"] += 1
                u["engines"].add(o["engine_key"])
                u["prompts"].add(o["prompt_id"])
                u["positions"].append(c["position"])
    top = sorted(domains.values(), key=lambda d: -d["citations"])[:50]
    return {
        "valid_responses": len(valid),
        "responses_with_citations": sum(1 for o in valid if o.get("citations")),
        "total_citations": total,
        "ownership_share": {k: rate(sum(d["citations"] for d in domains.values() if d["ownership"] == k), total)
                            for k in ("owned", "competitor", "third_party")},
        "top_domains": [{**{k: v for k, v in d.items() if k not in ("responses", "engines", "positions")},
                         "share": rate(d["citations"], total), "responses": len(d["responses"]),
                         "engines": sorted(d["engines"]), "avg_position": mean(d["positions"])["value"]} for d in top],
        "owned_urls": [{**{k: v for k, v in u.items() if k not in ("engines", "prompts", "positions")},
                        "engines": sorted(u["engines"]), "prompts": len(u["prompts"]),
                        "avg_position": mean(u["positions"])["value"]}
                       for u in sorted(owned_urls.values(), key=lambda u: -u["citations"])[:50]],
        "owned_position_distribution": {("10+" if k == 10 else str(k)): v for k, v in sorted(positions.items())},
    }


def latest_transitions(org_id: str, project_id: str, *, lookback_days: int = 90) -> List[Dict[str, Any]]:
    """Per slot, the latest valid observation against the one before it (same prompt version)."""
    since = (_utc_now() - timedelta(days=lookback_days)).isoformat()
    obs = store.query_observations(org_id, project_id, since=since, statuses=[SUCCESS])
    pairs: Dict[tuple, List[Dict[str, Any]]] = defaultdict(list)
    for o in obs:  # newest first
        if len(pairs[slot(o)]) < 2:
            pairs[slot(o)].append(o)
    return [{"slot": k, "current": v[0], "previous": v[1]} for k, v in pairs.items() if len(v) == 2]
