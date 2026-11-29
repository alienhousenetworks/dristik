"""Canonical finding registry helpers for report assembly.

Single source of truth for:
1. Deterministic canonical finding identity based on
   (rule_id, root_cause_key, page_scope, observation_key) — NEVER title-only.
2. Standardized 17-field CanonicalFindingRecord structure.
3. Lossless merging across multiple agents (preserving both evidence sets,
   affected URLs, original observations, source-agent references, distinct
   sub-issues, and reconciling severity deterministically).
"""
from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from typing import Any, Dict, List, Optional, Sequence, Tuple

from pydantic import BaseModel, ConfigDict, Field


_SEVERITY_RANK: Dict[str, int] = {
    "CRITICAL": 5,
    "HIGH": 4,
    "MEDIUM": 3,
    "MODERATE": 3,
    "LOW": 2,
    "INFO": 1,
    "INFORMATIONAL": 1,
}


def finding_value(finding: Any, key: str, default: Any = None) -> Any:
    """Read a field from a Pydantic/object finding or a dictionary."""
    if isinstance(finding, dict):
        return finding.get(key, default)
    return getattr(finding, key, default)


def _set_finding_value(finding: Any, key: str, value: Any) -> None:
    if isinstance(finding, dict):
        finding[key] = value
    else:
        try:
            setattr(finding, key, value)
        except Exception:
            pass


def _norm_key(value: Any) -> str:
    text = str(value or "").strip().lower()
    text = re.sub(r"[^a-z0-9_.:/-]+", "_", text)
    return text.strip("_")


def _normalize_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        s = value.strip()
        return [s] if s else []
    if isinstance(value, (list, tuple, set)):
        out: List[str] = []
        for item in value:
            if item is None:
                continue
            s = str(item).strip()
            if s and s not in out:
                out.append(s)
        return out
    s = str(value).strip()
    return [s] if s else []


def _extract_urls(finding: Any) -> List[str]:
    urls = finding_value(finding, "affected_urls", None) or finding_value(finding, "urls", None)
    if urls is None:
        single = finding_value(finding, "url", None) or finding_value(finding, "affected_url", None)
        urls = [single] if single else []
    return _normalize_list(urls)


def _infer_page_scope(finding: Any, urls: Sequence[str]) -> str:
    explicit = (
        finding_value(finding, "page_scope", None)
        or finding_value(finding, "scope_classification", None)
        or finding_value(finding, "evidence_scope", None)
    )
    templates = _normalize_list(finding_value(finding, "affected_templates", None))
    if templates:
        return _norm_key(templates[0])
    if explicit and str(explicit).strip():
        return _norm_key(explicit)
    if urls:
        try:
            from app.domain.applicability import classify_page_type

            pt = classify_page_type(str(urls[0]))
            if pt and pt != "general":
                return f"{pt}_template"
        except Exception:
            pass
        return _norm_key(str(urls[0]).rstrip("/"))
    return "site_scope"


class CanonicalFindingIdentity(BaseModel):
    """Deterministic identity inputs — NEVER derived solely from finding title."""

    model_config = ConfigDict(frozen=True)

    rule_id: str
    root_cause_key: str
    page_scope: str
    observation_key: str
    canonical_finding_id: str


def compute_canonical_finding_identity(finding: Any) -> CanonicalFindingIdentity:
    """Compute a deterministic canonical finding ID from structural identity inputs.

    Inputs: ``(rule_id, root_cause_key, page_scope, observation_key)``.
    Title is intentionally NOT used as identity so similar titles for different
    defects remain distinct, and different titles for the same defect converge.
    """
    urls = _extract_urls(finding)
    raw_rule_id = (
        finding_value(finding, "rule_id", None)
        or finding_value(finding, "check_id", None)
        or ""
    )
    rule_id = _norm_key(raw_rule_id)

    raw_rc = (
        finding_value(finding, "root_cause_key", None)
        or finding_value(finding, "root_cause_id", None)
        or finding_value(finding, "deduplication_key", None)
        or finding_value(finding, "root_cause_category", None)
        or finding_value(finding, "root_cause", None)
        or ""
    )
    root_cause_key = _norm_key(raw_rc)

    page_scope = _infer_page_scope(finding, urls)

    raw_obs_key = (
        finding_value(finding, "observation_key", None)
        or finding_value(finding, "expected_condition", None)
        or finding_value(finding, "subcategory", None)
        or ""
    )
    observation_key = _norm_key(raw_obs_key)

    # If a finding has NONE of rule_id / root_cause_key / observation_key, keep it
    # anchored to its explicit finding_id or object identity rather than collapsing by title.
    if not (rule_id or root_cause_key or observation_key):
        explicit_fid = str(finding_value(finding, "finding_id", None) or finding_value(finding, "id", None) or "").strip()
        fallback_key = _norm_key(explicit_fid) if explicit_fid else f"unkeyed_{id(finding)}"
        rule_id = fallback_key

    payload = {
        "rule_id": rule_id,
        "root_cause_key": root_cause_key,
        "page_scope": page_scope,
        "observation_key": observation_key,
    }
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:12]
    return CanonicalFindingIdentity(
        rule_id=rule_id,
        root_cause_key=root_cause_key,
        page_scope=page_scope,
        observation_key=observation_key,
        canonical_finding_id=f"cf_{digest}",
    )


