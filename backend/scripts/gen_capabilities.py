"""Generate the frontend capability manifest for backend features that have no dedicated screen.

Usage (from backend/):
    venv/bin/python scripts/gen_capabilities.py \
        ../docs/audit/endpoint_classification_2026-12-12.csv \
        ../frontend/src/features/explore/capabilities.json

Input: the endpoint classification (REAL_NO_SCREEN / REAL_ADMIN rows are included). The OpenAPI
schema is read from the app itself, so the manifest always matches the code it is generated from.
Re-run it after adding or changing an endpoint that has no dedicated screen.
"""
from __future__ import annotations

import csv
import json
import logging
import os
import re
import sys
from typing import Any, Dict, List, Optional

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
logging.disable(logging.CRITICAL)

# Product areas, in display order. `scope`: project (under /p/:id/explore) or workspace (/explore).
AREAS: List[Dict[str, Any]] = [
    {"id": "audit", "label": "Audit deep-dives & exports", "scope": "project",
     "description": "Everything else an audit can tell you: digital twin, intent and knowledge graphs, score explanations and diffs, adjudication, checkpoints, AI-search simulation, patch packs and executive report formats.",
     "tags": ["Analyses", "Executive Reports", "Progressive Reports", "Module Reports", "Visual Intelligence & Events",
              "Visitor Behaviour & Heatmaps", "Deep Crawls", "Enterprise Audit Contract"]},
    {"id": "seo", "label": "SEO engine", "scope": "project",
     "description": "The SEO audit engine directly: audit runs, agents, tasks and verification, link graph, connectors, keyword and SERP tracking, and first-party performance data.",
     "tags": ["SEO Unified API", "SEO Orchestrator", "SEO Connectors", "Keyword Intelligence & SERP Tracking",
              "SEO & AI Search Tools", "Real Performance Data"]},
    {"id": "geo", "label": "GEO & AI visibility engine", "scope": "project",
     "description": "AI-answer visibility in depth: GEO audits, platforms, prompts, experiments and remediation; citation gaps, share of model, controlled retrieval, displacement and attribution checks; sources, perception and geography.",
     "tags": ["GEO Enterprise Intelligence", "GEO/AEO Pipeline", "GEO KPI Analytics", "Live AI Citations", "AI Visibility",
              "AI Visibility: Sources", "AI Visibility: Perception", "AI Visibility: Geography",
              "Conversation Explorer & Query Fanout"]},
    {"id": "cro", "label": "CRO engine", "scope": "project",
     "description": "Conversion work end to end: CRO audits, goals, business profiles, browser tests with authorisation, experiments and their results, remediation tasks, monitoring and reports.",
     "tags": ["CRO Enterprise Intelligence", "CRO Experimentation"]},
    {"id": "content", "label": "Content production", "scope": "project",
     "description": "The rest of the content studio: research, briefs, versions, reviews, gates, publishing and performance.",
     "tags": ["GEO Content Studio", "Content & AEO Production Studio"]},
    {"id": "surfaces", "label": "AI surfaces (advanced)", "scope": "project",
     "description": "Advanced controls for the brand vault, AI shopping, agent pages, AI readiness, llms.txt / AI robots files and AI crawler telemetry.",
     "tags": ["Brand Knowledge Vault", "AI Shopping", "Agent Pages", "AI Readiness", "AI Files", "AI Crawler Telemetry"]},
    {"id": "workflows", "label": "Workflows (advanced)", "scope": "project",
     "description": "Workflow definitions, versions, runs, approvals, artifacts, events and costs.",
     "tags": ["Workflows"]},
    {"id": "fix", "label": "Fix & ship", "scope": "project",
     "description": "Universal patches, developer sync and off-page authority campaigns.",
     "tags": ["Remediation & Universal Patches", "Developer Sync Engine", "Off-Page Authority & AI Citation Campaigns"]},
    {"id": "intelligence", "label": "Intelligence & outcomes", "scope": "project",
     "description": "Continuous monitoring, competitive and commercial intelligence, measured outcomes, the monthly pulse and enterprise analytics.",
     "tags": ["Continuous Website Intelligence", "Strategic Commercial Intelligence", "Outcome Tracking",
              "Radar & Monthly Pulse", "Enterprise Intelligence"]},
    {"id": "project", "label": "Project data", "scope": "project",
     "description": "Project-level data operations: warehouse, site keys, layout, archive and restore.",
     "tags": ["Projects"]},
    {"id": "connections", "label": "Connections & data sources", "scope": "workspace",
     "description": "External authority sources, platform connectors, AI connection onboarding, enterprise integrations, workspaces and the agency desk.",
     "tags": ["External Authority", "Platform Connectors", "AI Connection Onboarding", "enterprise-integrations",
              "Enterprise Workspaces", "Managed Agency Fulfillment Desk", "platform"]},
    {"id": "admin", "label": "Administration", "scope": "workspace", "staff_only": True,
     "description": "Organisations, users, plans, maintenance, API keys, payments configuration and commercial models. Staff only.",
     "tags": ["System", "Commercial product", "Payments & Pricing", "Organizations", "Enterprise API Keys", "Auth", "Contact"]},
]
TAG_TO_AREA = {t: a["id"] for a in AREAS for t in a["tags"]}

