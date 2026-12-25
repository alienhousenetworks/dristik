"""Workflow graph validation: the checks that must pass before a workflow can be published.

A graph is ``{nodes: [{id, type, name, config, position}], edges: [{id, source, target, port}], settings}``.
Errors block publishing; warnings are shown but do not. Every message names the node and field it is about.
"""
from __future__ import annotations

import re
from collections import defaultdict, deque
from typing import Any, Dict, List, Optional, Set

from app.workflows import catalog, expr, tools

_ID = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
DEFAULT_SETTINGS = {"max_parallel": 4, "run_timeout_minutes": 120}
MAX_NODES = 60


def _msg(errs: List[Dict[str, Any]], message: str, node: Optional[str] = None, field: Optional[str] = None) -> None:
    errs.append({"node_id": node, "field": field, "message": message})


def ancestors(edges: List[Dict[str, Any]], node_id: str) -> Set[str]:
    parents = defaultdict(set)
    for e in edges:
        parents[e["target"]].add(e["source"])
    seen: Set[str] = set()
    q = deque(parents[node_id])
    while q:
        n = q.popleft()
        if n not in seen:
            seen.add(n)
            q.extend(parents[n])
    return seen


def topo(nodes: List[Dict[str, Any]], edges: List[Dict[str, Any]]) -> Optional[List[str]]:
    ids = [n["id"] for n in nodes]
    indeg = {i: 0 for i in ids}
    out = defaultdict(list)
    for e in edges:
        if e["source"] in indeg and e["target"] in indeg:
            indeg[e["target"]] += 1
            out[e["source"]].append(e["target"])
    q = deque(sorted(i for i, d in indeg.items() if d == 0))
    order = []
    while q:
        n = q.popleft()
        order.append(n)
        for m in sorted(out[n]):
            indeg[m] -= 1
            if indeg[m] == 0:
                q.append(m)
    return order if len(order) == len(ids) else None


def _refs_ok(text: Any, allowed: Set[str], node: str, field: str, errs: List[Dict[str, Any]], trigger_inputs: Set[str]) -> None:
    for p in expr.paths_in(text):
        head = p.split(".")
        if head[0] == "nodes":
            if len(head) < 2 or head[1] not in allowed:
                _msg(errs, f"“{{{{{p}}}}}” refers to a step that does not run before this one.", node, field)
        elif head[0] not in ("trigger", "project", "run", "inputs"):
            _msg(errs, f"“{{{{{p}}}}}” must start with trigger., nodes., project. or inputs.", node, field)


