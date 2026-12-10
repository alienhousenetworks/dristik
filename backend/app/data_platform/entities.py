"""The shared entity model: every core entity, where it is stored, how it is identified, how tenancy and history work.

Entities are not copied into a new store — each feature keeps its table, and this catalogue is the contract that
ties them together (identity keys, tenant column, history policy, canonicalisation, evidence class). ``overview``
adds live counts and the latest record time per organisation, so the catalogue is verifiable rather than aspirational.

History policies:
* append_only   — observations: rows are inserted, never updated (a re-collection is a new row);
* versioned     — definitions: a change creates a new version row and the old one is kept (or a change log row);
* change_log    — current-state rows with every change recorded in a history table;
* mutable       — operational state (no history requirement beyond audit events).
"""
from __future__ import annotations

import sqlite3
from typing import Any, Dict, List, Optional

from app.data_platform import store

ENTITIES: List[Dict[str, Any]] = [
    {"key": "organisation", "label": "Organisation", "storage": "Auth database (organizations) — the tenant root", "table": None,
     "identity": "org_id (from the authenticated principal, never from request input)", "tenant": "is the tenant", "history": "mutable",
     "evidence": None},
    {"key": "brand", "label": "Brand", "storage": "Workspace registry", "table": "project_brand", "time": None,
     "identity": "project_id", "tenant": "org_id", "history": "versioned (brand_profile_versions in the Brand Vault)", "evidence": "CUSTOMER_SUPPLIED"},
    {"key": "project", "label": "Project", "storage": "Workspace registry", "table": "projects", "time": "created_at",
     "identity": "project_id; unique active primary_domain per organisation", "tenant": "org_id", "history": "mutable (archived, never deleted)",
     "evidence": "CUSTOMER_SUPPLIED"},
    {"key": "domain", "label": "Domain", "storage": "Workspace registry", "table": "project_domains", "time": "verified_at",
     "identity": "hostname, lower-case, without www.", "tenant": "org_id", "history": "mutable (verification recorded)", "evidence": "MEASURED"},
    {"key": "prompt", "label": "Prompt", "storage": "AI visibility", "table": "project_prompts", "time": "created_at",
     "identity": "prompt_id; text + market + language unique among active prompts", "tenant": "org_id",
     "history": "versioned (project_prompt_changes; observations keep prompt_version and the exact text sent)", "evidence": "CUSTOMER_SUPPLIED"},
    {"key": "ai_engine", "label": "AI engine", "storage": "Engine registry (code) + per-organisation provider connections", "table": None,
     "identity": "engine_key (e.g. chatgpt, gemini, perplexity); observations record the model version reported", "tenant": "platform",
     "history": "model version captured per observation", "evidence": None},
    {"key": "ai_response", "label": "AI response", "storage": "AI visibility", "table": "ai_visibility_observations", "time": "observed_at",
     "identity": "observation_id; sha256 of the answer text", "tenant": "org_id", "history": "append_only", "evidence": "RAW", "trace": "ai_observation"},
    {"key": "citation", "label": "Citation", "storage": "AI visibility", "table": "ai_visibility_citations", "time": "observed_at",
     "identity": "citation_id; canonical_url (shared canonicaliser) per observation", "tenant": "org_id", "history": "append_only",
     "evidence": "MEASURED (provider metadata) / DERIVED (parsed)", "trace": "ai_citation"},
    {"key": "source", "label": "Source", "storage": "Source intelligence", "table": "source_domain_classes", "time": None,
     "identity": "root domain per project", "tenant": "org_id", "history": "change_log (source_classification_events)",
     "evidence": "DERIVED (customer overrides: CUSTOMER_SUPPLIED)"},
    {"key": "product", "label": "Product", "storage": "AI Shopping", "table": "shp_products", "time": "last_seen",
     "identity": "source_id + external_id; GTIN/MPN/SKU for matching", "tenant": "org_id",
     "history": "change_log (shp_changes: one row per changed field per sync)", "evidence": "CUSTOMER_SUPPLIED"},
    {"key": "website_page", "label": "Website page", "storage": "Site audits (crawl) and crawler logs", "table": None,
     "identity": "canonical URL (shared canonicaliser)", "tenant": "org_id via the audit or project", "history": "append_only per audit crawl",
     "evidence": "RAW"},
    {"key": "evidence", "label": "Evidence", "storage": "Each observation store; traced by the Evidence Explorer", "table": None,
     "identity": "kind + id (see trace kinds)", "tenant": "org_id", "history": "append_only", "evidence": "RAW / MEASURED"},
    {"key": "workflow", "label": "Workflow", "storage": "Workflows", "table": "wf_workflows", "time": "created_at",
     "identity": "workflow_id; published_version", "tenant": "org_id", "history": "versioned (published versions kept)", "evidence": None},
    {"key": "integration", "label": "Integration", "storage": "Integrations Center", "table": "ig_connections", "time": "last_success_at",
     "identity": "connection_id; provider + account", "tenant": "org_id", "history": "change_log (ig_events)", "evidence": "MEASURED (status from checks)"},
    {"key": "execution", "label": "Execution", "storage": "Durable jobs, workflow runs, AI visibility runs, integration syncs — unified in Executions",
     "table": "dp_ai_calls", "time": "created_at", "identity": "source + id", "tenant": "org_id", "history": "append_only", "evidence": "MEASURED"},
    {"key": "report", "label": "Report", "storage": "Custom reports", "table": "report_definitions", "time": "created_at",
     "identity": "report_id; each run stored in report_runs", "tenant": "org_id", "history": "append_only runs", "evidence": "DERIVED"},
]


def _count(table: str, time_col: Optional[str], org: str) -> Dict[str, Any]:
    try:
        r = store.one(f"SELECT COUNT(*) n{', MAX(' + time_col + ') last' if time_col else ''} FROM {table} WHERE org_id=?", (org,)) or {}
        return {"count": int(r.get("n") or 0), "last_at": r.get("last"), "available": True}
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc) or "no such column" in str(exc):
            return {"count": 0, "last_at": None, "available": False}
        raise


def overview(org: str) -> List[Dict[str, Any]]:
    out = []
    for e in ENTITIES:
        row = {k: v for k, v in e.items()}
        if e["key"] == "organisation":
            row.update(count=1, last_at=None, available=True)
        elif e["key"] == "execution":
            row.update(_count("dp_ai_calls", "created_at", org))
            row["note"] = "Count is of AI calls recorded against executions; open Executions for every run."
        elif e.get("table"):
            row.update(_count(e["table"], e.get("time"), org))
        else:
            row.update(count=None, last_at=None, available=True)
        out.append(row)
    return out