class CanonicalFindingRecord(BaseModel):
    """Standardized 17-field canonical finding structure across all pillars & reports."""

    canonical_finding_id: str
    rule_id: str
    pillar: str
    category: str
    observation: str
    expected_condition: Optional[str] = None
    root_cause_diagnosis: Optional[str] = None
    affected_urls: List[str] = Field(default_factory=list)
    affected_templates: List[str] = Field(default_factory=list)
    evidence_refs: List[str] = Field(default_factory=list)
    evidence_items: List[Dict[str, Any]] = Field(default_factory=list)
    severity: str = "MEDIUM"
    confidence: Optional[Any] = None
    verification_state: str = "UNVERIFIED"
    applicability: Optional[Dict[str, Any]] = None
    recommendation: str = ""
    ai_analysis_status: str = "NOT_RUN"
    limitations: List[str] = Field(default_factory=list)

    # Merge provenance fields
    source_agents: List[str] = Field(default_factory=list)
    original_observations: List[str] = Field(default_factory=list)
    sub_issues: List[str] = Field(default_factory=list)
    merged_finding_ids: List[str] = Field(default_factory=list)
    duplicate_count: int = 0


def _merge_unique_list(left: Sequence[Any], right: Sequence[Any]) -> List[Any]:
    out: List[Any] = []
    seen: set[str] = set()
    for item in list(left) + list(right):
        if item is None or item == "":
            continue
        key = json.dumps(item, sort_keys=True, default=str) if isinstance(item, (dict, list)) else str(item)
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def _extract_evidence_ids(finding: Any) -> List[str]:
    ids: List[str] = []
    for k in ("evidence_refs", "evidence_ids", "evidence_references"):
        ids.extend(_normalize_list(finding_value(finding, k, None)))
    for ev in (finding_value(finding, "evidence", None) or []):
        eid = ev.get("evidence_id") if isinstance(ev, dict) else getattr(ev, "evidence_id", None)
        if eid and str(eid).strip():
            ids.append(str(eid).strip())
    return list(dict.fromkeys(ids))


