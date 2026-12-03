"""Deterministic claim-vs-measurement checks (Phase 3, blueprint §2.4 / G-06 generalised).

Agents, LLM interpreters included, often state that something is ABSENT ("no lead-capture
form", "robots.txt missing", "no structured data"). The crawler and analysers measure most
of those things directly. This module compares each absence claim with the matching
measured inventory:

  inventory shows the thing is present  -> finding CONTRADICTED (not published)
  inventory explicitly shows it absent  -> finding VERIFIED by code_check
  no trustworthy measurement             -> finding left unchanged

"Explicitly absent" never comes from a defaulted boolean. ``hsts_enabled=False`` or
``robots_txt_found=False`` can mean "not checked", so absence is only corroborated by a
tri-state probe, a populated inventory, or per-page HTML observations.

This is the first path in the system that produces VERIFIED from an independent
deterministic source, as the blueprint requires.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from app.crawl.probe_status import llms_status, robots_status


def _g(o: Any, k: str, d: Any = None) -> Any:
    if o is None:
        return d
    if isinstance(o, dict):
        return o.get(k, d)
    return getattr(o, k, d)


# A check returns (present, detail). present=None means no trustworthy measurement.
Measurement = Tuple[Optional[bool], str]


def _pages(report: Any) -> List[Any]:
    m = _g(report, "crawl_manifest")
    return list(_g(m, "pages") or [])


def _norm_url(u: str) -> str:
    return str(u or "").split("#")[0].rstrip("/").lower()


def _forms(report: Any, finding: Any) -> Measurement:
    from app.reports.books.reconcile import lead_capable_forms

    # The conversion lab classifies each form and records its four states (CRO-01). Presence alone
    # contradicts a "no form" claim; visibility, operability and submission are reported separately.
    ci = _g(report, "conversion_intelligence") or {}
    lab_forms = [f for f in (ci.get("forms") or []) if f.get("purpose") not in ("search", "login", "other")] if isinstance(ci, dict) else []
    if lab_forms:
        desc = ", ".join(f"{f['form_id']} ({f['purpose']}; visible={f.get('visible')}; submits={f.get('submits')})" for f in lab_forms[:4])
        return True, f"conversion lab found lead-capable form(s): {desc}"
    fa = _g(report, "form_audit")
    if fa is None:
        return None, "form inventory not collected"
    forms = lead_capable_forms(report, _g)
    if forms:
        ids = sorted({f["form_id"] for f in forms})
        return True, f"form inventory detected lead-capable form(s): {', '.join(ids[:4])}"
    if int(_g(fa, "total_forms_detected", 0) or 0) == 0 and _pages(report):
        return False, f"form inventory found no forms on {len(_pages(report))} crawled page(s)"
    return None, "only non-lead forms (search/filter/cart) detected"


def _robots(report: Any, finding: Any) -> Measurement:
    st = robots_status(_g(report, "crawl_manifest"))
    return {"PRESENT": (True, "robots.txt returned 2xx"), "MISSING": (False, "robots.txt returned 404/410")}.get(
        st, (None, "robots.txt not measured")
    )


def _llms(report: Any, finding: Any) -> Measurement:
    st = llms_status(_g(report, "crawl_manifest"))
    return {"PRESENT": (True, "/llms.txt returned 2xx"), "MISSING": (False, "/llms.txt returned 404/410")}.get(
        st, (None, "/llms.txt not measured")
    )


def _sitemap(report: Any, finding: Any) -> Measurement:
    from app.crawl.probe_status import sitemap_status

    m = _g(report, "crawl_manifest")
    if m is not None and (_g(m, "sitemap_found") or _g(m, "sitemap_urls")):
        return True, f"sitemap found at {_g(m, 'sitemap_url') or 'a declared location'}"
    if m is not None and str(_g(m, "sitemap_status") or "") == "MISSING":
        return False, "/sitemap.xml returned 404/410 and robots.txt declares no sitemap"
    return None, "sitemap absence is not distinguishable from a failed fetch"


def _schema_any(report: Any, finding: Any) -> Measurement:
    pages = _pages(report)
    if not pages:
        return None, "no crawled pages"
    typed = [p for p in pages if _g(p, "schema_types")]
    if typed:
        types = sorted({t for p in typed for t in (_g(p, "schema_types") or [])})
        return True, f"structured data found on {len(typed)}/{len(pages)} page(s): {', '.join(types[:5])}"
    return False, f"no JSON-LD/microdata types on {len(pages)} crawled page(s)"


def _schema_faq(report: Any, finding: Any) -> Measurement:
    pages = _pages(report)
    if not pages:
        return None, "no crawled pages"
    hits = [p for p in pages if any("faq" in str(t).lower() for t in (_g(p, "schema_types") or []))]
    if hits:
        return True, f"FAQPage schema present on {len(hits)} page(s)"
    return False, f"no FAQPage schema on {len(pages)} crawled page(s)"


def _h1(report: Any, finding: Any) -> Measurement:
    pages = _pages(report)
    targets = {_norm_url(u) for u in (_g(finding, "affected_urls") or [])}
    scoped = [p for p in pages if _norm_url(_g(p, "url", "")) in targets] if targets else []
    if not scoped:
        return None, "affected pages not in the crawl sample"
    with_h1 = [p for p in scoped if [h for h in (_g(p, "h1") or []) if str(h).strip()]]
    if len(with_h1) == len(scoped):
        return True, f"H1 present on all {len(scoped)} affected page(s)"
    if not with_h1:
        return False, f"no H1 on {len(scoped)} affected page(s)"
    return None, "H1 present on some affected pages only"


def _hsts(report: Any, finding: Any) -> Measurement:
    sec = _g(report, "security_audit")
    if sec is None:
        return None, "security headers not audited"
    if _g(sec, "hsts_enabled") or _g(sec, "hsts_header"):
        return True, f"Strict-Transport-Security header observed: {_g(sec, 'hsts_header') or 'enabled'}"
    if _g(sec, "score") is not None:
        return False, "security header audit ran and observed no Strict-Transport-Security header"
    return None, "security header audit incomplete"


def _privacy(report: Any, finding: Any) -> Measurement:
    sp = _g(_g(report, "cro_audit"), "social_proof")
    if sp is not None and _g(sp, "has_privacy_policy"):
        return True, "privacy policy link detected"
    return None, "privacy-policy absence not distinguishable from not-checked"


def _cta(report: Any, finding: Any) -> Measurement:
    ca = _g(_g(report, "cro_audit"), "cta_analysis")
    n = int(_g(ca, "total_ctas_detected", 0) or 0) if ca is not None else 0
    if n > 0:
        return True, f"{n} call(s) to action detected"
    return None, "CTA absence not distinguishable from not-checked"


def _images(report: Any, finding: Any) -> Measurement:
    """SEO-08: 'no <img> markup' must be checked against every way a page shows visuals."""
    pages = [p for p in _pages(report) if _g(p, "visual_assets")]
    if not pages:
        return None, "visual asset inventory not collected (legacy crawl)"
    totals: Dict[str, int] = {}
    for p in pages:
        for k, v in (_g(p, "visual_assets") or {}).items():
            totals[k] = totals.get(k, 0) + int(v or 0)
    non_img = {k: v for k, v in totals.items() if k != "img" and v}
    if totals.get("img", 0) == 0 and non_img:
        kinds = ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in non_img.items())
        return True, f"visuals are delivered without <img> markup ({kinds}); <img>-attribute checks do not apply"
    if not any(totals.values()):
        return False, f"no visual assets of any kind on {len(pages)} crawled page(s)"
    return None, "img elements present; claim concerns attributes, not absence"


def _noindex(report: Any, finding: Any) -> Measurement:
    """§3.5 'no unverified indexability claims': check noindex/not-indexable claims per affected page.

    Here "present" means the page IS indexable (no noindex in meta robots or X-Robots-Tag),
    which contradicts a not-indexable claim.
    """
    pages = _pages(report)
    targets = {_norm_url(u) for u in (_g(finding, "affected_urls") or [])}
    scoped = [p for p in pages if _norm_url(_g(p, "url", "")) in targets] if targets else []
    if not scoped:
        return None, "affected pages not in the crawl sample"

    def _blocked(p: Any) -> bool:
        directives = f"{_g(p, 'robots_meta') or ''} {_g(p, 'x_robots_tag') or ''}".lower()
        return "noindex" in directives

    blocked = [p for p in scoped if _blocked(p)]
    if not blocked:
        return True, f"no noindex directive in meta robots or X-Robots-Tag on {len(scoped)} affected page(s)"
    if len(blocked) == len(scoped):
        return False, f"noindex observed on all {len(scoped)} affected page(s)"
    return None, f"noindex on {len(blocked)}/{len(scoped)} affected pages only"


@dataclass(frozen=True)
class ClaimRule:
    subject: str
    pattern: re.Pattern
    measure: Callable[[Any, Any], Measurement]
    exclude: Optional[re.Pattern] = None
    absence_is_defect: bool = True  # False: confirmed absence means "not applicable", not a verified defect


_I = re.I
RULES: Tuple[ClaimRule, ...] = (
    ClaimRule("lead-capture form", re.compile(
        r"\bno\s+(?:[\w-]+\s*,\s*|or\s+|and\s+)*(?:lead[- ]capture|contact|registration|enquiry|inquiry|quote|booking|demo|sign[- ]?up)\b"
        r"[^.]{0,160}?\bforms?\b", _I), _forms),
    ClaimRule("robots.txt", re.compile(
        r"robots\.txt\s+(?:is\s+|was\s+)?(?:missing|absent|not\s+found)|(?:no|missing)\s+robots\.txt", _I), _robots),
    ClaimRule("llms.txt", re.compile(
        r"(?:no|missing)\s+/?llms(?:-full)?\.txt|llms(?:-full)?\.txt[^.]{0,40}?(?:missing|absent|not\s+found)|"
        r"does\s+not\s+serve\s+an?\s+/?llms\.txt", _I), _llms),
    ClaimRule("XML sitemap", re.compile(
        r"(?:xml\s+)?sitemap\s+(?:is\s+|was\s+)?(?:missing|absent|not\s+found)|(?:no|missing)\s+(?:xml\s+)?sitemap", _I), _sitemap),
    ClaimRule("FAQPage schema", re.compile(r"(?:no|missing|lacks?|without)\s+faq(?:page)?\s+schema", _I), _schema_faq),
    ClaimRule("structured data", re.compile(
        r"(?:no|missing|lacks?|without)\s+(?:any\s+)?(?:structured\s+data|json-ld|schema\.org\s+markup)", _I), _schema_any),
    ClaimRule("H1", re.compile(r"(?:missing|no|lacks?\s+an?|without\s+an?)\s+h1\b", _I), _h1,
              exclude=re.compile(r"\bh1\b[^.]{0,30}(?:vague|generic|abstract|slogan)", _I)),
    ClaimRule("HSTS", re.compile(
        r"(?:missing|no|lacks?|without)\s+(?:an?\s+)?(?:hsts|strict-transport-security)", _I), _hsts),
    ClaimRule("privacy policy", re.compile(
        r"(?:no|missing)\s+privacy\s+policy|privacy\s+policy\s+(?:is\s+)?(?:missing|absent|not\s+found)", _I), _privacy),
    # "No images" is not an SEO defect: present visuals contradict it; truly no visuals means
    # image checks were not applicable (absence_is_defect=False -> UNMEASURED, not VERIFIED).
    ClaimRule("image elements", re.compile(
        r"\bno\s+(?:image\s+elements|<img>|img\s+elements|images?\b(?!\s+(?:alt|lack|missing)))|without\s+any\s+images", _I),
        _images, absence_is_defect=False),
    ClaimRule("indexability (noindex)", re.compile(
        r"\bnoindex\b|\bnot\s+indexable\b|\bnon-indexable\b|excluded\s+from\s+(?:the\s+)?index", _I), _noindex,
        exclude=re.compile(r"canonical\s+target|sitemap\s+(?:lists|contains|includes)", _I)),
    ClaimRule("call to action", re.compile(r"\bno\s+(?:primary\s+|clear\s+)?(?:call[- ]to[- ]actions?|ctas?)\b", _I), _cta,
              exclude=re.compile(r"above[- ]the[- ]fold|in\s+the\s+hero|on\s+mobile", _I)),
)


@dataclass
class ClaimCheck:
    finding_id: str
    subject: str
    outcome: str  # CONTRADICTED | VERIFIED | NOT_APPLICABLE | UNCHECKED
    detail: str


def _set(f: Any, key: str, value: Any) -> None:
    if isinstance(f, dict):
        f[key] = value
    else:
        try:
            setattr(f, key, value)
        except Exception:
            object.__setattr__(f, key, value)


def check_finding(f: Any, report: Any) -> Optional[ClaimCheck]:
    text = f"{_g(f, 'title', '') or ''}. {_g(f, 'description', '') or ''}"
    fid = str(_g(f, "finding_id", "") or "")
    for rule in RULES:
        m = rule.pattern.search(text)
        if not m or (rule.exclude and rule.exclude.search(text)):
            continue
        present, detail = rule.measure(report, f)
        if present is True:
            return ClaimCheck(fid, rule.subject, "CONTRADICTED", detail)
        if present is False:
            return ClaimCheck(fid, rule.subject, "VERIFIED" if rule.absence_is_defect else "NOT_APPLICABLE", detail)
        return ClaimCheck(fid, rule.subject, "UNCHECKED", detail)
    return None


def apply_claim_inventory_checks(report: Any) -> Dict[str, Any]:
    """Mutates findings in place and returns a summary for ``quality_gate_results``."""
    from app.domain.enums import VerificationStatus

    checks: List[ClaimCheck] = []
    for f in list(_g(report, "findings") or []):
        cur = str(getattr(_g(f, "verification_status"), "value", _g(f, "verification_status")) or "").lower()
        if cur in {"rejected", "contradicted", "failed"}:
            continue
        c = check_finding(f, report)
        if c is None:
            continue
        checks.append(c)
        prior_notes = str(_g(f, "verification_notes") or "")
        if c.outcome == "CONTRADICTED":
            _set(f, "verification_status", VerificationStatus.CONTRADICTED if not isinstance(f, dict) else "contradicted")
            _set(f, "verification_notes", f"[Claim check] Absence of {c.subject} contradicted: {c.detail}. {prior_notes}".strip())
        elif c.outcome == "NOT_APPLICABLE":
            # Accurate observation, but not a defect: withheld as unmeasured rather than published.
            _set(f, "scope_classification", "NOT_MEASURED")
            _set(f, "verification_notes", f"[Claim check] {c.subject}: {c.detail}; not applicable as a defect. {prior_notes}".strip())
        elif c.outcome == "VERIFIED":
            _set(f, "verification_status", VerificationStatus.VERIFIED if not isinstance(f, dict) else "verified")
            _set(f, "verified_by", "code_check")
            _set(f, "verification_notes", f"[Claim check] Absence of {c.subject} confirmed: {c.detail}. {prior_notes}".strip())
    return {
        "checked": len(checks),
        "contradicted": [c.__dict__ for c in checks if c.outcome == "CONTRADICTED"],
        "verified": [c.__dict__ for c in checks if c.outcome == "VERIFIED"],
        "not_applicable": [c.__dict__ for c in checks if c.outcome == "NOT_APPLICABLE"],
        "unchecked": [c.__dict__ for c in checks if c.outcome == "UNCHECKED"],
    }
