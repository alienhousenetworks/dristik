"""
Page-specific conversion fixes.

Every content / conversion finding used to receive the same patch: the business profile's value
proposition wrapped in ``<p class="value-prop">``. That is the same paragraph on every page, it
replaces "<!-- Vague copy -->" (which exists on no page, so no connector could apply it), and for
functional defects (a dead button, a form without labels) it is the wrong kind of fix entirely.

``build(finding, page, pages, ...)`` returns one concrete change for the finding, built from what
the crawl saw on that page:

  * the exact source markup to replace (so a CMS connector can find it and read it back), and
  * markup that changes only what the finding is about,

or, when the page does not contain the facts a change needs, a blocked brief that names the missing
fact. It never writes claims (ratings, guarantees, customer counts) the site does not already make.
"""
from __future__ import annotations

import html as html_lib
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from bs4 import BeautifulSoup, Tag

# ---------------------------------------------------------------------------
# Locating exact source markup
# ---------------------------------------------------------------------------


def _attr(page: Any, name: str) -> Any:
    if page is None:
        return None
    return page.get(name) if isinstance(page, dict) else getattr(page, name, None)


def page_html(page: Any) -> str:
    return str(_attr(page, "raw_html") or _attr(page, "rendered_html") or "")


def _soup(source: str) -> Optional[BeautifulSoup]:
    if not source:
        return None
    try:
        return BeautifulSoup(source, "html.parser")
    except Exception:
        return None


def _offset(source: str, el: Tag) -> Optional[int]:
    line, pos = getattr(el, "sourceline", None), getattr(el, "sourcepos", None)
    if line is None or pos is None:
        return None
    lines = source.splitlines(keepends=True)
    if line - 1 >= len(lines):
        return None
    return sum(len(x) for x in lines[: line - 1]) + pos


def source_open_tag(source: str, el: Tag) -> Optional[str]:
    """The element's opening tag exactly as written in the source."""
    start = _offset(source, el)
    if start is None or not source.startswith(f"<{el.name}", start):
        return None
    end = source.find(">", start)
    return source[start : end + 1] if end > start else None


def source_element(source: str, el: Tag) -> Optional[str]:
    """The element (opening tag to its closing tag) exactly as written; elements must not nest."""
    start = _offset(source, el)
    if start is None or not source.startswith(f"<{el.name}", start):
        return None
    close = source.lower().find(f"</{el.name}>", start)
    if close < 0:
        return None
    nested = source.lower().find(f"<{el.name}", start + 1)
    if 0 <= nested < close:
        return None
    snippet = source[start : close + len(el.name) + 3]
    return snippet if source.count(snippet) == 1 else None


def _text(el: Tag) -> str:
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip()


# ---------------------------------------------------------------------------
# CTA labels
# ---------------------------------------------------------------------------

VAGUE_LABELS = frozenset({
    "submit", "click here", "click", "here", "learn more", "read more", "more", "go", "send", "continue",
    "next", "ok", "details", "more info", "find out more", "see more", "view more", "discover", "explore",
})

_PATH_LABELS = (
    (("pricing", "plans", "price"), "See pricing"),
    (("demo",), "Book a demo"),
    (("contact",), "Contact us"),
    (("quote",), "Get a quote"),
    (("book", "booking", "appointment", "schedule"), "Book an appointment"),
    (("trial", "signup", "sign-up", "register", "get-started", "start"), "Start your free trial"),
    (("cart", "checkout"), "Go to checkout"),
    (("download",), "Download now"),
)


def _words_from_path(href: str) -> str:
    path = urlparse(href).path.rstrip("/")
    seg = path.rsplit("/", 1)[-1] if path else ""
    seg = re.sub(r"\.(html?|php|aspx?)$", "", seg)
    words = [w for w in re.split(r"[-_]+", seg) if w and not w.isdigit()]
    return " ".join(words[:6])


def label_for_link(href: str) -> Optional[str]:
    """A label saying where the link goes, from its destination; None when the destination says nothing."""
    if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
        return None
    low = urlparse(href).path.lower()
    for keys, label in _PATH_LABELS:
        if any(re.search(rf"(^|/){re.escape(k)}($|[/\-_.])", low) for k in keys):
            return label
    words = _words_from_path(href)
    if not words or len(words) < 3:
        return None
    return f"View {words}"[:48]


