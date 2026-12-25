"""
Audit book renderer.

One template system for all five books: Complete, SEO, GEO, AEO, CRO.

Reading layers:
  1. Answer first: cover, executive brief, scorecard, what's broken now.
  2. Chapters: grounded summary -> broken findings -> at-risk findings ->
     one-line passing strip -> measured-check ledger.
  3. Appendices: findings register, URL inventory, evidence ledger,
     not-checked areas with unlock guide, provenance and glossary.

Every finding renders with the same six parts:
Problem, Impact, Proof, Intelligence, Action, Verification.
"""
from __future__ import annotations

import asyncio
import html
import io
import logging
import re
from collections import Counter, OrderedDict
from typing import Any, Callable, Dict, List, Optional, Tuple

from app.reports.books.data import (
    PILLAR_NAMES,
    PILLARS,
    BookData,
    BookFinding,
    band_for,
    build_book_data,
    clean,
    enum_val,
    fmt_score,
    g,
    grade_for,
    human,
    url_path,
    valid_contradictions,
)
from app.reports.books.issue_register import (
    TIER_LABEL,
    TIERS,
    URL_CAP_PDF,
    Hypothesis,
    Issue,
    IssueRegister,
    template_kind,
    tier_triage,
)
from app.reports.books import workspace_sections
from app.reports.books.theme import stylesheet

logger = logging.getLogger("dristik.reports.books")

BOOKS = {
    "COMPLETE": {
        "title": "Complete Website Intelligence Audit",
        "short": "Complete Audit Book",
        "kicker": "Complete multi-pillar website intelligence audit",
        "h1": "Digital visibility, AI readiness<br>&amp; conversion performance",
        "lede": "An evidence-grounded examination of technical and on-page SEO, generative engine optimization, answer engine visibility, and conversion experience.",
    },
    "SEO": {
        "title": "SEO Technical & Content Audit",
        "short": "SEO Audit Book",
        "kicker": "Pillar I · Technical & on-page SEO",
        "h1": "Crawlability, indexation<br>&amp; on-page search health",
        "lede": "How search engines discover, render, understand and present this site: crawl and indexation controls, performance, metadata, headings, structured data and content.",
    },
    "GEO": {
        "title": "GEO AI Visibility Audit",
        "short": "GEO Audit Book",
        "kicker": "Pillar II · Generative engine optimization",
        "h1": "Can AI engines extract,<br>trust &amp; cite this site?",
        "lede": "On-site readiness for generative search: entity clarity, extractable passages, claim verifiability, structured data grounding and AI crawler access.",
    },
    "AEO": {
        "title": "AEO Answer Engine Audit",
        "short": "AEO Audit Book",
        "kicker": "Pillar III · Answer engine visibility",
        "h1": "Which buyer questions<br>does this site answer?",
        "lede": "Coverage of real buyer questions with direct, extractable answers, FAQ and question markup, and live answer-engine measurement status.",
    },
    "CRO": {
        "title": "CRO Conversion Experience Audit",
        "short": "CRO Audit Book",
        "kicker": "Pillar IV · Conversion & experience",
        "h1": "Clarity, trust, accessibility<br>&amp; conversion friction",
        "lede": "What a first-time visitor sees and can do: value proposition, calls to action across viewports, trust signals, forms and WCAG 2.2 accessibility.",
    },
}

ANCHOR_RX = re.compile(r"@@A:([a-z0-9\-]+)@@")


def esc(v: Any) -> str:
    return html.escape("" if v is None else str(v), quote=True)


# --------------------------------------------------------------------------- #
# Small components
# --------------------------------------------------------------------------- #

STATUS_LABEL = {
    "broken": "Broken",
    "risk": "At risk",
    "pass": "Passing",
    "unchecked": "Not checked",
}


SIGNAL_LABELS = {"ai_bot_robots": "AI crawlers allowed in robots.txt", "faq_schema": "FAQ / QA schema",
                 "extractable_definition": "Extractable heading structure", "llms_txt": "/llms.txt published",
                 "llms_full_txt": "/llms-full.txt published"}
_ICONS = re.compile(r"[●▲✓○✗]\s*")


def status(kind: str, label: Optional[str] = None) -> str:
    """Plain-word status. Colour is used only for 'broken'; everything else stays in ink."""
    text = _ICONS.sub("", label or STATUS_LABEL.get(kind, kind)).strip()
    return f'<span class="st {kind}">{esc(text)}</span>'


def score_cell(score: Optional[float], unmeasured_label: str = "Not scored") -> str:
    if score is None:
        return f'<span class="muted">{esc(_ICONS.sub("", unmeasured_label))}</span>'
    return f"<b>{fmt_score(score)}</b>"


def band_status(score: Optional[float]) -> str:
    b = band_for(score)
    return status(b, {"broken": "Weak", "risk": "Needs work", "pass": "Healthy", "unchecked": "Not scored"}[b])


def table(headers: List[Tuple[str, str]], rows: List[str], cls: str = "") -> str:
    """headers: [(label, style)]; rows are pre-rendered <tr> strings."""
    if not rows:
        return ""
    th = "".join(f'<th style="{st}">{esc(h)}</th>' if st else f"<th>{esc(h)}</th>" for h, st in headers)
    return f'<table class="{cls}"><thead><tr>{th}</tr></thead><tbody>{"".join(rows)}</tbody></table>'


def tr(*cells: str, triage: str = "") -> str:
    attr = f' data-triage="{triage}"' if triage else ""
    return f"<tr{attr}>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"


def anchor(aid: str) -> str:
    return f'<span class="anchor" id="{aid}">@@A:{aid}@@</span>'


def kpis(items: List[Tuple[str, str, str]]) -> str:
    cells = "".join(f'<div class="kpi"><small>{esc(a)}</small><strong>{b}</strong><em>{esc(c)}</em></div>' for a, b, c in items)
    return f'<div class="kpis" style="grid-template-columns:repeat({len(items)},1fr)">{cells}</div>'


def passing_strip(label: str, names: List[str]) -> str:
    names = [n for n in dict.fromkeys(names) if n]
    if not names:
        return ""
    shown = "; ".join(names[:14]) + ("; and others" if len(names) > 14 else "")
    return f'<p class="passing" data-triage="pass"><b>Passing {esc(label.split()[0])} {esc(" ".join(label.split()[1:]).lower())}.</b> {esc(shown)}.</p>'


def chapter_open(aid: str, kicker: str, title: str, thesis: str) -> str:
    return (f'<section class="chapter">{anchor(aid)}<div class="kicker">{esc(kicker)}</div>'
            f'<h2>{esc(title)}</h2><div class="bar"></div>'
            + (f'<p class="thesis">{esc(thesis)}</p>' if thesis else ""))


def bullets(items: List[str]) -> str:
    items = [i for i in items if i]
    if not items:
        return '<span class="muted">None recorded.</span>'
    if len(items) == 1:
        return esc(items[0])
    return '<ul class="tight">' + "".join(f"<li>{esc(i)}</li>" for i in items) + "</ul>"


# --------------------------------------------------------------------------- #
# Finding card (six-part story)
# --------------------------------------------------------------------------- #


def finding_card(f: BookFinding, *, for_pdf: bool, show_figure: bool = True) -> str:
    """One finding as an editorial entry: heading, one meta line, run-in paragraphs."""
    meta = [status(f.triage), f"{f.severity.title()} severity", f.priority, f"Owner: {f.owner}"]
    if f.effort:
        meta.append(f"Effort {f.effort}" + (f" ({f.hours})" if f.hours else ""))
    if f.window:
        meta.append(f.window)
    meta.append(f"{f.affected_count} of {f.sample_size} URLs" if f.sample_size else f"{f.affected_count} URLs")
    if f.merged_count > 1:
        meta.append(f"{f.merged_count} detections merged")
    meta_html = " · ".join(m if m.startswith("<span") else esc(m) for m in meta)

    paras = [f"<p><b>What we found.</b> {esc(f.problem)}</p>"]

    impact = f.impact
    extra = []
    if f.impact_outcomes:
        extra.append("Affects " + ", ".join(f.impact_outcomes) + ".")
    if f.who_affected:
        extra.append(f"Most affected: {f.who_affected}.")
    if impact or extra:
        paras.append(f"<p><b>Why it matters.</b> {esc(' '.join(x for x in [impact] + extra if x))}</p>")

    why = []
    if f.root_cause:
        why.append(f.root_cause.rstrip(".") + ".")
    if f.related:
        why.append("Related observations merged here: " + "; ".join(r.rstrip(".") for r in f.related) + ".")
    if getattr(f, "merged_ids", None):
        why.append(f"Also reported by {len(f.merged_ids)} other detector(s); merged here as one defect.")
    ev_state = getattr(f, "evidence_state", "OBSERVED")
    why.append(f"Evidence: {getattr(f, 'evidence_label', 'Observed')}"
               + (" (single source, not independently corroborated)" if ev_state == "OBSERVED" else "") + ".")
    if f.confidence_label or f.confidence is not None:
        c = re.sub(r"\s*confidence$", "", f.confidence_label.lower()) if f.confidence_label else ""
        # Only the canonical evidence state may claim verification (G-03).
        if ev_state != "VERIFIED":
            c = re.sub(r"\b(verified|confirmed)\b", "", c).strip()
        if f.confidence is not None:
            c = (c + f" ({f.confidence:.2f})").strip()
        if c:
            why.append(f"Confidence: {c}.")
    if why:
        paras.append(f"<p><b>Why it was flagged.</b> {esc(' '.join(why))}</p>")
    if f.ai_review:
        paras.append(f'<p class="small"><span class="ai-mark">AI review</span> {esc(f.ai_review)}</p>')

    ev = []
    if f.expected:
        ev.append(f'<p class="ev-line"><i>Expected:</i> {esc(f.expected)}</p>')
    for e in f.evidence[:3]:
        where = " · ".join(x for x in (e.path if e.path != "site" else "site-wide", e.selector) if x)
        if e.text.lstrip().startswith("<"):
            ev.append(f'<p class="ev-line"><i>{esc(where)}</i></p><pre class="snip">{esc(e.text)}</pre>')
        else:
            ev.append(f'<p class="ev-line"><i>{esc(where)}:</i> {esc(e.text)}</p>')
    more = len(f.evidence) - 3
    tail = []
    if more > 0:
        tail.append(f"{more} further record{'s' if more != 1 else ''} in Appendix C")
    if f.evidence_ids:
        tail.append("Evidence IDs " + ", ".join(f.evidence_ids[:5]) + (f" and {len(f.evidence_ids) - 5} more" if len(f.evidence_ids) > 5 else ""))
    if tail:
        ev.append(f'<p class="ev-line muted">{esc("; ".join(tail))}.</p>')
    if show_figure and f.screenshot and "not anchored" not in f.screenshot_note:
        ev.append(f'<figure class="figure thumb"><img src="{f.screenshot}" alt=""><figcaption>{esc(f.screenshot_note)}</figcaption></figure>')
    if ev:
        paras.append('<div class="evidence"><p class="ev-head">Evidence</p>' + "".join(ev) + "</div>")

    if f.copy_rec:
        paras.append(copy_rec_block(f.copy_rec))
    if f.action:
        fix = f"<p><b>How to fix.</b> {esc(f.action)}</p>"
        if f.steps:
            fix += '<ol class="steps">' + "".join(f"<li>{esc(x)}</li>" for x in f.steps[:6]) + "</ol>"
        paras.append(fix)
    if f.patch:
        if f.patch.withheld_reason:
            paras.append(f'<p class="muted small">Code patch withheld: {esc(f.patch.withheld_reason)}</p>')
        else:
            body = (f"<!-- before -->\n{f.patch.before}\n\n" if f.patch.before else "") + f"<!-- after -->\n{f.patch.after}"
            label = f"Patch for {f.patch.target}" if f.patch.target else "Implementation patch"
            paras.append(f'<p class="ev-line"><i>{esc(label)}</i></p><pre class="snip">{esc(body)}</pre>')

    if f.verification:
        if len(f.verification) == 1:
            paras.append(f"<p><b>How to verify.</b> {esc(f.verification[0])}</p>")
        else:
            paras.append("<p><b>How to verify.</b></p><ul class=\"steps\">" + "".join(f"<li>{esc(v)}</li>" for v in f.verification) + "</ul>")
    if f.review_note:
        paras.append(f'<p class="small"><span class="ai-mark">Review</span> {esc(f.review_note)}</p>')
    qg = f.quality or {}
    if qg.get("outcome"):
        lab = {"APPROVED": ("pass", "Approved"), "NEEDS_REVISION": ("risk", "Needs revision"),
               "INSUFFICIENT_EVIDENCE": ("broken", "Insufficient evidence"), "MANUAL_REVIEW_REQUIRED": ("risk", "Manual review required"),
               "REJECTED": ("broken", "Rejected")}.get(qg["outcome"], ("unchecked", qg["outcome"]))
        failed = ", ".join(k.replace("_", " ") for k in (qg.get("failed") or []))
        txt = ("" if qg["outcome"] == "APPROVED" else esc(qg.get("reason", "")))
        if failed and qg["outcome"] != "APPROVED":
            txt += f" <span class='muted'>(failed: {esc(failed)})</span>"
        if qg.get("verification_method"):
            txt += f" <b>Independent retest:</b> {esc(qg['verification_method'])}"
        paras.append(f'<p class="small"><span class="ai-mark">Quality control</span> {status(lab[0], lab[1])} {txt}</p>')
    if f.limitations:
        paras.append(f'<p class="muted small"><b>Limitations.</b> {esc(f.limitations)}</p>')
    if f.connector_note:
        paras.append(f'<p class="muted small">{esc(f.connector_note)}</p>')

    return (
        f'<article class="finding" data-triage="{f.triage}">{anchor("f-" + f.display_id.lower())}'
        f'<div class="f-top"><h4 class="f-title"><span class="f-id">{esc(f.display_id)}</span> {esc(f.title)}</h4>'
        f'<p class="f-meta">{meta_html}</p></div>'
        + "".join(paras) + "</article>"
    )


_EL_LABEL = {"h1": "H1", "title": "Title", "meta_description": "Meta description"}


def copy_rec_block(cr: Dict[str, Any]) -> str:
    """Observed -> Diagnosis -> Recommended -> Further content required -> Verification (illustrative)."""
    label = _EL_LABEL.get(str(cr.get("element") or ""), "Copy")
    rows = []
    if cr.get("url"):
        rows.append(f'<p class="ev-line"><i>Page:</i> <span class="mono">{esc(url_path(cr.get("url")))}</span></p>')
    if cr.get("observed"):
        rows.append(f'<p class="ev-line"><i>Observed:</i> the {esc(label)} is “{esc(cr.get("observed"))}”.</p>')
    if cr.get("diagnosis"):
        rows.append(f'<p class="ev-line"><i>Diagnosis:</i> {esc(cr.get("diagnosis"))}</p>')
    if cr.get("recommended"):
        rows.append(f'<p class="ev-line"><i>Recommended {esc(label)}:</i> “{esc(cr.get("recommended"))}”</p>')
    elif cr.get("rejected"):
        rows.append(f'<p class="ev-line"><i>Recommended {esc(label)}:</i> not given. The drafted copy repeated the current '
                    f'text or only added generic words, so it was withheld; write it from the content listed below.</p>')
    fc = [x for x in (cr.get("further_content_required") or []) if x]
    if fc:
        rows.append('<p class="ev-line"><i>Further content required:</i></p><ul class="tight">'
                    + "".join(f"<li>{esc(x)}</li>" for x in fc) + "</ul>")
    if cr.get("verification"):
        rows.append(f'<p class="ev-line"><i>Verification:</i> {esc(cr.get("verification"))}</p>')
    rows.append(f'<p class="ev-line muted">{esc(cr.get("note") or "Illustrative recommendation, not a claim that the suggested copy is automatically the best-performing version.")}</p>')
    return '<div class="evidence"><p class="ev-head">Search-intent copy recommendation</p>' + "".join(rows) + "</div>"


def findings_section(findings: List[BookFinding], *, for_pdf: bool, heading: str) -> str:
    if not findings:
        return f'<h3>{esc(heading)}</h3><p class="muted">No issues were recorded for this area in the inspected sample.</p>'
    broken = [f for f in findings if f.triage == "broken"]
    risk = [f for f in findings if f.triage == "risk"]
    out = [f'<h3>{esc(heading)}</h3><p class="small muted">{len(broken)} broken and {len(risk)} at risk, broken first.</p>']
    out += [finding_card(f, for_pdf=for_pdf) for f in broken + risk]
    return "".join(out)


def check_ledger(checks: List[Any], label: str) -> str:
    rows = []
    order = {"broken": 0, "risk": 1, "pass": 2}
    for c in sorted([c for c in checks if c.status != "unchecked"], key=lambda c: (order.get(c.status, 9), c.category, c.name)):
        rows.append(tr(esc(c.name), f'<span class="small muted">{esc(c.category)}</span>', esc(c.observed or "—"),
                       f'<span class="mono">{esc(c.sample or "—")}</span>', status(c.status), triage=c.status))
    unchecked = len([c for c in checks if c.status == "unchecked"])
    if not rows:
        return ""
    return (f"<h3>Measured check ledger · {esc(label)}</h3>"
            f'<p class="small muted">Rule-by-rule results from the scoring engine. {unchecked} further check(s) could not be measured in this run and are listed in Appendix D.</p>'
            + table([("Check", "width:30%"), ("Area", "width:13%"), ("Observed", ""), ("Sample", "width:10%"), ("Result", "width:11%")], rows))


# --------------------------------------------------------------------------- #
# Shared blocks
# --------------------------------------------------------------------------- #


def connectors_rows(d: BookData) -> List[str]:
    r = d.report
    gp = g(r, "google_performance") or {}
    rows = []
    cs = g(r, "crawl_summary") or {}
    inv = g(r, "canonical_crawl_inventory") or {}
    cov = f"{d.pages_inspected} of {d.urls_discovered:,} URLs" if d.urls_discovered else f"{d.pages_inspected} URLs"
    if d.coverage_pct is not None:
        cov += f" ({d.coverage_pct}%)"
    via = []
    if g(inv, "discovered_via_sitemap"):
        via.append(f"{g(inv, 'discovered_via_sitemap')} via sitemap")
    if g(inv, "discovered_via_links"):
        via.append(f"{g(inv, 'discovered_via_links')} via links")
    dcs = g(cs, "deep_crawl_sample") or {}
    if dcs.get("audited"):
        why = g(dcs, "by_reason") or {}
        parts = [f"{why[k]} {label}" for k, label in (("traffic", "highest-traffic"), ("changed", "changed since the last crawl"),
                                                      ("defect", "carrying a site-wide defect"), ("sitemap", "recently updated in the sitemap"))
                 if why.get(k)]
        rows.append(tr("<b>Pages chosen from the whole-site crawl</b>", f'<span class="mono">{dcs["audited"]} pages</span>',
                       esc(f"Read first because they are: {', '.join(parts)}. "
                           f"{dcs.get('site_findings', 0)} site-wide defect(s) were measured over every crawled page "
                           f"(deep crawl {dcs.get('job_id')}) and are included in the findings.")))
    rows.append(tr("<b>Crawl & sample</b>", f'<span class="mono">{esc(cov)}</span>',
                   esc("Representative sample; findings describe inspected pages, not the whole site."
                       + (f" Discovery: {', '.join(via)}." if via else "")
                       + (" Sitemap and robots.txt found." if g(cs, "sitemap_found") and g(cs, "robots_txt_found") else ""))))

    def conn(name: str, state: str, scope: str) -> None:
        measured = state in ("CONNECTED", "MEASURED", "AVAILABLE")
        rows.append(tr(f"<b>{esc(name)}</b>", status("pass" if measured else "unchecked", human(state)), esc(scope)))

    sc = g(gp, "search_console") or {}
    conn("Google Search Console", str(g(sc, "state", "NOT_CONNECTED")), "Indexed pages, queries, impressions, CTR and positions.")
    ga = g(gp, "analytics") or {}
    conn("Google Analytics 4", str(g(ga, "state", "NOT_CONNECTED")), "Sessions, AI referrals, engagement and conversions.")
    crux = next((v for v in (g(r, "evidence_ledger", {}) or {}).values() if str(g(v, "analyzer", "")) == "crux"), None)
    if crux:
        rows.append(tr("<b>Chrome UX Report (field data)</b>", status("pass", "Measured"), esc(clean(g(crux, "text")))))
    else:
        conn("Chrome UX Report (field data)", "NOT_CONNECTED", "28-day real-user LCP, INP and CLS.")
    av = g(r, "ai_visibility_scorecard") or {}
    av_state = str(g(av, "status", "NOT_MEASURED"))
    fails = g(av, "failed_runs", 0) or 0
    note = "Live prompts across ChatGPT, Perplexity, Gemini and others."
    if fails and not g(av, "successful_runs"):
        note = (f"{fails} live engine runs were attempted ({g(av, 'queries', '?')} queries × {g(av, 'repeats', '?')} repeats) and none returned "
                "a usable response. Errors are excluded, not counted as missing citations.")
    conn("Live AI answer engines", av_state, note)
    back = next((c for c in d.capabilities if c.cid == "backlink_intelligence"), None)
    if back:
        conn("Backlinks & authority", back.status, "Referring domains and third-party authority.")
    return rows


def scorecard_rows(d: BookData, pillars: Tuple[str, ...]) -> List[str]:
    rows = []
    for p in pillars:
        caps = d.pillar_caps(p)
        measured = len([c for c in caps if c.status in ("MEASURED", "PARTIAL")])
        fs = d.pillar_findings(p)
        nb = len([f for f in fs if f.triage == "broken" and f.pillar == p])
        nr = len([f for f in fs if f.triage == "risk" and f.pillar == p])
        rows.append(tr(f"<b>{esc(PILLAR_NAMES[p])}</b>", score_cell(d.pillar_scores.get(p)),
                       f'<span class="mono">{esc(grade_for(d.pillar_scores.get(p)))}</span>',
                       band_status(d.pillar_scores.get(p)),
                       f'<span class="mono">{measured}/{len([c for c in caps if c.status != "NOT_APPLICABLE"])}</span>',
                       f'<span class="mono">{nb} · {nr}</span>'))
    return rows


def broken_now_table(findings: List[BookFinding], limit: int = 12) -> str:
    broken = [f for f in findings if f.triage == "broken"][:limit]
    if not broken:
        return '<p class="muted">No high-severity defects were recorded in the inspected sample.</p>'
    rows = [tr(status("broken"), f'<a class="mono" href="#f-{f.display_id.lower()}">{esc(f.display_id)}</a>',
               f"<b>{esc(f.title)}</b>", f'<span class="mono">{f.affected_count}/{f.sample_size or "?"}</span>',
               esc(f.owner), f'<span class="mono">{esc(f.priority)}</span>', triage="broken") for f in broken]
    return table([("Triage", "width:11%"), ("ID", "width:9%"), ("Defect", ""), ("URLs", "width:8%"),
                  ("Owner", "width:17%"), ("Pri", "width:6%")], rows)


def causal_chains_section(d: BookData, pillar: Optional[str]) -> str:
    """Render AI-synthesized causal diagnostic chains linking symptoms to root causes."""
    chains = g(d.report, "causal_diagnostic_chains", []) or []
    if not chains:
        return ""
    pillar_cats = {
        "SEO": {"SEO", "TECHNICAL_SEO", "ON_PAGE_SEO", "CONTENT", "SCHEMA"},
        "GEO": {"GEO", "AI_SEARCH", "SCHEMA"},
        "AEO": {"AEO", "AI_SEARCH", "GEO"},
        "CRO": {"CRO", "UX_CONVERSION", "CONVERSION", "TRUST"},
    }
    if pillar:
        allowed = pillar_cats.get(pillar, {pillar})
        chains = [c for c in chains if str(g(c, "primary_category", "")).upper() in allowed]
    if not chains:
        return ""
    rows = []
    for c in chains[:8]:
        symptoms = "; ".join(clean(s, 140) for s in (g(c, "observed_symptoms", []) or [])[:3] if clean(s))
        rc = clean(g(c, "inferred_root_cause") or g(c, "root_cause"), 260)
        rows.append(tr(
            f"<b>{esc(clean(g(c, 'title'), 120))}</b><br><span class='small muted'>{esc(human(g(c, 'primary_category')))}</span>",
            f'<span class="small">{esc(symptoms or "—")}</span>',
            f'<span class="small">{esc(rc or "—")}</span>',
        ))
    return (
        "<h3>Causal root-cause chains</h3>"
        '<p class="small muted">Cross-signal causal bottlenecks synthesized from verified audit evidence.</p>'
        + table([("Bottleneck", "width:26%"), ("Observed symptoms", "width:34%"), ("Inferred root cause", "")], rows)
    )


_SEED_UI = re.compile(r"^(lets?|let's|get|contact|send|submit|request|learn|read|view|see|explore|discover|join|apply|"
                      r"click|book|call|start|sign|log|menu|home|about|our|the|beyond|welcome|operational|sentient|hyper)\b", re.I)


def clean_seed_keywords(seeds: List[Any], brand: str) -> List[str]:
    """Keep topic-like seeds; drop single fragments, CTA/UI labels, slogans and the brand name."""
    brand_l = _norm_words(brand)
    out: List[str] = []
    for k in seeds:
        t = clean(k, 80)
        words = t.split()
        if len(words) < 2 and not re.search(r"[a-z]{4,}(ing|ity|ics|ment|tion|ware)$", t.lower()):
            continue
        if _SEED_UI.match(t) or (t.isupper() and len(words) <= 3):
            continue
        if brand_l and _norm_words(t) in (brand_l, brand_l.replace(" ", "")):
            continue
        if t.lower() not in [x.lower() for x in out]:
            out.append(t)
    return out


