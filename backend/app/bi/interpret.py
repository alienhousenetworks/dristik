"""Natural language → intent + constrained query plan.

Two interpreters, both producing the same output and both validated by ``plan.validate``:

* ``rules`` (always available, deterministic): resolves metrics, dimensions, direction, change, dates, entities
  (competitors, AI engines, countries, devices, quoted text) and follow-up context from the session.
* ``llm`` (optional): used only when the rules cannot resolve a metric and the organisation allows it. The model
  sees the catalogue and the session context and may only return a JSON plan; it never writes SQL and never sees
  customer rows. Its plan is validated exactly like a builder plan; anything invalid becomes a clarification.
"""
from __future__ import annotations

import calendar
import json
import re
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional, Tuple

from app.bi.catalog import DIMENSIONS, METRICS, METRICS_LIST
from app.bi.plan import PlanError, validate

ENGINES = {"chatgpt": "chatgpt", "chat gpt": "chatgpt", "openai": "chatgpt", "gpt": "chatgpt", "gemini": "gemini", "claude": "claude",
           "perplexity": "perplexity", "copilot": "copilot", "grok": "grok", "deepseek": "deepseek", "ai overview": "google_ai_overview",
           "ai overviews": "google_ai_overview", "ai mode": "google_ai_mode", "meta ai": "meta"}
COUNTRIES = {"united states": "US", "usa": "US", "the us": "US", "america": "US", "united kingdom": "GB", "uk": "GB", "britain": "GB",
             "england": "GB", "germany": "DE", "france": "FR", "india": "IN", "canada": "CA", "australia": "AU", "spain": "ES", "italy": "IT",
             "netherlands": "NL", "brazil": "BR", "mexico": "MX", "japan": "JP", "singapore": "SG", "ireland": "IE", "sweden": "SE",
             "uae": "AE", "united arab emirates": "AE", "south africa": "ZA", "new zealand": "NZ"}
MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m} | {m.lower(): i for i, m in enumerate(calendar.month_abbr) if m}

# subject nouns → dimensions (longest phrases first)
DIM_WORDS: List[Tuple[str, str]] = sorted([
    ("landing pages", "page"), ("landing page", "page"), ("pages", "page"), ("page", "page"), ("urls", "page"), ("url", "page"),
    ("articles", "page"), ("article", "page"), ("blog posts", "page"),
    ("competitors", "competitor"), ("competitor", "competitor"), ("brands", "competitor"), ("rivals", "competitor"),
    ("prompts", "prompt"), ("prompt", "prompt"), ("questions", "prompt"),
    ("prompt tags", "prompt_tag"), ("prompt tag", "prompt_tag"), ("tags", "prompt_tag"), ("tag", "prompt_tag"), ("topics", "prompt_tag"),
    ("domains", "domain"), ("domain", "domain"), ("websites", "domain"), ("sites", "domain"), ("publishers", "domain"),
    ("sources", "domain"), ("source", "domain"),
    ("keywords", "keyword"), ("keyword", "keyword"), ("search terms", "keyword"), ("search queries", "keyword"), ("queries", "keyword"),
    ("ai engines", "ai_engine"), ("ai engine", "ai_engine"), ("engines", "ai_engine"), ("engine", "ai_engine"), ("platforms", "ai_engine"),
    ("platform", "ai_engine"), ("assistants", "ai_engine"), ("llms", "ai_engine"), ("models", "ai_engine"),
    ("countries", "country"), ("country", "country"), ("markets", "country"), ("market", "country"),
    ("cities", "city"), ("city", "city"), ("languages", "language"), ("language", "language"),
    ("products", "product"), ("product", "product"), ("campaigns", "campaign"), ("campaign", "campaign"),
    ("workflows", "workflow"), ("workflow", "workflow"), ("devices", "device"), ("device", "device"),
    ("channels", "channel"), ("channel", "channel"), ("source categories", "source_category"), ("categories", "category"),
    ("category", "category"), ("severity", "severity"), ("events", "conversion_event"), ("conversion events", "conversion_event"),
], key=lambda x: -len(x[0]))
TIME_WORDS = [(r"\b(daily|per day|each day|by day|day by day|over time|trend|trending|timeline)\b", "day"),
              (r"\b(weekly|per week|each week|by week|week by week)\b", "week"), (r"\b(monthly|per month|each month|by month|month by month)\b", "month")]
