"""Query fanout: the related searches one question expands into, each with an explicit source class.

Source classes (never merged, never upgraded):

* ``PROVIDER_REPORTED``: the engine's own API said it ran this web search for the question
  (Gemini ``groundingMetadata.webSearchQueries``, Claude ``web_search`` tool input, OpenAI
  ``web_search_call`` action).
* ``OBSERVED``: seen by Dristik in real search data for the question: Google "People also ask",
  related searches, Autocomplete, or queries in the site's own Search Console that share the subject.
* ``MODEL_INFERRED``: produced by inference, not recorded anywhere: Dristik's controlled AI
  expansion, its expansion templates, or sub-questions read off an AI answer's structure.
  An inferred expansion is not a search any engine was seen to run.
"""
from __future__ import annotations

import json
import logging
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.journeys import intent as intent_mod
from app.journeys import store

logger = logging.getLogger(__name__)

CLASSES = {
    "PROVIDER_REPORTED": "The engine's API reported running this search.",
    "OBSERVED": "Seen in real search data (Google SERP features, Autocomplete or your Search Console).",
    "MODEL_INFERRED": "Inferred by Dristik. Not a recorded search by any engine.",
}
SOURCE_TYPES = {
    "provider_search_query": ("PROVIDER_REPORTED", "Search query reported by the engine's API"),
    "serp_people_also_ask": ("OBSERVED", "Google “People also ask”"),
    "serp_related_searches": ("OBSERVED", "Google related searches"),
    "autocomplete": ("OBSERVED", "Google Autocomplete"),
    "search_console_query": ("OBSERVED", "Your Search Console query sharing the subject"),
    "ai_expansion": ("MODEL_INFERRED", "Dristik controlled AI expansion"),
    "template_expansion": ("MODEL_INFERRED", "Dristik expansion templates (no AI model was available)"),
    "answer_structure": ("MODEL_INFERRED", "Sub-topic read from an AI answer's headings or questions"),
}
MAX_EXPANSION = 10
AUTOCOMPLETE_PATH = "/v3/serp/google/autocomplete/live/advanced"


def record(org_id: str, project_id: str, *, parent_text: str, query_text: str, source_type: str, engine_key: str = "",
           parent_prompt_id: Optional[str] = None, parent_turn_id: Optional[str] = None,
           evidence: Optional[Dict[str, Any]] = None, seen_at: Optional[str] = None) -> bool:
    cls, _ = SOURCE_TYPES[source_type]
    q = " ".join(str(query_text or "").split())[:300]
    pk, qk = intent_mod.key(parent_text), intent_mod.key(q)
    if len(qk) < 3 or not pk or qk == pk:
        return False
    store.upsert_fanout(org_id, project_id, parent_key=pk, parent_text=" ".join(parent_text.split())[:400], query_key=qk,
                        query_text=q, source_class=cls, source_type=source_type, engine_key=engine_key,
                        evidence=evidence, parent_prompt_id=parent_prompt_id, parent_turn_id=parent_turn_id,
                        seen_at=seen_at)
    return True


# ------------------------------------------------------------------------------ provider-reported (free)
_HEADING = re.compile(r"^\s{0,3}(?:#{1,4}\s+(.{4,90}?)\s*#*\s*$|\*\*([^*]{4,80})\*\*:?\s*$|(?:\d+\.|[-*])\s+\*\*([^*]{4,80})\*\*)", re.M)
_QUESTION = re.compile(r"(?:^|(?<=[.!\n]))\s*((?:what|how|which|why|when|where|who|is|are|can|does|should)\b[^?\n]{8,140}\?)", re.I)


def answer_structure(text: str, limit: int = 8) -> List[str]:
    """Sub-topics an answer is organised around (headings, bold list labels) and questions it poses."""
    out: List[str] = []
    for m in _HEADING.finditer(text or ""):
        h = next(g for g in m.groups() if g).strip(" :-")
        if h and not re.match(r"^(?:conclusion|summary|overview|introduction|sources?|references?|final thoughts)$", h, re.I):
            out.append(h)
    out += [m.group(1).strip() for m in _QUESTION.finditer(text or "")]
    return list(dict.fromkeys(out))[:limit]