def _norm_words(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", str(s or "").lower())).strip()


def _sat_status(v: str) -> str:
    return {"satisfied": status("pass", "Satisfied"), "partly": status("risk", "Partly"),
            "not_satisfied": status("broken", "Not satisfied")}.get(v or "", status("unchecked", "Unknown"))


def seo_intelligence_section(d: BookData, label: str) -> str:
    """Search intent, content depth, on-page copy, internal linking, structured data and competitor content."""
    si = g(d.report, "seo_intelligence") or {}
    head = f"<h3>{esc(label)} Search intent, content depth &amp; internal linking</h3>"
    pages = [p for p in (g(si, "pages", []) or []) if isinstance(p, dict)]
    if not si or not pages:
        reason = g(si, "error") and "the analysis failed in this run" or "this run was produced before this analysis existed or it did not run"
        return head + (f'<p class="note"><b>Not analysed.</b> Search intent, content depth, internal-link and structured-data '
                       f'reasoning is not available because {esc(reason)}. Re-run the audit to produce it.</p>')
    out = [head]
    sm = g(si, "summary") or {}
    out.append('<p class="small">Each indexable page was read in full and judged against the search intent of the people it '
               'is meant for. Quotes are verbatim from the crawled page; quotes the page does not contain were discarded '
               f'({int(sm.get("quotes_or_items_removed", 0) or 0)} removed). {esc(g(si, "disclaimer") or "")}</p>')
    out.append(kpis([
        ("Pages analysed", str(sm.get("pages_analysed", 0)), f"{sm.get('pages_skipped', 0)} skipped with reason"),
        ("Intent satisfied", f"{sm.get('intent_satisfied', 0)}", f"{sm.get('intent_partly', 0)} partly · {sm.get('intent_not_satisfied', 0)} not"),
        ("Unsupported claims", str(sm.get("unsupported_claims", 0)), "quoted from the pages"),
        ("Link recommendations", str(sm.get("link_recommendations", 0)), f"{sm.get('weakly_connected_pages', 0)} weakly connected pages"),
    ]))

    analysed = [p for p in pages if p.get("status") == "analysed"]
    rows = []
    for p in analysed:
        it = p.get("search_intent") or {}
        pr = it.get("primary") or {}
        mm = (it.get("mismatches") or [{}])[0].get("issue") if it.get("mismatches") else ""
        rows.append(tr(f'<span class="mono">{esc(url_path(p.get("url")))}</span>',
                       esc(f"{human(pr.get('intent_type') or '—')} · {pr.get('searcher') or ''}"),
                       _sat_status(it.get("satisfaction")), f'<span class="small">{esc(mm or "—")}</span>',
                       triage={"satisfied": "pass", "partly": "risk", "not_satisfied": "broken"}.get(it.get("satisfaction") or "", "")))
    if rows:
        out.append("<h4>Search intent by page</h4>")
        out.append(table([("URL", "width:22%"), ("Primary intent · searcher", "width:30%"), ("Satisfied", "width:13%"), ("Main mismatch", "")], rows))

    for p in analysed:
        out.append(_seo_page_dossier(p))

    out.append(_internal_linking_block(si, analysed))
    out.append(_competitor_block(g(si, "competitor") or {}))
    skipped = [p for p in pages if p.get("status") != "analysed"]
    if skipped:
        out.append("<h4>Pages not analysed</h4>" + bullets([f"{url_path(p.get('url'))}: {p.get('reason') or p.get('status')}" for p in skipped]))
    return "".join(out)


def _seo_page_dossier(p: Dict[str, Any]) -> str:
    it = p.get("search_intent") or {}
    pr = it.get("primary") or {}
    ct = p.get("content") or {}
    out = [f'<div class="finding"><h4 class="f-title"><span class="f-id">{esc(url_path(p.get("url")))}</span> '
           f'{esc(p.get("page_role") or "")}</h4>']
    intent_txt = (f"Primary: {human(pr.get('intent_type') or '')} — {pr.get('searcher') or ''} looking for "
                  f"{pr.get('query_theme') or 'this topic'}; they need {pr.get('need') or '—'}.")
    sec = "; ".join(f"{human(x.get('intent_type'))} ({x.get('searcher')}: {x.get('need')})" for x in it.get("secondary") or [])
    out.append(f"<p><b>Search intent.</b> {esc(intent_txt)}" + (f" Secondary: {esc(sec)}." if sec else "")
               + f" Verdict: {_sat_status(it.get('satisfaction'))} {esc(it.get('satisfaction_reasoning') or '')}</p>")
    for m in it.get("mismatches") or []:
        q = f" Evidence: “{m.get('evidence_quote')}”." if m.get("evidence_quote") else ""
        out.append(f'<p class="ev-line"><i>Mismatch:</i> {esc(m.get("issue"))}{esc(q)} {esc(m.get("consequence") or "")}</p>')

    depth = {"sufficient_for_intent": "sufficient for the intent", "insufficient_for_intent": "insufficient for the intent",
             "unclear": "unclear"}.get(ct.get("depth_verdict") or "", "unclear")
    exp = ct.get("expertise") or {}
    out.append(f"<p><b>Content depth.</b> Coverage is {esc(depth)}. {esc(ct.get('depth_reasoning') or '')} "
               f"Expertise: {esc(exp.get('verdict') or '—')}. {esc(exp.get('reasoning') or '')}</p>")
    if ct.get("covered_subtopics"):
        out.append(f'<p class="ev-line"><i>Covered:</i> {esc("; ".join(ct["covered_subtopics"]))}</p>')
    if ct.get("missing_subtopics"):
        out.append('<p class="ev-line"><i>Missing subtopics:</i></p><ul class="tight">' + "".join(
            f"<li><b>{esc(x.get('topic'))}</b> — {esc(x.get('why_needed'))}</li>" for x in ct["missing_subtopics"]) + "</ul>")
    if ct.get("missing_buyer_questions"):
        out.append('<p class="ev-line"><i>Unanswered questions:</i></p><ul class="tight">' + "".join(
            f"<li>{esc(x.get('question'))} <span class='muted'>— {esc(x.get('why'))}</span></li>" for x in ct["missing_buyer_questions"]) + "</ul>")
    if ct.get("unsupported_claims"):
        out.append('<p class="ev-line"><i>Unsupported claims:</i></p><ul class="tight">' + "".join(
            f"<li>“{esc(x.get('quote'))}” — {esc(x.get('why_unsupported'))} <span class='muted'>Needs: {esc(x.get('support_needed'))}</span></li>"
            for x in ct["unsupported_claims"]) + "</ul>")
    if ct.get("vague_passages"):
        out.append('<p class="ev-line"><i>Vague passages:</i></p><ul class="tight">' + "".join(
            f"<li>“{esc(x.get('quote'))}” — {esc(x.get('problem'))}</li>" for x in ct["vague_passages"]) + "</ul>")

    op_rows = []
    for o in p.get("on_page") or []:
        lab = _EL_LABEL.get(o.get("element"), o.get("element"))
        if o.get("verdict") == "keep":
            rec = '<span class="muted">Keep as is</span>'
        elif o.get("recommended"):
            rec = f"“{esc(o.get('recommended'))}”"
        else:
            rec = '<span class="muted">Copy to be written from the content listed (draft withheld: it repeated the current text or only added generic words)</span>'
        more = "; ".join(o.get("further_content_required") or [])
        op_rows.append(tr(f"<b>{esc(lab)}</b>", f'<span class="small">“{esc(o.get("observed") or "—")}”</span>',
                          f'<span class="small">{esc(o.get("diagnosis") or "")}</span>',
                          f'<span class="small">{rec}' + (f"<br><span class='muted'>Further content: {esc(more)}</span>" if more else "") + "</span>",
                          triage="pass" if o.get("verdict") == "keep" else "risk"))
    if op_rows:
        out.append(table([("Element", "width:11%"), ("Observed", "width:22%"), ("Diagnosis", "width:31%"), ("Recommendation (illustrative)", "")], op_rows))
        ver = [o.get("verification") for o in p.get("on_page") or [] if o.get("verification")]
        if ver:
            out.append(f'<p class="ev-line"><i>Verification:</i> {esc(ver[0])}</p>')

    sd = p.get("structured_data") or {}
    sd_lines = []
    for c in sd.get("current") or []:
        iss = "; ".join(c.get("issues") or []) or "no issues noted"
        sd_lines.append(f"Present: {c.get('type')} (matches visible content: {c.get('matches_visible_content')}) — {iss}")
    for e in sd.get("eligible") or []:
        props = ", ".join(e.get("required_properties") or [])
        sd_lines.append(f"{'Extend' if e.get('already_present') else 'Eligible'}: {e.get('type')} — visible basis “{e.get('visible_basis')}”"
                        + (f"; properties: {props}" if props else "") + (f". Risk: {e.get('risk')}" if e.get("risk") else ""))
    for e in sd.get("not_recommended") or []:
        sd_lines.append(f"Do not add: {e.get('type')} — {e.get('reason')}")
    if sd_lines:
        out.append("<p><b>Structured data.</b></p>" + bullets(sd_lines))
    tech = [f"{human(t.get('issue'))}: {t.get('observation')}" + (f" Dependency: {t.get('dependency')}" if t.get("dependency") else "")
            + (f" Risk: {t.get('risk')}" if t.get("risk") else "") for t in p.get("technical") or []]
    if tech:
        out.append("<p><b>Technical dependencies.</b></p>" + bullets(tech))
    if p.get("limitations"):
        out.append(f'<p class="muted small"><b>Limitations.</b> {esc(p.get("limitations"))}</p>')
    out.append("</div>")
    return "".join(out)


def _internal_linking_block(si: Any, analysed: List[Dict[str, Any]]) -> str:
    lg = g(si, "link_graph") or {}
    out = ["<h4>Internal linking intelligence</h4>"]
    if not g(lg, "measured"):
        out.append('<p class="note"><b>Link graph not measured.</b> The crawl did not record internal links between the '
                   'sampled pages, so orphan and weak-connection analysis is not possible for this run.</p>')
    else:
        out.append(f'<p class="small">{esc(g(lg, "pages"))} crawled pages, {esc(g(lg, "edges"))} internal links between them. '
                   f'{esc(g(lg, "method"))}</p>')
        facts = []
        if g(lg, "orphans"):
            facts.append("No inbound links from any crawled page: " + ", ".join(url_path(u) for u in g(lg, "orphans")))
        if g(lg, "weakly_connected"):
            facts.append("Reached only through site-wide navigation/footer, with no in-content links: "
                         + ", ".join(url_path(u) for u in g(lg, "weakly_connected")[:12]))
        pairs = g(lg, "unlinked_related_pairs", []) or []
        if pairs:
            facts.append(f"{len(pairs)} pair(s) of related service pages do not link to each other in content, e.g. "
                         + "; ".join(f"{url_path(a)} ↔ {url_path(b)}" for a, b in pairs[:4]))
        out.append(bullets(facts) if facts else '<p class="small muted">No orphan or weakly connected pages in the sample.</p>')
    recs = [lk for p in analysed for lk in (p.get("internal_links") or [])]
    seen, rows = set(), []
    for lk in recs:
        key = (lk.get("source_url"), lk.get("destination_url"))
        if key in seen:
            continue
        seen.add(key)
        rows.append(tr(f'<span class="mono">{esc(url_path(lk.get("source_url")))}</span>', f'<span class="mono">{esc(url_path(lk.get("destination_url")))}</span>',
                       f"“{esc(lk.get('anchor_text'))}”", f'<span class="small">{esc(lk.get("placement"))}. {esc(lk.get("reason"))}</span>'))
    if rows:
        out.append(table([("Source page", "width:20%"), ("Destination", "width:20%"), ("Anchor text", "width:20%"), ("Placement · reason", "")], rows[:24]))
    return "".join(out)


def _competitor_block(c: Any) -> str:
    out = ["<h4>Competitor content intelligence</h4>"]
    st = g(c, "status")
    if st != "compared":
        out.append(f'<p class="note"><b>Competitor findings unavailable.</b> {esc(g(c, "note") or "Competitor data was not collected.")}</p>')
        return "".join(out)
    rows = [tr(esc(g(t, "topic")), esc(", ".join(url_path(u) for u in g(t, "competitor_urls", []) or [])),
               esc(human(g(t, "our_coverage"))), f'<span class="mono">{esc(url_path(g(t, "our_url")) or "—")}</span>')
            for t in g(c, "topics_competitors_cover", []) or []]
    if rows:
        out.append(table([("Topic competitors cover", "width:34%"), ("Competitor page", "width:26%"), ("Our coverage", "width:14%"), ("Our page", "")], rows))
    pos = [f"{url_path(g(x, 'competitor_url'))}: they position as {g(x, 'their_positioning')}; we position as {g(x, 'our_positioning')}. Gap: {g(x, 'differentiation_gap')}"
           for x in g(c, "positioning", []) or []]
    if pos:
        out.append("<p><b>Positioning and differentiation.</b></p>" + bullets(pos))
    opp = [f"{g(x, 'opportunity')}" + (f" ({url_path(g(x, 'target_url'))})" if g(x, "target_url") else "") + (f" — {g(x, 'basis')}" if g(x, "basis") else "")
           for x in g(c, "opportunities", []) or []]
    if opp:
        out.append("<p><b>Opportunities to be more useful.</b></p>" + bullets(opp))
    if g(c, "limitations"):
        out.append(f'<p class="muted small">{esc(g(c, "limitations"))}</p>')
    return "".join(out)


def derived_intelligence_section(d: BookData) -> str:
    """Render quantitative derived intelligence metrics with their formulas and evidence counts."""
    # Topic/intent "coverage" formulas (token counts, CTA presence) are not intent or topical analysis;
    # they are replaced by the search-intent & content intelligence section.
    items = [m for m in (g(d.report, "derived_intelligence", []) or [])
             if str(g(m, "name") or g(m, "metric_id") or "").lower().replace("dm_", "") not in ("topic_coverage", "intent_coverage")]
    if not items:
        return ""
    rows = []
    for m in items[:10]:
        ev_ids = g(m, "input_evidence_ids", []) or []
        rows.append(tr(
            f"<b>{esc(human(g(m, 'name') or g(m, 'metric_id')))}</b>",
            score_cell(g(m, "score")),
            f'<span class="mono small">{esc(clean(g(m, "formula"), 120) or "—")}</span>',
            f'<span class="mono">{len(ev_ids)}</span>',
        ))
    return (
        "<h3>Derived quantitative intelligence</h3>"
        '<p class="small muted">Heuristic indicators computed from page features. They are not measures of content quality.</p>'
        + table([("Metric", "width:26%"), ("Score", "width:14%"), ("Formula", ""), ("Evidence", "width:10%")], rows)
    )


def five_dim_ai_visibility_section(d: BookData) -> str:
    """Render the 5-dimension AI visibility model when present."""
    fd = g(d.report, "five_dimension_ai_visibility") or {}
    dims = [
        ("Knowledge coverage", g(fd, "knowledge_coverage")),
        ("Retrieval coverage", g(fd, "retrieval_coverage")),
        ("Evidence quality", g(fd, "evidence_quality")),
        ("Answer grounding", g(fd, "answer_grounding")),
        ("Citation quality", g(fd, "citation_quality")),
    ]
    measured = [(k, v) for k, v in dims if v is not None]
    if not measured:
        return ""
    rows = [tr(f"<b>{esc(k)}</b>", score_cell(v), band_status(v), triage=band_for(v)) for k, v in measured]
    return (
        "<h4>Five-dimension AI visibility</h4>"
        + table([("Dimension", "width:42%"), ("Score", "width:24%"), ("Band", "")], rows)
    )


# --------------------------------------------------------------------------- #
# Issue register blocks (summary + top items in chapters; full lists in App. F–J)
# --------------------------------------------------------------------------- #

CHAPTER_ISSUE_LIMIT = 12


def tier_status(tier: str) -> str:
    return status(tier_triage(tier), TIER_LABEL.get(tier, tier.title()))


def _reg(d: BookData) -> Optional[IssueRegister]:
    return d.register if isinstance(d.register, IssueRegister) else None


def issue_summary_table(d: BookData, pillars: Tuple[str, ...], include_total: bool) -> str:
    reg = _reg(d)
    if reg is None:
        return ""
    rows = []
    keys = ([None] if include_total else []) + list(pillars)
    for p in keys:
        c = reg.tier_counts(p)
        cells = [f'<span class="mono">{c[t]}</span>' for t in TIERS]
        label = "All pillars" if p is None else PILLAR_NAMES[p]
        rows.append(tr(f"<b>{esc(label)}</b>", *cells, f'<span class="mono">{len(reg.passed_for(p))}</span>',
                       f'<span class="mono">{len(reg.not_tested_for(p))}</span>', f'<span class="mono">{len(reg.hypotheses_for(p))}</span>',
                       triage="broken" if c["CRITICAL"] or c["HIGH"] else ("risk" if sum(c.values()) else "pass")))
    return (table([("Scope", "width:22%"), ("Critical", ""), ("High", ""), ("Medium", ""), ("Low", ""), ("Minor", ""),
                   ("Passed", ""), ("Not tested", ""), ("Unverified", "")], rows)
            + '<p class="small muted">Distinct issues: confirmed findings plus every measured issue not already covered by a finding. '
              'Rows that only add per-URL detail to a finding are not counted twice. Unverified hypotheses are counted separately and are never mixed with findings. '
              'Every issue, with each affected URL, is listed in Appendix F; the source-by-source reconciliation is in Appendix J.</p>')


def _issue_rows(issues: List[Issue]) -> List[str]:
    rows = []
    for i in issues:
        ref = f'<a class="mono" href="#i-{i.iid.lower()}">{esc(i.iid)}</a>'
        rows.append(tr(ref, tier_status(i.tier), f"<b>{esc(i.title)}</b><br><span class='small muted'>{esc(clean(i.observed, 160))}</span>",
                       f'<span class="mono">{i.url_count}</span>', f'<span class="small">{esc(i.source)}</span>', triage=i.triage))
    return rows


def register_digest(d: BookData, pillar: str, label: str, own_only: bool) -> str:
    """Closing block of a pillar chapter: the measured issues that are not written up as findings above."""
    reg = _reg(d)
    if reg is None:
        return ""
    pool = [i for i in reg.for_pillar(pillar) if not i.is_finding and (i.pillar == pillar or not own_only)]
    new = [i for i in pool if not i.finding_ref]
    detail = [i for i in pool if i.finding_ref]
    out = [f"<h3>{esc(label)} Every other measured issue</h3>"]
    if not new and not detail:
        out.append('<p class="muted small">Every measured issue for this pillar is written up as a finding above.</p>')
        return "".join(out)
    c = {t: len([i for i in new if i.tier == t]) for t in TIERS}
    out.append(f'<p class="small">{len(new)} further issue(s) were measured that are not written up as findings above '
               f'({", ".join(f"{n} {TIER_LABEL[t].lower()}" for t, n in c.items() if n) or "none"}). '
               f'The most serious are listed here; the complete list with every affected URL is in Appendix F.'
               + (f" {len(detail)} more row(s) add per-URL detail to findings above." if detail else "") + "</p>")
    if new:
        out.append(table([("ID", "width:10%"), ("Severity", "width:11%"), ("Issue · observed", ""), ("URLs", "width:7%"), ("Source", "width:20%")],
                         _issue_rows(new[:CHAPTER_ISSUE_LIMIT])))
        if len(new) > CHAPTER_ISSUE_LIMIT:
            out.append(f'<p class="small muted">{len(new) - CHAPTER_ISSUE_LIMIT} further issue(s) in Appendix F.</p>')
    return "".join(out)


def _ai_label(is_ai: bool) -> str:
    return '<span class="ai-mark">AI analysis</span> ' if is_ai else ""


def hypothesis_card(h: Hypothesis) -> str:
    meta = [status("unchecked", "Unverified"), PILLAR_NAMES.get(h.pillar, h.pillar), h.source]
    if h.confidence is not None:
        meta.append(f"Confidence {h.confidence:.2f}" + (f" ({h.confidence_label})" if h.confidence_label else ""))
    elif h.confidence_label:
        meta.append(f"Confidence: {h.confidence_label}")
    else:
        meta.append("Confidence not recorded")
    meta_html = " · ".join(m if m.startswith("<span") else esc(m) for m in meta)
    paras = []
    sup = h.supporting or []
    paras.append("<p><b>Supporting evidence.</b></p>" + (bullets(sup) if sup else '<p class="muted small">No supporting evidence record was captured.</p>'))
    if h.evidence_ids:
        paras.append(f'<p class="ev-line muted">Evidence IDs {esc(", ".join(h.evidence_ids[:8]))}.</p>')
    if h.contradicting:
        paras.append("<p><b>Contradicting evidence.</b></p>" + bullets(h.contradicting))
    paras.append("<p><b>Why it remains unverified.</b> " + esc(" ".join(h.why_unverified)) + "</p>")
    if h.validate_with:
        paras.append("<p><b>What would validate it.</b></p>" + bullets(h.validate_with))
    if h.analysis:
        paras.append(f'<p class="small">{_ai_label(h.analysis.lower().startswith("ai review"))}{esc(h.analysis)}</p>')
    return (f'<article class="finding hypothesis" data-triage="unchecked">{anchor("h-" + h.hid.lower())}'
            f'<div class="f-top"><h4 class="f-title"><span class="f-id">{esc(h.hid)}</span> {esc(h.statement)}<span class="hyp-flag">Unverified</span></h4>'
            f'<p class="f-meta">{meta_html}</p></div>' + "".join(paras) + "</article>")


def ch_hypotheses(d: BookData, num: str, pillar: Optional[str]) -> str:
    reg = _reg(d)
    hs = reg.hypotheses_for(pillar) if reg else []
    out = [chapter_open("ch-hyp", f"Chapter {num} · Unverified", "Unverified hypotheses",
                        "Plausible explanations the audit could not confirm. They are not findings, carry no severity and are excluded from every score and count. "
                        "Each one states its evidence, its confidence, why it is still unverified and what data would settle it.")]
    if not hs:
        out.append('<p class="muted">No unverified hypotheses were recorded for this scope. Hypotheses that repeated a confirmed finding or a measured issue were counted once, there.</p>')
    out += [hypothesis_card(h) for h in hs]
    out.append("</section>")
    return "".join(out)


def business_context_section(d: BookData) -> str:
    if not d.business_context:
        return ""
    rows = [tr(f'<span class="mono">{esc(f.display_id)}</span>', f"<b>{esc(f.title)}</b>", esc(f.action or "—"),
               f'<span class="small muted">{esc(f.confidence_label or "")}</span>') for f in d.business_context]
    return ("<h3>Business-profile notes (context, not defects)</h3>"
            '<p class="small muted">What the audit inferred about the business from the site. These shape the recommendations but are not site defects and are not counted as issues.</p>'
            + table([("ID", "width:8%"), ("Note", "width:44%"), ("Suggested clarification", ""), ("Basis", "width:12%")], rows))


def contradictions_section(d: BookData, label: str) -> str:
    cs = valid_contradictions(d.report)
    cr = g(d.report, "consistency_report") or {}
    cl = g(d.report, "claim_ledger") or {}
    out = []
    if cs:
        rows = []
        for c in cs:
            ev = "; ".join(f"{url_path(g(e, 'url'), d.domain)}: {clean(g(e, 'element'), 40)} = “{clean(g(e, 'value'), 70)}”" for e in (g(c, "evidence", []) or [])[:3])
            conf = g(c, "confidence")
            rows.append(tr(f"<b>{esc(human(g(c, 'contradiction_type')))}</b><br><span class='small muted'>{esc(clean(g(c, 'declared_type')))} vs {esc(clean(g(c, 'detected_type')))}</span>",
                           f'<span class="small">{esc(clean(g(c, "reason"), 260))}</span>', f'<span class="small">{esc(ev or "—")}</span>',
                           f'<span class="mono">{float(conf):.2f}</span>' if conf is not None else "—", triage="risk"))
        out.append(f"<h3>{esc(label)} Entity identity conflicts</h3>"
                   '<p class="small muted">Places where the site names or types itself differently. AI engines resolve an entity from these signals; conflicts weaken attribution.</p>'
                   + table([("Conflict", "width:24%"), ("What differs", ""), ("Evidence", "width:30%"), ("Conf.", "width:7%")], rows))
    meta = []
    if g(cr, "checks_run"):
        meta.append(tr("<b>Cross-chapter consistency gate</b>", status("pass" if g(cr, "is_consistent") else "broken", "Consistent" if g(cr, "is_consistent") else "Conflicts"),
                       f'<span class="small">{esc(clean(g(cr, "summary"), 260))}</span>'))
    entries = g(cl, "entries", []) or []
    if entries:
        valid = sum(1 for e in entries if g(e, "is_valid_fact"))
        kinds = Counter(enum_val(g(e, "source_type", "")).split(".")[-1] for e in entries)
        meta.append(tr("<b>Claim ledger</b>", f'<span class="mono">{valid}/{len(entries)}</span> valid',
                       f'<span class="small">Every statement this report makes is logged with its evidence IDs: '
                       f'{esc(", ".join(f"{n} {human(k).lower()}" for k, n in kinds.most_common()))}. Rejected claims are never printed.</span>'))
    if meta:
        out.append("<h4>Report integrity</h4>" + table([("Control", "width:28%"), ("Result", "width:16%"), ("Detail", "")], meta))
    return "".join(out)


def answer_quality_section(d: BookData, label: str) -> str:
    rows_src = g(d.report, "ai_search_matrix", []) or []
    comm = {clean(g(c, "buyer_query")).lower(): c for c in (g(d.report, "commercial_evaluations", []) or [])}
    if not rows_src and not comm:
        return ""
    rows = []
    for q in rows_src or list(comm.values()):
        query = clean(g(q, "query") or g(q, "buyer_query"))
        c = comm.get(query.lower(), {})
        before = g(q, "score", g(c, "before_score"))
        after = g(q, "after_score", g(c, "after_score"))
        cp = g(q, "citation_probability")
        try:
            kind = "pass" if float(before) >= 7 else ("broken" if float(before) <= 3 else "risk")
        except (TypeError, ValueError):
            kind = "unchecked"
        rows.append(tr(f"<b>{esc(clean(query, 140))}</b><br><span class='small muted'>{esc(clean(g(q, 'question_type') or g(c, 'question_title')))}</span>",
                       f'<span class="mono">{esc(before if before is not None else "—")}/10</span>',
                       f'<span class="mono">{esc(after if after is not None else "—")}/10</span>',
                       f'<span class="mono">{fmt_score(float(cp) * 100) + "%" if cp is not None else "—"}</span>',
                       f'<span class="small">{esc(clean(g(q, "gap_analysis") or g(c, "gap_analysis"), 300) or "—")}</span>', triage=kind))
    return (f"<h3>{esc(label)} Buyer-query answer quality</h3>"
            f'<p class="small muted">{_ai_label(True)}Each buyer query was answered from the site\'s own content and scored by the analysis model (0–10). '
            '“After fix” is the model\'s projection once the gap is closed with facts already present on the site; it is a projection, not a measurement.</p>'
            + table([("Buyer query", "width:30%"), ("Now", "width:8%"), ("After fix", "width:9%"), ("Citation odds", "width:10%"), ("Gap analysis", "")], rows))


_PLACEHOLDER_OPP = re.compile(r"'None'|\bNone\b|\{\{|lorem|TODO", re.I)


def growth_section(d: BookData, label: str) -> str:
    gos = [o for o in (g(d.report, "growth_opportunities", []) or []) if not _PLACEHOLDER_OPP.search(str(g(o, "title", "")))]
    if not gos:
        return ""
    rows = [tr(f"<b>{esc(clean(g(o, 'title')))}</b><br><span class='small muted'>{esc(clean(g(o, 'description'), 200))}</span>",
               esc(human(g(o, "strategic_value"))), esc(human(g(o, "effort_level"))),
               f'<span class="small">{esc(clean(g(o, "expected_impact"), 160))}</span>', f'<span class="small">{esc(clean(g(o, "action_plan"), 200))}</span>') for o in gos]
    return (f"<h3>{esc(label)} Growth opportunities (not defects)</h3>"
            '<p class="small muted">Upside the audit identified beyond fixing defects. Opportunities with placeholder content are withheld.</p>'
            + table([("Opportunity", "width:30%"), ("Value", "width:9%"), ("Effort", "width:9%"), ("Expected impact", ""), ("Plan", "width:26%")], rows))


# --------------------------------------------------------------------------- #
# Cover & contents
# --------------------------------------------------------------------------- #


def cover(d: BookData, book: str) -> str:
    spec = BOOKS[book]
    if book == "COMPLETE":
        score, grade, label = d.composite, d.composite_grade, "Composite index"
    else:
        score = d.pillar_scores.get(book)
        grade, label = grade_for(score), f"{book} health"
    fs = d.pillar_findings(None if book == "COMPLETE" else book)
    nb = len([f for f in fs if f.triage == "broken"])
    nr = len([f for f in fs if f.triage == "risk"])
    return f"""
<section class="cover">
  <div class="mast"><div class="date">{esc(d.execution_date)}</div>
    <div class="pub"><b>Dristik</b><span>Website Intelligence &amp; Assurance</span></div></div>
  <div class="cover-body">
    <div class="bars"><i></i><i></i><i></i></div>
    <div class="kicker">{esc(spec['kicker'])}</div>
    <h1>{spec['h1']}</h1>
    <div class="domain">{esc(d.domain)}</div>
    <p class="lede">{esc(spec['lede'])}</p>
    <div class="cover-score">
      <div><small>{esc(label)}</small><strong>{fmt_score(score) if score is not None else '—'}</strong><em>{'/ 100 · grade ' + esc(grade) if score is not None else 'not scored'}</em></div>
      <div><small>Broken</small><strong style="color:var(--crimson)">{nb}</strong><em>high severity</em></div>
      <div><small>At risk</small><strong style="color:var(--amber)">{nr}</strong><em>medium / low</em></div>
      <div><small>Inspected</small><strong>{d.pages_inspected}</strong><em>of {d.urls_discovered:,} URLs</em></div>
    </div>
  </div>
  <table class="cover-foot"><thead><tr><th style="width:34%">Audited entity</th><th style="width:22%">Industry</th><th style="width:20%">Executed</th><th>Report reference</th></tr></thead>
  <tbody><tr><td>{esc(d.brand)}</td><td>{esc(d.industry)}</td><td class="mono">{esc(d.execution_date)}</td><td class="mono">{esc(d.report_ref)}</td></tr></tbody></table>
</section>"""


def contents(d: BookData, book: str, toc: List[Tuple[str, str, str]], page_map: Dict[str, int]) -> str:
    items = []
    for aid, title, sub in toc:
        pg = page_map.get(aid)
        items.append(f'<li><div><a href="#{aid}">{esc(title)}</a>{f"<span class=sub>{esc(sub)}</span>" if sub else ""}</div>'
                     f'<span class="pg">{pg if pg else ""}</span></li>')
    spec = BOOKS[book]
    return f"""
<section class="chapter">{anchor('contents')}
  <div class="kicker">Preface</div><h2>How to read this book</h2><div class="bar"></div>
  <div class="two">
    <div>
      <p>This {esc(spec['short'].replace('Audit Book', 'audit book').replace('Complete audit book', 'complete audit book'))} evaluates a defined sample of <span class="mono">{esc(d.domain)}</span> against explicit technical, semantic and behavioural criteria. Read it in three layers: the <b>executive brief</b> gives every critical problem in two pages; each <b>chapter</b> opens with a grounded summary and lists broken findings first; the <b>appendices</b> hold the full audit trail.</p>
      <p>Every finding has six parts: <b>Problem</b>, <b>Impact</b>, <b>Proof</b>, <b>Analysis</b>, <b>Action</b> and <b>Verification</b>. Marks: {status('broken')} high-severity defect, {status('risk')} medium or low, {status('pass')} measured healthy, {status('unchecked')} not measured and excluded from scores rather than counted as zero.</p>
    </div>
    <div>
      {table([("Document control", "width:38%"), ("Record", "")], [
          tr("<b>Property</b>", f'<span class="mono">{esc(d.website_url)}</span>'),
          tr("<b>Entity</b>", esc(d.brand)),
          tr("<b>Industry · model</b>", esc(f"{d.industry} · {d.business_model}")),
          tr("<b>Market</b>", esc(d.market)),
          tr("<b>Executed</b>", f'<span class="mono">{esc(d.execution_ts)}</span>'),
          tr("<b>Reference</b>", f'<span class="mono">{esc(d.report_ref)}</span>'),
      ])}
    </div>
  </div>
  <h3>Contents</h3><ol class="toc">{''.join(items)}</ol>
</section>"""


# --------------------------------------------------------------------------- #
# Chapter 00 — executive brief
# --------------------------------------------------------------------------- #


def ch_executive(d: BookData, book: str, for_pdf: bool) -> str:
    pillar = None if book == "COMPLETE" else book
    fs = d.pillar_findings(pillar)
    # G-04: KPIs, scorecard row and thesis all count findings OWNED by the pillar.
    # Findings owned by another pillar but linked here are reported separately.
    owned = [f for f in fs if not pillar or f.pillar == pillar]
    nb = len([f for f in owned if f.triage == "broken"])
    nr = len([f for f in owned if f.triage == "risk"])
    n_linked = len(fs) - len(owned)
    if pillar:
        score = d.pillar_scores.get(pillar)
        caps = d.pillar_caps(pillar)
        measured = len([c for c in caps if c.status in ("MEASURED", "PARTIAL")])
        thesis = d.book_narratives.get(book) if d.book_narrative_is_ai.get(book) else pillar_thesis(d, pillar)
        top = kpis([
            (f"{pillar} health", fmt_score(score) if score is not None else "—", f"grade {grade_for(score)}" if score is not None else "not scored"),
            ("Broken", str(nb), "high severity"),
            ("At risk", str(nr), "medium / low" + (f" · +{n_linked} linked" if n_linked else "")),
            ("Capabilities measured", f"{measured}/{len([c for c in caps if c.status != "NOT_APPLICABLE"])}", "rest disclosed in App. D"),
        ])
    else:
        thesis = d.executive_summary
        conn_measured = sum(1 for c in d.capabilities if c.status in ("MEASURED", "PARTIAL"))
        top = kpis([
            ("Composite index", fmt_score(d.composite), f"/ 100 · grade {d.composite_grade}"),
            ("Broken", str(nb), "high severity"),
            ("At risk", str(nr), "medium / low"),
            ("Coverage", f"{d.pages_inspected}", f"of {d.urls_discovered:,} URLs · {conn_measured}/{len(d.capabilities)} capabilities"),
        ])
    out = [chapter_open("ch-00", "Chapter 00 · Executive brief", "Executive brief & scorecard" if not pillar else f"{PILLAR_NAMES[pillar]}: executive brief", thesis), top]

    out.append("<h3>0.1 Scorecard</h3>")
    pillars = PILLARS if not pillar else (pillar,)
    rows = []
    if not pillar:
        rows.append(tr("<b>Overall composite</b>", score_cell(d.composite), f'<span class="mono">{esc(d.composite_grade)}</span>',
                       band_status(d.composite), f'<span class="mono">{sum(1 for c in d.capabilities if c.status in ("MEASURED", "PARTIAL"))}/{len(d.capabilities)}</span>',
                       f'<span class="mono">{nb} · {nr}</span>'))
    rows += scorecard_rows(d, pillars)
    out.append(table([("Pillar", "width:30%"), ("Score", "width:17%"), ("Grade", "width:8%"), ("Status", "width:15%"),
                      ("Measured", "width:12%"), ("Broken · risk", "")], rows))
    if pillar:
        cap_rows = []
        _src = {"crawler": "Crawler", "gsc": "Search Console", "crux": "Chrome UX Report", "provider": "External provider", "live_engine": "Live AI engines", "analytics": "Analytics"}
        for c in d.pillar_caps(pillar):
            measured = c.status in ("MEASURED", "PARTIAL")
            # §3.4: each score shows its source, affected URLs and how it was calculated.
            meta = [f"Source: {_src.get(getattr(c, 'source', 'crawler'), 'Crawler')}"]
            if getattr(c, "affected_urls", 0):
                meta.append(f"{c.affected_urls} affected URL(s)")
            if measured and getattr(c, "formula", ""):
                meta.append(f"Method: {c.formula}")
            note = " · ".join([x for x in [c.note or (c.unlock if not measured else "")] if x] + meta)
            cap_rows.append(tr(esc(c.label), score_cell(c.score, human(c.status)) if measured else status("unchecked", human(c.status)),
                               f'<span class="small muted">{esc(note)}</span>',
                               triage="pass" if measured else "unchecked"))
        out.append("<h4>Capability breakdown</h4>" + table([("Capability", "width:32%"), ("Result", "width:24%"), ("Note", "")], cap_rows))
    else:
        out.append('<p class="small muted">Pillar scores come from the canonical scorecard. Unmeasured capabilities are excluded from the denominator, never scored as zero.</p>')

    out.append("<h3>0.2 What's broken right now</h3>")
    out.append(broken_now_table(sorted(fs, key=lambda f: 0 if not pillar or f.pillar == pillar else 1)))
    out.append("<h3>0.2b Every measured issue, by severity</h3>")
    out.append(issue_summary_table(d, PILLARS if not pillar else (pillar,), include_total=not pillar))

    if not pillar:
        persp = d.perspectives
        out.append('<h3>0.3 Three audiences, one site</h3><div class="three">')
        for key, label in (("human", "Human visitor"), ("search", "Search engine"), ("ai", "AI answer engine")):
            out.append(f'<div><h4>{label}</h4><p class="small">{esc(persp.get(key, "Not enough evidence in this run."))}</p></div>')
        out.append("</div>")

        out.append("<h3>0.4 Strategic triage</h3>")
        out.append(table([("Assessment", "width:26%"), ("Determination", "")], [
            tr("<b>What the site gets right</b>", bullets(d.strengths)),
            tr("<b>What is holding it back</b>", bullets(d.holding_back)),
            tr("<b>Primary opportunity</b>", esc(d.opportunity) or "—"),
            tr("<b>What to ignore for now</b>", esc(d.ignore) or "—"),
        ]))
        out.append("<h3>0.4b Commercial &amp; traffic impact sensitivity (illustrative)</h3>")
        out.append('<p class="small muted">Illustrative scenario sensitivity ranges based on industry D2C/enterprise benchmarks — not measured revenue. Connect GA4 &amp; Google Search Console to replace with site-specific attribution.</p>')
        out.append(table([("Remediation lever", "width:28%"), ("Primary KPI", "width:22%"), ("Illustrative sensitivity range", "width:22%"), ("Measurement prerequisite", "")], [
            tr("<b>Title/meta &amp; crawl-trap hygiene</b>", "Organic CTR &amp; indexed pages", "+5% to +15% non-brand clicks", "Google Search Console"),
            tr("<b>GEO citability &amp; WAF bot access</b>", "AI citation share of voice", "+10% to +25% assistant mentions", "Live AEO/GEO query tracking"),
            tr("<b>Mobile sticky CTA, TTFB &amp; checkout</b>", "Mobile conversion rate (CVR)", "+8% to +20% relative CVR lift", "GA4 ecommerce funnel"),
        ]))
        out.append("<h3>0.5 Scope, coverage &amp; data sources</h3>")
        out.append(table([("Source", "width:26%"), ("State", "width:20%"), ("Scope & boundary", "")], connectors_rows(d)))
        vi = g(d.report, "visual_intelligence") or {}
        if clean(g(vi, "ai_rationale")):
            out.append(f'<h3>0.6 AI diagnostic rationale</h3><p class="small">{esc(clean(g(vi, "ai_rationale"), 600))}</p>')
        out.append(causal_chains_section(d, None))
        out.append(derived_intelligence_section(d))
    else:
        out.append(causal_chains_section(d, pillar))
    out.append("</section>")
    return "".join(out)


def chapter_thesis(d: BookData, p: str, full: bool) -> str:
    """Complete book: score summary. Pillar book: the measured lens for this pillar (brief already has the score summary)."""
    if not full:
        return pillar_thesis(d, p)
    lens = {"SEO": d.perspectives.get("search"), "GEO": d.perspectives.get("ai"), "CRO": d.perspectives.get("human")}.get(p)
    if p == "AEO":
        q50 = g(g(d.report, "geo_readiness"), "question_graph_50") or {}
        aeo_i = (_gai(d).get("aeo") or {}) if _gai(d) else {}
        if aeo_i.get("status") == "analysed":
            lens = (f"Of {aeo_i.get('questions_total', 0)} buyer questions evaluated against the crawled pages, {aeo_i.get('answered', 0)} are answered "
                    f"directly, completely and with support, {aeo_i.get('partial', 0)} only partly, and {aeo_i.get('unanswered', 0)} not at all.")
        elif g(q50, "total_questions"):
            lens = None
    return ("What we measured: " + lens) if lens else pillar_thesis(d, p)


def pillar_thesis(d: BookData, p: str) -> str:
    s = d.pillar_scores.get(p)
    fs = [f for f in d.pillar_findings(p)]
    owned_fs = [f for f in fs if f.pillar == p]
    nb = len([f for f in owned_fs if f.triage == "broken"])
    nr = len(owned_fs) - nb
    n_linked = len(fs) - len(owned_fs)
    caps = d.pillar_caps(p)
    measured = len([c for c in caps if c.status in ("MEASURED", "PARTIAL")])
    head = (f"{PILLAR_NAMES[p]} scores {fmt_score(s)}/100 (grade {grade_for(s)}) on {measured} of {len([c for c in caps if c.status != "NOT_APPLICABLE"])} measured capabilities."
            if s is not None else f"{PILLAR_NAMES[p]} could not be scored in this run; on-site signals below are measured, the pillar score is withheld.")
    body = (f" {nb} broken and {nr} at-risk finding{'s' if nr != 1 else ''} are owned by this pillar"
            + (f"; {n_linked} more from other pillars also affect it." if n_linked else "."))
    own = [f for f in fs if f.pillar == p] or fs
    top = next((f for f in own if f.triage == "broken"), own[0] if own else None)
    tail = f" Start with {top.display_id}: {top.title.rstrip('.')}." if top else ""
    return head + body + tail


# --------------------------------------------------------------------------- #
# Pillar chapters
# --------------------------------------------------------------------------- #


def field_vitals(crux: Any) -> Optional[Tuple[str, str]]:
    """Text and status of the real-user vitals Google returned, or None when it has none for this site."""
    parts, over = [], False
    for label, key, unit, limit in (("LCP", "lcp_p75", " ms", 2500), ("INP", "inp_p75", " ms", 200), ("CLS", "cls_p75", "", 0.1)):
        value = g(crux, key)
        try:
            over = float(value) > limit or over
        except (TypeError, ValueError):
            continue
        parts.append(f"{label} {value}{unit}")
    return (" · ".join(parts), "risk" if over else "pass") if parts else None


def ch_seo(d: BookData, num: str, for_pdf: bool, full: bool) -> str:
    r = d.report
    out = [
        chapter_open("ch-seo", f"Chapter {num} · Pillar I", "Discoverability & technical SEO", chapter_thesis(d, "SEO", full)),
        capability_coverage_block("SEO", d.report),
    ]
    cs = g(r, "crawl_summary") or {}
    http = g(r, "http_status_breakdown") or {}
    idx = g(r, "indexation_intelligence") or {}
    can = g(r, "canonical_audit") or {}
    serp = g(r, "serp_appearance") or {}
    sec = g(r, "security_audit") or {}
    sch = g(r, "schema_validation") or {}
    hh = g(r, "heading_hierarchy") or {}
    ma = g(r, "media_assets") or {}
    hr = g(r, "host_and_redirects") or {}
    variants = g(hr, "host_variants", {}) or {}
    bad_variants = [k for k, v in variants.items() if not g(v, "proper_canonical_redirect")]
    crux = next((v for v in (g(r, "evidence_ledger", {}) or {}).values() if str(g(v, "analyzer", "")) == "crux"), None)
    crux_val = g(crux, "value", {}) or {}

    def row(area: str, measure: str, value: str, st: str, note: str = "") -> str:
        return tr(f"<b>{esc(area)}</b>", esc(measure), f'<span class="mono">{esc(value)}</span>', status(st), f'<span class="small muted">{esc(note)}</span>', triage=st)

    R: "OrderedDict[str, List[str]]" = OrderedDict((k, []) for k in ("1.1", "1.2", "1.3", "1.4", "1.5"))
    n = g(http, "total_urls_checked") or d.pages_inspected
    if n:
        ok = g(http, "count_2xx", 0)
        R["1.1"].append(row("Crawl", "HTTP 200 responses", f"{ok}/{n}", "pass" if ok == n else "broken", "No 4xx/5xx in sample" if ok == n else ""))
    if variants:
        R["1.1"].append(row("Redirects", "Host/protocol variants in one 301 hop", f"{len(variants) - len(bad_variants)}/{len(variants)}",
                            "pass" if not bad_variants else "broken", ("Multi-hop: " + ", ".join(str(g(variants[b], "origin_url", b)) for b in bad_variants)) if bad_variants else ""))
    cd = g(r, "click_depth") or {}
    if g(cd, "total_pages_analyzed"):
        deep = g(cd, "depth_4_plus_count", 0)
        R["1.1"].append(row("Architecture", "Sampled URLs within 3 clicks of home", f"{g(cd, 'total_pages_analyzed') - deep}/{g(cd, 'total_pages_analyzed')}",
                            "pass" if not deep else "risk", f"Max depth {g(cd, 'max_click_depth')} · {g(cd, 'link_graph_edges', 0)} internal links mapped"))
    if g(cs, "sitemap_found") is not None:
        R["1.1"].append(row("Discovery", "robots.txt · XML sitemap", f"{'found' if g(cs, 'robots_txt_found') else 'missing'} · {'found' if g(cs, 'sitemap_found') else 'missing'}",
                            "pass" if g(cs, "robots_txt_found") and g(cs, "sitemap_found") else "broken", url_path(g(cs, "sitemap_url")) if g(cs, "sitemap_url") else ""))
    ata = g(r, "anchor_text_audit") or {}
    if g(ata, "total_links_analyzed"):
        gen = int(g(ata, "generic_anchor_count", 0) or 0)
        R["1.1"].append(row("Internal anchors", "Descriptive vs generic anchor text", f"{gen} generic / {g(ata, 'total_links_analyzed')} links",
                            "pass" if gen == 0 else "risk", clean(g(ata, "summary"), 140)))
    orp = g(r, "orphan_pages") or {}
    if g(orp, "status"):
        ost = str(g(orp, "status", "")).upper()
        if ost not in ("UNMEASURED", "NOT_MEASURED"):
            oc = int(g(orp, "orphan_count", 0) or 0)
            R["1.1"].append(row("Orphan pages", "Sitemap URLs without internal inlinks", f"{oc} ({fmt_score(g(orp, 'orphan_percentage'))}%)",
                                "pass" if oc == 0 else "risk", clean(g(orp, "summary"), 140)))
    if g(idx, "total_pages_evaluated"):
        t = g(idx, "total_pages_evaluated")
        R["1.2"].append(row("Indexation", "Indexable (no noindex, not blocked)", f"{g(idx, 'indexable_count', 0)}/{t}", "pass" if g(idx, "indexable_count") == t else "risk",
                            "Google index state unverified without Search Console"))
    if g(can, "total_pages_evaluated"):
        t = g(can, "total_pages_evaluated")
        R["1.2"].append(row("Canonicals", "Self-referencing canonical", f"{g(can, 'self_canonical_count', 0)}/{t}", "pass" if g(can, "self_canonical_count") == t else "risk"))
    ta = g(r, "topical_authority") or {}
    clusters = g(ta, "cannibalization_clusters", []) or []
    if g(ta, "status"):
        R["1.2"].append(row("Duplication", "Near-duplicate URL clusters", str(len(clusters)), "pass" if not clusters else "risk",
                            "; ".join(f"{', '.join(url_path(u) for u in (g(c, 'urls', []) or [])[:2])} ({fmt_score((g(c, 'similarity_score') or 0) * 100)}% similar)" for c in clusters[:2])))
    if g(cs, "avg_ttfb_ms"):
        v = float(g(cs, "avg_ttfb_ms"))
        R["1.3"].append(row("Server", "Average server TTFB (lab)", f"{v:.0f} ms", "pass" if v < 600 else ("risk" if v < 1000 else "broken"), "Target under 600 ms; under 300 ms is excellent"))
    if crux_val:
        field = field_vitals(crux_val)
        if field:
            R["1.3"].append(row("Field data", "Core Web Vitals (CrUX p75)", field[0], field[1], "Thresholds: LCP ≤2500, INP ≤200, CLS ≤0.1"))
    if g(serp, "total_urls_evaluated"):
        t = g(serp, "total_urls_evaluated")
        tt = g(serp, "titles_truncated_count", 0)
        dt = g(serp, "descriptions_truncated_count", 0)
        R["1.4"].append(row("SERP", "Titles fitting desktop width", f"{t - tt}/{t}", "pass" if not tt else "risk"))
        R["1.4"].append(row("SERP", "Meta descriptions fitting", f"{t - dt}/{t}", "pass" if not dt else "risk"))
    if g(hh, "total_pages_evaluated"):
        t = g(hh, "total_pages_evaluated")
        mh = len(g(hh, "multiple_h1", []) or [])
        dh = len(g(hh, "duplicate_h1", []) or [])
        R["1.4"].append(row("Headings", "Pages with a single, unique H1", f"{t - max(mh, dh)}/{t}", "pass" if not (mh or dh) else "risk",
                            f"{mh} with multiple H1 · {dh} reuse the same H1" if (mh or dh) else ""))
    if g(sch, "total_entities_detected"):
        R["1.5"].append(row("Structured data", "Valid JSON-LD entities", f"{g(sch, 'valid_entities_count', 0)}/{g(sch, 'total_entities_detected')}",
                            "pass" if not g(sch, "entities_with_errors_count") else "risk", ", ".join(g(sch, "detected_types", []) or [])))
    ec = g(r, "ecommerce_seo") or {}
    if g(ec, "is_ecommerce_detected"):
        R["1.5"].append(row("Product schema", "Products with complete Offer data", f"{fmt_score(g(ec, 'product_schema_compliance_pct'))}%",
                            "pass" if (g(ec, "product_schema_compliance_pct") or 0) >= 90 else "broken",
                            f"{g(ec, 'products_analyzed', 0)} products checked; {len(g(ec, 'products_with_issues', []) or [])} incomplete"))
    if g(ma, "total_images_analyzed"):
        t = g(ma, "total_images_analyzed")
        modern = g(ma, "modern_format_count", 0)
        R["1.5"].append(row("Images", "Modern formats (WebP/AVIF)", f"{modern}/{t}", "pass" if modern / max(1, t) > 0.7 else "risk",
                            f"{g(ma, 'missing_dimensions_count', 0)} without explicit dimensions (layout-shift risk)"))
    if g(sec, "grade"):
        R["1.5"].append(row("Security", "Security headers grade", f"{g(sec, 'grade')} ({fmt_score(g(sec, 'score'))})", "pass" if str(g(sec, "grade")) in ("A", "A+") else "risk",
                            " · ".join(clean(x).rstrip(".") for x in (g(sec, "critical_findings", []) or [])[:2])))
    na = [human(g(g(r, k), "status")) for k in ("international_seo", "local_seo") if str(g(g(r, k), "status", "")) == "NOT_APPLICABLE"]

    heads = [("Area", "width:14%"), ("Measure", "width:28%"), ("Observed", "width:22%"), ("Result", "width:12%"), ("Note", "")]
    titles = {"1.1": "Crawl, discovery & redirects", "1.2": "Indexability, canonicals & duplication", "1.3": "Performance & page weight",
              "1.4": "On-page metadata, SERP & headings", "1.5": "Structured data, images & security"}
    fs = route_findings([f for f in d.findings if f.pillar == "SEO" or (full and "SEO" in f.pillars)], [
        ("1.1", r"redirect|host|crawl|sitemap|robots|click depth|buried|orphan|status"),
        ("1.2", r"index|canonical|cannibal|duplicate"),
        ("1.3", r"ttfb|render-blocking|third-party|tracker|script|performance|lcp|cls|inp|speed"),
        ("1.4", r"title|meta|h1|heading|outline|serp|description"),
        ("1.5", r"schema|structured|product|offer|image|alt|security|header"),
    ], "1.4")
    out.append(passing_strip("SEO CHECKS", [c.name for c in d.pillar_checks("SEO") if c.status == "pass"]))
    for key, title in titles.items():
        out.append(f"<h3>{key.replace('1.', num.lstrip('0') + '.', 1)} {esc(title)}</h3>")
        if R[key]:
            out.append(table(heads, R[key]))
        if key == "1.3":
            pb = g(cs, "page_breakdown", []) or []
            if pb:
                prow = [tr(f'<span class="mono">{esc(url_path(g(x, "url")))}</span>',
                           f'<span class="mono">{fmt_score(g(x, "ttfb_ms"))} ms</span>', f'<span class="mono">{fmt_score(g(x, "fcp_ms"))} ms</span>',
                           f'<span class="mono">{fmt_score(g(x, "transferred_kb"))} KB</span>', f'<span class="mono">{g(x, "render_blocking_count", "—")}</span>',
                           triage=band_for(100 - min(100, (g(x, "ttfb_ms") or 0) / 20))) for x in pb]
                out.append(table([("URL", ""), ("TTFB", "width:13%"), ("First paint", "width:14%"), ("Transferred", "width:14%"), ("Blocking", "width:11%")], prow))
        if key == "1.4" and d.pages:
            prow = []
            for p in d.pages:
                st = "risk" if p.title_truncated or (p.meta_len.isdigit() and int(p.meta_len) < 70) else "pass"
                prow.append(tr(f'<span class="mono">{esc(p.path)}</span>',
                               f"{esc(p.title)} <span class='mono muted'>({esc(p.title_len)}{', truncates' if p.title_truncated else ''})</span>",
                               f"{esc(p.meta or '—')} <span class='mono muted'>({esc(p.meta_len)})</span>",
                               f"{esc(p.h1 or '—')} <span class='mono muted'>(×{esc(p.h1_count)})</span>", triage=st))
            out.append(table([("URL", "width:19%"), ("Title (chars)", "width:30%"), ("Meta description (chars)", "width:31%"), ("H1", "")], prow))
        if key == "1.5" and na:
            out.append(f'<p class="small muted">International (hreflang) and local SEO checks were not applicable to this site.</p>')
        out.append(sub_findings(fs.get(key, []), for_pdf))
    nn = num.lstrip('0') or '0'
    out.append(seo_intelligence_section(d, f"{nn}.6"))
    sd = g(r, "search_demand") or {}
    seeds = clean_seed_keywords(g(sd, "seed_keywords", []) or [], d.brand)
    if seeds:
        measured = [m for m in (g(sd, "keyword_metrics", []) or []) if str(g(m, "provenance", "")).upper() == "MEASURED"
                    and clean(g(m, "keyword")) in seeds and g(m, "search_volume") is not None]
        vol = (f"Search volume was measured for {len(measured)} of these through {', '.join(g(sd, 'sources', []) or ['a keyword provider'])}."
               if measured else "No search volume was measured for these topics in this run.")
        out.append("<h3>Search demand &amp; keyword universe</h3>"
                   f'<p class="small">Candidate topics taken from the business profile and page headings ({len(seeds)}): '
                   f'{esc(", ".join(clean(k, 60) for k in seeds[:15]))}. {esc(vol)} These are starting points for keyword '
                   'research, not targets to repeat in copy.</p>')
    if full:
        out.append(derived_intelligence_section(d))
    seo_ex = (d.enterprise_extras or {}).get("seo") or {}
    if seo_ex:
        out.append(f"<h3>{nn}.7 JS rendering parity, crawl traps &amp; template CWV</h3>")
        out.append(table([("Enterprise SEO signal", "width:30%"), ("Observed", "width:22%"), ("Detail", "")], [
            tr("<b>JS rendering parity</b>", f"{seo_ex.get('js_disparity_count', 0)} / {seo_ex.get('pages_checked', 0)} disparity",
               "Raw HTML vs. rendered DOM parity check across crawled pages."),
            tr("<b>Orphan pages &amp; broken internal links</b>", f"{seo_ex.get('orphan_pages_count', 0)} orphan · {seo_ex.get('broken_internal_links_count', 0)} broken",
               "Internal link graph health (0-inbound URLs and 4xx/5xx internal targets)."),
            tr("<b>Parameter &amp; pagination crawl traps</b>", f"{len(seo_ex.get('param_traps') or [])} param · {len(seo_ex.get('pagination_traps') or [])} pagination",
               esc(", ".join((seo_ex.get("param_traps") or [])[:3] + (seo_ex.get("pagination_traps") or [])[:3]) or "No filter/sort or /collections/all traps observed in sample.")),
        ]))
        tcwv = seo_ex.get("template_cwv") or {}
        cwv_rows = [
            tr(f"<b>{esc(tk)}</b>", f"{int(m['lcp_ms'])} ms" if m.get("lcp_ms") is not None else "—",
               f"{int(m['inp_ms'])} ms" if m.get("inp_ms") is not None else "—",
               f"{m['cls']:.3f}" if m.get("cls") is not None else "—", str(m.get("count", 0)))
            for tk, m in tcwv.items() if m.get("count")
        ]
        if cwv_rows:
            out.append("<h4>Template-level Core Web Vitals breakdown</h4>")
            out.append(table([("Template", "width:24%"), ("Avg LCP", "width:18%"), ("Avg INP", "width:18%"), ("Avg CLS", "width:18%"), ("Sample", "")], cwv_rows))
    has_ws = workspace_sections.snap(d) is not None
    out.append(workspace_sections.numbered_sections(d, num.lstrip('0') or '0', 8, workspace_sections.SEO_SECTIONS))
    out.append(register_digest(d, "SEO", f"{num.lstrip('0') or '0'}.{8 + (len(workspace_sections.SEO_SECTIONS) if has_ws else 0)}", own_only=not full))
    out.append(check_ledger(d.pillar_checks("SEO"), "SEO"))
    out.append("</section>")
    return "".join(out)


class Subchapters:
    """Numbered subchapters; each one closes by printing the findings routed to it."""

    def __init__(self, num: str, routed: Dict[str, List[BookFinding]], for_pdf: bool):
        self.n = num.lstrip("0") or "0"
        self.routed = routed
        self.for_pdf = for_pdf
        self.cur: Optional[str] = None
        self.done: set = set()
        self.used: set = set()

    def next_key(self) -> str:
        """The next free subsection number (sections added after the chapter's own keep numbering in order)."""
        return str(max([0, *(int(k) for k in self.used if str(k).isdigit())]) + 1)

    def _flush(self) -> str:
        if self.cur is None or self.cur in self.done:
            return ""
        self.done.add(self.cur)
        return sub_findings(self.routed.get(self.cur, []), self.for_pdf)

    def h(self, key: str, title: str) -> str:
        html_ = self._flush()
        self.cur = key
        self.used.add(key)
        return html_ + f"<h3>{self.n}.{key} {esc(title)}</h3>"

    def end(self) -> str:
        html_ = self._flush()
        left = [f for k, v in self.routed.items() if k not in self.done for f in v]
        if left:
            html_ += "<h3>Other findings</h3>" + sub_findings(left, self.for_pdf)
        return html_


def route_findings(findings: List[BookFinding], rules: List[Tuple[str, str]], default: str) -> Dict[str, List[BookFinding]]:
    """Place each finding in the first subchapter whose pattern matches its title."""
    out: Dict[str, List[BookFinding]] = {}
    for f in findings:
        key = next((k for k, rx in rules if re.search(rx, f.title, re.I)), default)
        out.setdefault(key, []).append(f)
    for k in out:
        out[k].sort(key=lambda f: (0 if f.triage == "broken" else 1, f.priority))
    return out


def sub_findings(findings: List[BookFinding], for_pdf: bool) -> str:
    if not findings:
        return ""
    nb = len([f for f in findings if f.triage == "broken"])
    return (f'<p class="sub-findings">Findings in this section: {nb} broken, {len(findings) - nb} at risk.</p>'
            + "".join(finding_card(f, for_pdf=for_pdf) for f in findings))


def _dedupe_dimensions(geo: Any) -> List[Dict[str, Any]]:
    out, seen = [], set()
    ds = g(geo, "dimension_scores", {}) or {}
    dims = {g(x, "key"): x for x in (g(geo, "dimensions", []) or [])}
    for key, v in ds.items():
        summary = clean(g(dims.get(key), "summary") or g(v, "summary"), 200)
        summary = re.sub(r"([\w.\-]+)=True", r"\1: yes", summary)
        summary = re.sub(r"([\w.\-]+)=False", r"\1: no", summary).replace("_", " ")
        sig = (g(v, "score"), summary[:60])
        if sig in seen:
            continue
        seen.add(sig)
        out.append({"label": clean(g(v, "label")), "score": g(v, "score"), "band": str(g(v, "band", "")), "summary": summary})
    return out


def _geo_score(v: Any) -> str:
    return fmt_score(v) if v is not None else "—"


def geo_five_scores(r: Any) -> List[Dict[str, str]]:
    """The five headline GEO scores (plan Phase 5). Each from its own source; never merged."""
    geo = g(r, "geo_readiness") or {}
    dims = g(geo, "dimension_scores") or {}

    def dim(*keys: str) -> Any:
        for k in keys:
            x = dims.get(k) if isinstance(dims, dict) else None
            if x is not None and g(x, "is_measured", True) is not False and g(x, "score") is not None:
                return g(x, "score")
        return None

    surfaces = g(geo, "entity_surfaces") or {}
    ext = g(r, "external_authority") or {}
    ext_ok = str(g(ext, "status", "") or "").upper() == "MEASURED" and g(ext, "authority_score") is not None
    av = g(r, "ai_visibility_scorecard") or {}
    runs = int(g(av, "successful_runs", 0) or 0)
    logged = bool(g(av, "query_log") or g(av, "observatory_records"))
    mention = g(av, "mention_rate_pct") if runs > 0 and logged else None
    return [
        {"label": "Readiness", "value": _geo_score(g(geo, "extractability_score")), "basis": "on-site; not visibility"},
        {"label": "Crawler access", "value": _geo_score(dim("ai_crawler_accessibility", "retrieval_accessibility")), "basis": "robots, AI agents, access"},
        {"label": "Entity consistency", "value": _geo_score(g(surfaces, "consistency_score")),
         "basis": f"{g(surfaces, 'compared_pairs', 0)} cross-surface pairs" if g(surfaces, "consistency_score") is not None else "not compared"},
        {"label": "External authority", "value": _geo_score(g(ext, "authority_score") if ext_ok else None),
         "basis": "vendor metric" if ext_ok else "connector not measured"},
        {"label": "Live visibility", "value": _geo_score(mention),
         "basis": f"mention rate, {runs} live answers" if mention is not None else "no recorded engine answers"},
    ]


def failed_checks(passage: Any) -> str:
    checks = g(passage, "checks") or {}
    failed = [human(k).lower() for k, v in checks.items() if v is False]
    return ", ".join(failed) if failed else ("all applicable checks passed" if checks else f"subject: {g(passage, 'detected_subject', '?')}")


def entity_surfaces_block(geo: Any) -> str:
    es = g(geo, "entity_surfaces") or {}
    if not es:
        return ""
    out = ["<h4>Entity across surfaces</h4>"]
    srows = [tr(f"<b>{esc(human(g(x, 'surface')))}</b>", esc(human(g(x, "status"))), f'<span class="mono">{g(x, "facts", 0)}</span>',
                f'<span class="small">{esc(clean(g(x, "note"), 160))}</span>') for x in (g(es, "surfaces") or [])]
    out.append(table([("Surface", "width:22%"), ("State", "width:16%"), ("Facts", "width:8%"), ("Source", "")], srows))
    conflicts = g(es, "conflicts") or []
    if conflicts:
        crow = [tr(f"<b>{esc(human(g(c, 'kind')))}</b>", esc(str(g(c, "severity", ""))),
                   f'{esc(human(g(g(c, "left"), "surface")))}: “{esc(clean(g(g(c, "left"), "value"), 90))}”',
                   f'{esc(human(g(g(c, "right"), "surface")))}: “{esc(clean(g(g(c, "right"), "value"), 90))}”',
                   triage="broken" if g(c, "severity") == "HIGH" else "risk") for c in conflicts[:12]]
        out.append(table([("Conflict", "width:16%"), ("Severity", "width:10%"), ("One surface says", ""), ("Another says", "")], crow))
    for note in (g(es, "ambiguity") or [])[:4]:
        out.append(f'<p class="small">Ambiguity: {esc(note)}</p>')
    out.append(f'<p class="small muted">{esc(g(es, "disclaimer", ""))}</p>')
    return "".join(out)


def live_visibility_block(av: Any) -> str:
    runs = int(g(av, "successful_runs", 0) or 0)
    log = g(av, "query_log") or []
    if runs <= 0:
        return ""
    metrics = [
        ("Brand mention rate", g(av, "mention_rate_pct"), "answers mentioning the brand"),
        ("Citation rate", g(av, "citation_rate_pct"), "answers citing the brand's domain"),
        ("Share of voice", g(av, "share_of_voice_pct"), g(av, "competitor_basis") or "no competitors configured"),
        ("Citation accuracy", g(av, "citation_accuracy_pct"), f"{g(av, 'citations_checked', 0)} cited page(s) checked against the crawl"),
        ("Answer accuracy", g(av, "answer_accuracy_pct"), "claims about the brand judged correct"),
        ("Recommendation rate", g(av, "recommendation_rate_pct"), "recommendation-intent answers recommending the brand"),
        ("Citation persistence", g(av, "citation_persistence_pct"), "still mentioned since the last run"),
        ("Query coverage", g(av, "query_coverage_pct"), "distinct queries with a brand mention"),
    ]
    rows = [tr(f"<b>{esc(n)}</b>", score_cell(v, "○ Not measured"), f'<span class="small">{esc(b)}</span>') for n, v, b in metrics]
    out = [table([("Metric", "width:24%"), ("Value", "width:16%"), ("Basis", "")], rows)]
    if log:
        qrows = [tr(esc(clean(g(q, "query"), 90)), esc(g(q, "engine") or ""), f'<span class="mono">{esc(str(g(q, "timestamp") or "")[:16])}</span>',
                    "yes" if g(q, "brand_mentioned") else "no", "yes" if g(q, "brand_cited") else "no",
                    f'<span class="small">{len(g(q, "citations") or [])} URL(s)</span>') for q in log[:15]]
        out.append(f"<h4>Recorded queries ({len(log)} answers; first 15 shown)</h4>")
        out.append(table([("Query", ""), ("Engine", "width:13%"), ("When (UTC)", "width:15%"), ("Mentioned", "width:10%"),
                          ("Cited", "width:8%"), ("Citations", "width:11%")], qrows))
    else:
        out.append('<p class="note">Rates were reported without per-query records, so they are shown but not scored.</p>')
    return "".join(out)


_LIVE_KIND = {"Cited": "pass", "Mentioned": "risk", "Not mentioned": "broken", "Failed to retrieve": "unchecked", "Not tested": "unchecked"}
_YESNO = {True: "yes", False: "no"}


def _gai(d: BookData) -> Dict[str, Any]:
    gai = g(d.report, "geo_aeo_intelligence") or {}
    return gai if isinstance(gai, dict) and gai.get("version") else {}


def _live_data(d: BookData) -> Dict[str, Any]:
    """Live tests from the run, or rebuilt from recorded engine responses for older runs."""
    live = (_gai(d) or {}).get("live")
    if live:
        return live
    bench = g(d.report, "geo_benchmark_report")
    if not bench:
        return {}
    try:
        from app.orchestration.geo_aeo_intelligence import build_live_tests
        brand = g(g(d.report, "geo_readiness") or {}, "entity_name") or ""
        return build_live_tests(bench, [], g(d.report, "website_url") or g(bench, "target_domain") or "", brand)
    except Exception:  # noqa: BLE001
        return {}


def _q(text: Any, n: int = 220) -> str:
    return f'<span class="small">“{esc(clean(text, n))}”</span>' if text else '<span class="muted">—</span>'


def geo_entity_block(geo: Dict[str, Any]) -> str:
    out = []
    eu = geo.get("entity_understanding") or {}
    names = geo.get("entity_names") or {}
    if eu.get("facts") or eu.get("what_it_is"):
        clar = eu.get("clarity", "unclear")
        out.append(f'<p><b>What an AI system can state about the business:</b> {esc(eu.get("what_it_is") or "—")} '
                   f'<span class="small muted">(category: {esc(eu.get("category") or "unclear")})</span> '
                   + status({"clear": "pass", "partial": "risk"}.get(clar, "broken"), f"Entity clarity: {clar}") + "</p>")
        if eu.get("reasoning"):
            out.append(f'<p class="small">{esc(eu["reasoning"])}</p>')
        frows = [tr(esc(f["fact"]), _q(f["quote"]), f'<span class="mono">{esc(url_path(f["url"]))}</span>') for f in eu.get("facts") or []]
        out.append("<h4>Facts an AI system can extract (each quoted from the page)</h4>"
                   + table([("Fact", "width:28%"), ("Source text", ""), ("URL", "width:18%")], frows))
        arows = [tr(esc(a["issue"]), _q(a["quote"]), esc(a.get("effect") or ""), f'<span class="mono">{esc(url_path(a["url"]))}</span>', triage="risk")
                 for a in eu.get("ambiguities") or []]
        if arows:
            out.append("<h4>What makes the entity ambiguous</h4>"
                       + table([("Ambiguity", "width:22%"), ("Source text", ""), ("Effect", "width:26%"), ("URL", "width:14%")], arows))
    if names.get("variants"):
        v = names["verdict"]
        out.append(f'<h4>Names used for the business</h4><p class="small">{status({"consistent": "pass", "inconsistent": "broken"}.get(v, "unchecked"), human(v))} {esc(names.get("note", ""))}</p>')
        nrows = [tr(f"<b>{esc(x['name'])}</b>", esc(", ".join(x["surfaces"])),
                    f'<span class="mono small">{esc(", ".join(url_path(u) for u in x["urls"][:4]))}{" …" if len(x["urls"]) > 4 else ""}</span>')
                 for x in names["variants"]]
        out.append(table([("Name", "width:26%"), ("Where it appears", "width:34%"), ("Pages", "")], nrows))
        out.append(f'<p class="small muted">{esc(names.get("method", ""))}</p>')
    return "".join(out)


def geo_crawler_block(geo: Dict[str, Any], r: Any) -> str:
    ca = geo.get("crawler_access") or {}
    out = []
    rb = ca.get("robots") or {}
    rows = [tr("<b>robots.txt rules for AI crawlers</b>",
               status({"not_blocked": "pass", "blocked": "broken"}.get(rb.get("state"), "unchecked"),
                      {"not_blocked": "Not blocked", "blocked": "Blocked"}.get(rb.get("state"), "Not measured")),
               esc(rb.get("summary", "")))]
    hs = ca.get("http_statuses") or {}
    if hs:
        bad = sum(v for k, v in hs.items() if k.isdigit() and int(k) >= 400)
        rows.append(tr("<b>Pages fetchable (HTTP)</b>", status("risk" if bad else "pass", f"{bad} error(s)" if bad else "All 2xx/3xx"),
                       esc(", ".join(f"HTTP {k}: {v}" for k, v in hs.items()))))
    er = ca.get("empty_renders") or []
    rows.append(tr("<b>Content present in the fetched HTML</b>", status("risk" if er else "pass", f"{len(er)} empty" if er else "Present"),
                   esc(("Empty: " + ", ".join(url_path(u) for u in er[:5])) if er else "Every crawled page returned text content.")))
    out.append(table([("Check", "width:30%"), ("State", "width:16%"), ("Observed", "")], rows))
    mx = ca.get("matrix") or []
    if mx:
        mrows = [tr(f"<b>{esc(human(x['signal']))}</b>", esc(human(x["status"])), f'<span class="small">{esc(clean(x["result"], 220))}</span>') for x in mx]
        out.append("<h4>Crawler policy matrix</h4>" + table([("Signal", "width:22%"), ("State", "width:14%"), ("Measured", "")], mrows))
    llms = ca.get("llms_txt") or []
    if llms:
        out.append('<p class="small"><b>/llms.txt (informational, not scored):</b> '
                   + esc("; ".join(f"{x['file']}: {human(x['state']).lower()}" for x in llms)) + f'. {esc(ca.get("llms_note", ""))}</p>')
    out.append(f'<p class="small muted">{esc(ca.get("scope_note", ""))}</p>')
    return "".join(out)


def geo_claims_block(geo: Dict[str, Any]) -> str:
    claims = geo.get("claims") or []
    if not claims:
        return ""
    lab = {"verified_on_site": ("pass", "Supported on site"), "unsupported": ("risk", "Unsupported"), "contradicted": ("broken", "Contradicted")}
    rows = []
    for c in claims:
        k, l = lab.get(c["status"], ("unchecked", human(c["status"])))
        proof = (f'{_q(c["support_quote"], 160)} <span class="mono small">{esc(url_path(c["support_url"]))}</span>' if c.get("support_quote")
                 else f'<span class="small">{esc(c.get("what_would_verify") or "No proof found on the crawled pages.")}</span>')
        rows.append(tr(_q(c["claim"], 180), f'<span class="mono small">{esc(url_path(c["url"]))}</span>', esc(human(c["type"])), status(k, l), proof, triage=k))
    n_ok = sum(1 for c in claims if c["status"] == "verified_on_site")
    return (f'<p class="small">{n_ok} of {len(claims)} buyer-relevant claims are backed by proof elsewhere on the site. '
            'A claim counts as supported only when a different passage gives concrete proof; the claim repeated is not proof.</p>'
            + table([("Claim as published", ""), ("URL", "width:13%"), ("Type", "width:10%"), ("Status", "width:12%"), ("Proof on site / what would verify it", "width:30%")], rows))


def geo_passages_block(geo: Dict[str, Any]) -> str:
    ps = geo.get("passages") or []
    if not ps:
        return ""
    lab = {"citable": ("pass", "Citable"), "needs_work": ("risk", "Needs work"), "not_citable": ("broken", "Not citable")}
    rows = []
    for p in sorted(ps, key=lambda x: {"citable": 0, "needs_work": 1, "not_citable": 2}.get(x["verdict"], 3)):
        k, l = lab.get(p["verdict"], ("unchecked", p["verdict"]))
        checks = " · ".join(f"{n}: {_YESNO[bool(p.get(key))]}" for key, n in
                            (("self_contained", "stands alone"), ("specific", "specific"), ("entity_named", "names entity"), ("supported", "supported")))
        rows.append(tr(_q(p["quote"], 260), f'<span class="mono small">{esc(url_path(p["url"]))}</span>', status(k, l),
                       f'<span class="small">{esc(checks)}</span><br><span class="small">{esc(p.get("reasoning") or "")}</span>'
                       + (f'<br><span class="small"><b>Improve:</b> {esc(p["improvement"])}</span>' if p.get("improvement") else ""), triage=k))
    n = sum(1 for p in ps if p["verdict"] == "citable")
    return (f'<p class="small">{n} of {len(ps)} reviewed passages meet all four conditions for accurate citation. A factual sentence is not '
            'enough: the passage must stand alone, be specific, name the business or service, and carry no unsupported claim.</p>'
            + table([("Passage as published", ""), ("URL", "width:13%"), ("Verdict", "width:11%"), ("Why", "width:34%")], rows))


def geo_authority_block(geo: Dict[str, Any]) -> str:
    sa = geo.get("source_authority") or {}
    dif = geo.get("differentiation") or {}
    out = []
    prof = sa.get("profiles_linked") or []
    rows = [tr(f"<b>{esc(p['platform'])}</b>", f'<span class="mono small">{esc(clean(p["url"], 80))}</span>',
               esc(", ".join(p.get("linked_from") or []))) for p in prof]
    out.append(f'<p class="small"><b>Off-site profiles linked from the site:</b> {len(prof)}. '
               f'<b>Organization sameAs links:</b> {len(sa.get("same_as") or [])}. {esc(sa.get("offsite_note", ""))} {esc(sa.get("schema_note", ""))}</p>')
    if rows:
        out.append(table([("Platform", "width:18%"), ("Profile", ""), ("Linked from", "width:30%")], rows))
    if dif.get("verdict") and dif["verdict"] != "not_assessed":
        out.append(f'<h4>Source differentiation</h4><p class="small">{status({"differentiated": "pass", "partly": "risk", "generic": "broken"}.get(dif["verdict"], "unchecked"), human(dif["verdict"]))} {esc(dif.get("reasoning") or "")}</p>')
        drows = ([tr("Only here", _q(x["quote"]), esc(x["why"]), f'<span class="mono small">{esc(url_path(x["url"]))}</span>', triage="pass") for x in dif.get("unique") or []]
                 + [tr("Generic", _q(x["quote"]), esc(x["why"]), f'<span class="mono small">{esc(url_path(x["url"]))}</span>', triage="risk") for x in dif.get("generic") or []])
        out.append(table([("Kind", "width:10%"), ("Source text", ""), ("Why", "width:30%"), ("URL", "width:13%")], drows))
    return "".join(out)


def geo_live_block(live: Dict[str, Any]) -> str:
    if not live:
        return '<p class="note"><b>Not tested.</b> No live AI engine was queried. Live visibility is unknown, not zero.</p>'
    out = [f'<p class="note"><b>{esc(human(live.get("state")))}.</b> {esc(live.get("headline", ""))}</p>']
    erows = []
    for e in live.get("engines") or []:
        st = e["state"]
        why = ("; ".join(f"{k} ({v})" for k, v in (e.get("failure_reasons") or {}).items())
               if st != "Not tested" else e.get("not_tested_reason", ""))
        erows.append(tr(f"<b>{esc(e['engine_name'])}</b>", f'<span class="mono small">{esc(e.get("model") or "—")}</span>',
                        status({"Measured": "pass", "Failed to retrieve": "risk"}.get(st, "unchecked"), st),
                        f'<span class="mono">{e["succeeded"]}/{e["attempted"]}</span>', f'<span class="small">{esc(why)}</span>'))
    out.append("<h4>Engines</h4>" + table([("Engine", "width:18%"), ("Model", "width:20%"), ("State", "width:14%"), ("Answers", "width:9%"), ("Errors", "")], erows))
    tests = live.get("tests") or []
    measured = [t for t in tests if t["status"] in ("Cited", "Mentioned", "Not mentioned")]
    if measured:
        rows = []
        for t in measured[:30]:
            cell = (f'<span class="mono small">{esc(url_path(t["cited_page"]))}</span><br><span class="small">relevance: {esc(human(t["citation_relevance"]))} · '
                    f'supports answer: {esc(human(t["cited_page_supports_answer"]))}</span>') if t.get("cited_page") else '<span class="muted">—</span>'
            rows.append(tr(esc(clean(t["question"], 110)), esc(t["engine"]), status(_LIVE_KIND[t["status"]], t["status"]),
                           f'<span class="mono small">{t.get("cited_runs", 0)}/{t.get("mentioned_runs", 0)}/{t["successful_runs"]}</span>', cell,
                           f'<span class="small">{esc(", ".join(t.get("services_named") or []) or "none named")}</span>',
                           f'<span class="small">{esc(", ".join((t.get("competitors_seen") or []) + (t.get("other_sources") or [])[:3]) or "—")}</span>',
                           f'<span class="small">{esc(t.get("likely_gap") or "")}</span>', triage=_LIVE_KIND[t["status"]]))
        out.append(f"<h4>Citation tests ({len(measured)} question-engine pairs with answers)</h4>")
        out.append(table([("Question", ""), ("Engine", "width:9%"), ("Result", "width:9%"), ("Cited/ment./runs", "width:8%"),
                          ("Cited page", "width:16%"), ("Services named", "width:11%"), ("Other brands / sources", "width:13%"),
                          ("Likely gap", "width:17%")], rows))
        ev = [t for t in measured if t.get("response")][:6]
        for t in ev:
            out.append(f'<p class="small"><b>{esc(t["engine"])} · {esc(str(t.get("timestamp", ""))[:16])} UTC · “{esc(clean(t["question"], 120))}”</b><br>'
                       f'{esc(clean(t["response"], 600))}' + (f'<br><span class="mono small">Citations: {esc(", ".join(t.get("citations", [])[:5]))}</span>' if t.get("citations") else "") + "</p>")
    failed = [t for t in tests if t["status"] == "Failed to retrieve"]
    if failed:
        out.append(f'<p class="small">{len(failed)} question-engine pair(s) failed to retrieve an answer. These are excluded from every rate; '
                   'an API error is not a citation result.</p>')
    out.append(f'<p class="small muted">{esc(live.get("method", ""))} Not queried: {esc(", ".join(live.get("surfaces_not_queried") or []))}. '
               'Every response, timestamp, question and citation URL is kept in the data export.</p>')
    return "".join(out)


_SURFACE_STATUS = {"MEASURED": ("pass", "Measured"), "NOT_CONNECTED": ("unchecked", "Not connected"),
                   "NOT_AVAILABLE": ("unchecked", "Not available"), "NOT_CONFIGURED": ("unchecked", "Not set up")}


def ai_surfaces_block(gai: Dict[str, Any]) -> str:
    """Google AI Overviews, AI Mode and Bing Copilot: measured from project tracking, or plainly not connected."""
    data = (gai or {}).get("ai_search_surfaces") or {}
    surfaces = data.get("surfaces") or {}
    if not surfaces:
        return ""
    rows = []
    for name, info in surfaces.items():
        kind, label = _SURFACE_STATUS.get(str(info.get("status")), ("unchecked", human(info.get("status") or "")))
        if info.get("status") == "MEASURED":
            parts = [f"{info.get('checked')} keyword(s) checked"]
            if info.get("shown") is not None:
                parts.append(f"shown on {info.get('shown')} ({info.get('presence_rate_pct')}%)")
            parts.append(f"you cited in {info.get('cited')} ({info.get('citation_rate_pct')}%)")
            top = ", ".join(str(t.get("domain")) for t in (info.get("top_cited_domains") or [])[:5])
            detail = "; ".join(parts) + (f". Most cited: {top}" if top else "")
        else:
            detail = info.get("reason") or ""
        rows.append(tr(f"<b>{esc(name)}</b>", status(kind, label), f'<span class="small">{esc(detail)}</span>',
                       triage="pass" if kind == "pass" else "unchecked"))
    src = data.get("source")
    return ("<h4>Google AI search surfaces</h4>"
            + table([("Surface", "width:22%"), ("Status", "width:14%"), ("Result / how to enable", "")], rows)
            + (f'<p class="small muted">Source: {esc(src)}. These are live Google results, separate from the model-API tests above.</p>' if src else ""))


def ch_geo(d: BookData, num: str, for_pdf: bool, full: bool) -> str:
    r = d.report
    geo_r = g(r, "geo_readiness") or {}
    gai = _gai(d)
    geo = (gai.get("geo") or {}) if gai else {}
    live = _live_data(d)
    out = [
        chapter_open("ch-geo", f"Chapter {num} · Pillar II", "Generative engine optimization (GEO)", chapter_thesis(d, "GEO", full)),
        capability_coverage_block("GEO", d.report),
    ]
    S = Subchapters(num, route_findings([f for f in d.findings if f.pillar == "GEO" or (full and "GEO" in f.pillars)], [
        ("3", r"crawler|llms|robots|\bbot"),
        ("6", r"third[- ]party|review|directory|profile|sameas|authority|testimonial|off-?site"),
        ("4", r"claim|proof|evidence|verif"),
        ("5", r"passage|faq|question|definition|citable|extract"),
        ("2", r"entity|brand|name|schema|identity|h1|heading|meta"),
    ], "2"), for_pdf)

    # 1. Separate measurements: never merged into one readiness score.
    out.append(S.h("1", "What AI systems can understand, trust, extract and cite"))
    eu = geo.get("entity_understanding") or {}
    names = geo.get("entity_names") or {}
    claims = geo.get("claims") or []
    ps = geo.get("passages") or []
    rb = (geo.get("crawler_access") or {}).get("robots") or {}
    ar = g(r, "agent_readiness") or {}
    if not rb:
        sig = next((s for s in (g(ar, "signals", []) or []) if g(s, "key") == "ai_bot_robots"), None)
        summ = str(g(sig, "summary", "") or "")
        rb = {"state": "not_blocked" if (g(sig, "status") == "PRESENT" or "no robots.txt" in summ.lower()) else ("blocked" if sig else "not_measured")}
    live_state = (live or {}).get("state", "not_tested")
    lc = (live or {}).get("counts") or {}
    out.append(kpis([
        ("Entity understanding", esc(human(eu.get("clarity"))) if eu.get("facts") else "—", f"{len(eu.get('facts') or [])} quoted facts" if eu.get("facts") else "not analysed"),
        ("Names used", str(len(names.get("variants") or [])) if names.get("variants") else "—", human(names.get("verdict")) if names else "not measured"),
        ("Claims supported", f"{sum(1 for c in claims if c['status'] == 'verified_on_site')}/{len(claims)}" if claims else "—", "proof elsewhere on site"),
        ("Citable passages", f"{sum(1 for p in ps if p['verdict'] == 'citable')}/{len(ps)}" if ps else "—", "all four conditions met"),
        ("Crawler access", {"not_blocked": "Not blocked", "blocked": "Blocked"}.get(rb.get("state"), "—"), "robots rules only"),
        ("Live AI retrieval", {"measured": f"{lc.get('Cited', 0)} cited", "failed": "Failed", "not_tested": "Not tested"}.get(live_state, "—"),
         {"measured": f"{lc.get('Mentioned', 0)} mentioned · {lc.get('Not mentioned', 0)} not", "failed": "API errors, not results", "not_tested": "unknown, not zero"}.get(live_state, "")),
    ]))
    out.append('<p class="small muted">Six separate measurements. They are never combined into one AI-readiness score: crawler access, '
               'passage quality and live visibility answer different questions.</p>')
    if gai and geo.get("status") not in ("analysed",):
        out.append(f'<p class="note">The AI analysis for GEO did not complete in this run ({esc(human(geo.get("status") or gai.get("status")))}). '
                   'Measured layers below are still shown.</p>')
    elif not gai:
        out.append('<p class="note">This run predates the GEO entity, claim and passage analysis. Re-run the audit to get it. '
                   'Measured layers and recorded engine responses are shown below.</p>')

    # 2. Entity understanding & consistency
    out.append(S.h("2", "Entity understanding & consistency"))
    if geo:
        out.append(geo_entity_block(geo))
    out.append(entity_surfaces_block(geo_r))
    cx = contradictions_section(d, "")
    if cx:
        out.append("<h4>Entity identity conflicts</h4>" + cx.replace("<h3> Entity identity conflicts</h3>", "", 1))

    # 3. Crawler accessibility
    out.append(S.h("3", "AI crawler accessibility"))
    if geo.get("crawler_access"):
        out.append(geo_crawler_block(geo, r))
    else:
        sig_rows = []
        for s in g(ar, "signals", []) or []:
            key = str(g(s, "key"))
            if key.startswith("llms"):
                continue
            st = str(g(s, "status", ""))
            summ = str(g(s, "summary", "") or "")
            ok = st == "PRESENT" or (key == "ai_bot_robots" and "no robots.txt" in summ.lower())
            sig_rows.append(tr(f'<span class="mono">{esc(SIGNAL_LABELS.get(key, human(key)))}</span>', status("pass" if ok else "broken", "Present" if ok else "Missing"),
                               esc(clean(summ, 200)), triage="pass" if ok else "broken"))
        out.append(table([("Signal", "width:28%"), ("State", "width:16%"), ("Observed", "")], sig_rows))
        out.append('<p class="small muted">/llms.txt is informational and not scored: there is no evidence it changes AI citations.</p>')

    # 4. Claims
    out.append(S.h("4", "Claim verification"))
    if claims:
        out.append(geo_claims_block(geo))
    else:
        ca = g(geo_r, "claims_analysis") or {}
        legacy = [c for c in (g(ca, "claims", []) or []) if g(c, "is_fluff") or not g(c, "machine_citable")][:6]
        if legacy:
            crow = [tr(f'<span class="mono">{esc(url_path(g(c, "source_url")))}</span>', _q(g(c, "object") or g(c, "evidence_passage"), 140))
                    for c in legacy]
            out.append('<p class="small">Rule-based extraction (no AI verification in this run): claims without a figure, source or date.</p>'
                       + table([("URL", "width:18%"), ("Claim", "")], crow))

    # 5. Passages
    out.append(S.h("5", "Passage quality & citation readiness"))
    if ps:
        out.append(geo_passages_block(geo))
    else:
        out.append('<p class="small muted">No AI passage review in this run. Rule-based passage counts are not shown: a factual '
                   'sentence is not evidence that a passage would be cited.</p>')

    # 6. Authority & differentiation
    out.append(S.h("6", "Source authority & differentiation"))
    if geo.get("source_authority"):
        out.append(geo_authority_block(geo))
    else:
        out.append('<p class="small muted">Off-site authority was not measured (no review, PR or backlink connector). Schema is not authority.</p>')

    # 7. Live retrieval
    out.append(S.h("7", "Live AI retrieval & citation correctness"))
    acd = g(r, "ai_citation_dashboard") or {}
    gb = g(r, "geo_benchmark_report") or {}
    tqs = g(acd, "tracked_queries", []) or []
    has_live_fallback = bool(tqs or (isinstance(gb, dict) and (g(gb, "total_queries") or g(gb, "engine_aggregates"))))
    surf = ((gai or {}).get("ai_search_surfaces") or {}).get("surfaces") or {}
    if live and surf:
        live = {**live, "surfaces_not_queried": [n for n in (live.get("surfaces_not_queried") or [])
                                                 if (surf.get(n) or {}).get("status") != "MEASURED"]}
    if live or not has_live_fallback:
        out.append(geo_live_block(live))
    out.append(ai_surfaces_block(gai))
    if tqs:
        tq_rows = []
        for q in tqs[:20]:
            q_txt = clean(g(q, "buyer_query") or g(q, "query"), 110)
            q_type = human(g(q, "query_type") or "")
            for eng in (g(q, "engines", []) or []):
                src = clean(g(eng, "source_used") or "")
                cited_u = clean(g(eng, "cited_url") or "")
                ment = bool(g(eng, "was_mentioned"))
                cited = bool(g(eng, "was_cited"))
                if not (ment or cited or (src and src not in ("—", "-"))):
                    continue
                res_k = "pass" if cited else ("risk" if ment else "broken")
                res_l = "Cited" if cited else ("Mentioned" if ment else "Not mentioned")
                target_cell = f'<span class="mono small">{esc(cited_u or src or "—")}</span>'
                tq_rows.append(tr(
                    esc(q_txt), esc(q_type), esc(g(eng, "engine") or ""),
                    status(res_k, res_l), target_cell, triage=res_k,
                ))
        if tq_rows:
            out.append(f"<h4>Prompt-level live AI citation log ({len(tqs)} tracked prompts)</h4>")
            out.append(table(
                [("Prompt", ""), ("Type", "width:14%"), ("Engine", "width:16%"), ("Result", "width:12%"), ("Cited URL / source", "width:22%")],
                tq_rows,
            ))

    if isinstance(gb, dict) and (g(gb, "total_queries") or g(gb, "engine_aggregates")):
        sa = g(gb, "sentiment_audit") or {}
        off = g(gb, "offpage_citation_summary") or {}
        obs_cnt = len(g(r, "observatory_records") or g(acd, "observatory_snapshots") or []) or int(g(sa, "total_evaluated") or 0)
        out.append("<h4>Citation intelligence &amp; repeat-run benchmark</h4>")
        out.append(kpis([
            ("Evaluated runs", str(g(sa, "total_evaluated") or obs_cnt or g(gb, "total_queries", 0)),
             f"{g(gb, 'total_queries', 0)} prompts × {g(gb, 'repeats', 1)} repeats · {esc(g(gb, 'locale') or 'en-US')}"),
            ("Mention rate", f"{fmt_score(g(gb, 'overall_mention_rate_pct'))}%", "across queried API surfaces"),
            ("1st-party citations", f"{fmt_score(g(gb, 'overall_first_party_citation_rate_pct'))}%",
             f"{g(off, 'total_external_citations', 0)} external citations ({g(off, 'unique_authority_domains', 0)} domains)"),
            ("Accuracy &amp; sentiment", f"{fmt_score(g(sa, 'hallucination_rate_pct', 0))}% hall.",
             f"{g(sa, 'clean_responses', 0)}/{g(sa, 'total_evaluated', 0)} clean · hash {esc(str(g(gb, 'reproducibility_hash') or '')[:12])}"),
        ]))
        eaggs = g(gb, "engine_aggregates") or {}
        if isinstance(eaggs, dict) and eaggs:
            erows = []
            for ek, ev in eaggs.items():
                if not isinstance(ev, dict):
                    continue
                erows.append(tr(
                    f"<b>{esc(g(ev, 'engine_name') or ek)}</b>",
                    f'<span class="mono small">{esc(g(ev, "model_version") or "—")}</span>',
                    f'<span class="mono">{g(ev, "queries_succeeded", 0)}/{g(ev, "queries_tested", 0)}</span>',
                    f'<span class="mono">{g(ev, "mention_count", 0)} ({fmt_score(g(ev, "mention_rate_pct"))}%)</span>',
                    esc("Live API surface (not consumer search UI)"),
                ))
            if erows:
                out.append(table(
                    [("Engine", "width:18%"), ("Model", "width:22%"), ("Succeeded", "width:12%"), ("Mentions", "width:16%"), ("Surface", "")],
                    erows,
                ))
        hubs = g(off, "top_authority_hubs", []) or []
        if hubs:
            h_txt = ", ".join(f"{clean(g(h, 'domain') or h)} ({g(h, 'citations', g(h, 'count', ''))})" if isinstance(h, dict) else str(h) for h in hubs[:8])
            out.append(f'<p class="small"><b>Top third-party citation domains:</b> {esc(h_txt)}.</p>')
        delta = g(acd, "score_delta_vs_previous")
        trend_note = (f"Score delta vs previous run: {delta:+.1f}." if isinstance(delta, (int, float))
                      else "Baseline run (no prior snapshot for trend delta; schedule repeat runs for historical tracking and connect GA4 for AI referral traffic).")
        out.append(f'<p class="small muted">{esc(trend_note)} Stored raw observatory snapshots: {obs_cnt}.</p>')

    out.append(passing_strip("GEO CHECKS", [c.name for c in d.pillar_checks("GEO") if c.status == "pass"]))
    out.append(workspace_sections.chapter_sections(d, S, workspace_sections.GEO_SECTIONS))
    out.append(S.end())
    out.append(register_digest(d, "GEO", f"{S.n}.{S.next_key()}", own_only=not full))
    out.append(check_ledger(d.pillar_checks("GEO"), "GEO"))
    out.append("</section>")
    return "".join(out)


_AEO_METRIC_LABELS = [
    ("on_site_coverage", "On-site coverage"),
    ("search_result_visibility", "Search-result visibility"),
    ("ai_answer_visibility", "AI answer visibility"),
    ("citation_presence", "Citation presence"),
    ("citation_correctness", "Citation correctness"),
    ("referral_traffic", "Referral traffic"),
]


def aeo_question_block(qi: Any) -> str:
    """§5.2-§5.6: the question universe, its answers, and six separate visibility metrics."""
    questions = g(qi, "questions", []) or []
    if not questions:
        return ""
    out = []
    metrics = g(qi, "metrics", {}) or {}
    mrows = []
    for key, label in _AEO_METRIC_LABELS:
        m = metrics.get(key) or {}
        val = m.get("value_pct")
        shown = score_cell(val, "○ Not measured") if key != "referral_traffic" else (
            f"<b>{esc(str(m.get('value')))}</b>" if m.get("value") is not None else '<span class="muted">Not measured</span>')
        mrows.append(tr(f"<b>{esc(label)}</b>", shown, f'<span class="small">{esc(m.get("basis", ""))}</span>',
                        f'<span class="small muted">{esc(m.get("source", ""))}</span>'))
    out.append("<h4>Six separate measurements</h4>")
    out.append(table([("Measurement", "width:22%"), ("Value", "width:12%"), ("Basis", ""), ("Source", "width:14%")], mrows))
    out.append('<p class="small muted">These are different measurements and are never combined: answering a question on the site '
               'does not mean a search engine or AI engine surfaces that answer.</p>')

    src = g(qi, "sources", {}) or {}
    srows = [tr(esc(v.get("label", k)), esc(human(v.get("status", ""))), f'<span class="mono">{v.get("questions", 0)}</span>')
             for k, v in src.items()]
    out.append("<h4>Question sources</h4>" + table([("Source", ""), ("State", "width:22%"), ("Questions", "width:12%")], srows))
    if g(qi, "template_only"):
        out.append('<p class="note">Only the template buyer graph supplied questions. Connect Search Console or add customer '
                   'research, support or sales questions to ground the universe in real demand.</p>')
    dist = g(qi, "intent_distribution", {}) or {}
    out.append(f'<p class="small">{len(questions)} questions after consolidating {g(qi, "duplicates_consolidated", 0)} duplicate(s). '
               + esc(" · ".join(f"{human(k)} {v}" for k, v in dist.items() if v)) + "</p>")

    ranked = sorted(questions, key=lambda q: -(g(q, "business_value", 0) or 0))[:15]
    qrows = []
    for q in ranked:
        qual = g(q, "quality") or {}
        live = g(q, "live_answers", []) or []
        live_txt = ("not tested" if g(q, "live_status") != "TESTED"
                    else f"{sum(1 for a in live if g(a, 'site_appears'))}/{len(live)} answers show the site")
        st = str(g(q, "status", ""))
        qrows.append(tr(esc(clean(g(q, "question"), 110)), esc(human(g(q, "intent"))),
                        status({"COVERED": "pass", "PARTIAL": "risk"}.get(st, "broken"), human(st)),
                        f'<span class="mono">{esc(url_path(g(q, "canonical_url")) if g(q, "canonical_url") else "—")}</span>',
                        score_cell(g(qual, "score"), "—"), f'<span class="mono">{fmt_score(g(q, "business_value"))}</span>',
                        f'<span class="small">{esc(live_txt)}</span>',
                        triage={"COVERED": "pass", "PARTIAL": "risk"}.get(st, "broken")))
    out.append("<h4>Highest-value buyer questions</h4>")
    out.append(table([("Question", ""), ("Intent", "width:11%"), ("On site", "width:10%"), ("Canonical URL", "width:15%"),
                      ("Answer quality", "width:9%"), ("Value", "width:7%"), ("Live", "width:14%")], qrows))

    gaps = g(qi, "prioritized_gaps", []) or []
    if gaps:
        grows = [tr(f'<span class="mono">{g(x, "rank")}</span>', esc(clean(g(x, "question"), 120)), esc(human(g(x, "intent"))),
                    f'<span class="mono">{fmt_score(g(x, "business_value"))}</span>',
                    f'<span class="small">{esc(", ".join(human(m).lower() for m in (g(x, "missing", []) or [])))}</span>')
                 for x in gaps[:10]]
        out.append("<h4>Unanswered questions, by business value</h4>")
        out.append(table([("#", "width:5%"), ("Question", ""), ("Intent", "width:12%"), ("Value", "width:8%"), ("Missing", "width:26%")], grows))

    cmp_ = g(qi, "comparison") or {}
    if cmp_:
        out.append(f'<p class="small"><b>Since the previous run:</b> coverage {fmt_score(g(cmp_, "previous_coverage_pct"))}% → '
                   f'{fmt_score(g(cmp_, "current_coverage_pct"))}% over {g(cmp_, "comparable_questions", 0)} comparable question(s); '
                   f'{len(g(cmp_, "newly_covered", []) or [])} newly answered, {len(g(cmp_, "lost_coverage", []) or [])} lost, '
                   f'{len(g(cmp_, "canonical_url_changed", []) or [])} moved to a different URL.</p>')
    for note in g(qi, "disclaimers", []) or []:
        out.append(f'<p class="small muted">{esc(note)}</p>')
    return "".join(out)


_DIM_KIND = {"direct": "pass", "complete": "pass", "specific": "pass", "supported": "pass", "high": "pass",
             "indirect": "risk", "partial": "risk", "generic": "risk", "unsupported": "risk", "medium": "risk",
             "none": "broken", "missing": "broken", "low": "broken"}
_VERDICT = {"answered": ("pass", "Answered"), "partial": ("risk", "Partial"), "unanswered": ("broken", "Unanswered"),
            "not_evaluated": ("unchecked", "Not evaluated")}


def _dim(v: Any) -> str:
    return status(_DIM_KIND.get(str(v), "unchecked"), human(v) if v else "—")


def ch_aeo(d: BookData, num: str, for_pdf: bool, full: bool) -> str:
    aeo = (_gai(d).get("aeo") or {}) if _gai(d) else {}
    if not aeo or aeo.get("status") != "analysed":
        return _ch_aeo_legacy(d, num, for_pdf, full, note=(
            f"The AI buyer-question analysis did not complete in this run ({human(aeo.get('status'))})." if aeo else
            "This run predates the AI buyer-question analysis. Re-run the audit to get per-question answer quality."))
    out = [
        chapter_open("ch-aeo", f"Chapter {num} · Pillar III", "Answer engine visibility (AEO)", chapter_thesis(d, "AEO", full)),
        capability_coverage_block("AEO", d.report),
    ]
    S = Subchapters(num, route_findings([f for f in d.findings if f.pillar == "AEO" or (full and "AEO" in f.pillars)], [
        ("5", r"faq|schema|markup|structured|heading"),
        ("3", r"unanswered|missing answer|pricing|demo|question"),
    ], "2"), for_pdf)
    evals = aeo.get("evaluations") or []
    tot = aeo.get("questions_total", 0)

    out.append(S.h("1", "Buyer questions & coverage"))
    out.append(kpis([
        ("Answered", f"{aeo.get('answered', 0)}/{tot}", "direct, complete, supported"),
        ("Partial", f"{aeo.get('partial', 0)}/{tot}", "not counted as answered"),
        ("Unanswered", f"{aeo.get('unanswered', 0)}/{tot}", "no page answers it"),
        ("Live AI answers", str(sum(1 for e in evals if any(x.get("status") in ("Cited", "Mentioned", "Not mentioned") for x in e.get("live") or []))),
         "questions with recorded engine answers"),
    ]))
    out.append(f'<p class="note">{esc(aeo.get("denominator_note", ""))}</p>')
    src = aeo.get("question_sources") or {}
    gsc = aeo.get("search_console") or {}
    if gsc.get("status") == "MEASURED":
        gsc_note = (f" {gsc.get('questions_used', 0)} question(s) are real searches from Search Console "
                    f"({gsc.get('queries_available') or 0} queries available).")
    else:
        gsc_note = f" Search Console: not connected. {gsc.get('reason') or 'Connect it so questions come from real searches.'}"
    out.append('<p class="small"><b>Question sources:</b> ' + esc(" · ".join(f"{k}: {v}" for k, v in src.items()))
               + "." + esc(gsc_note) + " Support and sales questions: not connected.</p>")
    ic = aeo.get("independent_check") or {}
    if ic:
        out.append(f'<p class="small"><b>Independent check:</b> every answer first judged “answered” was re-checked by a second, '
                   f'sceptical review against the page text. {ic.get("confirmed", 0)} confirmed; {ic.get("rejected", 0)} rejected and '
                   f'counted as partial' + (f'; {ic["unavailable"]} could not be checked and are counted as partial' if ic.get("unavailable") else "")
                   + ".</p>")
    topics = aeo.get("by_topic") or []
    if len(topics) > 1:
        trows = [tr(f"<b>{esc(t['topic'])}</b>", f'<span class="mono">{t["answered"]}/{t["total"]}</span>',
                    f'<span class="mono">{t["partial"]}</span>', f'<span class="mono">{t["unanswered"]}</span>',
                    triage="pass" if t["answered"] == t["total"] else ("broken" if t["answered"] == 0 else "risk")) for t in topics]
        out.append("<h4>Coverage by buyer topic (same question set)</h4>"
                   + table([("Topic", ""), ("Answered", "width:12%"), ("Partial", "width:10%"), ("Unanswered", "width:12%")], trows))
    if aeo.get("not_evaluated"):
        out.append(f'<p class="small muted">{aeo["not_evaluated"]} question(s) were not evaluated by the model and are excluded from the counts.</p>')

    out.append(S.h("2", "Answer quality per question"))
    rows = []
    _order = {"answered": 2, "partial": 1, "unanswered": 0, "not_evaluated": 3}
    _iorder = {"transactional": 0, "commercial": 1, "comparison": 2, "trust": 3}
    evals = sorted(evals, key=lambda e: (e.get("topic") != "Core buyer questions", _order.get(e.get("verdict"), 4),
                                         _iorder.get(e.get("intent"), 5)))
    for e in evals:
        k, l = _VERDICT.get(e.get("verdict"), ("unchecked", "—"))
        basis_txt = clean(e.get("basis") or "", 110)
        src_txt = clean(e.get("source") or "", 40)
        rag_line = (f'<br><span class="small muted">RAG grounding ({esc(src_txt)}): {esc(basis_txt)}</span>'
                    if basis_txt else (f'<br><span class="small muted">Source: {esc(src_txt)}</span>' if src_txt else ""))
        rows.append(tr(esc(clean(e["question"], 120)) + f'<br><span class="small muted">{esc(human(e.get("intent")))} · {esc(e.get("topic") or "")}</span>' + rag_line,
                       status(k, l), _dim(e.get("directness")), _dim(e.get("completeness")), _dim(e.get("specificity")),
                       _dim(e.get("evidence")), _dim(e.get("buyer_usefulness")),
                       f'<span class="mono small">{esc(url_path(e["best_url"]) if e.get("best_url") else "—")}</span>', triage=k))
    out.append(table([("Buyer question", ""), ("Verdict", "width:10%"), ("Directness", "width:9%"), ("Completeness", "width:10%"),
                      ("Specificity", "width:9%"), ("Evidence", "width:9%"), ("Buyer usefulness", "width:9%"), ("Page", "width:13%")], rows))
    quoted = [e for e in evals if e.get("answer_quote")][:40]
    if quoted:
        qrows = [tr(esc(clean(e["question"], 90)), _q(e["answer_quote"], 260),
                    f'<span class="small">correctness: {esc(human(e.get("correctness")))} · extractable alone: {_YESNO[bool(e.get("extractable"))]} · '
                    f'names the business: {_YESNO[bool(e.get("entity_clear"))]}'
                    + (f' · independent check: {esc(e["independent_check"])}' if e.get("independent_check") else "")
                    + (f'<br>{esc(e["gap"])}' if e.get("independent_check") == "rejected" else "") + '</span>') for e in quoted]
        out.append("<h4>What the site says now (verbatim)</h4>" + table([("Question", "width:26%"), ("Current answer", ""), ("Checks", "width:28%")], qrows))

    out.append(S.h("3", "Question-to-content mapping"))
    mrows = [tr(esc(clean(m["question"], 110)), f'<span class="mono small">{esc(m["current_page"])}</span>',
                f'<span class="small">{esc(m["gap"])}</span>', f'<span class="small">{esc(m["action"])}</span>',
                triage=_VERDICT.get(m["verdict"], ("unchecked",))[0])
             for m in sorted(aeo.get("mapping") or [], key=lambda m: _order.get(m.get("verdict"), 4))]
    out.append(table([("Buyer question", "width:28%"), ("Current page", "width:14%"), ("Gap", "width:28%"), ("Recommended action", "")], mrows))

    out.append(S.h("4", "Recommended answer structures"))
    todo = [e for e in evals if e.get("verdict") in ("partial", "unanswered") and (e.get("recommended_structure") or e.get("facts_to_supply"))]
    todo.sort(key=lambda e: (_iorder.get(e.get("intent"), 5), e.get("verdict") != "unanswered"))
    if len(todo) > (15 if not full else 10):
        out.append(f'<p class="small muted">Showing the {15 if not full else 10} highest-intent of {len(todo)} questions that need an answer; '
                   'every structure is in the data export.</p>')
    if not todo:
        out.append('<p class="small muted">No partial or unanswered question needs a new answer structure.</p>')
    for e in todo[: (10 if full else 15)]:
        k, l = _VERDICT[e["verdict"]]
        parts = [f'<div class="small" style="margin:8px 0"><b>{esc(e["question"])}</b> {status(k, l)}']
        if e.get("recommended_structure"):
            parts.append("<ol>" + "".join(f"<li>{esc(x)}</li>" for x in e["recommended_structure"]) + "</ol>")
        if e.get("facts_available"):
            parts.append("<b>Facts already on the site:</b><ul>" + "".join(
                f'<li>{esc(f["fact"])}: “{esc(clean(f["quote"], 160))}” <span class="mono">{esc(url_path(f["url"]))}</span></li>' for f in e["facts_available"]) + "</ul>")
        if e.get("facts_to_supply"):
            parts.append("<b>Facts the business must supply (not on the site; not invented here):</b> " + esc("; ".join(e["facts_to_supply"])))
        if e.get("verification"):
            parts.append(f"<br><b>Verification:</b> {esc(e['verification'])}")
        parts.append("</div>")
        out.append("".join(parts))
    out.append('<p class="small muted">Structures are illustrative. Any figure, price, timeline or certification not already on the site is '
               'replaced with “[business to confirm]”.</p>')

    out.append(S.h("5", "FAQ markup & extractable structure"))
    ar = g(d.report, "agent_readiness") or {}
    faq = next((x for x in (g(ar, "signals", []) or []) if g(x, "key") == "faq_schema"), None)
    if faq:
        ok = g(faq, "status") == "PRESENT"
        out.append(f'<p class="small">{status("pass" if ok else "unchecked", "FAQPage / QAPage present" if ok else "No FAQPage / QAPage markup")} '
                   f'{esc(clean(g(faq, "summary")))} Add FAQ markup only where the page visibly shows the questions and answers; '
                   'markup does not guarantee enhanced results.</p>')

    out.append(S.h("6", "Live answers to these questions"))
    tested = [e for e in evals if any(x.get("status") in ("Cited", "Mentioned", "Not mentioned") for x in e.get("live") or [])]
    lae = g(g(d.report, "aeo_intelligence") or {}, "live_answer_evaluation") or {}
    lae_total = int(g(lae, "total_questions_tested", 0) or 0)
    if tested:
        lrows = [tr(esc(clean(e["question"], 110)), esc("; ".join(f'{x["engine"]}: {x["status"]}' for x in e["live"])))
                 for e in tested]
        out.append(table([("Question", "width:45%"), ("Engine results", "")], lrows))
    if lae_total > 0:
        out.append(kpis([
            ("Live queries tested", str(lae_total), clean(g(lae, "connection_status") or "CONNECTED")),
            ("Direct answer rate", f"{fmt_score(g(lae, 'direct_answer_rate_pct'))}%", "answered directly"),
            ("Avg completeness", f"{fmt_score(g(lae, 'average_completeness_pct'))}%", "answer depth"),
            ("Citation correctness", f"{fmt_score(g(lae, 'citation_correctness_rate_pct'))}%", f"hallucination {fmt_score(g(lae, 'hallucination_rate_pct'))}%"),
        ]))
        lae_res = g(lae, "results", []) or []
        if lae_res:
            rrows = []
            for item in lae_res[:15]:
                q_s = clean(g(item, "question_text") or g(item, "question"), 105)
                surf = clean(g(item, "surface") or g(item, "engine") or "Live engine")
                cit = clean(g(item, "cited_url") or g(item, "source_url") or "—")
                ok = bool(g(item, "is_direct_answer", g(item, "answered", True)))
                rrows.append(tr(esc(q_s), esc(surf), status("pass" if ok else "risk", "Answered" if ok else "Partial"),
                                f'<span class="mono small">{esc(cit)}</span>', triage="pass" if ok else "risk"))
            out.append(f"<h4>Sample live engine evaluations (showing {len(rrows)} of {lae_total})</h4>")
            out.append(table([("Question", ""), ("Surface", "width:16%"), ("Status", "width:12%"), ("Cited URL", "width:24%")], rrows))
    elif not tested:
        live = _live_data(d)
        out.append(f'<p class="note"><b>Not claimed.</b> None of these questions has a recorded live engine answer in this run. '
                   f'{esc((live or {}).get("headline", ""))} Whether these answers appear in AI engines is unknown, not zero. '
                   'See the GEO chapter for every engine request and its result.</p>')
    out.append(workspace_sections.chapter_sections(d, S, workspace_sections.AEO_SECTIONS))
    out.append(S.end())
    out.append(register_digest(d, "AEO", f"{S.n}.{S.next_key()}", own_only=not full))
    out.append(check_ledger(d.pillar_checks("AEO"), "AEO"))
    out.append("</section>")
    return "".join(out)


def _ch_aeo_legacy(d: BookData, num: str, for_pdf: bool, full: bool, note: str = "") -> str:
    r = d.report
    geo = g(r, "geo_readiness") or {}
    aeo = g(r, "aeo_intelligence") or {}
    q50 = g(geo, "question_graph_50") or {}
    summ = g(aeo, "summary") or {}
    out = [
        chapter_open("ch-aeo", f"Chapter {num} · Pillar III", "Answer engine visibility (AEO)", chapter_thesis(d, "AEO", full)),
        capability_coverage_block("AEO", d.report),
    ]
    S = Subchapters(num, route_findings([f for f in d.findings if f.pillar == "AEO" or (full and "AEO" in f.pillars)], [
        ("5", r"faq|schema|question heading|markup|structured"),
        ("3", r"unanswered|missing answer|pricing|demo"),
    ], "2"), for_pdf)
    out.append(S.h("1", "Question universe & coverage"))
    av = g(r, "ai_visibility_scorecard") or {}
    qi = g(aeo, "question_intelligence") or {}
    tested = [q for q in (g(qi, "questions", []) or []) if g(q, "live_status") == "TESTED"]
    if tested:
        out.append(f'<p class="note"><b>{len(tested)} buyer question(s) were asked of live answer engines verbatim.</b> '
                   'Live results below refer only to those questions.</p>')
    else:
        out.append('<p class="note"><b>No live engine answer was recorded for these questions.</b> ' + esc((_live_data(d) or {}).get("headline", "") or clean(g(av, "not_measured_reason"), 200))
                   + " AI answer visibility, citation presence and correctness are therefore not claimed; on-site coverage below is measured.</p>")
    if note:
        out.append(f'<p class="note">{esc(note)}</p>')
    out.append(aeo_question_block(qi))

    unanswered = []
    out.append('<p class="small muted">Older runs also carried a 50-question template graph and a 6-question core set. They used '
               'different question sets and keyword matching, so they are not shown: this chapter uses one question set and one denominator.</p>')

    ac = [a for a in (g(aeo, "answer_completeness", []) or [])
          if not re.search(r"/(privacy|terms|cookie|legal)", str(g(a, "target_url") or ""))
          and not re.match(r"\s*\d+\.", str(g(a, "question_text") or ""))
          and not any("ingredient" in str(g(e, "element_name") or "").lower() or "contraindication" in str(g(e, "element_name") or "").lower()
                      for e in (g(a, "elements_evaluated", []) or []))]
    if ac:
        rows = []
        for a in ac:
            st = str(g(a, "answer_status", "")).upper()
            kind = {"COMPLETE": "pass", "FULL": "pass", "FULLY_ANSWERED": "pass", "PARTIAL": "risk"}.get(st, "broken")
            missing = [g(e, "element_name") for e in (g(a, "elements_evaluated", []) or []) if g(e, "is_mandatory") and not g(e, "is_present")]
            rows.append(tr(esc(clean(g(a, "question_text"), 120)), f'<span class="mono small">{esc(url_path(g(a, "target_url")))}</span>',
                           score_cell(g(a, "completeness_score_pct")), esc(", ".join(missing) or "—"), triage=kind))
        out.append(S.h("4", "Product question answer completeness"))
        out.append(table([("Question", "width:38%"), ("Best page", "width:20%"), ("Complete", "width:16%"), ("Missing required elements", "")], rows))

    ar = g(r, "agent_readiness") or {}
    faq = next((x for x in (g(ar, "signals", []) or []) if g(x, "key") == "faq_schema"), None)
    sx = g(geo, "schema_crosscheck") or {}
    rows = []
    if faq:
        ok = g(faq, "status") == "PRESENT"
        rows.append(tr("<b>FAQPage / QAPage markup</b>", status("pass" if ok else "broken", "✓ Present" if ok else "● Missing"), esc(clean(g(faq, "summary"))), triage="pass" if ok else "broken"))
    if g(sx, "detected_schemas"):
        rows.append(tr("<b>Schema types on sample</b>", status("unchecked", "Observed"),
                       esc(f"Detected: {', '.join(g(sx, 'detected_schemas', []))}. A type is recommended only where the page visibly shows what it describes."), triage="unchecked"))
    pe = g(aeo, "passage_extractability", []) or []
    if pe:
        direct = sum(int(g(x, "direct_answer_passages_count", 0) or 0) for x in pe)
        total = sum(int(g(x, "total_passages_analyzed", 0) or 0) for x in pe)
        rows.append(tr("<b>Direct-answer passages</b>", status("pass" if direct else "broken", f"{direct} of {total}"),
                       esc("Passages that answer a question in the first sentence, extractable without surrounding context."), triage="pass" if direct else "broken"))
    if rows:
        out.append(S.h("5", "FAQ, question markup & direct-answer passages"))
        out.append(table([("Signal", "width:26%"), ("State", "width:16%"), ("Observed", "")], rows))
    aeo_ex = (d.enterprise_extras or {}).get("aeo") or {}
    if aeo_ex:
        sf = aeo_ex.get("serp_features") or {}
        sf_summary = ", ".join(f"{k}: {v}" for k, v in sf.items()) if sf else "SERP feature tracker not connected"
        out.append(S.h("6", "Live answer engines, SERP features & conversational readiness"))
        out.append(table([("Enterprise AEO signal", "width:30%"), ("State", "width:22%"), ("Observed", "")], [
            tr("<b>Live answer-engine citation matrix</b>", esc(human(aeo_ex.get("live_connection_status"))),
               f"Tested: {aeo_ex.get('live_tested', 0)} · Citation accuracy: {fmt_score(aeo_ex.get('live_citation_rate'))}% · Hallucination rate: {fmt_score(aeo_ex.get('live_hallucination_rate'))}%"),
            tr("<b>SERP features &amp; snippet eligibility</b>", "Measured" if sf else "Connector required", esc(sf_summary)),
            tr("<b>Conversational / voice &amp; comparison coverage</b>",
               f"{fmt_score(aeo_ex.get('conversational_score'))}/100" if aeo_ex.get("conversational_score") is not None else esc(human(aeo_ex.get("voice_status"))),
               "Evaluates spoken-answer extractability and comparison queries ('X vs Y', 'Best X for Y')."),
        ]))
    aq = answer_quality_section(d, "")
    if aq:
        out.append(S.h("7", "Buyer-query answer quality"))
        out.append(aq.replace("<h3> Buyer-query answer quality</h3>", "", 1))
    if full and unanswered and len(unanswered) > 12:
        out.append(f'<p class="small muted">All {len(unanswered)} unanswered questions are listed in Appendix F.</p>')
    out.append(workspace_sections.chapter_sections(d, S, workspace_sections.AEO_SECTIONS))
    out.append(S.end())
    out.append(register_digest(d, "AEO", f"{S.n}.{S.next_key()}", own_only=not full))
    out.append(check_ledger(d.pillar_checks("AEO"), "AEO"))
    out.append("</section>")
    return "".join(out)


def _homepage_shot(d: BookData) -> Tuple[str, str]:
    for f in d.findings:
        if f.screenshot and f.screenshot_note.startswith("Viewport capture of / "):
            return f.screenshot, f.screenshot_note
    for f in d.findings:
        if f.screenshot:
            return f.screenshot, f.screenshot_note
    return "", ""


def _wcag_kpi(ci: Any, w: Any) -> Tuple[str, str, str]:
    acc = g(ci, "accessibility") or {}
    if g(acc, "status") == "RUN":
        n = len(g(acc, "violations", []) or [])
        return ("Automated WCAG", f"{n} rule{'s' if n != 1 else ''}", f"violated · axe-core on {g(acc, 'pages_tested')} page(s); not a conformance claim")
    if g(w, "compliance_score") is not None:
        return ("WCAG (static checks)", f"{fmt_score(g(w, 'compliance_score'))}%",
                f"{g(w, 'violations_count', 0)} violations / {g(w, 'total_checks_performed', 0)} HTML checks; not a conformance claim")
    return ("Automated WCAG", "—", "not tested")


def _shot(path: Optional[str], for_pdf: bool) -> str:
    """Embed a highlighted screenshot when the file exists (small PNGs only)."""
    import base64 as _b64
    import os as _os
    if not path or not _os.path.exists(path) or _os.path.getsize(path) > 1_500_000:
        return ""
    data = _b64.b64encode(open(path, "rb").read()).decode()
    return f'<img src="data:image/png;base64,{data}" alt="Highlighted screenshot" style="max-width:100%;border:1px solid #ddd;margin:4px 0">'


_LEVEL_LABEL = {"POTENTIAL_UX_ISSUE": "Potential UX issue", "OBSERVED_FAILURE": "Observed failure",
                "MEASURED_ABANDONMENT": "Measured abandonment", "VERIFIED_REVENUE_IMPACT": "Verified revenue impact"}


def conversion_lab_block(ci: Any, for_pdf: bool) -> str:
    if not ci:
        return ""
    out = []
    live = g(ci, "pages_tested_live", []) or []
    # A page counts as tested only when the browser completed at least one step there (timeouts are not tests).
    trans = g(ci, "transcripts", {}) or {}
    if trans:
        done = [u for u, evs in trans.items() if any(str(g(e, "action")) != "error" for e in (evs or []))]
        failed = [u for u in trans if u not in done]
        lab_txt = (f"{len(done)} page(s) exercised in a live browser"
                   + (f"; {len(failed)} page(s) attempted but the browser run failed (timeout or error), so they were not tested" if failed else "")
                   + f"; {len(g(ci, 'pages_static_only', []) or [])} inspected from HTML only.")
    else:
        lab_txt = f"{len(live)} page(s) tested in a live browser; {len(g(ci, 'pages_static_only', []) or [])} inspected from HTML only."
    out.append(f'<p class="note"><b>Conversion lab.</b> {esc(lab_txt)} {esc(g(ci, "safety", ""))}</p>')

    lv = g(ci, "issues_by_evidence_level", {}) or {}
    defs = g(ci, "evidence_levels", {}) or {}
    out.append("<h4>Evidence levels</h4>" + table([("Level", "width:24%"), ("Issues", "width:9%"), ("Meaning", "")],
               [tr(f"<b>{esc(_LEVEL_LABEL.get(k, k))}</b>", f'<span class="mono">{lv.get(k, 0)}</span>', f'<span class="small">{esc(v)}</span>')
                for k, v in defs.items()]))

    routes = g(ci, "routes", {}) or {}
    rrows = [tr(esc(human(k)), status("pass" if v.get("found") else "unchecked", "Found" if v.get("found") else "Not found"),
                f'<span class="mono">{v.get("count", 0)}</span>',
                f'<span class="small">{esc(", ".join(url_path(u) for u in (v.get("pages") or [])[:3]))}</span>') for k, v in routes.items()]
    out.append("<h4>Conversion routes</h4>" + table([("Route", "width:24%"), ("State", "width:14%"), ("Count", "width:8%"), ("Pages", "")], rrows))
    dims = g(ci, "dimension_summary", {}) or {}
    drows = [tr(f"<b>{esc(human(k))}</b>", score_cell(v.get("pct"), "○ Not tested"), f'<span class="small">{v.get("passed", 0)} of {v.get("checked", 0)} checked</span>')
             for k, v in dims.items()]
    out.append(table([("Dimension", "width:30%"), ("Pass rate", "width:16%"), ("Basis", "")], drows))

    forms = [f for f in (g(ci, "forms", []) or []) if g(f, "purpose") not in ("search", "login", "other")]
    if forms:
        def cell(v: Any, ok: Any) -> str:
            if v is None or v == "NOT_TESTED":
                return '<span class="muted">Not tested</span>'
            return status("pass" if ok else "broken", human(str(v)) if not isinstance(v, bool) else ("Yes" if v else "No"))
        frows = [tr(f'<span class="mono">{esc(url_path(g(f, "page_url")))}#{esc(g(f, "form_id"))}</span>', esc(human(g(f, "purpose"))),
                    status("pass", "Yes"), cell(g(f, "visible"), g(f, "visible") != "HIDDEN"), cell(g(f, "operable"), g(f, "operable")),
                    cell(g(f, "submits"), g(f, "submits") in ("VERIFIED", "REQUEST_BLOCKED_BY_AUDIT")),
                    f'<span class="small">{esc(clean(g(f, "submission_detail"), 160))}</span>') for f in forms]
        out.append("<h4>Lead forms: four separate states (CRO-01)</h4>")
        out.append(table([("Form", "width:16%"), ("Purpose", "width:11%"), ("Present", "width:8%"), ("Visible", "width:12%"),
                          ("Operable", "width:9%"), ("Submits", "width:14%"), ("Detail", "")], frows))
        out.append('<p class="small muted">“Request blocked by audit” means the form tried to send and Dristik stopped the request: '
                   'the client-side path works, delivery was not tested. Real submission is only tested in an authorised sandbox.</p>')

    acc = g(ci, "accessibility", {}) or {}
    if g(acc, "status") == "RUN":
        arows = [tr(f'<span class="mono">{esc(g(v, "rule"))}</span>', esc(human(g(v, "impact") or "")), esc(clean(g(v, "help"), 120)),
                    f'<span class="mono">{g(v, "nodes", 0)}</span>', esc(", ".join(g(v, "wcag", []) or [])),
                    triage="broken" if g(v, "impact") in ("critical", "serious") else "risk") for v in (g(acc, "violations", []) or [])[:15]]
        out.append(f'<h4>Automated accessibility ({esc(g(acc, "engine", ""))})</h4>')
        out.append(table([("Rule", "width:16%"), ("Impact", "width:10%"), ("Issue", ""), ("Elements", "width:9%"), ("WCAG tags", "width:18%")], arows)
                   or '<p class="small">No automated rule violations on the tested pages.</p>')
        mr = g(acc, "manual_review", []) or []
        out.append("<h4>Needs manual review</h4>" + table([("Criterion", "width:12%"), ("Check", "")],
                   [tr(f'<span class="mono">{esc(g(m, "criterion"))}</span>', esc(g(m, "check"))) for m in mr]))
        out.append(f'<p class="small muted">{esc(g(acc, "disclaimer", ""))} {esc(g(acc, "reproduce", ""))}</p>')

    issues = [i for i in (g(ci, "issues", []) or []) if not str(g(i, "issue_id")).startswith("axe:")]
    if issues:
        order = {"VERIFIED_REVENUE_IMPACT": 0, "MEASURED_ABANDONMENT": 1, "OBSERVED_FAILURE": 2, "POTENTIAL_UX_ISSUE": 3}
        out.append("<h4>Conversion and UX issues</h4>")
        for i in sorted(issues, key=lambda x: order.get(g(x, "evidence_level"), 9))[:20]:
            out.append(f'<div class="small" style="margin:6px 0"><b>{esc(g(i, "title"))}</b> · '
                       f'{esc(_LEVEL_LABEL.get(g(i, "evidence_level"), ""))} · <span class="mono">{esc(url_path(g(i, "url")) if g(i, "url") else "site")}</span><br>'
                       f'{esc(clean(g(i, "detail"), 300))}</div>' + _shot(g(i, "screenshot_path"), for_pdf))

    fn = g(ci, "funnel", {}) or {}
    stages = g(fn, "stages", []) or []
    if stages:
        frows = [tr(f"<b>{esc(g(st, 'stage'))}</b>", f'<span class="mono">{g(st, "value"):,}</span>' if g(st, "value") is not None
                    else '<span class="muted">Not measured</span>', f'<span class="small">{esc(g(st, "source"))}</span>') for st in stages]
        out.append("<h4>Conversion funnel (analytics)</h4>" + table([("Stage", "width:26%"), ("Value", "width:18%"), ("Source", "")], frows))
        cov = g(ci, "analytics_coverage", {}) or {}
        out.append(f'<p class="small">Analytics connector: {esc(human(g(fn, "analytics_state", "")))}; tags on page: '
                   f'{esc(", ".join(g(cov, "tags_detected", []) or []) or "none")}. Conversion rate: '
                   f'{fmt_score(g(fn, "conversion_rate_pct")) + "%" if g(fn, "conversion_rate_pct") is not None else "not measured"}. '
                   f'{esc(g(cov, "disclosure", ""))}</p>')
    segs = g(fn, "segments", {}) or {}
    for key, label in (("devices", "Device"), ("sources", "Channel")):
        rows_ = g(segs, key, []) or []
        if rows_:
            out.append(f"<h4>Conversion by {label.lower()} (GA4)</h4>" + table(
                [(label, "width:30%"), ("Sessions", "width:14%"), ("Key events", "width:14%"), ("Conv. rate", "width:14%"), ("Revenue", "")],
                [tr(esc(str(g(r_, "segment"))), f'<span class="mono">{g(r_, "sessions", 0):,}</span>',
                    f'<span class="mono">{g(r_, "key_events") if g(r_, "key_events") is not None else "—"}</span>',
                    f'<span class="mono">{fmt_score(g(r_, "conversion_rate_pct")) + "%" if g(r_, "conversion_rate_pct") is not None else "—"}</span>',
                    f'<span class="mono">{g(r_, "revenue") if g(r_, "revenue") is not None else "—"}</span>') for r_ in rows_[:8]]))
    ra = g(fn, "revenue_attribution", {}) or {}
    if g(ra, "status") == "MEASURED":
        lp = g(ra, "by_landing_page", []) or []
        out.append(f'<h4>Revenue attribution (GA4)</h4><p class="small">Total revenue {g(ra, "total_revenue")} from '
                   f'{g(ra, "transactions")} transaction(s). {esc(g(ra, "note", ""))}</p>')
        out.append(table([("Landing page", ""), ("Revenue", "width:14%"), ("Share", "width:10%"), ("Sessions", "width:12%")],
                         [tr(f'<span class="mono">{esc(str(g(r_, "segment")))}</span>', f'<span class="mono">{g(r_, "revenue")}</span>',
                             f'<span class="mono">{g(r_, "share_pct")}%</span>', f'<span class="mono">{g(r_, "sessions", 0):,}</span>') for r_ in lp[:8]]))
    elif ra:
        out.append(f'<p class="small muted">Revenue attribution: {esc(g(ra, "note", ""))}</p>')
    tm = g(g(ci, "analytics_coverage", {}) or {}, "tag_manager") or {}
    if tm:
        crow = [tr(f'<span class="mono">{esc(g(c_, "container_id"))}</span>', esc(human(g(c_, "status", ""))),
                   esc(", ".join(g(c_, "ga4_measurement_ids", []) or []) or "—"),
                   f'<span class="small">{esc(", ".join((g(c_, "lead_events", []) or [])[:6]) or "none")}</span>',
                   f'<span class="small">{esc(", ".join(g(c_, "listeners", []) or []) or "none")}</span>') for c_ in (g(tm, "containers", []) or [])]
        out.append("<h4>Tag Manager (published containers)</h4>" + table(
            [("Container", "width:13%"), ("State", "width:11%"), ("GA4 IDs", "width:16%"), ("Lead events", ""), ("Triggers", "width:24%")], crow))
        for gap in g(tm, "gaps", []) or []:
            out.append(f'<p class="small"><b>Measurement gap:</b> {esc(gap)}</p>')
        out.append(f'<p class="small muted">{esc(g(tm, "note", ""))}</p>')
    auth = g(ci, "authorization", {}) or {}
    vids = g(ci, "videos", {}) or {}
    out.append(f'<p class="small">Submission mode: {esc(g(auth, "mode", ""))}'
               + (f' (authorisation {esc(g(auth, "authorization_id"))})' if g(auth, "authorization_id") else "")
               + (f'. Logged-in pages tested: {len(g(ci, "logged_in_pages_tested", []) or [])}' if g(ci, "logged_in_pages_tested") else "")
               + (f'. Session videos recorded for {len(vids)} page(s), available from the API.' if vids else "") + "</p>")
    ba = g(ci, "before_after")
    if ba:
        out.append(f'<p class="small"><b>Before/after:</b> conversion rate {g(ba, "previous_conversion_rate_pct")}% → '
                   f'{g(ba, "current_conversion_rate_pct")}% ({g(ba, "change_pts"):+} pts).</p>')
    return "".join(out)


_STAGE_LAB = {"works": ("pass", "Works"), "weak": ("risk", "Weak"), "broken": ("broken", "Broken"), "not_tested": ("unchecked", "Not tested")}


def cro_intel_blocks(ci: Dict[str, Any], full: bool) -> str:
    """Conversion-experience intelligence: journey, per-page conversion analysis, reliability, mobile, navigation."""
    out = []
    j = ci.get("journey") or {}
    if j.get("stages"):
        out.append("<h4>Enquiry journey: where it breaks</h4>")
        out.append(f'<p class="note">{esc(j.get("summary", ""))}</p>')
        rows = []
        for i, st in enumerate(j["stages"], 1):
            lab = _STAGE_LAB.get(st.get("state"), ("unchecked", st.get("state")))
            rows.append(tr(f"<b>{i}. {esc(st.get('label'))}</b><br><span class='small muted'>{esc(st.get('question'))}</span>",
                           status(*lab), esc(st.get("page") or "—"), esc(" ".join(st.get("evidence") or [])), triage=lab[0]))
        out.append(table([("Stage", "width:26%"), ("State", "width:11%"), ("Page", "width:13%"), ("Evidence", "")], rows))
    pages = ci.get("pages") or []
    if pages:
        out.append("<h4>Conversion analysis by key page</h4>")
        rows = []
        for p in pages:
            vp, au, cta, trust, op = p["value_proposition"], p["audience"], p["cta"], p["trust"], p["offer_positioning"]
            def cell(v, quote, why):
                return f"<b>{esc(human(v))}</b>" + (f"<br>“{esc(quote)}”" if quote else "") + (f"<br><span class='small muted'>{esc(why)}</span>" if why else "")
            cta_txt = cell(cta["verdict"], cta["primary_cta"], cta["reasoning"])
            if cta.get("recommended_text"):
                cta_txt += f"<br><span class='small'>Suggested: “{esc(cta['recommended_text'])}”, {esc(cta['why_for_this_buyer'])}</span>"
            proof = "; ".join(f"{x['type'].replace('_', ' ')}: “{x['quote'][:90]}”" for x in trust["proof"][:3])
            rows.append(tr(f'<span class="mono small">{esc(url_path(p["url"], ""))}</span><br><span class="small muted">{esc(p.get("page_role", ""))}</span>',
                           cell(vp["verdict"], vp["quote"], vp["reasoning"]),
                           cell(au["verdict"], au.get("who") or au["quote"], ""),
                           cta_txt,
                           f"<b>{esc(trust['verdict'])}</b>" + (f"<br><span class='small'>{esc(proof)}</span>" if proof else "<br><span class='small muted'>No proof quoted on this page.</span>"),
                           cell(op["verdict"], op["quote"], "")))
        out.append(table([("Page", "width:14%"), ("Value proposition", "width:20%"), ("Audience", "width:13%"),
                          ("Call to action", "width:21%"), ("Trust proof", "width:18%"), ("Offer", "")], rows))
        obj = [(url_path(p["url"], ""), o) for p in pages for o in p["objections"]]
        if obj:
            out.append("<h4>Objection handling</h4>")
            out.append(table([("Page", "width:15%"), ("Concern", "width:13%"), ("Addressed", "width:10%"), ("Evidence / note", "")],
                             [tr(f'<span class="mono small">{esc(u)}</span>', esc(o["concern"]), esc(o["addressed"]),
                                 (f"“{esc(o['quote'])}” " if o["quote"] else "") + esc(o["note"]),
                                 triage={"yes": "pass", "partly": "risk", "no": "broken"}.get(o["addressed"], "unchecked"))
                              for u, o in obj[: (30 if full else 14)]]))
    tru = ci.get("trust") or {}
    if tru.get("detectors_disagree"):
        out.append(f'<p class="small"><b>Trust detectors disagreed.</b> {esc("; ".join(tru["detectors_disagree"]))}. {esc(tru.get("note", ""))}</p>')
    ir = ci.get("interaction_reliability") or {}
    if ir:
        out.append("<h4>Interaction reliability</h4>")
        lab = _STAGE_LAB.get(ir.get("verdict"), ("unchecked", ir.get("verdict")))
        bits = [f"Pages exercised in a browser: {', '.join(ir.get('pages_exercised') or []) or 'none'}."]
        if ir.get("note"):
            bits.append(ir["note"] + ".")
        bits.append(f"Controls actually clicked: {ir.get('controls_clicked', 0)}; broken: {len(ir.get('controls_broken') or [])}; "
                    f"links to error pages: {len(ir.get('links_to_error_pages') or [])}.")
        if ir.get("console_errors"):
            bits.append("Console errors: " + "; ".join(f"{url_path(c['page'], '')}: {c['error'][:90]}" for c in ir["console_errors"][:3]) + ".")
        out.append(f'<p class="small">{status(*lab)} {esc(" ".join(bits))} <span class="muted">{esc(ir.get("scope_note", ""))}</span></p>')
    fm = ci.get("forms") or {}
    if fm.get("forms"):
        out.append(f'<p class="small"><b>Forms.</b> {len(fm["forms"])} form(s) found; {fm.get("tested", 0)} actually filled and submitted. {esc(fm.get("note", ""))}</p>')
    mob, nav = ci.get("mobile") or {}, ci.get("navigation") or {}
    if mob or nav:
        out.append("<h4>Mobile conversion &amp; navigation friction</h4>")
        rows = []
        if mob:
            lab = _STAGE_LAB.get(mob.get("verdict"), ("unchecked", mob.get("verdict")))
            rows.append(tr("<b>Mobile path</b>", status(*lab), esc(mob.get("note", "") + (" Defects: " + "; ".join(mob.get("mobile_defects") or []) if mob.get("mobile_defects") else "")), triage=lab[0]))
        if nav:
            lab = _STAGE_LAB.get(nav.get("verdict"), ("unchecked", nav.get("verdict")))
            rows.append(tr("<b>Navigation</b>", status(*lab), esc(" ".join(nav.get("issues") or []) or f"Contact route on {nav.get('contact_route_pages')} page(s)."), triage=lab[0]))
        out.append(table([("Area", "width:18%"), ("State", "width:12%"), ("Evidence", "")], rows))
    vis = ci.get("visual") or {}
    if vis:
        out.append(f'<p class="small muted"><b>Visual review.</b> {esc(vis.get("screenshot_note", ""))} Above-the-fold CTA, sticky CTA and navigation per viewport come from {esc(vis.get("source", "layout data"))}.</p>')
    integ = ci.get("integrity") or {}
    out.append(f'<p class="small muted">{esc(ci.get("disclaimer", ""))} Quotes that could not be found on the page were discarded '
               f'({integ.get("dropped_unverified_quotes", 0)}); unsupported conversion or revenue claims removed: {integ.get("removed_unsupported_claims", 0)}.</p>')
    return "".join(out)


def ch_cro(d: BookData, num: str, for_pdf: bool, full: bool) -> str:
    r = d.report
    cro = g(r, "cro_audit") or {}
    w = g(r, "wcag_audit") or {}
    hs = g(r, "honest_scores") or {}
    sp = g(cro, "social_proof") or {}
    out = [
        chapter_open("ch-cro", f"Chapter {num} · Pillar IV", "Conversion & experience (CRO)", chapter_thesis(d, "CRO", full)),
        capability_coverage_block("CRO", d.report),
    ]
    S = Subchapters(num, route_findings([f for f in d.findings if f.pillar == "CRO" or (full and "CRO" in f.pillars)], [
        ("5", r"wcag|accessib|contrast|keyboard|focus|alt text"),
        ("4", r"form|field"),
        ("6", r"cart|checkout|journey|click depth|business model"),
        ("2", r"cta|call to action|fold|hero|demo target|pricing, plans"),
        ("3", r"claim|proof|trust|value|testimonial|h1|headline"),
    ], "3"), for_pdf)
    out.append(S.h("1", "Conversion scorecard"))
    out.append(kpis([
        ("CRO health", fmt_score(d.pillar_scores.get("CRO")), "canonical score"),
        ("Five-second clarity", fmt_score(g(hs, "human_score")), "first-visit comprehension"),
        _wcag_kpi(g(r, "conversion_intelligence") or {}, w),
        ("Trust signals", str(g(sp, "total_testimonials", 0)), f"testimonials · {g(sp, 'client_logos_detected', 0)} logos · {len(g(sp, 'trust_badges_detected', []) or [])} badges"),
    ]))
    cint = g(r, "cro_intelligence") or {}
    if isinstance(cint, dict) and cint.get("status") == "analysed":
        out.append(cro_intel_blocks(cint, full))
    out.append(conversion_lab_block(g(r, "conversion_intelligence") or {}, for_pdf))

    vux = g(r, "visual_ux") or {}
    vps = g(vux, "viewports", {}) or {}
    if vps:
        rows = []
        for k, v in vps.items():
            atf = g(v, "above_the_fold") or {}
            defects = g(v, "detected_defects", []) or []
            rows.append(tr(f"<b>{esc(human(k))}</b>", f'<span class="mono">{g(v, "width")}×{g(v, "height")}</span>',
                           f'<span class="mono">{g(atf, "cta_count", 0)}</span>', "Yes" if g(atf, "sticky_cta") else "No",
                           esc(human(g(atf, "navigation_state"))), esc("; ".join(defects) or "None"), triage="broken" if defects else "pass"))
        out.append(S.h("2", "Above the fold & calls to action, by viewport"))
        out.append(table([("Device", "width:13%"), ("Viewport", "width:12%"), ("CTAs", "width:7%"), ("Sticky CTA", "width:10%"), ("Navigation", "width:18%"), ("Defects", "")], rows))

    shot, note = _homepage_shot(d)
    if shot:
        out.append(f'<figure class="figure"><img src="{shot}" alt="Homepage viewport"><figcaption>Figure. {esc(note)}.</figcaption></figure>')

    vp = g(cro, "value_prop") or {}
    cta = g(cro, "cta_analysis") or {}
    pp = g(cro, "pricing_psychology") or {}
    rows = []
    if g(vp, "hero_headline"):
        rows.append(tr("<b>Hero headline</b>", f"“{esc(clean(g(vp, 'hero_headline')))}”" + (f" / “{esc(clean(g(vp, 'hero_subhead')))}”" if g(vp, "hero_subhead") else ""),
                       esc(f"{g(vp, 'headline_word_count', '?')} words; customer-centric language ratio {fmt_score((g(vp, 'customer_centricity_ratio') or 0) * 100)}%.")))
    if g(cta, "total_ctas_detected") is not None:
        hero = clean(g(cta, "hero_cta_text"))
        hero_note = (f"Hero CTA detected: “{hero}”." if hero and "skip to" not in hero.lower()
                     else "No genuine hero CTA confirmed (the detector matched the “Skip to content” accessibility link).")
        rows.append(tr("<b>Calls to action</b>", esc(f"{g(cta, 'total_ctas_detected')} detected; {g(cta, 'high_intent_count', 0)} high-intent, {g(cta, 'exploratory_count', 0)} exploratory."), esc(hero_note)))
    rows.append(tr("<b>Pricing transparency</b>", esc("Pricing page found" if g(pp, "pricing_page_detected") else "No pricing page detected"),
                   esc(("Guarantee signals: " + ", ".join(g(pp, "guarantee_signals", []) or [])) if g(pp, "guarantee_signals") else "No money-back or guarantee signal detected.")))
    rows.append(tr("<b>Trust &amp; policy</b>", esc(f"{g(sp, 'total_testimonials', 0)} testimonials; {g(sp, 'client_logos_detected', 0)} logos; {len(g(sp, 'trust_badges_detected', []) or [])} trust badges."),
                   esc(("Privacy policy present" if g(sp, "has_privacy_policy") else "No privacy policy") + ("; terms present" if g(sp, "has_terms_of_service") else "; no terms"))))
    out.append(S.h("3", "Value proposition, trust & pricing transparency"))
    out.append(table([("Element", "width:20%"), ("Observed", "width:42%"), ("Assessment", "")], rows))

    fa = g(r, "form_audit") or {}
    forms = g(fa, "forms", []) or []
    if forms:
        out.append(S.h("4", "Forms & lead capture"))
        uniq: "OrderedDict[str, Any]" = OrderedDict()
        for fm in forms:
            uniq.setdefault(str(g(fm, "form_id") or g(fm, "form_action") or "unnamed"), fm)
        rows = []
        for fid_, fm in list(uniq.items())[:10]:
            kind = "filter" if re.search(r"filter|search|sort|facet", fid_, re.I) else ("cart" if "cart" in fid_.lower() else "form")
            n_in = int(g(fm, "input_count", 0) or 0)
            st_ = "pass" if kind != "form" or n_in <= 6 else "risk"
            rows.append(tr(f'<span class="mono small">{esc(fid_)}</span>', esc(kind), f'<span class="mono">{n_in}</span>',
                           esc(g(fm, "submit_button_text") or "—"), esc("Yes" if g(fm, "privacy_notice_present") else "No"),
                           esc(f"{g(fm, 'missing_labels_count', 0)} unlabelled"), triage=st_))
        out.append(table([("Form", "width:30%"), ("Type", "width:9%"), ("Inputs", "width:8%"), ("Submit label", "width:17%"), ("Privacy note", "width:12%"), ("Labels", "")], rows))
        out.append(f'<p class="small muted">{g(fa, "total_forms_detected", len(forms))} forms detected across the sample (repeated site-wide forms shown once). Filter and cart controls are listed for completeness and are not treated as lead-capture friction.</p>')
    ps = g(w, "principle_scores", {}) or {}
    viol = g(w, "violations", []) or []
    if ps or viol:
        out.append(S.h("5", "Accessibility (WCAG 2.2 AA) & mobile"))
    if ps or viol:
        out.append('<div class="two"><div>')
        if ps:
            out.append("<h4>By principle</h4>" + table([("Principle", "width:45%"), ("Score", "")],
                       [tr(f"<b>{esc(k)}</b>", score_cell(v), triage=band_for(v)) for k, v in ps.items()]))
        out.append("</div><div>")
        if viol:
            grp: "OrderedDict[str, List[Any]]" = OrderedDict()
            for v in viol:
                grp.setdefault(clean(g(v, "wcag_criterion")), []).append(v)
            rows = [tr(f'<span class="small">{esc(k)}</span>', f'<span class="mono">{len(vs)}</span>',
                       f'<span class="mono">{len({url_path(g(x, "url")) for x in vs})}</span>', triage="broken")
                    for k, vs in sorted(grp.items(), key=lambda kv: -len(kv[1]))[:8]]
            out.append("<h4>Most frequent violations</h4>" + table([("WCAG criterion", ""), ("Issues", "width:15%"), ("URLs", "width:13%")], rows))
        out.append("</div></div>")

    cd = g(r, "click_depth") or {}
    pp2 = g(cro, "pricing_psychology") or {}
    ec = g(r, "ecommerce_seo") or {}
    rows = []
    if g(cd, "total_pages_analyzed"):
        deep = g(cd, "depth_4_plus_count", 0)
        rows.append(tr("<b>Click depth</b>", f'<span class="mono">{g(cd, "total_pages_analyzed") - deep}/{g(cd, "total_pages_analyzed")} within 3 clicks</span>',
                       esc("Deep pages: " + ", ".join(url_path(u) for u in (g(g(cd, "pages_by_depth"), "depth_4_plus", []) or [])[:3]) if deep else "All sampled pages are reachable within 3 clicks."),
                       triage="risk" if deep else "pass"))
    if g(ec, "is_ecommerce_detected"):
        bad = g(ec, "products_with_issues", []) or []
        rows.append(tr("<b>Product pages</b>", f'<span class="mono">{g(ec, "products_analyzed", 0)} checked</span>',
                       esc("; ".join(f"{clean(g(x, 'product_name'))}: missing {', '.join(g(x, 'missing_fields', []) or [])}" for x in bad[:2]) or "Product data complete."),
                       triage="broken" if bad else "pass"))
    if pp2:
        rows.append(tr("<b>Price before checkout</b>", esc("Pricing page" if g(pp2, "pricing_page_detected") else "No pricing page"),
                       esc("Guarantee or risk-reversal signals: " + (", ".join(g(pp2, "guarantee_signals", []) or []) or "none detected") + "."), triage="risk"))
    if rows:
        out.append(S.h("6", "Journey, product pages & checkout path"))
        out.append(table([("Step", "width:20%"), ("Observed", "width:26%"), ("Detail", "")], rows))
    out.append(S.h("7", "Visitor behaviour & heatmaps"))
    out.append(behavior_section(d))
    hyps = [h for h in (g(r, "hypotheses_matrix", []) or []) if str(g(h, "domain", "")).upper() in ("CONVERSION", "UX", "CRO", "TRUST")]
    exps = (cint.get("experiments") or []) if isinstance(cint, dict) else []
    if exps:
        out.append(S.h("8", "Experiment backlog (hypotheses, not findings)"))
        out.append('<p class="small muted">Each experiment comes from an issue quoted on the page. No result is predicted; '
                   'each needs the stated traffic or analytics before it can run.</p>')
        out.append(table([("Hypothesis &amp; observed issue", ""), ("Change", "width:24%"), ("Metric / guardrail", "width:20%"), ("Needs", "width:16%")],
                         [tr(f"{esc(e['hypothesis'])}<br><span class='small muted'>{esc(e['page'])}: “{esc(e['evidence_quote'][:140])}”</span>",
                             esc(e["change"]), esc(e["primary_metric"]) + "<br><span class='small muted'>" + esc(e["guardrail"]) + "</span>",
                             esc(e["needs"]), triage="unchecked") for e in exps[:10]]))
    elif hyps:
        out.append(S.h("8", "Experiment backlog (hypotheses, not findings)"))
        out.append('<p class="small muted">These are untested hypotheses. None is supported by evidence yet; each lists the data needed to test it.</p>')
        out.append(table([("Hypothesis", ""), ("Needs", "width:30%"), ("Test", "width:30%")],
                         [tr(esc(clean(g(h, "statement"))), esc(", ".join(g(h, "required_telemetry", []) or [])), esc(clean(g(h, "recommended_action"))), triage="unchecked") for h in hyps[:6]]))
    csc = g(r, "character_safe_copy") or {}
    csc_rows = []
    for lbl, fld in (("Title", "title"), ("Meta description", "meta_description"), ("Hero headline", "hero_headline"), ("Hero subhead", "hero_subhead"), ("Primary CTA", "primary_cta")):
        val = clean(g(csc, fld))
        if val:
            csc_rows.append(tr(f"<b>{esc(lbl)}</b>", esc(val)))
    if csc_rows:
        out.append("<h4>Observed &amp; character-safe copy</h4>" + table([("Element", "width:24%"), ("Copy", "")], csc_rows))
    out.append(passing_strip("CRO CHECKS", [c.name for c in d.pillar_checks("CRO") if c.status == "pass"]))
    cro_ex = (d.enterprise_extras or {}).get("cro") or {}
    if cro_ex:
        pm = ", ".join(cro_ex.get("payment_methods") or []) or "None detected"
        out.append(S.h("9", "E-commerce cart/checkout funnel & PDP persuasion"))
        out.append(table([("Enterprise CRO signal", "width:30%"), ("Observed", "width:22%"), ("Detail", "")], [
            tr("<b>Cart &amp; checkout friction</b>", f"Guest: {'yes' if cro_ex.get('guest_checkout') else 'no'} · Coupon: {esc(cro_ex.get('coupon_friction', 'NONE'))}",
               f"Payments: {esc(pm)} · COD/BNPL: {'yes' if cro_ex.get('cod_or_bnpl') else 'no'} · Free-shipping bar: {'yes' if cro_ex.get('free_shipping_bar') else 'no'}"),
            tr("<b>PDP persuasion &amp; risk-reversal</b>", f"Reviews: {'yes' if cro_ex.get('review_stars') else 'no'} · Returns: {'yes' if cro_ex.get('returns_policy') else 'no'}",
               f"Subscription toggle: {'yes' if cro_ex.get('subscription_toggle') else 'no'} · Delivery ETA: {'yes' if cro_ex.get('delivery_eta') else 'no'}"),
        ]))
    gs = growth_section(d, "")
    if gs:
        out.append(S.h("10", "Growth opportunities (not defects)"))
        out.append(gs.replace("<h3> Growth opportunities (not defects)</h3>", "", 1))
    if workspace_sections.snap(d) is not None:
        S.used.add("10")  # keep the attribution section after the chapter's own numbers
        for title, fn in workspace_sections.CRO_SECTIONS:
            out.append(S.h(S.next_key(), title))
            out.append(workspace_sections._safe(fn, d))
    out.append(S.end())
    out.append(register_digest(d, "CRO", f"{S.n}.{S.next_key()}", own_only=not full))
    out.append(check_ledger(d.pillar_checks("CRO"), "CRO"))
    out.append("</section>")
    return "".join(out)


def _reach_rows(scroll: List[Dict[str, Any]], doc_h: Optional[int]) -> List[str]:
    """Share of visitors who scrolled at least N px, from PostHog cumulative scroll buckets."""
    if not scroll:
        return []
    top = max(b["visitors"] for b in scroll) or 0
    if not top:
        return []
    rows = []
    marks = [900, 1800, 2700, 3600, 5400]
    for m in marks:
        if doc_h and m > doc_h:
            break
        reached = [b["visitors"] for b in scroll if b["depth_px"] >= m]
        if not reached:
            break
        pct = 100.0 * max(reached) / top
        label = f"Past screen {m // 900} ({m:,} px)"
        rows.append(tr(esc(label), f"<b>{pct:.0f}%</b>", f"of {top:,} visitors"))
    return rows


def behavior_section(d: BookData) -> str:
    """Real visitor behaviour from the client's PostHog / Clarity. Never estimated."""
    b = g(d.report, "behavior_analytics") or {}
    prov = g(b, "providers") or {}
    ph = g(prov, "posthog") or {"state": "NOT_CONNECTED"}
    cl = g(prov, "clarity") or {"state": "NOT_CONNECTED"}
    ph_state, cl_state = str(g(ph, "state", "NOT_CONNECTED")), str(g(cl, "state", "NOT_CONNECTED"))
    out: List[str] = []

    if ph_state == "NOT_CONNECTED" and cl_state == "NOT_CONNECTED":
        out.append('<p class="note"><b>Not connected.</b> Heatmaps and scroll depth need data from real visitors, which a crawler cannot see. '
                   "Connect the site's own behaviour tool and re-run this section from the CRO workspace.</p>")
        out.append(table([("Tool", "width:18%"), ("What it adds", "width:38%"), ("How to connect", "")], [
            tr("<b>PostHog</b>", esc("Click and rage-click heatmaps drawn on this audit's page captures, plus scroll reach."),
               esc("posthog-js must run on the site. Create a personal API key with read access; paste it with the project ID in Integrations.")),
            tr("<b>Microsoft Clarity</b>", esc("Per-page scroll depth, dead, rage and error clicks, quick-backs (last 3 days)."),
               esc("Clarity code must run on the site. A project admin generates a Data Export token (Settings → Data Export); paste it in Integrations.")),
        ]))
        out.append('<p class="small muted">Data exists only from the day the tracking code was installed; nothing is backfilled.</p>')
        return "".join(out)

    # PostHog: heatmaps on our own captures
    pages = g(ph, "pages") or {}
    if ph_state == "MEASURED" and pages:
        from app.connectors.behavior.heatmap import find_capture_for_url, render_click_heatmap

        out.append(f'<p>Real visitor clicks from PostHog, {esc(g(ph, "window", "recent period"))}. Heatmaps are drawn on this audit\'s desktop capture '
                   "of each page using clicks from desktop screens (1024 px and wider); element positions can shift slightly between screen widths.</p>")
        for key, page in list(pages.items())[:6]:
            url = g(page, "url", "")
            desk = (g(page, "devices") or {}).get("desktop") or {}
            mob = (g(page, "devices") or {}).get("mobile") or {}
            out.append(f"<h4>Page: {esc(url_path(url))}</h4>")
            facts = []
            if desk.get("total_clicks"):
                facts.append(f"{desk['total_clicks']:,} desktop clicks")
            if mob.get("total_clicks"):
                facts.append(f"{mob['total_clicks']:,} mobile clicks")
            rage = sum(p.get("n", 0) for p in (desk.get("rage_clicks") or []) + (mob.get("rage_clicks") or []))
            if rage:
                facts.append(f"{rage:,} rage clicks")
            if facts:
                out.append(f'<p class="small">{esc(" · ".join(facts))}.</p>')
            cap = find_capture_for_url(d.run_id, url) if desk.get("clicks") else None
            if cap:
                img = render_click_heatmap(cap["full_page_path"], desk["clicks"], capture_width=int(cap.get("viewport_width") or 1440),
                                           max_height_px=2200, out_format="JPEG")
                if img:
                    import base64
                    uri = "data:image/jpeg;base64," + base64.b64encode(img).decode()
                    out.append(f'<figure class="figure heat"><img src="{uri}" alt="Click heatmap"><figcaption>Desktop click heatmap for {esc(url_path(url))}. '
                               "Red marks the most-clicked areas; untouched areas stay grey.</figcaption></figure>")
            elif desk.get("clicks"):
                out.append('<p class="small muted">No desktop capture of this page exists in this audit, so the heatmap cannot be drawn here.</p>')
            reach = _reach_rows(desk.get("scroll") or mob.get("scroll") or [], int(cap["document_height"]) if cap and cap.get("document_height") else None)
            if reach:
                out.append(table([("How far visitors scrolled", "width:44%"), ("Reached", "width:16%"), ("", "")], reach))
    elif ph_state != "NOT_CONNECTED":
        msg = g(ph, "error") or "PostHog is connected but has no click data for the audited pages in the last 30 days."
        out.append(f'<p class="note"><b>PostHog:</b> {esc(msg)}</p>')

    # Clarity: per-page metrics
    aud = g(cl, "audited_pages") or {}
    if cl_state == "MEASURED" and aud:
        rows = []
        for url, devices in aud.items():
            for dev, m in (devices or {}).items():
                def pct(k: str) -> str:
                    v = m.get(k)
                    return f"{v:.1f}%" if isinstance(v, (int, float)) else "—"
                sessions = m.get("sessions")
                rows.append(tr(f"{esc(url_path(url))}", esc({"pc": "Desktop", "mobile": "Mobile", "tablet": "Tablet", "all": "All"}.get(dev, dev.title())), f"{int(sessions):,}" if isinstance(sessions, (int, float)) else "—",
                               pct("avg_scroll_depth_pct"), pct("dead_click_sessions_pct"), pct("rage_click_sessions_pct"),
                               pct("quickback_sessions_pct"), pct("script_error_sessions_pct")))
        out.append(f'<p>Microsoft Clarity, last {esc(g(cl, "window_days", 3))} days. Percentages are the share of sessions in which the behaviour occurred.</p>')
        out.append(table([("Page", "width:22%"), ("Device", "width:9%"), ("Sessions", "width:9%"), ("Avg scroll", "width:10%"),
                          ("Dead clicks", "width:11%"), ("Rage clicks", "width:11%"), ("Quick-backs", "width:11%"), ("Script errors", "")], rows))
    elif cl_state != "NOT_CONNECTED":
        msg = g(cl, "error") or g(cl, "note") or "Clarity is connected but returned no data for the audited pages."
        out.append(f'<p class="note"><b>Microsoft Clarity:</b> {esc(msg)}</p>')
    if ph_state == "NOT_CONNECTED":
        out.append('<p class="small muted">PostHog is not connected, so no click heatmaps are shown. Clarity does not export click positions; its visual heatmaps stay in the Clarity dashboard.</p>')
    return "".join(out)


def ch_entity(d: BookData, num: str) -> str:
    r = d.report
    ent = g(r, "resolved_entity") or {}
    out = [chapter_open("ch-entity", f"Chapter {num} · Positioning", "Entity, positioning & competitive context",
                        "How the brand is resolved as an entity, what the audit observed about its positioning, and what was or was not benchmarked against competitors.")]
    rows = [
        tr("<b>Canonical name</b>", esc(g(ent, "name") or d.brand)),
        tr("<b>Category · model</b>", esc(f"{g(ent, 'category') or d.industry} · {d.business_model}")),
        tr("<b>Description (meta)</b>", f'<span class="small">{esc(clean(g(ent, "description"), 240))}</span>'),
        tr("<b>sameAs profiles</b>", f'<span class="mono small">{esc(", ".join(u.replace("https://", "") for u in (g(ent, "same_as", []) or [])) or "None declared")}</span>'),
        tr("<b>Resolution confidence</b>", esc(f"{fmt_score((g(ent, 'confidence') or 0) * 100)}% · {human(g(ent, 'extraction_source'))}")),
    ]
    out.append("<h3>Resolved brand entity</h3>" + table([("Field", "width:24%"), ("Record", "")], rows))
    if d.observations:
        out.append("<h3>Positioning observations</h3><p class='small muted'>Context notes recorded during analysis. These are observations, not defects.</p>")
        out.append(bullets(d.observations))
    out.append(business_context_section(d))
    comp = g(r, "competitive_report") or {}
    par = g(r, "competitor_seo_parity") or {}
    peers = [c for c in (g(par, "competitors", []) or []) if not g(c, "is_target")]
    out.append("<h3>Competitive benchmark</h3>")
    if peers or g(comp, "competitors"):
        rows = [tr(f'<span class="mono">{esc(g(c, "domain"))}</span>', score_cell(g(c, "overall_seo_score")), f'<span class="mono">{fmt_score(g(c, "avg_ttfb_ms"))} ms</span>',
                   f'<span class="mono">{fmt_score(g(c, "title_optimal_pct"))}%</span>') for c in (g(par, "competitors", []) or [])]
        out.append(table([("Domain", "width:34%"), ("SEO parity", "width:24%"), ("Avg TTFB", "width:18%"), ("Optimal titles", "")], rows))
    else:
        out.append(f'<p class="note"><b>No competitors were benchmarked in this run.</b> {esc(clean(g(par, "strategic_takeaway")) or "Add competitor domains to the audit request to enable peer comparison.")}</p>')
    ea = g(r, "external_authority") or {}
    cov = g(ea, "coverage", []) or []
    if cov:
        ea_rows = [tr(f"<b>{esc(g(c, 'display_name') or human(g(c, 'provider')))}</b>",
                      status("pass" if str(g(c, "connection_status", "")).upper() == "CONNECTED" else "unchecked", human(g(c, "connection_status"))),
                      esc(human(g(c, "data_status")))) for c in cov]
        out.append("<h3>External authority &amp; corroboration coverage</h3>"
                   + table([("Provider", "width:34%"), ("Connection", "width:24%"), ("Data state", "")], ea_rows))
    out.append(workspace_sections.entity_section(d))
    out.append("</section>")
    return "".join(out)


def ch_pages(d: BookData, num: str, pillar: Optional[str]) -> str:
    out = [chapter_open("ch-pages", f"Chapter {num} · URL diagnostics", "Page-by-page review",
                        f"Diagnostic dossier for each of the {len(d.pages)} inspected URLs: response, indexability, metadata, headings, structured data and the findings that touch each page.")]
    valid = {f.display_id for f in d.pillar_findings(pillar)}
    n_ = num.lstrip("0") or "0"
    groups: "OrderedDict[str, List[Any]]" = OrderedDict()
    for p in d.pages:
        groups.setdefault(p.page_type, []).append(p)
    rows = []
    for t, ps in groups.items():
        ttfbs = [float(p.ttfb.split()[0]) for p in ps if p.ttfb != "—"]
        words = [int(p.words.replace(",", "")) for p in ps if p.words != "—"]
        fids = sorted({x for p in ps for x in p.findings if x in valid})
        rows.append(tr(f"<b>{esc(t)}</b>", f'<span class="mono">{len(ps)}</span>',
                       f'<span class="mono">{(sum(ttfbs) / len(ttfbs)):.0f} ms</span>' if ttfbs else "—",
                       f'<span class="mono">{(sum(words) // len(words)):,}</span>' if words else "—",
                       f'<span class="mono small">{esc(", ".join(fids) or "—")}</span>'))
    out.append(f"<h3>{n_}.1 Template diagnostics summary</h3>")
    out.append(table([("Template", "width:18%"), ("URLs", "width:8%"), ("Avg TTFB", "width:12%"), ("Avg words", "width:12%"), ("Findings on this template", "")], rows))
    out.append(f"<h3>{n_}.2 Per-URL diagnostic dossiers</h3>")
    if len(d.pages) <= 15:
        for p in d.pages:
            fids = [x for x in p.findings if x in valid]
            out.append(f"""<div class="dossier"><div class="d-head"><span class="d-path">{esc(p.path)}</span><span class="mono muted">{esc(p.page_type)} · {len(fids)} finding(s)</span></div>
<dl><dt>HTTP · TTFB</dt><dd class="mono">{esc(p.http)} · {esc(p.ttfb)}</dd><dt>Indexable</dt><dd>{esc(p.indexable)} · canonical {esc(p.canonical.lower())}</dd>
<dt>Words</dt><dd class="mono">{esc(p.words)}</dd><dt>Depth · inlinks</dt><dd class="mono">{esc(p.depth)} · {esc(p.inlinks)}</dd>
<dt>Title</dt><dd class="wide">{esc(p.title or '—')} <span class="mono muted">({esc(p.title_len)} chars{', truncates in SERP' if p.title_truncated else ''})</span></dd>
<dt>Meta</dt><dd class="wide">{esc(p.meta or '—')} <span class="mono muted">({esc(p.meta_len)} chars)</span></dd>
<dt>H1</dt><dd class="wide">{esc(p.h1 or '—')} <span class="mono muted">(×{esc(p.h1_count)})</span></dd>
<dt>Schema</dt><dd class="wide">{esc(p.schema)}</dd>
<dt>Findings</dt><dd class="wide mono">{', '.join(f'<a href="#f-{x.lower()}">{esc(x)}</a>' for x in fids) or '—'}</dd></dl></div>""")
    else:
        rows = [tr(f'<span class="mono">{esc(p.path)}</span>', esc(p.page_type), f'<span class="mono">{esc(p.http)} · {esc(p.ttfb)}</span>',
                   f'<span class="mono">{esc(p.words)}</span>', esc(p.title), f'<span class="mono">{esc(", ".join(x for x in p.findings if x in valid) or "—")}</span>') for p in d.pages]
        out.append(table([("URL", "width:22%"), ("Type", "width:10%"), ("HTTP · TTFB", "width:13%"), ("Words", "width:8%"), ("Title", ""), ("Findings", "width:14%")], rows))
    out.append("</section>")
    return "".join(out)


_LANES = (("immediate_critical_fixes", "Fix now"), ("high_value_fixes", "High value"),
          ("technical_improvements", "Technical"), ("content_improvements", "Content"),
          ("long_term_growth_opportunities", "Long-term growth"))


def _fix_first(d: BookData, pillar: Optional[str], limit: int = 10) -> str:
    """Root-cause actions ranked by the priority engine (severity, scope, effort, confidence, search demand)."""
    plan = getattr(d, "priority_plan", None) or {}
    actions = []
    for key, label in _LANES:
        for a in plan.get(key) or []:
            pillars = [str(p).lower() for p in a.get("affected_pillars") or []]
            if pillar and pillars and pillar.lower() not in pillars:
                continue
            actions.append((label, a))
    if not actions:
        return ""
    actions.sort(key=lambda x: -(x[1].get("priority_score") or 0))
    rows = []
    for i, (label, a) in enumerate(actions[:limit], 1):
        demand = (a.get("factor_breakdown") or {}).get("search_demand")
        rows.append(tr(
            f'<span class="mono">#{i}</span>',
            f"<b>{esc(a.get('recommended_action') or a.get('title'))}</b><br>"
            f"<span class='small muted'>{esc(a.get('why_first') or '')}</span>",
            esc(label),
            f'<span class="mono">{esc(a.get("affected_urls_count") or 0)} URL(s)'
            f'{(" · " + esc(a.get("affected_templates_count")) + " tpl") if a.get("affected_templates_count") else ""}</span>',
            f'<span class="mono">{round(float(a.get("priority_score") or 0), 1)}'
            f'{("<br>demand " + str(round(float(demand), 2))) if demand is not None else ""}</span>',
        ))
    basis = plan.get("ranking_basis") or ""
    return ("<h3>Fix first: highest-value root causes</h3>"
            f'<p class="small">One fix per root cause, so each row may close several findings.'
            f'{(" Ranked by " + esc(basis) + ".") if basis else ""}</p>'
            + table([("#", "width:5%"), ("Action · why first", ""), ("Lane", "width:13%"), ("Scope", "width:14%"),
                     ("Score", "width:10%")], rows))


def ch_roadmap(d: BookData, num: str, pillar: Optional[str]) -> str:
    fs = d.pillar_findings(pillar)
    valid = {f.display_id for f in fs}
    out = [chapter_open("ch-roadmap", f"Chapter {num} · Execution", "Priorities, roadmap & verification",
                        "One plan, grouped by delivery window. Within each window, items follow the ranked top actions, then priority. Every row links back to its finding.")]
    out.append(_fix_first(d, pillar))
    # One merged plan: every finding once, with its window, owner and estimate.
    rank = {a["finding"]: a for a in d.top_actions if a["finding"]}
    road: Dict[str, Dict[str, Any]] = {}
    for label, items in d.roadmap.items():
        for i in items:
            if i["finding"]:
                road.setdefault(i["finding"], {**i, "window": label})
    order = {"Days 1–7": 0, "Days 8–30": 1, "Days 31–90": 2}
    plan = sorted(fs, key=lambda f: (order.get(f.window or road.get(f.display_id, {}).get("window", ""), 3),
                                     rank.get(f.display_id, {}).get("rank") or 99, f.priority))
    groups: "OrderedDict[str, List[str]]" = OrderedDict()
    for f in plan:
        win = f.window or road.get(f.display_id, {}).get("window") or "Backlog (unscheduled)"
        rk = rank.get(f.display_id, {}).get("rank")
        est = f.hours or road.get(f.display_id, {}).get("hours") or ""
        groups.setdefault(win, []).append(tr(
            f'<span class="mono">{("#" + str(rk)) if rk else ""}</span>',
            f'<a class="mono" href="#f-{f.display_id.lower()}">{esc(f.display_id)}</a>',
            f"<b>{esc(f.action or f.title)}</b><br><span class='small muted'>{esc(f.title)}</span>",
            esc(f.owner), f'<span class="mono">{esc(f.priority)}{(" · " + esc(f.effort)) if f.effort else ""}{("<br>" + esc(est)) if est else ""}</span>',
            triage=f.triage))
    for win, rows in groups.items():
        out.append(f"<h3>{esc(win)}</h3>")
        out.append(table([("Rank", "width:6%"), ("ID", "width:8%"), ("Action · finding", ""), ("Owner", "width:20%"), ("Pri · effort", "width:12%")], rows))
    extra = [i for label, items in d.roadmap.items() for i in items if not i["finding"] and not pillar]
    if extra:
        rows = [tr(f"<b>{esc(i['title'])}</b>", esc(i["owner"] or "—"), f'<span class="mono">{esc(i["hours"] or "—")}</span>') for i in extra]
        out.append("<h3>Strategic items not tied to a single finding</h3>" + table([("Item", ""), ("Owner", "width:22%"), ("Estimate", "width:12%")], rows))

    reg = g(d.report, "regression_report") or {}
    timeline = g(reg, "historical_timeline", []) or []
    out.append("<h3>Verification history</h3>")
    if len(timeline) > 1:
        rows = [tr(f'<span class="mono">{esc(g(t, "run_label"))}</span>', f'<span class="mono">{esc(g(t, "date"))}</span>',
                   f'<span class="mono">{fmt_score(g(t, "score"))}</span>', f'<span class="mono">{esc(g(t, "findings_count"))}</span>') for t in timeline]
        out.append(table([("Run", ""), ("Date", ""), ("Score", ""), ("Findings", "")], rows))
    else:
        out.append('<p class="small">This run is the baseline. Re-audit after fixes ship to verify each finding against its acceptance criteria and to record score movement.</p>')
    out.append("</section>")
    return "".join(out)


# --------------------------------------------------------------------------- #
# Appendices
# --------------------------------------------------------------------------- #


def appendices(d: BookData, pillar: Optional[str], page_map: Dict[str, int]) -> str:
    fs = d.pillar_findings(pillar)
    out = [chapter_open("app-a", "Appendix A", "Findings register", "")]
    rows = [tr(f'<a class="mono" href="#f-{f.display_id.lower()}">{esc(f.display_id)}</a>', status(f.triage), f'<span class="mono">{esc(f.pillar)}</span>',
               f'{esc(f.title)}<br><span class="mono muted" style="font-size:8pt">{esc(f.source_id)}</span>', esc(f.owner), f'<span class="mono">{esc(f.priority)}</span>',
               f'<span class="mono">{page_map.get("f-" + f.display_id.lower(), "")}</span>', triage=f.triage) for f in fs]
    out.append(table([("ID", "width:8%"), ("Triage", "width:11%"), ("Pillar", "width:7%"), ("Finding", ""), ("Owner", "width:18%"), ("Pri", "width:5%"), ("Pg", "width:5%")], rows)
               or '<p class="muted">No findings.</p>')
    # Appendix B — URL inventory
    inv = g(d.report, "canonical_crawl_inventory") or {}
    out.append(f'<div class="chapter">{anchor("app-b")}<div class="kicker">Appendix B</div><h2>URL &amp; coverage inventory</h2><div class="bar"></div>')
    rows = [tr(f'<span class="mono">{esc(p.path)}</span>', status("pass", "Inspected"), f'<span class="mono">{esc(p.http)} · {"Index" if p.indexable == "Yes" else "No-index"}</span>',
               esc(p.page_type)) for p in d.pages]
    out.append(table([("URL", "width:44%"), ("State", "width:16%"), ("HTTP · index", "width:16%"), ("Type", "")], rows))
    facts = []
    for key, label in (("discovered_total", "Discovered"), ("eligible_total", "Eligible"), ("fetched_total", "Fetched"), ("analyzed_total", "Analyzed"),
                       ("excluded_total", "Excluded"), ("failed_total", "Failed"), ("untested_total", "Discovered, not tested")):
        if g(inv, key) is not None:
            facts.append(tr(esc(label), f'<span class="mono">{g(inv, key):,}</span>'))
    if facts:
        out.append("<h3>Crawl funnel</h3>" + table([("Stage", "width:50%"), ("URLs", "")], facts))
    out.append("</div>")

    # Appendix C — evidence ledger
    valid = {f.display_id for f in fs}
    ev = [e for e in d.evidence_ledger if set(e["findings"]) & valid]
    out.append(f'<div class="chapter">{anchor("app-c")}<div class="kicker">Appendix C</div><h2>Evidence ledger</h2><div class="bar"></div>'
               f'<p class="small muted">Every evidence record cited by a finding, de-duplicated. Identical observations across URLs are merged and counted (×N).</p>')
    rows = []
    for e in ev:
        n = len(e["paths"])
        where = ", ".join(p if p != "site" else "site-wide" for p in e["paths"][:2]) + (f" ×{n}" if n > 1 else "")
        rows.append(tr(f'<span class="mono small">{esc(", ".join(e["ids"][:2]) or "—")}</span>',
                       f'<span class="mono small">{esc(where)}</span>',
                       f'<span class="mono small">{esc(", ".join(e["findings"]))}</span>',
                       f'<span class="small">{esc(clean(e["text"], 125))}</span>'))
    out.append(table([("Evidence ID", "width:13%"), ("URL", "width:20%"), ("Findings", "width:12%"), ("Observed", "")], rows)
               or '<p class="muted">No evidence records.</p>')
    out.append("</div>")

    # Appendix D — not checked
    out.append(f'<div class="chapter">{anchor("app-d")}<div class="kicker">Appendix D</div><h2>Not checked &amp; how to unlock it</h2><div class="bar"></div>'
               f'<p class="small muted">Areas this run could not measure. They are excluded from scores, never counted as zero.</p>')
    caps = [c for c in d.pillar_caps(pillar) if c.status not in ("MEASURED", "PARTIAL")]
    rows = [tr(f'<span class="mono">{esc(c.pillar)}</span>', f"<b>{esc(c.label)}</b>", status("unchecked", human(c.status)),
               f'<span class="small">{esc(c.unlock or c.note or "—")}</span>', triage="unchecked") for c in caps]
    out.append(table([("Pillar", "width:8%"), ("Capability", "width:28%"), ("State", "width:17%"), ("To unlock", "")], rows))
    unchecked = [c for c in d.pillar_checks(pillar) if c.status == "unchecked"]
    if unchecked:
        grp: Dict[str, List[str]] = {}
        for c in unchecked:
            grp.setdefault(c.pillar, []).append(c.name)
        rows = [tr(f'<span class="mono">{esc(k)}</span>', f'<span class="small">{esc(" · ".join(v))}</span>', triage="unchecked") for k, v in grp.items()]
        out.append(f"<h3>Individual checks not measured ({len(unchecked)})</h3>" + table([("Pillar", "width:8%"), ("Checks", "")], rows))
    out.append(not_tested_extras(d, pillar))
    out.append("</div>")

    # Appendix E — provenance & glossary
    out.append(f'<div class="chapter">{anchor("app-e")}<div class="kicker">Appendix E</div><h2>Provenance, method &amp; glossary</h2><div class="bar"></div>')
    rows = [
        tr("<b>Run · reference</b>", f'<span class="mono">{esc(d.run_id)} · {esc(d.report_ref)}</span>'),
        tr("<b>Evidence snapshot</b>", f'<span class="mono small">{esc(d.snapshot_id)}</span>'),
        tr("<b>Scorecard digest (SHA-256)</b>", f'<span class="mono small">{esc(d.scorecard_sha or "—")}</span>'),
        tr("<b>Scoring methodology</b>", f'<span class="mono">{esc(d.methodology)}</span>'),
        tr("<b>Executed</b>", f'<span class="mono">{esc(d.execution_ts)}</span>'),
        tr("<b>Certification</b>", esc(human(g(d.report, "certification_status", "NOT_ASSESSED")))),
        tr("<b>Narrative</b>", esc("AI-written narrative, validated against findings." if d.narrative_is_ai
                                   else "Summaries composed directly from recorded findings and measurements (no AI narrative used).")),
    ]
    out.append(table([("Field", "width:30%"), ("Record", "")], rows))
    qgr = g(d.report, "quality_gate_results") or {}
    gates = g(qgr, "gates", {}) or {}
    if gates:
        grows = []
        for gname, gv in gates.items():
            gst = str(g(gv, "status", "")).upper()
            kind = "pass" if gst == "PASS" else ("risk" if gst == "WARNING" else "broken")
            grows.append(tr(f"<b>{esc(human(gname))}</b>", status(kind, human(gst)), f'<span class="small">{esc(clean(g(gv, "details"), 220))}</span>', triage=kind))
        out.append("<h3>Audit assurance &amp; quality gates</h3>" + table([("Gate", "width:24%"), ("Result", "width:14%"), ("Details", "")], grows))
    out.append(assurance_extras(d))
    card = g(d.report, "canonical_scorecard") or {}
    prow = []
    for pname, pv in (g(card, "pillars", {}) or {}).items():
        caps = g(pv, "capabilities", []) or []
        meas = len([c for c in caps if str(g(c, "status")) in ("MEASURED", "PARTIAL")])
        prow.append(tr(f"<b>{esc(PILLAR_NAMES.get(pname, pname))}</b>", f'<span class="mono">{fmt_score(g(pv, "pillar_weight"))}%</span>',
                       score_cell(g(pv, "measured_health_score")), f'<span class="mono">{meas}/{len([c for c in caps if str(g(c, "status")) != "NOT_APPLICABLE"])}</span>',
                       f'<span class="mono">{fmt_score(g(pv, "evidence_coverage_score"))}%</span>'))
    if prow:
        out.append("<h3>Scoring method</h3>"
                   + f'<p class="small">Composite {fmt_score(d.composite)} = weighted mean of the measured pillar scores below. A capability that was not measured is removed from the denominator; it is never scored as zero. Capability completeness is {fmt_score(g(card, "capability_completeness_score"))}% and evidence coverage {fmt_score(g(card, "evidence_coverage_score"))}% for this run.</p>'
                   + table([("Pillar", "width:32%"), ("Weight", "width:10%"), ("Measured score", "width:22%"), ("Capabilities", "width:14%"), ("Evidence coverage", "")], prow))
    scope_note = next((x for x in d.disclosures if x.lower().startswith("crawl scope")), "")
    eff_note = next((x for x in d.disclosures if "Optimization Effectiveness" in x), "")
    notes = [n for n in (scope_note, eff_note.replace("NOT_ENOUGH_DATA", "not yet measurable")) if n]
    if notes:
        out.append("<h3>Disclosures</h3>" + bullets([clean(n) for n in notes])
                   + '<p class="small muted">Connector and capability gaps are listed in Appendix D.</p>')
    out.append("""<h3>Glossary</h3><div class="gloss">
<div><b>Broken</b><p>High or critical severity defect verified in the inspected sample.</p></div>
<div><b>At risk</b><p>Medium or low severity issue or optimisation opportunity.</p></div>
<div><b>Not checked</b><p>Could not be measured in this run; excluded from scores rather than scored as zero.</p></div>
<div><b>Sampled audit</b><p>Findings describe inspected URLs. Template-level issues usually repeat on similar pages.</p></div>
<div><b>Merged (×N)</b><p>Identical observations from several detectors or URLs combined into one finding.</p></div>
<div><b>GEO readiness</b><p>Whether AI engines can extract and attribute answers from the site. Not a live citation rank.</p></div>
<div><b>TTFB</b><p>Time to first byte: how long the server takes to start responding.</p></div>
<div><b>CrUX</b><p>Chrome UX Report: real-user field performance data from Chrome.</p></div>
<div><b>Minor improvement</b><p>A low-impact refinement worth doing once higher-severity issues are fixed.</p></div>
<div><b>Unverified hypothesis</b><p>A plausible explanation the audit could not confirm. Never counted as a finding or in any score.</p></div>
<div><b>AI analysis</b><p>Interpretation written by the analysis model from recorded evidence; the evidence it relies on is cited alongside.</p></div>
</div></div>""")
    return "".join(out) + "</section>"


def not_tested_extras(d: BookData, pillar: Optional[str]) -> str:
    reg = _reg(d)
    if reg is None:
        return ""
    out = []
    nt = [n for n in reg.not_tested_for(pillar) if n.source != "Scoring check"]  # scoring checks are listed above
    if nt:
        rows = [tr(f'<span class="mono">{esc(n.pillar)}</span>', f"<b>{esc(n.name)}</b>", f'<span class="small muted">{esc(n.source)}</span>',
                   f'<span class="small">{esc(n.reason or "—")}</span>', f'<span class="small">{esc(n.unlock or "—")}</span>', triage="unchecked") for n in nt]
        out.append(f"<h3>Diagnostic tests and evaluations not completed ({len(nt)})</h3>"
                   + table([("Pillar", "width:8%"), ("Test", "width:30%"), ("Source", "width:14%"), ("Why", ""), ("Needs", "width:18%")], rows))
    gaps = g(d.report, "evidence_gaps", []) or []
    if gaps and not pillar:
        rows = [tr(f"<b>{esc(clean(g(x, 'area') or g(x, 'section') or g(x, 'name') or x, 80))}</b>",
                   f'<span class="small">{esc(clean(g(x, "reason") or g(x, "description") or g(x, "gap"), 220))}</span>') for x in gaps]
        out.append("<h3>Evidence gaps</h3>" + table([("Area", "width:30%"), ("Gap", "")], rows))
    cov = reg.coverage
    if not pillar or pillar == "SEO":
        un = cov.get("untested_discovered_urls") or []
        if un:
            shown = un[:URL_CAP_PDF]
            out.append(f"<h3>Discovered but not inspected ({len(un):,} URLs)</h3>"
                       f'<p class="small muted">Crawl mode: {esc(human(cov.get("sampling_status")) or "—")}. These URLs were found but not fetched in this run, so no finding describes them.'
                       f'{" The first " + str(len(shown)) + " are listed; the full list is in the frontend crawl inventory and the URL export." if len(un) > len(shown) else ""}</p>'
                       + '<p class="small mono">' + esc(" · ".join(shown)) + "</p>")
        oc = cov.get("orphan_candidates") or []
        if oc:
            shown = oc[:URL_CAP_PDF]
            out.append(f"<h3>Orphan candidates, not verified ({len(oc):,} URLs)</h3>"
                       f'<p class="small muted">{esc(cov.get("orphan_candidates_note", ""))}'
                       f'{" The first " + str(len(shown)) + " are listed." if len(oc) > len(shown) else ""}</p>'
                       + '<p class="small mono">' + esc(" · ".join(shown)) + "</p>")
    return "".join(out)


def assurance_extras(d: BookData) -> str:
    r = d.report
    rows = []
    cl = g(r, "coverage_ledger") or {}
    if g(cl, "deterministic_findings_total") is not None:
        rows.append(tr("<b>AI review of measured findings</b>", status("pass" if str(g(cl, "ai_review_status", "")).lower() == "completed" else "unchecked", human(g(cl, "ai_review_status")) or "—"),
                       esc(f"{g(cl, 'deterministic_findings_ai_reviewed', 0)} of {g(cl, 'deterministic_findings_total', 0)} rule-based detections reviewed by the analysis model: "
                           f"{g(cl, 'confirmed_count', 0)} confirmed, {g(cl, 'false_positive_count', 0)} rejected as false positives, "
                           f"{g(cl, 'downgraded_count', 0)} downgraded, {g(cl, 'needs_context_count', 0)} needing context.")))
    il = g(r, "issue_ledger") or {}
    if g(il, "total_distinct_findings") is not None:
        sev = g(il, "severity_breakdown", {}) or {}
        rows.append(tr("<b>Pipeline issue ledger</b>", f'<span class="mono">{g(il, "total_distinct_findings")}</span>',
                       esc(f"{g(il, 'total_affected_url_instances', 0)} affected-URL instances; "
                           + ", ".join(f"{v} {human(k).lower()}" for k, v in sev.items()) + f"; {g(il, 'open_count', 0)} open, {g(il, 'verified_count', 0)} verified fixed.")))
    cr = g(r, "consistency_report") or {}
    if g(cr, "checks_run"):
        rows.append(tr("<b>Cross-chapter consistency</b>", status("pass" if g(cr, "is_consistent") else "broken", "Consistent" if g(cr, "is_consistent") else "Conflicts"),
                       esc(clean(g(cr, "summary"), 260))))
    out = []
    if rows:
        out.append("<h3>Analysis assurance</h3>" + table([("Control", "width:28%"), ("Result", "width:14%"), ("Detail", "")], rows))
    ws = g(r, "withheld_sections", []) or []
    if ws:
        out.append("<h3>Sections withheld from this report</h3>"
                   + table([("Section", "width:30%"), ("Reason", "")], [tr(f"<b>{esc(clean(g(w, 'section')))}</b>", esc(clean(g(w, "reason"), 300))) for w in ws]))
    return "".join(out)


def register_appendices(d: BookData, pillar: Optional[str], page_map: Dict[str, int]) -> str:
    reg = _reg(d)
    if reg is None:
        return ""
    issues = reg.for_pillar(pillar)
    out: List[str] = []

    # F — complete issue register
    out.append(chapter_open("app-f", "Appendix F", "Complete issue register",
                            "Every issue measured in this run, most severe first. Confirmed findings point to their full write-up; every other row carries "
                            "its source, the measured observation, the expected state, the fix and each affected URL."))
    if not issues:
        out.append('<p class="muted">No issues were measured for this scope.</p>')
    for t in TIERS:
        tier_issues = [i for i in issues if i.tier == t]
        if not tier_issues:
            continue
        found = [i for i in tier_issues if i.is_finding]
        other = [i for i in tier_issues if not i.is_finding]
        out.append(f"<h3>{esc(TIER_LABEL[t])} ({len(found)} finding{'s' if len(found) != 1 else ''}, {len(other)} measured issue{'s' if len(other) != 1 else ''})</h3>")
        if found:
            rows = [tr(f'<a class="mono" href="#f-{i.iid.lower()}">{esc(i.iid)}</a>', f"<b>{esc(i.title)}</b>",
                       f'<span class="mono">{i.url_count}</span>', f'<span class="mono">{page_map.get("f-" + i.iid.lower(), "")}</span>', triage=i.triage) for i in found]
            out.append(table([("Finding", "width:10%"), ("Confirmed finding (full write-up in its chapter)", ""), ("URLs", "width:7%"), ("Pg", "width:6%")], rows))
        for i in other:
            meta = [tier_status(i.tier), PILLAR_NAMES.get(i.pillar, i.pillar), i.source, f"{i.url_count} URL{'s' if i.url_count != 1 else ''}"]
            if i.finding_ref:
                meta.append(f'<a href="#f-{i.finding_ref.lower()}">adds detail to {esc(i.finding_ref)}</a>')
            if i.confidence is not None:
                meta.append(f"confidence {float(i.confidence):.2f}")
            tmpl = ", ".join(f"{k} {v}" for k, v in sorted(i.templates.items(), key=lambda kv: -kv[1]))
            paras = []
            if i.observed:
                paras.append(f"<p><b>Observed.</b> {esc(i.observed)}</p>")
            if i.expected:
                paras.append(f"<p><b>Expected.</b> {esc(i.expected)}</p>")
            if i.analysis:
                paras.append(f"<p><b>Analysis.</b> {_ai_label(i.analysis_is_ai)}{esc(clean(i.analysis, 420))}</p>")
            if i.fix:
                paras.append(f"<p><b>Fix.</b> {esc(i.fix)}</p>")
            refs = [x for x in i.source_refs if x]
            paras.append(f'<p class="small muted">Evidence: {esc(", ".join(refs[:6]) or i.source)}' + (f" · Templates: {esc(tmpl)}" if tmpl else "") + ".</p>")
            inst = i.instances[:URL_CAP_PDF]
            if inst and not (len(inst) == 1 and inst[0].path == "site" and not inst[0].detail):
                rows = [tr(f'<span class="mono">{esc("site-wide" if x.path == "site" else x.path)}</span>',
                           f'<span class="small">{esc(x.detail or "—")}</span>' + (f' <span class="mono muted">{esc(x.selector)}</span>' if x.selector else "")) for x in inst]
                paras.append(table([("URL", "width:34%"), ("Measured detail", "")], rows, cls="dense"))
                if len(i.instances) > URL_CAP_PDF or i.url_count > len(i.instances):
                    more = max(len(i.instances) - URL_CAP_PDF, i.url_count - len(i.instances))
                    paras.append(f'<p class="small muted">+{more:,} more affected URL(s) in the frontend issue register and the issue-register CSV export.</p>')
            out.append(f'<div class="issue" data-triage="{i.triage}">{anchor("i-" + i.iid.lower())}'
                       f'<h4 class="f-title"><span class="f-id">{esc(i.iid)}</span> {esc(i.title)}</h4>'
                       f'<p class="f-meta">{" · ".join(m if m.startswith("<") else esc(m) for m in meta)}</p>' + "".join(paras) + "</div>")
    out.append("</section>")

    # G — by template and URL
    out.append(chapter_open("app-g", "Appendix G", "Issues by page template and URL",
                            "Where the issues sit. Template-level patterns usually repeat on every page built from the same template, including pages outside the inspected sample."))
    distinct = [i for i in issues if not i.finding_ref]
    tmpl_names = sorted({k for i in distinct for k in i.templates}, key=lambda k: ["Homepage", "Collection", "Product page", "Content page", "Article", "Other", "Site-wide"].index(k)
                        if k in ("Homepage", "Collection", "Product page", "Content page", "Article", "Other", "Site-wide") else 9)
    rows = []
    for k in tmpl_names:
        on = [i for i in distinct if k in i.templates]
        cells = [f'<span class="mono">{len([i for i in on if i.tier == t])}</span>' for t in TIERS]
        rows.append(tr(f"<b>{esc(k)}</b>", *cells, f'<span class="mono">{sum(i.templates[k] for i in on)}</span>',
                       triage="broken" if any(i.tier in ("CRITICAL", "HIGH") for i in on) else "risk"))
    out.append(table([("Template", "width:22%"), ("Critical", ""), ("High", ""), ("Medium", ""), ("Low", ""), ("Minor", ""), ("URL hits", "")], rows)
               or '<p class="muted">No URL-level issues.</p>')
    per_url: Dict[str, List[Issue]] = {}
    for i in issues:
        for p in {x.path for x in i.instances}:
            if p != "site":
                per_url.setdefault(p, []).append(i)
    ranked = sorted(per_url.items(), key=lambda kv: (min(TIERS.index(i.tier) for i in kv[1]), -len(kv[1]), kv[0]))
    cap = URL_CAP_PDF * 2
    rows = [tr(f'<span class="mono">{esc(p)}</span>', esc(template_kind(p)), f'<span class="mono">{len(iss)}</span>',
               tier_status(min((i.tier for i in iss), key=TIERS.index)),
               f'<span class="mono small">{esc(", ".join(sorted({i.finding_ref or i.iid for i in iss})))}</span>',
               triage=tier_triage(min((i.tier for i in iss), key=TIERS.index))) for p, iss in ranked[:cap]]
    if rows:
        out.append(f"<h3>URLs by issue load ({len(per_url):,} URLs with at least one issue)</h3>"
                   + table([("URL", "width:30%"), ("Template", "width:12%"), ("Issues", "width:8%"), ("Worst", "width:12%"), ("Issue IDs", "")], rows, cls="dense"))
        if len(ranked) > cap:
            out.append(f'<p class="small muted">{len(ranked) - cap:,} more URLs in the frontend issue register and CSV export.</p>')
    out.append("</section>")

    # H — passed checks
    passed = reg.passed_for(pillar)
    out.append(chapter_open("app-h", "Appendix H", "Passed checks", "Everything that was measured and found healthy. Passing checks are evidence too: they show what was tested."))
    if passed:
        rows = [tr(f'<span class="mono">{esc(p.pillar)}</span>', f"<b>{esc(p.name)}</b>", f'<span class="small muted">{esc(p.source)}</span>',
                   f'<span class="small">{esc(p.observed or "—")}</span>', triage="pass") for p in sorted(passed, key=lambda x: (x.pillar, x.source, x.name))]
        out.append(table([("Pillar", "width:8%"), ("Check", "width:34%"), ("Source", "width:16%"), ("Observed", "")], rows, cls="dense"))
    else:
        out.append('<p class="muted">No passing checks were recorded for this scope.</p>')
    out.append("</section>")

    # I — hypotheses index
    hs = reg.hypotheses_for(pillar)
    out.append(chapter_open("app-i", "Appendix I", "Unverified hypotheses index", "Index of the hypotheses chapter. None of these is a finding."))
    if hs:
        rows = [tr(f'<a class="mono" href="#h-{h.hid.lower()}">{esc(h.hid)}</a>', esc(h.statement), f'<span class="mono">{esc(h.pillar)}</span>',
                   f'<span class="mono">{f"{h.confidence:.2f}" if h.confidence is not None else (esc(h.confidence_label) or "—")}</span>',
                   f'<span class="small">{esc(h.validate_with[0] if h.validate_with else "—")}</span>',
                   f'<span class="mono">{page_map.get("h-" + h.hid.lower(), "")}</span>', triage="unchecked") for h in hs]
        out.append(table([("ID", "width:8%"), ("Hypothesis", ""), ("Pillar", "width:7%"), ("Conf.", "width:7%"), ("To validate", "width:28%"), ("Pg", "width:5%")], rows))
    else:
        out.append('<p class="muted">No unverified hypotheses for this scope.</p>')
    out.append("</section>")

    # J — completeness reconciliation
    out.append(chapter_open("app-j", "Appendix J", "Completeness reconciliation",
                            "Proof that nothing measured was dropped. For every data source: items measured = issues + passed + not tested + excluded (with the reason)."
                            + ("" if not pillar else f" The reconciliation covers the whole audit; this book prints the {pillar} subset of each source.")))
    rows = [tr(f"<b>{esc(r_.source)}</b>" + (f"<br><span class='small muted'>{esc(r_.note)}</span>" if r_.note else ""),
               f'<span class="mono">{r_.measured:,}</span>', f'<span class="mono">{r_.issues:,}</span>', f'<span class="mono">{r_.passed:,}</span>',
               f'<span class="mono">{r_.not_tested:,}</span>', f'<span class="mono">{r_.excluded:,}</span>',
               status("pass", "Balanced") if r_.balanced else status("broken", "Mismatch"), triage="pass" if r_.balanced else "broken") for r_ in reg.recon]
    out.append(table([("Source", ""), ("Measured", "width:9%"), ("Issues", "width:8%"), ("Passed", "width:8%"), ("Not tested", "width:9%"),
                      ("Excluded", "width:9%"), ("Check", "width:10%")], rows, cls="dense"))
    notes = list(getattr(d, "reconciliation_notes", []) or [])
    out.append("<h4>Publication reconciliation</h4>")
    if notes:
        out.append('<p class="small muted">Items below contradicted canonical measurements and were corrected before publication. '
                   "Canonical data always takes precedence over agent-written text.</p>" + bullets(notes))
    else:
        out.append('<p class="small muted">No contradictions between agent-written text and canonical measurements were detected in this run.</p>')
    out.append("</section>")
    return "".join(out)


def human_disclosure(s: str) -> str:
    m = re.match(r"^(SEO|GEO|AEO|CRO)\.([a-z_]+):\s*([A-Z_]+)\s*\((.*)\)$", s)
    if m:
        p, cid, st, note = m.groups()
        from app.reports.books.data import CAPABILITY_LABELS
        return f"{p} · {CAPABILITY_LABELS.get(cid, human(cid))}: {human(st).lower()} — {note}"
    return clean(s)


# --------------------------------------------------------------------------- #
# Assembly
# --------------------------------------------------------------------------- #


def build_html(d: BookData, book: str, *, for_pdf: bool, page_map: Optional[Dict[str, int]] = None, part: str = "all") -> str:
    """part: 'all' (cover + body), 'cover' (cover only) or 'body' (everything after the cover)."""
    book = book.upper()
    page_map = page_map or {}
    pillar = None if book == "COMPLETE" else book
    spec = BOOKS[book]

    chapters: List[Tuple[str, str, str, str]] = []  # (anchor, toc title, toc sub, html)
    chapters.append(("ch-00", "00 · Executive brief & scorecard", "Scorecard · what's broken now" + (" · perspectives · triage · coverage" if not pillar else " · capabilities"),
                     ch_executive(d, book, for_pdf)))
    builders = {"SEO": ch_seo, "GEO": ch_geo, "AEO": ch_aeo, "CRO": ch_cro}
    subs = {
        "SEO": "Technical telemetry · findings · check ledger" + (" · verified backlinks" if workspace_sections.snap(d) else ""),
        "GEO": "Extractability · crawler access · claims & passages · findings" + (" · AI visibility · perception · sources · Agent Pages · readiness · AI files · content" if workspace_sections.snap(d) else ""),
        "AEO": "Question coverage · unanswered questions · findings" + (" · conversations · AI shopping" if workspace_sections.snap(d) else ""),
        "CRO": "Viewports · value proposition · WCAG · findings" + (" · revenue attribution" if workspace_sections.snap(d) else ""),
    }
    n = 1
    order = PILLARS if not pillar else (pillar,)
    for p in order:
        num = f"{n:02d}"
        title = {"SEO": "Discoverability & technical SEO", "GEO": "Generative engine optimization", "AEO": "Answer engine visibility", "CRO": "Conversion & experience"}[p]
        chapters.append((f"ch-{p.lower()}", f"{num} · {title}", subs[p], builders[p](d, num, for_pdf, full=bool(pillar))))
        n += 1
    chapters.append(("ch-entity", f"{n:02d} · Entity & competitive context", "Resolved entity · observations · benchmark" + (" · approved brand facts" if workspace_sections.snap(d) else ""), ch_entity(d, f"{n:02d}")))
    n += 1
    chapters.append(("ch-pages", f"{n:02d} · Page-by-page review", f"{len(d.pages)} URL dossiers", ch_pages(d, f"{n:02d}", pillar)))
    n += 1
    reg = _reg(d)
    n_hyp = len(reg.hypotheses_for(pillar)) if reg else 0
    chapters.append(("ch-hyp", f"{n:02d} · Unverified hypotheses", f"{n_hyp} hypothesis(es), kept apart from findings", ch_hypotheses(d, f"{n:02d}", pillar)))
    n += 1
    chapters.append(("ch-roadmap", f"{n:02d} · Priorities, roadmap & verification", "Plan by delivery window · owners · estimates", ch_roadmap(d, f"{n:02d}", pillar)))
    toc = [(a, t, s) for a, t, s, _ in chapters]
    toc.append(("app-a", "Appendices A–E", "Findings register · URL inventory · evidence ledger · not checked · provenance"))
    toc.append(("app-f", "Appendices F–J", "Complete issue register · by template & URL · passed checks · hypotheses index · reconciliation"))

    main = (contents(d, book, toc, page_map) + "".join(h for *_, h in chapters) + appendices(d, pillar, page_map)
            + register_appendices(d, pillar, page_map))
    if part == "cover":
        body = cover(d, book)
    elif part == "body":
        body = main.replace('<section class="chapter">', '<section class="chapter first">', 1)
    else:
        body = cover(d, book) + main
    viewer = ""  # no toolbar: the HTML view is the book itself
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>Dristik — {esc(spec['title'])} — {esc(d.domain)}</title><style>{stylesheet(book, for_pdf=for_pdf)}</style></head>"
            f'<body>{viewer}<main class="sheet">{body}</main></body></html>')


