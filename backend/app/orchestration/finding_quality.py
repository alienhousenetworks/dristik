"""Finding quality control: reviews every finding's analysis before it enters the report.

Standards (each checked in code against the finding's own fields; the AI reviewer's verdict is one input,
never the only one, because AI agreement is not independent validation):

  evidence_support  the diagnosis rests on recorded evidence (evidence items / IDs / measured data)
  specificity       the recommendation addresses this issue (names the element/page), is not generic, and is
                    not the same fix already given by another finding
  root_cause        the cause is distinguished from the symptom (not the title restated, not boilerplate)
  context           business and page purpose are considered
  accuracy          no unsupported statements survived (removed claims, unknown evidence IDs, unsupported
                    assumptions flagged by the reviewer, measured impact without a connector)
  actionability     there are concrete steps or exact code/copy
  verification      a retest is defined AND it uses a different test, source or measurement than asking an AI
  uncertainty       missing information is disclosed (limitations / confidence explanation)

Outcomes:
  APPROVED                 every standard passes
  NEEDS_REVISION           the detection stands but the analysis fails one or more standards
  INSUFFICIENT_EVIDENCE    the evidence does not support the diagnosis
  REJECTED                 the independent review judged the detection a likely false positive and no measured
                           evidence contradicts that; kept with its ID in the rejected register, not in chapters
  MANUAL_REVIEW_REQUIRED   the detection is doubtful, or the fix could not be checked, on a high-impact finding

A doubtful detection is downgraded one severity level (the original is recorded), so the AI can downgrade or
reject rule-based detections instead of confirming them all.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence

from app.orchestration.finding_ai import _get, clean_text, finding_evidence_ids, has_measured_evidence

QC_VERSION = "finding_quality.v1"
OUTCOMES = ("APPROVED", "NEEDS_REVISION", "INSUFFICIENT_EVIDENCE", "REJECTED", "MANUAL_REVIEW_REQUIRED")

_GENERIC_REC = re.compile(
    r"^(?:\W*)(implement|apply|follow|consider|ensure|improve|optimi[sz]e|enhance|review|address|fix)\b[^.]{0,60}"
    r"\b(best practices?|recommended (?:fix|changes?)|the issue|user experience|performance|seo|accessibility|"
    r"conversion(?:s| rate)?|this)\b[^.]{0,30}\.?$",
    re.I,
)
_GENERIC_CAUSE = re.compile(
    r"^(?:\W*)(lack of|missing|absence of|no|not|insufficient|poor|inadequate|failure to)\b[^.]{0,50}"
    r"\b(optimi[sz]ation|best practices?|implementation|configuration|attention|awareness|strategy)\b",
    re.I,
)
_AI_ONLY_VERIFY = re.compile(r"\b(ask|re-?run|prompt|query) (?:the |an |another )?(?:ai|llm|model|agent|gpt|claude)\b|"
                             r"\bai (?:agent )?confirms?\b", re.I)
_INDEPENDENT_TEST = re.compile(
    r"\b(re-?crawl|crawl|render(?:ed)?|dom|devtools|view-source|curl|http|status code|header|lighthouse|pagespeed|"
    r"psi|crux|validator|rich results|schema\.org|search console|gsc|analytics|ga4|playwright|browser|click|submit|"
    r"screen reader|axe|wave|inspect|robots|sitemap|live (?:engine|ai)|query .* engine|fetch|re-?test|manual)\b",
    re.I,
)
_SEV_ORDER = ["CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"]


def _words(s: Any) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", str(s or "").lower()) if len(w) > 3}


def _jaccard(a: Any, b: Any) -> float:
    x, y = _words(a), _words(b)
    return len(x & y) / max(1, len(x | y)) if x and y else 0.0


def _sev(f: Any) -> str:
    s = _get(f, "severity")
    return str(getattr(s, "value", s) or "").upper()


def _rec(f: Any, sa: Dict[str, Any]) -> str:
    return clean_text(sa.get("recommendation") or _get(f, "recommendation") or _get(f, "recommended_action") or "")


def _retest(f: Any, sa: Dict[str, Any]) -> str:
    v = sa.get("verification") or {}
    return clean_text((v.get("retest") if isinstance(v, dict) else v) or _get(f, "validation_criteria")
                      or _get(f, "verification_method") or "")


def evaluate(f: Any, *, others_recs: Dict[str, str], brief_tokens: set, analytics_measured: bool = False) -> Dict[str, Any]:
    sa = dict(_get(f, "structured_analysis") or {})
    analysed = bool(sa.get("version") or sa.get("diagnosis") or sa.get("root_cause"))
    critique = sa.get("critique") or {}
    fixc = _get(f, "fix_verification") or {}
    integ = sa.get("integrity") or {}
    checks: Dict[str, Dict[str, Any]] = {}

    def put(name: str, ok: bool, why: str = "") -> None:
        checks[name] = {"pass": bool(ok), "why": "" if ok else why}

    # 1. Evidence support
    ev_items = list(_get(f, "evidence") or [])
    ev_ids = finding_evidence_ids(f)
    measured = has_measured_evidence(f)
    has_ev = bool(ev_items or ev_ids or measured)
    put("evidence_support", has_ev, "No evidence item, evidence ID or measurement is attached to this finding.")

    # 2. Specificity (and duplication across findings)
    rec = _rec(f, sa)
    title = clean_text(_get(f, "title"))
    dup_of = ""
    for fid, other in others_recs.items():
        if fid != _get(f, "finding_id") and rec and other and _jaccard(rec, other) >= 0.75:
            dup_of = fid
            break
    generic = (not rec or len(rec) < 25 or bool(_GENERIC_REC.match(rec)))
    put("specificity", not generic and not dup_of,
        f"The recommendation repeats {dup_of}'s fix." if dup_of else "The recommendation is generic or missing.")

    # 3. Root cause vs symptom
    rc = clean_text(sa.get("root_cause") or _get(f, "root_cause") or "")
    problem = clean_text(sa.get("problem") or title)
    restated = bool(rc) and (_jaccard(rc, problem) >= 0.6 or _jaccard(rc, title) >= 0.6)
    put("root_cause", bool(rc) and not restated and not _GENERIC_CAUSE.match(rc),
        "No root cause is given." if not rc else ("The root cause restates the symptom." if restated
                                                  else "The root cause is boilerplate, not specific to this site."))

    # 4. Context
    ctx = clean_text(sa.get("business_context") or _get(f, "why_it_matters") or "")
    ctx_ok = bool(ctx) and (not brief_tokens or bool(_words(ctx) & brief_tokens) or "page" in ctx.lower())
    put("context", ctx_ok, "The business or page purpose is not considered.")

    # 5. Accuracy
    issues = []
    if integ.get("removed_unknown_evidence_ids"):
        issues.append("cited evidence IDs that do not exist")
    if critique.get("unsupported_assumptions"):
        issues.append("rests on assumptions the reviewer could not support")
    imp = sa.get("impact") or {}
    if isinstance(imp, dict) and clean_text(imp.get("measured")) and not measured and not analytics_measured:
        issues.append("states measured impact without a connected measurement")
    put("accuracy", not issues, "The analysis " + "; ".join(issues) + ".")

    # 6. Actionability
    impl = sa.get("implementation") or {}
    steps = list((impl.get("steps") if isinstance(impl, dict) else None) or _get(f, "implementation_steps") or [])
    code = clean_text((impl.get("code_or_copy") if isinstance(impl, dict) else "") or _get(f, "relevant_code_or_configuration_example") or "")
    put("actionability", bool(steps or code or (rec and not generic)), "No steps, code or copy a person could act on.")

    # 7. Verification: defined and independent of the AI
    rt = _retest(f, sa)
    method = independent_method(f, rt)
    put("verification", bool(rt) and not _AI_ONLY_VERIFY.search(rt) and bool(method),
        "No retest is defined." if not rt else ("The retest relies on asking an AI, which is not independent."
                                               if _AI_ONLY_VERIFY.search(rt) else "The retest names no concrete test or measurement."))

    # 8. Uncertainty
    lim = clean_text(sa.get("limitations") or "")
    conf = sa.get("confidence") or {}
    put("uncertainty", bool(lim or (isinstance(conf, dict) and clean_text(conf.get("explanation")))) or measured,
        "Missing information and confidence are not disclosed.")

    verdict = str(critique.get("detection_verdict") or "").lower()
    fix_status = str(fixc.get("status") or "")
    sev = _sev(f)
    failed = [k for k, v in checks.items() if not v["pass"]]
    if verdict == "likely_false_positive" and not measured:
        outcome = "REJECTED"
        reason = "Independent review: likely false positive. " + clean_text(critique.get("detection_reasoning"))[:240]
    elif not checks["evidence_support"]["pass"]:
        outcome, reason = "INSUFFICIENT_EVIDENCE", checks["evidence_support"]["why"]
    elif verdict == "doubtful" or (fix_status in ("needs_manual_check", "ai_unavailable") and sev in ("CRITICAL", "HIGH")):
        outcome = "MANUAL_REVIEW_REQUIRED"
        reason = ("Independent review doubts the detection: " + clean_text(critique.get("detection_reasoning"))[:200]
                  if verdict == "doubtful" else "The fix could not be checked automatically for a high-impact finding.")
    elif failed:
        outcome = "NEEDS_REVISION"
        reason = " ".join(checks[k]["why"] for k in failed[:3])
    else:
        outcome, reason = "APPROVED", "All eight quality standards are met."
    if not analysed and outcome == "APPROVED":
        outcome, reason = "NEEDS_REVISION", "Rule-based text only; no analysis was produced for this finding."
    return {"version": QC_VERSION, "outcome": outcome, "reason": reason.strip(), "checks": checks,
            "failed": failed, "duplicate_of": dup_of or None, "verification_method": method,
            "detection_verdict": verdict or None}


def independent_method(f: Any, retest: str) -> str:
    """Name a verification that uses a different test than an AI opinion: the original detector re-run on the
    rendered page, or the concrete test named in the retest."""
    rule = clean_text(_get(f, "rule_id") or "")
    m = _INDEPENDENT_TEST.search(retest or "")
    if rule:
        base = f"Re-run detector '{rule}' on the re-crawled, rendered page"
        return base + (f"; plus: {retest[:160]}" if m else "")
    if m:
        return retest[:220]
    return ""


def _downgrade(f: Any) -> Optional[str]:
    sev = _sev(f)
    if sev not in _SEV_ORDER or sev == "INFO":
        return None
    new = _SEV_ORDER[_SEV_ORDER.index(sev) + 1]
    try:
        from app.domain.enums import Severity
        f.severity = Severity(new)
    except Exception:  # noqa: BLE001
        return None
    return sev


def apply_quality_gate(findings: Sequence[Any], brief: Optional[Dict[str, Any]] = None,
                       analytics_measured: bool = False) -> Dict[str, int]:
    brief = brief or {}
    brief_tokens = _words(" ".join(str(x) for x in [brief.get("business_model"), brief.get("audience"), brief.get("value_proposition"),
                                                    " ".join(str(o) for o in (brief.get("offerings") or []))] if x))
    # Earlier (higher-priority) findings keep their fix; later near-duplicates are flagged.
    ordered = sorted(findings, key=lambda f: (_SEV_ORDER.index(_sev(f)) if _sev(f) in _SEV_ORDER else 9, str(_get(f, "finding_id"))))
    seen_recs: Dict[str, str] = {}
    counts: Dict[str, int] = {o: 0 for o in OUTCOMES}
    for f in ordered:
        res = evaluate(f, others_recs=dict(seen_recs), brief_tokens=brief_tokens, analytics_measured=analytics_measured)
        if res["detection_verdict"] == "doubtful":
            before = _downgrade(f)
            if before:
                res["severity_before"] = before
                res["reason"] += f" Severity lowered from {before}."
        rec = _rec(f, dict(_get(f, "structured_analysis") or {}))
        if rec and not res["duplicate_of"]:
            seen_recs[str(_get(f, "finding_id"))] = rec
        try:
            f.quality_gate = res
        except Exception:  # noqa: BLE001
            sa = dict(_get(f, "structured_analysis") or {})
            sa["quality_gate"] = res
            f.structured_analysis = sa
        counts[res["outcome"]] += 1
    return counts
