"""AI robots policy: import, render, validate, detect conflicts and evaluate.

A policy is structured data, never free text, so every rule it renders is known to be well formed:

    {"crawlers": {"GPTBot": {"mode": "block"}, "OAI-SearchBot": {"mode": "allow"}, ...},
     "custom_agents": [{"token": "ExampleBot", "mode": "restrict", "disallow": ["/private/"]}],
     "global_disallow": ["/account/"],   # applied to every managed agent that is not blocked outright
     "inherit_default_rules": True,      # copy the `User-agent: *` rules into each managed group
     "sitemaps": ["https://example.com/sitemap.xml"],
     "base": "<the customer's other robots.txt rules, kept verbatim>"}

Modes: ``inherit`` (no group: the agent follows ``User-agent: *``), ``allow``, ``block`` (Disallow: /)
and ``restrict`` (allowed except listed paths).

Why ``inherit_default_rules``: under RFC 9309 an agent with its own group ignores the ``*`` group
completely, so ``User-agent: GPTBot / Allow: /`` would silently re-open every path the site closed for
everyone else (``/admin``, ``/cart`` ...). Managed groups therefore repeat the ``*`` rules unless the
customer turns that off, and the conflict check reports when it is off.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

from app.ai_files import catalog
from app.crawl.robots import evaluate_robots

BEGIN = "# BEGIN Dristik AI crawler policy"
END = "# END Dristik AI crawler policy"
MODES = ("inherit", "allow", "block", "restrict")
MAX_ROBOTS_BYTES = 500 * 1024  # Google ignores anything past 500 KiB
MAX_PATHS = 200
KNOWN_FIELDS = {"user-agent", "allow", "disallow", "sitemap", "crawl-delay", "host", "clean-param", "request-rate",
                "visit-time", "content-signal"}
_FULL_BLOCK = {"/", "/*"}


class PolicyError(ValueError):
    pass


# ------------------------------------------------------------------------------ parsing into groups (line aware)
@dataclass
class Group:
    agents: List[str] = field(default_factory=list)
    rules: List[Tuple[str, str]] = field(default_factory=list)  # (field, value) in order, e.g. ("disallow", "/x")
    start_line: int = 0


@dataclass
class Parsed:
    groups: List[Group]
    sitemaps: List[str]
    other: List[Tuple[int, str]]  # lines outside groups we keep (comments, unknown directives)


def strip_managed_block(text: str) -> str:
    out, inside = [], False
    for line in (text or "").splitlines():
        s = line.strip()
        if s.startswith(BEGIN):
            inside = True
            continue
        if s.startswith(END):
            inside = False
            continue
        if not inside:
            out.append(line)
    return "\n".join(out)


def parse(text: str) -> Parsed:
    groups: List[Group] = []
    sitemaps: List[str] = []
    other: List[Tuple[int, str]] = []
    cur: Optional[Group] = None
    last_agent = False
    for n, raw in enumerate((text or "").splitlines(), start=1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            if raw.strip().startswith("#") and cur is None:
                other.append((n, raw.rstrip()))
            continue
        if ":" not in line:
            other.append((n, raw.rstrip()))
            continue
        key, value = (p.strip() for p in line.split(":", 1))
        key = key.lower()
        if key == "user-agent":
            if cur is None or not last_agent:
                cur = Group(start_line=n)
                groups.append(cur)
            cur.agents.append(value)
            last_agent = True
            continue
        last_agent = False
        if key == "sitemap":
            sitemaps.append(value)
        elif cur is not None and key in ("allow", "disallow", "crawl-delay", "content-signal"):
            cur.rules.append((key, value))
        else:
            other.append((n, raw.rstrip()))
    return Parsed(groups=groups, sitemaps=sitemaps, other=other)


def _render_group(agents: Sequence[str], rules: Sequence[Tuple[str, str]]) -> str:
    names = {"allow": "Allow", "disallow": "Disallow", "crawl-delay": "Crawl-delay", "content-signal": "Content-Signal"}
    lines = [f"User-agent: {a}" for a in agents]
    lines += [f"{names.get(k, k.title())}: {v}" for k, v in rules]
    if not rules:
        lines.append("Disallow:")  # an empty group means "allow everything"; say so explicitly
    return "\n".join(lines)


def star_rules(base: str) -> List[Tuple[str, str]]:
    for g in parse(base).groups:
        if any(a.strip() == "*" for a in g.agents):
            return [(k, v) for k, v in g.rules if k in ("allow", "disallow") and v]
    return []


# ------------------------------------------------------------------------------ import an existing robots.txt
def empty_policy() -> Dict[str, Any]:
    return {"crawlers": {c["token"]: {"mode": "inherit"} for c in catalog.CRAWLERS}, "custom_agents": [],
            "global_disallow": [], "inherit_default_rules": True, "sitemaps": [], "base": "User-agent: *\nDisallow:\n"}


def import_existing(robots_txt: Optional[str]) -> Dict[str, Any]:
    """Turn a live robots.txt into a policy. Groups that name managed agents move into the policy (a group
    that also names other agents is split, which keeps the meaning); everything else stays verbatim in ``base``."""
    policy = empty_policy()
    if robots_txt is None:
        return policy
    text = "\n".join(l for l in robots_txt.splitlines() if not l.strip().startswith((BEGIN, END)))
    parsed = parse(text)
    inherited = set(star_rules(text))
    policy["sitemaps"] = [s for s in dict.fromkeys(parsed.sitemaps) if s]
    base_groups: List[str] = []
    for g in parsed.groups:
        managed = [a for a in g.agents if catalog.get(a)]
        rest = [a for a in g.agents if not catalog.get(a)]
        for a in managed:
            policy["crawlers"][catalog.get(a)["token"]] = _entry_from_rules([r for r in g.rules if r not in inherited])
        if rest:
            base_groups.append(_render_group(rest, g.rules))
    extra = [line for _, line in parsed.other if line.strip() and not line.strip().startswith(("# BEGIN", "# END"))]
    head = [line for line in extra if line.lstrip().startswith("#")]
    tail = [line for line in extra if not line.lstrip().startswith("#")]
    policy["base"] = "\n".join(head + ([""] if head else []) + ["\n\n".join(base_groups)] + tail).strip() + "\n"
    if not base_groups and not tail:
        policy["base"] = ("\n".join(head) + "\n" if head else "") + "User-agent: *\nDisallow:\n"
    return policy


def _entry_from_rules(rules: Sequence[Tuple[str, str]]) -> Dict[str, Any]:
    allow = [v for k, v in rules if k == "allow" and v]
    disallow = [v for k, v in rules if k == "disallow" and v]
    delay = next((v for k, v in rules if k == "crawl-delay"), None)
    entry: Dict[str, Any]
    if any(d in _FULL_BLOCK for d in disallow) and not allow:
        entry = {"mode": "block"}
    elif not disallow:
        entry = {"mode": "allow"}
    else:
        entry = {"mode": "restrict", "disallow": disallow, "allow": allow}
    if delay:
        entry["crawl_delay"] = delay
    return entry


# ------------------------------------------------------------------------------ normalise and check user input
def _clean_paths(values: Any, label: str) -> List[str]:
    out: List[str] = []
    for v in values or []:
        v = str(v).strip()
        if not v:
            continue
        if any(ch in v for ch in "\r\n\t ") or len(v) > 512:
            raise PolicyError(f"{label}: '{v[:60]}' must be one path without spaces or line breaks (max 512 characters).")
        if not v.startswith(("/", "*")):
            raise PolicyError(f"{label}: '{v}' must start with / or *.")
        if v not in out:
            out.append(v)
    if len(out) > MAX_PATHS:
        raise PolicyError(f"{label}: at most {MAX_PATHS} paths.")
    return out


def _clean_entry(raw: Dict[str, Any], label: str) -> Dict[str, Any]:
    mode = str((raw or {}).get("mode") or "inherit").lower()
    if mode not in MODES:
        raise PolicyError(f"{label}: mode must be one of {', '.join(MODES)}.")
    entry: Dict[str, Any] = {"mode": mode}
    if mode == "restrict":
        entry["disallow"] = _clean_paths(raw.get("disallow"), f"{label} disallow")
        entry["allow"] = _clean_paths(raw.get("allow"), f"{label} allow")
        if not entry["disallow"]:
            raise PolicyError(f"{label}: a restricted agent needs at least one disallowed path (or use Allow).")
    delay = raw.get("crawl_delay")
    if delay not in (None, ""):
        try:
            d = float(delay)
        except (TypeError, ValueError):
            raise PolicyError(f"{label}: crawl delay must be a number of seconds.")
        if not 0 < d <= 60:
            raise PolicyError(f"{label}: crawl delay must be between 0 and 60 seconds.")
        entry["crawl_delay"] = f"{d:g}"
    return entry


def normalise(policy: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(policy, dict):
        raise PolicyError("Policy must be an object.")
    out = empty_policy()
    for token, raw in (policy.get("crawlers") or {}).items():
        c = catalog.get(token)
        if not c:
            raise PolicyError(f"Unknown crawler '{token}'. Add it as a custom agent instead.")
        out["crawlers"][c["token"]] = _clean_entry(raw, c["token"])
    seen = set()
    for raw in policy.get("custom_agents") or []:
        token = str((raw or {}).get("token") or "").strip()
        if not catalog.is_valid_token(token):
            raise PolicyError(f"'{token}' is not a valid user-agent token (letters, digits, - _ . / only).")
        if catalog.get(token):
            raise PolicyError(f"{token} is already in the managed list; set its policy there.")
        if token.lower() in seen:
            raise PolicyError(f"{token} is listed twice.")
        seen.add(token.lower())
        out["custom_agents"].append({"token": token, **_clean_entry(raw, token)})
    if len(out["custom_agents"]) > 50:
        raise PolicyError("At most 50 custom agents.")
    out["global_disallow"] = _clean_paths(policy.get("global_disallow"), "Paths closed to all AI agents")
    out["inherit_default_rules"] = bool(policy.get("inherit_default_rules", True))
    maps = []
    for s in policy.get("sitemaps") or []:
        s = str(s).strip()
        if not s:
            continue
        p = urlparse(s)
        if p.scheme not in ("http", "https") or not p.netloc or any(ch in s for ch in "\r\n\t "):
            raise PolicyError(f"Sitemap '{s[:80]}' must be an absolute http(s) URL.")
        if s not in maps:
            maps.append(s)
    out["sitemaps"] = maps[:50]
    base = str(policy.get("base") if policy.get("base") is not None else out["base"])
    if BEGIN in base or END in base:
        raise PolicyError("The other rules must not contain the Dristik policy markers.")
    if len(base.encode()) > 400 * 1024:
        raise PolicyError("The other rules are too large.")
    clash = [a for g in parse(base).groups for a in g.agents if catalog.get(a)]
    if clash:
        raise PolicyError(f"Move {', '.join(sorted(set(clash)))} out of the other rules and set the policy in the crawler list, "
                          "otherwise the file would have two groups for the same crawler.")
    custom_tokens = {c["token"].lower() for c in out["custom_agents"]}
    dup = [a for g in parse(base).groups for a in g.agents if a.lower() in custom_tokens]
    if dup:
        raise PolicyError(f"{', '.join(sorted(set(dup)))} appears both in the other rules and as a custom agent.")
    out["base"] = base.replace("\r\n", "\n")
    return out


# ------------------------------------------------------------------------------ render
def _rules_for(entry: Dict[str, Any], inherited: List[Tuple[str, str]], global_disallow: List[str]) -> Optional[List[Tuple[str, str]]]:
    mode = entry.get("mode", "inherit")
    if mode == "inherit":
        return None
    if mode == "block":
        rules: List[Tuple[str, str]] = [("disallow", "/")]
    else:
        rules = [r for r in inherited if not (r[0] == "disallow" and r[1] in _FULL_BLOCK)]
        rules += [("disallow", p) for p in global_disallow]
        if mode == "restrict":
            rules += [("disallow", p) for p in entry.get("disallow") or []]
            rules += [("allow", p) for p in entry.get("allow") or []]
        seen, deduped = set(), []
        for r in rules:
            if r not in seen:
                seen.add(r)
                deduped.append(r)
        rules = deduped or [("allow", "/")]
    if entry.get("crawl_delay"):
        rules.append(("crawl-delay", str(entry["crawl_delay"])))
    return rules


def managed_groups(policy: Dict[str, Any]) -> List[Tuple[List[str], List[Tuple[str, str]]]]:
    inherited = star_rules(policy.get("base") or "") if policy.get("inherit_default_rules", True) else []
    gd = policy.get("global_disallow") or []
    entries = [(c["token"], policy["crawlers"].get(c["token"]) or {"mode": "inherit"}) for c in catalog.CRAWLERS]
    entries += [(c["token"], c) for c in policy.get("custom_agents") or []]
    groups: List[Tuple[List[str], List[Tuple[str, str]]]] = []
    for token, entry in entries:
        rules = _rules_for(entry, inherited, gd)
        if rules is None:
            continue
        same = next((g for g in groups if g[1] == rules), None)
        if same:
            same[0].append(token)
        else:
            groups.append(([token], rules))
    return groups


def render(policy: Dict[str, Any], label: str = "") -> str:
    base = (policy.get("base") or "").strip()
    parts = [base] if base else []
    groups = managed_groups(policy)
    if groups:
        block = [f"{BEGIN}{(' ' + label) if label else ''}. Managed in Dristik: edit there, not here."]
        body = "\n\n".join(_render_group(agents, rules) for agents, rules in groups)
        parts.append("\n".join(block) + "\n" + body + "\n" + END)
    if policy.get("sitemaps"):
        parts.append("\n".join(f"Sitemap: {s}" for s in policy["sitemaps"]))
    return "\n\n".join(p.strip() for p in parts if p.strip()) + "\n"


# ------------------------------------------------------------------------------ syntax validation (any robots.txt)
def validate_syntax(text: str) -> Dict[str, Any]:
    issues: List[Dict[str, Any]] = []

    def add(sev: str, line: Optional[int], msg: str) -> None:
        issues.append({"severity": sev, "line": line, "message": msg})

    raw = text or ""
    size = len(raw.encode("utf-8"))
    if size > MAX_ROBOTS_BYTES:
        add("error", None, f"File is {size // 1024} KiB; Google ignores everything after 500 KiB.")
    if raw.startswith("﻿"):
        add("warning", 1, "File starts with a byte-order mark; some parsers misread the first line.")
    if re.match(r"\s*<(?:!doctype|html)", raw, re.I):
        add("error", 1, "This is HTML, not a robots.txt file (often a soft 404).")
        return {"valid": False, "issues": issues, "groups": 0, "bytes": size}
    seen_agent = False
    in_rules = False
    agents_seen: Dict[str, int] = {}
    for n, line_raw in enumerate(raw.splitlines(), start=1):
        line = line_raw.split("#", 1)[0].strip()
        if not line:
            continue
        if ":" not in line:
            add("error", n, f"'{line[:60]}' is not a 'Field: value' line.")
            continue
        key, value = (p.strip() for p in line.split(":", 1))
        k = key.lower()
        if k not in KNOWN_FIELDS:
            hint = " (did you mean Disallow?)" if k in ("dissallow", "disalow", "disallowed") else ""
            add("warning", n, f"Unknown directive '{key}'{hint}; crawlers ignore it.")
            continue
        if k == "user-agent":
            if not value:
                add("error", n, "User-agent has no value.")
            low = value.lower()
            if low in agents_seen:
                add("warning", n, f"'{value}' has more than one group (first at line {agents_seen[low]}). "
                                  "RFC 9309 parsers merge them; older parsers use only one.")
            else:
                agents_seen[low] = n
            seen_agent, in_rules = True, False
        elif k in ("allow", "disallow"):
            if not seen_agent:
                add("error", n, f"{key} appears before any User-agent line; crawlers ignore it.")
            in_rules = True
            if value and not value.startswith(("/", "*")):
                add("error", n, f"Path '{value}' must start with / or *.")
            if " " in value:
                add("error", n, f"Path '{value}' contains a space.")
        elif k == "sitemap":
            p = urlparse(value)
            if p.scheme not in ("http", "https") or not p.netloc:
                add("error", n, f"Sitemap '{value}' must be an absolute URL.")
        elif k == "crawl-delay":
            in_rules = True
            try:
                float(value)
                add("info", n, "Crawl-delay is ignored by Google and some AI crawlers.")
            except ValueError:
                add("error", n, f"Crawl-delay '{value}' is not a number.")
        elif k in ("host", "clean-param", "request-rate", "visit-time"):
            add("info", n, f"'{key}' is a non-standard directive that most crawlers ignore.")
    if re.search(r"(?im)^\s*noindex\s*:", raw):
        add("warning", None, "Noindex in robots.txt is not supported; use a meta robots tag or X-Robots-Tag header.")
    return {"valid": not any(i["severity"] == "error" for i in issues), "issues": issues,
            "groups": len(parse(raw).groups), "bytes": size}


# ------------------------------------------------------------------------------ evaluation and conflicts
def _path(url_or_path: str) -> str:
    if "://" in (url_or_path or ""):
        p = urlparse(url_or_path)
        return (p.path or "/") + (f"?{p.query}" if p.query else "")
    return url_or_path or "/"


def _names_agent(text_groups: List[Group], token: str) -> bool:
    t = token.lower()
    return any(a.strip().lower() == t for g in text_groups for a in g.agents)


def matrix(robots_txt: str, sample_urls: Iterable[str] = (), extra_tokens: Iterable[str] = ()) -> List[Dict[str, Any]]:
    """Effective permission per crawler: root, sampled pages, and where the deciding rule came from."""
    groups = parse(robots_txt).groups
    samples = [p for p in dict.fromkeys(_path(u) for u in sample_urls) if p][:200]
    rows = []
    entries = [(c["token"], c) for c in catalog.CRAWLERS] + [(t, None) for t in extra_tokens]
    for token, c in entries:
        root = evaluate_robots(robots_txt, "/", user_agent=token)
        blocked = [p for p in samples if not evaluate_robots(robots_txt, p, user_agent=token).allowed]
        if not root.allowed and (not samples or len(blocked) == len(samples)):
            access = "blocked"
        elif blocked or not root.allowed:
            access = "partial"
        else:
            access = "allowed"
        rows.append({
            "token": token, "operator": (c or {}).get("operator", "Custom"), "purpose": (c or {}).get("purpose", "custom"),
            "purpose_label": catalog.PURPOSE_LABELS.get((c or {}).get("purpose", ""), "Custom agent"),
            "access": access, "root_allowed": root.allowed, "matched_rule": root.matched_rule,
            "source": ("own group" if _names_agent(groups, token) else "inherits User-agent: *" if root.matched_group == "*"
                       else "no rule (allowed by default)" if root.matched_group is None else f"group '{root.matched_group}'"),
            "blocked_samples": blocked[:20], "blocked_count": len(blocked), "sampled": len(samples),
            "note": (c or {}).get("note"),
        })
    return rows


def conflicts(policy: Optional[Dict[str, Any]], robots_txt: str, *, llms_urls: Sequence[str] = (),
              sitemap_urls: Sequence[str] = ()) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []

    def add(code: str, severity: str, message: str, **kw: Any) -> None:
        out.append({"code": code, "severity": severity, "message": message, **kw})

    rows = {r["token"]: r for r in matrix(robots_txt, list(llms_urls)[:100])}
    # 1. Classic search engines blocked: removes the site from search, and from the AI answers built on it.
    for token in ("Googlebot", "Bingbot"):
        if rows[token]["access"] == "blocked":
            add("search_engine_blocked", "error", f"{token} is blocked for the whole site. This removes the site from "
                f"{'Google Search and AI Overviews' if token == 'Googlebot' else 'Bing and Copilot'}.", bots=[token])
    # 2. Per operator: search blocked while training allowed is almost always unintended.
    for operator, members in catalog.by_operator().items():
        search = [m["token"] for m in members if m["purpose"] == catalog.SEARCH and rows[m["token"]]["access"] == "blocked"]
        training = [m["token"] for m in members if m["purpose"] == catalog.TRAINING and rows[m["token"]]["access"] == "allowed"]
        if search and training:
            add("search_blocked_training_allowed", "warning",
                f"{operator}: {', '.join(search)} (search) is blocked but {', '.join(training)} (training) is allowed. "
                "Your content can be used for training, yet the site cannot be cited in answers.", bots=search + training)
    # 3. AI search agents blocked (citations lost) – stated, not judged.
    lost = [t for t, r in rows.items() if r["access"] == "blocked" and (catalog.get(t) or {}).get("purpose") == catalog.SEARCH]
    if lost:
        add("ai_search_blocked", "warning", f"{', '.join(lost)} cannot crawl the site, so it cannot be cited by those AI search products.",
            bots=lost)
    # 4. Google-Extended expectations.
    if rows["Google-Extended"]["access"] == "blocked":
        add("google_extended_scope", "info", "Blocking Google-Extended stops Gemini training and grounding use only. "
            "It does not remove pages from Google Search or AI Overviews.", bots=["Google-Extended"])
    # 5. User-initiated fetchers: robots may not be enforced.
    uf = [t for t, r in rows.items() if r["access"] != "allowed" and (catalog.get(t) or {}).get("purpose") == catalog.USER_FETCH]
    if uf:
        add("user_fetch_not_enforced", "info", f"{', '.join(uf)} act on a person's request; the operators say robots.txt may "
            "not be applied to them. Use a WAF rule if this block must be enforced.", bots=uf)
    groups = parse(robots_txt).groups
    star = star_rules(robots_txt)
    star_block = any(k == "disallow" and v in _FULL_BLOCK for k, v in star)
    # 6. Explicit groups drop the `*` rules.
    if policy is not None and not policy.get("inherit_default_rules", True):
        star_closed = [v for k, v in star_rules(policy.get("base") or "") if k == "disallow" and v not in _FULL_BLOCK]
        opened = [t for t, e in policy["crawlers"].items() if e.get("mode") in ("allow", "restrict")]
        if star_closed and opened:
            add("star_rules_dropped", "warning", f"{len(opened)} agent(s) have their own group, so they ignore the "
                f"{len(star_closed)} path(s) closed for all crawlers ({', '.join(star_closed[:4])}). "
                "Turn on 'Keep rules for all crawlers' to repeat them.", bots=opened, paths=star_closed[:20])
    # 7. Everything closed for `*` and an AI agent left on inherit.
    if star_block:
        inherit = [r["token"] for r in rows.values() if r["source"] == "inherits User-agent: *" and r["access"] == "blocked"
                   and (catalog.get(r["token"]) or {}).get("purpose") in catalog.RETRIEVAL_PURPOSES]
        if inherit:
            add("blocked_by_default_group", "warning", f"'User-agent: *' disallows the whole site, so {', '.join(inherit[:6])}"
                f"{'…' if len(inherit) > 6 else ''} are blocked without a rule of their own.", bots=inherit)
    # 8. The same crawler in several groups.
    counts: Dict[str, int] = {}
    for g in groups:
        for a in {x.strip().lower() for x in g.agents}:
            counts[a] = counts.get(a, 0) + 1
    dups = [a for a, n in counts.items() if n > 1]
    if dups:
        add("duplicate_groups", "warning", f"{', '.join(dups)} appear in more than one group. RFC 9309 parsers merge the "
            "groups; older parsers use only the first.", bots=dups)
    # 9. Same path both allowed and disallowed for one agent.
    for g in groups:
        allow = {v for k, v in g.rules if k == "allow"}
        both = sorted(v for k, v in g.rules if k == "disallow" and v in allow)
        if both:
            add("allow_disallow_same_path", "warning", f"{', '.join(g.agents)}: {', '.join(both[:4])} is both allowed and "
                "disallowed. Allow wins on an exact tie, which may not be what was meant.", bots=g.agents, paths=both[:20])
    # 10. llms.txt lists pages that AI search agents cannot fetch.
    if llms_urls:
        retrieval = [t for t, r in rows.items() if (catalog.get(t) or {}).get("purpose") == catalog.SEARCH]
        hits = {}
        for t in retrieval:
            bl = rows[t]["blocked_samples"]
            if bl and rows[t]["access"] != "blocked":
                hits[t] = bl
        if hits:
            paths = sorted({p for v in hits.values() for p in v})
            add("llms_links_blocked", "warning", f"llms.txt links to {len(paths)} page(s) that {', '.join(hits)} may not crawl.",
                bots=list(hits), paths=paths[:20])
    # 11. Sitemap URLs disallowed for search crawlers.
    if sitemap_urls:
        blocked = [u for u in list(sitemap_urls)[:500] if not evaluate_robots(robots_txt, _path(u), user_agent="Googlebot").allowed]
        if blocked:
            add("sitemap_urls_blocked", "warning", f"{len(blocked)} URL(s) listed in the sitemap are disallowed for Googlebot.",
                paths=[_path(u) for u in blocked[:20]])
    order = {"error": 0, "warning": 1, "info": 2}
    return sorted(out, key=lambda c: order[c["severity"]])


def diff(a: str, b: str, a_label: str = "a", b_label: str = "b") -> Dict[str, Any]:
    lines = list(difflib.unified_diff((a or "").splitlines(), (b or "").splitlines(), a_label, b_label, lineterm=""))
    return {"diff": "\n".join(lines), "added": sum(1 for x in lines if x.startswith("+") and not x.startswith("+++")),
            "removed": sum(1 for x in lines if x.startswith("-") and not x.startswith("---"))}
