"""Provenance tracing: from any displayed value back to the original evidence.

``trace(org, kind, id)`` returns one envelope with the inspection fields every value must be able to show (source,
collection time, method, reference, processing version, confidence, tenant, freshness, supporting content,
methodology, classification) and ``links``: the records one level closer to the original evidence, each traceable
again. Chain examples:

    bi_metric ─▶ (dataset rows) ─▶ ai_observation ─▶ RAW answer text
    factcheck ─▶ ai_observation (the answer checked)  +  brand_claim (customer truth) ─▶ claim evidence (document / URL)
    ai_citation ─▶ ai_observation ─▶ cited page
    audit_finding ─▶ page evidence (URL, status, snippet, collection time)

Every lookup is scoped to the caller's organisation: a record of another tenant is reported as not found. A record
that was attempted but produced no data is reported with ``state='not_collected'`` and no value — never as a negative.
"""
from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from app.data_platform import classification as C
from app.data_platform import store

logger = logging.getLogger(__name__)
PROCESSING_VERSION = "dp-evidence-1"


class NotFound(LookupError):
    pass


def _rows(sql: str, args: tuple) -> List[Dict[str, Any]]:
    """Rows exactly as stored (JSON columns left as text, decoded where used)."""
    try:
        with store.conn() as c:
            return [dict(r) for r in c.execute(sql, args).fetchall()]
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc):
            return []
        raise


def _first(sql: str, args: tuple) -> Dict[str, Any]:
    rows = _rows(sql, args)
    if not rows:
        raise NotFound("No such record in this organisation.")
    return rows[0]


def _age_hours(ts: Optional[str]) -> Optional[float]:
    if not ts:
        return None
    try:
        d = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return round((datetime.now(timezone.utc) - d).total_seconds() / 3600, 1)


def _j(v: Any, default: Any) -> Any:
    if isinstance(v, (list, dict)):
        return v
    try:
        return json.loads(v) if v else default
    except (TypeError, ValueError):
        return default


def _sha(text: str) -> Optional[str]:
    return hashlib.sha256(text.encode("utf-8")).hexdigest() if text else None


def envelope(*, kind: str, id: str, label: str, classification: str, org: str, project_id: Optional[str], source: str,
             collected_at: Optional[str], method: str, reference: Optional[str], confidence: Optional[float] = None,
             confidence_basis: Optional[str] = None, supporting: Optional[str] = None, methodology: str = "", value: Any = None,
             state: str = "collected", fresh_hours: Optional[float] = None, method_kind: str = "deterministic",
             fields: Optional[Dict[str, Any]] = None, links: Optional[List[Dict[str, Any]]] = None,
             processing_version: str = PROCESSING_VERSION, synthetic: bool = False) -> Dict[str, Any]:
    age = _age_hours(collected_at)
    env = {"kind": kind, "id": id, "label": label, "classification": classification,
           "classification_meaning": C.DESCRIPTIONS.get(classification), "presentable_as_measurement": C.is_measurement(classification),
           "value": value if state == "collected" else None, "state": state, "tenant": {"org_id": org, "project_id": project_id},
           "source": source, "collected_at": collected_at, "method": method, "method_kind": method_kind, "reference": reference,
           "processing_version": processing_version, "confidence": confidence, "confidence_basis": confidence_basis,
           "freshness": {"age_hours": age, "expected_within_hours": fresh_hours,
                         "stale": bool(fresh_hours and age is not None and age > fresh_hours)},
           "supporting_content": (supporting or "")[:4000] or None,
           "supporting_content_sha256": _sha(supporting or ""), "methodology": methodology, "fields": fields or {},
           "links": links or [], "synthetic": synthetic}
    env["validation"] = C.validate(env)
    return env


def link(kind: str, id: str, label: str, relation: str) -> Dict[str, Any]:
    return {"kind": kind, "id": id, "label": label, "relation": relation}