def label_for_form(form: Tag) -> Optional[str]:
    """A submit label saying what the form does, from its fields; None when the purpose is unclear."""
    names = " ".join(
        " ".join(filter(None, [f.get("name"), f.get("id"), f.get("type"), f.get("placeholder")])).lower()
        for f in form.find_all(["input", "textarea", "select"])
    )
    has_textarea = bool(form.find("textarea"))
    visible = [f for f in form.find_all(["input", "textarea", "select"])
               if (f.get("type") or "").lower() not in ("hidden", "submit", "button")]
    if "search" in names or (form.get("role") or "").lower() == "search":
        return None
    if "quote" in names:
        return "Get my quote"
    if "demo" in names:
        return "Request a demo"
    if "password" in names and "email" in names:
        return "Create account" if len(visible) > 2 else "Log in"
    if has_textarea or "message" in names:
        return "Send message"
    if len(visible) == 1 and "email" in names:
        return "Subscribe"
    return None


def vague_ctas(source: str) -> List[Dict[str, str]]:
    """Each vague link or button on the page with its exact source and a label from where it goes."""
    soup = _soup(source)
    if soup is None:
        return []
    out: List[Dict[str, str]] = []
    for el in soup.find_all(["a", "button"]):
        label = _text(el)
        if label.lower().strip(" .!→›»") not in VAGUE_LABELS:
            continue
        if el.find(["img", "svg", "a", "button", "div"]):
            continue  # only plain-text controls are rewritten in place
        if el.name == "a":
            new = label_for_link(el.get("href") or "")
        else:
            form = el.find_parent("form")
            new = label_for_form(form) if form is not None else None
        before = source_element(source, el)
        if not new or not before:
            continue
        inner = before[before.find(">") + 1 : before.lower().rfind(f"</{el.name}>")]
        if inner.strip() != html_lib.escape(label, quote=False) and inner.strip() != label:
            continue  # the label has markup around it; replacing it would drop that markup
        after = before.replace(inner, inner.replace(inner.strip(), html_lib.escape(new, quote=False)), 1)
        out.append({"label": label, "new_label": new, "before": before, "after": after,
                    "href": el.get("href") or ""})
    return out


def _vague_submit_inputs(source: str) -> List[Dict[str, str]]:
    soup = _soup(source)
    if soup is None:
        return []
    out = []
    for el in soup.find_all("input"):
        if (el.get("type") or "").lower() != "submit":
            continue
        value = (el.get("value") or "Submit").strip()
        if value.lower() not in VAGUE_LABELS:
            continue
        form = el.find_parent("form")
        new = label_for_form(form) if form is not None else None
        before = source_open_tag(source, el)
        if not new or not before or source.count(before) != 1:
            continue
        if re.search(r"\svalue\s*=", before, re.I):
            after = re.sub(r'(\svalue\s*=\s*)(["\']).*?\2', lambda m: f'{m.group(1)}{m.group(2)}{html_lib.escape(new)}{m.group(2)}',
                           before, count=1, flags=re.I)
        else:
            after = before[:-1].rstrip("/ ") + f' value="{html_lib.escape(new)}"' + (" />" if before.endswith("/>") else ">")
        out.append({"label": value, "new_label": new, "before": before, "after": after, "href": ""})
    return out


# ---------------------------------------------------------------------------
# Form fields: input purpose and accessible names
# ---------------------------------------------------------------------------

_FIELD_PURPOSE = (
    (("email", "e-mail"), {"type": "email", "autocomplete": "email"}),
    (("phone", "tel", "mobile"), {"type": "tel", "autocomplete": "tel"}),
    (("first_name", "firstname", "fname", "given"), {"autocomplete": "given-name"}),
    (("last_name", "lastname", "lname", "surname", "family"), {"autocomplete": "family-name"}),
    (("fullname", "full_name", "your-name", "name"), {"autocomplete": "name"}),
    (("company", "organisation", "organization", "business"), {"autocomplete": "organization"}),
    (("zip", "postcode", "postal"), {"autocomplete": "postal-code"}),
    (("city", "town"), {"autocomplete": "address-level2"}),
    (("address", "street"), {"autocomplete": "street-address"}),
    (("country",), {"autocomplete": "country-name"}),
)


def _purpose(el: Tag) -> Dict[str, str]:
    key = " ".join(filter(None, [el.get("name"), el.get("id")])).lower()
    for keys, attrs in _FIELD_PURPOSE:
        if any(re.search(rf"(^|[\s_\-\[]){re.escape(k)}($|[\s_\-\]])", key) for k in keys):
            return attrs
    return {}