def to_canonical_finding_record(finding: Any) -> CanonicalFindingRecord:
    """Project any pillar finding (dict or Pydantic model) into the 17-field CanonicalFindingRecord."""
    from app.domain.evidence.serializer import serialize_evidence_list

    ident = compute_canonical_finding_identity(finding)
    urls = _extract_urls(finding)
    templates = _normalize_list(finding_value(finding, "affected_templates", None))
    ev_ids = _extract_evidence_ids(finding)
    raw_ev = (
        finding_value(finding, "evidence_items", None)
        or finding_value(finding, "evidence", None)
        or finding_value(finding, "evidence_ref_objects", None)
        or []
    )
    ev_items = serialize_evidence_list(raw_ev)

    raw_cat = finding_value(finding, "category", "GENERAL")
    cat_str = str(getattr(raw_cat, "value", raw_cat) or "GENERAL")

    obs = str(
        finding_value(finding, "observation", None)
        or finding_value(finding, "observed_result", None)
        or finding_value(finding, "description", None)
        or finding_value(finding, "title", None)
        or finding_value(finding, "finding", "")
        or ""
    ).strip()

    ai_text = finding_value(finding, "ai_analysis", None) or finding_value(finding, "ai_understanding", None)
    ai_status = str(finding_value(finding, "ai_analysis_status", "") or "").strip() or ("GENERATED" if ai_text else "NOT_RUN")

    ver_state = str(finding_value(finding, "verified_state", None) or finding_value(finding, "verification_state", None) or "").strip().upper()
    if not ver_state:
        ver_state = "UNVERIFIED"
    if not ev_ids and not ev_items and ver_state == "VERIFIED":
        ver_state = "UNSUPPORTED"

    agent = finding_value(finding, "agent_id", None) or finding_value(finding, "specialist", None)
    agents = _normalize_list(finding_value(finding, "source_agents", None))
    if agent and str(agent).strip() and str(agent).strip() not in agents:
        agents.append(str(agent).strip())

    orig_obs = _normalize_list(finding_value(finding, "original_observations", None))
    if obs and obs not in orig_obs:
        orig_obs.append(obs)

    sub_issues = _normalize_list(
        finding_value(finding, "sub_issues", None) or finding_value(finding, "sub_observations", None)
    )
    fid = str(finding_value(finding, "finding_id", None) or finding_value(finding, "id", "") or "").strip()
    merged_ids = _normalize_list(finding_value(finding, "merged_finding_ids", None))
    if fid and fid not in merged_ids:
        merged_ids.append(fid)

    return CanonicalFindingRecord(
        canonical_finding_id=ident.canonical_finding_id,
        rule_id=ident.rule_id,
        pillar=resolve_owning_chapter(finding),
        category=cat_str,
        observation=obs,
        expected_condition=finding_value(finding, "expected_condition", None),
        root_cause_diagnosis=(
            finding_value(finding, "root_cause_diagnosis", None)
            or finding_value(finding, "root_cause", None)
            or finding_value(finding, "detailed_diagnosis", None)
        ),
        affected_urls=urls,
        affected_templates=templates,
        evidence_refs=ev_ids,
        evidence_items=ev_items,
        severity=compute_canonical_severity(finding),
        confidence=finding_value(finding, "confidence", None),
        verification_state=ver_state,
        applicability=finding_value(finding, "applicability", None) if isinstance(finding_value(finding, "applicability", None), dict) else None,
        recommendation=str(
            finding_value(finding, "recommendation", None)
            or finding_value(finding, "recommended_action", None)
            or finding_value(finding, "how_to_fix", "")
            or ""
        ).strip(),
        ai_analysis_status=ai_status,
        limitations=_normalize_list(finding_value(finding, "limitations", None)),
        source_agents=agents,
        original_observations=orig_obs,
        sub_issues=sub_issues,
        merged_finding_ids=merged_ids,
        duplicate_count=int(finding_value(finding, "duplicate_count", 0) or 0),
    )