# ------------------------------------------------------------------------------ AI visibility
def _observation(org: str, oid: str) -> Dict[str, Any]:
    o = _first("SELECT * FROM ai_visibility_observations WHERE org_id=? AND observation_id=?", (org, oid))
    ok = o["status"] == "SUCCESS"
    cites = _rows("SELECT citation_id, url, domain FROM ai_visibility_citations WHERE org_id=? AND observation_id=? ORDER BY position LIMIT 50", (org, oid))
    fcs = _rows("SELECT result_id, status, statement FROM brand_factchecks WHERE org_id=? AND observation_id=? LIMIT 50", (org, oid))
    meta = _j(o.get("provider_metadata_json"), {})
    links = ([link("ai_citation", c["citation_id"], c["url"], "cites") for c in cites]
             + [link("factcheck", f["result_id"], (f["statement"] or f["status"])[:120], "fact-checked by") for f in fcs]
             + ([link("ai_visibility_run", o["run_id"], "Collection run", "collected in")] if o.get("run_id") else []))
    return envelope(
        kind="ai_observation", id=oid, label=f"{o['engine_key']} answer to “{o['prompt_text'][:80]}”", classification=C.RAW, org=org,
        project_id=o["project_id"], source=f"AI engine {o['engine_key']} ({o.get('model_version') or 'model not reported'}) via {o.get('collection') or o.get('method_id') or 'API'}",
        collected_at=o["observed_at"], method=f"Live query, prompt version {o['prompt_version']}, location {o['location_key']} (geo {o['geo_status']})",
        reference=f"ai_visibility_observations/{oid}", supporting=o["raw_content"] if ok else None,
        state="collected" if ok else "not_collected", value=o["raw_content"][:200] if ok else None, fresh_hours=24 * 8,
        methodology=("The answer text is stored exactly as returned. Brand mention, recommendation, position and sentiment are DERIVED from it "
                     "by deterministic matching (sentiment by model where configured)."
                     if ok else f"The query did not produce an answer ({o['status']}: {o.get('error') or 'no detail'}). "
                                "This is not evidence that the brand is absent."),
        fields={"status": o["status"], "prompt_text": o["prompt_text"], "engine": o["engine_key"], "brand_mentioned": o.get("brand_mentioned"),
                "brand_recommended": o.get("brand_recommended"), "brand_position": o.get("brand_position"), "brand_cited": o.get("brand_cited"),
                "sentiment": o.get("sentiment"), "latency_ms": o.get("latency_ms"), "attempts": o.get("attempts"),
                "provider_metadata": meta if isinstance(meta, dict) else {}}, links=links)


def _citation(org: str, cid: str) -> Dict[str, Any]:
    c = _first("SELECT * FROM ai_visibility_citations WHERE org_id=? AND citation_id=?", (org, cid))
    structured = c.get("provenance") == "provider_structured"
    return envelope(
        kind="ai_citation", id=cid, label=c["url"], classification=C.MEASURED if structured else C.DERIVED, org=org, project_id=c["project_id"],
        source=f"AI engine {c['engine_key']}", collected_at=c["observed_at"],
        method="Citation returned by the engine as structured source metadata" if structured else
               "Citation parsed from the answer text of a legacy observation (not verified against provider metadata)",
        reference=f"ai_visibility_citations/{cid}", supporting=c.get("source_snippet") or c.get("title"), value=c["canonical_url"], fresh_hours=24 * 8,
        methodology=f"URL canonicalised ({c['canonical_status']}); ownership {c['ownership']}; position basis {c.get('position_basis') or 'n/a'}; "
                    f"retrieval telemetry {c['retrieval_telemetry']}.",
        fields={"url": c["url"], "canonical_url": c["canonical_url"], "domain": c["domain"], "position": c.get("position"), "state": c["state"],
                "citation_type": c.get("citation_type"), "ownership": c["ownership"], "provenance": c.get("provenance")},
        links=[link("ai_observation", c["observation_id"], "The answer that cited it", "observed in"),
               link("web_page", c["canonical_url"], c["canonical_url"], "points to")])