def validate(graph: Dict[str, Any], *, check_network: bool = False, granted: Optional[List[str]] = None,
             org: Optional[str] = None) -> Dict[str, Any]:
    errs: List[Dict[str, Any]] = []
    warns: List[Dict[str, Any]] = []
    nodes = graph.get("nodes") or []
    edges = graph.get("edges") or []
    settings = {**DEFAULT_SETTINGS, **(graph.get("settings") or {})}
    if not nodes:
        _msg(errs, "Add a Trigger or Schedule to start the workflow.")
        return {"valid": False, "errors": errs, "warnings": warns}
    if len(nodes) > MAX_NODES:
        _msg(errs, f"A workflow can have at most {MAX_NODES} steps.")
    by_id: Dict[str, Dict[str, Any]] = {}
    for n in nodes:
        nid = n.get("id")
        if not isinstance(nid, str) or not _ID.match(nid):
            _msg(errs, f"Step id “{nid}” must start with a letter and use lowercase letters, digits and _.", nid)
            continue
        if nid in by_id:
            _msg(errs, f"Two steps share the id “{nid}”.", nid)
        if n.get("type") not in catalog.NODE_TYPES:
            _msg(errs, f"Unknown step type “{n.get('type')}”.", nid)
            continue
        by_id[nid] = n
    starts = [n for n in by_id.values() if catalog.NODE_TYPES[n["type"]].get("start")]
    if len(starts) != 1:
        _msg(errs, "A workflow needs exactly one starting step (Trigger or Schedule)." if not starts
             else "Use only one Trigger or Schedule per workflow.")
    seen_edges = set()
    good_edges = []
    for e in edges:
        s, t, port = e.get("source"), e.get("target"), e.get("port") or "out"
        if s not in by_id or t not in by_id:
            _msg(errs, "A connection points to a step that does not exist.", s if s in by_id else t)
            continue
        if s == t:
            _msg(errs, "A step cannot connect to itself.", s)
            continue
        if port not in catalog.ports(by_id[s]["type"]):
            _msg(errs, f"“{by_id[s].get('name') or s}” has no output “{port}”.", s)
            continue
        if catalog.NODE_TYPES[by_id[t]["type"]].get("start"):
            _msg(errs, "Nothing can connect into the starting step.", t)
            continue
        if (s, t, port) in seen_edges:
            continue
        seen_edges.add((s, t, port))
        good_edges.append({**e, "port": port})
    order = topo(list(by_id.values()), good_edges)
    if order is None:
        _msg(errs, "The connections form a loop. Workflows run forward only.")
    if len(starts) == 1:
        reach = {starts[0]["id"]} | {n for n in by_id if starts[0]["id"] in ancestors(good_edges, n)}
        for nid in by_id:
            if nid not in reach:
                _msg(errs, "This step is not connected to the start, so it would never run.", nid)

    trig = starts[0] if starts else None
    trigger_inputs = set((trig or {}).get("config", {}).get("inputs") or [])
    est_tokens = 0
    needed_perms: Set[str] = set()
    for nid, n in by_id.items():
        t = n["type"]
        cfg = {**catalog.defaults(t), **(n.get("config") or {})}
        allowed = ancestors(good_edges, nid)
        for f in catalog.NODE_TYPES[t]["fields"]:
            k = f["key"]
            v = cfg.get(k)
            show = f.get("show_if")
            if show and any(cfg.get(sk) != sv for sk, sv in show.items()):
                continue
            if f.get("required") and (v is None or v == "" or v == []):
                _msg(errs, f"“{f['label']}” is required.", nid, k)
                continue
            if f["type"] == "number" and v is not None:
                try:
                    num = float(v)
                except (TypeError, ValueError):
                    _msg(errs, f"“{f['label']}” must be a number.", nid, k)
                    continue
                if ("min" in f and num < f["min"]) or ("max" in f and num > f["max"]):
                    _msg(errs, f"“{f['label']}” must be between {f.get('min')} and {f.get('max')}.", nid, k)
            if f["type"] == "select" and v not in (None, "") and v not in [o[0] for o in f.get("options") or []]:
                _msg(errs, f"“{f['label']}” has an unknown value “{v}”.", nid, k)
            if f["type"] == "multiselect":
                bad = [x for x in v or [] if x not in [o[0] for o in f.get("options") or []]]
                if bad:
                    _msg(errs, f"“{f['label']}” has unknown values: {', '.join(map(str, bad))}.", nid, k)
            if f["type"] == "email_list":
                bad = [x for x in v or [] if not _EMAIL.match(str(x))]
                if bad:
                    _msg(errs, f"Not email addresses: {', '.join(map(str, bad))}.", nid, k)
            if f["type"] in ("template", "textarea"):
                _refs_ok(v, allowed, nid, k, errs, trigger_inputs)
            if f["type"] == "inputs":
                for src in v or []:
                    if src not in allowed:
                        _msg(errs, f"“{src}” does not run before this step, so its output is not available.", nid, k)
            if f["type"] == "schema" and v:
                for p in expr.check_schema(v):
                    _msg(errs, f"{f['label']}: {p}", nid, k)
        if t == "trigger" and cfg.get("mode") == "event" and cfg.get("event") not in catalog.EVENT_TYPES:
            _msg(errs, "Pick the event that starts this workflow.", nid, "event")
        if t == "schedule":
            if not _TIME.match(str(cfg.get("time") or "")):
                _msg(errs, "Time must be HH:MM (24-hour).", nid, "time")
            try:
                from zoneinfo import ZoneInfo

                ZoneInfo(str(cfg.get("timezone") or "UTC"))
            except Exception:  # noqa: BLE001
                _msg(errs, f"Unknown time zone “{cfg.get('timezone')}”.", nid, "timezone")
        if t == "data_source":
            try:
                tools.clean_args(cfg.get("tool"), cfg.get("args"))
                needed_perms.add(tools.TOOLS[cfg["tool"]]["permission"])
            except tools.ToolError as exc:
                _msg(errs, str(exc), nid, "tool")
            except KeyError:
                pass
        if t == "ai_agent":
            for tk in cfg.get("allowed_tools") or []:
                if tk not in tools.TOOLS:
                    _msg(errs, f"Unknown tool “{tk}”.", nid, "allowed_tools")
                else:
                    needed_perms.add(tools.TOOLS[tk]["permission"])
                    if tools.TOOLS[tk].get("vault") and not cfg.get("brand_vault"):
                        _msg(errs, f"“{tools.TOOLS[tk]['label']}” reads the Brand Knowledge Vault, which this agent may not access.", nid, "allowed_tools")
            if not cfg.get("output_schema"):
                _msg(warns, "No output schema: later steps receive free text, which conditions cannot test reliably.", nid, "output_schema")
        if t in catalog.AI_NODES and (t != "report" or cfg.get("executive_summary")):
            est_tokens += int(cfg.get("max_tokens") or 0) * (1 + int(cfg.get("retry_max") or 0))
            if org:
                from app.workflows import llm

                m = next((x for x in llm.models(org) if x["id"] == cfg.get("model", "platform")), None)
                if not m:
                    _msg(errs, "That model is not available to this organisation.", nid, "model")
                elif not m["available"]:
                    _msg(warns, f"{m['label']} is not available right now; runs will fail at this step until it is.", nid, "model")
        if t == "condition":
            for r in cfg.get("rules") or []:
                if r.get("op") not in catalog.CONDITION_OPERATORS:
                    _msg(errs, f"Unknown operator “{r.get('op')}”.", nid, "rules")
                path = str(r.get("path") or "")
                head = path.split(".")
                if head[0] == "nodes" and (len(head) < 2 or head[1] not in allowed):
                    _msg(errs, f"“{path}” is not the output of an earlier step.", nid, "rules")
                elif head[0] not in ("nodes", "trigger", "project", "inputs"):
                    _msg(errs, f"“{path}” must start with nodes., trigger., inputs. or project.", nid, "rules")
            outs = {e["port"] for e in good_edges if e["source"] == nid}
            if not outs:
                _msg(errs, "Connect at least one branch (true or false).", nid)
            elif len(outs) == 1:
                _msg(warns, f"Only the “{next(iter(outs))}” branch is connected; the other ends the path.", nid)
        if t == "integration":
            url = str(cfg.get("url") or "")
            if not url.startswith("https://"):
                _msg(errs, "The webhook URL must start with https://.", nid, "url")
            elif check_network:
                from app.core.security.ssrf import is_safe_url

                ok, why = is_safe_url(url)
                if not ok:
                    _msg(errs, f"That URL is not allowed: {why}.", nid, "url")
        if t == "human_approval" and not any(e["source"] == nid for e in good_edges):
            _msg(warns, "Nothing follows the approval.", nid)
    try:
        mp = int(settings.get("max_parallel"))
        if not 1 <= mp <= 8:
            _msg(errs, "Parallel steps must be between 1 and 8.", None, "max_parallel")
    except (TypeError, ValueError):
        _msg(errs, "Parallel steps must be a number.", None, "max_parallel")
    from app.domain.commercial import plan_limits

    plan_cap = plan_limits.workflow_run_tokens(org)
    try:
        own = int(settings.get("max_run_tokens") or plan_cap)  # empty = the plan's limit
        cap = min(own, plan_cap)
        if own < 1_000:
            _msg(errs, "The token limit per run must be at least 1,000.", None, "max_run_tokens")
        elif own > plan_cap:
            _msg(warns, f"Your plan allows {plan_cap:,} tokens per run, so runs stop there.", None, "max_run_tokens")
        if est_tokens > cap >= 1_000:
            _msg(warns, f"AI steps may use up to {est_tokens:,} tokens with retries, above the {cap:,} limit per run: the run stops when it reaches the limit.")
    except (TypeError, ValueError):
        _msg(errs, "The token limit per run must be a number.", None, "max_run_tokens")
    if granted is not None:
        missing = sorted(p for p in needed_perms if p not in granted and "all" not in granted)
        if missing:
            _msg(errs, f"You need the {', '.join(missing)} permission to publish a workflow that uses these tools.")
    groups = _parallel_groups(order or [], good_edges)
    return {"valid": not errs, "errors": errs, "warnings": warns, "order": order or [], "parallel_groups": groups,
            "estimated_max_tokens": est_tokens, "plan_run_tokens": plan_cap, "permissions_needed": sorted(needed_perms), "settings": settings}


def _parallel_groups(order: List[str], edges: List[Dict[str, Any]]) -> List[List[str]]:
    """Steps grouped by depth: steps in one group can run at the same time."""
    depth: Dict[str, int] = {}
    for n in order:
        ps = [e["source"] for e in edges if e["target"] == n]
        depth[n] = 1 + max((depth[p] for p in ps), default=-1)
    groups: Dict[int, List[str]] = defaultdict(list)
    for n, d in depth.items():
        groups[d].append(n)
    return [groups[d] for d in sorted(groups)]
