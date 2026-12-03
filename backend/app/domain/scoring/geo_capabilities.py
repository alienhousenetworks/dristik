"""GEO capability measurements (remediation plan §4.6).

Ten independent scores. Each one is computed from its own measurement or is left
UNMEASURED / NOT_CONNECTED, which takes it out of the denominator.

Three rules this module exists to enforce:

* The readiness composite (``geo_readiness.extractability_score``) is never copied
  into a capability. It summarises the readiness dimensions; reusing it would count
  the same observation several times (G-04b).
* Readiness is never shown as visibility. ``ai_retrieval_testing`` and
  ``citation_quality`` are scored only from successful live engine answers.
* Entity consistency (``entity_intelligence``) and external authority
  (``source_authority``) are separate. A perfectly consistent entity says nothing
  about whether the brand is recognised or authoritative.

Every function returns plain dicts so the scorecard can wrap them in its own model
without a circular import.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _score(val: Any) -> Optional[float]:
    if isinstance(val, bool) or val is None:
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    if num != num:
        return None
    return round(max(0.0, min(100.0, num)), 1)


def _dimension(geo_readiness: Any, *keys: str) -> Optional[float]:
    """One readiness dimension, only when it was actually measured."""
    dims = _get(geo_readiness, "dimension_scores") or {}
    if not isinstance(dims, dict):
        return None
    for key in keys:
        dim = dims.get(key)
        if dim is None:
            continue
        if _get(dim, "is_measured", True) is False:
            continue
        val = _score(_get(dim, "score"))
        if val is not None:
            return val
    return None


def _cap(capability_id: str, score: Optional[float], *, note_missing: str, evidence: int = 0,
         data_source: str = "crawler", status_missing: str = "UNMEASURED", note: str = "",
         status: Optional[str] = None, accept: Optional[bool] = None) -> Dict[str, Any]:
    measured = score is not None
    st = status or ("MEASURED" if measured else status_missing)
    return {
        "capability_id": capability_id,
        "pillar": "GEO",
        "weight": 0.0,  # the registry supplies the weight
        "status": st,
        "acceptance_passed": bool(accept if accept is not None else measured),
        "measured_score": score if st in ("MEASURED", "PARTIAL") else None,
        "evidence_count": evidence,
        "note": note if measured else note_missing,
        "data_source": data_source,
    }


def live_query_records(card: Any) -> List[Any]:
    """Per-query records (query, answer, citations, timestamp) stored with the card."""
    return list(_get(card, "query_log") or []) or list(_get(card, "observatory_records") or [])


def geo_capabilities(report: Any, *, crawled: int, hist_connected: bool = False) -> List[Dict[str, Any]]:
    geo = _get(report, "geo_readiness")

    # --- readiness: what the site itself makes extractable -----------------
    entity = _dimension(geo, "entity_clarity")
    claims = _dimension(geo, "factual_grounding", "factual_consistency")
    coverage = _dimension(geo, "answerability")
    extract = _dimension(geo, "content_extractability")
    structured = _dimension(geo, "structured_data_quality", "structured_data")
    crawler = _dimension(geo, "ai_crawler_accessibility", "retrieval_accessibility") if crawled > 0 else None

    passages = _get(geo, "citation_passages") or {}
    n_passages = int(_get(passages, "total_passages_scanned", 0) or 0)
    citation_ready = _score(_get(passages, "citation_readiness_score")) if n_passages > 0 else None
    if citation_ready is None:
        citation_ready = _dimension(geo, "citation_readiness")

    surfaces = _get(geo, "entity_surfaces") or _get(report, "entity_surfaces") or {}
    conflicts = len(_get(surfaces, "conflicts") or [])
    entity_note = (
        f"Entity clarity from the readiness dimension; {conflicts} cross-surface conflict(s) recorded. "
        "Consistency is not authority."
        if surfaces else "Entity clarity from the readiness dimension. Consistency is not authority."
    )

    # --- external authority: connector only --------------------------------
    ext = _get(report, "external_authority")
    ext_status = str(_get(ext, "status", "") or "").upper()
    ext_score = _score(_get(ext, "authority_score"))
    ext_connected = bool(ext) and ext_status in {"MEASURED", "CONNECTED", "PARTIALLY_MEASURED"}
    if ext_status == "MEASURED" and ext_score is not None:
        authority = _cap("source_authority", ext_score, note_missing="", data_source="provider",
                         note=f"Vendor metric from {_get(ext, 'provider') or 'the authority connector'}; not a universal authority score.")
        authority["provider"] = _get(ext, "provider")
    else:
        authority = _cap(
            "source_authority", None, data_source="provider",
            status_missing="CONNECTED_NOT_MEASURED" if ext_connected else "NOT_CONNECTED",
            note_missing=(
                "Authority connector is connected but returned no measured authority metric."
                if ext_connected else "External authority connector not connected. Entity consistency is not used as a substitute."
            ),
        )

    # --- observed visibility: live engines only ----------------------------
    card = _get(report, "ai_visibility_scorecard")
    runs = int(_get(card, "successful_runs", 0) or 0) if card else 0
    records = live_query_records(card) if card else []
    # Live visibility = mean of the brand mention rate and the first-party citation rate,
    # whichever were measured. A measured zero counts (it is an observation, not a gap).
    rates = [r for r in (_score(_get(card, "mention_rate_pct")), _score(_get(card, "citation_rate_pct"))) if r is not None] if runs > 0 else []
    mention = round(sum(rates) / len(rates), 1) if rates else None
    if runs > 0 and mention is not None and records:
        visibility = _cap("ai_retrieval_testing", mention, note_missing="", evidence=runs, data_source="live_engine",
                          note=f"Mean of mention and citation rates over {runs} successful live answer(s); {len(records)} recorded queries.")
    elif runs > 0 and mention is not None:
        # Rates exist but the queries behind them were not stored: shown, never accepted.
        visibility = _cap("ai_retrieval_testing", mention, note_missing="", evidence=runs, data_source="live_engine",
                          status="PARTIAL", accept=False,
                          note="Rates were reported without per-query records (query, answer, citations, timestamp).")
    else:
        visibility = _cap("ai_retrieval_testing", None, data_source="live_engine", status_missing="NOT_CONNECTED",
                          note_missing="No live AI answers were recorded. Readiness is not used as visibility.")

    accuracy = _score(_get(card, "citation_accuracy_pct")) if runs > 0 else None
    checked = int(_get(card, "citations_checked", 0) or 0) if card else 0
    quality = _cap("citation_quality", accuracy, evidence=checked, data_source="live_engine",
                   note=f"{checked} cited first-party URL(s) checked against the crawled page text.",
                   note_missing="No cited URL was checked against its source page.")

    return [
        _cap("entity_intelligence", entity, note=entity_note,
             note_missing="Entity clarity was not measured independently in this run."),
        _cap("claim_verifiability", claims, note_missing="No claim-to-evidence trace was recorded."),
        _cap("knowledge_coverage", coverage, note_missing="The question graph was not evaluated against site content."),
        _cap("content_extractability", extract,
             note_missing="Content extractability was not measured; the readiness composite is not substituted."),
        _cap("citation_readiness", citation_ready, evidence=n_passages,
             note=f"{n_passages} passage(s) scored; every passage is listed with its per-check result.",
             note_missing="No passages were scored."),
        _cap("geo_structured_data", structured, note_missing="Entity graph quality was not measured."),
        _cap("ai_crawler_access", crawler, evidence=crawled,
             note_missing="No robots/AI-crawler policy measurement was recorded for this run."),
        authority,
        visibility,
        quality,
    ]