def _merge_finding_into_canonical(canonical: Any, incoming: Any) -> Any:
    """Losslessly merge *incoming* into *canonical* without dropping evidence, URLs, agents, or sub-issues."""
    # 1. Reconcile severity using documented rank (highest wins)
    cur_sev = compute_canonical_severity(canonical)
    inc_sev = compute_canonical_severity(incoming)
    if _SEVERITY_RANK.get(inc_sev, 0) > _SEVERITY_RANK.get(cur_sev, 0):
        _set_finding_value(canonical, "severity", finding_value(incoming, "severity", inc_sev))

    # 2. Merge affected URLs & templates
    merged_urls = _merge_unique_list(_extract_urls(canonical), _extract_urls(incoming))
    if merged_urls:
        _set_finding_value(canonical, "affected_urls", merged_urls)
    merged_tpls = _merge_unique_list(
        _normalize_list(finding_value(canonical, "affected_templates", None)),
        _normalize_list(finding_value(incoming, "affected_templates", None)),
    )
    if merged_tpls:
        _set_finding_value(canonical, "affected_templates", merged_tpls)

    # 3. Preserve BOTH evidence sets (evidence objects, evidence_items, evidence_refs, evidence_ids)
    for ev_field in ("evidence", "evidence_items", "evidence_ref_objects"):
        left = finding_value(canonical, ev_field, None) or []
        right = finding_value(incoming, ev_field, None) or []
        if isinstance(left, list) or isinstance(right, list):
            merged_ev = _merge_unique_list(
                left if isinstance(left, list) else [],
                right if isinstance(right, list) else [],
            )
            if merged_ev:
                _set_finding_value(canonical, ev_field, merged_ev)

    merged_ev_ids = _merge_unique_list(_extract_evidence_ids(canonical), _extract_evidence_ids(incoming))
    if merged_ev_ids:
        _set_finding_value(canonical, "evidence_ids", merged_ev_ids)
        _set_finding_value(canonical, "evidence_refs", merged_ev_ids)

    # 4. Preserve original observations from all agents
    c_obs = str(finding_value(canonical, "description", None) or finding_value(canonical, "observation", None) or finding_value(canonical, "title", "") or "").strip()
    i_obs = str(finding_value(incoming, "description", None) or finding_value(incoming, "observation", None) or finding_value(incoming, "title", "") or "").strip()
    orig_obs = _merge_unique_list(
        _normalize_list(finding_value(canonical, "original_observations", None)) + ([c_obs] if c_obs else []),
        _normalize_list(finding_value(incoming, "original_observations", None)) + ([i_obs] if i_obs else []),
    )
    if orig_obs:
        _set_finding_value(canonical, "original_observations", orig_obs)

    # 5. Retain source-agent references
    c_agent = finding_value(canonical, "agent_id", None) or finding_value(canonical, "specialist", None)
    i_agent = finding_value(incoming, "agent_id", None) or finding_value(incoming, "specialist", None)
    merged_agents = _merge_unique_list(
        _normalize_list(finding_value(canonical, "source_agents", None)) + ([str(c_agent).strip()] if c_agent else []),
        _normalize_list(finding_value(incoming, "source_agents", None)) + ([str(i_agent).strip()] if i_agent else []),
    )
    if merged_agents:
        _set_finding_value(canonical, "source_agents", merged_agents)

    # 6. Preserve distinct sub-issues / sub-observations
    merged_subs = _merge_unique_list(
        _normalize_list(finding_value(canonical, "sub_issues", None))
        + _normalize_list(finding_value(canonical, "sub_observations", None)),
        _normalize_list(finding_value(incoming, "sub_issues", None))
        + _normalize_list(finding_value(incoming, "sub_observations", None)),
    )
    if merged_subs:
        _set_finding_value(canonical, "sub_issues", merged_subs)
        _set_finding_value(canonical, "sub_observations", merged_subs)

    # 7. Track merged finding IDs & duplicate count
    c_fid = str(finding_value(canonical, "finding_id", None) or finding_value(canonical, "id", "") or "").strip()
    i_fid = str(finding_value(incoming, "finding_id", None) or finding_value(incoming, "id", "") or "").strip()
    merged_fids = _merge_unique_list(
        _normalize_list(finding_value(canonical, "merged_finding_ids", None)) + ([c_fid] if c_fid else []),
        _normalize_list(finding_value(incoming, "merged_finding_ids", None)) + ([i_fid] if i_fid else []),
    )
    if merged_fids:
        _set_finding_value(canonical, "merged_finding_ids", merged_fids)

    dup_cnt = int(finding_value(canonical, "duplicate_count", 0) or 0) + 1
    _set_finding_value(canonical, "duplicate_count", dup_cnt)

    # 8. Merge limitations safely
    merged_lims = _merge_unique_list(
        _normalize_list(finding_value(canonical, "limitations", None)),
        _normalize_list(finding_value(incoming, "limitations", None)),
    )
    if merged_lims:
        _set_finding_value(canonical, "limitations", merged_lims)

    return canonical


def canonicalize_report_findings(report: Any) -> list[Any]:
    """Return one canonical merged record per underlying defect identity.

    Uses deterministic structural identity ``(rule_id, root_cause_key, page_scope, observation_key)``
    rather than title-only matching, and losslessly merges duplicate discoveries so no
    evidence, affected URL, agent reference, observation, or sub-issue is ever lost.
    """
    raw = list(report) if isinstance(report, (list, tuple)) else list(getattr(report, "findings", []) or [])
    by_canonical_id: Dict[str, Any] = {}
    by_explicit_id: Dict[str, str] = {}
    ordered_keys: List[str] = []

    for finding in raw:
        entry = deepcopy(finding) if isinstance(finding, dict) else finding
        ident = compute_canonical_finding_identity(entry)
        cid = ident.canonical_finding_id
        explicit_fid = str(finding_value(entry, "finding_id", finding_value(entry, "id", "")) or "").strip()

        _set_finding_value(entry, "canonical_finding_id", cid)

        # Match by canonical identity OR identical non-empty explicit finding_id
        target_key: Optional[str] = None
        if cid in by_canonical_id:
            target_key = cid
        elif explicit_fid and explicit_fid in by_explicit_id:
            target_key = by_explicit_id[explicit_fid]

        if target_key is None:
            by_canonical_id[cid] = entry
            ordered_keys.append(cid)
            if explicit_fid:
                by_explicit_id[explicit_fid] = cid
        else:
            by_canonical_id[target_key] = _merge_finding_into_canonical(by_canonical_id[target_key], entry)
            if explicit_fid and explicit_fid not in by_explicit_id:
                by_explicit_id[explicit_fid] = target_key

    return [by_canonical_id[k] for k in ordered_keys]


