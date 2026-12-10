"""The conversational analyst.

Each question runs the safe flow: interpret (rules, optionally the model) → validated plan → engine (tenant-scoped,
permission-checked, parameterised reads) → validated result → a deterministic, evidence-backed answer. The answer
text is written from the result by fixed templates, never by a model, so every number in it is in the table.

A session keeps context: the last plan, the focused entity (the top row) and the turns, so follow-ups such as
"which prompts caused the increase?" drill into the same competitor, period and metric.
"""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.bi import engine, interpret, store
from app.bi.catalog import DATASETS, DIMENSIONS, METRICS, metric_datasets
from app.bi.plan import PlanError, resolve_range

EXAMPLES = [
    "Which competitor gained the most AI citations this month?", "Which prompts have the lowest brand visibility?",
    "Which pages lost citations?", "Which domains cite competitors but not us?", "Which keywords have declining rankings?",
    "Did organic traffic increase after publishing new content?", "Which landing pages generate the most revenue?",
    "Which products receive the most AI referrals?",
]


class NotFound(KeyError):
    pass


# ------------------------------------------------------------------------------ sessions
def create_session(org: str, project_id: str, user: Any, title: str = "") -> Dict[str, Any]:
    sid = store.new_id("bis")
    store.insert("bi_sessions", {"session_id": sid, "org_id": org, "project_id": project_id, "user_id": _uid(user), "title": (title or "New analysis")[:120],
                                 "context_json": "{}", "created_at": store.now(), "updated_at": store.now()})
    return get_session(org, project_id, user, sid)


def _uid(user: Any) -> str:
    return getattr(user, "user_id", None) or getattr(user, "email", None) or "system"


def get_session(org: str, project_id: str, user: Any, sid: str) -> Dict[str, Any]:
    s = store.one("SELECT * FROM bi_sessions WHERE session_id=? AND org_id=? AND project_id=? AND user_id=?", (sid, org, project_id, _uid(user)))
    if not s:
        raise NotFound(sid)
    s["turns"] = store.select("SELECT * FROM bi_turns WHERE session_id=? AND org_id=? ORDER BY seq", (sid, org))
    return s


def list_sessions(org: str, project_id: str, user: Any) -> List[Dict[str, Any]]:
    return store.select("SELECT s.session_id, s.title, s.created_at, s.updated_at, (SELECT COUNT(*) FROM bi_turns t WHERE t.session_id=s.session_id) turns "
                        "FROM bi_sessions s WHERE s.org_id=? AND s.project_id=? AND s.user_id=? ORDER BY s.updated_at DESC LIMIT 100",
                        (org, project_id, _uid(user)))


def delete_session(org: str, project_id: str, user: Any, sid: str) -> None:
    get_session(org, project_id, user, sid)
    store.delete("bi_turns", "session_id=? AND org_id=?", (sid, org))
    store.delete("bi_sessions", "session_id=? AND org_id=?", (sid, org))


# ------------------------------------------------------------------------------ answer composition
def _fmt(v: Any, unit: str = "") -> str:
    if v is None:
        return "not measured"
    if isinstance(v, float) and v.is_integer() and unit not in ("%",):
        v = int(v)
    if unit == "%":
        return f"{v:g}%"
    if unit == "currency":
        return f"{v:,.2f}"
    if unit == "USD":
        return f"${v:,.2f}"
    return f"{v:,}" if isinstance(v, int) else f"{v:,.2f}".rstrip("0").rstrip(".")


def _chg(v: Any, unit: str) -> str:
    if v is None:
        return "n/a"
    sign = "+" if v > 0 else ""
    return f"{sign}{_fmt(v, '' if unit == '%' else unit)}{' pts' if unit == '%' else ''}"


