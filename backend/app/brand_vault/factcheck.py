"""Brand FactCheck: AI answer statements against approved brand claims.

For each stored AI answer: brand-related passages (the perception passage cutter, plus sentences
naming an approved product) -> atomic facts (one per value type in a passage: a price, a year, a
founder, a certification...) -> relevant approved claims -> comparison -> status + explanation.

Statuses:
VERIFIED             every value matches a current approved claim
CONTRADICTED         a value conflicts with a current approved claim (or a disallowed value / an
                     exhaustive list that does not include it)
OUTDATED             the value matches a claim that was valid before (superseded, retired, expired)
PARTIALLY_SUPPORTED  some values match, the rest have no approved evidence either way
UNVERIFIABLE         no approved claim covers it. Missing evidence is never treated as false.
OMITTED              a key fact relevant to the question is absent from an answer about the brand
IMPERSONATION_RISK   the answer points to a look-alike domain / profile flagged by the
                     impersonation pipeline (or an unchecked near-identical domain)
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from app.brand_vault import facts, impersonation, profile as profile_mod, store

METHOD = "factcheck_v1"
STATUSES = ("VERIFIED", "CONTRADICTED", "OUTDATED", "PARTIALLY_SUPPORTED", "UNVERIFIABLE", "OMITTED", "IMPERSONATION_RISK")
_TYPE_CATEGORY = {"money": "pricing", "year": "company", "person": "founder", "certification": "certification",
                  "partner": "partnership", "place": "geographic_coverage", "count": "customer_statistics",
                  "percent": "performance"}
_SET_TYPES = ("certification", "partner", "place")
_FOUNDERS = re.compile(r"\b(?:founders?|co-?found\w*|founded by|started by)\b", re.I)


def _set_like(v: Dict[str, Any], claims: List[Dict[str, Any]]) -> bool:
    """Lists (certifications, partners, places, founders) can be incomplete; single-holder facts cannot."""
    if v["type"] in _SET_TYPES:
        return True
    return v["type"] == "person" and any(_FOUNDERS.search(f"{c['subject']} {c['statement']}") for c in claims)
_COMPARATIVE = re.compile(r"\b(?:than|compared (?:to|with)|versus|vs\.?|unlike|whereas|cheaper|more expensive|better|worse)\b", re.I)


def context(org_id: str, project: Dict[str, Any]) -> Dict[str, Any]:
    from app.ai_visibility import runner

    pid = project["project_id"]
    claims = store.query_claims(org_id, pid, statuses=["approved", "superseded", "retired"])
    places = facts.place_names()
    for c in claims:
        c["_values"] = facts.values(f"{c['value']} . {c['statement']}", places=places)
        c["_stems"] = facts.stems(f"{c['subject']} {c['statement']}")
    prof = profile_mod.approved_data(org_id, pid) or profile_mod.defaults_from_project(project)
    inputs = runner.brand_inputs(project)
    brand_stems = facts.stems(" ".join([prof.get("brand_name") or "", *(prof.get("aliases") or [])]))
    return {"claims": claims, "places": places, "profile": prof, "inputs": inputs, "brand_stems": brand_stems,
            "products": [p for p in prof.get("products") or [] if len(p) >= 3],
            "risks": impersonation.active_risks(org_id, pid), "official": prof.get("official_domains") or [project["primary_domain"]],
            "names": [n for n in [prof.get("brand_name"), prof.get("legal_name"), *(prof.get("aliases") or [])] if n],
            "registry_hash": store.registry_hash(org_id, pid)}


def _current(c: Dict[str, Any]) -> bool:
    return c["status"] == "approved" and c["validity"] in ("current", "review_overdue")


def _past(c: Dict[str, Any]) -> bool:
    return c["status"] in ("superseded", "retired") or (c["status"] == "approved" and c["validity"] == "expired")


def _statements(obs: Dict[str, Any], ctx: Dict[str, Any]) -> List[Dict[str, Any]]:
    from app.ai_visibility import extraction, perception

    raw = obs.get("raw_content") or ""
    res = perception.analyze(raw, brand=ctx["inputs"]["brand"], competitors=ctx["inputs"]["competitors"])
    seen, out = set(), []
    comp_rx = [c for c in res["claims"] if c["entity"] != "brand" and c["attribute"] == "overall"]
    for c in res["claims"]:
        if c["entity"] == "brand" and c["attribute"] == "overall" and (c["start"], c["end"]) not in seen:
            seen.add((c["start"], c["end"]))
            with_comp = any(x["start"] < c["end"] and c["start"] < x["end"] for x in comp_rx)
            out.append({"text": c["passage"], "start": c["start"], "end": c["end"], "inherited": c["inherited"],
                        "entity": "brand", "comparison": with_comp and bool(_COMPARATIVE.search(c["passage"]))})
    # A value-bearing sentence right after a brand statement, naming no other company, in an answer to a
    # question about the brand ("Acme pricing" -> "... Plans start at Rs 49,999.") is read as about the brand.
    prompt = obs.get("prompt_text") or ""
    ents = [e for e in perception._entities(ctx["inputs"]["brand"], ctx["inputs"]["competitors"]) if e.pattern]
    brand_ent = [e for e in ents if e.key == "brand"]
    others = [e for e in ents if e.key != "brand"]
    if seen and brand_ent and brand_ent[0].pattern.search(prompt):
        brand_ends = {e for _, e in seen}
        prev_start = None
        for start, sent in extraction._sentences(raw):
            start = raw.find(sent, start)
            end = start + len(sent)
            follows = prev_start is not None and any(prev_start < b <= start for b in brand_ends)
            covered = any(s0 < end and start < e0 for s0, e0 in seen)
            if (not covered and follows and facts.values(sent, places=ctx["places"])
                    and not any(e.pattern.search(sent) for e in others)):
                seen.add((start, end))
                out.append({"text": sent, "start": start, "end": end, "inherited": True, "entity": "brand",
                            "comparison": False})
                brand_ends.add(end)
            prev_start = start
    if ctx["products"]:
        prx = re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(p) for p in ctx["products"]) + r")(?![\w-])", re.I)
        for start, sent in extraction._sentences(raw):
            start = raw.find(sent, start)
            m = prx.search(sent)
            if m and not any(s < start + len(sent) and start < e for s, e in seen):
                seen.add((start, start + len(sent)))
                out.append({"text": sent, "start": start, "end": start + len(sent), "inherited": False,
                            "entity": f"product:{m.group(0)}", "comparison": False})
    return out


def _relevant(atom_type: str, cat: Optional[str], stmt_stems: set, ctx: Dict[str, Any]) -> List[Dict[str, Any]]:
    out = []
    for c in ctx["claims"]:
        if not any(v["type"] == atom_type for v in c["_values"]):
            continue
        overlap = bool((stmt_stems - ctx["brand_stems"]) & (c["_stems"] - ctx["brand_stems"]))
        same_cat = c["category"] in (cat, _TYPE_CATEGORY.get(atom_type))
        if atom_type in ("year", "count", "percent", "money"):
            ok = overlap  # a year or number only compares with a claim about the same thing
        else:
            ok = same_cat or overlap
        if ok:
            out.append(c)
    return out


def _judge_value(v: Dict[str, Any], text: str, rel: List[Dict[str, Any]]) -> Tuple[str, List[str], str]:
    """(supported | conflict | outdated | unknown, claim ids, reason) for one AI value."""
    cur = [c for c in rel if _current(c)]
    past = [c for c in rel if _past(c)]
    for c in cur:
        for bad in c["disallowed_values"]:
            if re.search(rf"(?<!\w){re.escape(bad)}(?!\w)", text, re.I):
                return "conflict", [c["claim_id"]], f"uses “{bad}”, which the approved claim “{c['subject']}” marks as wrong"
    hits = [(c, facts.same(v, cv)) for c in cur for cv in c["_values"] if cv["type"] == v["type"]]
    if any(r is True for _, r in hits):
        c = next(c for c, r in hits if r is True)
        return "supported", [c["claim_id"]], f"{v['raw']} matches “{c['subject']}”"
    conflicts = [c for c, r in hits if r is False]
    set_like = _set_like(v, [c for c, _ in hits] or cur)
    if conflicts and not set_like:
        old = [c for c in past for cv in c["_values"] if facts.same(v, cv) is True]
        if old:
            return "outdated", [old[0]["claim_id"]] + [conflicts[0]["claim_id"]], (
                f"{v['raw']} was correct before (“{old[0]['subject']}”, version {old[0]['version']}); "
                f"the current approved value is {conflicts[0]['value'] or conflicts[0]['statement']}")
        return "conflict", [conflicts[0]["claim_id"]], (
            f"{v['raw']} conflicts with the approved claim “{conflicts[0]['subject']}”: "
            f"{conflicts[0]['value'] or conflicts[0]['statement']}")
    if set_like:
        old = [c for c in past for cv in c["_values"] if facts.same(v, cv) is True]
        if old:
            return "outdated", [old[0]["claim_id"]], f"{v['raw']} was listed before (“{old[0]['subject']}”) but is no longer approved"
        exhaustive = [c for c in cur if c["is_exhaustive"]]
        if exhaustive:
            return "conflict", [exhaustive[0]["claim_id"]], (
                f"{v['raw']} is not in your approved complete list “{exhaustive[0]['subject']}”")
    return "unknown", [], f"no approved claim covers {v['raw']}"


def _atoms(stmt: Dict[str, Any], ctx: Dict[str, Any]) -> List[Dict[str, Any]]:
    vals = facts.values(stmt["text"], places=ctx["places"])
    by_type: Dict[str, List[Dict[str, Any]]] = {}
    for v in vals:
        by_type.setdefault(v["type"], []).append(v)
    return [{"type": t, "values": vs} for t, vs in by_type.items()]


def check_observation(obs: Dict[str, Any], ctx: Dict[str, Any]) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    raw = obs.get("raw_content") or ""
    stmts = _statements(obs, ctx)
    for st in stmts:
        s_stems = facts.stems(st["text"])
        cat = facts.category_of(st["text"])
        atoms = _atoms(st, ctx)
        if not atoms:
            # No comparable values: compare the whole statement with retired/current service claims.
            best_cur = _best(s_stems, [c for c in ctx["claims"] if _current(c)])
            best_old = _best(s_stems, [c for c in ctx["claims"] if _past(c)])
            if best_old[1] is not None and best_old[0] >= 0.5 and best_old[0] > best_cur[0]:
                c = best_old[1]
                results.append({**_base(st, c["category"]), "status": "OUTDATED", "issue_type": "outdated_services",
                                "claim_ids": [c["claim_id"]], "ai_values": [],
                                "explanation": f"This describes “{c['subject']}”, which is no longer current "
                                               f"({c['status']}).", "confidence": 0.55})
            elif best_cur[1] is not None and best_cur[0] >= 0.6:
                c = best_cur[1]
                results.append({**_base(st, c["category"]), "status": "VERIFIED", "issue_type": None,
                                "claim_ids": [c["claim_id"]], "ai_values": [],
                                "explanation": f"Consistent with the approved claim “{c['subject']}” (wording match).",
                                "confidence": 0.5})
            continue
        for atom in atoms:
            a_cat = cat if cat and _TYPE_CATEGORY.get(atom["type"]) in (cat, None) else _TYPE_CATEGORY.get(atom["type"], cat)
            if atom["type"] == "year" and cat == "founder":
                a_cat = "founder"
            rel = _relevant(atom["type"], a_cat, s_stems, ctx)
            judged = [(v,) + _judge_value(v, st["text"], rel) for v in atom["values"]]
            kinds = [j[1] for j in judged]
            ids = list(dict.fromkeys(i for j in judged for i in j[2]))
            if "conflict" in kinds:
                status = "CONTRADICTED"
            elif "outdated" in kinds:
                status = "OUTDATED"
            elif all(k == "supported" for k in kinds):
                status = "VERIFIED"
            elif "supported" in kinds:
                status = "PARTIALLY_SUPPORTED"
            else:
                status = "UNVERIFIABLE"
            issue = None
            if status in ("CONTRADICTED", "OUTDATED"):
                issue = "misleading_comparison" if st["comparison"] else facts.ISSUE_BY_CATEGORY.get(a_cat or "", "incorrect_company_info")
            reasons = "; ".join(j[3] for j in judged)
            expl = {"VERIFIED": "Supported by approved evidence: ", "CONTRADICTED": "Conflicts with verified brand facts: ",
                    "OUTDATED": "Previously valid, no longer current: ", "PARTIALLY_SUPPORTED": "Partly supported: ",
                    "UNVERIFIABLE": "Not enough approved evidence to judge (not treated as false): "}[status] + reasons + "."
            conf = {"VERIFIED": 0.8, "CONTRADICTED": 0.75, "OUTDATED": 0.7, "PARTIALLY_SUPPORTED": 0.6, "UNVERIFIABLE": 0.5}[status]
            if st["inherited"]:
                conf -= 0.1
            results.append({**_base(st, a_cat), "status": status, "issue_type": issue, "claim_ids": ids,
                            "ai_values": [{"type": v["type"], "raw": v["raw"], "norm": v["norm"], "outcome": k}
                                          for v, k, _, _ in judged],
                            "explanation": expl, "confidence": round(conf, 2)})
    results += _omissions(obs, ctx, stmts, raw)
    results += _impersonation(obs, ctx)
    return results


def _best(s_stems: set, claims: List[Dict[str, Any]]) -> Tuple[float, Optional[Dict[str, Any]]]:
    """Highest word-stem Jaccard between a statement and a claim."""
    best: Tuple[float, Optional[Dict[str, Any]]] = (0.0, None)
    for c in claims:
        j = len(s_stems & c["_stems"]) / max(1, len(s_stems | c["_stems"]))
        if j > best[0]:
            best = (j, c)
    return best


def _base(st: Dict[str, Any], cat: Optional[str]) -> Dict[str, Any]:
    return {"statement": st["text"], "start": st["start"], "end": st["end"], "category": cat, "entity": st["entity"]}


def _omissions(obs: Dict[str, Any], ctx: Dict[str, Any], stmts: List[Dict[str, Any]], raw: str) -> List[Dict[str, Any]]:
    if not stmts or not obs.get("brand_mentioned", True):
        return []
    q = facts.stems(obs.get("prompt_text") or "") - ctx["brand_stems"]
    answer_vals = facts.values(raw, places=ctx["places"])
    a_stems = facts.stems(raw)
    out = []
    for c in ctx["claims"]:
        if not (c["key_fact"] and _current(c)):
            continue
        topic = (facts.stems(c["subject"]) | {s for s in c["_stems"] if s in q}) - ctx["brand_stems"]
        if not (topic & q):
            continue
        present = any(facts.same(av, cv) is True for av in answer_vals for cv in c["_values"]) if c["_values"] else \
            len(c["_stems"] & a_stems) / max(1, len(c["_stems"])) >= 0.6
        if not present:
            out.append({"statement": None, "start": None, "end": None, "category": c["category"], "entity": "brand",
                        "status": "OMITTED", "issue_type": "missing_information", "claim_ids": [c["claim_id"]],
                        "ai_values": [], "confidence": 0.6,
                        "explanation": f"The question concerns “{c['subject']}”, a key fact, but the answer about your brand "
                                       f"does not state it (approved: {c['value'] or c['statement']})."})
    return out


def _impersonation(obs: Dict[str, Any], ctx: Dict[str, Any]) -> List[Dict[str, Any]]:
    urls = [c.get("url") for c in obs.get("citations") or [] if c.get("url")] + list(obs.get("text_links") or [])
    out, seen = [], set()
    for url in urls:
        m = re.match(r"https?://(?:www\.)?([^/:]+)", url or "", re.I)
        if not m:
            continue
        host = m.group(1).lower()
        soc = impersonation._social(url)
        target = f"{soc[0]}:{soc[1]}" if soc else None
        hit = next((r for r in ctx["risks"] if r["target"] in (host, url, target)), None)
        if hit is None and not soc and not impersonation._is_official(host, ctx["official"]):
            sim = impersonation.similarity(host, ctx["names"], ctx["official"])
            if sim["score"] >= 0.9 and host not in {c["hostname"] for c in ctx["inputs"]["competitors"]}:
                hit = {"target": host, "verdict": "unchecked", "risk": "unknown", "candidate_id": None,
                       "check": {"explanation": f"Not yet checked; the name is {sim['reason']}."}}
        if hit and hit["target"] not in seen:
            seen.add(hit["target"])
            out.append({"statement": url, "start": None, "end": None, "category": None, "entity": "brand",
                        "status": "IMPERSONATION_RISK", "issue_type": "impersonation",
                        "claim_ids": [hit["candidate_id"]] if hit.get("candidate_id") else [], "ai_values": [],
                        "confidence": 0.8 if hit["risk"] == "high" else 0.6 if hit["risk"] == "medium" else 0.4,
                        "explanation": f"The answer points to {hit['target']} ({hit['verdict'].replace('_', ' ')}, risk "
                                       f"{hit['risk']}). " + ((hit.get("check") or {}).get("explanation") or "")})
    return out


def run(org_id: str, project: Dict[str, Any], *, observation_ids: Optional[List[str]] = None, limit: int = 2000) -> int:
    """Check new answers, and re-check all answers whenever approved knowledge changes (registry hash)."""
    from app.ai_visibility import store as aiv

    pid = project["project_id"]
    ctx = context(org_id, project)
    ids = observation_ids or store.observations_to_check(org_id, pid, METHOD, ctx["registry_hash"], limit=limit)
    n = 0
    for oid in ids:
        obs = aiv.get_observation(org_id, pid, oid)
        if obs is None or obs["status"] != "SUCCESS":
            continue
        store.save_factchecks(org_id, pid, obs, check_observation(obs, ctx), METHOD, ctx["registry_hash"])
        n += 1
    return n


def check_text(org_id: str, project: Dict[str, Any], text: str) -> List[Dict[str, Any]]:
    """FactCheck arbitrary text (a content draft). Used to stop drafts from overriding approved facts."""
    ctx = context(org_id, project)
    return check_observation({"raw_content": text, "prompt_text": "", "brand_mentioned": False, "citations": [],
                              "text_links": []}, ctx)