def summarize_finding_severities(findings: Any) -> dict[str, int]:
    """Single canonical severity counter over deduplicated findings."""
    dummy = type("_Rep", (), {"findings": list(findings or [])})()
    deduped = canonicalize_report_findings(dummy)
    counts = {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0, "LOW": 0, "INFO": 0}
    for f in deduped:
        if bool(finding_value(f, "held_from_executive", False)):
            continue
        sev = compute_canonical_severity(f)
        counts[sev] = counts.get(sev, 0) + 1
    total = sum(counts.values())
    return {
        **counts,
        "total": total,
        "high_or_critical": counts["CRITICAL"] + counts["HIGH"],
    }


def compute_canonical_severity(finding: Any) -> str:
    """Single deterministic severity normalizer used across all 6 PDFs."""
    raw = finding_value(finding, "severity", "MEDIUM")
    text = str(getattr(raw, "value", raw) or "MEDIUM").strip().upper()
    if "CRIT" in text or text == "P0":
        return "CRITICAL"
    if "HIGH" in text or text == "P1":
        return "HIGH"
    if "MED" in text or text == "P2" or "MOD" in text:
        return "MEDIUM"
    if "LOW" in text or text == "P3":
        return "LOW"
    return "INFO"


def compute_canonical_effort(finding: Any) -> str:
    """Single deterministic effort labeler used across all 6 PDFs."""
    raw_est = finding_value(finding, "estimated_effort", None)
    if isinstance(raw_est, str) and raw_est.strip():
        low = raw_est.strip().lower()
        if any(k in low for k in ("high", "large", "day", "week")):
            return "High"
        if any(k in low for k in ("med", "moderate", "2-4", "3 hour", "4 hour")):
            return "Medium"
        if any(k in low for k in ("low", "small", "quick", "min", "1 hour", "< 2")):
            return "Low"
    raw_num = finding_value(finding, "effort", 5)
    try:
        score = float(raw_num)
    except (TypeError, ValueError):
        return "Medium"
    if score <= 3:
        return "Low"
    if score <= 6:
        return "Medium"
    return "High"


def resolve_owning_chapter(finding: Any) -> str:
    """Assign each finding to exactly one owning chapter: seo | geo | aeo | cro | crawl."""
    existing = str(finding_value(finding, "owning_chapter", "") or "").strip().lower()
    if existing in {"seo", "geo", "aeo", "cro", "crawl"}:
        return existing

    rule_id = str(finding_value(finding, "rule_id", "") or "").upper()
    cat = str(getattr(finding_value(finding, "category", ""), "value", finding_value(finding, "category", "")) or "").upper()
    title = str(finding_value(finding, "title", "") or "").lower()

    if any(k in rule_id for k in ("TTFB", "STATUS_4XX", "CLICK_DEPTH", "ORPHAN", "REDIRECT", "ROBOTS", "SITEMAP")):
        return "crawl"
    if any(k in cat for k in ("AEO", "ANSWER_ENGINE")):
        return "aeo"
    if any(k in cat for k in ("GEO", "SCHEMA", "AI_VISIBILITY", "ENTITY")) or "SCHEMA" in rule_id or "json-ld" in title:
        return "geo"
    if any(k in cat for k in ("CRO", "UX", "ACCESSIBILITY", "WCAG", "CONVERSION", "CTA", "FORM")) or "WCAG" in rule_id or "CTA" in rule_id:
        return "cro"
    if any(k in title for k in ("ttfb", "orphan", "click depth", "crawl", "redirect", "404", "5xx")):
        return "crawl"
    return "seo"