UP = r"\b(gain(?:ed|s|ing)?|increas\w*|grew|grow\w*|rose|rising|improv\w*|went up|up the most|climb\w*|jump\w*|surg\w*)\b"
DOWN = r"\b(lost|los(?:e|es|ing)|declin\w*|drop\w*|fell|fall\w*|decreas\w*|went down|down the most|worse\w*|shrank|shrink\w*|slipp\w*)\b"
HIGH = r"\b(most|highest|top|best|biggest|largest|greatest|leading|strongest|maximum|max)\b"
LOW = r"\b(lowest|least|fewest|worst|bottom|smallest|weakest|minimum|min|poorest)\b"
CAUSE = r"\b(caused|cause|drove|drive|driving|driven|behind|contributed|contribute|explains?|responsible|led to|lead to|came from|come from|where did|why)\b"
FOLLOW_REF = r"\b(that|those|this|it|them|they|the increase|the decrease|the drop|the gain|the change|same)\b"
CHARTS = {"line": "line", "bar": "bar", "pie": "pie", "area": "area", "stacked": "stacked_bar", "table": "table", "kpi": "kpi", "number": "kpi"}


def _has(q: str, pat: str) -> bool:
    return re.search(pat, q) is not None


# ------------------------------------------------------------------------------ dates
def parse_dates(q: str, today: date) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """(date_range, compare) found in the question, or (None, None)."""
    compare = None
    if _has(q, r"\b(year over year|yoy|vs\.? last year|versus last year|compared (?:to|with) last year|same period last year)\b"):
        compare = "previous_year"
    elif _has(q, r"\b(compared? (?:to|with)|vs\.?|versus|than) (?:the )?(previous|prior|last|preceding) (period|month|week|quarter)\b|"
                 r"\b(month over month|week over week|mom|wow|period over period)\b"):
        compare = "previous_period"
    m = re.search(r"\bbetween (\d{4}-\d{2}-\d{2}) and (\d{4}-\d{2}-\d{2})\b", q)
    if m:
        return {"preset": "custom", "start": m.group(1), "end": m.group(2)}, compare
    m = re.search(r"\bsince (\d{4}-\d{2}-\d{2})\b", q)
    if m:
        return {"preset": "custom", "start": m.group(1), "end": today.isoformat()}, compare
    m = re.search(r"\b(?:last|past|previous) (\d{1,3}) (day|days|week|weeks|month|months)\b", q)
    if m:
        n = int(m.group(1)) * {"day": 1, "week": 7, "month": 30}[m.group(2).rstrip("s")]
        preset = {7: "last_7_days", 28: "last_28_days", 30: "last_30_days", 90: "last_90_days", 365: "last_365_days"}.get(n)
        if preset:
            return {"preset": preset}, compare
        return {"preset": "custom", "start": (today - timedelta(days=n - 1)).isoformat(), "end": today.isoformat()}, compare
    table = [(r"\btoday\b", {"preset": "custom", "start": today.isoformat(), "end": today.isoformat()}),
             (r"\byesterday\b", {"preset": "custom", "start": (today - timedelta(days=1)).isoformat(), "end": (today - timedelta(days=1)).isoformat()}),
             (r"\bthis week\b", {"preset": "this_week"}), (r"\blast week\b|\bprevious week\b", {"preset": "last_week"}),
             (r"\bthis month\b|\bmonth to date\b|\bmtd\b", {"preset": "this_month"}), (r"\blast month\b|\bprevious month\b", {"preset": "last_month"}),
             (r"\bthis quarter\b|\bqtd\b", {"preset": "this_quarter"}), (r"\blast quarter\b|\bprevious quarter\b", {"preset": "last_quarter"}),
             (r"\bthis year\b|\byear to date\b|\bytd\b", {"preset": "year_to_date"}),
             (r"\blast year\b|\bpast year\b|\blast 12 months\b|\bpast 12 months\b", {"preset": "last_365_days"})]
    for pat, dr in table:
        if _has(q, pat):
            # "vs last month" is a comparison, not the reporting period
            if compare and dr.get("preset") in ("last_month", "last_week", "last_quarter", "last_365_days") and _has(q, r"(vs\.?|versus|compared|than) " + pat[2:]):
                continue
            return dr, compare
    m = re.search(r"\b(?:in|during|for) (" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\b(?: (\d{4}))?", q)
    if m:
        mon = MONTHS[m.group(1)]
        yr = int(m.group(2)) if m.group(2) else (today.year if mon <= today.month else today.year - 1)
        last = calendar.monthrange(yr, mon)[1]
        return {"preset": "custom", "start": date(yr, mon, 1).isoformat(), "end": min(date(yr, mon, last), today).isoformat()}, compare
    return None, compare


# ------------------------------------------------------------------------------ metric resolution
ALIASES: List[Tuple[str, str]] = sorted({(a.lower(), m["key"]) for m in METRICS_LIST for a in [m["label"].lower()] + m["aliases"]},
                                        key=lambda x: -len(x[0]))


def _metric(q: str, subject: Optional[str], available: Callable[[str], bool]) -> Optional[str]:
    """Context-sensitive overrides first, then the catalogue's aliases."""
    if _has(q, r"\b(cite|cites|cited|citing|citation|citations)\b") and _has(q, r"\b(but not|not us|without us|instead of us|and not us|not ours|but not ours)\b"):
        return "competitor_only_citations"
    if _has(q, r"\bshare of voice\b|\bsov\b"):
        return "share_of_voice"
    if _has(q, r"\bcitation position|position of (?:our|my) citations|cited position\b"):
        return "avg_ai_citation_position" if subject not in ("page", "domain") else "avg_own_citation_position"
    if _has(q, r"\b(ai citations?|citations?|cited|sources cited)\b"):
        if subject == "competitor" or _has(q, r"\bcompetitors?\b.*\bcitations?\b|\bcitations?\b.*\bcompetitors?\b"):
            return "competitor_citation_count"
        if subject == "page" or _has(q, r"\b(our|my|we)\b.*\b(pages?|content|site)\b"):
            return "own_citation_count"
        if subject in ("prompt", "prompt_tag", "ai_engine") and _has(q, r"\b(our|my|we|us|brand)\b"):
            return "ai_citation_rate"
        return "citation_count"
    if _has(q, r"\borganic traffic\b|\borganic sessions\b|\borganic visits\b"):
        return "sessions" if available("traffic") else "organic_clicks"
    if _has(q, r"\borganic revenue\b"):
        return "ga4_organic_revenue" if available("ga4_organic") and not available("conversions") else "revenue"
    if _has(q, r"\bai (referral|referrals|referred|traffic|sessions|visits)\b|\breferrals? from ai\b|\bai-referred\b"):
        return "ai_referral_sessions"
    if _has(q, r"\b(rankings?|ranked|rank|google positions?|serp positions?)\b") and not _has(q, r"\bdomain rank\b"):
        return "avg_rank_position"
    for alias, key in ALIASES:
        if re.search(r"\b" + re.escape(alias) + r"\b", q):
            return key
    return None


def _subject(q: str) -> Optional[str]:
    """The thing being ranked: 'which X', 'what X', 'top N X', 'X with the most …'."""
    for pat in (r"\b(?:which|what|whose)\s+(?:of (?:our|my|the) )?(?:(?:ai|top|best|worst)\s+)?([a-z][a-z ]{1,30}?)\s+(?:has|have|had|is|are|was|were|get|gets|got|"
                r"received?|receives|generate|generates|generated|gained|lost|cite|cites|caused|drove|drive|show|shows|send|sends|bring|brings|perform|"
                r"performs|mention|mentions|did|do|does|with|in|on|from|for|lead|leads|rank|ranks|saw|see|sees|had|declin|drop|grew|increas)",
                r"\btop\s+\d*\s*([a-z][a-z ]{1,30}?)\s+(?:by|for|in|with|$)", r"\b(?:by|per|across|for each|for every|each)\s+([a-z][a-z ]{1,25})"):
        m = re.search(pat, q)
        if m:
            words = m.group(1).strip()
            for phrase, dim in DIM_WORDS:
                if re.search(r"\b" + re.escape(phrase) + r"\b", words):
                    return dim
    for phrase, dim in DIM_WORDS:  # "pages that lost citations", "keywords with declining rankings"
        if re.search(r"^(?:show me |list |show |find |give me )?(?:the )?(?:our |my )?" + re.escape(phrase) + r"\b", q):
            return dim
    return None


def _breakdowns(q: str) -> List[str]:
    out = []
    for m in re.finditer(r"\b(?:by|per|split by|broken down by|break(?: it| this| that)? down by|for each|across)\s+([a-z][a-z ]{1,25})", q):
        for phrase, dim in DIM_WORDS:
            if m.group(1).startswith(phrase):
                out.append(dim)
                break
    for pat, _ in TIME_WORDS:
        if _has(q, pat):
            out.append("date")
    return out


def _fix_dim(dim: str, metric: Optional[str]) -> Optional[str]:
    if dim == "category":
        if metric and METRICS[metric]["dataset"] == "technical_issues":
            return "issue_category"
        return "source_category"
    return dim


# ------------------------------------------------------------------------------ entities
def _entities(q_raw: str, q: str, project: Dict[str, Any], brand: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    comps = []
    for c in project.get("competitors") or []:
        if c.get("status", "ACTIVE") != "ACTIVE":
            continue
        name, host = (c.get("name") or "").lower(), c["hostname"].lower()
        if (name and re.search(r"\b" + re.escape(name) + r"\b", q)) or host in q or host.split(".")[0] in re.findall(r"[a-z0-9-]+", q):
            comps.append(c.get("name") or c["hostname"])
    if comps:
        if _has(q, r"\b(us|we|our|ours|ourselves|my)\b") or (brand and brand.lower() in q):
            comps.append(brand)
        out.append({"dimension": "competitor", "op": "in", "values": list(dict.fromkeys(comps))})
    engines = sorted({v for k, v in ENGINES.items() if re.search(r"\b" + re.escape(k) + r"\b", q)})
    if engines:
        out.append({"dimension": "ai_engine", "op": "in", "values": engines})
    countries = sorted({v for k, v in COUNTRIES.items() if re.search(r"\b(?:in|from|for) (?:the )?" + re.escape(k) + r"\b", q)})
    if countries:
        out.append({"dimension": "country", "op": "in", "values": countries})
    dev = re.search(r"\bon (mobile|desktop|tablet)\b", q)
    if dev:
        out.append({"dimension": "device", "op": "in", "values": [dev.group(1)]})
    quoted = re.findall(r"[\"“']([^\"”']{3,120})[\"”']", q_raw)
    if quoted:
        out.append({"dimension": "_quoted", "op": "contains", "values": quoted})
    if _has(q, r"\bfrom ai\b|\bai channel\b") and not engines:
        out.append({"dimension": "channel", "op": "in", "values": ["ai"]})
    return out


# ------------------------------------------------------------------------------ rules interpreter
def rules(question: str, context: Dict[str, Any], project: Dict[str, Any], *, brand: str, today: date,
          available: Callable[[str], bool]) -> Dict[str, Any]:
    q_raw = question.strip()
    q = re.sub(r"\s+", " ", q_raw.lower().replace("’", "'").rstrip("?.! "))
    prev = context.get("last_plan")
    focus = context.get("focus") or {}
    has_prev = bool(prev)

    # meta intents
    if _has(q, r"\b(how (?:was|is|did you|were|are) (?:this|that|it|these|those|the \w+)? ?(?:calculated|computed|worked out|measured|derived)|"
               r"explain (?:the |this |that )?(?:calculation|number|numbers|result|metric|method)|how do you (?:calculate|measure)|show (?:the )?(?:calculation|math|working))\b"):
        return {"intent": "explain", "interpreter": "rules"}
    if _has(q, r"\b(summari[sz]e|summary|sum up|recap|tl;?dr|key takeaways|wrap up)\b"):
        return {"intent": "summarize", "interpreter": "rules"}
    if _has(q, r"^(please )?save\b|\bsave (this|that|it|the query|the question|as a (?:saved )?query)\b"):
        title = re.sub(r"^(please )?save (this|that|it)?( query| question)?( as)?", "", q_raw, flags=re.I).strip(" :\"'") or None
        return {"intent": "save", "title": title, "interpreter": "rules"}
    chart = next((v for k, v in CHARTS.items() if re.search(r"\b(as|show|make|switch to|use|into|in) (a |an )?" + k + r"\b", q)), None)
    if chart and has_prev and not _metric(q, None, available):
        return {"intent": "chart", "chart": chart, "plan": {**prev, "chart": chart}, "interpreter": "rules"}
    if has_prev and _has(q, r"\b(show|list|give me|see)\b.*\b(source urls?|urls|sources|evidence|observations|answers|raw data|underlying)\b") \
            and not _has(q, r"\b(which|what) (sources|domains)\b"):
        return {"intent": "evidence", "plan": prev, "focus": focus, "interpreter": "rules"}

    subject = _fix_dim(_subject(q) or "", None) or None
    metric = _metric(q, subject, available)
    if subject:
        subject = _fix_dim(subject, metric)
    breakdowns = [_fix_dim(d, metric) for d in _breakdowns(q)]
    dr, compare = parse_dates(q, today)
    ents = _entities(q_raw, q, project, brand)
    is_cause = _has(q, CAUSE)
    signal = (is_cause or _has(q, FOLLOW_REF) or bool(subject) or bool(breakdowns) or bool(dr) or bool(compare) or bool(ents)
              or _has(q, r"^(and|what about|how about|and for|now|then|also|only|just|instead|same)\b"))
    is_follow = has_prev and signal and (metric is None or is_cause or _has(q, FOLLOW_REF))

    # event impact: "did organic traffic increase after publishing new content?"
    if _has(q, r"\bafter (?:we |i )?(?:publish\w*|launch\w*|releas\w*|the new content|new content|going live)\b|"
               r"\bsince (?:we |i )?(?:publish\w*|launch\w*)\b|\bbefore and after\b"):
        return {"intent": "event_impact", "metric": metric or ("sessions" if available("traffic") else "own_citation_count"),
                "filters": [e for e in ents if e["dimension"] != "_quoted"], "interpreter": "rules"}

    up, down = _has(q, UP), _has(q, DOWN)
    high, low = _has(q, HIGH), _has(q, LOW)
    plan: Dict[str, Any]
    if is_follow and prev and (metric is None or is_cause):
        plan = json.loads(json.dumps(prev))
        plan.pop("having", None)
        metric = metric or plan["metrics"][0]
        plan["metrics"] = [metric] + [m for m in plan["metrics"] if m != metric][:2]
        new_dim = subject or (breakdowns[0] if breakdowns else None)
        if is_cause and focus:  # drill into the focused entity (e.g. the competitor that gained most)
            fdims = [d for d in focus if d != new_dim and d in METRICS[metric]["dimensions"] and d != "date"]
            plan["filters"] = [f for f in plan.get("filters") or [] if f["dimension"] not in fdims] + \
                              [{"dimension": d, "op": "in", "values": [str(focus[d])]} for d in fdims]
            if not new_dim:
                new_dim = next((d for d in ("prompt", "page", "keyword", "domain", "ai_engine") if d in METRICS[metric]["dimensions"] and d not in focus), None)
        prev_dims = [d for d in prev.get("dimensions") or [] if d != "date"]
        if new_dim == "date" or (not new_dim and breakdowns[:1] == ["date"]):
            # "how does that trend?" keeps the previous breakdown as the chart series
            plan["dimensions"] = ["date"] + [d for d in prev_dims[:1] if d in METRICS[metric]["dimensions"]]
            plan["granularity"] = _gran(q)
        elif new_dim:
            plan["dimensions"] = [new_dim] + [d for d in breakdowns if d != new_dim][:1]
        elif breakdowns:
            plan["dimensions"] = breakdowns[:2]
        if dr:
            plan["date_range"] = dr
        if compare:
            plan["compare"] = compare
        if is_cause and plan.get("compare"):
            direction = "asc" if (down or (plan.get("sort") or {}).get("direction") == "asc" and not up) else "desc"
            if METRICS[metric]["lower_is_better"] and (up or down):
                direction = "desc" if down else "asc"
            plan["sort"] = {"by": metric, "on": "change", "direction": direction}
            plan["having"] = {"metric": metric, "on": "change", "op": "<" if direction == "asc" else ">", "value": 0}
        else:
            ps = prev.get("sort") or {}
            keep = ps.get("by") in plan["metrics"] and plan["dimensions"][:1] != ["date"] and (ps.get("on") == "value" or plan.get("compare"))
            plan["sort"] = ps if keep else None
            if keep and prev.get("having") and plan.get("compare"):
                plan["having"] = prev["having"]
        swaps = [e for e in ents if e["dimension"] != "_quoted"]
        for e in swaps:  # "what about Beta?" replaces that filter
            plan["filters"] = [f for f in plan.get("filters") or [] if f["dimension"] != e["dimension"]] + [e]
        plan["chart"] = "auto"
        intent = "drilldown" if is_cause else "followup"
    else:
        if not metric:
            return {"intent": "clarify", "interpreter": "rules", "reason": "I could not tell which measure you mean."}
        dims = []
        if subject and subject in METRICS[metric]["dimensions"]:
            dims.append(subject)
        elif subject:
            alt = _alternative(metric, subject)
            if alt:
                metric = alt
                dims.append(subject)
        for d in breakdowns:
            if d not in dims and d in METRICS[metric]["dimensions"]:
                dims.append(d)
        changing = up or down
        if changing and not compare:
            compare = "previous_period"
        if not dr and _has(q, r"\b(month over month|mom)\b"):
            dr = {"preset": "last_30_days"}
        elif not dr and _has(q, r"\b(week over week|wow)\b"):
            dr = {"preset": "last_7_days"}
        plan = {"metrics": [metric], "dimensions": dims[:3], "filters": [], "date_range": dr or (context.get("last_plan") or {}).get("date_range")
                or {"preset": "last_28_days"}, "compare": compare, "chart": chart or "auto", "granularity": _gran(q)}
        lower = METRICS[metric]["lower_is_better"]
        if changing and dims and dims[0] != "date":
            # for positions, "declining" means the number went up
            direction = ("desc" if down else "asc") if lower else ("asc" if down else "desc")
            plan["sort"] = {"by": metric, "on": "change", "direction": direction}
            plan["having"] = {"metric": metric, "on": "change", "op": ">" if direction == "desc" else "<", "value": 0}
        elif dims and dims[0] != "date":
            if lower:  # positions: "best rankings" = smallest number, "worst" = largest
                asc = not _has(q, r"\b(worst|lowest|poorest|bottom)\b")
            else:
                asc = low and not high
            plan["sort"] = {"by": metric, "on": "value", "direction": "asc" if asc else "desc"}
        n = re.search(r"\btop (\d{1,3})\b|\b(\d{1,3}) (?:best|worst|top|most|least)\b", q)
        plan["limit"] = int(n.group(1) or n.group(2)) if n else (10 if dims and dims[0] != "date" else 100)
        for e in ents:
            if e["dimension"] == "_quoted":
                tgt = next((d for d in ("prompt", "page", "keyword", "product", "campaign") if d in METRICS[metric]["dimensions"]), None)
                if tgt:
                    plan["filters"].append({"dimension": tgt, "op": "contains", "values": e["values"]})
            elif e["dimension"] in METRICS[metric]["dimensions"]:
                plan["filters"].append(e)
        if _has(q, r"\borganic (traffic|sessions|visits)\b") and metric == "sessions":
            plan["filters"].append({"dimension": "channel", "op": "in", "values": ["organic_search"]})
        if any(f["dimension"] == "competitor" and len(f["values"]) > 1 for f in plan["filters"]) and "competitor" not in plan["dimensions"]:
            plan["dimensions"] = (["competitor"] + plan["dimensions"])[:3]  # "compare us with Rival"
        intent = "query"
    try:
        valid = validate(plan)
    except PlanError as exc:
        return {"intent": "clarify", "interpreter": "rules", "reason": str(exc), "draft": plan}
    return {"intent": intent, "plan": valid, "interpreter": "rules", "follow_up": intent in ("drilldown", "followup")}


def _gran(q: str) -> str:
    for pat, g in TIME_WORDS:
        if _has(q, pat) and g != "day":
            return g
    return "day"


def _alternative(metric: str, dim: str) -> Optional[str]:
    """A sibling metric that supports the requested grouping (e.g. citations by competitor → competitor citations)."""
    fam = {"citation_count": ["competitor_citation_count", "own_citation_count"], "own_citation_count": ["citation_count"],
           "ai_citation_rate": ["competitor_citation_count", "citation_count"], "sessions": ["conversions"], "revenue": ["ga4_organic_revenue"],
           "organic_clicks": ["sessions"], "avg_brand_position": ["avg_rank_position"]}
    for alt in fam.get(metric, []):
        if dim in METRICS[alt]["dimensions"]:
            return alt
    return None


# ------------------------------------------------------------------------------ LLM interpreter
SYSTEM = """You translate a marketing analytics question into a JSON query plan for Dristik's governed metrics layer.
Return ONLY a JSON object: {"intent": "query" | "clarify", "plan": {...} | null, "reason": "<short>"}.
Plan fields: metrics (catalogue keys, 1-3), dimensions (catalogue keys, 0-2, each allowed for every metric), filters
([{"dimension", "op": "in"|"not_in"|"contains", "values": [...]}]), date_range ({"preset": one of last_7_days, last_28_days,
last_30_days, last_90_days, this_week, last_week, this_month, last_month, this_quarter, last_quarter, year_to_date,
last_365_days} or {"preset":"custom","start":"YYYY-MM-DD","end":"YYYY-MM-DD"}), compare (null|"previous_period"|"previous_year"),
sort ({"by": metric or dimension, "direction": "asc"|"desc", "on": "value"|"change"}), limit (1-100).
Never write SQL. Never invent metric or dimension keys. If the question cannot be answered with the catalogue, use intent "clarify"."""


async def llm(question: str, context: Dict[str, Any], org: str) -> Optional[Dict[str, Any]]:
    from app.workflows import llm as wl

    cat = {"metrics": [{"key": m["key"], "label": m["label"], "dimensions": m["dimensions"], "definition": m["definition"][:160]} for m in METRICS_LIST],
           "dimensions": list(DIMENSIONS)}
    user = json.dumps({"question": question[:500], "previous_plan": context.get("last_plan"), "focus": context.get("focus"), "catalogue": cat})
    try:
        from app.data_platform.ai_ledger import ai_context

        with ai_context(org, feature="bi_analyst"):
            res = await wl.complete(org, "platform", SYSTEM, user, max_tokens=700, timeout_s=30, temperature=0)
    except Exception:  # noqa: BLE001 - no model available: the rules answer stands
        return None
    text = (res.get("text") or "").strip()
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        out = json.loads(m.group(0))
    except ValueError:
        return None
    if out.get("intent") != "query" or not isinstance(out.get("plan"), dict):
        return {"intent": "clarify", "interpreter": "llm", "reason": out.get("reason") or "The question is outside what the data covers."}
    try:
        return {"intent": "query", "plan": validate(out["plan"]), "interpreter": "llm",
                "cost_usd": res.get("cost_usd"), "model": res.get("model")}
    except PlanError as exc:
        return {"intent": "clarify", "interpreter": "llm", "reason": f"The interpreted plan was not valid: {exc}"}
