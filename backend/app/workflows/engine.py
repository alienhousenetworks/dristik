"""The workflow execution engine.

A run executes the graph snapshot it was created with. ``drive(run_id)`` takes the run's lease (the
distributed lock: one conditional UPDATE, renewed while working), then repeatedly:

1. stops if cancellation or a pause was requested, or the run's time limit passed;
2. finds ready steps: every parent has settled. A step runs when at least one incoming connection is
   active (its source succeeded through that port); otherwise it is skipped, and the skip is recorded;
3. runs ready steps concurrently, up to the workflow's parallel limit, each under its own timeout;
4. checkpoints every step's status, attempt, input, output, usage and error as soon as they change.

A failed step is retried after its back-off while attempts remain; then the run fails. A run whose worker
died is picked up again when the lease expires: steps caught mid-flight run again, and side effects
(emails, webhooks, inbox posts, artifacts) are recorded under idempotency keys, so none is repeated.
Approval steps (and AI steps that require approval) park the run until a person decides.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.workflows import catalog, expr, llm, store, tools

log = logging.getLogger(__name__)

TERMINAL = {"succeeded", "skipped", "failed", "cancelled", "rejected"}
LEASE_S = 90
_local_tasks: Dict[str, asyncio.Task] = {}


class StepFailed(Exception):
    """A step failed. ``retryable`` says whether another attempt can succeed."""

    def __init__(self, message: str, retryable: bool = True):
        super().__init__(message)
        self.retryable = retryable


class WaitForApproval(Exception):
    def __init__(self, output: Any = None):
        super().__init__("waiting for approval")
        self.output = output


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse(ts: Optional[str]) -> Optional[datetime]:
    return datetime.fromisoformat(ts) if ts else None


def worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:6]}"


def _cfg(node: Dict[str, Any]) -> Dict[str, Any]:
    return {**catalog.defaults(node["type"]), **(node.get("config") or {})}


def _project(org: str, pid: str) -> Dict[str, Any]:
    from app.workspace.store import get_registry

    return get_registry().get_project(org, pid)


# ------------------------------------------------------------------------------ context
def context(run: Dict[str, Any], states: Dict[str, Dict[str, Any]], project: Dict[str, Any]) -> Dict[str, Any]:
    trig = run.get("trigger") or {}
    return {
        "trigger": trig,
        "inputs": trig.get("inputs") or {},
        "nodes": {nid: (s.get("output") if s.get("status") == "succeeded" else None) or {} for nid, s in states.items()},
        "project": {"name": project.get("name"), "domain": project.get("primary_domain"), "project_id": project.get("project_id")},
        "run": {"run_id": run["run_id"], "started_at": run.get("started_at"), "workflow_id": run["workflow_id"]},
    }


class Step:
    """What a node executor receives: its config, the run context, and recorders for usage and logs."""

    def __init__(self, run: Dict[str, Any], node: Dict[str, Any], ctx: Dict[str, Any], project: Dict[str, Any], attempt: int,
                 settings: Dict[str, Any]):
        self.run, self.node, self.ctx, self.project, self.attempt = run, node, ctx, project, attempt
        self.cfg = _cfg(node)
        self.org, self.pid, self.rid, self.nid = run["org_id"], run["project_id"], run["run_id"], node["id"]
        self.settings = settings
        self.logs: List[Dict[str, Any]] = []
        self.tokens = 0
        self.cost = 0.0

    def log(self, kind: str, **detail: Any) -> None:
        self.logs.append({"at": store.now(), "kind": kind, **detail})

    def inputs(self, key: str = "input_sources") -> Dict[str, Any]:
        return {src: self.ctx["nodes"].get(src) for src in self.cfg.get(key) or []}

    def text(self, key: str) -> str:
        """A text setting with its {{…}} references filled in."""
        return str(expr.render(self.cfg.get(key) or "", self.ctx) or "")

    def tool(self, key: str, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        res = tools.run(key, self.org, self.project, args, self.run["granted"])
        store.node_usage(self.rid, self.nid, api_calls=1, external_api_calls=1 if res["external_cost"] else 0)
        self.log("tool", tool=key, args=res["args"])
        return res

    def try_tool(self, key: str, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        try:
            return self.tool(key, args)["data"]
        except tools.ToolError as exc:
            self.log("tool_unavailable", tool=key, reason=str(exc))
            return {"status": "unavailable", "reason": str(exc)}

    async def model(self, system: str, user: str, *, max_out: int = 1500) -> Dict[str, Any]:
        """One model call within the step's token and cost limits and the run's cost limit."""
        choice = self.cfg.get("model") or "platform"
        max_tokens = int(self.cfg.get("max_tokens") or 8000)
        max_cost = float(self.cfg.get("max_cost_usd") or 0.5)
        prompt_tokens = (len(system) + len(user)) // 4 + 1
        remaining = max_tokens - self.tokens - prompt_tokens
        if remaining < 150:
            raise StepFailed(f"Token limit reached ({self.tokens + prompt_tokens} of {max_tokens} tokens).", retryable=False)
        out = min(max_out, remaining)
        est = llm.estimate_cost(choice, self.org, prompt_tokens, out)
        if est is not None and self.cost + est > max_cost:
            raise StepFailed(f"Cost limit: this call could cost ${est:.4f}; the step has ${max_cost - self.cost:.4f} of ${max_cost:.2f} left.",
                             retryable=False)
        run_cap = float(self.settings.get("max_run_cost_usd") or 5)
        spent = store.get_run(None, None, self.rid)["cost_usd"]
        if est is not None and spent + est > run_cap:
            raise StepFailed(f"The run's cost limit of ${run_cap:.2f} would be exceeded (spent ${spent:.4f}).", retryable=False)
        try:
            from app.data_platform.ai_ledger import ai_context

            with ai_context(self.org, feature="workflows", project_id=self.pid, workflow_id=self.run.get("workflow_id"), execution_id=self.rid):
                res = await llm.complete(self.org, choice, system, user, max_tokens=out,
                                         timeout_s=max(5.0, float(self.cfg.get("timeout_s") or 120) - 2))
        except llm.ModelUnavailable as exc:
            raise StepFailed(str(exc), retryable=False)
        except asyncio.TimeoutError:
            raise StepFailed("The model did not answer in time.")
        except Exception as exc:  # noqa: BLE001 - provider errors are retryable
            raise StepFailed(f"The model call failed: {exc.__class__.__name__}: {str(exc)[:200]}")
        self.tokens += res["input_tokens"] + res["output_tokens"]
        self.cost += res["cost_usd"] or 0.0
        store.node_usage(self.rid, self.nid, input_tokens=res["input_tokens"], output_tokens=res["output_tokens"], cost_usd=res["cost_usd"],
                         model=f"{res.get('provider') or ''}/{res.get('model') or ''}".strip("/"), model_calls=1)
        self.log("model", model=res.get("model"), provider=res.get("provider"), input_tokens=res["input_tokens"],
                 output_tokens=res["output_tokens"], cost_usd=res["cost_usd"], cost_basis=res.get("cost_basis"))
        return res

    def effect(self, name: str) -> str:
        return f"{self.rid}:{self.nid}:{name}"

    def artifact(self, kind: str, title: str, mime: str, content: str) -> Dict[str, Any]:
        key = self.effect(f"artifact:{kind}:{title}")
        done = store.effect_done(key)
        if done:
            return done
        art = store.add_artifact(self.org, self.pid, self.rid, self.run["workflow_id"], self.nid, kind, title, mime, content)
        store.record_effect(key, self.rid, self.nid, art)
        return art


# ------------------------------------------------------------------------------ node executors
async def _trigger(s: Step) -> Tuple[Any, str]:
    return {"type": s.run["trigger_type"], **(s.run.get("trigger") or {})}, "out"


async def _data_source(s: Step) -> Tuple[Any, str]:
    try:
        res = await asyncio.to_thread(s.tool, s.cfg["tool"], s.cfg.get("args"))
    except tools.ToolError as exc:
        raise StepFailed(str(exc), retryable="not available" in str(exc))
    return {"tool": res["tool"], "args": res["args"], **(res["data"] if isinstance(res["data"], dict) else {"items": res["data"]})}, "out"


def _num(x: Any) -> Optional[float]:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


async def _seo(s: Step) -> Tuple[Any, str]:
    days = int(s.cfg.get("days") or 28)

    def work() -> Dict[str, Any]:
        out: Dict[str, Any] = {"rankings": s.try_tool("rankings", {"days": days}), "search": s.try_tool("search_performance", {"days": days}),
                               "content_decay": s.try_tool("content_decay", {"days": days})}
        import re as _re

        country = expr.render(s.cfg.get("country") or "", s.ctx).strip()[:2]
        kws = [k.strip() for raw in s.cfg.get("keyword_markets") or [] for k in _re.split(r"[,\n]", expr.render(raw, s.ctx)) if k.strip()][:10]
        out["keywords"] = [{"keyword": k, **s.try_tool("keyword_overview", {"keyword": k, "country": country})} for k in kws]
        return out

    out = await asyncio.to_thread(work)
    decay = out["content_decay"]
    out["decaying_count"] = decay.get("decaying_count") if isinstance(decay, dict) else None
    out["unavailable"] = [k for k in ("rankings", "search", "content_decay") if isinstance(out[k], dict) and out[k].get("status") in ("unavailable", "NOT_MEASURED")]
    if len(out["unavailable"]) == 3 and not out["keywords"]:
        raise StepFailed("No SEO data is available: connect Search Console or set up rank tracking.", retryable=False)
    return out, "out"


async def _geo(s: Step) -> Tuple[Any, str]:
    period = s.cfg.get("period") or "week"

    def work() -> Dict[str, Any]:
        return {"visibility": s.try_tool("ai_visibility_summary", {"period": period}),
                "citations": s.try_tool("citation_changes", {"days": 7 if period == "week" else 30}),
                "readiness": s.try_tool("readiness_overview"), "top_fixes": s.try_tool("improvement_queue", {"priority": "P1"})}

    out = await asyncio.to_thread(work)
    cit = out["citations"] if isinstance(out["citations"], dict) else {}
    out["citations_lost"] = cit.get("lost_count")
    out["citations_gained"] = cit.get("gained_count")
    out["unavailable"] = [k for k in ("visibility", "citations", "readiness", "top_fixes") if isinstance(out[k], dict) and out[k].get("status") == "unavailable"]
    if len(out["unavailable"]) == 4:
        raise StepFailed("No AI visibility data is available: track prompts or grade pages first.", retryable=False)
    return out, "out"


async def _competitor(s: Step) -> Tuple[Any, str]:
    def work() -> Dict[str, Any]:
        return {"competitors": s.try_tool("competitors"), "citation_opportunities": s.try_tool("citation_opportunities"),
                "trigger_competitor": (s.ctx["trigger"].get("payload") or {}).get("competitor")}

    out = await asyncio.to_thread(work)
    tracked = (out["competitors"] or {}).get("tracked") if isinstance(out["competitors"], dict) else None
    out["competitor_count"] = len(tracked or [])
    return out, "out"


async def _fact_check(s: Step) -> Tuple[Any, str]:
    def work() -> Dict[str, Any]:
        from app.ai_visibility import perception_store
        from app.workspace.brand_facts import verify_answers_against_facts

        if s.cfg.get("source") == "upstream":
            texts = [json.dumps(v, default=str) if not isinstance(v, str) else v for v in s.inputs().values()]
            answers = [{"raw_content": t, "engine_name": "workflow", "prompt_text": "(earlier step)"} for t in texts if t]
        else:
            answers = tools._answers(s.org, s.pid, int(s.cfg.get("days") or 7))  # noqa: SLF001 - same tenant-scoped reader
            store.node_usage(s.rid, s.nid, api_calls=1)
        if not answers:
            return {"status": "NO_DATA", "reason": "There are no AI answers to check in this period.", "contradictions": 0, "checked": 0}
        facts = verify_answers_against_facts(s.org, s.pid, answers)
        hits = []
        try:
            for r in perception_store.rules(s.org, s.pid):
                phrase = (r.get("phrase") or "").lower()
                for a in answers:
                    if phrase and phrase in str(a.get("raw_content") or "").lower():
                        hits.append({"kind": r["kind"], "phrase": r["phrase"], "correct_fact": r.get("correct_fact"),
                                     "engine": a.get("engine_name"), "prompt": a.get("prompt_text"), "observed_at": a.get("observed_at")})
        except Exception as exc:  # noqa: BLE001
            s.log("rules_unavailable", reason=str(exc)[:200])
        contradicted = [r for r in facts.get("results") or [] if r.get("verdict") == "CONTRADICTED"]
        return {"status": facts.get("status") or "CHECKED", "checked": len(answers), "facts_checked": len(facts.get("results") or []),
                "contradictions": len(contradicted) + len(hits), "contradicted_facts": contradicted[:20], "flagged_phrases": hits[:30],
                "facts_reason": facts.get("reason")}

    return await asyncio.to_thread(work), "out"


async def _condition(s: Step) -> Tuple[Any, str]:
    try:
        ok, detail = expr.condition(s.ctx, s.cfg.get("rules") or [], s.cfg.get("match") or "all")
    except ValueError as exc:
        raise StepFailed(str(exc), retryable=False)
    s.log("condition", rules=detail, result=ok)
    return {"result": ok, "rules": detail}, "true" if ok else "false"


async def _approval(s: Step) -> Tuple[Any, str]:
    a = store.approval_for(s.rid, s.nid)
    if a is None:
        store.add_approval(s.org, s.pid, s.rid, s.run["workflow_id"], s.nid, expr.render(s.cfg.get("message"), s.ctx),
                           [str(x).lower() for x in s.cfg.get("approvers") or []],
                           {"inputs": {k: v for k, v in s.ctx["nodes"].items() if v}}, float(s.cfg.get("timeout_hours") or 72),
                           s.cfg.get("on_timeout") or "reject")
        raise WaitForApproval()
    return _decided(a)


def _decided(a: Dict[str, Any]) -> Tuple[Any, str]:
    if a["status"] == "pending":
        raise WaitForApproval()
    if a["status"] == "expired" and a.get("on_timeout") == "fail":
        raise StepFailed("The approval expired.", retryable=False)
    port = "approved" if a["status"] == "approved" else "rejected"
    return {"decision": a["status"], "decided_by": a.get("decided_by"), "decided_at": a.get("decided_at"), "note": a.get("note")}, port


AGENT_PROTOCOL = """You are a marketing analysis agent inside a governed workflow.
You may use ONLY the tools listed below; you have no other access. Reply with JSON only, one of:
  {"tool_calls": [{"tool": "<key>", "args": {...}}]}   to read data (at most 3 per reply), or
  {"final": <your answer>}                              when done.