def headline(res: Dict[str, Any]) -> str:
    plan, rows = res["plan"], res["rows"]
    mk = plan["metrics"][0]
    m = METRICS[mk]
    dims = plan["dimensions"]
    rng = f"{res['date_range']['start']} to {res['date_range']['end']}"
    tot = res["totals"]
    if not dims:
        txt = f"{m['label']} was **{_fmt(tot.get(mk), m['unit'])}** ({rng})"
        c = res["date_range"]["compare"]
        if plan["compare"] and tot.get(f"{mk}__prev") is not None:
            txt += f", compared with {_fmt(tot.get(f'{mk}__prev'), m['unit'])} ({c['start']} to {c['end']}): {_chg(tot.get(f'{mk}__change'), m['unit'])}"
        elif plan["compare"]:
            txt += f"; the comparison period ({c['start']} to {c['end']}) has no data, so there is no change to report"
        return txt + "."
    if not rows or all(r.get(mk) is None and r.get(f"{mk}__change") is None for r in rows):
        if plan["compare"] and tot.get(mk) not in (None, 0) and tot.get(f"{mk}__prev") is None:
            c = res["date_range"]["compare"]
            return (f"{m['label']} was {_fmt(tot.get(mk), m['unit'])} ({rng}), but the comparison period ({c['start']} to {c['end']}) has no data, "
                    "so I can't say what gained or lost. Ask for the current period without a comparison, or a longer range.")
        if plan.get("having") and tot.get(mk) not in (None, 0):
            return f"Nothing matched: no {DIMENSIONS[dims[0]]['label'].lower()} {'gained' if plan['having']['op'] in ('>', '>=') else 'lost'} {m['label']} ({rng})."
        return f"There is no {m['label']} data for this selection ({rng})."
    d0 = dims[0]
    if d0 == "date" and len(dims) > 1:
        series: Dict[str, List[Dict[str, Any]]] = {}
        for r in sorted(rows, key=lambda r: str(r["date"])):
            if r.get(mk) is not None:
                series.setdefault(str(r[dims[1]]), []).append(r)
        if not series:
            return f"There is no {m['label']} data for this selection ({rng})."
        parts = [f"**{k}** {_fmt(v[0][mk], m['unit'])} → {_fmt(v[-1][mk], m['unit'])} ({v[0]['date']} to {v[-1]['date']})"
                 for k, v in sorted(series.items(), key=lambda kv: -(kv[1][-1][mk] or 0))[:4]]
        return f"{m['label']} by {plan['granularity']}, first to latest {plan['granularity']} with data: " + "; ".join(parts) + "."
    if d0 == "date":
        pts = [r for r in sorted(rows, key=lambda r: str(r["date"])) if r.get(mk) is not None]
        if len(pts) >= 2:
            a, b = pts[0], pts[-1]
            return (f"{m['label']} went from **{_fmt(a[mk], m['unit'])}** ({a['date']}) to **{_fmt(b[mk], m['unit'])}** ({b['date']}) "
                    f"across {len(pts)} {plan['granularity']}s with data.")
        return f"{m['label']} was {_fmt(pts[0][mk], m['unit'])} on {pts[0]['date']} (only one {plan['granularity']} has data)." if pts else \
            f"There is no {m['label']} data for this selection ({rng})."
    top = rows[0]
    who = " · ".join(str(top[d]) for d in dims)
    dl = DIMENSIONS[d0]["label"].lower()
    srt = plan.get("sort") or {}
    better = "lower is better" if m["lower_is_better"] else None
    if srt.get("on") in ("change", "change_pct") and top.get(f"{mk}__change") is not None:
        c = res["date_range"]["compare"]
        rising = top[f"{mk}__change"] > 0
        word = ("worsened" if rising else "improved") if m["lower_is_better"] else ("increase" if rising else "decrease")
        lead = (f"**{who}** {'recorded the largest ' + word if not m['lower_is_better'] else word + ' the most'} in {m['label']}: "
                f"{_fmt(top.get(f'{mk}__prev'), m['unit'])} → {_fmt(top.get(mk), m['unit'])} ({_chg(top[f'{mk}__change'], m['unit'])}) "
                f"between {c['start']}–{c['end']} and {rng}.")
        others = [r for r in rows[1:4] if r.get(f"{mk}__change")]
        if others:
            lead += " Next: " + "; ".join(f"{' · '.join(str(r[d]) for d in dims)} ({_chg(r[f'{mk}__change'], m['unit'])})" for r in others) + "."
        n = res["rows_total"]
        if n > 1:
            lead += f" {n} {dl}{'' if dl.endswith('s') else 's'} matched."
        return lead
    ordinal = "lowest" if srt.get("direction") == "asc" else "highest"
    if m["lower_is_better"]:
        ordinal = "best (lowest)" if srt.get("direction") == "asc" else "worst (highest)"
    basis = top.get(f"{mk}__basis") or {}
    extra = f" ({basis['numerator']} of {basis['denominator']})" if basis.get("denominator") not in (None, 0) and m["unit"] == "%" else ""
    lead = f"**{who}** has the {ordinal} {m['label']}: **{_fmt(top.get(mk), m['unit'])}**{extra} ({rng})."
    others = rows[1:4]
    if others:
        lead += " Then: " + "; ".join(f"{' · '.join(str(r[d]) for d in dims)} {_fmt(r.get(mk), m['unit'])}" for r in others) + "."
    if better:
        lead += f" ({better})"
    return lead


