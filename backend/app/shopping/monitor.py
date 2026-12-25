"""Shopping prompt monitor: ask each configured shopping surface, keep the raw response as evidence,
extract the displayed products, link them to SKUs, and store the observation historically.

Provider calls are paid and go through the credit gateway (``research.client.call`` for DataForSEO,
``ai_visibility.engines.execute`` for Perplexity). A surface with no collection method is recorded as
UNOBSERVABLE, never as "not shown".
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.shopping import extract, matching, store, surfaces

log = logging.getLogger(__name__)
MAX_PROMPTS = 50
BLOCKING = ("BUDGET_EXCEEDED", "NOT_CONNECTED")


def clean_prompt(body: Dict[str, Any], project: Dict[str, Any]) -> Dict[str, Any]:
    text = " ".join(str(body.get("prompt_text") or "").split())
    if not 3 <= len(text) <= 300:
        raise ValueError("A shopping question must be 3 to 300 characters.")
    surf = list(dict.fromkeys(body.get("surfaces") or surfaces.DEFAULT_SURFACES))
    for s in surf:
        surfaces.surface(s)
    default = next((m for m in project.get("markets") or [] if m.get("is_default")), {}) or {}
    country = str(body.get("country") or default.get("country") or "US").upper()
    from app.workspace.markets import COUNTRIES

    if country not in COUNTRIES:
        raise ValueError(f"Unsupported country '{country}'.")
    return {"prompt_text": text, "surfaces": surf, "country": country, "category": str(body.get("category") or "")[:80]}


def add_prompt(org: str, project: Dict[str, Any], body: Dict[str, Any], actor: str) -> Dict[str, Any]:
    pid = project["project_id"]
    existing = store.prompts(org, pid)
    if len(existing) >= MAX_PROMPTS:
        raise ValueError(f"At most {MAX_PROMPTS} shopping questions per project.")
    c = clean_prompt(body, project)
    if any(p["prompt_text"].lower() == c["prompt_text"].lower() and p["country"] == c["country"] for p in existing):
        raise ValueError("This question is already monitored for that country.")
    return store.add_prompt(org, pid, c["prompt_text"], c["surfaces"], c["country"], c["category"], actor)


# ------------------------------------------------------------------------------ collection
def _dataforseo(org: str, project: Dict[str, Any], key: str, text: str, country: str) -> Dict[str, Any]:
    from app.research import client

    s = surfaces.SURFACES[key]
    market = client.market_params(project, country)
    payload = {"keyword": text, "location_code": market["location_code"], "language_code": market["language_code"]}
    if key == "google_ai_overview_shopping":
        payload["load_async_ai_overview"] = True
    res = client.call(org, s["path"], [payload], ttl=timedelta(hours=6), refresh=True, timeout=120.0)
    if res["status"] != "ESTIMATED":
        return {"status": res["status"] if res["status"] in BLOCKING else "FAILED", "reason": res.get("reason"),
                "raw": None, "answer": "", "cost_usd": res.get("cost_usd")}
    result = res.get("result") or []
    if key == "google_ai_overview_shopping":
        items = (result[0] or {}).get("items") or [] if result else []
        result = [i for i in items if isinstance(i, dict) and str(i.get("type")) == "ai_overview"]
    return {"status": "OK", "raw": result, "answer": extract.answer_text(result), "cost_usd": res.get("cost_usd")}


async def _perplexity(org: str, text: str, country: str) -> Dict[str, Any]:
    from app.ai_visibility import engines
    from app.ai_visibility.store import normalize_location

    from app.data_platform.ai_ledger import ai_context

    with ai_context(org, feature="shopping"):
        out = await engines.execute(org, "perplexity", text, normalize_location({"country": country}))
    if out.get("status") != engines.SUCCESS:
        status = "NOT_CONNECTED" if out.get("status") == engines.UNAVAILABLE else "FAILED"
        return {"status": status, "reason": out.get("error"), "raw": None, "answer": "", "cost_usd": None}
    raw = {"answer": out.get("raw_content"), "citations": out.get("citations"), "method_id": out.get("method_id"),
           "model_version": out.get("model_version")}
    return {"status": "OK", "raw": raw, "answer": out.get("raw_content") or "", "method": out.get("method_id")}


async def collect(org: str, project: Dict[str, Any], key: str, text: str, country: str) -> Dict[str, Any]:
    """One surface, one question. Returns the observation body and the displayed product rows."""
    s = surfaces.surface(key)
    base = {"surface": key, "method": s["method"], "country": country}
    if s["method"] is None:
        fs = {f: surfaces.UNOBSERVABLE for f in surfaces.FIELDS}
        return {**base, "status": "UNOBSERVABLE", "reason": s["note"], "field_status": fs, "raw": None, "answer_text": "", "rows": []}
    try:
        got = await _perplexity(org, text, country) if s["provider"] == "engine:perplexity" \
            else await asyncio.to_thread(_dataforseo, org, project, key, text, country)
    except Exception as exc:  # noqa: BLE001 - one failed call is an observation, not a crash
        log.warning("Shopping collection %s failed: %s", key, type(exc).__name__)
        got = {"status": "FAILED", "reason": f"Collection failed ({type(exc).__name__}).", "raw": None, "answer": ""}
    if got["status"] != "OK":
        return {**base, "status": got["status"], "reason": got.get("reason"), "field_status": {}, "raw": None,
                "answer_text": "", "rows": [], "cost_usd": got.get("cost_usd")}
    card_rows = extract.cards(got["raw"], country) if s["capabilities"]["product_cards"] != surfaces.UNOBSERVABLE else []
    rows = matching.merge_mentions(card_rows, extract.text_mentions(got["answer"], country))
    matching.recommended(rows, got["answer"])
    return {**base, "method": got.get("method") or s["method"], "status": "OBSERVED" if rows else "NO_PRODUCTS", "reason": None,
            "raw": got["raw"], "answer_text": got["answer"], "rows": rows, "cost_usd": got.get("cost_usd")}


def index(org: str, project: Dict[str, Any]) -> matching.Index:
    pid = project["project_id"]
    return matching.Index(store.products(org, pid), project, store.settings(org, pid))


def _save(org: str, project: Dict[str, Any], prompt: Dict[str, Any], got: Dict[str, Any], run_id: Optional[str],
          ix: matching.Index) -> str:
    for r in got["rows"]:
        matching.match_row(r, ix)
    if got["status"] in ("OBSERVED", "NO_PRODUCTS"):
        got["field_status"] = surfaces.field_status(got["surface"], got["rows"], got["answer_text"])
    return store.insert_observation(org, project["project_id"], {
        "run_id": run_id, "prompt_id": prompt["prompt_id"], "prompt_text": prompt["prompt_text"], "surface": got["surface"],
        "method": got.get("method"), "country": got["country"], "status": got["status"], "reason": got.get("reason"),
        "field_status": got.get("field_status"), "answer_text": got.get("answer_text"), "raw": got.get("raw"),
        "cost_usd": got.get("cost_usd")}, got["rows"])


async def run(org: str, project: Dict[str, Any], *, prompt_ids: Optional[List[str]] = None, surface_keys: Optional[List[str]] = None,
              trigger: str = "manual") -> Dict[str, Any]:
    from app.workspace import run_lease

    pid = project["project_id"]
    lease = run_lease.acquire(f"shopping:{org}:{pid}")
    if lease is None:
        return {"run_id": None, "status": "ALREADY_RUNNING"}
    try:
        store.fail_interrupted_runs(org, pid)
        return await _run(org, project, lease, prompt_ids, surface_keys, trigger)
    finally:
        store.fail_interrupted_runs(org, pid)  # nothing to close unless this run raised or was cancelled
        lease.release()


async def _run(org: str, project: Dict[str, Any], lease: Any, prompt_ids: Optional[List[str]], surface_keys: Optional[List[str]],
               trigger: str) -> Dict[str, Any]:
    pid = project["project_id"]
    plist = [p for p in store.prompts(org, pid, enabled_only=True) if not prompt_ids or p["prompt_id"] in prompt_ids]
    run_id = store.insert_run(org, pid, trigger)
    ix = index(org, project)
    counts = {"observations": 0, "observed": 0, "no_products": 0, "unobservable": 0, "failed": 0, "blocked": 0, "products": 0}
    blocked: Dict[str, Dict[str, Any]] = {}
    for p in plist:
        for key in p["surfaces"]:
            if surface_keys and key not in surface_keys:
                continue
            provider = surfaces.SURFACES[key]["provider"]
            if provider in blocked:  # out of credits / not connected: record once, do not keep spending
                got = {"surface": key, "method": surfaces.SURFACES[key]["method"], "country": p["country"], "rows": [],
                       "answer_text": "", "raw": None, **blocked[provider]}
            else:
                got = await collect(org, project, key, p["prompt_text"], p["country"])
                if got["status"] in BLOCKING and provider:
                    blocked[provider] = {"status": got["status"], "reason": got.get("reason")}
            await asyncio.to_thread(_save, org, project, p, got, run_id, ix)
            await asyncio.to_thread(lease.renew)
            counts["observations"] += 1
            counts["products"] += len(got["rows"])
            counts[{"OBSERVED": "observed", "NO_PRODUCTS": "no_products", "UNOBSERVABLE": "unobservable"}.get(got["status"],
                    "blocked" if got["status"] in BLOCKING else "failed")] += 1
    status = "COMPLETED" if not (counts["failed"] or counts["blocked"]) else ("FAILED" if counts["failed"] + counts["blocked"] == counts["observations"] else "PARTIAL")
    store.finish_run(org, pid, run_id, status, {**counts, "blocked_reasons": blocked})
    return {"run_id": run_id, "status": status, **counts}


def planned(org: str, pid: str, prompt_ids: Optional[List[str]] = None) -> int:
    return sum(len(p["surfaces"]) for p in store.prompts(org, pid, enabled_only=True) if not prompt_ids or p["prompt_id"] in prompt_ids)


async def run_all_due() -> int:
    """Scheduler entry: projects that enabled monitoring and whose last run is older than their frequency."""
    from app.workspace.store import ProjectNotFound, get_registry

    n = 0
    with store.connect() as c:
        rows = c.execute("SELECT org_id, project_id, data_json FROM shp_settings").fetchall()
    import json

    for r in rows:
        cfg = json.loads(r["data_json"])
        if not cfg.get("monitoring_enabled"):
            continue
        last = store.runs(r["org_id"], r["project_id"], limit=1)
        days = max(1, int(cfg.get("monitor_frequency_days") or 7))
        if last and datetime.now(timezone.utc) - datetime.fromisoformat(last[0]["started_at"]) < timedelta(days=days):
            continue
        try:
            project = get_registry().get_project(r["org_id"], r["project_id"])
            await run(r["org_id"], project, trigger="scheduled")
            n += 1
        except ProjectNotFound:
            continue
        except Exception as exc:  # one project must not stop the others
            log.warning("Shopping monitor failed for %s: %s", r["project_id"], type(exc).__name__)
    return n


# ------------------------------------------------------------------------------ matching maintenance
def rematch(org: str, project: Dict[str, Any]) -> Dict[str, int]:
    """Re-link stored rows after the catalogue changed. Rows a person confirmed or rejected are kept."""
    pid = project["project_id"]
    ix = index(org, project)
    n = {"rows": 0, "matched": 0, "possible": 0, "unmatched": 0}
    for r in store.obs_products(org, pid):
        if r["match_status"] in ("confirmed", "rejected"):
            continue
        row = {**r, "evidence": r.get("evidence") or {}, "gtins": [str(g) for g in ((r.get("evidence") or {}).get("card") or {}).get("gtins") or []],
               "checks": {k: v for k, v in (r.get("checks") or {}).items() if k == "recommended"}}
        matching.match_row(row, ix)
        store.set_match(org, pid, r["row_id"], row["matched_product_key"], row["match_status"], row["match_method"] or "",
                        row["match_score"], row["checks"], row["is_own_brand"])
        n["rows"] += 1
        n[row["match_status"]] += 1
    return n


def review_match(org: str, project: Dict[str, Any], row_id: str, decision: str, product_key: Optional[str]) -> Dict[str, Any]:
    """A person confirms a (possible) match, links a row to another SKU, or rejects the match."""
    pid = project["project_id"]
    r = store.get_obs_product(org, pid, row_id)
    if r is None:
        raise KeyError(row_id)
    ix = index(org, project)
    keep = {k: v for k, v in (r.get("checks") or {}).items() if k == "recommended"}
    if decision == "reject":
        store.set_match(org, pid, row_id, None, "rejected", "manual", None, keep, False)
        return store.get_obs_product(org, pid, row_id)  # type: ignore[return-value]
    if decision != "confirm":
        raise ValueError("decision must be confirm or reject.")
    key = product_key or r.get("matched_product_key")
    p = ix.by_key.get(key or "")
    if p is None:
        raise ValueError("Choose an active catalogue product to link.")
    row = {**r, "evidence": r.get("evidence") or {}}
    c = {**keep, **matching.checks(row, p, ix, r.get("merchant_class") or matching.classify_merchant(row, ix)),
         "variant": {"status": matching._variant(row, p, ix)[1]}}
    store.set_match(org, pid, row_id, p["product_key"], "confirmed", "manual", 1.0, c, True)
    return store.get_obs_product(org, pid, row_id)  # type: ignore[return-value]


def recent_cutoff(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=max(1, min(days, 365)))).isoformat()