def _factcheck(org: str, rid: str) -> Dict[str, Any]:
    f = _first("SELECT * FROM brand_factchecks WHERE org_id=? AND result_id=?", (org, rid))
    claims = _j(f.get("claim_ids_json"), [])
    model = "model" in (f.get("method") or "").lower() or "llm" in (f.get("method") or "").lower()
    return envelope(
        kind="factcheck", id=rid, label=f"{f['status']}: {(f.get('statement') or '')[:100]}", classification=C.ESTIMATED if model else C.DERIVED,
        org=org, project_id=f["project_id"], source="Dristik FactCheck against the Brand Vault", collected_at=f["created_at"], method=f["method"],
        method_kind="model" if model else "deterministic", reference=f"brand_factchecks/{rid}", confidence=f["confidence"],
        confidence_basis=f.get("explanation"), supporting=f.get("statement"), value=f["status"], fresh_hours=24 * 30,
        processing_version=f"brand-registry {f['registry_hash'][:12]}",
        methodology="The AI answer's statement is compared with approved Brand Vault claims (registry version shown as processing version). "
                    + ("The verdict involves a model judgement and is shown as an estimate." if model else "The comparison is deterministic."),
        fields={"issue_type": f.get("issue_type"), "category": f.get("category"), "ai_values": _j(f.get("ai_values_json"), []),
                "span": [f.get("span_start"), f.get("span_end")], "engine": f["engine_key"], "observed_at": f["observed_at"]},
        links=[link("ai_observation", f["observation_id"], "The AI answer checked", "checks")]
              + [link("brand_claim", cid, "Approved brand claim", "compared with") for cid in claims])


def _claim(org: str, cid: str) -> Dict[str, Any]:
    c = _first("SELECT * FROM brand_claims WHERE org_id=? AND claim_id=?", (org, cid))
    ev = _rows("SELECT * FROM brand_claim_evidence WHERE org_id=? AND claim_id=? ORDER BY added_at", (org, cid))
    hist = _rows("SELECT action, actor, at, note FROM brand_claim_history WHERE org_id=? AND lineage_id=? ORDER BY at", (org, c["lineage_id"]))
    return envelope(
        kind="brand_claim", id=cid, label=c["statement"][:120], classification=C.CUSTOMER_SUPPLIED, org=org, project_id=c["project_id"],
        source=f"Brand Vault ({c['source_type']})", collected_at=c.get("approved_at") or c["created_at"],
        method=f"Entered by {c['created_by']}, approved by {c.get('approved_by') or 'not yet approved'}", reference=f"brand_claims/{cid}",
        supporting="\n".join(e["quote"] for e in ev if e.get("quote")) or c["statement"], value=c.get("value") or c["statement"],
        fresh_hours=24 * int(c.get("review_interval_days") or 180), processing_version=f"claim v{c['version']}",
        methodology=f"Customer-supplied truth. Status {c['status']}; last verified {c.get('last_verified_at') or 'never'}; "
                    f"valid {c.get('valid_from') or '—'} to {c.get('valid_until') or '—'}.",
        fields={"status": c["status"], "category": c["category"], "subject": c["subject"], "history": hist,
                "evidence": [{k: e.get(k) for k in ("kind", "url", "doc_id", "quote", "added_by", "added_at")} for e in ev]},
        links=[link("web_page", e["url"], e["url"], "supported by") for e in ev if e.get("url")]
              + ([link("brand_claim", c["superseded_by"], "Newer version", "superseded by")] if c.get("superseded_by") else []))


def _av_run(org: str, rid: str) -> Dict[str, Any]:
    r = _first("SELECT * FROM ai_visibility_runs WHERE org_id=? AND run_id=?", (org, rid))
    return envelope(kind="ai_visibility_run", id=rid, label=f"AI visibility run ({r['trigger']})", classification=C.MEASURED, org=org,
                    project_id=r["project_id"], source="Dristik AI visibility monitor", collected_at=r["started_at"],
                    method="Scheduled or manual collection of every due prompt × engine × location", reference=f"ai_visibility_runs/{rid}",
                    value=r["status"], supporting=r.get("detail"),
                    methodology="Counts are of observations actually recorded in this run.",
                    fields={k: r[k] for k in ("status", "planned", "succeeded", "failed", "unavailable", "empty", "finished_at")},
                    links=[link("ai_execution", rid, "AI calls and cost", "cost")])