DANGER = re.compile(
    r"/(revoke|disconnect|delete|purge|deploy|publish|rollback|cancel|stop|archive|deactivate|rotate|send|"
    r"disavow|reject|unpublish|remove|reset|kill|terminate|wipe|maintenance)(/|$|-)",
    re.I,
)
KEEP_KEYS = {"type", "enum", "items", "properties", "required", "default", "description", "title", "format",
             "minimum", "maximum", "minLength", "maxLength", "additionalProperties", "nullable", "examples"}


def resolve(schema: Any, components: Dict[str, Any], depth: int = 0, seen: Optional[set] = None) -> Any:
    """Inline $refs (bounded) and simplify anyOf[X, null] to a nullable X."""
    seen = seen or set()
    if not isinstance(schema, dict):
        return schema
    if "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        if name in seen or depth > 6:
            return {"type": "object", "description": f"{name} (nested)"}
        target = components.get(name, {})
        return resolve(target, components, depth + 1, seen | {name})
    for key in ("anyOf", "oneOf"):
        if key in schema:
            options = [o for o in schema[key] if o.get("type") != "null"]
            nullable = len(options) < len(schema[key])
            base = resolve(options[0], components, depth + 1, seen) if len(options) == 1 else {
                "type": "object" if all("properties" in o or "$ref" in o for o in options) else "string",
                "description": schema.get("description") or "One of several shapes",
            }
            merged = {**{k: v for k, v in schema.items() if k not in (key,)}, **base}
            if nullable:
                merged["nullable"] = True
            return {k: v for k, v in merged.items() if k in KEEP_KEYS}
    if "allOf" in schema and len(schema["allOf"]) == 1:
        return resolve({**schema["allOf"][0], **{k: v for k, v in schema.items() if k != "allOf"}}, components, depth + 1, seen)
    out: Dict[str, Any] = {}
    for k, v in schema.items():
        if k not in KEEP_KEYS:
            continue
        if k == "properties":
            out[k] = {pk: resolve(pv, components, depth + 1, seen) for pk, pv in v.items()}
        elif k == "items":
            out[k] = resolve(v, components, depth + 1, seen)
        elif k == "additionalProperties" and isinstance(v, dict):
            out[k] = resolve(v, components, depth + 1, seen)
        else:
            out[k] = v
    return out


def list_source(path: str, param: str, get_paths: set) -> Optional[str]:
    """The GET collection that lists values for a path parameter (`/x/{id}/y` -> `/x`), if any.

    The collection's own placeholders must come before the parameter, so the UI can resolve it.
    """
    marker = "/{" + param + "}"
    i = path.find(marker)
    if i <= 0:
        return None
    prefix = path[:i]
    for candidate in (prefix, prefix + "/list"):
        if candidate in get_paths:
            return candidate[len("/api/v1"):] if candidate.startswith("/api/v1") else candidate
    return None


def screen_called() -> set:
    """(method-agnostic) API paths that a designed screen calls, so Explore does not list them twice.

    Uses the same scanner as scripts/api_frontend_parity.py, exact path matches only, and ignores
    the Explore feature itself and its scoped tool panels.
    """
    import importlib.util

    root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    spec = importlib.util.spec_from_file_location("parity", os.path.join(root, "scripts", "api_frontend_parity.py"))
    parity = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(parity)
    calls = parity.frontend_paths()
    out = {}
    for p, files in calls.items():
        real = [f.split(" (")[0] for f in files if "features/explore/" not in f and "ScopedToolsPanel" not in f]
        if real:
            out[p] = real
    return out, parity