def _suggest(res: Optional[Dict[str, Any]], intent: str) -> List[str]:
    if not res:
        return EXAMPLES[:4]
    plan = res["plan"]
    mk = plan["metrics"][0]
    dims = plan["dimensions"]
    out = []
    if plan.get("compare") and dims and dims[0] in ("competitor", "page", "domain", "ai_engine", "keyword"):
        nxt = "prompts" if "prompt" in METRICS[mk]["dimensions"] and dims[0] != "prompt" else "engines"
        out.append(f"Which {nxt} caused the {'increase' if (res['rows'][0].get(f'{mk}__change') or 0) >= 0 else 'decrease'}?" if res["rows"] else "Compare with the previous period")
    if not plan.get("compare"):
        out.append("Compare with the previous period")
    for d in ("ai_engine", "date", "competitor", "prompt", "country"):
        if d in METRICS[mk]["dimensions"] and d not in dims:
            out.append(f"Break it down by {DIMENSIONS[d]['label'].lower()}" if d != "date" else "Show the trend over time")
            break
    out += ["How was this calculated?", "Show the source URLs" if any(d in ("ai_visibility", "ai_citations") for d in metric_datasets(mk)) else "Save this query"]
    return out[:5]


def build_answer(res: Dict[str, Any], intent: str, interp: Dict[str, Any], ctx: engine.Ctx) -> Dict[str, Any]:
    plan = res["plan"]
    focus: Dict[str, Any] = {}
    evidence: List[Dict[str, Any]] = []
    if plan["dimensions"] and res["rows"]:
        top = res["rows"][0]
        focus = {d: top[d] for d in plan["dimensions"] if top.get(d) not in (None, engine.NOT_SET)}
        mk = plan["metrics"][0]
        s, e = resolve_range(plan["date_range"])
        for ds in metric_datasets(mk):
            evidence += engine.records(ctx, ds, s, e, plan["filters"], {d: top[d] for d in plan["dimensions"]}, plan["granularity"], metric=mk, limit=12)
    return {
        "intent": intent, "interpreter": interp.get("interpreter"), "headline": headline(res), "interpretation": res["interpretation"],
        "metrics_used": res["metrics"], "date_range": res["date_range"], "coverage": res["coverage"], "result": {k: res[k] for k in (
            "columns", "rows", "totals", "rows_total", "truncated", "chart")},
        "chart": res["chart"], "sources": res["sources"], "references": res["references"], "evidence": evidence[:12],
        "warnings": res["warnings"], "explanations": res["explanations"], "validation": res["validation"], "plan": plan, "focus": focus,
        "suggestions": _suggest(res, intent),
    }