def harvest(org_id: str, project_id: str, limit: int = 5000) -> Dict[str, int]:
    """Read provider-reported search queries and answer structure from AI visibility observations
    not scanned yet. Uses stored data only (no provider calls)."""
    from app.ai_visibility import store as aiv

    with aiv.connect() as conn:
        rows = conn.execute(
            "SELECT observation_id, prompt_id, prompt_text, engine_key, observed_at, raw_content, provider_metadata_json "
            "FROM ai_visibility_observations WHERE org_id = ? AND project_id = ? AND status = 'SUCCESS' "
            "ORDER BY observed_at DESC LIMIT ?", (org_id, project_id, limit)).fetchall()
    done = store.scanned(org_id, project_id, [r["observation_id"] for r in rows])
    counts = Counter()
    new_ids = []
    for r in rows:
        if r["observation_id"] in done:
            continue
        new_ids.append(r["observation_id"])
        meta = json.loads(r["provider_metadata_json"] or "{}")
        ev = {"observation_id": r["observation_id"], "engine_key": r["engine_key"]}
        for q in meta.get("web_search_queries") or []:
            if isinstance(q, str) and record(org_id, project_id, parent_text=r["prompt_text"], query_text=q,
                                             source_type="provider_search_query", engine_key=r["engine_key"],
                                             parent_prompt_id=r["prompt_id"], evidence=ev, seen_at=r["observed_at"]):
                counts["PROVIDER_REPORTED"] += 1
        for q in answer_structure(r["raw_content"] or ""):
            if record(org_id, project_id, parent_text=r["prompt_text"], query_text=q, source_type="answer_structure",
                      engine_key=r["engine_key"], parent_prompt_id=r["prompt_id"], evidence=ev, seen_at=r["observed_at"]):
                counts["MODEL_INFERRED"] += 1
    store.mark_scanned(org_id, project_id, new_ids)
    return {"observations_scanned": len(new_ids), **counts}


# ------------------------------------------------------------------------------ observed (search data)
def collect_search(org_id: str, project: Dict[str, Any], parent_text: str, *, market: Dict[str, Any],
                   prompt_id: Optional[str] = None, refresh: bool = False) -> Dict[str, Any]:
    """People also ask + related searches (one live Google SERP) and Autocomplete. Paid via DataForSEO."""
    from app.research import client, topics

    pid = project["project_id"]
    pk = intent_mod.key(parent_text)
    out: Dict[str, Any] = {}
    serp = topics._serp(org_id, parent_text, market, refresh)
    n = 0
    if serp["status"] == "OBSERVED":
        for kind, items in (("serp_people_also_ask", serp["people_also_ask"]), ("serp_related_searches", serp["related_searches"])):
            for q in items:
                n += record(org_id, pid, parent_text=parent_text, query_text=q, source_type=kind, parent_prompt_id=prompt_id,
                            evidence={"market": market.get("country"), "fetched_at": serp.get("fetched_at")})
    store.set_collection(org_id, pid, pk, "serp", serp["status"], serp.get("reason") or f"{n} queries")
    out["serp"] = {"status": serp["status"], "reason": serp.get("reason"), "added": n}

    res = client.call(org_id, AUTOCOMPLETE_PATH, [{"keyword": parent_text[:200], "location_code": market["location_code"],
                                                   "language_code": market["language_code"]}], refresh=refresh)
    m = 0
    if res["status"] == "ESTIMATED":
        for item in client.first_items(res):
            sug = item.get("suggestion") if item.get("type") in (None, "autocomplete") else None
            if isinstance(sug, str):
                m += record(org_id, pid, parent_text=parent_text, query_text=sug, source_type="autocomplete",
                            parent_prompt_id=prompt_id, evidence={"market": market.get("country"), "fetched_at": res.get("fetched_at")})
    status = "OBSERVED" if res["status"] == "ESTIMATED" else res["status"]
    store.set_collection(org_id, pid, pk, "autocomplete", status, res.get("reason") or f"{m} suggestions")
    out["autocomplete"] = {"status": status, "reason": res.get("reason"), "added": m}
    return out


