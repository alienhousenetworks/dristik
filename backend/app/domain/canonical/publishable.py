"""The one publishable finding set and the one set of counters.

Before this module a run had six differently-filtered finding lists (``report.findings``,
``canonicalize_report_findings``, ``verified_findings_for_reporting``, ``BookData.findings``,
``IssueRegister.issues`` and the SEO book renderer). The narrator wrote its numbers from one
list and the books printed another, which produced "0 verified findings" next to a
register of 21 findings (RUN_43B3727E, blueprint G-02/G-03).

Every deliverable now counts and cites from ``publishable_findings``. Consumers filter by
``evidence_state`` / ``owner`` only. They never re-derive the set.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

from app.domain.canonical.ownership import PILLARS, owner_pillar
from app.domain.canonical.states import (
    EVIDENCE_LABELS,
    PUBLISHABLE_STATES,
    EvidenceState,
    LifecycleState,
    evidence_ids_of,
    resolve_evidence_state,
    resolve_lifecycle_state,
)

SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW")


def _g(o: Any, k: str, d: Any = None) -> Any:
    if o is None:
        return d
    if isinstance(o, dict):
        return o.get(k, d)
    return getattr(o, k, d)


def _sev(f: Any) -> str:
    v = _g(f, "severity", "")
    return str(getattr(v, "value", v) or "").upper()


# --------------------------------------------------------------------------- #
# Scope (G-10): site-level checks are not "1 of 5 URLs"
# --------------------------------------------------------------------------- #

_SITE_SCOPE = re.compile(
    r"robots\.txt|sitemap|llms(?:-full)?\.txt|\bhsts\b|strict-transport|content-security-policy|\bcsp\b|"
    r"security header|redirect consolidation|host\s*/\s*protocol|www vs|http to https|tls|certificate|"
    r"domain-wide|site-wide crawler policy|ai crawler policy",
    re.I,
)


def finding_scope(finding: Any) -> str:
    """'site' | 'template' | 'url'."""
    explicit = str(getattr(_g(finding, "scope"), "value", _g(finding, "scope")) or "").lower()
    ev_scope = str(_g(finding, "evidence_scope") or _g(finding, "scope_status") or "").upper()
    if explicit in {"site", "domain", "site_wide", "domain_wide"} or ev_scope in {"DOMAIN_WIDE", "SITE_SCOPE", "SITE"}:
        return "site"
    text = f"{_g(finding, 'title', '')} {_g(finding, 'rule_id', '')} {_g(finding, 'subcategory', '')}"
    if _SITE_SCOPE.search(text):
        return "site"
    if _g(finding, "affected_templates"):
        return "template"
    return "url"


# --------------------------------------------------------------------------- #
# Publishable findings
# --------------------------------------------------------------------------- #


@dataclass
class PublishableFinding:
    raw: Any
    finding_id: str
    owner: str
    linked: Tuple[str, ...]
    severity: str
    evidence_state: EvidenceState
    lifecycle_state: LifecycleState
    scope: str
    affected_urls: List[str] = field(default_factory=list)
    evidence_ids: Set[str] = field(default_factory=set)

    @property
    def evidence_label(self) -> str:
        return EVIDENCE_LABELS[self.evidence_state]

    @property
    def is_verified(self) -> bool:
        return self.evidence_state == EvidenceState.VERIFIED

    def __getattr__(self, item: str) -> Any:
        # Transparent access to the underlying record (title, category, description…).
        if item == "raw" or item.startswith("__"):
            raise AttributeError(item)
        raw = self.__dict__.get("raw")
        if isinstance(raw, dict):
            return raw.get(item)
        return getattr(raw, item, None)


@dataclass
class Exclusion:
    finding_id: str
    title: str
    reason: str


def _report_audit_id(report: Any) -> Optional[str]:
    for k in ("analysis_id", "audit_id", "audit_run_id", "report_id"):
        v = _g(report, k)
        if v and str(v).strip():
            return str(v).strip()
    return None


def _known_evidence_ids(report: Any) -> Optional[Set[str]]:
    ledger = _g(report, "evidence_ledger")
    if not ledger:
        return None
    if isinstance(ledger, dict):
        return {str(k).strip() for k in ledger.keys()}
    ids: Set[str] = set()
    for ev in ledger:
        eid = _g(ev, "evidence_id") or _g(ev, "id")
        if eid:
            ids.add(str(eid).strip())
    return ids or None


def publishable_findings(
    report: Any, *, with_exclusions: bool = False
) -> Any:
    """Every finding that may appear in a deliverable, each with its resolved state.

    Excluded (and reported when ``with_exclusions``): passed checks, INFO observations,
    CONTRADICTED / UNMEASURED / DATA_UNAVAILABLE records, and findings owned by another audit.
    """
    from app.report_finding_registry import canonicalize_report_findings, is_passed_check

    raw = list(_g(report, "findings", None) or []) if not isinstance(report, (list, tuple)) else list(report)
    deduped = canonicalize_report_findings(raw)
    audit_id = _report_audit_id(report) if not isinstance(report, (list, tuple)) else None
    known = _known_evidence_ids(report) if not isinstance(report, (list, tuple)) else None

    out: List[PublishableFinding] = []
    excluded: List[Exclusion] = []
    for f in deduped:
        fid = str(_g(f, "finding_id") or _g(f, "canonical_finding_id") or "").strip()
        title = str(_g(f, "title") or "")[:140]
        sev = _sev(f)
        if is_passed_check(f):
            continue
        if sev not in SEVERITIES:
            continue  # INFO observations are positioning notes, not defects
        f_audit = _g(f, "audit_id") or _g(f, "audit_run_id")
        if audit_id and f_audit and str(f_audit).strip() != audit_id:
            excluded.append(Exclusion(fid, title, "belongs to a different audit run"))
            continue
        state = resolve_evidence_state(f, known)
        if state not in PUBLISHABLE_STATES:
            excluded.append(Exclusion(fid, title, f"evidence state {state.value}"))
            continue
        owner, linked = owner_pillar(f)
        urls = [str(u) for u in (_g(f, "affected_urls") or []) if u]
        out.append(PublishableFinding(
            raw=f, finding_id=fid, owner=owner, linked=linked, severity=sev,
            evidence_state=state, lifecycle_state=resolve_lifecycle_state(f),
            scope=finding_scope(f), affected_urls=urls, evidence_ids=evidence_ids_of(f),
        ))
    rank = {s: i for i, s in enumerate(SEVERITIES)}
    out.sort(key=lambda p: (rank.get(p.severity, 9), p.finding_id))
    return (out, excluded) if with_exclusions else out


# --------------------------------------------------------------------------- #
# Counters (G-05 / G-09): one definition, one label, everywhere
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class CanonicalCounts:
    """Each counter has exactly one meaning. Labels in deliverables must match these names.

    findings          unique publishable defects (deduplicated)
    verified_findings findings whose evidence_state is VERIFIED (independent corroboration)
    observed_findings findings directly observed from a single source (OBSERVED)
    affected_urls     distinct URLs referenced by findings (site-scope findings excluded)
    site_scope        findings that apply to the whole domain (robots, headers, redirects)
    evidence_records  distinct evidence IDs referenced by findings
    pages_inspected   URLs actually fetched and analysed
    urls_discovered   URLs known to exist (>= pages_inspected)
    """

    findings: int
    verified_findings: int
    observed_findings: int
    by_severity: Dict[str, int]
    by_owner: Dict[str, int]
    by_state: Dict[str, int]
    affected_urls: int
    site_scope: int
    evidence_records: int
    pages_inspected: int
    urls_discovered: int
    excluded: int

    def owner_severity(self, pillar: str, items: List[PublishableFinding]) -> Dict[str, int]:
        return {s: sum(1 for p in items if p.owner == pillar and p.severity == s) for s in SEVERITIES}


def _pages(report: Any) -> Tuple[int, int]:
    manifest = _g(report, "crawl_manifest")
    pages = list(_g(manifest, "pages") or _g(report, "page_reports") or [])
    inspected = len(pages)
    discovered = int(_g(manifest, "total_pages_discovered", 0) or _g(report, "discovered_urls_count", 0) or 0)
    return inspected, max(discovered, inspected)


def canonical_counts(report: Any, items: Optional[List[PublishableFinding]] = None) -> CanonicalCounts:
    excluded: List[Exclusion] = []
    if items is None:
        items, excluded = publishable_findings(report, with_exclusions=True)
    urls: Set[str] = set()
    ev: Set[str] = set()
    for p in items:
        if p.scope != "site":
            urls.update(u.rstrip("/").casefold() for u in p.affected_urls)
        ev.update(p.evidence_ids)
    inspected, discovered = _pages(report)
    return CanonicalCounts(
        findings=len(items),
        verified_findings=sum(1 for p in items if p.evidence_state == EvidenceState.VERIFIED),
        observed_findings=sum(1 for p in items if p.evidence_state == EvidenceState.OBSERVED),
        by_severity={s: sum(1 for p in items if p.severity == s) for s in SEVERITIES},
        by_owner={pl: sum(1 for p in items if p.owner == pl) for pl in PILLARS},
        by_state={st.value: sum(1 for p in items if p.evidence_state == st) for st in EvidenceState},
        affected_urls=len(urls),
        site_scope=sum(1 for p in items if p.scope == "site"),
        evidence_records=len(ev),
        pages_inspected=inspected,
        urls_discovered=discovered,
        excluded=len(excluded),
    )
