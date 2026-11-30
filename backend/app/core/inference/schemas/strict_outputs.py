"""
Strict JSON Schemas for provider-enforced structured output (LLM_STRICT_SCHEMA).

Strict mode (OpenAI / OpenRouter json_schema strict, Anthropic output_config.format) needs every
object closed (additionalProperties: false) with every property required. Free-form objects
cannot be expressed, so the two free-form parts of a specialist reply travel as JSON strings:

  tool_calls[].args_json   -> tool_calls[].args (dict)
  observations_json        -> observations (dict)

normalize_strict_output() converts them back so callers see the same shape as before.
"""
from __future__ import annotations

import copy
import json
from typing import Any, Dict

_CATEGORY = ["TECHNICAL_SEO", "ON_PAGE_SEO", "CONTENT", "GEO", "AI_SEARCH", "SCHEMA",
             "UX_CONVERSION", "TRUST_AUTHORITY", "COMPETITIVE"]


def _claim_schema() -> Dict[str, Any]:
    props: Dict[str, Any] = {
        "statement": {"type": "string"},
        "category": {"type": "string", "enum": _CATEGORY},
        "severity": {"type": "string", "enum": ["CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"]},
        "confidence": {"type": "number"},
        "evidence_refs": {"type": "array", "items": {"type": "string"}},
        "evidence_status": {"type": "string", "enum": ["supported", "not_in_evidence"]},
        "source_integrity_label": {"type": "string", "enum": [
            "CORROBORATED", "CONTESTED", "SINGLE_SOURCE_UNVERIFIED", "NOT_APPLICABLE"]},
        "confidence_band": {"type": "string", "enum": ["HIGH", "MEDIUM", "LOW"]},
        "confidence_rubric": {"type": "string", "enum": ["CERTAIN", "LIKELY", "GUESSING"]},
        "confidence_basis": {"type": "string"},
        "materiality": {"type": "string", "enum": ["CRITICAL", "MAJOR", "MINOR"]},
        "source_agreement": {"type": "integer"},
        "why_it_matters": {"type": "string"},
        "validation_criteria": {"type": "string"},
        "recommendation": {"type": "string"},
        "impact": {"type": "integer"},
        "effort": {"type": "integer"},
    }
    return {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}


SPECIALIST_STRICT_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    # Short control fields first, claims last: models write fields in schema order, so if a long
    # reply hits the output limit only the tail of the claims list is lost, never tool_calls.
    "required": ["status", "unavailable_reason", "mode", "tool_calls", "observations_json", "claims"],
    "properties": {
        "status": {"type": "string", "enum": ["completed", "unavailable"]},
        "unavailable_reason": {"type": ["string", "null"]},
        "mode": {"type": "string", "enum": ["OBSERVED", "SIMULATION_ONLY", "DETERMINISTIC"]},
        "tool_calls": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["tool", "args_json"],
                "properties": {
                    "tool": {"type": "string"},
                    "args_json": {"type": "string", "description": "Tool arguments as a JSON object string, e.g. {\"url\": \"...\"}"},
                },
            },
        },
        "observations_json": {"type": "string", "description": "Observations as a JSON object string; use {} when none."},
        "claims": {"type": "array", "items": _claim_schema()},
    },
}

STRICT_OUTPUT_NOTE = (
    "Output format is enforced by schema. Put tool arguments in tool_calls[].args_json and any "
    "observations in observations_json, each as a JSON object string (use \"{}\" when empty). "
    "Return tool_calls as [] when you are not requesting tools."
)


def strict_schema_copy(schema: Dict[str, Any]) -> Dict[str, Any]:
    return copy.deepcopy(schema)


def _load_obj(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            val = json.loads(raw)
            return val if isinstance(val, dict) else {}
        except (ValueError, TypeError):
            return {}
    return {}


def normalize_strict_output(parsed: Any) -> Any:
    """Turn the string-encoded free-form fields back into objects. Safe on non-strict replies."""
    if not isinstance(parsed, dict):
        return parsed
    if "observations_json" in parsed:
        obs = _load_obj(parsed.pop("observations_json"))
        if obs or "observations" not in parsed:
            parsed["observations"] = obs
    calls = parsed.get("tool_calls")
    if isinstance(calls, list):
        for tc in calls:
            if isinstance(tc, dict) and "args_json" in tc:
                tc["args"] = _load_obj(tc.pop("args_json"))
    return parsed