# ------------------------------------------------------------------------------ site audit
def _finding(org: str, ref: str) -> Dict[str, Any]:
    if ":" not in ref:
        raise NotFound("An audit finding is referenced as <analysis_id>:<finding_id>.")
    aid, fid = ref.split(":", 1)
    from app.orchestration.orchestrator import orchestrator

    run = orchestrator.repository.get_run(aid, org_id=org)
    if not run:
        raise NotFound("No such audit in this organisation.")
    f = next((x for x in orchestrator.repository.get_persisted_findings(aid) if x.finding_id == fid), None)
    if f is None:
        raise NotFound("No such finding in this audit.")
    cls_v = getattr(f.classification, "value", str(f.classification))
    insufficient = cls_v in ("INSUFFICIENT_DATA", "AUDIT_SCOPE_LIMITATION", "ANALYSIS_LIMITATION")
    evs = list(f.evidence or [])
    collected = next((e.collection_timestamp for e in evs if e.collection_timestamp), None) or run.get("completed_at")
    klass = C.DERIVED if evs else C.ESTIMATED
    return envelope(
        kind="audit_finding", id=ref, label=f.title or f.finding or fid, classification=klass, org=org, project_id=None,
        source=f"Dristik site audit {aid}", collected_at=collected, method=f"Rule {f.rule_id or 'n/a'} ({f.policy_pack})",
        reference=f"audits/{aid}/findings/{fid}", confidence=f.confidence, confidence_basis=f.confidence_basis or str(getattr(f.confidence_rubric, "value", "")),
        supporting="\n".join(filter(None, (e.snippet or e.value for e in evs)))[:4000] or f.description,
        state="not_collected" if insufficient and not evs else "collected", value=getattr(f.severity, "value", str(f.severity)),
        processing_version=f.provenance_hash[:16] if f.provenance_hash else PROCESSING_VERSION, fresh_hours=24 * 35,
        methodology=("A rule applied to page evidence collected by the crawler; each evidence item below is the measured input."
                     if evs else "No page evidence is attached to this finding; treat it as an estimate, not a measured defect.")
                    + (f" Classification {cls_v}: the audit could not verify this — it is not a confirmed problem." if insufficient else ""),
        fields={"classification": cls_v, "verification_status": getattr(f.verification_status, "value", None), "category": getattr(f.category, "value", None),
                "affected_urls": list(f.affected_urls or [])[:50],
                "evidence": [{"url": e.url, "element": e.element, "observed_value": e.observed_value, "expected": e.expected_condition,
                              "test_method": e.test_method, "response_status": e.response_status, "collected_at": e.collection_timestamp,
                              "selector": e.selector, "snippet": (e.snippet or "")[:500], "source": e.source,
                              "classification": C.MEASURED if e.collection_timestamp and e.url else C.DERIVED} for e in evs[:50]]},
        links=[link("web_page", u, u, "affects") for u in list(f.affected_urls or [])[:20]]
              + [link("ai_execution", aid, "AI calls and cost of this audit", "cost")])


# ------------------------------------------------------------------------------ other observation stores
def _crawler_event(org: str, eid: str) -> Dict[str, Any]:
    e = _first("SELECT * FROM ct_events WHERE org_id=? AND event_id=?", (org, eid))
    verified = e["verification"] == "verified"
    return envelope(
        kind="crawler_event", id=eid, label=f"{e.get('bot') or 'unknown agent'} {e.get('method') or ''} {e['path']}",
        classification=C.RAW, org=org, project_id=e["project_id"], source=f"Server logs ({e['provider']}), batch {e['batch_id']}",
        collected_at=e["ts"], method=f"Log line {e['line_no']}; agent identified by {e.get('verification_method') or 'user-agent only'}",
        reference=f"ct_events/{eid}", confidence=e["confidence"], confidence_basis=e.get("verification_detail"),
        supporting=f"{e.get('ip') or ''} {e.get('ua') or ''}", value=e.get("status"), fresh_hours=72,
        methodology="The request is stored as logged. Bot identity is MEASURED when verified by reverse DNS or published IP ranges; "
                    "otherwise it is a user-agent claim and shown with its lower confidence." + ("" if verified else " This request is not verified."),
        fields={k: e.get(k) for k in ("host", "status", "bytes", "latency_ms", "bot", "operator", "intent", "verification", "cache")},
        links=[link("web_page", e["url_key"], e["url_key"], "requested")])