# ------------------------------------------------------------------------------ special intents
def _event_impact(org: str, project: Dict[str, Any], user: Any, it: Dict[str, Any], ctx: engine.Ctx) -> Dict[str, Any]:
    pub = store.one("SELECT executed_at, published_url FROM gs_publishes WHERE org_id=? AND project_id=? AND status='live' AND executed_at IS NOT NULL "
                    "ORDER BY executed_at DESC LIMIT 1", (org, project["project_id"])) if _table("gs_publishes") else None
    metric = it["metric"]
    m = METRICS[metric]
    if DATASETS[m["dataset"]].get("windowed"):
        metric = "sessions"
        m = METRICS[metric]
    if not pub:
        return {"intent": "event_impact", "headline": "No content published through the GEO Content Studio was found, so there is no publish date to "
                "measure before and after.", "warnings": ["Publish content from Content → GEO Content Studio, or ask about a specific period."],
                "suggestions": ["How did organic traffic change month over month?", *EXAMPLES[:2]]}
    when = datetime.fromisoformat(pub["executed_at"].replace("Z", "+00:00")).date()
    today = datetime.now(timezone.utc).date()
    n = max(1, min(28, (today - when).days))
    filters = list(it.get("filters") or [])
    if metric == "sessions" and not any(f["dimension"] == "channel" for f in filters):
        filters.append({"dimension": "channel", "op": "in", "values": ["organic_search"]})
    filters = [f for f in filters if f["dimension"] in m["dimensions"]]
    base = {"metrics": [metric], "dimensions": [], "filters": filters}
    after_s, after_e = when + timedelta(days=1), when + timedelta(days=n)
    before_s, before_e = when - timedelta(days=n), when - timedelta(days=1)
    after = engine.execute(org, project, {**base, "date_range": {"preset": "custom", "start": after_s.isoformat(), "end": after_e.isoformat()}}, user=user, ctx=ctx)
    before = engine.execute(org, project, {**base, "date_range": {"preset": "custom", "start": before_s.isoformat(), "end": before_e.isoformat()}}, user=user, ctx=ctx)
    trend = engine.execute(org, project, {**base, "dimensions": ["date"], "date_range": {"preset": "custom", "start": before_s.isoformat(),
                                                                                         "end": after_e.isoformat()}, "chart": "line"}, user=user, ctx=ctx)
    a, b = after["totals"].get(metric), before["totals"].get(metric)
    label = m["label"] + (" (organic search)" if any(f["dimension"] == "channel" and f["values"] == ["organic_search"] for f in filters) else "")
    if a is None or b is None:
        head = f"{label} could not be compared around the publish date of {when}: " + ("; ".join(after["warnings"][:2]) or "no data in one of the windows.")
    else:
        change = a - b
        pct = f" ({change / b * 100:+.1f}%)" if b else ""
        verdict = "increased" if change > 0 else "decreased" if change < 0 else "did not change"
        head = (f"Yes — {label} **{verdict}** after publishing on {when}: {_fmt(b, m['unit'])} in the {n} days before vs "
                f"{_fmt(a, m['unit'])} in the {n} days after{pct}." if change > 0 else
                f"No — {label} **{verdict}** after publishing on {when}: {_fmt(b, m['unit'])} in the {n} days before vs {_fmt(a, m['unit'])} in the {n} days after{pct}.")
    warnings = list(dict.fromkeys(after["warnings"] + before["warnings"] + [
        "This compares equal windows before and after the publish date. It shows what changed, not that the content caused it: seasonality, "
        "campaigns and other releases can contribute."] + ([f"Only {n} day(s) have passed since publishing; the comparison will firm up with more data."] if n < 14 else [])))
    return {"intent": "event_impact", "interpreter": it.get("interpreter"), "headline": head,
            "interpretation": f"{label} in the {n} days before ({before_s} to {before_e}) vs the {n} days after ({after_s} to {after_e}) "
                              f"publishing {pub.get('published_url') or 'content'} on {when}.",
            "metrics_used": after["metrics"], "date_range": {"start": before_s.isoformat(), "end": after_e.isoformat(), "days": 2 * n},
            "coverage": after["coverage"], "result": {"columns": [{"key": "window", "label": "Window", "kind": "dimension"},
                                                                  {"key": metric, "label": label, "kind": "metric", "unit": m["unit"]}],
                                                      "rows": [{"window": f"Before ({before_s} – {before_e})", metric: b},
                                                               {"window": f"After ({after_s} – {after_e})", metric: a}],
                                                      "totals": {}, "rows_total": 2, "truncated": False, "chart": {"type": "bar", "x": "window", "y": [metric]}},
            "chart": trend["chart"], "trend": {"columns": trend["columns"], "rows": trend["rows"], "marker": when.isoformat()},
            "sources": after["sources"], "references": [{"dataset": "gs_publishes", "row": {}, "records": [pub]}], "evidence": [pub],
            "warnings": warnings, "explanations": after["explanations"], "validation": after["validation"], "plan": trend["plan"], "focus": {},
            "suggestions": ["Which pages gained the most sessions?", "Did AI citations of our pages increase after publishing?", "How was this calculated?"]}