def _set_attr(tag_src: str, name: str, value: str) -> str:
    if re.search(rf"\s{name}\s*=", tag_src, re.I):
        return re.sub(rf'(\s{name}\s*=\s*)(["\']?)[^"\'\s>]*\2', lambda m: f'{m.group(1)}"{value}"', tag_src, count=1, flags=re.I)
    tail = "/>" if tag_src.endswith("/>") else ">"
    return tag_src[: -len(tail)].rstrip() + f' {name}="{html_lib.escape(value)}"' + (" />" if tail == "/>" else ">")


def field_fixes(source: str) -> List[Dict[str, str]]:
    """Per-field attribute fixes: input type, autocomplete, and an accessible name when none exists."""
    soup = _soup(source)
    if soup is None:
        return []
    labelled = {lbl.get("for") for lbl in soup.find_all("label") if lbl.get("for")}
    out = []
    for el in soup.find_all(["input", "textarea", "select"]):
        if (el.get("type") or "text").lower() in ("hidden", "submit", "button", "checkbox", "radio", "image", "reset"):
            continue
        before = source_open_tag(source, el)
        if not before or source.count(before) != 1:
            continue
        after = before
        changes = []
        purpose = _purpose(el)
        if el.name == "input" and purpose.get("type") and (el.get("type") or "text").lower() == "text":
            after = _set_attr(after, "type", purpose["type"])
            changes.append(f'type="{purpose["type"]}"')
        if purpose.get("autocomplete") and not el.get("autocomplete"):
            after = _set_attr(after, "autocomplete", purpose["autocomplete"])
            changes.append(f'autocomplete="{purpose["autocomplete"]}"')
        has_name = (el.get("id") in labelled) or el.get("aria-label") or el.get("aria-labelledby") or el.find_parent("label")
        if not has_name:
            name = (el.get("placeholder") or "").strip() or re.sub(r"[_\-\[\]]+", " ", el.get("name") or "").strip().capitalize()
            if name:
                after = _set_attr(after, "aria-label", name)
                changes.append(f'aria-label="{name}"')
        if changes:
            # A changed input type can trip a site's own validation script; added attributes cannot.
            out.append({"field": el.get("name") or el.get("id") or el.name, "before": before, "after": after,
                        "changes": ", ".join(changes),
                        "risk": "HUMAN_APPROVAL" if any(c.startswith("type=") for c in changes) else "SAFE_AUTO"})
    return out


# ---------------------------------------------------------------------------
# Proof the site already states (never invented)
# ---------------------------------------------------------------------------

_PROOF = (
    ("guarantee", re.compile(r"\b(money[- ]back|guarantee[ds]?|risk[- ]free)\b", re.I)),
    ("returns", re.compile(r"\b(\d+[- ]day (returns?|refunds?)|free returns|refund policy|cancel anytime)\b", re.I)),
    ("shipping", re.compile(r"\bfree (shipping|delivery)\b", re.I)),
    ("rating", re.compile(r"\b[1-5](\.\d)?\s*(/\s*5|out of 5|stars?)\b", re.I)),
    ("customers", re.compile(r"\b\d[\d,.]*\+?\s*(k\+?\s*)?(customers|clients|users|businesses|companies|teams|reviews)\b", re.I)),
    ("security", re.compile(r"\b(secure checkout|ssl|pci[- ]dss|soc ?2|iso ?27001|gdpr)\b", re.I)),
)
_SENT = re.compile(r"(?<=[.!?])\s+")


def site_proof(pages: List[Any]) -> List[Dict[str, str]]:
    """Sentences on the site that state a guarantee, policy, rating or customer count, with their page."""
    out: List[Dict[str, str]] = []
    seen = set()
    for page in pages or []:
        text = re.sub(r"\s+", " ", str(_attr(page, "text_content") or _attr(page, "body_text") or ""))
        for sentence in _SENT.split(text):
            s = sentence.strip()
            if not (20 <= len(s) <= 180):
                continue
            for kind, rx in _PROOF:
                if rx.search(s) and kind not in seen:
                    seen.add(kind)
                    out.append({"kind": kind, "text": s, "url": str(_attr(page, "url") or "")})
                    break
    return out


_ACTION_WORDS = re.compile(
    r"\b(buy|add to (cart|basket|bag)|checkout|book|get (started|a quote|my quote)|start|sign ?up|subscribe|"
    r"request|try|order|contact|demo|pricing|apply|join|download|register)\b", re.I)