def _rank_check(org: str, cid: str) -> Dict[str, Any]:
    r = _first("SELECT * FROM project_rank_checks WHERE org_id=? AND check_id=?", (org, cid))
    return envelope(
        kind="rank_check", id=cid, label=f"“{r['keyword']}” ({r['country']}, {r['device']})", classification=C.EXTERNAL, org=org,
        project_id=r["project_id"], source="DataForSEO SERP API (live Google organic, top 100)", collected_at=r["checked_at"],
        method="One live SERP request per keyword/market/device", reference=f"project_rank_checks/{cid}",
        value=r.get("position"), supporting=r.get("ai_overview_text"), fresh_hours=24 * 8,
        state="collected",
        methodology="Position is the first result on any of the project's domains; empty position means not in the top 100 returned — "
                    "the SERP was collected, the site was not found in it.",
        fields={"position": r.get("position"), "url": r.get("url"), "features": _j(r.get("features"), []), "results_count": r.get("results_count"),
                "ai_overview_present": bool(r.get("ai_overview_present")), "ai_overview_cited": bool(r.get("ai_overview_cited")),
                "ai_overview_refs": _j(r.get("ai_overview_refs"), [])},
        links=[link("web_page", r["url"], r["url"], "ranking page")] if r.get("url") else [])


def _link_edge(org: str, ref: str) -> Dict[str, Any]:
    try:
        src, tgt = ref.split("|", 1)
    except ValueError:
        raise NotFound("A link is referenced as <source_url>|<target_url>.") from None
    from app.research import warehouse

    with warehouse.connect() as c:
        rows = c.all("SELECT * FROM link_edges WHERE source_url=? AND target_url=? AND scope IN (?, 'dristik', 'platform')", (src, tgt, org))
        rows = [r for r in rows if r["scope"] != "platform" or c.one(
            "SELECT 1 x FROM org_access WHERE org_id=? AND dataset='domain' AND entity_key=?", (org, r["target_domain"]))]
        if not rows:
            raise NotFound("No such link visible to this organisation.")
        e = sorted(rows, key=lambda r: r["last_observed"], reverse=True)[0]
        hist = c.all("SELECT observed_at, link_state, http_status, anchor, rel, source, data_classification FROM link_observations "
                     "WHERE scope=? AND source_url=? AND target_url=? ORDER BY observed_at", (e["scope"], src, tgt))
    klass = C.normalize(e["data_classification"], C.EXTERNAL)
    return envelope(
        kind="link_edge", id=ref, label=f"{e['source_domain']} → {e['target_domain']}", classification=klass, org=org, project_id=None,
        source="Dristik link verifier" if klass == C.MEASURED else f"Link index provider ({e['source']})",
        collected_at=e.get("last_verified") or e["last_observed"], method="Fetch of the linking page" if e.get("last_verified") else "Provider link index",
        reference=f"link_edges/{e['scope']}/{ref}", value=e.get("link_state") or ("lost" if e["is_lost"] else "live"),
        supporting=e.get("anchor"), fresh_hours=24 * 35,
        methodology="Provider rows are third-party estimates of the link graph; a verifier fetch makes the link state MEASURED. "
                    "Every state change is kept in history.",
        fields={k: e.get(k) for k in ("anchor", "dofollow", "rel", "http_status", "spam_score", "source_domain_rank", "first_observed",
                                      "provider_first_seen", "provider_last_seen")} | {"history": hist},
        links=[link("web_page", src, src, "linking page"), link("web_page", tgt, tgt, "linked page")])


def _crm_record(org: str, ref: str) -> Dict[str, Any]:
    try:
        conn_id, entity, ext = ref.split(":", 2)
    except ValueError:
        raise NotFound("A CRM record is referenced as <connection_id>:<entity>:<external_id>.") from None
    r = _first("SELECT * FROM ig_records WHERE org_id=? AND connection_id=? AND entity=? AND external_id=?", (org, conn_id, entity, ext))
    data = _j(r.get("data_json"), {})
    return envelope(
        kind="crm_record", id=ref, label=f"{r['provider']} {entity} {ext}", classification=C.CUSTOMER_SUPPLIED, org=org, project_id=None,
        source=f"{r['provider']} via the customer's connection {conn_id}", collected_at=r["last_seen"],
        method="Synchronised through the provider's API with the customer's authorisation", reference=f"ig_records/{conn_id}/{entity}/{ext}",
        supporting=json.dumps(data, default=str)[:2000], value=r.get("occurred_at"), fresh_hours=48,
        processing_version=f"raw {r['raw_hash'][:12]}",
        methodology="Stored as received; the hash identifies the exact provider payload. First seen " + r["first_seen"] + ".",
        fields={"entity": entity, "occurred_at": r.get("occurred_at"), "first_seen": r["first_seen"], "data": data},
        links=[])


