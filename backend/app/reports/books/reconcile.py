"""Publication-time semantic reconciliation for the audit books (blueprint G-02/G-03/G-06/G-11).

The books print canonical data (findings, scorecard, form inventory) next to text written
by AI agents. When the two disagree the book contradicts itself on the same page, e.g. an
executive brief saying "0 verified findings, 0 critical, 0 high" beside a scorecard with five
high-severity defects, or a CRO finding saying "no lead-capture form" above a table listing
``contact-form``.

These checks are deterministic. Canonical data always wins: contradicting prose is
replaced by the deterministic summary, and a contradicted finding is withheld from the
register. Every intervention is recorded so the book can disclose it (Appendix J).
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

# Internal pipeline vocabulary that must never reach a customer-facing page.
_LEAKAGE = re.compile(
    r"cited_finding_ids|evidence pack|post-critic|findings registry|scorecard_vars|\{\{|\}\}|"
    r"NOT_MEASURED|placeholder|finding IDs? (?:exist|remain)|until .{0,40} (?:are|is) supplied",
    re.I,
)

_NUM = r"(\d{1,4})"
_FINDINGS_CLAIM = re.compile(_NUM + r"\s+(verified\s+|validated\s+|confirmed\s+|observed\s+|unverified\s+)?findings?\b", re.I)
_SEVERITY_CLAIM = re.compile(
    _NUM + r"\s+(critical|high|medium|low)(?:[-\s]severity)?\b"
    r"(?=\s*(?:,|;|\.|$|and\b|or\b|severity|findings?|issues?|items?|defects?|blockers?))",
    re.I,
)
_PAGES_CLAIM = re.compile(_NUM + r"\s+(?:sampled\s+|inspected\s+|crawled\s+|audited\s+)?(?:page|url)(?:\(s\)|s)?\b", re.I)


def _sev(f: Any) -> str:
    return str(getattr(f, "severity", "") or "").upper()


def scope_counts(findings: Sequence[Any], pillar: Optional[str]) -> Dict[str, Set[int]]:
    """Acceptable values for each count claim in a book's scope.

    A pillar book may legitimately count only the findings it owns, or owned plus findings
    linked from other pillars, so both values are accepted. Anything else is a contradiction.
    """
    if pillar:
        owned = [f for f in findings if getattr(f, "pillar", "") == pillar]
        linked = [f for f in findings if getattr(f, "pillar", "") == pillar or pillar in (getattr(f, "pillars", ()) or ())]
        scopes = [owned, linked]
    else:
        scopes = [list(findings)]
    out: Dict[str, Set[int]] = {"findings": set(), "verified": set(), "unverified": set()}
    for sev in ("CRITICAL", "HIGH", "MEDIUM", "LOW"):
        out[sev] = set()
    for sc in scopes:
        out["findings"].add(len(sc))
        n_ver = sum(1 for f in sc if str(getattr(f, "evidence_state", "")) == "VERIFIED")
        out["verified"].add(n_ver)
        out["unverified"].add(len(sc) - n_ver)
        for sev in ("CRITICAL", "HIGH", "MEDIUM", "LOW"):
            out[sev].add(sum(1 for f in sc if _sev(f) == sev))
    return out


def narrative_contradictions(
    text: str,
    findings: Sequence[Any],
    pillar: Optional[str],
    pages_inspected: int,
    urls_discovered: int = 0,
) -> List[str]:
    """Return human-readable reasons the narrative contradicts canonical data (empty = consistent)."""
    if not text:
        return []
    reasons: List[str] = []
    m = _LEAKAGE.search(text)
    if m:
        reasons.append(f"contains internal pipeline wording (“{m.group(0)}”)")
    allowed = scope_counts(findings, pillar)
    for m in _FINDINGS_CLAIM.finditer(text):
        n = int(m.group(1))
        qual = (m.group(2) or "").strip().lower()
        # "verified"/"confirmed" means independently corroborated; everything else is the register total.
        key = "verified" if qual in ("verified", "confirmed") else ("unverified" if qual == "unverified" else "findings")
        if n not in allowed[key]:
            label = f"{qual} finding(s)" if qual else "finding(s)"
            reasons.append(f"states {n} {label}; canonical count is {sorted(allowed[key])}")
    for m in _SEVERITY_CLAIM.finditer(text):
        n, sev = int(m.group(1)), m.group(2).upper()
        if n not in allowed[sev]:
            reasons.append(f"states {n} {sev.lower()}; canonical count is {sorted(allowed[sev])}")
    if pages_inspected:
        ok_pages = {pages_inspected, urls_discovered} - {0}
        for m in _PAGES_CLAIM.finditer(text):
            n = int(m.group(1))
            if n not in ok_pages:
                reasons.append(f"states {n} page(s); {pages_inspected} were inspected")
    # De-duplicate while keeping order.
    return list(dict.fromkeys(reasons))


# --------------------------------------------------------------------------- #
# Form presence vs "no form" claims (G-06)
# --------------------------------------------------------------------------- #

_NO_FORM_CLAIM = re.compile(
    r"\bno\s+(?:[\w-]+\s*,\s*|or\s+|and\s+)*(?:lead[- ]capture|contact|registration|enquiry|inquiry|quote|booking|demo|sign[- ]?up)\b"
    r"[^.]{0,160}?\bforms?\b",
    re.I,
)
_NON_LEAD_FORM = re.compile(r"filter|search|sort|facet|cart|coupon|login|log-in|signin|sign-in|password", re.I)
_LEAD_INPUT_TYPES = {"email", "tel", "textarea", "text"}


def lead_capable_forms(report: Any, getter) -> List[Dict[str, Any]]:
    """Forms in the DOM inventory that can plausibly capture a lead.

    This establishes *presence* only. Visibility, functionality and successful submission
    are separate measurements and are not implied here.
    """
    fa = getter(report, "form_audit") or {}
    out: List[Dict[str, Any]] = []
    seen: Set[Tuple[str, str]] = set()
    for fm in getter(fa, "forms", []) or []:
        fid = str(getter(fm, "form_id") or getter(fm, "form_action") or "unnamed")
        label = f"{fid} {getter(fm, 'submit_button_text') or ''}"
        if _NON_LEAD_FORM.search(label):
            continue
        n_inputs = int(getter(fm, "input_count", 0) or 0)
        types = {str(t).lower() for t in (getter(fm, "input_types", []) or [])}
        if n_inputs < 2 and not (types & {"email", "tel", "textarea"}):
            continue
        if types and not (types & _LEAD_INPUT_TYPES):
            continue
        url = str(getter(fm, "page_url") or "")
        key = (fid, url)
        if key in seen:
            continue
        seen.add(key)
        out.append({"form_id": fid, "url": url, "inputs": n_inputs,
                    "submit": str(getter(fm, "submit_button_text") or ""),
                    "submission_tested": bool(getter(fm, "submission_tested", False) or getter(fm, "interaction_tested", False))})
    return out


def reconcile_form_claims(findings: Iterable[Any], report: Any, getter, url_path) -> Tuple[List[Any], List[Any], List[str]]:
    """Withhold findings that claim no lead-capture form exists when the DOM inventory shows one.

    Returns (kept, withheld, notes).
    """
    forms = lead_capable_forms(report, getter)
    kept: List[Any] = []
    withheld: List[Any] = []
    notes: List[str] = []
    for f in findings:
        title = f"{getattr(f, 'title', '')} {getattr(f, 'problem', '')}"
        if forms and _NO_FORM_CLAIM.search(title):
            withheld.append(f)
            ids = sorted({x["form_id"] for x in forms})
            pages = sorted({url_path(x["url"]) for x in forms if x["url"]})
            tested = any(x["submission_tested"] for x in forms)
            notes.append(
                f"Withheld “{getattr(f, 'title', '')[:110]}”: contradicted by the form inventory, which detected "
                f"{len(ids)} lead-capable form(s) ({', '.join(ids[:4])}) on {len(pages) or 'the sampled'} URL(s)"
                f"{' (' + ', '.join(pages[:4]) + ')' if pages else ''}. Form presence is established; "
                + ("submission was tested separately." if tested else
                   "visibility, functionality and successful submission were not tested in this run and remain unmeasured.")
            )
            continue
        kept.append(f)
    return kept, withheld, notes