Base every claim on the data you were given or retrieved. If data is unavailable, say so; never invent figures."""


async def _agent(s: Step) -> Tuple[Any, str]:
    prior = store.approval_for(s.rid, s.nid)
    if prior:
        out, port = _decided(prior)
        if port == "rejected":
            raise _Rejected(out)
        node_out = store.nodes(s.rid)[s.nid].get("output") or {}
        return {**node_out, "approval": out}, "out"
    allowed = [t for t in s.cfg.get("allowed_tools") or [] if t in tools.TOOLS]
    if not s.cfg.get("brand_vault"):
        allowed = [t for t in allowed if not tools.TOOLS[t].get("vault")]
    tool_list = "\n".join(f"- {k}: {tools.TOOLS[k]['description']} args: " +
                          json.dumps({a['name']: a['type'] for a in tools.TOOLS[k]['args']}) for k in allowed) or "(no tools)"
    inputs = s.inputs()
    if s.cfg.get("input_schema"):
        errs = expr.validate(inputs, s.cfg["input_schema"])
        if errs:
            raise StepFailed("The agent's input does not match its input schema: " + "; ".join(errs), retryable=False)
    vault = await asyncio.to_thread(s.try_tool, "brand_profile") if s.cfg.get("brand_vault") else None
    schema = s.cfg.get("output_schema")
    system = AGENT_PROTOCOL + f"\n\nTools:\n{tool_list}\n" + (
        f"\nYour final answer MUST be JSON matching this schema:\n{json.dumps(schema)}\n" if schema else "\nYour final answer may be text or JSON.\n")
    convo = [f"Objective: {expr.render(s.cfg.get('objective'), s.ctx)}",
             f"Instructions: {expr.render(s.cfg.get('instructions'), s.ctx)}" if s.cfg.get("instructions") else "",
             f"Project: {json.dumps(s.ctx['project'])}",
             f"Trigger: {json.dumps(s.ctx['trigger'], default=str)[:3000]}",
             f"Inputs from earlier steps: {json.dumps(inputs, default=str)[:12000]}" if inputs else "",
             f"Approved brand profile: {json.dumps(vault, default=str)[:6000]}" if vault else ""]
    transcript = "\n".join(x for x in convo if x)
    steps = int(s.cfg.get("max_steps") if s.cfg.get("max_steps") is not None else 3)
    calls: List[Dict[str, Any]] = []
    final: Any = None
    for round_ in range(steps + 2):
        last = round_ >= steps
        res = await s.model(system, transcript + ("\n\nGive your final answer now." if last else ""), max_out=2000)
        try:
            msg = expr.parse_json(res["text"])
        except ValueError:
            msg = {"final": res["text"]} if not schema else None
        if isinstance(msg, dict) and "tool_calls" in msg and not last:
            results = []
            for call in (msg.get("tool_calls") or [])[:3]:
                key = (call or {}).get("tool")
                if key not in allowed:
                    results.append({"tool": key, "error": "Not an allowed tool for this agent."})
                    s.log("tool_refused", tool=key)
                    continue
                try:
                    r = await asyncio.to_thread(s.tool, key, call.get("args"))
                    results.append({"tool": key, "data": r["data"]})
                except tools.ToolError as exc:
                    results.append({"tool": key, "error": str(exc)})
                calls.append({"tool": key, "args": call.get("args")})
            transcript += f"\n\nTool results: {json.dumps(results, default=str)[:15000]}"
            continue
        if isinstance(msg, dict) and "final" in msg:
            final = msg["final"]
        elif msg is not None and schema:
            final = msg
        if schema:
            errs = ["The answer is not JSON."] if final is None else expr.validate(final, schema)
            if errs and not last:
                transcript += f"\n\nYour answer did not match the schema: {'; '.join(errs)}. Answer again with valid JSON."
                continue
            if errs:
                raise StepFailed("The agent's answer does not match the output schema: " + "; ".join(errs))
        break
    out = {"result": final, "tool_calls": calls, "model_tokens": s.tokens, "cost_usd": round(s.cost, 6)}
    if s.cfg.get("require_approval"):
        _park(s, out, f"Review the output of “{s.node.get('name') or s.nid}”.")
    return out, "out"


class _Rejected(Exception):
    def __init__(self, decision: Dict[str, Any]):
        super().__init__("rejected")
        self.decision = decision


def _park(s: Step, output: Dict[str, Any], message: str) -> None:
    store.set_node(s.rid, s.nid, output=output)
    store.add_approval(s.org, s.pid, s.rid, s.run["workflow_id"], s.nid, message, [], {"output": output}, 72, "reject")
    raise WaitForApproval(output)


async def _content(s: Step) -> Tuple[Any, str]:
    prior = store.approval_for(s.rid, s.nid)
    if prior:
        out, port = _decided(prior)
        if port == "rejected":
            raise _Rejected(out)
        return {**(store.nodes(s.rid)[s.nid].get("output") or {}), "approval": out}, "out"
    vault = await asyncio.to_thread(s.try_tool, "brand_profile")
    facts = await asyncio.to_thread(s.try_tool, "brand_facts")
    kind = s.cfg.get("content_type") or "brief"
    words = int(s.cfg.get("length_words") or 500)
    system = ("You write marketing content for the brand described below, in its voice. Use only facts from the brand profile, "
              "the brand facts and the inputs. If a needed fact is missing, write [NEEDS FACT: …] instead of inventing it. "
              "Return Markdown only.")
    user = "\n\n".join(x for x in [
        f"Write: {dict(catalog.field('content_generation', 'content_type')['options']).get(kind, kind)}, about {words} words.",
        f"Topic and instructions: {expr.render(s.cfg.get('topic'), s.ctx)}",
        f"Brand profile: {json.dumps(vault, default=str)[:6000]}" if vault and vault.get("status") != "unavailable" else "No approved brand profile.",
        f"Brand facts: {json.dumps(facts, default=str)[:3000]}" if facts and facts.get("status") != "unavailable" else "",
        f"Inputs: {json.dumps(s.inputs(), default=str)[:12000]}" if s.cfg.get("input_sources") else ""] if x)
    res = await s.model(system, user, max_out=min(6000, int(words * 2.2) + 200))
    text = res["text"].strip()
    if not text:
        raise StepFailed("The model returned no content.")
    title = f"{s.node.get('name') or 'Content'}"
    art = s.artifact("content", title, "text/markdown", text)
    out = {"content": text, "content_type": kind, "word_count": len(text.split()), "needs_facts": text.count("[NEEDS FACT"),
           "artifact_id": art["artifact_id"], "model": res.get("model")}
    if s.cfg.get("require_approval"):
        _park(s, out, f"Approve the draft “{title}” ({out['word_count']} words).")
    return out, "out"


def _md(value: Any, depth: int = 0) -> str:
    if isinstance(value, dict):
        if value.get("status") == "unavailable":
            return f"_Not available: {value.get('reason')}_\n"
        lines = []
        for k, v in value.items():
            if isinstance(v, (dict, list)) and v:
                lines.append(f"{'  ' * depth}- **{k.replace('_', ' ')}**:\n{_md(v, depth + 1)}")
            elif not isinstance(v, (dict, list)):
                lines.append(f"{'  ' * depth}- **{k.replace('_', ' ')}**: {v}")
        return "\n".join(lines) + "\n"
    if isinstance(value, list):
        return "\n".join(f"{'  ' * depth}- " + (json.dumps(v, default=str)[:300] if isinstance(v, (dict, list)) else str(v)) for v in value[:30]) + "\n"
    return f"{value}\n"


async def _report(s: Step) -> Tuple[Any, str]:
    title = expr.render(s.cfg.get("title"), s.ctx) or "Report"
    secs = s.inputs("sections")
    body = [f"# {title}", f"_{s.ctx['project'].get('name') or ''} · generated {store.now()} by workflow run {s.rid}_"]
    summary = None
    if s.cfg.get("executive_summary"):
        res = await s.model("Write a concise executive summary (5 bullets max) of the data below for a marketing leader. "
                            "Use only the data. Name gaps where data is unavailable.",
                            json.dumps(secs, default=str)[:20000], max_out=700)
        summary = res["text"].strip()
        body += ["## Executive summary", summary]
    names = {n["id"]: n.get("name") or n["id"] for n in s.run["graph"].get("nodes") or []}
    for nid, data in secs.items():
        body += [f"## {names.get(nid, nid)}", _md(data) if data else "_This step produced no output in this run._"]
    md = "\n\n".join(body)
    art = s.artifact("report", title, "text/markdown", md)
    art_json = s.artifact("report_data", f"{title} (data)", "application/json", json.dumps({"title": title, "sections": secs}, default=str))
    return {"title": title, "markdown": md[:20000], "artifact_id": art["artifact_id"], "data_artifact_id": art_json["artifact_id"],
            "executive_summary": summary}, "out"


async def _notification(s: Step) -> Tuple[Any, str]:
    subject = expr.render(s.cfg.get("subject"), s.ctx)[:300]
    message = expr.render(s.cfg.get("message"), s.ctx)
    delivered: Dict[str, Any] = {}
    for ch in s.cfg.get("channels") or ["in_app"]:
        if ch == "in_app":
            key = s.effect("in_app")
            done = store.effect_done(key)
            if not done:
                done = {"notification_id": store.add_inbox(s.org, s.pid, s.rid, s.run["workflow_id"], subject, message)}
                store.record_effect(key, s.rid, s.nid, done)
            delivered["in_app"] = done
        elif ch == "email":
            from app.core.notifications import notify

            res = []
            for to in s.cfg.get("recipients") or []:
                key = s.effect(f"email:{to.lower()}")
                done = store.effect_done(key)
                if not done:
                    r = await asyncio.to_thread(notify, subject=subject, body=message, to_email=to, event="workflow")
                    done = {"to": to, "status": r.get("delivery_status"), "detail": r.get("detail")}
                    if done["status"] == "failed":
                        raise StepFailed(f"Email to {to} failed: {r.get('detail')}")
                    store.record_effect(key, s.rid, s.nid, done)
                res.append(done)
            delivered["email"] = res or [{"status": "no_recipients"}]
        elif ch == "webhook":
            delivered["webhook"] = await _project_webhook(s, subject, message)
    return {"subject": subject, "message": message, "delivered": delivered}, "out"


async def _project_webhook(s: Step, subject: str, message: str) -> Dict[str, Any]:
    from app.workspace import monitoring

    key = s.effect("project_webhook")
    done = store.effect_done(key)
    if done:
        return done
    st = monitoring.get_monitor_store()
    url = st.settings(s.org, s.pid).get("webhook_url")
    secret = st._secret(s.org, s.pid)  # noqa: SLF001 - the project's own alert webhook
    if not url or not secret:
        done = {"status": "not_configured", "detail": "Set the project's alert webhook in Monitoring settings."}
    else:
        done = await _signed_post(url, secret, {"type": "dristik.workflow.notification", "run_id": s.rid, "workflow_id": s.run["workflow_id"],
                                                "subject": subject, "message": message}, key)
    store.record_effect(key, s.rid, s.nid, done)
    return done


async def _signed_post(url: str, secret: str, payload: Dict[str, Any], idem: str) -> Dict[str, Any]:
    from app.core.security.ssrf import is_safe_url
    from app.workspace import monitoring

    ok, why = is_safe_url(url)  # re-checked at send time: DNS may have changed since publishing
    if not ok:
        raise StepFailed(f"The webhook URL is not allowed: {why}.", retryable=False)
    body = json.dumps(payload, default=str).encode()
    ts = str(int(time.time()))
    headers = {"Content-Type": "application/json", "X-Dristik-Timestamp": ts, "X-Dristik-Signature": monitoring.sign(body, secret, ts),
               "X-Dristik-Idempotency-Key": idem}
    try:
        code = await asyncio.to_thread(monitoring._post, url, body, headers)  # noqa: SLF001 - no redirects, bounded timeout
    except Exception as exc:  # noqa: BLE001
        raise StepFailed(f"The webhook could not be reached: {exc.__class__.__name__}.")
    if not 200 <= code < 300:
        raise StepFailed(f"The webhook answered HTTP {code}.", retryable=code >= 500 or code == 429)
    return {"status": "delivered", "http_status": code}


async def _integration(s: Step) -> Tuple[Any, str]:
    key = s.effect("integration")
    done = store.effect_done(key)
    if not done:
        secret = await asyncio.to_thread(store.signing_secret, s.org, s.pid, s.run["workflow_id"])
        payload = {"type": "dristik.workflow.integration", "run_id": s.rid, "workflow_id": s.run["workflow_id"], "step": s.nid,
                   "project": s.ctx["project"], "data": s.inputs("payload")}
        done = await _signed_post(s.cfg["url"], secret, payload, key)
        store.record_effect(key, s.rid, s.nid, done)
    return done, "out"


async def _slack_message(s: Step) -> Tuple[Any, str]:
    channel = s.text("channel").strip()
    message = s.text("message").strip()
    if not channel or not message:
        raise StepFailed("Slack Message requires both channel and message.", retryable=False)
    if s.run.get("is_test"):
        return {"status": "dry_run", "channel": channel, "message": message[:500]}, "out"
    key = s.effect("slack_message")
    done = store.effect_done(key)
    if not done:
        from app.enterprise_integrations import framework, store as ei_store
        from app.enterprise_integrations.framework import Ctx, Status

        conn = await asyncio.to_thread(
            ei_store.one,
            "SELECT * FROM ig_connections WHERE org_id=? AND provider='slack' AND status!=? ORDER BY updated_at DESC LIMIT 1",
            (s.org, Status.DISCONNECTED.value),
        )
        if not conn or not conn.get("credentials_enc"):
            raise StepFailed("No connected Slack integration found. Connect Slack in Enterprise Integrations Center.", retryable=False)
        extras = s.inputs("include_steps")
        full_text = message + (f"\n\nContext: {json.dumps(extras, default=str)[:1000]}" if extras else "")
        provider = framework.provider("slack")
        res = await provider.post(Ctx(provider, conn), channel, full_text)  # type: ignore[attr-defined]
        done = {"status": "sent", "channel": channel, "provider_result": res}
        store.record_effect(key, s.rid, s.nid, done)
    return done, "out"


async def _cms_publish(s: Step) -> Tuple[Any, str]:
    platform = str(s.cfg.get("platform") or "wordpress")
    title = s.text("title").strip()
    body = s.text("body").strip()
    mode = str(s.cfg.get("mode") or "draft")
    if not title or not body:
        raise StepFailed("CMS Stage / Publish requires both title and body.", retryable=False)
    if s.cfg.get("require_approval", True) and not s.run.get("is_test"):
        dec = store.approval_for(s.rid, s.nid)
        if dec is None:
            store.add_approval(s.org, s.pid, s.rid, s.run["workflow_id"], s.nid, f"Approve {platform} ({mode}): {title}", [],
                               {"title": title, "body": body[:20000]}, 72, "reject")
            raise WaitForApproval()
        if dec["status"] == "pending":
            raise WaitForApproval()
        if dec["status"] != "approved":
            raise _Rejected(dec)
    if s.run.get("is_test"):
        return {"status": "dry_run", "platform": platform, "mode": mode, "title": title, "chars": len(body)}, "out"
    key = s.effect("cms_publish")
    done = store.effect_done(key)
    if not done:
        from app.geo_studio import content as studio_content

        item = await asyncio.to_thread(
            studio_content.create,
            s.org,
            s.project,
            "workflow",
            title=title,
            fmt="blog_post",
            prompt=title,
        )
        cid = item["content_id"]
        await asyncio.to_thread(
            studio_content.save_edit,
            s.org,
            s.pid,
            cid,
            "workflow",
            body,
            "",
            f"Staged for {platform} ({mode}) via workflow {s.run['workflow_id']}",
        )
        done = {
            "status": "staged_in_content_studio",
            "platform": platform,
            "mode": mode,
            "content_id": cid,
            "title": title,
        }
        store.record_effect(key, s.rid, s.nid, done)
    return done, "out"


EXECUTORS = {"trigger": _trigger, "schedule": _trigger, "data_source": _data_source, "ai_agent": _agent, "seo_analysis": _seo,
             "geo_analysis": _geo, "competitor_analysis": _competitor, "content_generation": _content, "fact_check": _fact_check,
             "condition": _condition, "human_approval": _approval, "integration": _integration, "slack_message": _slack_message,
             "cms_publish": _cms_publish, "notification": _notification, "report": _report}


# ------------------------------------------------------------------------------ scheduling within a run
def _edges(graph: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [{**e, "port": e.get("port") or "out"} for e in graph.get("edges") or []]


def plan(graph: Dict[str, Any], states: Dict[str, Dict[str, Any]], at: Optional[datetime] = None) -> Tuple[List[str], List[str]]:
    """(steps to run now, steps to skip) given the current states."""
    at = at or _now()
    edges = _edges(graph)
    run_now, skip = [], []
    for n in graph.get("nodes") or []:
        nid = n["id"]
        st = states.get(nid, {})
        if st.get("status") == "retry_wait":
            if (_parse(st.get("next_attempt_at")) or at) <= at:
                run_now.append(nid)
            continue
        if st.get("status") != "pending":
            continue
        incoming = [e for e in edges if e["target"] == nid]
        if not incoming:
            run_now.append(nid)
            continue
        if any(states.get(e["source"], {}).get("status") not in TERMINAL for e in incoming):
            continue
        active = any(states[e["source"]]["status"] == "succeeded" and states[e["source"]].get("port") == e["port"] for e in incoming)
        (run_now if active else skip).append(nid)
    return run_now, skip


async def _execute(run: Dict[str, Any], node: Dict[str, Any], states: Dict[str, Dict[str, Any]], project: Dict[str, Any],
                   settings: Dict[str, Any]) -> None:
    nid = node["id"]
    rid = run["run_id"]
    prev = states[nid]
    resumed = store.approval_for(rid, nid) is not None  # coming back after a decision is not a new attempt
    attempt = int(prev.get("attempt") or 0) + (0 if resumed and prev.get("attempt") else 1)
    ctx = context(run, states, project)
    step = Step(run, node, ctx, project, attempt, settings)
    cfg = step.cfg
    started = prev.get("started_at") if resumed and prev.get("started_at") else store.now()
    store.set_node(rid, nid, status="running", attempt=attempt, started_at=started, next_attempt_at=None, error=None,
                   input={"config": cfg, "upstream": {k: ctx["nodes"].get(k) for k in _parents(run["graph"], nid)}})
    store.audit(run["org_id"], run["project_id"], "engine", "node.started", workflow_id=run["workflow_id"], run_id=rid,
                detail={"node_id": nid, "attempt": attempt})
    try:
        output, port = await asyncio.wait_for(EXECUTORS[node["type"]](step), timeout=float(cfg.get("timeout_s") or 300))
    except WaitForApproval:
        store.set_node(rid, nid, status="waiting_approval", logs=prev.get("logs", []) + step.logs)
        store.audit(run["org_id"], run["project_id"], "engine", "node.waiting_approval", workflow_id=run["workflow_id"], run_id=rid,
                    detail={"node_id": nid})
        return
    except _Rejected as rej:
        store.set_node(rid, nid, status="rejected", finished_at=store.now(), logs=prev.get("logs", []) + step.logs,
                       error=f"Rejected by {rej.decision.get('decided_by')}: {rej.decision.get('note') or ''}".strip(": "))
        store.audit(run["org_id"], run["project_id"], "engine", "node.rejected", workflow_id=run["workflow_id"], run_id=rid, detail={"node_id": nid})
        return
    except (StepFailed, asyncio.TimeoutError, Exception) as exc:  # noqa: BLE001 - every failure is recorded on the step
        if isinstance(exc, asyncio.TimeoutError):
            msg, retryable = f"Timed out after {cfg.get('timeout_s')} seconds.", True
        elif isinstance(exc, StepFailed):
            msg, retryable = str(exc), exc.retryable
        else:
            log.exception("workflow step %s/%s crashed", rid, nid)
            msg, retryable = f"Unexpected error: {exc.__class__.__name__}: {str(exc)[:300]}", True
        max_attempts = 1 + int(cfg.get("retry_max") or 0)
        logs = prev.get("logs", []) + step.logs + [{"at": store.now(), "kind": "error", "attempt": attempt, "message": msg}]
        if retryable and attempt < max_attempts:
            delay = float(cfg.get("retry_backoff_s") or 0) * (2 ** (attempt - 1))
            store.set_node(rid, nid, status="retry_wait", error=msg, logs=logs, next_attempt_at=store.now(_now() + timedelta(seconds=delay)))
            store.audit(run["org_id"], run["project_id"], "engine", "node.retry_scheduled", workflow_id=run["workflow_id"], run_id=rid,
                        detail={"node_id": nid, "attempt": attempt, "delay_s": delay, "error": msg})
        else:
            store.set_node(rid, nid, status="failed", error=msg, logs=logs, finished_at=store.now())
            store.audit(run["org_id"], run["project_id"], "engine", "node.failed", workflow_id=run["workflow_id"], run_id=rid,
                        detail={"node_id": nid, "attempt": attempt, "error": msg})
        return
    output = json.loads(json.dumps(output, default=str))
    store.set_node(rid, nid, status="succeeded", port=port, output=output, finished_at=store.now(), logs=prev.get("logs", []) + step.logs)
    store.audit(run["org_id"], run["project_id"], "engine", "node.succeeded", workflow_id=run["workflow_id"], run_id=rid,
                detail={"node_id": nid, "port": port, "attempt": attempt})


def _parents(graph: Dict[str, Any], nid: str) -> List[str]:
    return [e["source"] for e in graph.get("edges") or [] if e["target"] == nid]


def _finish(run: Dict[str, Any], status: str, error: Optional[str] = None) -> None:
    rid = run["run_id"]
    if status == "cancelled":
        for nid, st in store.nodes(rid).items():
            if st["status"] not in TERMINAL:
                store.set_node(rid, nid, status="cancelled", finished_at=store.now())
        with store.conn() as c:
            c.execute("UPDATE wf_approvals SET status='cancelled', decided_at=? WHERE run_id=? AND status='pending'", (store.now(), rid))
    store.set_run(rid, status=status, finished_at=store.now(), error=error, lease_owner=None, lease_expires_at=None)
    store.audit(run["org_id"], run["project_id"], "engine", f"run.{status}", workflow_id=run["workflow_id"], run_id=rid,
                detail={"error": error} if error else {})


async def advance(rid: str, owner: str) -> str:
    """Advance one run as far as it can go now. Returns the run's status afterwards."""
    if not store.claim_run(rid, owner, LEASE_S):
        return "locked"
    try:
        run = store.get_run(None, None, rid)
        graph = run["graph"]
        settings = {**{"max_parallel": 4, "max_run_cost_usd": 5.0, "run_timeout_minutes": 120}, **(graph.get("settings") or {})}
        try:
            project = _project(run["org_id"], run["project_id"])
        except LookupError:
            _finish(run, "failed", "The project of this run no longer exists.")
            return "failed"
        if not run.get("started_at"):
            store.audit(run["org_id"], run["project_id"], "engine", "run.started", workflow_id=run["workflow_id"], run_id=rid)
        if run["status"] in ("queued", "retry_wait"):
            store.set_run(rid, status="running", started_at=run.get("started_at") or store.now())
            run = store.get_run(None, None, rid)
        states = store.nodes(rid)
        for nid, st in states.items():  # steps caught mid-flight by a dead worker run again (side effects are idempotent)
            if st["status"] == "running":
                store.set_node(rid, nid, status="pending")
                store.audit(run["org_id"], run["project_id"], "engine", "node.recovered", workflow_id=run["workflow_id"], run_id=rid,
                            detail={"node_id": nid, "attempt": st["attempt"]})
        by_id = {n["id"]: n for n in graph.get("nodes") or []}
        sem = asyncio.Semaphore(max(1, min(8, int(settings["max_parallel"]))))
        limit = _parse(run["started_at"]) + timedelta(minutes=float(settings["run_timeout_minutes"]))
        while True:
            run = store.get_run(None, None, rid)
            if run["cancel_requested"]:
                _finish(run, "cancelled")
                return "cancelled"
            if run["pause_requested"]:
                store.set_run(rid, status="paused", lease_owner=None, lease_expires_at=None)
                store.audit(run["org_id"], run["project_id"], "engine", "run.paused", workflow_id=run["workflow_id"], run_id=rid)
                return "paused"
            if _now() > limit:
                _finish(run, "failed", f"The run exceeded its time limit of {settings['run_timeout_minutes']} minutes.")
                return "failed"
            states = store.nodes(rid)
            if any(s["status"] == "failed" for s in states.values()):
                failed = [nid for nid, s in states.items() if s["status"] == "failed"]
                _finish(run, "failed", f"Step {', '.join(by_id[f].get('name') or f for f in failed)} failed: {states[failed[0]]['error']}")
                return "failed"
            run_now, skip = plan(graph, states)
            for nid in skip:
                store.set_node(rid, nid, status="skipped", finished_at=store.now())
            if skip:
                continue
            if not run_now:
                waiting = [s for s in states.values() if s["status"] in ("waiting_approval", "retry_wait")]
                if any(s["status"] == "retry_wait" for s in waiting):
                    store.set_run(rid, status="retry_wait", lease_owner=None, lease_expires_at=None)
                    return "retry_wait"
                if waiting:
                    store.set_run(rid, status="waiting_approval", lease_owner=None, lease_expires_at=None)
                    return "waiting_approval"
                _finish(run, "succeeded")
                return "succeeded"
            store.set_run(rid, status="running")

            async def one(nid: str) -> None:
                async with sem:
                    await _execute(run, by_id[nid], states, project, settings)

            tasks = [asyncio.create_task(one(n)) for n in run_now]
            pending = set(tasks)
            while pending:
                done, pending = await asyncio.wait(pending, timeout=5)
                if not store.renew_lease(rid, owner, LEASE_S):
                    for t in pending:
                        t.cancel()
                    return "lost_lease"
                if pending and store.get_run(None, None, rid)["cancel_requested"]:
                    for t in pending:
                        t.cancel()
                    await asyncio.gather(*pending, return_exceptions=True)
                    _finish(store.get_run(None, None, rid), "cancelled")
                    return "cancelled"
            for t in tasks:
                if t.exception():
                    raise t.exception()
    finally:
        store.release_run(rid, owner)