def _footer_templates(d: BookData, book: str) -> Tuple[str, str]:
    spec = BOOKS[book]
    style = ("font-family:'Helvetica Neue',Helvetica,Arial,sans-serif;font-size:8px;color:#646a70;width:100%;"
             "padding:0 19mm;display:flex;justify-content:space-between;")
    header = (f'<div style="{style}"><span>Dristik · {esc(spec["short"])} · {esc(d.domain)}</span>'
              f'<span>{esc(d.report_ref)}</span></div>')
    footer = (f'<div style="{style}border-top:0;"><span>Confidential · prepared for {esc(d.brand)}</span>'
              f'<span style="color:#1f2328;font-weight:700;"><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>')
    return header, footer


def resolve_page_map(pdf_bytes: bytes) -> Dict[str, int]:
    from pypdf import PdfReader

    found: Dict[str, int] = {}
    reader = PdfReader(io.BytesIO(pdf_bytes))
    for i, page in enumerate(reader.pages, start=1):
        try:
            text = page.extract_text() or ""
        except Exception:
            continue
        for m in ANCHOR_RX.finditer(text.replace("\n", "")):
            found.setdefault(m.group(1), i)
    return found


def render_book_html(report: Any, book: str = "COMPLETE", workspace: Optional[Dict[str, Any]] = None) -> str:
    d = build_book_data(report)
    if workspace is not None:
        d.raw["workspace"] = workspace
    return build_html(d, book.upper(), for_pdf=False)


