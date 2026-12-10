"""Regional visibility comparison and geographic opportunities.

Inputs are stored observations (one per prompt x engine x location) and per-source citation rows.
Every figure carries its denominator and observation IDs; a location with no valid answers is
"not measured", never 0%. Each location also reports how well its location was established
(applied targeting level, verification verdicts), because a regional difference is only as
reliable as the regional targeting behind it.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence

from app.ai_visibility import geo_registry, store
from app.ai_visibility.metrics import mean, rate, summarize
from app.ai_visibility.source_metrics import category_of, is_cited
from app.source_intel.domains import CATEGORIES

SUCCESS = "SUCCESS"
MIN_ANSWERS = 2          # valid answers a location needs before it is compared or flagged
DOMINANCE_PTS = 20.0     # competitor mention rate above the brand's, in points
DECLINE_PTS = 10.0       # drop in citation frequency between windows, in points


# ------------------------------------------------------------------------------ location descriptors
def location_of(o: Dict[str, Any]) -> Dict[str, Any]:
    loc = {"country": o.get("req_country") or "", "city": o.get("req_city") or "", "language": o.get("req_language") or "en"}
    if o.get("req_region"):
        loc["region"] = o["req_region"]
    return loc


def describe(key: str, sample: Dict[str, Any]) -> Dict[str, Any]:
    loc = location_of(sample)
    place = geo_registry.resolve(loc)
    return {"location_key": key, "label": store.location_label(loc), "requested": loc, "level": place["level"],
            "country": place["country"], "country_name": place["country_name"], "region": place.get("region"),
            "city": place.get("city"), "language": loc["language"], "lat": place.get("lat"), "lon": place.get("lon"),
            "registered": place["registered"]}


def verification_summary(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    vs = [o.get("geo_verification") for o in rows if o.get("geo_verification")]
    applied = Counter(((v.get("applied") or {}).get("level") or "none") for v in vs)
    strength = Counter(v.get("evidence_strength") or "none" for v in vs)
    verdict = Counter(v.get("verdict") or "no_location_signal" for v in vs)
    requested_level = next((((v.get("requested") or {}).get("level")) for v in vs), None)
    exact = sum(1 for v in vs if (v.get("applied") or {}).get("level") == (v.get("requested") or {}).get("level"))
    return {"observations": len(vs), "requested_level": requested_level, "applied_levels": dict(applied),
            "targeted_at_requested_level": rate(exact, len(vs)), "evidence_strength": dict(strength),
            "verdicts": dict(verdict), "geo_status": dict(Counter(o.get("geo_status") for o in rows))}


def _group(obs: Iterable[Dict[str, Any]], key: str = "location_key") -> Dict[str, List[Dict[str, Any]]]:
    out: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for o in obs:
        out[o[key]].append(o)
    return out


# ------------------------------------------------------------------------------ 3.2 regional comparison
def local_ranking(summary: Dict[str, Any], brand_name: str) -> List[Dict[str, Any]]:
    """Brand and competitors ranked by mention rate, then average answer position."""
    rows = [{"entity": "brand", "name": brand_name or "You", "mention_rate": summary["brand_mention_rate"],
             "recommendation_rate": summary["recommendation_rate"], "avg_position": summary["avg_brand_position"],
             "citation_rate": summary["citation_frequency"]}]
    rows += [{"entity": c["hostname"], "name": c["name"], "mention_rate": c["mention_rate"],
              "recommendation_rate": c["recommendation_rate"], "avg_position": c["avg_position"],
              "citation_rate": c["citation_rate"]} for c in summary["competitors"]]
    measured = [r for r in rows if r["mention_rate"]["value"] is not None]
    measured.sort(key=lambda r: (-(r["mention_rate"]["value"] or 0), r["avg_position"]["value"] or 99, r["name"]))
    for i, r in enumerate(measured, start=1):
        r["rank"] = i if (r["mention_rate"]["value"] or 0) > 0 else None
    return measured


def _sources(rows: Sequence[Dict[str, Any]], classes: Dict[str, Dict[str, Any]], limit: int = 10) -> Dict[str, Any]:
    cited = [r for r in rows if is_cited(r)]
    cats = Counter(category_of(r, classes) for r in cited)
    urls: Dict[str, Dict[str, Any]] = {}
    for r in cited:
        u = urls.setdefault(r["canonical_url"], {"url": r["url"], "canonical_url": r["canonical_url"], "domain": r["domain"],
                                                 "category": category_of(r, classes), "citations": 0, "positions": [],
                                                 "observation_ids": []})
        u["citations"] += 1
        if r.get("position"):
            u["positions"].append(r["position"])
        if r["observation_id"] not in u["observation_ids"]:
            u["observation_ids"].append(r["observation_id"])
    top = sorted(urls.values(), key=lambda u: (-u["citations"], u["canonical_url"]))[:limit]
    for u in top:
        u["avg_position"] = mean(u.pop("positions"))["value"]
        u["observation_ids"] = u["observation_ids"][:5]
    return {"citations": len(cited),
            "category_distribution": {c: {"citations": cats.get(c, 0), "share": rate(cats.get(c, 0), len(cited))}
                                      for c in CATEGORIES},
            "top_urls": top,
            "owned_urls": [u for u in top if u["category"] == "OWNED"]}


def locations(obs: List[Dict[str, Any]], rows: List[Dict[str, Any]], classes: Dict[str, Dict[str, Any]],
              competitors: List[Dict[str, Any]], brand_name: str) -> List[Dict[str, Any]]:
    by_loc_rows = _group(rows)
    out = []
    for key, group in sorted(_group(obs).items()):
        s = summarize(group, competitors)
        out.append({
            **describe(key, group[0]),
            "engines": sorted({o["engine_key"] for o in group}),
            **{k: s[k] for k in ("observations", "response_coverage", "brand_mention_rate", "share_of_voice",
                                 "recommendation_rate", "citation_frequency", "citation_share", "avg_brand_position",
                                 "sentiment")},
            "ranking": local_ranking(s, brand_name),
            "sources": _sources(by_loc_rows.get(key, []), classes),
            "verification": verification_summary(group),
            "last_observed_at": max(o["observed_at"] for o in group),
        })
    return out


def _rollup(obs: List[Dict[str, Any]], competitors: List[Dict[str, Any]], brand_name: str, key_fn, label_fn) -> List[Dict[str, Any]]:
    groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for o in obs:
        groups[key_fn(o)].append(o)
    out = []
    for k, group in sorted(groups.items()):
        s = summarize(group, competitors)
        out.append({"key": k, "label": label_fn(k, group[0]), "locations": len({o["location_key"] for o in group}),
                    **{m: s[m] for m in ("observations", "brand_mention_rate", "share_of_voice", "recommendation_rate",
                                         "citation_frequency", "avg_brand_position", "sentiment")},
                    "ranking": local_ranking(s, brand_name), "verification": verification_summary(group)})
    return out


def countries(obs: List[Dict[str, Any]], competitors: List[Dict[str, Any]], brand_name: str) -> List[Dict[str, Any]]:
    from app.workspace.markets import COUNTRIES

    return _rollup(obs, competitors, brand_name, lambda o: o.get("req_country") or "",
                   lambda k, o: COUNTRIES.get(k, (k,))[0])


def languages(obs: List[Dict[str, Any]], competitors: List[Dict[str, Any]], brand_name: str) -> List[Dict[str, Any]]:
    from app.workspace.markets import LANGUAGES

    return _rollup(obs, competitors, brand_name, lambda o: o.get("req_language") or "en",
                   lambda k, o: LANGUAGES.get(k, k))


def prompt_across_locations(prompt: Dict[str, Any], obs: List[Dict[str, Any]], rows: List[Dict[str, Any]],
                            classes: Dict[str, Dict[str, Any]], competitors: List[Dict[str, Any]],
                            brand_name: str) -> Dict[str, Any]:
    """The same prompt side by side in every location: latest answer per engine, plus a summary."""
    mine = [o for o in obs if o["prompt_id"] == prompt["prompt_id"]]
    cites_by_obs: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in rows:
        if is_cited(r):
            cites_by_obs[r["observation_id"]].append(r)
    out = []
    for key, group in sorted(_group(mine).items()):
        latest: Dict[str, Dict[str, Any]] = {}
        for o in sorted(group, key=lambda o: o["observed_at"], reverse=True):
            latest.setdefault(o["engine_key"], o)
        cells = {}
        for ek, o in latest.items():
            v = o.get("geo_verification") or {}
            cells[ek] = {
                "observation_id": o["observation_id"], "observed_at": o["observed_at"], "status": o["status"],
                "mentioned": o.get("brand_mentioned"), "position": o.get("brand_position"),
                "recommended": o.get("brand_recommended"), "cited": o.get("brand_cited"), "sentiment": o.get("sentiment"),
                "competitors": sorted(({"name": c["name"], "hostname": c["hostname"], "position": c.get("position")}
                                       for c in o.get("competitors") or [] if c.get("mentioned")),
                                      key=lambda c: c["position"] or 99),
                "cited_urls": [{"url": r["canonical_url"], "domain": r["domain"], "category": category_of(r, classes),
                                "position": r.get("position")}
                               for r in sorted(cites_by_obs.get(o["observation_id"], []), key=lambda r: r.get("position") or 99)][:8],
                "applied_level": (v.get("applied") or {}).get("level"), "verdict": v.get("verdict"),
                "evidence_strength": v.get("evidence_strength"), "geo_status": o.get("geo_status"),
            }
        s = summarize(group, competitors)
        out.append({**describe(key, group[0]), "engines": cells,
                    "summary": {k: s[k] for k in ("observations", "brand_mention_rate", "avg_brand_position",
                                                  "citation_frequency", "sentiment")},
                    "ranking": local_ranking(s, brand_name)})
    return {"prompt": {k: prompt.get(k) for k in ("prompt_id", "prompt_text", "variants", "locations")},
            "locations": out}


# ------------------------------------------------------------------------------ regional citation history
def _bucket(ts: str, granularity: str) -> str:
    d = datetime.fromisoformat(ts)
    if granularity == "week":
        iso = d.isocalendar()
        return f"{iso[0]}-W{iso[1]:02d}"
    if granularity == "month":
        return d.strftime("%Y-%m")
    return d.strftime("%Y-%m-%d")


def citation_history(obs: List[Dict[str, Any]], rows: List[Dict[str, Any]], classes: Dict[str, Dict[str, Any]],
                     granularity: str = "day") -> Dict[str, Any]:
    """Per location and period: share of valid answers citing an owned source, average owned position."""
    if granularity not in ("day", "week", "month"):
        raise ValueError("granularity must be day, week or month")
    answers: Dict[str, Dict[str, set]] = defaultdict(lambda: defaultdict(set))
    labels: Dict[str, str] = {}
    for o in obs:
        if o["status"] == SUCCESS:
            answers[o["location_key"]][_bucket(o["observed_at"], granularity)].add(o["observation_id"])
            labels.setdefault(o["location_key"], store.location_label(location_of(o)))
    owned: Dict[str, Dict[str, Dict[str, Any]]] = defaultdict(lambda: defaultdict(lambda: {"obs": set(), "pos": []}))
    for r in rows:
        if is_cited(r) and category_of(r, classes) == "OWNED":
            cell = owned[r["location_key"]][_bucket(r["observed_at"], granularity)]
            cell["obs"].add(r["observation_id"])
            if r.get("position"):
                cell["pos"].append(r["position"])
    series = []
    for key in sorted(answers):
        pts = []
        for b in sorted(answers[key]):
            c = owned[key].get(b) or {"obs": set(), "pos": []}
            pts.append({"bucket": b, "answers": len(answers[key][b]), "citation_rate": rate(len(c["obs"]), len(answers[key][b])),
                        "avg_position": mean(c["pos"])["value"], "observation_ids": sorted(c["obs"])[:10]})
        series.append({"location_key": key, "label": labels[key], "points": pts})
    return {"granularity": granularity, "series": series}


# ------------------------------------------------------------------------------ execution history & failures
def execution(obs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for (key, ek), group in sorted(_group_pairs(obs).items()):
        st = Counter(o["status"] for o in group)
        last = max(group, key=lambda o: o["observed_at"])
        errors = Counter(o.get("error") for o in group if o["status"] in ("FAILED", "UNAVAILABLE") and o.get("error"))
        out.append({**describe(key, group[0]), "engine_key": ek, "attempted": len(group), "valid": st.get(SUCCESS, 0),
                    "failed": st.get("FAILED", 0), "unavailable": st.get("UNAVAILABLE", 0), "empty": st.get("EMPTY", 0),
                    "success_rate": rate(st.get(SUCCESS, 0), len(group)),
                    "verification": verification_summary(group),
                    "top_errors": [{"error": e[:200], "count": n} for e, n in errors.most_common(3)],
                    "last_status": last["status"], "last_observed_at": last["observed_at"],
                    "last_observation_id": last["observation_id"]})
    return out


def _group_pairs(obs: Iterable[Dict[str, Any]]) -> Dict[tuple, List[Dict[str, Any]]]:
    out: Dict[tuple, List[Dict[str, Any]]] = defaultdict(list)
    for o in obs:
        out[(o["location_key"], o["engine_key"])].append(o)
    return out


# ------------------------------------------------------------------------------ 3.3 geographic opportunities
def _place_terms(loc: Dict[str, Any]) -> List[str]:
    place = geo_registry.resolve(loc)
    terms = list(place.get("aliases") or [])
    return [t for t in terms if t and len(t) >= 3]


def local_page_coverage(loc: Dict[str, Any], pages: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Customer pages (latest audit crawl) that mention the place by name."""
    import re

    terms = _place_terms(loc)
    if not terms or not pages:
        return {"pages_checked": len(pages), "pages_mentioning": None, "examples": [], "terms": terms}
    pat = re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(t) for t in terms) + r")(?![\w-])", re.I)
    hits = [p for p in pages if pat.search(" ".join([p.get("title") or "", " ".join(p.get("headings") or []),
                                                     (p.get("text") or "")[:20000]]))]
    return {"pages_checked": len(pages), "pages_mentioning": len(hits), "examples": [p["url"] for p in hits[:5]],
            "terms": terms}