def _table(name: str) -> bool:
    try:
        return bool(store.select("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)))
    except Exception:  # noqa: BLE001
        return False


def _explain(ctxd: Dict[str, Any]) -> Dict[str, Any]:
    last = ctxd.get("last_answer") or {}
    if not last:
        return {"intent": "explain", "headline": "Ask a question first; then I can show exactly how its numbers were calculated.", "suggestions": EXAMPLES[:3]}
    lines = list(last.get("explanations") or [])
    cov = [f"{c['label']}: {c.get('rows_scanned') or 0} rows read, status {c['status'].replace('_', ' ').lower()}"
           + (f", newest data {str(c['last_data_at'])[:10]}" if c.get("last_data_at") else "") for c in last.get("coverage") or []]
    return {"intent": "explain", "headline": "Here is how the last answer was calculated.", "interpretation": last.get("interpretation"),
            "explanations": lines + ["Data read: " + "; ".join(cov)] if cov else lines, "metrics_used": last.get("metrics_used"),
            "date_range": last.get("date_range"), "sources": last.get("sources"), "warnings": last.get("warnings") or [], "plan": last.get("plan"),
            "steps": ["Interpreted the question into a query plan using only approved metrics and dimensions.",
                      "Validated the plan (metrics, groupings, filters, date range and limits).",
                      "Checked your role may view every dataset used.",
                      "Read each dataset with parameterised queries limited to this organisation and project.",
                      "Grouped and aggregated with each metric's documented rule; compared periods where asked.",
                      "Validated the returned values (ranges, positions, counts) and attached coverage and freshness."],
            "suggestions": ["Summarise this session", "Save this query"]}


def _summary(sess: Dict[str, Any]) -> Dict[str, Any]:
    answered = [t for t in sess["turns"] if t["intent"] not in ("clarify", "summarize", "explain", "save") and (t.get("answer") or {}).get("headline")]
    if not answered:
        return {"intent": "summarize", "headline": "Nothing to summarise yet.", "suggestions": EXAMPLES[:3]}
    bullets = [f"Q: {t['question']} — {t['answer']['headline']}" for t in answered]
    warns = list(dict.fromkeys(w for t in answered for w in (t["answer"].get("warnings") or [])))[:6]
    return {"intent": "summarize", "headline": f"Summary of {len(answered)} answered question(s) in this session.", "summary": bullets,
            "warnings": warns, "suggestions": ["Save this as a report", "How was this calculated?"]}


# ------------------------------------------------------------------------------ ask
async def ask(org: str, project: Dict[str, Any], user: Any, sid: str, question: str, *, today: Optional[date] = None) -> Dict[str, Any]:
    question = (question or "").strip()
    if not 2 <= len(question) <= 1000:
        raise ValueError("Ask a question of 2–1000 characters.")
    t0 = time.monotonic()
    sess = get_session(org, project["project_id"], user, sid)
    ctxd = sess.get("context") or {}
    ectx = engine.Ctx(org, project)
    allowed = engine.allowed_datasets(user, org)
    avail_cache: Dict[str, bool] = {}

    def available(ds: str) -> bool:
        if ds not in avail_cache:
            s, e = resolve_range({"preset": "last_28_days"})
            avail_cache[ds] = bool(allowed.get(ds)) and ectx.fetch(ds, s, e, dims=[])["status"] == "MEASURED"
        return avail_cache[ds]

    it = interpret.rules(question, ctxd, project, brand=ectx.brand, today=today or datetime.now(timezone.utc).date(), available=available)
    if it["intent"] == "clarify" and store.settings(org)["analyst_llm"]:
        model = await interpret.llm(question, ctxd, org)
        if model and model.get("intent") == "query":
            it = model
    answer: Dict[str, Any]
    status, err = "ok", None
    try:
        if it["intent"] == "explain":
            answer = _explain(ctxd)
        elif it["intent"] == "summarize":
            answer = _summary(sess)
        elif it["intent"] == "save":
            if not ctxd.get("last_plan"):
                answer = {"intent": "save", "headline": "There is no query to save yet; ask a question first."}
            else:
                q = save_query(org, project["project_id"], user, title=it.get("title") or ctxd.get("last_question") or "Saved query",
                               plan=ctxd["last_plan"], question=ctxd.get("last_question"))
                answer = {"intent": "save", "headline": f"Saved as “{q['title']}”. Find it under Saved queries.", "saved_query": q}
        elif it["intent"] == "event_impact":
            answer = _event_impact(org, project, user, it, ectx)
        elif it["intent"] == "clarify":
            answer = {"intent": "clarify", "headline": "I couldn't map that to the data I can measure. " + (it.get("reason") or ""),
                      "suggestions": EXAMPLES, "metrics_available": [{"key": m["key"], "label": m["label"]} for m in METRICS.values()][:25]}
            status = "clarify"
        else:
            res = engine.execute(org, project, it["plan"], user=user, ctx=ectx)
            answer = build_answer(res, it["intent"], it, ectx)
            if it["intent"] == "evidence":
                answer["headline"] = (f"{len(answer['evidence'])} underlying observation(s) for {', '.join(f'{k}: {v}' for k, v in (it.get('focus') or answer['focus']).items())}."
                                      if answer["evidence"] else "There are no record-level observations for this result (first-party traffic and Search Console are "
                                                                 "aggregate-only).")
    except engine.AccessDenied as exc:
        answer, status, err = {"intent": "denied", "headline": str(exc)}, "denied", str(exc)
    except PlanError as exc:
        answer, status, err = {"intent": "clarify", "headline": f"I couldn't build a valid query: {exc}", "suggestions": EXAMPLES[:4]}, "invalid", str(exc)
    answer.setdefault("interpreter", it.get("interpreter"))
    answer["question"] = question
    seq = len(sess["turns"]) + 1
    plan = answer.get("plan")
    store.insert("bi_turns", {"turn_id": store.new_id("bit"), "session_id": sid, "org_id": org, "seq": seq, "question": question[:1000],
                              "intent": answer.get("intent", it["intent"]), "interpreter": it.get("interpreter") or "rules",
                              "plan_json": store.j(plan) if plan else None, "answer_json": store.j(answer), "created_at": store.now()})
    if plan and answer.get("intent") in ("query", "drilldown", "followup", "chart", "evidence", "event_impact"):
        brief = {k: answer.get(k) for k in ("headline", "explanations", "coverage", "sources", "warnings", "interpretation", "metrics_used", "date_range", "plan")}
        ctxd = {"last_plan": plan, "last_question": question, "focus": answer.get("focus") or ctxd.get("focus") or {}, "last_answer": brief,
                "last_intent": answer.get("intent")}
    title = sess["title"] if sess["title"] != "New analysis" else question[:80]
    store.update("bi_sessions", "session_id", sid, {"context_json": store.j(ctxd), "updated_at": store.now(), "title": title}, "org_id=?", (org,))
    engine.log(org, project["project_id"], user, "analyst", question=question, plan=plan, status=status, error=err,
               rows=(answer.get("result") or {}).get("rows_total"), duration_ms=int((time.monotonic() - t0) * 1000))
    answer["seq"] = seq
    return answer


# ------------------------------------------------------------------------------ saved queries
def save_query(org: str, project_id: str, user: Any, *, title: str, plan: Dict[str, Any], question: Optional[str] = None,
               chart: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    from app.bi.plan import validate

    valid = validate(plan)
    if not (title or "").strip():
        raise ValueError("Give the query a title.")
    qid = store.new_id("biq")
    store.insert("bi_saved_queries", {"query_id": qid, "org_id": org, "project_id": project_id, "title": title.strip()[:200], "question": (question or "")[:1000] or None,
                                      "plan_json": store.j(valid), "chart_json": store.j(chart or {}), "created_by": getattr(user, "email", None) or _uid(user),
                                      "created_at": store.now(), "updated_at": store.now()})
    return store.one("SELECT * FROM bi_saved_queries WHERE query_id=?", (qid,)) or {}