async def render_book_pdf(report: Any, book: str = "COMPLETE", render_fn: Optional[Callable[..., Any]] = None,
                          workspace: Optional[Dict[str, Any]] = None) -> Optional[bytes]:
    """Two-pass render: pass 1 measures where each chapter/finding lands, pass 2 prints page numbers."""
    from app.crawl.browser import BrowserRenderService

    book = book.upper()
    d = await asyncio.to_thread(build_book_data, report)
    if workspace is not None:
        d.raw["workspace"] = workspace
    header, footer = _footer_templates(d, book)

    async def _render(markup: str) -> Optional[bytes]:
        if render_fn is not None:
            return await render_fn(markup)
        return await BrowserRenderService.render_pdf(markup, timeout_ms=120000, header_template=header, footer_template=footer)

    async def _render_cover(markup: str) -> Optional[bytes]:
        if render_fn is not None:
            return await render_fn(markup)
        return await BrowserRenderService.render_pdf(markup, timeout_ms=60000, header_template="<span></span>", footer_template="<span></span>")

    # Body is numbered from 1 (the contents page); the cover is unnumbered.
    pass1 = await _render(await asyncio.to_thread(build_html, d, book, for_pdf=True, part="body"))
    if not pass1:
        return None
    page_map: Dict[str, int] = {}
    try:
        page_map = await asyncio.to_thread(resolve_page_map, pass1)
    except Exception as exc:  # pragma: no cover
        logger.warning("Book page resolution failed: %s", exc)
    body_pdf = pass1
    if page_map:
        body_pdf = await _render(await asyncio.to_thread(build_html, d, book, for_pdf=True, page_map=page_map, part="body")) or pass1
    cover_pdf = await _render_cover(build_html(d, book, for_pdf=True, part="cover"))
    try:
        return await asyncio.to_thread(_assemble, cover_pdf, body_pdf, d, book, page_map)
    except Exception as exc:
        logger.warning("Book assembly failed, returning body only: %s", exc)
        return body_pdf


