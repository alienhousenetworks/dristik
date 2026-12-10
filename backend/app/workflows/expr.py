"""Deterministic values for workflows: path lookups, ``{{ … }}`` templates, condition rules and a JSON-schema subset.

Nothing here evaluates code. A path is dot-separated keys and list indexes into the run context:
``trigger.<key>``, ``nodes.<node_id>.<key>…``, ``project.name``. A template only substitutes paths.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Tuple

_TPL = re.compile(r"\{\{\s*([a-zA-Z0-9_.\-\[\]]+)\s*\}\}")
_MISSING = object()


def lookup(ctx: Dict[str, Any], path: str) -> Any:
    cur: Any = ctx
    for part in re.split(r"\.|\[(\d+)\]", (path or "").strip()):
        if part is None or part == "":
            continue
        if isinstance(cur, dict):
            if part not in cur:
                return _MISSING
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit():
            i = int(part)
            if i >= len(cur):
                return _MISSING
            cur = cur[i]
        elif part == "length" and isinstance(cur, (list, str, dict)):
            cur = len(cur)
        else:
            return _MISSING
    return cur


def get(ctx: Dict[str, Any], path: str, default: Any = None) -> Any:
    v = lookup(ctx, path)
    return default if v is _MISSING else v


def paths_in(text: Any) -> List[str]:
    return _TPL.findall(text) if isinstance(text, str) else []


def render(text: Any, ctx: Dict[str, Any]) -> str:
    """Replace ``{{path}}`` with its value (JSON for structures, empty for missing)."""
    if not isinstance(text, str):
        return "" if text is None else str(text)

    def sub(m: re.Match) -> str:
        v = lookup(ctx, m.group(1))
        if v is _MISSING or v is None:
            return ""
        if isinstance(v, (dict, list)):
            return json.dumps(v, default=str)[:4000]
        return str(v)

    return _TPL.sub(sub, text)


def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool):
        return float(v)
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _empty(v: Any) -> bool:
    return v is _MISSING or v is None or v == "" or (isinstance(v, (list, dict)) and not v)


def rule(ctx: Dict[str, Any], r: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
    """One rule ``{path, op, value}``; returns (result, explanation)."""
    left = lookup(ctx, r.get("path") or "")
    op = r.get("op") or "eq"
    right = r.get("value")
    if isinstance(right, str):
        right = render(right, ctx)
    shown = None if left is _MISSING else left
    ok: bool
    if op == "exists":
        ok = left is not _MISSING and left is not None
    elif op == "empty":
        ok = _empty(left)
    elif op == "not_empty":
        ok = not _empty(left)
    elif op in ("gt", "gte", "lt", "lte"):
        a, b = _num(shown), _num(right)
        ok = a is not None and b is not None and {"gt": a > b, "gte": a >= b, "lt": a < b, "lte": a <= b}[op]
    elif op in ("contains", "not_contains"):
        if isinstance(shown, (list, tuple)):
            hit = any(str(x).lower() == str(right).lower() for x in shown)
        else:
            hit = str(right).lower() in str(shown or "").lower()
        ok = hit if op == "contains" else not hit
    elif op in ("eq", "ne"):
        a, b = _num(shown), _num(right)
        same = (a == b) if a is not None and b is not None else str(shown).lower() == str(right).lower()
        ok = same if op == "eq" else not same
    else:
        raise ValueError(f"Unknown operator {op}.")
    return ok, {"path": r.get("path"), "op": op, "value": right, "actual": shown if not isinstance(shown, (dict, list)) else f"<{type(shown).__name__} of {len(shown)}>", "result": ok}


def condition(ctx: Dict[str, Any], rules: List[Dict[str, Any]], match: str = "all") -> Tuple[bool, List[Dict[str, Any]]]:
    results = [rule(ctx, r) for r in rules or []]
    vals = [x[0] for x in results]
    ok = (all(vals) if match == "all" else any(vals)) if vals else False
    return ok, [x[1] for x in results]


# ------------------------------------------------------------------------------ JSON schema (subset)
_TYPES = {"string": str, "number": (int, float), "integer": int, "boolean": bool, "array": list, "object": dict, "null": type(None)}


def check_schema(schema: Any) -> List[str]:
    """Problems with a schema itself (only the supported subset is allowed)."""
    errs: List[str] = []

    def walk(s: Any, at: str) -> None:
        if not isinstance(s, dict):
            errs.append(f"{at or 'schema'} must be an object.")
            return
        t = s.get("type")
        if t not in _TYPES:
            errs.append(f"{at or 'schema'}: type must be one of {', '.join(_TYPES)}.")
        for k, sub in (s.get("properties") or {}).items():
            walk(sub, f"{at}.{k}" if at else k)
        if t == "array" and s.get("items") is not None:
            walk(s["items"], f"{at}[]")
        if not isinstance(s.get("required", []), list):
            errs.append(f"{at or 'schema'}: required must be a list.")

    walk(schema, "")
    return errs


def validate(value: Any, schema: Dict[str, Any], at: str = "") -> List[str]:
    """Where ``value`` does not match ``schema``; empty when it does."""
    errs: List[str] = []
    t = schema.get("type")
    py = _TYPES.get(t)
    name = at or "value"
    if py is not None:
        ok = isinstance(value, py) and not (t in ("number", "integer") and isinstance(value, bool))
        if not ok:
            return [f"{name} should be {t}."]
    if t == "object":
        for k in schema.get("required") or []:
            if k not in value:
                errs.append(f"{name}.{k} is required." if at else f"{k} is required.")
        for k, sub in (schema.get("properties") or {}).items():
            if k in value:
                errs += validate(value[k], sub, f"{at}.{k}" if at else k)
    if t == "array" and schema.get("items"):
        for i, v in enumerate(value[:200]):
            errs += validate(v, schema["items"], f"{name}[{i}]")
    if "enum" in schema and value not in schema["enum"]:
        errs.append(f"{name} must be one of {schema['enum']}.")
    return errs[:20]


def parse_json(text: str) -> Any:
    """JSON from a model answer: the whole text, or the first fenced/braced block."""
    t = (text or "").strip()
    for cand in (t, *(m.group(1) for m in re.finditer(r"```(?:json)?\s*(.*?)```", t, re.S))):
        try:
            return json.loads(cand)
        except ValueError:
            pass
    m = re.search(r"(\{.*\}|\[.*\])", t, re.S)
    if m:
        try:
            return json.loads(m.group(1))
        except ValueError:
            pass
    raise ValueError("The answer is not valid JSON.")