_VERB_CACHE: Dict[str, str] = {}


def _sends(method: str, files: List[str]) -> bool:
    """True when one of the files sends `method` (api.post(, 'PATCH', method: 'put' ...)."""
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    rx = re.compile(rf"(\.{method}\s*[<(])|(['\"]{method}['\"])", re.I)
    for f in files:
        if f not in _VERB_CACHE:
            try:
                with open(os.path.join(root, f), encoding="utf-8", errors="ignore") as fh:
                    _VERB_CACHE[f] = fh.read()
            except OSError:
                _VERB_CACHE[f] = ""
        if rx.search(_VERB_CACHE[f]):
            return True
    return False


def main(classification_csv: str, out_path: str) -> None:
    from app.main import app

    called_paths, parity = screen_called()
    on_screen = set()

    spec = app.openapi()
    components = spec.get("components", {}).get("schemas", {})
    wanted = {}
    with open(classification_csv) as f:
        for row in csv.DictReader(f):
            if row["classification"] in ("REAL_NO_SCREEN", "REAL_ADMIN"):
                wanted[(row["method"].lower(), row["path"])] = row["tag"]

    get_paths = {p for p, item in spec["paths"].items() if "get" in item}
    ops: List[Dict[str, Any]] = []
    for path, item in spec["paths"].items():
        for method, op in item.items():
            key = (method, path)
            if key not in wanted or op.get("deprecated"):
                continue  # retired routes stay off the Explore page
            rx = parity.to_regex(path)
            callers = [f for p, fs in called_paths.items() if rx.match(p) for f in fs]
            if callers and (method == "get" or _sends(method, callers)):
                on_screen.add(key)
                continue  # a designed screen already does this; listing it here too only confuses
            tag = (op.get("tags") or [wanted[key]])[0]
            area = TAG_TO_AREA.get(tag)
            if not area:
                raise SystemExit(f"No product area for tag {tag!r} ({method.upper()} {path}); add it to AREAS.")
            params = []
            for p in op.get("parameters", []):
                if p.get("in") not in ("path", "query"):
                    continue
                entry = {
                    "name": p["name"], "in": p["in"], "required": bool(p.get("required")),
                    "description": p.get("description") or (p.get("schema") or {}).get("description") or "",
                    "schema": resolve(p.get("schema") or {"type": "string"}, components),
                }
                if p["in"] == "path":
                    source = list_source(path, p["name"], get_paths)
                    if source:
                        entry["source"] = source
                params.append(entry)
            body = None
            body_required = False
            content = (op.get("requestBody") or {}).get("content") or {}
            if "application/json" in content:
                body = resolve(content["application/json"].get("schema") or {}, components)
                body_required = bool(op["requestBody"].get("required"))
            short = path[len("/api/v1"):] if path.startswith("/api/v1") else path
            ops.append({
                "id": f"{method.upper()} {short}",
                "method": method.upper(),
                "path": short,
                "tag": tag,
                "area": area,
                "summary": op.get("summary") or short,
                "description": (op.get("description") or "").strip(),
                "params": params,
                "body": body,
                "bodyRequired": body_required,
                "danger": method == "delete" or bool(DANGER.search(short)),
            })
    ops.sort(key=lambda o: ([a["id"] for a in AREAS].index(o["area"]), o["tag"], o["path"], o["method"]))
    retired = {(m, p) for p, item in spec["paths"].items() for m, op in item.items() if isinstance(op, dict) and op.get("deprecated")}
    missing = set(wanted) - retired - on_screen - {(o["method"].lower(), "/api/v1" + o["path"]) for o in ops}
    if missing:
        raise SystemExit(f"{len(missing)} classified endpoints are not in the OpenAPI schema: {sorted(missing)[:5]}")
    areas = [{k: v for k, v in a.items() if k != "tags"} | {"tags": a["tags"]} for a in AREAS]
    manifest = {"version": 1, "areas": areas, "operations": ops}
    with open(out_path, "w") as f:
        json.dump(manifest, f, separators=(",", ":"), sort_keys=False)
        f.write("\n")
    print(f"{len(ops)} operations in {len(AREAS)} areas -> {out_path} ({os.path.getsize(out_path) // 1024} KiB); "
          f"{len(on_screen)} left off because a screen already calls them")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2])