async def drive(rid: str, *, max_wait_s: float = 30.0) -> str:
    """Run until the run finishes or must wait for a person or a long retry back-off."""
    owner = worker_id()
    while True:
        status = await advance(rid, owner)
        if status != "retry_wait":
            return status
        states = store.nodes(rid)
        due = min((_parse(s["next_attempt_at"]) for s in states.values() if s["status"] == "retry_wait" and s.get("next_attempt_at")),
                  default=_now())
        wait = (due - _now()).total_seconds()
        if wait > max_wait_s:
            return status  # the scheduler resumes it when due
        await asyncio.sleep(max(0.0, wait))


def kick(rid: str) -> None:
    """Start driving a run in this process if an event loop is running; otherwise the scheduler will."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    t = _local_tasks.get(rid)
    if t and not t.done():
        return
    _start_task(loop, rid, drive(rid))


def _start_task(loop: asyncio.AbstractEventLoop, rid: str, work: Any) -> asyncio.Task:
    t = _local_tasks[rid] = loop.create_task(work)

    def done(task: asyncio.Task) -> None:
        if _local_tasks.get(rid) is task:
            del _local_tasks[rid]
        if not task.cancelled() and task.exception():
            log.error("workflow run %s stopped unexpectedly", rid, exc_info=task.exception())

    t.add_done_callback(done)
    return t


RESUME_PARALLEL = 5
RESUME_WAIT_S = 45.0


async def resume_due() -> int:
    """Scheduler hook: advance queued runs, due retries, and runs whose worker died.

    Long runs continue in the background after ``RESUME_WAIT_S``, so one of them does not hold up the schedules, events
    and approvals of every customer; a run that raises does not stop the ones after it.
    """
    loop = asyncio.get_running_loop()
    free = RESUME_PARALLEL - len(_local_tasks)
    due = [r["run_id"] for r in store.runnable_runs() if r["run_id"] not in _local_tasks]
    advanced = 0
    deadline = loop.time() + RESUME_WAIT_S
    running: set = set()
    while due or running:
        while due and len(running) < max(1, free):
            rid = due.pop(0)
            running.add(_start_task(loop, rid, drive(rid, max_wait_s=0)))
        done, running = await asyncio.wait(running, timeout=max(0.0, deadline - loop.time()), return_when=asyncio.FIRST_COMPLETED)
        advanced += sum(1 for t in done if not t.cancelled() and not t.exception() and t.result() != "locked")
        if loop.time() >= deadline:
            break  # the rest of ``due`` is still queued: the next tick starts it
    return advanced


def expire_approvals() -> int:
    n = 0
    for a in store.expired_approvals():
        if store.decide_approval(a["approval_id"], "expired", "system", "No decision before the deadline."):
            store.audit(a["org_id"], a["project_id"], "system", "approval.expired", workflow_id=a["workflow_id"], run_id=a["run_id"],
                        detail={"node_id": a["node_id"]})
            _requeue_after_decision(a["run_id"])
            n += 1
    return n


def _requeue_after_decision(rid: str) -> None:
    run = store.get_run(None, None, rid)
    if run["status"] == "waiting_approval":
        store.set_run(rid, status="queued")
    states = store.nodes(rid)
    for nid, s in states.items():
        if s["status"] == "waiting_approval":
            a = store.approval_for(rid, nid)
            if a and a["status"] != "pending":
                store.set_node(rid, nid, status="pending")
