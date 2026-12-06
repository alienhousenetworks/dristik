"""Run the grader's unbranded prompts against configured AI engines and summarise what was observed.

A probe counts as measured only when the engine returned a live answer. Visibility is the share of
measured probes whose cited sources include the domain, with the sample size beside it. A probe
that failed or was not run is never counted as "not cited".
"""
from __future__ import annotations

import logging
from collections import Counter
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)

ENGINE_PREFERENCE = ("perplexity", "chatgpt", "gemini", "claude", "copilot", "grok", "deepseek", "groq")
ENGINE_LABEL = {
    "perplexity": "Perplexity", "chatgpt": "ChatGPT", "gemini": "Gemini", "claude": "Claude",
    "copilot": "Copilot", "grok": "Grok", "deepseek": "DeepSeek", "groq": "Groq",
}
TENANT = "public_grader"


def configured_engines(limit: int) -> List[str]:
    """Engine ids with a live adapter, search-grounded engines first."""
    try:
        from app.geo.adapters.registry import get_available_adapters

        adapters = [a for a in get_available_adapters() if a is not None and a.is_configured()]
    except Exception:
        logger.warning("AI adapter discovery failed", exc_info=True)
        return []
    ids = []
    for a in sorted(adapters, key=lambda a: (not getattr(a, "supports_web_search", False),
                                             ENGINE_PREFERENCE.index(a.engine_id) if a.engine_id in ENGINE_PREFERENCE else 99)):
        if a.engine_id not in ids:
            ids.append(a.engine_id)
    return ids[:limit]


def _evaluator() -> Callable[..., Any]:
    from app.geo.citations.live import get_live_ai_citation_engine

    return get_live_ai_citation_engine().evaluate_query


def run_probes(domain: str, prompts: List[str], engines: List[str], *, budget_usd: float,
               evaluate: Optional[Callable[..., Any]] = None) -> Dict[str, Any]:
    """Evaluate every prompt on every engine until the per-grade budget is spent."""
    evaluate = evaluate or _evaluator()
    probes: List[Dict[str, Any]] = []
    spent = 0.0
    dispatched = 0
    budget_stopped = False
    for prompt in prompts:
        for engine in engines:
            if spent >= budget_usd > 0:
                budget_stopped = True
                probes.append({"engine": engine, "prompt": prompt, "status": "BUDGET_EXCEEDED", "cited": None,
                               "mentioned": None, "rank": None, "cited_url": None, "cited_domains": [],
                               "snippet": None, "cost_usd": 0.0, "reason": "Per-check budget reached."})
                continue
            try:
                r = evaluate(domain, prompt, engine, [], tenant_id=TENANT, use_cache=True)
            except Exception:
                logger.warning("Grader probe failed engine=%s", engine, exc_info=True)
                probes.append({"engine": engine, "prompt": prompt, "status": "FAILED", "cited": None,
                               "mentioned": None, "rank": None, "cited_url": None, "cited_domains": [],
                               "snippet": None, "cost_usd": 0.0, "reason": "The engine call failed."})
                continue
            cost = float(getattr(r, "estimated_cost_usd", 0.0) or 0.0)
            spent += cost
            live = bool(getattr(r, "is_live", False)) and getattr(r, "status", "") == "MEASURED"
            if not getattr(r, "cache_hit", False) and (live or cost > 0):
                dispatched += 1  # a call that reached the provider; unconfigured engines make none
            probes.append({
                "engine": engine,
                "prompt": prompt,
                "status": "MEASURED" if live else "UNAVAILABLE",
                "cited": bool(r.is_cited) if live else None,
                "mentioned": bool(getattr(r, "is_mentioned", False)) if live else None,
                "rank": r.citation_rank if live else None,
                "cited_url": r.cited_url if live else None,
                "cited_domains": list(getattr(r, "cited_domains", []) or [])[:10] if live else [],
                "snippet": (r.extracted_snippet or "")[:280] if live else None,
                "cost_usd": round(cost, 6),
                "cache_hit": bool(getattr(r, "cache_hit", False)),
                "reason": None if live else (getattr(r, "notice", None) or "No live answer."),
            })
    return {"probes": probes, "spent_usd": round(spent, 6), "dispatched": dispatched, "budget_stopped": budget_stopped}


def summarise(domain: str, run: Dict[str, Any], engines: List[str]) -> Dict[str, Any]:
    probes = run["probes"]
    measured = [p for p in probes if p["status"] == "MEASURED"]
    per_engine = []
    for engine in engines:
        mine = [p for p in measured if p["engine"] == engine]
        attempted = [p for p in probes if p["engine"] == engine]
        cited = sum(1 for p in mine if p["cited"])
        per_engine.append({
            "engine": engine,
            "label": ENGINE_LABEL.get(engine, engine),
            "measured": len(mine),
            "attempted": len(attempted),
            "cited": cited,
            "mentioned": sum(1 for p in mine if p["mentioned"]),
            "visibility_pct": round(cited / len(mine) * 100, 1) if mine else None,
            "status": "MEASURED" if mine else ("UNAVAILABLE" if attempted else "NOT_MEASURED"),
        })
    others: Counter = Counter()
    own = domain.lower()
    for p in measured:
        for host in p["cited_domains"]:
            if host != own and not host.endswith("." + own):
                others[host] += 1
    cited = sum(1 for p in measured if p["cited"])
    return {
        "status": "MEASURED" if measured else "UNAVAILABLE",
        "measured_probes": len(measured),
        "attempted_probes": len(probes),
        "cited_probes": cited,
        "mentioned_probes": sum(1 for p in measured if p["mentioned"]),
        "visibility_pct": round(cited / len(measured) * 100, 1) if measured else None,
        "per_engine": per_engine,
        "cited_instead": [{"domain": d, "answers": n} for d, n in others.most_common(8)],
        "probes": probes,
        "spent_usd": run["spent_usd"],
        "budget_stopped": run["budget_stopped"],
        "method": "Share of live answers whose cited sources include this domain. A brand named in the text "
                  "without a link counts as a mention, not a citation.",
    }
