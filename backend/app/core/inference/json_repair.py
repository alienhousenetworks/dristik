"""
Dristik AI JSON Auto-Repair Utility
Sanitizes markdown fences, trailing commas, truncated objects, and unescaped quotes from SLM outputs.
"""
import json
import re
from typing import Any, Optional, Dict


def repair_and_parse_json(raw_text: str) -> Optional[Dict[str, Any]]:
    if not raw_text or not raw_text.strip():
        return None

    text = raw_text.strip()

    # Strip thinking blocks <think>...</think>
    text = re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.IGNORECASE).strip()

    # Strip markdown code blocks ```json ... ```
    if "```" in text:
        match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
        if match:
            text = match.group(1).strip()

    parsed = _try_object(text)
    if parsed is not None:
        return parsed

    # Multiple sequential JSON objects (e.g. stray {"tool_calls": ...} followed by final answer).
    objects = _extract_json_objects(text)
    if objects:
        selected = _select_best_object(objects)
        # If only a tool_calls wrapper parsed cleanly but more braces follow, try repairing the tail.
        if len(objects) == 1 and _is_tool_calls_only(objects[0][0]):
            tail = text[objects[0][1]:].strip()
            tail_brace = tail.find("{")
            if tail_brace != -1:
                repaired_tail = _repair_single_object(tail[tail_brace:])
                if repaired_tail is not None and not _is_tool_calls_only(repaired_tail):
                    return repaired_tail
        return selected

    return _repair_single_object(text)


def _repair_single_object(text: str) -> Optional[Dict[str, Any]]:
    first_brace = text.find("{")
    last_brace = text.rfind("}")
    if first_brace != -1 and last_brace != -1 and last_brace > first_brace:
        candidate = text[first_brace:last_brace + 1]
        parsed = _try_object(candidate)
        if parsed is not None:
            return parsed
        fixed = re.sub(r",\s*([\]}])", r"\1", candidate)
        parsed = _try_object(fixed)
        if parsed is not None:
            return parsed

    # Truncated generation: start at first { and close open braces/strings.
    if first_brace != -1:
        truncated = _close_truncated_json(text[first_brace:])
        if truncated:
            parsed = _try_object(truncated)
            if parsed is not None:
                return parsed

    return None


def _extract_json_objects(text: str) -> list[tuple[Dict[str, Any], int]]:
    decoder = json.JSONDecoder()
    found: list[tuple[Dict[str, Any], int]] = []
    idx = 0
    while idx < len(text):
        pos = text.find("{", idx)
        if pos == -1:
            break
        try:
            obj, end = decoder.raw_decode(text, pos)
        except Exception:
            idx = pos + 1
            continue
        if isinstance(obj, dict):
            found.append((obj, end))
            idx = end
        else:
            idx = pos + 1
    return found


def _is_tool_calls_only(obj: Dict[str, Any]) -> bool:
    return bool(obj) and set(obj.keys()) == {"tool_calls"}


def _select_best_object(objects: list[tuple[Dict[str, Any], int]]) -> Dict[str, Any]:
    dicts = [obj for obj, _ in objects]
    if len(dicts) == 1:
        return dicts[0]
    non_tool = [d for d in dicts if not _is_tool_calls_only(d)]
    candidates = non_tool or dicts
    for d in reversed(candidates):
        if "status" in d or "claims" in d:
            return d
    return candidates[-1]


def _try_object(text: str) -> Optional[Dict[str, Any]]:
    try:
        obj = json.loads(text)
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def _close_truncated_json(candidate: str) -> Optional[str]:
    """Best-effort close of a JSON object cut off at max_tokens."""
    in_str = False
    escape = False
    stack: list[str] = []
    out: list[str] = []
    for ch in candidate:
        out.append(ch)
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
            continue
        if ch in "{[":
            stack.append("}" if ch == "{" else "]")
        elif ch in "}]":
            if stack and stack[-1] == ch:
                stack.pop()
            else:
                return None
    if in_str:
        if escape:
            out.append(" ")
        out.append('"')
    closed = "".join(out).rstrip()
    closed = re.sub(r",\s*$", "", closed)
    if not stack:
        return closed
    closed += "".join(reversed(stack))
    return closed