def _workflow_run(org: str, rid: str) -> Dict[str, Any]:
    r = _first("SELECT run_id, project_id, workflow_id, version, status, trigger_type, created_at, started_at, finished_at, error, "
               "model_calls, cost_usd, unpriced_calls, is_test FROM wf_runs WHERE org_id=? AND run_id=?", (org, rid))
    return envelope(
        kind="workflow_run", id=rid, label=f"Workflow run {rid}", classification=C.MEASURED, org=org, project_id=r["project_id"],
        source="Dristik workflow engine", collected_at=r.get("started_at") or r["created_at"], method=f"Workflow version {r['version']} ({r['trigger_type']})",
        reference=f"wf_runs/{rid}", value=r["status"], supporting=r.get("error"), processing_version=f"workflow v{r['version']}",
        synthetic=bool(r.get("is_test")),
        methodology="Each step is checkpointed with its inputs and outputs; this is the run record." + (" This was a test run." if r.get("is_test") else ""),
        fields={k: r.get(k) for k in ("status", "finished_at", "model_calls", "cost_usd", "unpriced_calls", "is_test")},
        links=[link("ai_execution", rid, "AI calls and cost", "cost")])


def _ai_execution(org: str, eid: str) -> Dict[str, Any]:
    calls = store.select("SELECT * FROM dp_ai_calls WHERE org_id=? AND execution_id=? ORDER BY created_at", (org, eid))
    if not calls:
        raise NotFound("No AI calls are recorded for this execution in this organisation.")
    total = sum(c["cost_usd"] or 0 for c in calls)
    actual = all(c["cost_basis"] in ("provider_billed", "local_self_hosted", "cache_hit", "not_sent") for c in calls)
    return envelope(
        kind="ai_execution", id=eid, label=f"{len(calls)} AI calls", classification=C.MEASURED if actual else C.ESTIMATED, org=org,
        project_id=calls[0].get("project_id"), source="Dristik AI ledger", collected_at=calls[0]["created_at"],
        method="Recorded at the model router and engine adapters for every call", reference=f"dp_ai_calls?execution_id={eid}",
        value=round(total, 6),
        methodology="Cost is provider-billed when the provider returns it; otherwise it is estimated from the rate card (basis per call). "
                    f"{sum(1 for c in calls if c['cost_usd'] is None)} calls had no price and are not counted.",
        fields={"calls": [{k: c[k] for k in ("created_at", "feature", "provider", "model", "input_tokens", "output_tokens", "cached_tokens",
                                             "cost_usd", "cost_basis", "status")} for c in calls[:200]]})


def _bi_metric(org: str, key: str) -> Dict[str, Any]:
    from app.bi import catalog

    m = catalog.METRICS.get(key)
    if not m:
        raise NotFound("Unknown metric.")
    base = C.normalize(m["evidence"], C.DERIVED)
    klass = base if base in (C.ESTIMATED, C.EXTERNAL, C.CUSTOMER_SUPPLIED) else C.DERIVED
    return envelope(
        kind="bi_metric", id=key, label=m["label"], classification=klass, org=org, project_id=None, source=m["source"], collected_at=None,
        method=f"{m['aggregation']} over the {m['dataset']} dataset", reference=f"bi/metrics/{key}", state="definition",
        fresh_hours=m["freshness_hours"], methodology=m["definition"] + f" Underlying records are {m['evidence']}.",
        fields={"dataset": m["dataset"], "dimensions": m["dimensions"], "unit": m["unit"], "underlying_classification": base},
        links=[link("bi_dataset", m["dataset"], f"Records of {m['dataset']} (drill down in the Analyst)", "computed from")])


RESOLVERS: Dict[str, Callable[[str, str], Dict[str, Any]]] = {
    "ai_observation": _observation, "ai_citation": _citation, "factcheck": _factcheck, "brand_claim": _claim,
    "ai_visibility_run": _av_run, "audit_finding": _finding, "crawler_event": _crawler_event, "rank_check": _rank_check,
    "link_edge": _link_edge, "crm_record": _crm_record, "workflow_run": _workflow_run, "ai_execution": _ai_execution, "bi_metric": _bi_metric,
}


