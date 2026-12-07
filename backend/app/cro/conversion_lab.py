"""Conversion lab: conversion paths, form states and interactive browser tests (plan §6.1-§6.4).

Static discovery (any crawled HTML) finds every conversion action and classifies
every form. The browser lab (Playwright) then tests what a DOM crawler cannot:

* forms, four independent states (CRO-01):
    present  -> the form is in the DOM
    visible  -> rendered with a size, on screen after scrolling (or after its trigger opens it)
    operable -> every field has an accessible name and takes keyboard focus; a submit control exists
    submits  -> VERIFIED only in an authorised sandbox. Otherwise the submit probe runs with
                *every* network request blocked, so nothing leaves the browser, and records
                whether the page tried to send (REQUEST_BLOCKED_BY_AUDIT), rejected the test data
                (VALIDATION_BLOCKED) or did nothing (NO_RESPONSE).
* conversion actions: visibility per viewport, click outcome, destination status, accessible name
* keyboard: focus order, visible focus, skip link; mobile menu; modal Escape/focus; sticky CTA
* WCAG: axe-core 4.14.1 automated rules (WCAG 2.0/2.1/2.2 A and AA), reported separately from the
  criteria that need manual review. Automated testing alone never establishes conformance.
* evidence: highlighted screenshots per failed check, console errors, network failures and a
  step-by-step transcript.

Never submits real payments or live enquiries. Real submission requires an explicit
``authorization`` naming the sandbox endpoint.
"""
from __future__ import annotations

import base64
import hashlib
import os
import re
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup
from pydantic import BaseModel, Field

AXE_VERSION = "4.14.1"
AXE_SHA256 = "KTSJmUUM3yhJqOcLeRL8LahahJ2jnA0NU5T1HUqe2Vw="
AXE_PATH = os.path.join(os.path.dirname(__file__), "accessibility", "vendor", "axe.min.js")
AXE_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]

ACTION_TYPES = (
    "contact", "demo_request", "quote_request", "consultation_booking", "registration", "sign_up",
    "checkout", "payment", "application", "newsletter", "download", "phone", "whatsapp", "email", "chat",
)
DIMENSIONS = ("discovery", "clarity", "relevance", "accessibility", "destination", "functionality",
              "form_quality", "trust", "completion", "measurement")

# Criteria automated rules cannot settle; always listed for manual review.
MANUAL_REVIEW = [
    ("1.1.1", "Alternative text is meaningful, not just present"),
    ("1.3.1", "Information and relationships are conveyed by structure, not appearance alone"),
    ("1.4.11", "Non-text contrast of focus rings, borders and icons"),
    ("1.4.10", "Reflow at 320 CSS px without two-dimensional scrolling (spot-checked only)"),
    ("2.1.1", "Every function is operable by keyboard (sampled automatically)"),
    ("2.4.3", "Focus order preserves meaning"),
    ("2.4.4", "Link purpose is clear in context"),
    ("2.4.7", "Focus is visible on every control (sampled automatically)"),
    ("3.3.1", "Errors are identified in text"),
    ("3.3.3", "Error suggestions are provided"),
    ("4.1.2", "Custom widgets expose correct name, role and state to assistive technology"),
]

_ACTION_RULES: List[Tuple[str, re.Pattern]] = [
    ("payment", re.compile(r"\b(?:pay\s+now|make\s+a\s+payment|payment)\b|/pay(?:ment)?\b|stripe\.com|paypal\.com|razorpay", re.I)),
    ("checkout", re.compile(r"\b(?:checkout|check\s+out|add\s+to\s+cart|buy\s+now|place\s+order)\b|/(?:cart|checkout)\b", re.I)),
    ("demo_request", re.compile(r"\b(?:book|request|schedule|get|see)\s+(?:a\s+)?(?:free\s+)?demo\b|/demo\b", re.I)),
    ("quote_request", re.compile(r"\b(?:get|request)\s+(?:a\s+)?(?:free\s+)?(?:quote|estimate|proposal)\b|/quote\b", re.I)),
    ("consultation_booking", re.compile(r"\b(?:book|schedule)\s+(?:a\s+)?(?:free\s+)?(?:call|consultation|meeting|appointment|intro)\b|calendly\.com|cal\.com|/book\b|/appointment", re.I)),
    ("application", re.compile(r"\b(?:apply\s+now|apply|careers?|job\s+application)\b|/(?:apply|careers?|jobs)\b", re.I)),
    ("registration", re.compile(r"\b(?:register|registration|enrol|enroll)\b|/register\b", re.I)),
    ("sign_up", re.compile(r"\b(?:sign\s?up|get\s+started|start\s+(?:free|trial|now)|create\s+(?:an\s+)?account|free\s+trial)\b|/(?:signup|sign-up|start)\b", re.I)),
    ("newsletter", re.compile(r"\b(?:subscribe|newsletter|join\s+(?:our\s+)?(?:list|mailing))\b", re.I)),
    ("download", re.compile(r"\b(?:download|get\s+the\s+(?:guide|ebook|report|whitepaper))\b|\.(?:pdf|zip|dmg|exe|apk)(?:\?|$)", re.I)),
    ("contact", re.compile(r"\b(?:contact|get\s+in\s+touch|talk\s+to\s+(?:us|sales|an?\s+expert)|let'?s\s+talk|enquire|inquire|send\s+(?:us\s+)?a\s+message)\b|/contact\b", re.I)),
]
_CHAT_RX = re.compile(r"intercom|drift\.com|crisp\.chat|tawk\.to|livechatinc|hubspot.*conversations|zendesk|zopim|tidio|freshchat|olark|chatwoot|botpress", re.I)
_ANALYTICS_RX = re.compile(r"googletagmanager\.com/gtm\.js|gtag\(|googletagmanager\.com/gtag/js|G-[A-Z0-9]{6,}|GTM-[A-Z0-9]{4,}|analytics\.js|plausible\.io|posthog|segment\.com|mixpanel|hotjar|clarity\.ms", re.I)
# Collection endpoints: an audit visit must not add pageviews or events to the client's analytics.
_COLLECT_RX = re.compile(
    r"google-analytics\.com|analytics\.google\.com|/g/collect|stats\.g\.doubleclick\.net|doubleclick\.net|"
    r"facebook\.com/tr|connect\.facebook\.net|bat\.bing\.com|clarity\.ms|hotjar\.(?:com|io)|"
    r"posthog\.com|i\.posthog|api\.segment\.io|api(?:-js)?\.mixpanel\.com|plausible\.io/api/event|linkedin\.com/px|"
    r"snap\.licdn\.com|ads\.linkedin\.com|analytics\.tiktok\.com", re.I)