def primary_cta(source: str) -> Optional[Tuple[Tag, str]]:
    soup = _soup(source)
    if soup is None:
        return None
    for el in soup.find_all(["a", "button"]):
        if _ACTION_WORDS.search(_text(el)) and not el.find_parent(["nav", "header", "footer"]):
            snippet = source_element(source, el)
            if snippet:
                return el, snippet
    return None


# ---------------------------------------------------------------------------
# Finding → fix
# ---------------------------------------------------------------------------


def kind_of(finding: Any) -> str:
    rule = str(getattr(finding, "rule_id", "") or getattr(finding, "finding_id", "") or "").lower()
    text = f"{getattr(finding, 'title', '')} {getattr(finding, 'description', '') or ''}".lower()
    if rule.startswith("cro_"):
        prefix = rule[4:]
        if prefix in ("form_semantics", "form_inoperable"):
            return "form_fields"
        if prefix in ("no_skip_link", "broken_skip_link"):
            return "skip_link"
        if prefix == "focus_not_visible":
            return "focus"
        if prefix == "measurement_gap":
            return "measurement"
        if prefix == "broken_destination":
            return "broken_destination"
        if prefix in ("dead_cta", "form_hidden", "form_no_response", "form_submission_failed", "form_errors",
                      "mobile_menu", "modal_escape"):
            return "developer"
        if prefix == "no_commercial_destination":
            return "needs_facts"
    if re.search(r"\b(trust|reassurance|guarantee|refund|social proof|testimonial|reviews?|risk reversal|objection)\b", text):
        return "trust"
    if re.search(r"\b(cta|call[- ]to[- ]action|button label|button text|click here|learn more|submit)\b", text):
        return "cta_label"
    if re.search(r"\b(autocomplete|input type|form label|field label|unlabell?ed)\b", text):
        return "form_fields"
    if re.search(r"\b(value prop|headline|hero|above the fold|clarity|unclear|5-second|what you do)\b", text):
        return "value_prop"
    return "brief"


def _fix(**kw: Any) -> Dict[str, Any]:
    base = {"operation": "REPLACE", "risk": "HUMAN_APPROVAL", "before": None, "after": "", "block": None,
            "confidence": 0.8, "explanation": "", "title": "", "metadata": {}}
    base.update(kw)
    return base


def _blocked(title: str, why: str, kind: str, **meta: Any) -> Dict[str, Any]:
    return _fix(title=title, block=why, confidence=0.0, explanation=why, metadata={"cro_fix": kind, "brief": True, **meta})


