"""Multi-turn conversation journeys: definition, execution with real conversation history, analysis.

A conversation is a tree of turns: each follow-up has a parent (by default the previous turn). When
an engine's API takes earlier messages, each turn is sent with its ancestors' questions *and the
answers that engine gave*, so the engine sees the conversation as a person would have had it
(``CONTEXTUAL``). Engines without a conversation API answer each turn on its own (``INDEPENDENT``);
that is recorded on every result and shown, never hidden. A turn whose parent failed is not sent
(``SKIPPED``): sending it without the parent's answer would not be the conversation being measured.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from typing import Any, Dict, List, Optional

from app.journeys import intent as intent_mod
from app.journeys import store

logger = logging.getLogger(__name__)

MAX_TURNS = 10
MAX_ENGINES = 5
MAX_LOCATIONS = 3
FUNNEL = ("informational", "commercial_investigation", "local", "comparison", "transactional", "navigational")


# ------------------------------------------------------------------------------ definition
def _names(project: Dict[str, Any]) -> Dict[str, List[str]]:
    b = project.get("brand") or {}
    brand = [n for n in [b.get("brand_name"), *(b.get("aliases") or [])] if n]
    comps = [c.get("name") or c.get("hostname", "").split(".")[0] for c in project.get("competitors") or []]
    return {"brand": brand, "competitors": [c for c in comps if c]}


def clean(project: Dict[str, Any], body: Dict[str, Any], *, partial: bool = False) -> Dict[str, Any]:
    from app.ai_visibility import engines as eng
    from app.ai_visibility.store import normalize_location

    out: Dict[str, Any] = {}
    if "name" in body or not partial:
        name = str(body.get("name") or "").strip()[:120]
        if not name:
            raise ValueError("Give the conversation a name.")
        out["name"] = name
    if "description" in body:
        out["description"] = str(body.get("description") or "").strip()[:500]
    if "engines" in body or not partial:
        engines = list(dict.fromkeys(str(e) for e in body.get("engines") or []))
        if not engines or len(engines) > MAX_ENGINES:
            raise ValueError(f"Choose 1 to {MAX_ENGINES} engines.")
        for e in engines:
            eng.engine(e)  # raises ValueError for unknown engines
        out["engines"] = engines
    if "locations" in body or not partial:
        default = next((m for m in project.get("markets") or [] if m.get("is_default")), {}) or {}
        locs = body.get("locations") or [{"country": default.get("country") or "US", "language": default.get("language") or "en"}]
        if len(locs) > MAX_LOCATIONS:
            raise ValueError(f"At most {MAX_LOCATIONS} locations.")
        out["locations"] = [normalize_location(l) for l in locs]
    if "turns" in body or not partial:
        out["turns"] = clean_turns(project, body.get("turns") or [])
    if "source" in body:
        out["source"] = "suggested" if body.get("source") == "suggested" else "manual"
    return out


def clean_turns(project: Dict[str, Any], raw: List[Any]) -> List[Dict[str, Any]]:
    if not 2 <= len(raw) <= MAX_TURNS:
        raise ValueError(f"A conversation has 2 to {MAX_TURNS} turns.")
    names = _names(project)
    out = []
    for i, t in enumerate(raw):
        t = t if isinstance(t, dict) else {"prompt_text": t}
        text = " ".join(str(t.get("prompt_text") or "").split())
        if not 3 <= len(text) <= 400:
            raise ValueError(f"Turn {i + 1} must be 3 to 400 characters.")
        if "{" in text or "}" in text:
            raise ValueError(f"Turn {i + 1} contains a placeholder; conversation turns are sent exactly as written.")
        parent = t.get("parent_index", i - 1 if i else None)
        if i == 0:
            parent = None
        elif parent is None or not isinstance(parent, int) or not 0 <= parent < i:
            raise ValueError(f"Turn {i + 1} must follow an earlier turn.")
        given = str(t.get("intent") or "")
        cls = intent_mod.classify(text, brand_names=names["brand"], competitor_names=names["competitors"])
        out.append({"turn_id": t.get("turn_id") if isinstance(t.get("turn_id"), str) else None, "prompt_text": text,
                    "parent_index": parent,
                    "intent": given if given in intent_mod.INTENTS else cls["intent"],
                    "intent_source": "customer" if given in intent_mod.INTENTS else "classified"})
    return out


def create(org_id: str, project: Dict[str, Any], body: Dict[str, Any], actor: str) -> Dict[str, Any]:
    data = clean(project, body)
    cid = store.insert_conversation(org_id, project["project_id"], data, data["turns"], actor)
    return detail(org_id, project, cid)


def update(org_id: str, project: Dict[str, Any], cid: str, body: Dict[str, Any]) -> Dict[str, Any]:
    if not store.get_conversation(org_id, project["project_id"], cid):
        raise KeyError(cid)
    data = clean(project, body, partial=True)
    if "status" in body:
        if body["status"] not in ("active", "archived"):
            raise ValueError("Status must be active or archived.")
        data["status"] = body["status"]
    store.update_conversation(org_id, project["project_id"], cid, data, data.get("turns"))
    return detail(org_id, project, cid)


def _tree(turns: List[Dict[str, Any]], names: Dict[str, List[str]]) -> List[Dict[str, Any]]:
    by_id = {t["turn_id"]: t for t in turns}
    topic = intent_mod.topic_of([t["prompt_text"] for t in turns])
    out = []
    for t in turns:
        cls = intent_mod.classify(t["prompt_text"], brand_names=names["brand"], competitor_names=names["competitors"])
        own = intent_mod.topic_tokens(t["prompt_text"])
        parent = by_id.get(t["parent_turn_id"] or "")
        depth, p = 0, parent
        while p:
            depth += 1
            p = by_id.get(p["parent_turn_id"] or "")
        if not own:
            link = "implicit"  # "Which supports Indian businesses?" only makes sense after the earlier turns
        elif set(topic["terms"]) & own:
            link = "shared_topic"
        else:
            link = "new_subject"
        shift = None
        if parent:
            pc = intent_mod.classify(parent["prompt_text"], brand_names=names["brand"], competitor_names=names["competitors"])
            shift = intent_mod.facet_shift(pc, cls)
        out.append({**{k: t[k] for k in ("turn_id", "ordinal", "prompt_text", "parent_turn_id", "intent", "intent_source")},
                    "intent_label": intent_mod.INTENTS.get(t["intent"], t["intent"]), "facets": cls["facets"],
                    "named_entities": cls["named_entities"], "depth": depth, "topic_link": link,
                    "subject_terms": sorted(own), "follow_up": shift,
                    "children": [c["turn_id"] for c in turns if c["parent_turn_id"] == t["turn_id"]]})
    return out


def detail(org_id: str, project: Dict[str, Any], cid: str) -> Dict[str, Any]:
    conv = store.get_conversation(org_id, project["project_id"], cid)
    if not conv:
        raise KeyError(cid)
    turns = store.turns(org_id, project["project_id"], cid)
    return {**conv, "topic": intent_mod.topic_of([t["prompt_text"] for t in turns]),
            "turns": _tree(turns, _names(project)), "runs": store.runs(org_id, project["project_id"], cid, limit=50)}


# ------------------------------------------------------------------------------ execution
def _order(turns: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Parents before children (turns are stored that way, but do not rely on it)."""
    done, out = set(), []
    pending = list(turns)
    while pending:
        progressed = False
        for t in list(pending):
            if t["parent_turn_id"] is None or t["parent_turn_id"] in done:
                out.append(t)
                done.add(t["turn_id"])
                pending.remove(t)
                progressed = True
        if not progressed:
            raise ValueError("The conversation's turns form a cycle.")
    return out


