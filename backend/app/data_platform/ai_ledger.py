"""AI execution ledger: every model call, attributed and priced, with budgets.

Two choke points feed it, so features do not need their own accounting:
* ``ModelRouter._generate_chat_completion`` — every platform model call (audits, workflows, Content Studio, outreach,
  the BI analyst, source classification, FactCheck …);
* the AI-visibility engine adapters' ``execute_query`` wrapper — every live query to ChatGPT, Gemini, Perplexity, ….

Attribution comes from ``ai_context`` (organisation, project, feature, workflow, execution), set at each feature's entry
point; the organisation falls back to the inference tenant context. Calls with no organisation are recorded under
``__platform__`` so nothing goes uncounted. Cost is the provider-billed amount when the provider returns one, otherwise an
estimate from the rate card (``cost_basis`` says which); unpriced calls keep ``cost_usd`` empty rather than zero.
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterator, List, Optional

from app.data_platform import store

logger = logging.getLogger(__name__)
PLATFORM = "__platform__"
ACTUAL_BASES = {"provider_billed", "local_self_hosted"}

_CTX: ContextVar[Dict[str, Any]] = ContextVar("dristik_ai_context", default={})

FEATURES = {
    "site_audit": "Site audits", "ai_visibility": "AI Visibility tracking", "workflows": "Workflows", "content_studio": "GEO Content Studio",
    "citation_outreach": "Citation outreach", "bi_analyst": "Conversational Analyst", "source_intelligence": "Source classification",
    "factcheck": "FactCheck", "readiness": "AI Readiness Grader", "agency_pitch": "Agency pitches", "shopping": "AI Shopping",
    "ask_ai": "Ask AI", "geo_monitoring": "Scheduled GEO monitoring",
    "unattributed": "Not attributed",
}


class BudgetExceeded(RuntimeError):
    def __init__(self, budget: Dict[str, Any], spent: float, metric: str):
        self.budget, self.spent, self.metric = budget, spent, metric
        lim = budget.get("limit_usd") if metric == "usd" else budget.get("limit_calls")
        scope = FEATURES.get(budget["feature"], budget["feature"]) if budget["feature"] != "*" else "all AI features"
        super().__init__(f"The {budget['period']} AI budget for {scope} is used up ({'$' if metric == 'usd' else ''}{spent:,.4g} of "
                         f"{'$' if metric == 'usd' else ''}{lim:,.4g}{'' if metric == 'usd' else ' calls'}).")


@contextmanager
def ai_context(org_id: Optional[str] = None, *, feature: Optional[str] = None, project_id: Optional[str] = None,
               workflow_id: Optional[str] = None, execution_id: Optional[str] = None) -> Iterator[Dict[str, Any]]:
    """Attribute AI calls made inside this block. Inner values override outer ones; missing values are inherited."""
    cur = dict(_CTX.get())
    for k, v in (("org_id", org_id), ("feature", feature), ("project_id", project_id), ("workflow_id", workflow_id),
                 ("execution_id", execution_id)):
        if v:
            cur[k] = v
    token = _CTX.set(cur)
    try:
        yield cur
    finally:
        _CTX.reset(token)


def current() -> Dict[str, Any]:
    ctx = dict(_CTX.get())
    if not ctx.get("org_id"):
        try:
            from app.core.inference.llm_client import get_active_tenant_id

            t = get_active_tenant_id()
            if t and t != "__global__":
                ctx["org_id"] = t
        except Exception:  # noqa: BLE001
            pass
    return ctx


# ------------------------------------------------------------------------------ recording
def record(*, source: str, provider: Optional[str], model: Optional[str], input_tokens: int = 0, output_tokens: int = 0,
           cached_tokens: int = 0, cache_hit: bool = False, provider_cost_usd: Optional[float] = None, estimated_cost_usd: Optional[float] = None,
           latency_ms: Optional[float] = None, status: str = "ok", error: Optional[str] = None, capability: Optional[str] = None,
           requests: int = 1) -> Optional[str]:
    """Never raises: accounting must not break the call it accounts for."""
    try:
        ctx = current()
        if status == "not_sent":
            cost, basis, requests = 0.0, "not_sent", 0
        elif cache_hit:
            cost, basis, requests = 0.0, "cache_hit", 0
        elif provider_cost_usd is not None:
            cost, basis = float(provider_cost_usd), "provider_billed"
        else:
            from app.core.inference.pricing import price_call_from_settings

            q = price_call_from_settings(provider=provider, model=model, input_tokens=int(input_tokens or 0), output_tokens=int(output_tokens or 0),
                                         cache_read_tokens=int(cached_tokens or 0))
            cost, basis = q.cost_usd, q.basis
            if cost is None and estimated_cost_usd is not None:
                cost, basis = float(estimated_cost_usd), "adapter_estimate"
        cid = store.new_id("aic")
        store.insert("dp_ai_calls", {
            "call_id": cid, "org_id": ctx.get("org_id") or PLATFORM, "project_id": ctx.get("project_id"),
            "feature": ctx.get("feature") or "unattributed", "workflow_id": ctx.get("workflow_id"), "execution_id": ctx.get("execution_id"),
            "source": source, "provider": provider, "model": model, "capability": capability, "input_tokens": int(input_tokens or 0),
            "output_tokens": int(output_tokens or 0), "cached_tokens": int(cached_tokens or 0), "requests": int(requests), "cache_hit": int(cache_hit),
            "cost_usd": None if cost is None else round(float(cost), 8), "cost_basis": basis, "latency_ms": latency_ms, "status": status,
            "error": (error or "")[:300] or None, "created_at": store.now()})
        return cid
    except Exception:  # noqa: BLE001
        logger.warning("AI ledger write failed", exc_info=True)
        return None


def record_router_response(resp: Dict[str, Any], *, capability: Optional[str] = None, error: Optional[BaseException] = None,
                           provider: Optional[str] = None, model: Optional[str] = None) -> None:
    if error is not None:
        record(source="model_router", provider=provider, model=model, status="error", error=f"{type(error).__name__}: {error}", capability=capability)
        return
    record(source="model_router", provider=resp.get("provider") or provider, model=resp.get("model") or model,
           input_tokens=int(resp.get("input_tokens") or 0), output_tokens=int(resp.get("output_tokens") or 0),
           cached_tokens=int(resp.get("cache_read_tokens") or 0), cache_hit=bool(resp.get("cache_hit") or resp.get("cached")),
           provider_cost_usd=resp.get("provider_cost_usd"), latency_ms=resp.get("latency_ms"), capability=capability)


def record_engine_response(adapter: Any, response: Any) -> None:
    """An AI-visibility engine query (live provider API call)."""
    err = getattr(response, "error", None)
    sent = bool(getattr(response, "status_code", 0)) or bool(getattr(response, "is_live", False))
    if not sent:  # refused before any request (missing key, unsupported option): nothing was billed
        record(source="ai_engine", provider=getattr(adapter, "engine_id", None), model=getattr(adapter, "model", None), status="not_sent", error=str(err) if err else None, capability="ai_visibility_query")
        return
    record(source="ai_engine", provider=getattr(adapter, "engine_id", None), model=getattr(response, "model_version", None) or getattr(adapter, "model", None),
           input_tokens=int(getattr(response, "prompt_tokens", 0) or 0), output_tokens=int(getattr(response, "completion_tokens", 0) or 0),
           estimated_cost_usd=getattr(response, "estimated_cost_usd", None), latency_ms=getattr(response, "latency_ms", None),
           status="error" if err else "ok", error=str(err) if err else None, capability="ai_visibility_query")


# ------------------------------------------------------------------------------ budgets (AI spend and call caps)
PERIODS = {"day": 1, "month": 30}


def _period_start(period: str) -> str:
    n = datetime.now(timezone.utc)
    start = n.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "month":
        start = start.replace(day=1)
    return start.isoformat(timespec="seconds")


def spent(org: str, feature: str, period: str) -> Dict[str, float]:
    q = "SELECT COALESCE(SUM(cost_usd),0) usd, COALESCE(SUM(requests),0) calls FROM dp_ai_calls WHERE org_id=? AND created_at>=?"
    a: List[Any] = [org, _period_start(period)]
    if feature != "*":
        q += " AND feature=?"
        a.append(feature)
    r = store.one(q, a) or {}
    return {"usd": float(r.get("usd") or 0), "calls": float(r.get("calls") or 0)}


def check_budget() -> None:
    """Called before a model call. Raises BudgetExceeded only for budgets in 'block' mode that are already used up."""
    ctx = current()
    org = ctx.get("org_id")
    if not org:
        return
    feature = ctx.get("feature") or "unattributed"
    try:
        budgets = store.select("SELECT * FROM dp_budgets WHERE org_id=? AND scope='ai' AND feature IN ('*', ?)", (org, feature))
    except Exception:  # noqa: BLE001
        return
    for b in budgets:
        if b["enforcement"] != "block":
            continue
        s = spent(org, b["feature"], b["period"])
        if b.get("limit_usd") is not None and s["usd"] >= float(b["limit_usd"]):
            raise BudgetExceeded(b, s["usd"], "usd")
        if b.get("limit_calls") is not None and s["calls"] >= float(b["limit_calls"]):
            raise BudgetExceeded(b, s["calls"], "calls")


def budget_status(org: str) -> List[Dict[str, Any]]:
    out = []
    for b in store.select("SELECT * FROM dp_budgets WHERE org_id=? ORDER BY scope, feature, period", (org,)):
        if b["scope"] == "ai":
            s = spent(org, b["feature"], b["period"])
            pct = max((s["usd"] / b["limit_usd"] * 100) if b.get("limit_usd") else 0, (s["calls"] / b["limit_calls"] * 100) if b.get("limit_calls") else 0)
            out.append({**b, "spent_usd": round(s["usd"], 6), "spent_calls": int(s["calls"]), "used_pct": round(pct, 1),
                        "state": "exceeded" if pct >= 100 else "warning" if pct >= b["warn_at_pct"] else "ok"})
        else:
            out.append(b)
    return out


# ------------------------------------------------------------------------------ reporting
def summary(org: str, days: int = 30, project_id: Optional[str] = None) -> Dict[str, Any]:
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
    where, a = "org_id=? AND created_at>=?", [org, since]
    if project_id:
        where += " AND project_id=?"
        a.append(project_id)
    agg = ("COUNT(*) calls, SUM(requests) requests, SUM(input_tokens) input_tokens, SUM(output_tokens) output_tokens, SUM(cached_tokens) cached_tokens, "
           "SUM(cost_usd) cost_usd, SUM(CASE WHEN cost_basis IN ('provider_billed','local_self_hosted') THEN cost_usd ELSE 0 END) actual_usd, "
           "SUM(CASE WHEN cost_usd IS NULL THEN 1 ELSE 0 END) unpriced, SUM(CASE WHEN status='error' THEN 1 ELSE 0 END) errors, "
           "SUM(cache_hit) cache_hits")

    def by(col: str, limit: int = 50) -> List[Dict[str, Any]]:
        return store.select(f"SELECT {col} key, {agg} FROM dp_ai_calls WHERE {where} GROUP BY {col} ORDER BY SUM(COALESCE(cost_usd,0)) DESC LIMIT {limit}", a)

    totals = store.one(f"SELECT {agg} FROM dp_ai_calls WHERE {where}", a) or {}
    totals = {k: (v or 0) for k, v in totals.items()}
    totals["estimated_usd"] = round(float(totals.get("cost_usd") or 0) - float(totals.get("actual_usd") or 0), 6)
    feats = by("feature")
    for f in feats:
        f["label"] = FEATURES.get(f["key"], f["key"])
    return {"days": days, "since": since, "totals": totals, "by_feature": feats, "by_model": by("COALESCE(provider,'?') || ' / ' || COALESCE(model,'?')"),
            "by_workflow": [w for w in by("workflow_id") if w["key"]], "by_day": store.select(
                f"SELECT substr(created_at,1,10) day, {agg} FROM dp_ai_calls WHERE {where} GROUP BY day ORDER BY day", a),
            "by_execution": [x for x in by("execution_id", 25) if x["key"]], "features": FEATURES}


def calls(org: str, *, feature: Optional[str] = None, execution_id: Optional[str] = None, limit: int = 200) -> List[Dict[str, Any]]:
    q, a = "SELECT * FROM dp_ai_calls WHERE org_id=?", [org]
    if feature:
        q += " AND feature=?"
        a.append(feature)
    if execution_id:
        q += " AND execution_id=?"
        a.append(execution_id)
    return store.select(q + " ORDER BY created_at DESC LIMIT ?", (*a, limit))