_VAGUE_LABEL = re.compile(r"^(?:click\s+here|here|submit|send|go|more|learn\s+more|read\s+more|continue|ok|next|button|link)\.?$", re.I)
_PRIVACY_RX = re.compile(r"privacy|data\s+protection|gdpr|we\s+(?:will\s+)?never\s+share|unsubscribe\s+at\s+any\s+time|terms", re.I)


# --------------------------------------------------------------------------- #
# Models
# --------------------------------------------------------------------------- #

class FormRecord(BaseModel):
    form_id: str
    page_url: str
    purpose: str = "other"
    action: str = ""
    method: str = "get"
    fields: int = 0
    required: int = 0
    unlabeled_fields: List[str] = Field(default_factory=list)
    missing_autocomplete: List[str] = Field(default_factory=list)
    generic_text_inputs_for_typed_data: List[str] = Field(default_factory=list)
    privacy_notice: bool = False
    captcha: bool = False
    # CRO-01: four independent states. None = not measured.
    present: bool = True
    visible: Optional[str] = None        # VISIBLE | VISIBLE_AFTER_TRIGGER | HIDDEN | None
    operable: Optional[bool] = None
    operable_issues: List[str] = Field(default_factory=list)
    submits: str = "NOT_TESTED"          # VERIFIED | SUBMISSION_FAILED | REQUEST_BLOCKED_BY_AUDIT | VALIDATION_BLOCKED | NO_RESPONSE | NOT_TESTED
    submission_detail: str = ""
    validation_messages: List[str] = Field(default_factory=list)
    errors_identified: Optional[bool] = None


class ConversionAction(BaseModel):
    action_id: str
    action_type: str
    label: str = ""
    page_url: str
    element: str = "a"
    href: Optional[str] = None
    form_id: Optional[str] = None
    selector: Optional[str] = None
    checks: Dict[str, Optional[bool]] = Field(default_factory=dict)  # the ten §6.2 dimensions
    notes: Dict[str, str] = Field(default_factory=dict)
    viewports: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    click_outcome: Optional[str] = None
    destination_status: Optional[int] = None


class LabStep(BaseModel):
    at: str
    viewport: str
    action: str
    target: str = ""
    outcome: str = ""


class LabEvidence(BaseModel):
    check: str
    viewport: str
    url: str
    detail: str
    screenshot_path: Optional[str] = None
    box: Optional[Dict[str, int]] = None
    artifact_hash: Optional[str] = None   # content hash in CAS; served at /cro/artifacts/{hash}


class AccessibilityResult(BaseModel):
    engine: str = f"axe-core {AXE_VERSION}"
    status: str = "NOT_RUN"  # RUN | NOT_RUN | INTEGRITY_FAILED | ERROR
    tags: List[str] = Field(default_factory=lambda: list(AXE_TAGS))
    violations: List[Dict[str, Any]] = Field(default_factory=list)
    passes: int = 0
    incomplete: List[Dict[str, Any]] = Field(default_factory=list)
    manual_review: List[Dict[str, str]] = Field(default_factory=lambda: [{"criterion": c, "check": t} for c, t in MANUAL_REVIEW])
    disclaimer: str = ("Automated rules found these violations. Passing them does not establish WCAG 2.2 AA conformance; "
                       "the manual-review items need a person with assistive technology.")


class PageLabResult(BaseModel):
    url: str
    mode: str = "static_dom_only"  # playwright_live | static_dom_only
    viewports: List[str] = Field(default_factory=list)
    actions: List[ConversionAction] = Field(default_factory=list)
    forms: List[FormRecord] = Field(default_factory=list)
    accessibility: AccessibilityResult = Field(default_factory=AccessibilityResult)
    keyboard: Dict[str, Any] = Field(default_factory=dict)
    mobile_menu: Dict[str, Any] = Field(default_factory=dict)
    modals: Dict[str, Any] = Field(default_factory=dict)
    sticky_cta: Optional[bool] = None
    above_fold: Dict[str, Any] = Field(default_factory=dict)
    reflow_320: Optional[bool] = None
    analytics_detected: List[str] = Field(default_factory=list)
    console_errors: List[str] = Field(default_factory=list)
    network_failures: List[Dict[str, Any]] = Field(default_factory=list)
    blocked_requests: List[str] = Field(default_factory=list)
    transcript: List[LabStep] = Field(default_factory=list)
    evidence: List[LabEvidence] = Field(default_factory=list)
    videos: List[Dict[str, str]] = Field(default_factory=list)
    auth_context: str = "logged_out"
    authorization_id: Optional[str] = None
    sandbox_responses: List[Dict[str, Any]] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
# Static discovery
# --------------------------------------------------------------------------- #