def collect_search_console(org_id: str, project: Dict[str, Any], parent_text: str, *, prompt_id: Optional[str] = None) -> Dict[str, Any]:
    """Queries from the site's own Search Console that share the parent's subject words. Stored data only."""
    from app.workspace import search_performance

    pid = project["project_id"]
    subject = intent_mod.topic_tokens(parent_text)
    if not subject:
        return {"status": "NOT_APPLICABLE", "reason": "The question has no subject words to match.", "added": 0}
    try:
        data = search_performance.build(org_id, project, period_days=28)
    except Exception as exc:  # noqa: BLE001
        logger.info("Search Console unavailable for fanout: %s", type(exc).__name__)
        return {"status": "FAILED", "reason": "Stored Search Console data could not be read.", "added": 0}
    src = (data.get("sources") or {}).get("google_search_console") or {}
    if str(src.get("status") or "").upper() not in ("MEASURED", "STALE"):
        store.set_collection(org_id, pid, intent_mod.key(parent_text), "search_console", "NOT_CONNECTED", src.get("reason") or "")
        return {"status": "NOT_CONNECTED", "reason": src.get("reason") or "Connect Google Search Console.", "added": 0}
    n = 0
    for r in (data.get("queries") or {}).get("rows") or []:
        q = str(r.get("query") or "")
        if len(q.split()) >= 2 and subject <= intent_mod.topic_tokens(q):  # every subject word of the parent
            n += record(org_id, pid, parent_text=parent_text, query_text=q, source_type="search_console_query",
                        parent_prompt_id=prompt_id, evidence={"impressions": r.get("impressions"), "period_days": 28})
    store.set_collection(org_id, pid, intent_mod.key(parent_text), "search_console", "OBSERVED", f"{n} queries")
    return {"status": "OBSERVED", "reason": None, "added": n}


# ------------------------------------------------------------------------------ inferred (controlled expansion)
_TEMPLATES = ("free {t}", "{t} pricing", "{t} for startups", "{t} for small teams", "{t} for enterprises",
              "{t} with automation", "{t} alternatives", "{t} reviews", "how to choose {t}", "{t} comparison")


def _subject_phrase(text: str) -> str:
    subject = intent_mod.topic_tokens(text)
    from app.research.strategy import _stem

    category = {"software", "tool", "tools", "platform", "platforms", "app", "apps", "agency", "agencies", "service",
                "services", "company", "companies", "provider", "providers", "solution", "solutions"}
    words = [w for w in re.findall(r"[A-Za-z0-9][\w-]*", text) if _stem(w.lower()) in subject or w.lower() in category]
    return " ".join(words).lower() if subject else ""


def templates(parent_text: str) -> List[str]:
    t = _subject_phrase(parent_text)
    return [p.format(t=t) for p in _TEMPLATES][:MAX_EXPANSION] if t else []


async def expand(org_id: str, project: Dict[str, Any], parent_text: str, *, prompt_id: Optional[str] = None,
                 ai_fn=None) -> Dict[str, Any]:
    """Controlled expansion: a model (or, without one, templates) lists related searches a person might
    run. Always MODEL_INFERRED."""
    pid = project["project_id"]
    queries: List[str] = []
    source = "ai_expansion"
    reason = None
    try:
        queries = await (ai_fn or _model_expansion)(parent_text, project)
    except Exception as exc:  # noqa: BLE001
        reason = f"AI expansion unavailable ({type(exc).__name__})."
    if not queries:
        source, queries = "template_expansion", templates(parent_text)
        reason = reason or "No AI model is configured; used expansion templates."
    n = sum(record(org_id, pid, parent_text=parent_text, query_text=q, source_type=source, parent_prompt_id=prompt_id,
                   evidence={"method": source}) for q in queries[:MAX_EXPANSION])
    store.set_collection(org_id, pid, intent_mod.key(parent_text), "expansion", "INFERRED", reason or f"{n} queries")
    return {"status": "INFERRED", "source_type": source, "reason": reason, "added": n}