def _assemble(cover_pdf: Optional[bytes], body_pdf: bytes, d: BookData, book: str, page_map: Dict[str, int]) -> bytes:
    """Cover + body, page labels (Cover, 1..n), outline bookmarks and metadata."""
    from pypdf import PdfReader, PdfWriter
    from pypdf.constants import PageLabelStyle

    writer = PdfWriter()
    offset = 0
    if cover_pdf:
        cov = PdfReader(io.BytesIO(cover_pdf))
        writer.add_page(cov.pages[0])
        offset = 1
    for pg in PdfReader(io.BytesIO(body_pdf)).pages:
        writer.add_page(pg)
    if offset:
        writer.set_page_label(0, 0, prefix="Cover")
        writer.set_page_label(1, len(writer.pages) - 1, style=PageLabelStyle.DECIMAL, start=1)
    marks = [("contents", "Contents"), ("ch-00", "Executive brief"), ("ch-seo", "SEO"), ("ch-geo", "GEO"), ("ch-aeo", "AEO"),
             ("ch-cro", "CRO"), ("ch-entity", "Entity & competitive"), ("ch-pages", "Page-by-page"),
             ("ch-roadmap", "Roadmap"), ("app-a", "A · Findings register"), ("app-b", "B · URL inventory"),
             ("app-c", "C · Evidence ledger"), ("app-d", "D · Not checked"), ("app-e", "E · Provenance")]
    for aid, label in marks:
        if aid in page_map:
            writer.add_outline_item(label, page_map[aid] - 1 + offset)
    writer.add_metadata({
        "/Title": f"{BOOKS[book]['title']} — {d.domain}",
        "/Author": "Dristik",
        "/Subject": f"{d.brand} · {d.report_ref}",
    })
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def _set_metadata(pdf: bytes, d: BookData, book: str) -> bytes:
    from pypdf import PdfReader, PdfWriter

    reader = PdfReader(io.BytesIO(pdf))
    writer = PdfWriter(clone_from=reader)
    writer.add_metadata({
        "/Title": f"{BOOKS[book]['title']} — {d.domain}",
        "/Author": "Dristik",
        "/Subject": f"{d.brand} · {d.report_ref}",
    })
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def capability_coverage_block(pillar: str, report: Any) -> str:
    """Render the unified 6-state Capability Coverage Matrix HTML block for a pillar."""
    import html as _html
    from app.domain.capability import build_capability_coverage_matrix

    items = build_capability_coverage_matrix(pillar, report)
    if not items:
        return ""
    rows = []
    for item in items:
        rows.append(
            "<tr>"
            f"<td>{_html.escape(item.topic)}</td>"
            f"<td><code>{_html.escape(item.layer.value)}</code></td>"
            f"<td><strong>{_html.escape(item.status.value)}</strong></td>"
            f"<td>{_html.escape(item.reason)}</td>"
            "</tr>"
        )
    return (
        "<div class='capability-coverage-matrix'>"
        f"<h4>{_html.escape(pillar.upper())} Capability Coverage Matrix</h4>"
        "<table><thead><tr><th>Capability</th><th>Layer</th><th>Status</th><th>Basis / Requirement</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
        "</div>"
    )