def _css_str(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _selector(el: Any) -> str:
    """A selector that identifies this element, not just its tag (Playwright syntax)."""
    if el.get("id") and re.match(r"^[A-Za-z][\w-]*$", el["id"]):
        return f"#{el['id']}"
    if el.name == "a" and el.get("href"):
        return f'a[href="{_css_str(el["href"])}"]'
    label = _label_text(el)
    if label:
        return f'{el.name}:has-text("{_css_str(label[:60])}")'
    classes = [c for c in (el.get("class") or []) if re.match(r"^[A-Za-z_-][\w-]*$", c)][:2]
    return el.name + "".join(f".{c}" for c in classes)


def _label_text(el: Any) -> str:
    return re.sub(r"\s+", " ", (el.get_text(" ", strip=True) or el.get("value") or el.get("aria-label") or el.get("title") or "")).strip()[:80]


def classify_action(label: str, href: str = "") -> Optional[str]:
    h = (href or "").strip().lower()
    if h.startswith("tel:"):
        return "phone"
    if h.startswith("mailto:"):
        return "email"
    if "wa.me/" in h or "api.whatsapp.com" in h or "whatsapp://" in h:
        return "whatsapp"
    text = f"{label} {href}"
    for kind, rx in _ACTION_RULES:
        if rx.search(text):
            return kind
    return None


def classify_form(form: Any) -> str:
    text = " ".join([form.get("action") or "", form.get("id") or "", " ".join(form.get("class") or []),
                     form.get_text(" ", strip=True)[:400]]).lower()
    inputs = form.find_all(["input", "select", "textarea"])
    types = [((i.get("type") or "text").lower(), (i.get("name") or i.get("id") or "").lower()) for i in inputs]
    visible = [t for t in types if t[0] not in ("hidden", "submit", "button", "image", "reset")]
    if any(t == "password" for t, _ in visible):
        return "registration" if re.search(r"sign\s?up|register|create", text) else "login"
    if re.search(r"card|cvv|payment|billing", text):
        return "payment"
    if re.search(r"checkout|shipping", text):
        return "checkout"
    if any(t == "search" or n in ("q", "s", "search") for t, n in visible) and len(visible) <= 2:
        return "search"
    if len(visible) <= 2 and any(t == "email" or "email" in n for t, n in visible) and not form.find("textarea"):
        return "newsletter"
    if any(t == "file" for t, _ in visible) or re.search(r"resume|cv|cover\s+letter|apply", text):
        return "application"
    for kind in ("demo_request", "quote_request", "consultation_booking", "sign_up", "registration", "contact"):
        if any(rx.search(text) for k, rx in _ACTION_RULES if k == kind):
            return kind
    return "contact" if form.find("textarea") else "other"


_AUTOCOMPLETE_FOR = {"email": "email", "tel": "tel", "phone": "tel", "name": "name", "first": "given-name",
                     "last": "family-name", "company": "organization", "organisation": "organization", "zip": "postal-code"}


def audit_form_static(form: Any, page_url: str, idx: int, soup: Any) -> FormRecord:
    fid = form.get("id") or f"form_{idx + 1}"
    rec = FormRecord(form_id=fid, page_url=page_url, purpose=classify_form(form),
                     action=urljoin(page_url, form.get("action") or page_url), method=(form.get("method") or "get").lower())
    labels_for = {l.get("for") for l in soup.find_all("label") if l.get("for")}
    for inp in form.find_all(["input", "select", "textarea"]):
        t = (inp.get("type") or "text").lower()
        if t in ("hidden", "submit", "button", "image", "reset"):
            continue
        rec.fields += 1
        name = inp.get("name") or inp.get("id") or t
        if inp.has_attr("required") or inp.get("aria-required") == "true":
            rec.required += 1
        has_label = (inp.get("id") in labels_for) or inp.find_parent("label") is not None or bool(
            inp.get("aria-label") or inp.get("aria-labelledby") or inp.get("title"))
        if not has_label:
            rec.unlabeled_fields.append(name)
        key = next((k for k in _AUTOCOMPLETE_FOR if k in name.lower()), None)
        if key and not inp.get("autocomplete") and t not in ("checkbox", "radio"):
            rec.missing_autocomplete.append(name)
        if key in ("email", "tel", "phone") and t == "text":
            rec.generic_text_inputs_for_typed_data.append(name)
    block = form.get_text(" ", strip=True) + " " + (form.parent.get_text(" ", strip=True)[:600] if form.parent else "")
    rec.privacy_notice = bool(_PRIVACY_RX.search(block))
    rec.captcha = bool(form.find(attrs={"class": re.compile(r"recaptcha|hcaptcha|turnstile", re.I)})) or "captcha" in str(form)[:4000].lower()
    return rec


def discover(html: str, page_url: str) -> Tuple[List[ConversionAction], List[FormRecord], List[str]]:
    """All conversion actions and forms on a page, plus detected analytics tags."""
    soup = BeautifulSoup(html or "", "html.parser")
    actions: List[ConversionAction] = []
    seen = set()
    for el in soup.find_all(["a", "button", "input"]):
        if el.name == "input" and (el.get("type") or "").lower() not in ("submit", "button"):
            continue
        label = _label_text(el)
        href = el.get("href") or ""
        kind = classify_action(label, href)
        if not kind:
            continue
        key = (kind, label.lower(), urljoin(page_url, href) if href else "")
        if key in seen:
            continue
        seen.add(key)
        form = el.find_parent("form")
        actions.append(ConversionAction(
            action_id=f"A-{hashlib.sha1(f'{page_url}|{kind}|{label}|{href}'.encode()).hexdigest()[:8]}",
            action_type=kind, label=label, page_url=page_url, element=el.name,
            href=urljoin(page_url, href) if href and not href.startswith("#") else (href or None),
            form_id=(form.get("id") or None) if form else None, selector=_selector(el),
        ))
    forms = [audit_form_static(f, page_url, i, soup) for i, f in enumerate(soup.find_all("form"))]
    for f in forms:
        if f.purpose in ("search", "login", "other"):
            continue
        if not any(a.form_id == f.form_id or (a.action_type == f.purpose) for a in actions):
            actions.append(ConversionAction(
                action_id=f"A-{hashlib.sha1(f'{page_url}|form|{f.form_id}'.encode()).hexdigest()[:8]}",
                action_type=f.purpose if f.purpose in ACTION_TYPES else "contact",
                label=f"form {f.form_id}", page_url=page_url, element="form", form_id=f.form_id, selector=f"#{f.form_id}",
            ))
    scripts = " ".join((s.get("src") or "") + " " + (s.string or "")[:2000] for s in soup.find_all("script"))
    if _CHAT_RX.search(scripts):
        actions.append(ConversionAction(action_id=f"A-{hashlib.sha1(f'{page_url}|chat'.encode()).hexdigest()[:8]}",
                                        action_type="chat", label="chat widget", page_url=page_url, element="script"))
    analytics = sorted({_analytics_name(m.group(0)) for m in _ANALYTICS_RX.finditer(scripts)})
    return actions, forms, analytics


def _analytics_name(match: str) -> str:
    m = match.lower()
    if m.startswith("gtm-") or "gtm.js" in m:
        return "Google Tag Manager"
    if m.startswith("g-") or "gtag" in m:
        return "Google Analytics 4"
    for key, name in (("plausible", "Plausible"), ("posthog", "PostHog"), ("segment", "Segment"), ("mixpanel", "Mixpanel"),
                      ("hotjar", "Hotjar"), ("clarity", "Microsoft Clarity"), ("analytics.js", "Universal Analytics")):
        if key in m:
            return name
    return match[:24]


def assess_static(action: ConversionAction, page: Any, forms: Dict[str, FormRecord], analytics: List[str],
                  status_by_url: Dict[str, int]) -> None:
    """Dimensions that can be judged from HTML; browser-only dimensions stay None."""
    c, n = action.checks, action.notes
    label = action.label or ""
    vague = bool(_VAGUE_LABEL.match(label.strip()))
    c["clarity"] = bool(label) and not vague and action.element != "form"
    n["clarity"] = "label says what happens" if c["clarity"] else f"label “{label}” does not state the action"
    offer = " ".join([str(getattr(page, "title", "") or "")] + list(getattr(page, "h1", None) or []))
    c["relevance"] = action.action_type in ("contact", "phone", "email", "whatsapp", "chat", "demo_request",
                                            "quote_request", "consultation_booking") or bool(set(label.lower().split()) & set(offer.lower().split()))
    n["relevance"] = "general conversion route" if c["relevance"] else "label shares nothing with the page offer"
    if action.href and action.href.startswith(("http://", "https://")):
        status = status_by_url.get(action.href.split("#")[0].rstrip("/")) or status_by_url.get(action.href.split("#")[0])
        if status is not None:
            action.destination_status = status
            c["destination"] = status < 400
            n["destination"] = f"destination returned HTTP {status} in the crawl"
    elif action.href and action.href.startswith(("tel:", "mailto:")):
        valid = bool(re.match(r"^(?:tel:\+?[\d\s().-]{6,}|mailto:[^@\s]+@[^@\s]+\.[a-z]{2,})", action.href, re.I))
        c["destination"] = valid
        n["destination"] = "well-formed link" if valid else f"malformed {action.href.split(':')[0]} link"
    form = forms.get(action.form_id or "")
    if form is not None:
        c["form_quality"] = not form.unlabeled_fields and not form.generic_text_inputs_for_typed_data and form.fields <= 7
        n["form_quality"] = (f"{form.fields} field(s); {len(form.unlabeled_fields)} unlabeled; "
                             f"{len(form.missing_autocomplete)} missing autocomplete")
        c["trust"] = form.privacy_notice
        n["trust"] = "privacy notice beside the form" if form.privacy_notice else "no privacy notice beside the form"
    c["measurement"] = bool(analytics)
    n["measurement"] = f"analytics tag(s): {', '.join(analytics)}" if analytics else "no analytics tag detected; this conversion cannot be measured"


# --------------------------------------------------------------------------- #
# Browser lab
# --------------------------------------------------------------------------- #

def _load_axe() -> Optional[str]:
    try:
        data = open(AXE_PATH, "rb").read()
    except OSError:
        return None
    digest = base64.b64encode(hashlib.sha256(data).digest()).decode()
    return data.decode("utf-8") if digest == AXE_SHA256 else None


_PROBE_JS = r"""() => {
  const vw = innerWidth, vh = innerHeight;
  const vis = el => { const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    return s.display !== 'none' && s.visibility !== 'hidden' && +s.opacity !== 0 && r.width > 0 && r.height > 0; };
  const box = el => { const r = el.getBoundingClientRect(); return {x: Math.round(r.x + scrollX), y: Math.round(r.y + scrollY), w: Math.round(r.width), h: Math.round(r.height)}; };
  const h1 = document.querySelector('h1');
  const sticky = Array.from(document.querySelectorAll('a,button')).some(el => {
    let p = el; while (p && p !== document.body) { const pos = getComputedStyle(p).position; if (pos === 'fixed' || pos === 'sticky') return vis(el); p = p.parentElement; } return false; });
  return { overflow: document.documentElement.scrollWidth > vw + 2, h1_above_fold: !!h1 && vis(h1) && h1.getBoundingClientRect().top < vh,
           sticky_cta: sticky, lang: document.documentElement.getAttribute('lang') || '' };
}"""

_ELEMENT_STATE_JS = r"""(el) => {
  const r = el.getBoundingClientRect(), s = getComputedStyle(el);
  const visible = s.display !== 'none' && s.visibility !== 'hidden' && +s.opacity !== 0 && r.width > 0 && r.height > 0;
  const name = (el.getAttribute('aria-label') || el.innerText || el.value || el.getAttribute('title') || '').trim();
  const focusable = el.tabIndex >= 0 && !el.disabled;
  return { visible, above_fold: visible && r.top < innerHeight && r.bottom > 0, accessible_name: name.slice(0, 80),
           focusable, box: {x: Math.round(r.x + scrollX), y: Math.round(r.y + scrollY), w: Math.round(r.width), h: Math.round(r.height)} };
}"""

_FORM_OPERABLE_JS = r"""(f) => {
  const issues = [];
  const fields = Array.from(f.querySelectorAll('input,select,textarea')).filter(i => !['hidden','submit','button','image','reset'].includes((i.type||'').toLowerCase()));
  for (const i of fields) {
    const id = i.id ? CSS.escape(i.id) : null;
    const labelled = (id && document.querySelector(`label[for="${id}"]`)) || i.closest('label') || i.getAttribute('aria-label') || i.getAttribute('aria-labelledby') || i.getAttribute('title');
    if (!labelled) issues.push(`no accessible name: ${i.name || i.id || i.type}`);
    i.focus();
    if (document.activeElement !== i) issues.push(`cannot take focus: ${i.name || i.id || i.type}`);
  }
  const submit = f.querySelector('button[type=submit],input[type=submit],button:not([type])');
  if (!submit) issues.push('no submit control');
  else { submit.focus(); if (document.activeElement !== submit) issues.push('submit control cannot take focus'); }
  return { fields: fields.length, issues };
}"""

_FILL_JS = r"""(f, custom) => {
  const v = Object.assign({email: 'audit-test@example.invalid', tel: '+10000000000', url: 'https://example.invalid', number: '1', date: '2026-01-01'}, custom || {});
  for (const i of f.querySelectorAll('input,select,textarea')) {
    const t = (i.type || 'text').toLowerCase();
    if (['hidden','submit','button','image','reset','file','password'].includes(t)) continue;
    if (t === 'checkbox' || t === 'radio') { if (i.required) i.checked = true; continue; }
    if (i.tagName === 'SELECT') { if (i.options.length > 1) i.selectedIndex = 1; continue; }
    i.value = (i.name && v[i.name]) || v[t] || (i.name && /mail/i.test(i.name) ? v.email : (i.name && /phone|tel/i.test(i.name) ? v.tel : (v.text || 'Dristik audit test')));
    i.dispatchEvent(new Event('input', {bubbles: true})); i.dispatchEvent(new Event('change', {bubbles: true}));
  }
}"""

_ERRORS_JS = r"""(f) => Array.from(f.querySelectorAll('[aria-invalid="true"], [role=alert], .error, .invalid-feedback, .field-error'))
  .map(e => (e.innerText || e.validationMessage || '').trim()).filter(Boolean).slice(0, 8)"""

class _Recorder:
    def __init__(self, viewport: str, out: PageLabResult):
        self.viewport, self.out = viewport, out

    def step(self, action: str, target: str = "", outcome: str = "") -> None:
        self.out.transcript.append(LabStep(at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                           viewport=self.viewport, action=action, target=target[:120], outcome=outcome[:200]))


async def _highlight_shot(pw_page: Any, box: Optional[Dict[str, int]], path: Optional[str]) -> Optional[str]:
    """Screenshot with the failing region outlined. Returns the saved path (None when no directory)."""
    if not path:
        return None
    try:
        if box:
            await pw_page.evaluate(
                """(b) => { const d = document.createElement('div'); d.id = '__dristik_hl';
                Object.assign(d.style, {position: 'absolute', left: b.x - 4 + 'px', top: b.y - 4 + 'px', width: b.w + 8 + 'px',
                height: b.h + 8 + 'px', outline: '3px solid #d0021b', zIndex: 2147483647, pointerEvents: 'none'});
                document.body.appendChild(d); d.scrollIntoView({block: 'center'}); }""", box)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        await pw_page.screenshot(path=path, type="png")
        await pw_page.evaluate("() => { const d = document.getElementById('__dristik_hl'); d && d.remove(); }")
        return path
    except Exception:
        return None


async def run_lab(
    browser: Any,
    url: str,
    *,
    viewports: Sequence[str] = ("desktop", "mobile"),
    authorization: Optional[Dict[str, Any]] = None,
    artifact_dir: Optional[str] = None,
    url_guard: Optional[Callable[[str], bool]] = None,
    max_actions: int = 15,
    timeout_ms: int = 30000,
    storage_state: Optional[Dict[str, Any]] = None,
    record_video: bool = False,
) -> PageLabResult:
    """Run the interactive conversion lab on one URL. ``browser`` is a Playwright Browser.

    ``authorization`` (from ``lab_store.active_for``) enables real submission, but only to its
    ``sandbox_endpoints`` (URL-prefix match) and only for the journeys it names. Checkout and
    payment forms are submitted only when the ``checkout`` journey is authorised.
    """
    from app.cro.browser_testing import CRO_VIEWPORTS, PAYMENT_OR_IRREVERSIBLE_RE, redact_pii

    out = PageLabResult(url=url, mode="playwright_live", viewports=list(viewports),
                        auth_context="logged_in" if storage_state else "logged_out",
                        authorization_id=(authorization or {}).get("authorization_id"))
    journeys = set((authorization or {}).get("journeys") or [])
    sandbox = [str(x) for x in (authorization or {}).get("sandbox_endpoints", [])]
    test_values = dict((authorization or {}).get("test_values") or {})

    def in_sandbox(u: str) -> bool:
        return any(u.startswith(s) for s in sandbox)

    def journey_for(purpose: str) -> Optional[str]:
        if purpose in ("payment", "checkout"):
            return "checkout"
        if purpose == "consultation_booking":
            return "booking"
        if purpose == "login":
            return "login"
        if purpose in ("search", "other"):
            return None
        return "lead_forms"
    axe = _load_axe()
    if axe is None:
        out.accessibility.status = "INTEGRITY_FAILED" if os.path.exists(AXE_PATH) else "NOT_RUN"
    guard = url_guard or (lambda u: True)
    slug = hashlib.sha1(url.encode()).hexdigest()[:10]

    for vp in viewports:
        rec = _Recorder(vp, out)
        width, height = CRO_VIEWPORTS.get(vp, (1440, 900))
        ctx_args: Dict[str, Any] = {"viewport": {"width": width, "height": height}, "is_mobile": (vp == "mobile"),
                                    "has_touch": (vp == "mobile")}
        if storage_state:
            ctx_args["storage_state"] = storage_state
        if record_video and artifact_dir:
            ctx_args["record_video_dir"] = os.path.join(artifact_dir, "video")
            ctx_args["record_video_size"] = {"width": min(width, 1280), "height": min(height, 800)}
        ctx = await browser.new_context(**ctx_args)
        page = await ctx.new_page()
        state = {"block_all": False, "attempted": []}

        async def route(r: Any) -> None:
            req = r.request
            if not guard(req.url):
                out.blocked_requests.append(f"ssrf {req.url}")
                await r.abort("blockedbyclient")
                return
            if _COLLECT_RX.search(req.url):
                out.blocked_requests.append(f"analytics {req.url[:120]}")
                await r.abort("blockedbyclient")
                return
            if state["block_all"]:
                # Submit probe: nothing leaves the browser, not even analytics beacons.
                state["attempted"].append(f"{req.method} {req.url}")
                await r.abort("blockedbyclient")
                return
            mutating = req.method.upper() in ("POST", "PUT", "PATCH", "DELETE")
            # Only authorised sandbox prefixes may receive a mutating request; payment-like URLs
            # additionally need the checkout journey.
            payment_like = bool(PAYMENT_OR_IRREVERSIBLE_RE.search(req.url))
            if mutating and not (in_sandbox(req.url) and (not payment_like or "checkout" in journeys)):
                out.blocked_requests.append(f"{req.method} {req.url}")
                await r.abort("blockedbyclient")
                return
            await r.continue_()

        page.on("console", lambda m: out.console_errors.append(redact_pii(m.text)[:300]) if m.type == "error" else None)
        page.on("pageerror", lambda e: out.console_errors.append(redact_pii(str(e))[:300]))
        page.on("requestfailed", lambda q: out.network_failures.append({"url": q.url, "method": q.method, "reason": str(q.failure)})
                if "blockedbyclient" not in str(q.failure).lower() else None)
        page.on("response", lambda resp: out.sandbox_responses.append(
            {"url": resp.url[:200], "method": resp.request.method, "status": resp.status})
            if in_sandbox(resp.url) and resp.request.method.upper() in ("POST", "PUT", "PATCH") else None)
        await page.route("**/*", route)
        try:
            try:
                resp = await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            except Exception as nav_exc:
                if "timeout" not in type(nav_exc).__name__.lower() and "timeout" not in str(nav_exc).lower():
                    raise
                # Fallback when slow third-party scripts stall domcontentloaded
                resp = await page.goto(url, wait_until="commit", timeout=timeout_ms)
                await page.wait_for_timeout(1500)
            await page.wait_for_timeout(600)
            rec.step("goto", url, f"HTTP {resp.status if resp else '?'}")
            html = await page.content()
            actions, forms, analytics = discover(html, url)
            if vp == viewports[0]:
                out.actions, out.forms, out.analytics_detected = actions, forms, analytics

            probe = await page.evaluate(_PROBE_JS)
            out.above_fold[vp] = {"h1_visible": probe["h1_above_fold"], "horizontal_overflow": probe["overflow"]}
            if probe["sticky_cta"]:
                out.sticky_cta = True
            elif out.sticky_cta is None:
                out.sticky_cta = False

            # Conversion actions: state per viewport, click outcome on the first viewport.
            by_id = {a.action_id: a for a in out.actions}
            for a in actions[:max_actions]:
                target = by_id.get(a.action_id)
                if target is None or not a.selector or a.element in ("script",):
                    continue
                loc = page.locator(a.selector).first
                try:
                    if await loc.count() == 0:
                        continue
                    st = await loc.evaluate(_ELEMENT_STATE_JS)
                except Exception:
                    continue
                target.viewports[vp] = st
                if not st["visible"] and vp == viewports[0]:
                    out.evidence.append(LabEvidence(check="cta_hidden", viewport=vp, url=url, detail=f"{a.action_type} “{a.label}” is not visible", box=st["box"]))

            # Forms: visible / operable / submits.
            for f in out.forms if vp == viewports[0] else []:
                loc = page.locator(f"#{f.form_id}" if not f.form_id.startswith("form_") else "form").nth(
                    0 if not f.form_id.startswith("form_") else int(f.form_id.split("_")[1]) - 1)
                if await loc.count() == 0:
                    continue
                try:
                    await loc.scroll_into_view_if_needed(timeout=2000)
                except Exception:
                    pass
                st = await loc.evaluate(_ELEMENT_STATE_JS)
                f.visible = "VISIBLE" if st["visible"] else "HIDDEN"
                if not st["visible"]:
                    trigger = page.locator("[aria-controls], [data-toggle=modal], [data-bs-toggle=modal], [data-target]").first
                    if await trigger.count():
                        try:
                            await trigger.click(timeout=2000)
                            await page.wait_for_timeout(300)
                            if (await loc.evaluate(_ELEMENT_STATE_JS))["visible"]:
                                f.visible = "VISIBLE_AFTER_TRIGGER"
                        except Exception:
                            pass
                rec.step("check_form_visibility", f.form_id, f.visible)
                op = await loc.evaluate(_FORM_OPERABLE_JS)
                f.operable_issues = op["issues"]
                f.operable = not op["issues"] and f.visible != "HIDDEN"
                rec.step("check_form_operable", f.form_id, "; ".join(op["issues"]) or "all fields named and focusable")
                journey = journey_for(f.purpose)
                authorised = bool(journey and journey in journeys and in_sandbox(f.action))
                if f.purpose in ("search", "login") or (f.purpose in ("payment", "checkout") and not authorised):
                    f.submits = "NOT_TESTED"
                    f.submission_detail = ("Not probed: search and login forms are not conversions." if f.purpose in ("search", "login")
                                           else "Not probed: checkout and payment are submitted only under an authorised checkout sandbox.")
                    continue
                # Empty submit: are errors identified?
                submit = loc.locator("button[type=submit],input[type=submit],button:not([type])").first
                if await submit.count() == 0:
                    f.submits = "NO_RESPONSE"
                    f.submission_detail = "No submit control."
                    continue
                state["block_all"], state["attempted"] = True, []
                try:
                    await submit.click(timeout=2000, no_wait_after=True)
                    await page.wait_for_timeout(400)
                    msgs = await loc.evaluate(_ERRORS_JS)
                    native = await loc.evaluate("(f) => Array.from(f.querySelectorAll(':invalid')).map(i => i.validationMessage).filter(Boolean).slice(0,5)")
                    f.validation_messages = list(dict.fromkeys(msgs + native))[:8]
                    f.errors_identified = bool(f.validation_messages) or not state["attempted"]
                    rec.step("submit_empty", f.form_id, f"{len(f.validation_messages)} error message(s); "
                             f"{len(state['attempted'])} request(s) attempted and blocked")
                    # Filled submit with obviously fake data; every request is still blocked.
                    state["attempted"] = []
                    responses_before = len(out.sandbox_responses)
                    blocked_before = len(out.blocked_requests)
                    if authorised:
                        state["block_all"] = False  # the route still blocks everything outside the sandbox
                    await loc.evaluate(_FILL_JS, test_values if authorised else {})
                    await submit.click(timeout=2000, no_wait_after=True)
                    await page.wait_for_timeout(1500 if authorised else 800)
                    try:
                        invalid_after = await loc.evaluate("(f) => f.querySelectorAll(':invalid').length") if await loc.count() else 0
                    except Exception:
                        invalid_after = 0
                    new_resp = out.sandbox_responses[responses_before:]
                    if authorised and new_resp:
                        ok = any(200 <= r["status"] < 400 for r in new_resp)
                        f.submits = "VERIFIED" if ok else "SUBMISSION_FAILED"
                        f.submission_detail = (f"Authorised sandbox submission ({journey}) to {new_resp[0]['url']} returned HTTP "
                                               f"{new_resp[0]['status']}.")
                        if not ok:
                            out.evidence.append(LabEvidence(check="form_submission_failed", viewport=vp, url=url, detail=f.submission_detail))
                    elif state["attempted"] or any(b.startswith(("POST", "PUT", "PATCH")) for b in out.blocked_requests[blocked_before:]):
                        f.submits = "REQUEST_BLOCKED_BY_AUDIT"
                        attempted = state["attempted"] or [b for b in out.blocked_requests[blocked_before:] if b.startswith(("POST", "PUT", "PATCH"))]
                        f.submission_detail = (f"The form tried to send {len(attempted)} request(s) "
                                               f"(first: {attempted[0][:120]}). Dristik blocked them; delivery was not tested.")
                    elif invalid_after:
                        f.submits = "VALIDATION_BLOCKED"
                        f.submission_detail = "The test values did not pass the form's own validation."
                    else:
                        f.submits = "NO_RESPONSE"
                        f.submission_detail = "Submitting valid test values produced no request, navigation or message."
                        sbox = await submit.evaluate(_ELEMENT_STATE_JS)
                        shot = await _highlight_shot(page, sbox["box"], artifact_dir and os.path.join(artifact_dir, f"{slug}_{vp}_{f.form_id}_submit.png"))
                        out.evidence.append(LabEvidence(check="form_no_response", viewport=vp, url=url,
                                                        detail=f.submission_detail, screenshot_path=shot, box=sbox["box"]))
                    rec.step("submit_filled", f.form_id, f.submits)
                except Exception as exc:
                    f.submission_detail = f"Probe error: {type(exc).__name__}"
                finally:
                    state["block_all"] = False
                    try:
                        await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                    except Exception:
                        pass

            # Keyboard: real Tab presses, focus order and visible focus.
            if vp == viewports[0]:
                stops: List[Dict[str, Any]] = []
                await page.mouse.click(1, 1)
                for _ in range(15):
                    await page.keyboard.press("Tab")
                    info = await page.evaluate("""() => { const a = document.activeElement; if (!a || a === document.body) return null;
                        const s = getComputedStyle(a); const r = a.getBoundingClientRect();
                        return { tag: a.tagName.toLowerCase(), text: (a.innerText || a.getAttribute('aria-label') || a.value || '').trim().slice(0, 40),
                                 href: a.getAttribute('href') || '', focus_visible: (s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0) || s.boxShadow !== 'none',
                                 box: {x: Math.round(r.x + scrollX), y: Math.round(r.y + scrollY), w: Math.round(r.width), h: Math.round(r.height)} }; }""")
                    if info:
                        stops.append(info)
                invisible = [s for s in stops if not s["focus_visible"]]
                skip = bool(stops) and bool(re.search(r"skip", stops[0]["text"], re.I)) and stops[0]["href"].startswith("#")
                skip_works = None
                if skip:
                    target_id = stops[0]["href"][1:]
                    skip_works = bool(target_id) and await page.evaluate(f"() => !!document.getElementById({target_id!r})")
                out.keyboard = {"tab_stops_sampled": len(stops), "focus_not_visible": len(invisible),
                                "first_stops": [s["text"] or s["tag"] for s in stops[:8]],
                                "skip_link": skip, "skip_link_target_exists": skip_works}
                rec.step("keyboard_tab", "15 presses", f"{len(stops)} stops; {len(invisible)} without visible focus; skip link {'yes' if skip else 'no'}")
                if invisible:
                    shot = await _highlight_shot(page, invisible[0]["box"], artifact_dir and os.path.join(artifact_dir, f"{slug}_{vp}_focus.png"))
                    out.evidence.append(LabEvidence(check="focus_not_visible", viewport=vp, url=url,
                                                    detail=f"“{invisible[0]['text'] or invisible[0]['tag']}” shows no focus indicator",
                                                    screenshot_path=shot, box=invisible[0]["box"]))

            # Mobile menu: the toggle must reveal navigation.
            if vp == "mobile":
                toggle = page.locator("button[aria-expanded], .menu-toggle, .navbar-toggler, .hamburger, [aria-label*=menu i]").first
                if await toggle.count():
                    try:
                        before = await page.evaluate("() => Array.from(document.querySelectorAll('nav a')).filter(a => a.getBoundingClientRect().width > 0).length")
                        await toggle.click(timeout=2000)
                        await page.wait_for_timeout(400)
                        after = await page.evaluate("() => Array.from(document.querySelectorAll('nav a')).filter(a => a.getBoundingClientRect().width > 0).length")
                        out.mobile_menu = {"toggle_found": True, "opens": after > before, "links_visible_after": after}
                        rec.step("open_mobile_menu", "menu toggle", f"{before} → {after} visible nav links")
                    except Exception as exc:
                        out.mobile_menu = {"toggle_found": True, "opens": False, "error": type(exc).__name__}
                else:
                    out.mobile_menu = {"toggle_found": False}
                out.reflow_320 = None
                try:
                    await page.set_viewport_size({"width": 320, "height": 640})
                    await page.wait_for_timeout(200)
                    out.reflow_320 = not await page.evaluate("() => document.documentElement.scrollWidth > innerWidth + 2")
                    rec.step("reflow_320", "viewport 320px", "no horizontal scroll" if out.reflow_320 else "horizontal scroll at 320px")
                except Exception:
                    pass

            # Modals: an open dialog should take focus and close on Escape.
            if vp == viewports[0]:
                trig = page.locator("[data-toggle=modal], [data-bs-toggle=modal], [aria-haspopup=dialog]").first
                if await trig.count():
                    try:
                        await trig.click(timeout=2000)
                        await page.wait_for_timeout(300)
                        dlg = page.locator("dialog[open], [role=dialog]:visible, [aria-modal=true]:visible").first
                        opened = await dlg.count() > 0
                        focus_inside = opened and await dlg.evaluate("(d) => d.contains(document.activeElement)")
                        await page.keyboard.press("Escape")
                        await page.wait_for_timeout(200)
                        closed = opened and not await dlg.is_visible()
                        out.modals = {"trigger_found": True, "opened": opened, "focus_moved_inside": focus_inside, "escape_closes": closed}
                        rec.step("modal", "dialog trigger", f"opened={opened} focus_inside={focus_inside} escape_closes={closed}")
                    except Exception as exc:
                        out.modals = {"trigger_found": True, "error": type(exc).__name__}

            # axe-core: automated WCAG rules, once per page (desktop).
            if vp == viewports[0] and axe:
                try:
                    await page.add_script_tag(content=axe)
                    res = await page.evaluate("(tags) => axe.run(document, {runOnly: {type: 'tag', values: tags}, resultTypes: ['violations','incomplete']})", AXE_TAGS)
                    out.accessibility.status = "RUN"
                    out.accessibility.passes = len(res.get("passes") or [])
                    out.accessibility.violations = [{
                        "rule": v["id"], "impact": v.get("impact"), "help": v.get("help"), "help_url": v.get("helpUrl"),
                        "wcag": [t for t in v.get("tags", []) if re.match(r"wcag\d", t)],
                        "nodes": [{"target": n.get("target"), "html": redact_pii((n.get("html") or "")[:200]),
                                   "summary": (n.get("failureSummary") or "")[:300]} for n in v.get("nodes", [])[:5]],
                        "node_count": len(v.get("nodes", [])),
                    } for v in res.get("violations", [])]
                    out.accessibility.incomplete = [{"rule": v["id"], "help": v.get("help"), "node_count": len(v.get("nodes", []))}
                                                    for v in res.get("incomplete", [])][:20]
                    rec.step("axe_run", f"axe-core {AXE_VERSION}", f"{len(out.accessibility.violations)} rule(s) violated")
                except Exception as exc:
                    out.accessibility.status = "ERROR"
                    rec.step("axe_run", "", f"error {type(exc).__name__}")

            # Click outcomes for conversion links/buttons (desktop, navigation GETs only).
            if vp == viewports[0]:
                for a in [x for x in out.actions if x.element in ("a", "button") and x.selector][:max_actions]:
                    if a.href and a.href.startswith(("tel:", "mailto:")) or a.action_type in ("payment", "checkout", "download"):
                        continue
                    if a.href and a.href.startswith("http") and urlparse(a.href).netloc != urlparse(url).netloc:
                        continue  # external destinations are checked by status, never clicked
                    try:
                        await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                        loc = page.locator(a.selector).first
                        if await loc.count() == 0 or not await loc.is_visible():
                            a.click_outcome = "not_clickable_hidden"
                            continue
                        dialogs_before = await page.locator("dialog[open], [role=dialog]:visible").count()
                        dom_before = await page.evaluate("() => document.body.innerHTML.length")
                        state["block_all"], state["attempted"] = False, []
                        async with page.expect_navigation(timeout=2500, wait_until="domcontentloaded") as nav:
                            await loc.click(timeout=2000)
                        r = await nav.value
                        a.click_outcome = f"navigated ({r.status if r else '?'})"
                        a.destination_status = r.status if r else a.destination_status
                    except Exception:
                        try:
                            if await page.locator("dialog[open], [role=dialog]:visible").count() > dialogs_before:
                                a.click_outcome = "opened_dialog"
                            elif abs(await page.evaluate("() => document.body.innerHTML.length") - dom_before) > 40:
                                a.click_outcome = "changed_page"
                            else:
                                a.click_outcome = "no_observable_effect"
                        except Exception:
                            a.click_outcome = "no_observable_effect"
                    rec.step("click", f"{a.action_type} “{a.label}”", a.click_outcome or "")
        except Exception as exc:
            rec.step("error", url, type(exc).__name__)
        finally:
            video = page.video if record_video and artifact_dir else None
            await ctx.close()
            if video is not None:
                try:
                    out.videos.append({"viewport": vp, "path": await video.path()})
                except Exception:
                    pass

    _finalise_dimensions(out)
    out.console_errors = list(dict.fromkeys(out.console_errors))[:20]
    out.network_failures = out.network_failures[:20]
    return out


async def login_state(browser: Any, authorization: Dict[str, Any], *, url_guard: Optional[Callable[[str], bool]] = None,
                      timeout_ms: int = 20000) -> Tuple[Optional[Dict[str, Any]], str]:
    """Log in with the authorised test account and return Playwright storage state.

    Only the login journey's sandbox endpoints may receive the POST; credentials are typed into
    the configured selectors and never logged. Returns (state, detail).
    """
    login = (authorization or {}).get("login") or {}
    if "login" not in set(authorization.get("journeys") or []) or not login.get("login_url"):
        return None, "login journey not authorised"
    sandbox = [str(x) for x in authorization.get("sandbox_endpoints") or []]
    guard = url_guard or (lambda u: True)
    ctx = await browser.new_context()
    page = await ctx.new_page()

    async def route(r: Any) -> None:
        req = r.request
        if not guard(req.url) or _COLLECT_RX.search(req.url):
            await r.abort("blockedbyclient")
            return
        if req.method.upper() in ("POST", "PUT", "PATCH", "DELETE") and sandbox and not any(req.url.startswith(s) for s in sandbox):
            await r.abort("blockedbyclient")
            return
        await r.continue_()

    await page.route("**/*", route)
    try:
        await page.goto(login["login_url"], wait_until="domcontentloaded", timeout=timeout_ms)
        await page.fill(login["username_selector"], login["username"], timeout=5000)
        await page.fill(login["password_selector"], login["password"], timeout=5000)
        await page.click(login["submit_selector"], timeout=5000)
        await page.wait_for_load_state("networkidle", timeout=timeout_ms)
        still_on_form = await page.locator(login["password_selector"]).count() > 0 and await page.locator(login["password_selector"]).first.is_visible()
        if still_on_form:
            return None, "login did not complete (password field still visible)"
        return await ctx.storage_state(), f"logged in; now on {page.url}"
    except Exception as exc:
        return None, f"login failed: {type(exc).__name__}"
    finally:
        await ctx.close()


def persist_artifacts(lab: PageLabResult, org_id: str, analysis_id: str) -> int:
    """Move screenshots and videos into content-addressed storage, indexed by organisation."""
    from app.cro.lab_store import get_lab_store
    from app.db.storage_cas import get_cas_storage

    cas, store, n = get_cas_storage(), get_lab_store(), 0
    for e in lab.evidence:
        if e.screenshot_path and os.path.exists(e.screenshot_path):
            h, uri = cas.put(open(e.screenshot_path, "rb").read(), "png")
            store.record_artifact(org_id, analysis_id, "screenshot", uri, h, lab.url)
            e.artifact_hash = h
            n += 1
    for v in lab.videos:
        if v.get("path") and os.path.exists(v["path"]):
            h, uri = cas.put(open(v["path"], "rb").read(), "webm")
            store.record_artifact(org_id, analysis_id, "video", uri, h, lab.url)
            v["artifact_hash"] = h
            n += 1
    return n


def _finalise_dimensions(out: PageLabResult) -> None:
    forms = {f.form_id: f for f in out.forms}
    for a in out.actions:
        c, n = a.checks, a.notes
        states = list(a.viewports.values())
        if states:
            # Desktop decides discovery; a link folded into a mobile menu is still discoverable.
            c["discovery"] = bool(states[0]["visible"])
            n["discovery"] = "; ".join(f"{vp}: {'visible' if s['visible'] else 'hidden'}{' above the fold' if s.get('above_fold') else ''}"
                                       for vp, s in a.viewports.items())
            c["accessibility"] = all(s["focusable"] and bool(s["accessible_name"]) for s in states)
            n["accessibility"] = "focusable with an accessible name" if c["accessibility"] else "not focusable or has no accessible name"
        if a.click_outcome:
            c["functionality"] = a.click_outcome.startswith(("navigated", "opened_dialog", "changed_page"))
            n["functionality"] = a.click_outcome
            if a.click_outcome.startswith("navigated") and a.destination_status is not None:
                c["destination"] = a.destination_status < 400
                n["destination"] = f"click navigated; HTTP {a.destination_status}"
        f = forms.get(a.form_id or "")
        if f is not None:
            c["completion"] = {"VERIFIED": True, "NO_RESPONSE": False, "SUBMISSION_FAILED": False}.get(f.submits)
            n["completion"] = f"{f.submits}: {f.submission_detail}"


def static_page_result(html: str, page: Any, status_by_url: Dict[str, int]) -> PageLabResult:
    """Static fallback: discovery and HTML-only dimensions. Browser-only checks stay None."""
    url = str(getattr(page, "url", "") or "")
    actions, forms, analytics = discover(html, url)
    res = PageLabResult(url=url, mode="static_dom_only", actions=actions, forms=forms, analytics_detected=analytics)
    fmap = {f.form_id: f for f in forms}
    for a in actions:
        assess_static(a, page, fmap, analytics, status_by_url)
    return res


def merge_static(lab: PageLabResult, page: Any, status_by_url: Dict[str, int]) -> PageLabResult:
    fmap = {f.form_id: f for f in lab.forms}
    for a in lab.actions:
        live = dict(a.checks)
        assess_static(a, page, fmap, lab.analytics_detected, status_by_url)
        a.checks.update({k: v for k, v in live.items() if v is not None})
    return lab