def planned(org_id: str, project: Dict[str, Any], cid: str, engine_keys: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    from app.ai_visibility.store import location_key

    conv = store.get_conversation(org_id, project["project_id"], cid)
    if not conv:
        raise KeyError(cid)
    engines = [e for e in conv["engines"] if not engine_keys or e in engine_keys]
    return [{"engine_key": e, "location": loc, "location_key": location_key(loc)} for e in engines for loc in conv["locations"]]


async def run(org_id: str, project_id: str, cid: str, actor: str, engine_keys: Optional[List[str]] = None) -> List[str]:
    """Execute every turn for each (engine, location). Returns the run ids; none while this conversation is already running."""
    from app.workspace import run_lease

    lease = run_lease.acquire(f"journey:{org_id}:{project_id}:{cid}")
    if lease is None:
        return []
    try:
        store.fail_interrupted_runs(org_id, project_id, cid)
        return await _run(org_id, project_id, cid, actor, engine_keys, lease)
    finally:
        store.fail_interrupted_runs(org_id, project_id, cid)  # nothing to close unless this run raised or was cancelled
        lease.release()


async def _run(org_id: str, project_id: str, cid: str, actor: str, engine_keys: Optional[List[str]], lease: Any) -> List[str]:
    from app.ai_visibility import engines as eng
    from app.ai_visibility import extraction
    from app.ai_visibility.runner import brand_inputs
    from app.journeys import fanout
    from app.workspace.store import get_registry

    project = get_registry().get_project(org_id, project_id)
    inputs = brand_inputs(project)
    turns = _order(store.turns(org_id, project_id, cid))
    run_ids = []
    from app.domain.commercial import plan_limits

    for slot in planned(org_id, project, cid, engine_keys):
        if plan_limits.citation_allowance(org_id, len(turns))["allowed"] < len(turns):
            break  # a conversation is only useful complete; the plan's monthly checks do not cover this one
        rid = store.insert_run(org_id, project_id, cid, slot["engine_key"], slot["location_key"], actor)
        run_ids.append(rid)
        answers: Dict[str, Optional[str]] = {}
        ok = failed = 0
        modes = set()
        for t in turns:
            lease.renew()
            history: List[Dict[str, Any]] = []
            chain, p = [], t["parent_turn_id"]
            by_id = {x["turn_id"]: x for x in turns}
            while p:
                chain.insert(0, by_id[p])
                p = by_id[p]["parent_turn_id"]
            row: Dict[str, Any] = {"run_id": rid, "conversation_id": cid, "turn_id": t["turn_id"],
                                   "parent_turn_id": t["parent_turn_id"], "ordinal": t["ordinal"],
                                   "prompt_text": t["prompt_text"], "engine_key": slot["engine_key"],
                                   "location_key": slot["location_key"]}
            if any(not answers.get(a["turn_id"]) for a in chain):
                store.insert_result(org_id, project_id, {**row, "status": "SKIPPED",
                                                         "error": "An earlier turn in this branch got no answer, so this "
                                                                  "follow-up was not sent."})
                failed += 1
                continue
            for a in chain:
                history += [{"role": "user", "content": a["prompt_text"]}, {"role": "assistant", "content": answers[a["turn_id"]]}]
            try:
                from app.data_platform.ai_ledger import ai_context

                with ai_context(org_id, feature="ai_visibility", project_id=project_id):
                    res = await eng.execute(org_id, slot["engine_key"], t["prompt_text"], slot["location"], history=history or None)
            except Exception as exc:  # noqa: BLE001 - execute never raises, but a run must not die mid-way
                res = {"status": "FAILED", "error": f"{type(exc).__name__}: {exc}"[:300], "raw_content": ""}
            if res.get("conversation_mode"):
                modes.add(res["conversation_mode"])
            text = res.get("raw_content") or ""
            if res.get("status") != "SUCCESS" or not text:
                answers[t["turn_id"]] = None
                failed += 1
                store.insert_result(org_id, project_id, {**row, "status": res.get("status") or "FAILED",
                                                         "error": res.get("error"), "conversation_mode": res.get("conversation_mode")})
                if res.get("blocked"):
                    break  # budget or credits: stop this run
                continue
            answers[t["turn_id"]] = text
            ok += 1
            ext = extraction.extract(text, res.get("citations") or [], brand=inputs["brand"], competitors=inputs["competitors"])
            queries = [q for q in (res.get("provider_metadata") or {}).get("web_search_queries") or [] if isinstance(q, str)]
            store.insert_result(org_id, project_id, {
                **row, "status": "SUCCESS", "conversation_mode": res.get("conversation_mode"), "raw_content": text,
                "citations": [{k: c.get(k) for k in ("url", "host", "position", "ownership")} for c in ext["citations"]],
                "brand_mentioned": ext["brand"]["mentioned"], "brand_position": ext["brand"]["position"],
                "brand_recommended": ext["brand"]["recommended"], "brand_cited": ext["brand"]["cited"],
                "competitors": [{k: c.get(k) for k in ("name", "hostname", "mentioned", "position", "recommended", "cited")}
                                for c in ext["competitors"]],
                "provider_queries": queries, "model_version": res.get("model_version")})
            for q in queries:
                fanout.record(org_id, project_id, parent_text=t["prompt_text"], query_text=q, source_type="provider_search_query",
                              engine_key=slot["engine_key"], parent_turn_id=t["turn_id"],
                              evidence={"run_id": rid, "turn_id": t["turn_id"], "engine_key": slot["engine_key"]})
        mode = "CONTEXTUAL" if "CONTEXTUAL" in modes else ("INDEPENDENT" if modes else None)
        status = "COMPLETED" if not failed else ("PARTIAL" if ok else "FAILED")
        store.finish_run(rid, status, mode, ok, failed)
    return run_ids


# ------------------------------------------------------------------------------ analysis
def _persistence(rows: List[Dict[str, Any]], pick) -> Dict[str, Any]:
    answered = [r for r in rows if r["status"] == "SUCCESS"]
    flags = [bool(pick(r)) for r in answered]
    first = next((i for i, f in enumerate(flags) if f), None)
    after = flags[first + 1:] if first is not None else []
    dropped = next((answered[first + 1 + i]["ordinal"] for i, f in enumerate(after) if not f), None) if first is not None else None
    return {"answered_turns": len(answered), "turns_mentioned": sum(flags),
            "mention_rate": round(sum(flags) / len(flags) * 100, 1) if flags else None,
            "first_mention_turn": answered[first]["ordinal"] + 1 if first is not None else None,
            "retained_after_first": round(sum(after) / len(after) * 100, 1) if after else None,
            "dropped_at_turn": dropped + 1 if dropped is not None else None,
            "mentioned_in_last_turn": flags[-1] if flags else None}


def journey(rows: List[Dict[str, Any]], tree: List[Dict[str, Any]]) -> Dict[str, Any]:
    """One run (one engine, one location): timeline, follow-up effects and persistence."""
    rows = sorted(rows, key=lambda r: r["ordinal"])
    by_turn = {r["turn_id"]: r for r in rows}
    meta = {t["turn_id"]: t for t in tree}
    timeline = []
    for r in rows:
        parent = by_turn.get(r["parent_turn_id"] or "")
        effect = None
        if parent and parent["status"] == "SUCCESS" and r["status"] == "SUCCESS":
            pm, cm = bool(parent["brand_mentioned"]), bool(r["brand_mentioned"])
            effect = "kept" if pm and cm else "gained" if cm else "lost" if pm else "still_absent"
        comps = [c for c in r["competitors"] if c.get("mentioned")]
        timeline.append({**{k: r[k] for k in ("result_id", "turn_id", "parent_turn_id", "ordinal", "prompt_text", "status",
                                               "error", "conversation_mode", "brand_mentioned", "brand_position",
                                               "brand_recommended", "brand_cited", "provider_queries", "observed_at")},
                         "excerpt": (r["raw_content"] or "")[:400], "citations": r["citations"][:10],
                         "competitors_mentioned": [{"name": c["name"], "hostname": c["hostname"], "position": c.get("position")}
                                                   for c in comps],
                         "intent": (meta.get(r["turn_id"]) or {}).get("intent"),
                         "facets": (meta.get(r["turn_id"]) or {}).get("facets") or {},
                         "follow_up": (meta.get(r["turn_id"]) or {}).get("follow_up"), "brand_effect": effect})
    hosts = sorted({c["hostname"] for r in rows for c in r["competitors"] if c.get("hostname")})
    names = {c["hostname"]: c["name"] for r in rows for c in r["competitors"] if c.get("hostname")}
    return {"timeline": timeline, "brand": _persistence(rows, lambda r: r["brand_mentioned"]),
            "competitors": [{"hostname": h, "name": names.get(h) or h,
                             **_persistence(rows, lambda r, h=h: any(c.get("hostname") == h and c.get("mentioned")
                                                                     for c in r["competitors"]))} for h in hosts]}


def analysis(org_id: str, project: Dict[str, Any], cid: str) -> Dict[str, Any]:
    d = detail(org_id, project, cid)
    runs = d["runs"]
    results = store.results(org_id, project["project_id"], cid=cid)
    by_run: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in results:
        by_run[r["run_id"]].append(r)
    latest: Dict[tuple, Dict[str, Any]] = {}
    for run in runs:  # newest first
        if run["status"] == "RUNNING":
            continue
        latest.setdefault((run["engine_key"], run["location_key"]), run)
    journeys = [{"run": run, **journey(by_run[run["run_id"]], d["turns"])} for run in latest.values()]
    history = [{"run_id": run["run_id"], "engine_key": run["engine_key"], "location_key": run["location_key"],
                "started_at": run["started_at"], "status": run["status"], "conversation_mode": run["conversation_mode"],
                "brand": _persistence(by_run[run["run_id"]], lambda r: r["brand_mentioned"])}
               for run in runs if run["status"] != "RUNNING"]
    effects: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for j in journeys:
        for step in j["timeline"]:
            if step["brand_effect"]:
                effects[step["turn_id"]][step["brand_effect"]] += 1
    follow_ups = [{"turn_id": t["turn_id"], "ordinal": t["ordinal"], "prompt_text": t["prompt_text"],
                   "follow_up": t["follow_up"], "brand_effect": dict(effects.get(t["turn_id"], {}))}
                  for t in d["turns"] if t["parent_turn_id"]]
    return {**d, "journeys": journeys, "history": history, "follow_ups": follow_ups,
            "notes": {"contextual": "CONTEXTUAL: the engine received the earlier questions and its own earlier answers.",
                      "independent": "INDEPENDENT: this engine's API has no conversation input, so each turn was asked "
                                     "on its own. Persistence then measures repeated visibility across related questions, "
                                     "not memory within one conversation."}}


def suggestions(org_id: str, project: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Group tracked prompts that share a subject into candidate journeys, ordered along the funnel."""
    from app.ai_visibility import store as aiv

    names = _names(project)
    prompts = [p for p in aiv.list_prompts(org_id, project["project_id"]) if p.get("prompt_text")]
    groups: List[Dict[str, Any]] = []
    for p in prompts:
        toks = intent_mod.topic_tokens(p["prompt_text"])
        if not toks:
            continue
        home = next((g for g in groups if g["terms"] & toks), None)
        if home is None:
            home = {"terms": set(toks), "prompts": []}
            groups.append(home)
        home["prompts"].append(p)
    out = []
    for g in groups:
        if len(g["prompts"]) < 2:
            continue
        rows = []
        for p in g["prompts"]:
            cls = intent_mod.classify(p["prompt_text"], brand_names=names["brand"], competitor_names=names["competitors"])
            rows.append({"prompt_id": p["prompt_id"], "prompt_text": p["prompt_text"], "intent": cls["intent"]})
        rows.sort(key=lambda r: FUNNEL.index(r["intent"]))
        topic = intent_mod.topic_of([r["prompt_text"] for r in rows])
        out.append({"topic": topic["topic"], "turns": rows[:MAX_TURNS],
                    "reason": f"{len(rows)} tracked prompts share the subject “{topic['topic']}”; ordered from "
                              "research to comparison and purchase."})
    out.sort(key=lambda s: -len(s["turns"]))
    return out[:20]