CONNECTOR_VERDICT_RULES: list[tuple[tuple[str, ...], str, str, str]] = [
    (
        ("ttfb", "cls", "lcp", "inp", "cwv", "image", "dimension", "speed", "performance"),
        "YES",
        "PageSpeed/CrUX",
        "Fix is verifiable in lab/re-crawl; real-user Core Web Vitals gain requires PageSpeed/CrUX.",
    ),
    (
        ("title", "meta", "h1", "canonical", "sitemap", "orphan", "depth", "index"),
        "PARTIAL",
        "Search Console",
        "DOM/HTTP fix is verifiable on re-crawl; ranking, indexation, and CTR impact require Search Console.",
    ),
    (
        ("cta", "form", "wcag", "accessibility", "cro", "ux", "conversion", "funnel", "revenue"),
        "CANNOT CONFIRM",
        "GA4",
        "DOM fix is checkable on re-crawl; conversion and revenue impact cannot be confirmed without GA4.",
    ),
    (
        ("backlink", "authority", "link equity", "redirect"),
        "PARTIAL",
        "Backlinks",
        "HTTP status and redirect path are verifiable; external link-equity impact requires a Backlinks connector.",
    ),
    (
        ("aeo", "geo", "schema", "json-ld", "citation", "ai visibility", "llm", "bot"),
        "CANNOT CONFIRM",
        "Live AI/AEO",
        "Markup/readiness fix is verifiable on re-crawl; live AI citation and visibility lift require Live AI/AEO.",
    ),
    (
        ("nap", "local", "gbp", "bing", "phone", "address"),
        "CANNOT CONFIRM",
        "GBP/Bing",
        "On-page NAP fix is verifiable; local pack and Bing indexing effects require GBP/Bing connectors.",
    ),
]


def resolve_connector_verdict(
    finding: Any,
    active_connectors: set[str] | list[str] | None = None,
) -> dict[str, Any]:
    """Compute the deterministic connector verdict line for Block 5 of the finding card."""
    existing = finding_value(finding, "connector_effect", None)
    if isinstance(existing, dict) and existing.get("resolves_issue") and existing.get("why"):
        return existing

    active_norm = {str(c).strip().lower() for c in (active_connectors or []) if c}
    blob = " ".join([
        str(finding_value(finding, "rule_id", "") or ""),
        str(finding_value(finding, "title", "") or ""),
        str(getattr(finding_value(finding, "category", ""), "value", finding_value(finding, "category", "")) or ""),
    ]).lower()

    for keywords, default_verdict, connector_name, why in CONNECTOR_VERDICT_RULES:
        if any(k in blob for k in keywords):
            is_connected = connector_name.lower() in active_norm
            if is_connected:
                return {
                    "resolves_issue": "YES",
                    "needs_connector": None,
                    "why": f"Fix is DOM/HTTP verifiable and {connector_name} is connected for post-fix telemetry.",
                }
            return {
                "resolves_issue": default_verdict,
                "needs_connector": connector_name,
                "why": why,
            }

    return {
        "resolves_issue": "PARTIAL",
        "needs_connector": "Search Console",
        "why": "Technical fix is verifiable by re-crawl; downstream search/user impact requires connected telemetry.",
    }


def is_passed_check(finding: Any) -> bool:
    """Return True when a record represents a passed check rather than a defect."""
    status = str(getattr(finding_value(finding, "status", ""), "value", finding_value(finding, "status", "")) or "").upper()
    cls = str(getattr(finding_value(finding, "classification", ""), "value", finding_value(finding, "classification", "")) or "").upper()
    title = str(finding_value(finding, "title", "") or "").lower()
    if status in {"PASS", "PASSED", "CLEAN"} or cls in {"PASS", "PASSED", "PASSED_CHECK"}:
        return True
    if title.startswith(("passed:", "pass:", "[pass]")):
        return True
    return False