def opportunities(cur_obs: List[Dict[str, Any]], prev_obs: List[Dict[str, Any]], rows: List[Dict[str, Any]],
                  classes: Dict[str, Dict[str, Any]], competitors: List[Dict[str, Any]], brand_name: str,
                  customer_pages: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    cur_groups, prev_groups = _group(cur_obs), _group(prev_obs)
    rows_by_loc = _group(rows)
    findings: Dict[str, List[Dict[str, Any]]] = {k: [] for k in (
        "competitor_dominated", "brand_absent", "citations_declining", "local_publications", "pages_lack_local_info",
        "content_opportunities")}
    all_loc_domains: Dict[str, set] = defaultdict(set)
    for r in rows:
        if is_cited(r):
            all_loc_domains[r["domain"]].add(r["location_key"])

    for key, group in sorted(cur_groups.items()):
        meta = describe(key, group[0])
        s = summarize(group, competitors)
        n = s["observations"]["valid"]
        ids = [o["observation_id"] for o in group if o["status"] == SUCCESS][:10]
        ver = verification_summary(group)
        base = {"location_key": key, "label": meta["label"], "level": meta["level"], "valid_answers": n,
                "observation_ids": ids, "location_evidence": ver["evidence_strength"]}
        if n < MIN_ANSWERS:
            continue
        brand = s["brand_mention_rate"]["value"] or 0.0
        for c in s["competitors"]:
            cv = c["mention_rate"]["value"] or 0.0
            if cv - brand >= DOMINANCE_PTS:
                findings["competitor_dominated"].append({**base, "competitor": c["hostname"], "name": c["name"],
                                                         "competitor_mention_rate": c["mention_rate"],
                                                         "brand_mention_rate": s["brand_mention_rate"],
                                                         "gap_pts": round(cv - brand, 1)})
        if brand == 0.0:
            present = [c["name"] for c in s["competitors"] if (c["mention_rate"]["value"] or 0) > 0]
            findings["brand_absent"].append({**base, "competitors_present": present})
        prev = prev_groups.get(key) or []
        ps = summarize(prev, competitors) if prev else None
        if ps and ps["observations"]["valid"] >= MIN_ANSWERS:
            a, b = ps["citation_frequency"]["value"], s["citation_frequency"]["value"]
            if a is not None and b is not None and a - b >= DECLINE_PTS:
                findings["citations_declining"].append({**base, "previous": ps["citation_frequency"],
                                                        "current": s["citation_frequency"], "drop_pts": round(a - b, 1)})
        # Local publications: third-party sources tied to this place.
        tlds = geo_registry.CCTLD.get(meta["country"], ())
        terms = [geo_registry.slug(t) for t in _place_terms(meta["requested"])]
        pubs: Dict[str, Dict[str, Any]] = {}
        loc_rows = [r for r in rows_by_loc.get(key, []) if is_cited(r)]
        for r in loc_rows:
            cat = category_of(r, classes)
            if cat not in ("EDITORIAL", "UGC", "REFERENCE"):
                continue
            why = []
            if any(r["domain"].endswith(t) for t in tlds):
                why.append("country domain")
            if any(t and t.replace("-", "") in r["domain"].replace("-", "") for t in terms):
                why.append("place in domain name")
            if all_loc_domains[r["domain"]] == {key}:
                why.append("cited only in this location")
            if not why:
                continue
            p = pubs.setdefault(r["domain"], {"domain": r["domain"], "category": cat, "citations": 0, "why": why,
                                              "observation_ids": []})
            p["citations"] += 1
            if r["observation_id"] not in p["observation_ids"]:
                p["observation_ids"].append(r["observation_id"])
        if pubs:
            share = rate(sum(p["citations"] for p in pubs.values()), len(loc_rows))
            findings["local_publications"].append({**base, "share_of_citations": share,
                                                   "publications": sorted(pubs.values(), key=lambda p: -p["citations"])[:10]})
        if customer_pages is not None and meta["level"] in ("city", "region"):
            cov = local_page_coverage(meta["requested"], customer_pages)
            if cov["pages_mentioning"] == 0:
                findings["pages_lack_local_info"].append({**base, **cov})

    # Content opportunities: a local page or local evidence where the brand is weak and others are cited.
    absent = {f["location_key"] for f in findings["brand_absent"]}
    dominated = {f["location_key"] for f in findings["competitor_dominated"]}
    no_pages = {f["location_key"]: f for f in findings["pages_lack_local_info"]}
    pubs_by = {f["location_key"]: f for f in findings["local_publications"]}
    for key in sorted(absent | dominated | set(no_pages)):
        group = cur_groups[key]
        meta = describe(key, group[0])
        comp_urls = Counter(r["canonical_url"] for r in rows_by_loc.get(key, [])
                            if is_cited(r) and category_of(r, classes) == "COMPETITOR")
        reasons = []
        if key in absent:
            reasons.append("the brand is not mentioned in any answer here")
        if key in dominated:
            reasons.append("a competitor is mentioned far more often here")
        if key in no_pages:
            reasons.append(f"no crawled page names {meta.get('city') or meta.get('region')}")
        priority = "high" if (key in absent and key in no_pages) or (key in dominated and key in no_pages) else "medium"
        recs = []
        if key in no_pages:
            recs.append(f"Publish a page for {meta['label'].split(' (')[0]} with your own verifiable local information "
                        "(address or service area, local clients or case studies, local contact details).")
        if comp_urls:
            recs.append("Review the competitor pages cited here and cover the local questions they answer: "
                        + ", ".join(u for u, _ in comp_urls.most_common(3)) + ".")
        if key in pubs_by:
            recs.append("Seek coverage or listings on the local sources engines cite here: "
                        + ", ".join(p["domain"] for p in pubs_by[key]["publications"][:3]) + ".")
        if not recs:
            recs.append("Strengthen location-specific information on your pages for this market.")
        findings["content_opportunities"].append({
            "location_key": key, "label": meta["label"], "level": meta["level"], "priority": priority, "reasons": reasons,
            "recommendations": recs, "competitor_urls": [u for u, _ in comp_urls.most_common(5)],
            "observation_ids": [o["observation_id"] for o in group if o["status"] == SUCCESS][:10],
        })
    findings["content_opportunities"].sort(key=lambda f: (f["priority"] != "high", f["label"]))
    return {**findings, "counts": {k: len(v) for k, v in findings.items()},
            "thresholds": {"min_valid_answers": MIN_ANSWERS, "competitor_dominance_pts": DOMINANCE_PTS,
                           "citation_decline_pts": DECLINE_PTS},
            "customer_pages_checked": len(customer_pages) if customer_pages is not None else None}