def trace(org: str, kind: str, id: str) -> Dict[str, Any]:
    if kind not in RESOLVERS:
        raise NotFound(f"Unknown evidence kind '{kind}'.")
    out = RESOLVERS[kind](org, id)
    for lk in out["links"]:
        lk["traceable"] = lk["kind"] in RESOLVERS
    return out


def chain(org: str, kind: str, id: str, depth: int = 3) -> List[Dict[str, Any]]:
    """The envelope and its first traceable link at each level, down to the original evidence (for exports and reports)."""
    out: List[Dict[str, Any]] = []
    seen = set()
    while kind in RESOLVERS and (kind, id) not in seen and len(out) < depth:
        seen.add((kind, id))
        env = trace(org, kind, id)
        out.append(env)
        nxt = next((lk for lk in env["links"] if lk["traceable"] and lk["relation"] in ("observed in", "checks", "computed from", "cost")), None)
        if not nxt:
            break
        kind, id = nxt["kind"], nxt["id"]
    return out


def recent(org: str, kind: str, limit: int = 25) -> List[Dict[str, Any]]:
    """Recent records of a kind, for browsing in the Evidence Explorer (id + label + time)."""
    q = {
        "ai_observation": "SELECT observation_id id, engine_key || ': ' || substr(prompt_text,1,90) label, observed_at at, status FROM ai_visibility_observations WHERE org_id=? ORDER BY observed_at DESC LIMIT ?",
        "ai_citation": "SELECT citation_id id, url label, observed_at at, provenance status FROM ai_visibility_citations WHERE org_id=? ORDER BY observed_at DESC LIMIT ?",
        "factcheck": "SELECT result_id id, substr(COALESCE(statement,''),1,100) label, created_at at, status FROM brand_factchecks WHERE org_id=? ORDER BY created_at DESC LIMIT ?",
        "brand_claim": "SELECT claim_id id, substr(statement,1,100) label, created_at at, status FROM brand_claims WHERE org_id=? ORDER BY created_at DESC LIMIT ?",
        "ai_visibility_run": "SELECT run_id id, trigger label, started_at at, status FROM ai_visibility_runs WHERE org_id=? ORDER BY started_at DESC LIMIT ?",
        "crawler_event": "SELECT event_id id, COALESCE(bot,'?') || ' ' || path label, ts at, verification status FROM ct_events WHERE org_id=? ORDER BY ts DESC LIMIT ?",
        "rank_check": "SELECT check_id id, keyword || ' (' || country || ')' label, checked_at at, COALESCE(position,'not in top 100') status FROM project_rank_checks WHERE org_id=? ORDER BY checked_at DESC LIMIT ?",
        "crm_record": "SELECT connection_id || ':' || entity || ':' || external_id id, provider || ' ' || entity label, last_seen at, '' status FROM ig_records WHERE org_id=? ORDER BY last_seen DESC LIMIT ?",
        "workflow_run": "SELECT run_id id, workflow_id label, created_at at, status FROM wf_runs WHERE org_id=? ORDER BY created_at DESC LIMIT ?",
        "ai_execution": "SELECT execution_id id, feature || ' — ' || COUNT(*) || ' calls' label, MAX(created_at) at, '' status FROM dp_ai_calls WHERE org_id=? AND execution_id IS NOT NULL GROUP BY execution_id, feature ORDER BY at DESC LIMIT ?",
    }.get(kind)
    if kind == "bi_metric":
        from app.bi import catalog

        return [{"id": m["key"], "label": m["label"], "at": None, "status": m["evidence"]} for m in catalog.METRICS_LIST][:limit]
    if kind == "audit_finding":
        from app.orchestration.orchestrator import orchestrator

        out = []
        try:
            runs = orchestrator.repository.list_runs(org_id=org, limit=5) if hasattr(orchestrator.repository, "list_runs") else []
        except Exception:  # noqa: BLE001
            runs = []
        for r in runs:
            aid = r.get("analysis_id") if isinstance(r, dict) else getattr(r, "analysis_id", None)
            if not aid:
                continue
            for f in orchestrator.repository.get_persisted_findings(aid)[:limit]:
                out.append({"id": f"{aid}:{f.finding_id}", "label": f.title or f.finding, "at": None, "status": getattr(f.severity, "value", "")})
            if len(out) >= limit:
                break
        return out[:limit]
    return _rows(q, (org, limit)) if q else []