async def _model_expansion(parent_text: str, project: Dict[str, Any]) -> List[str]:
    from app.core.inference.model_router import ModelRouter

    raw = await ModelRouter().generate_structured(
        capability="query_expansion", agent_role="Search Query Expansion",
        task_contract=("List the distinct follow-up web searches a person researching this question would run, the way "
                       "an AI answer engine expands one question into sub-searches: by budget, audience, features, "
                       "location, comparison and alternatives. Short search phrases, no brand names unless the question "
                       f'has them. At most {MAX_EXPANSION}. Return JSON {{"queries": ["..."]}}.'),
        additional_context=json.dumps({"question": parent_text}), model_tier="fast_slm", max_tokens=400,
        allow_fallback=False)
    if not isinstance(raw, dict) or raw.get("status") in ("unavailable", "failed", "budget_exceeded"):
        return []
    body = raw.get("result") if isinstance(raw.get("result"), dict) else raw
    return [str(q).strip() for q in body.get("queries") or [] if isinstance(q, str) and 3 <= len(q.strip()) <= 200]


# ------------------------------------------------------------------------------ views
def parents(org_id: str, project: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Every question that has fanouts or could have them: tracked prompts, conversation turns, fanout parents."""
    from app.ai_visibility import store as aiv

    pid = project["project_id"]
    fans = store.fanouts(org_id, pid)
    by_parent: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for f in fans:
        by_parent[f["parent_key"]].append(f)
    out: Dict[str, Dict[str, Any]] = {}
    for p in aiv.list_prompts(org_id, pid):
        out.setdefault(intent_mod.key(p["prompt_text"]), {"parent_text": p["prompt_text"], "prompt_id": p["prompt_id"],
                                                         "origin": "tracked_prompt"})
    for c in store.list_conversations(org_id, pid):
        for t in store.turns(org_id, pid, c["conversation_id"]):
            out.setdefault(intent_mod.key(t["prompt_text"]), {"parent_text": t["prompt_text"], "prompt_id": None,
                                                              "origin": "conversation_turn", "conversation_id": c["conversation_id"]})
    for k, fs in by_parent.items():
        out.setdefault(k, {"parent_text": fs[0]["parent_text"], "prompt_id": fs[0]["parent_prompt_id"], "origin": "fanout_parent"})
    cols = store.collections(org_id, pid)
    rows = []
    for k, p in out.items():
        fs = by_parent.get(k, [])
        rows.append({**p, "parent_key": k, "children": len({f["query_key"] for f in fs}),
                     "by_class": dict(Counter(f["source_class"] for f in {(f["query_key"], f["source_class"]): f for f in fs}.values())),
                     "engines_reporting": sorted({f["engine_key"] for f in fs if f["source_class"] == "PROVIDER_REPORTED"}),
                     "collections": cols.get(k, {})})
    rows.sort(key=lambda r: (-r["children"], r["parent_text"]))
    return rows


def children(org_id: str, project: Dict[str, Any], parent_key: str) -> List[Dict[str, Any]]:
    """Fanout children of one parent, one row per distinct query, with every source that produced it."""
    names = _names(project)
    groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for f in store.fanouts(org_id, project["project_id"], parent_key=parent_key):
        groups[f["query_key"]].append(f)
    out = []
    for qk, fs in groups.items():
        classes = sorted({f["source_class"] for f in fs}, key=lambda c: list(CLASSES).index(c))
        cls = intent_mod.classify(fs[0]["query_text"], brand_names=names["brand"], competitor_names=names["competitors"])
        out.append({"query_key": qk, "query_text": fs[0]["query_text"], "source_classes": classes,
                    "primary_class": classes[0],
                    "sources": [{"source_class": f["source_class"], "source_type": f["source_type"],
                                 "label": SOURCE_TYPES[f["source_type"]][1], "engine_key": f["engine_key"] or None,
                                 "times_seen": f["times_seen"], "first_seen": f["first_seen"], "last_seen": f["last_seen"],
                                 "evidence": f["evidence"][-3:]} for f in fs],
                    "times_seen": sum(f["times_seen"] for f in fs if f["source_class"] != "MODEL_INFERRED"),
                    "first_seen": min(f["first_seen"] for f in fs), "last_seen": max(f["last_seen"] for f in fs),
                    "intent": cls["intent"], "facets": cls["facets"]})
    order = list(CLASSES)
    out.sort(key=lambda c: (order.index(c["primary_class"]), -c["times_seen"], c["query_text"]))
    return out


def _names(project: Dict[str, Any]) -> Dict[str, List[str]]:
    from app.journeys.conversations import _names as n

    return n(project)


def recent_cutoff(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