def normalize_canonical_findings(
    report: Any,
    active_connectors: set[str] | list[str] | None = None,
) -> list[Any]:
    """Return deduplicated defect-only findings with frozen canonical chapter, severity, effort & connector verdict."""
    raw_canonical = canonicalize_report_findings(report)
    normalized: list[Any] = []
    for f in raw_canonical:
        if is_passed_check(f):
            continue
        owner_ch = resolve_owning_chapter(f)
        sev = compute_canonical_severity(f)
        eff = compute_canonical_effort(f)
        verdict = resolve_connector_verdict(f, active_connectors=active_connectors)
        _set_finding_value(f, "owning_chapter", owner_ch)
        _set_finding_value(f, "estimated_effort", eff)
        _set_finding_value(f, "connector_effect", verdict)
        if not finding_value(f, "algo_trace", None):
            rule_id = str(finding_value(f, "rule_id", "") or finding_value(f, "finding_id", "RULE"))
            obs = finding_value(f, "observed_value", None) or finding_value(f, "observed_result", None) or finding_value(f, "title", "Defect observed")
            _set_finding_value(f, "algo_trace", [{
                "rule_id": rule_id,
                "input": str(finding_value(f, "evidence_subtype", "DOM/HTTP") or "DOM/HTTP"),
                "threshold": str(finding_value(f, "expected_condition", "Must satisfy audit policy") or "Must satisfy audit policy"),
                "observed": str(obs)[:120],
                "status": "FAIL",
            }])
        if isinstance(f, dict):
            f["severity"] = sev
        normalized.append(f)
    return normalized


def partition_findings_for_chapter(
    canonical_findings: list[Any],
    chapter_id: str,
) -> tuple[list[Any], list[Any]]:
    """Split canonical findings into (owned_by_this_chapter, cross_references_from_other_chapters)."""
    target = (chapter_id or "").strip().lower()
    owned: list[Any] = []
    cross_refs: list[Any] = []
    for f in canonical_findings:
        owner = resolve_owning_chapter(f)
        if owner == target:
            owned.append(f)
        else:
            cross_refs.append(f)
    return owned, cross_refs


def chapter_has_defects(owned_findings: list[Any]) -> bool:
    """Single computed guard for 'no defects' banners — can never be hardcoded."""
    return len(owned_findings or []) > 0


class CanonicalReportCounts(BaseModel):
    """Single reconciled count ledger shared across executive summary, pillar books, and complete audit."""

    model_config = ConfigDict(frozen=True)

    critical: int = 0
    high: int = 0
    medium: int = 0
    low: int = 0
    info: int = 0
    total_findings: int = 0
    passed_checks: int = 0
    failed_checks: int = 0
    unmeasured_checks: int = 0
    skipped_checks: int = 0
    applicable_checks: int = 0
    executed_checks: int = 0
    affected_pages: int = 0
    evidence_references: int = 0


def compute_canonical_report_counts(
    report: Any,
    *,
    chapter_ledgers: Optional[Sequence[Any]] = None,
) -> CanonicalReportCounts:
    """Reconcile all severity, check, affected-page, and evidence counts from the canonical registry."""
    deduped = canonicalize_report_findings(report)
    sev_counts = {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0, "LOW": 0, "INFO": 0}
    affected_urls: set[str] = set()
    ev_refs: set[str] = set()

    for f in deduped:
        if bool(finding_value(f, "held_from_executive", False)) or is_passed_check(f):
            continue
        sev = compute_canonical_severity(f)
        sev_counts[sev] = sev_counts.get(sev, 0) + 1
        for u in _extract_urls(f):
            affected_urls.add(u.rstrip("/").casefold())
        for eid in _extract_evidence_ids(f):
            ev_refs.add(eid)

    ledgers = list(chapter_ledgers or [])
    if not ledgers and not isinstance(report, (list, tuple)):
        ledgers = list(getattr(report, "chapter_ledgers", None) or [])

    passed = failed = unmeasured = skipped = applicable = executed = 0
    for led in ledgers:
        passed += int(finding_value(led, "passed_checks", 0) or 0)
        failed += int(finding_value(led, "failed_checks", 0) or 0)
        unmeasured += int(finding_value(led, "unmeasured_checks", 0) or 0)
        skipped += int(finding_value(led, "skipped_checks", 0) or 0)
        applicable += int(finding_value(led, "applicable_checks", 0) or 0)
        executed += int(finding_value(led, "executed_checks", 0) or 0)

    total = sum(sev_counts.values())
    return CanonicalReportCounts(
        critical=sev_counts["CRITICAL"],
        high=sev_counts["HIGH"],
        medium=sev_counts["MEDIUM"],
        low=sev_counts["LOW"],
        info=sev_counts["INFO"],
        total_findings=total,
        passed_checks=passed,
        failed_checks=failed,
        unmeasured_checks=unmeasured,
        skipped_checks=skipped,
        applicable_checks=applicable,
        executed_checks=executed,
        affected_pages=len(affected_urls),
        evidence_references=len(ev_refs),
    )