def build(finding: Any, page: Any, pages: List[Any], *, brand: str = "", value_prop: str = "",
          is_home: bool = False, live_urls: Optional[List[str]] = None) -> Dict[str, Any]:
    kind = kind_of(finding)
    source = page_html(page)
    rec = str(getattr(finding, "recommendation", "") or "")
    short = str(getattr(finding, "title", ""))[:50]

    if kind == "cta_label":
        changes = vague_ctas(source) + _vague_submit_inputs(source)
        if not changes:
            return _blocked(f"CTA label: {short}",
                            "No vague link or button with a clear destination or form purpose was found in this page's "
                            "markup. Rename the call to action so it says what happens next (e.g. 'Book a demo').", kind)
        first = changes[0]
        return _fix(
            title=f"CTA label: '{first['label']}' → '{first['new_label']}'",
            before=first["before"], after=first["after"], confidence=0.8,
            explanation=(f"The button says '{first['label']}', which does not say what happens. "
                         f"'{first['new_label']}' is taken from " + ("where the link goes." if first["href"] else "the form's fields.")),
            metadata={"cro_fix": kind, "changes": changes[:10]},
        )

    if kind == "form_fields":
        changes = field_fixes(source)
        if not changes:
            return _blocked(f"Form fields: {short}",
                            "The form fields could not be located in the page's source (the form may be injected by a "
                            "script or a third-party embed). Fix it in the form builder: " + (rec or "add labels and autocomplete."), kind)
        first = changes[0]
        return _fix(
            title=f"Form field '{first['field']}': {first['changes']}"[:90],
            before=first["before"], after=first["after"], confidence=0.9,
            risk=first["risk"],
            explanation=f"Adds {first['changes']} so browsers can autofill and screen readers announce the field. "
                        f"{len(changes)} field(s) on this page need the same kind of change; all are listed.",
            metadata={"cro_fix": kind, "changes": changes[:20]},
        )

    if kind == "skip_link":
        soup = _soup(source)
        main = soup.find("main") if soup else None
        if main is None:
            return _blocked(f"Skip link: {short}", "The page has no <main> element to skip to. Wrap the page content in "
                            "<main id=\"main\"> in the theme template, then add the skip link.", kind)
        target = main.get("id") or "main"
        css = ('<style>.skip-link{position:absolute;left:-9999px}.skip-link:focus{left:1rem;top:1rem;z-index:10000;'
               'background:#fff;color:#000;padding:.5rem 1rem}</style>')
        link = f'<a class="skip-link" href="#{target}">Skip to content</a>'
        body = soup.find("body")
        body_tag = source_open_tag(source, body) if body is not None else None
        if not body_tag or source.count(body_tag) != 1:
            return _blocked("Add a 'Skip to content' link", "The <body> tag is in the theme template, not in this page's "
                            f"editable content. Add <a class=\"skip-link\" href=\"#{target}\">Skip to content</a> as the first "
                            "element in <body> in the theme" + ("" if main.get("id") else f", and give <main> id=\"{target}\"") + ".",
                            kind)
        # The link must be the first thing in <body>; placed later it is reached after the header it should skip.
        changes = [{"field": "body", "before": body_tag, "after": body_tag + css + link, "changes": "skip link"}]
        main_tag = source_open_tag(source, main)
        if not main.get("id"):
            if not main_tag or source.count(main_tag) != 1:
                return _blocked("Add a 'Skip to content' link", f"Give <main> id=\"{target}\" in the theme template.", kind)
            changes.append({"field": "main", "before": main_tag, "after": _set_attr(main_tag, "id", target), "changes": f'id="{target}"'})
        return _fix(title="Add a 'Skip to content' link", before=changes[0]["before"], after=changes[0]["after"],
                    confidence=0.85, risk="SAFE_AUTO" if main.get("id") else "HUMAN_APPROVAL",
                    explanation=f"Adds a skip link as the first element in <body>, targeting <main id=\"{target}\">.",
                    metadata={"cro_fix": kind, "target_id": target, "changes": changes})

    if kind == "focus":
        css = ("<style>a:focus-visible,button:focus-visible,input:focus-visible,select:focus-visible,"
               "textarea:focus-visible,[tabindex]:focus-visible{outline:3px solid #1a5fd0;outline-offset:2px}</style>")
        return _fix(title="Restore a visible keyboard focus style", operation="INSERT_HEAD", after=css, risk="SAFE_AUTO",
                    confidence=0.9, explanation="Adds a :focus-visible outline. It shows only for keyboard focus, so mouse users see no change.",
                    metadata={"cro_fix": kind})

    if kind == "measurement":
        soup = _soup(source)
        forms = soup.find_all("form") if soup else []
        if not forms and not primary_cta(source):
            return _blocked(f"Conversion tracking: {short}", "No form or conversion button was found in the page source to attach an event to.", kind)
        script = (
            "<script>(function(){function ev(n,p){if(window.gtag){gtag('event',n,p)}else{(window.dataLayer=window.dataLayer||[]).push("
            "Object.assign({event:n},p))}}"
            "document.addEventListener('submit',function(e){var f=e.target;if(f&&f.tagName==='FORM'&&!f.matches('[role=search],.search-form')){"
            "ev('generate_lead',{form_id:f.id||f.getAttribute('name')||'',page_location:location.href})}},true);"
            "document.addEventListener('click',function(e){var a=e.target.closest&&e.target.closest('a,button');if(!a)return;"
            f"var t=(a.textContent||'').trim();if(/{_ACTION_WORDS.pattern[2:-2]}/i.test(t)){{ev('cta_click',{{cta_text:t.slice(0,60),page_location:location.href}})}}}},true)"
            "})();</script>"
        )
        return _fix(title="Track lead submissions and CTA clicks in GA4", operation="INSERT_BODY", after=script,
                    confidence=0.85, explanation="Sends generate_lead on form submit and cta_click on conversion buttons, so the "
                    "effect of every other fix can be measured. Mark generate_lead as a key event in GA4.",
                    metadata={"cro_fix": kind, "events": ["generate_lead", "cta_click"]})

    if kind == "broken_destination":
        soup = _soup(source)
        from app.remediation.patch_engine import closest_live_url  # local: avoids an import cycle

        for ev in getattr(finding, "evidence", None) or []:
            bad = str(getattr(ev, "value", "") or "")
            for el in (soup.find_all("a", href=True) if soup else []):
                href = el.get("href") or ""
                if bad and (bad in href or href in bad) or _text(el) == bad:
                    dest, score = closest_live_url(urlparse(href).path or "/", live_urls or [], str(_attr(page, "url") or ""))
                    tag = source_open_tag(source, el)
                    if dest and tag and source.count(tag) == 1:
                        return _fix(title=f"Point '{_text(el)[:40]}' at a live page", before=tag,
                                    after=tag.replace(href, urlparse(dest).path or "/", 1), confidence=round(0.5 + score / 2, 2),
                                    explanation=f"The link goes to {href}, which errors. {urlparse(dest).path} is the closest live page "
                                                f"(path similarity {score:.2f}).", metadata={"cro_fix": kind, "old_href": href, "new_href": dest})
        return _blocked(f"Fix CTA destination: {short}", "No live page close enough to the broken destination was found; "
                        "choose the right page for this button.", kind)

    if kind == "developer":
        ev = (getattr(finding, "evidence", None) or [None])[0]
        where = (getattr(ev, "snippet", None) or getattr(ev, "value", None) or "") if ev else ""
        return _fix(title=f"Developer fix: {short}", operation="UPDATE_FILE", risk="DEVELOPER_REQUIRED", confidence=0.0,
                    block=("This is a behaviour defect (a script, handler or endpoint), not copy. It is fixed in code and "
                           "re-tested by the conversion lab; no markup change can fix it."),
                    explanation=f"{rec} Observed: {where}".strip(),
                    metadata={"cro_fix": kind, "brief": True, "reproduce": where})

    if kind == "trust":
        proof = site_proof(pages)
        if not proof:
            return _blocked(f"Reassurance near the CTA: {short}",
                            "The site states no guarantee, returns policy, rating or customer count anywhere that was crawled. "
                            "Add the real policy or proof to the site first; Dristik will not invent one.", kind)
        cta = primary_cta(source)
        if cta is None:
            return _blocked(f"Reassurance near the CTA: {short}",
                            "No conversion button was found in this page's markup to place the reassurance next to.", kind,
                            proof=proof)
        _, snippet = cta
        best = proof[0]
        page_url = str(_attr(page, "url") or "")
        link = (f' <a href="{html_lib.escape(urlparse(best["url"]).path or "/")}">Details</a>'
                if best["url"] and best["url"].rstrip("/") != page_url.rstrip("/") else "")
        line = f'<p class="cta-reassurance">{html_lib.escape(best["text"])}{link}</p>'
        return _fix(title=f"Add the site's own {best['kind']} statement next to the CTA", before=snippet, after=snippet + line,
                    confidence=0.75, explanation=f"Quotes what the site already says on {best['url'] or 'this page'} and places it "
                    "beside the button, where the hesitation happens. No new claim is made.",
                    metadata={"cro_fix": kind, "proof": proof, "quoted_from": best["url"]})

    if kind == "value_prop":
        from app.remediation.patch_engine import page_meta_description  # local: avoids an import cycle

        soup = _soup(source)
        h1 = soup.find("h1") if soup else None
        subhead = (value_prop.strip() if is_home and value_prop.strip() else "") or page_meta_description(page)
        if not subhead:
            return _blocked(f"Value proposition: {short}",
                            "This page has no copy that states what it offers, so there is nothing to promote above the fold. "
                            "Write one sentence: who it is for, what they get, and why this rather than an alternative.", kind)
        h1_src = source_element(source, h1) if h1 is not None else None
        if not h1_src:
            return _blocked(f"Value proposition: {short}", "The page's H1 could not be located in its source to place the "
                            f"statement under. Suggested sub-headline from the page's own copy: “{subhead}”", kind,
                            suggested=subhead)
        sub = f'\n<p class="hero-subhead">{html_lib.escape(subhead)}</p>'
        return _fix(title="Sub-headline under the H1 from this page's own copy", before=h1_src, after=h1_src + sub,
                    confidence=0.7, explanation=("Uses the verified value proposition." if is_home and value_prop.strip() else
                                                 "Uses this page's own opening sentences, so it is specific to the page."),
                    metadata={"cro_fix": kind, "subhead": subhead})

    if kind == "needs_facts":
        return _blocked(f"Commercial route: {short}", (rec or "") + " This needs a page or offer that does not exist yet; "
                        "it cannot be generated.", kind)

    return _blocked(f"Conversion brief: {short}", (rec or "No specific change could be derived from the page.") +
                    " This finding is a brief for a person; no markup was generated.", kind)
