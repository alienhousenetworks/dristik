"""Audit-book sections for the continuous workspace modules (see ``workspace_intel``).

Placement follows the book's pillars:
* GEO chapter: AI visibility monitoring, AI perception, citation sources, Agent Pages.
* AEO chapter: conversations & query fan-out, AI shopping.
* Entity chapter: Brand Knowledge Vault (approved facts and how AI engines state them).

Rules shared with the rest of the book: a rate with no denominator prints "Not measured" (never 0%);
what a surface cannot observe prints "Unobservable"; a module that is not set up says so in one line.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple

from app.reports.books.data import BookData, clean

STATE_KIND = {"serving": "pass", "delivery_off": "unchecked", "not_published": "unchecked", "parity_drift": "broken",
              "stale": "risk", "paused": "unchecked"}
STATE_TEXT = {"serving": "Serving", "delivery_off": "Delivery off", "not_published": "Not published",
              "parity_drift": "Page changed, not served", "stale": "Not re-checked, not served", "paused": "Paused"}


def _r():  # late import: render imports this module
    from app.reports.books import render

    return render


def _lim(d: BookData, n: int) -> int:
    """Rows shown: the audit book keeps sections short; a standalone module report shows more."""
    return n * 4 if (d.raw or {}).get("detail") else n


def snap(d: BookData) -> Optional[Dict[str, Any]]:
    return (d.raw or {}).get("workspace")


def mod(d: BookData, key: str) -> Optional[Dict[str, Any]]:
    s = snap(d)
    v = ((s or {}).get("modules") or {}).get(key)
    return v if isinstance(v, dict) and "_error" not in v else None


def _failed(d: BookData, key: str) -> Optional[str]:
    v = (((snap(d) or {}).get("modules") or {}).get(key))
    return v["_error"] if isinstance(v, dict) and "_error" in v else None


def rate(v: Any) -> str:

    if not isinstance(v, dict) or v.get("value") is None:
        return '<span class="muted">Not measured</span>'
    n, den = v.get("numerator"), v.get("denominator")
    return f"<b>{v['value']}%</b>" + (f' <span class="small muted">({n}/{den})</span>' if den else "")


def mean(v: Any, suffix: str = "") -> str:
    if not isinstance(v, dict) or v.get("value") is None:
        return '<span class="muted">Not measured</span>'
    return f"<b>{v['value']}{suffix}</b> <span class=\"small muted\">(n={v.get('n')})</span>"


def pct(v: Any) -> str:
    return '<span class="muted">Not measured</span>' if v is None else f"<b>{v}%</b>"


def _note(text: str) -> str:
    return f'<p class="note">{text}</p>'


def _source_line(d: BookData, what: str) -> str:
    s = snap(d) or {}
    r = _r()
    return (f'<p class="small muted">Source: Dristik workspace, project “{r.esc(s.get("project_name") or s.get("project_id"))}”, '
            f'{r.esc(what)}. Snapshot taken {r.esc((s.get("as_of") or "")[:16].replace("T", " "))} UTC, when this report was generated; '
            'the workspace screens show the same figures.</p>')


def _missing(d: BookData, key: str, label: str, how: str) -> str:
    err = _failed(d, key)
    if err:
        return _note(f"<b>{label} could not be read for this book.</b> {_r().esc(err)}")
    return _note(f"<b>{label} is not set up for this project.</b> {how} Nothing is inferred from its absence.")


def no_project_note(d: BookData) -> str:
    if snap(d) is not None:
        return ""
    return _note("<b>No workspace project for this domain.</b> Continuous AI visibility monitoring, perception, citation sources, "
                 "the Brand Knowledge Vault, conversations, AI shopping and Agent Pages are measured per project, so they are "
                 "not part of this book. Create a project for this domain to include them.")


# ------------------------------------------------------------------------------ GEO: AI visibility monitoring
def ai_visibility_block(d: BookData) -> str:
    r = _r()
    av = mod(d, "ai_visibility")
    if not av or not (av.get("prompts") or {}).get("tracked"):
        return _missing(d, "ai_visibility", "AI visibility monitoring", "Track prompts in AI Visibility Monitoring to measure it.")
    s = av.get("summary") or {}
    obs = s.get("observations") or {}
    out = [r.kpis([
        ("Brand mention rate", rate(s.get("brand_mention_rate")), "answers naming the brand"),
        ("Recommendation rate", rate(s.get("recommendation_rate")), "answers recommending it"),
        ("Share of voice", rate(s.get("share_of_voice")), "vs tracked competitors"),
        ("Citation share", rate(s.get("citation_share")), "citations to your domains"),
    ])]
    out.append(f'<p class="small">{obs.get("valid", 0)} valid answers from {(av.get("prompts") or {}).get("tracked", 0)} tracked prompts in the last '
               f'{(snap(d) or {}).get("window_days", 30)} days · {obs.get("failed", 0)} failed · {obs.get("unavailable", 0)} unavailable '
               '(failed and unavailable answers are excluded from every rate). Average brand position: '
               f'{mean(s.get("avg_brand_position"))}.</p>')
    erows = []
    for e in av.get("engines") or []:
        o = e.get("observations") or {}
        if not o.get("valid") and not o.get("failed"):
            continue
        erows.append(r.tr(f"<b>{r.esc(e.get('name') or e.get('engine_key'))}</b>", f'<span class="mono">{o.get("valid", 0)}</span>',
                          rate(e.get("brand_mention_rate")), rate(e.get("recommendation_rate")), rate(e.get("share_of_voice")),
                          rate(e.get("citation_frequency")), mean(e.get("avg_brand_position"))))
    if erows:
        out.append("<h4>By AI engine</h4>" + r.table([("Engine", "width:20%"), ("Answers", "width:9%"), ("Mentioned", ""), ("Recommended", ""),
                                                      ("Share of voice", ""), ("Cites you", ""), ("Avg position", "")], erows))
    crows = [r.tr(f"<b>{r.esc(c.get('name') or c.get('hostname'))}</b>", rate(c.get("mention_rate")), rate(c.get("recommendation_rate")),
                  rate(c.get("share_of_voice")), f'<span class="mono">{c.get("citations", 0)}</span>')
             for c in (s.get("competitors") or [])[:_lim(d, 10)]]
    if crows:
        out.append("<h4>Competitors in the same answers</h4>" + r.table([("Competitor", "width:26%"), ("Mentioned", ""), ("Recommended", ""),
                                                                       ("Share of voice", ""), ("Citations", "width:11%")], crows))
    out.append(_source_line(d, "AI Visibility Monitoring"))
    return "".join(out)


# ------------------------------------------------------------------------------ GEO: regional visibility
def regional_block(d: BookData) -> str:
    r = _r()
    g = mod(d, "regional")
    rows_c = [c for c in (g or {}).get("countries") or [] if (c.get("observations") or {}).get("valid")]
    if not g or not rows_c:
        return _missing(d, "regional", "Regional AI visibility", "Track prompts in more than one country or language in AI Visibility Monitoring.")

    def roll(rows: List[Dict[str, Any]], label: str) -> str:
        body = [r.tr(f"<b>{r.esc(c.get('label') or c.get('key'))}</b>", f'<span class="mono">{(c.get("observations") or {}).get("valid", 0)}</span>',
                     rate(c.get("brand_mention_rate")), rate(c.get("recommendation_rate")), rate(c.get("share_of_voice")),
                     rate(c.get("citation_frequency")), mean(c.get("avg_brand_position"))) for c in rows[:_lim(d, 15)]]
        return f"<h4>By {label}</h4>" + r.table([(label.capitalize(), "width:18%"), ("Answers", "width:9%"), ("Mentioned", ""), ("Recommended", ""),
                                                ("Share of voice", ""), ("Cites you", ""), ("Avg position", "")], body)

    out = [roll(rows_c, "country")]
    langs = [c for c in g.get("languages") or [] if (c.get("observations") or {}).get("valid")]
    if len(langs) > 1:
        out.append(roll(langs, "language"))
    opp = g.get("opportunities") or {}
    if isinstance(opp, dict) and "_error" not in opp:
        items = []
        for o in (opp.get("competitor_dominated") or [])[:_lim(d, 8)]:
            items.append(r.tr(r.esc(o.get("label")), "Competitor dominates", r.esc(f"{o.get('name')} mentioned {o.get('gap_pts')} pts more often")))
        for o in (opp.get("brand_absent") or [])[:_lim(d, 8)]:
            items.append(r.tr(r.esc(o.get("label")), "Brand absent", r.esc("Competitors present: " + (", ".join(o.get("competitors_present") or []) or "none"))))
        for o in (opp.get("citations_declining") or [])[:_lim(d, 8)]:
            items.append(r.tr(r.esc(o.get("label")), "Citations declining", r.esc(f"down {o.get('drop_pts')} pts vs the previous window")))
        if items:
            out.append("<h4>Regional opportunities</h4>" + r.table([("Location", "width:24%"), ("Issue", "width:20%"), ("Detail", "")], items))
        th = opp.get("thresholds") or {}
        if th:
            out.append(f'<p class="small muted">A location needs at least {th.get("min_valid_answers")} valid answers before it is compared.</p>')
    out.append(_source_line(d, "AI Visibility → Regional"))
    return "".join(out)


# ------------------------------------------------------------------------------ GEO: perception
def perception_block(d: BookData) -> str:
    r = _r()
    p = mod(d, "perception")
    ov = (p or {}).get("overall") or {}
    if not p or not ov.get("n"):
        return _missing(d, "perception", "AI perception", "It is measured from monitored AI answers that mention the brand.")
    band = (ov.get("band") or {}).get("label") or ""
    delta = p.get("delta")
    cov = p.get("coverage") or {}
    out = [r.kpis([
        ("Perception score", f"<b>{ov.get('value')}</b>" if ov.get("value") is not None else "Not measured", band),
        ("Change", f"{delta:+}" if isinstance(delta, (int, float)) else "—", "vs the previous window"),
        ("Scored passages", str(ov.get("n", 0)), f"{ov.get('uncertain', 0)} uncertain, not scored"),
        ("Open alerts", str(p.get("open_alerts", 0)), "negative narratives"),
    ])]
    out.append(f'<p class="small">{cov.get("answers_with_brand_passages", 0)} of {cov.get("answers_mentioning_brand", 0)} answers that mention the brand '
               f'contain a passage about it. Distribution: {r.esc(", ".join(f"{k} {v}" for k, v in (ov.get("distribution") or {}).items()))}.'
               + (" Low sample: read as directional." if ov.get("low_sample") else "") + "</p>")
    arows = [r.tr(f"<b>{r.esc(a.get('label'))}</b>", f"<b>{a['value']}</b>" if a.get("value") is not None else '<span class="muted">Not measured</span>',
                  r.esc((a.get("band") or {}).get("label") or ""), f'<span class="mono">{a.get("n", 0)}</span>',
                  f"{a['previous']}" if a.get("previous") is not None else "—")
             for a in p.get("attributes") or [] if a.get("n")]
    if arows:
        out.append("<h4>By attribute</h4>" + r.table([("Attribute", "width:26%"), ("Score", "width:12%"), ("Band", ""), ("Passages", "width:11%"),
                                                     ("Previous", "width:11%")], arows))
    for key, title in (("strongest_negative", "Most negative passages"), ("strongest_positive", "Most positive passages")):
        ev = (p.get(key) or [])[:_lim(d, 3)]
        if ev:
            out.append(f"<h4>{title}</h4>" + "".join(
                f'<p class="small"><b>{r.esc(e.get("engine_key"))} · {r.esc(str(e.get("observed_at") or "")[:10])} · {r.esc(e.get("attribute"))}</b><br>'
                f'“{r.esc(clean(e.get("passage"), 320))}”</p>' for e in ev))
    out.append(_source_line(d, "AI Visibility → Perception"))
    return "".join(out)


# ------------------------------------------------------------------------------ GEO: citation sources
def sources_block(d: BookData) -> str:
    r = _r()
    s = mod(d, "sources")
    t = (s or {}).get("totals") or {}
    if not s or not t.get("citations"):
        return _missing(d, "sources", "Citation source intelligence", "It is measured from the citations in monitored AI answers.")
    out = [r.kpis([
        ("Citations", str(t.get("citations", 0)), f"in {t.get('answers_with_citations', 0)} of {t.get('valid_answers', 0)} answers"),
        ("Domains cited", str(t.get("domains", 0)), f"{t.get('urls', 0)} URLs"),
        ("Retrieved, not cited", str(t.get("retrieved_only", 0)), "where the engine reports retrieval"),
        ("Editorial targets", str(len(s.get("editorial_opportunities") or [])), "sources citing others, not you"),
    ])]
    cats = [r.tr(r.esc(str(c.get("category", "")).replace("_", " ").title()), f'<span class="mono">{c.get("citations", 0)}</span>', rate(c.get("share")))
            for c in s.get("category_distribution") or [] if c.get("citations")]
    if cats:
        out.append("<h4>Who AI engines cite, by source type</h4>" + r.table([("Source type", "width:40%"), ("Citations", "width:16%"), ("Share", "")], cats))
    doms = [r.tr(f'<span class="mono">{r.esc(x.get("domain"))}</span>', r.esc(str(x.get("category", "")).replace("_", " ").title()),
                 f'<span class="mono">{x.get("cited", 0)}</span>', f'<span class="mono">{x.get("answers", 0)}</span>')
            for x in (s.get("influential_domains") or [])[:_lim(d, 12)]]
    if doms:
        out.append("<h4>Most influential cited domains</h4>" + r.table([("Domain", "width:38%"), ("Type", ""), ("Citations", "width:13%"), ("Answers", "width:12%")], doms))
    eds = [r.tr(f'<span class="mono">{r.esc(x.get("domain"))}</span>', f'<span class="mono">{x.get("answers_without_brand", 0)}</span>',
                r.esc(", ".join(x.get("competitors") or []) or "—"), f'<span class="mono small">{r.esc(", ".join((x.get("top_urls") or [])[:2]))}</span>')
           for x in (s.get("editorial_opportunities") or [])[:_lim(d, 10)]]
    if eds:
        out.append("<h4>Editorial opportunities: sources cited in answers that leave you out</h4>"
                   + r.table([("Domain", "width:24%"), ("Answers without you", "width:14%"), ("Competitors present", ""), ("Example URLs", "width:32%")], eds))
    new, lost = s.get("new_sources") or {}, s.get("lost_sources") or {}
    if new.get("domains") or lost.get("domains"):
        out.append(f'<p class="small"><b>New this window:</b> {r.esc(", ".join(new.get("domains", [])[:10]) or "none")}. '
                   f'<b>No longer cited:</b> {r.esc(", ".join(lost.get("domains", [])[:10]) or "none")}.</p>')
    out.append(_source_line(d, "AI Visibility → Sources"))
    return "".join(out)


# ------------------------------------------------------------------------------ GEO: Agent Pages
def agent_pages_block(d: BookData) -> str:
    r = _r()
    a = mod(d, "agent_pages")
    ov = (a or {}).get("overview") or {}
    if not a or not ov.get("pages"):
        return _missing(d, "agent_pages", "Agent Pages", "Add pages in Agent Pages to compile AI-facing versions of them.")
    req = ov.get("requests_30d") or {}
    enabled = (ov.get("settings") or {}).get("enabled")
    out = [r.kpis([
        ("Agent Pages", str(ov.get("pages", 0)), f"{ov.get('published', 0)} published · {ov.get('serving', 0)} serving"),
        ("Token reduction", pct(ov.get("avg_token_reduction_pct")), "average, Markdown vs original HTML"),
        ("Crawler requests (30 d)", str(req.get("served", 0) + req.get("fell_back", 0)), f"{req.get('served', 0)} served an Agent Page"),
        ("Needs attention", str(ov.get("pending_review", 0) + ov.get("failed_validation", 0) + ov.get("drift", 0) + ov.get("stale", 0)),
         "waiting, failed, changed or stale"),
    ])]
    out.append(_note(("<b>Delivery is on.</b> Verified AI crawlers receive the published Agent Page; people and unverified crawlers receive the normal page."
                      if enabled else "<b>Delivery is off.</b> No Agent Page is served to crawlers yet; the figures below describe compiled versions only.")))
    rows = []
    for p in (ov.get("rows") or [])[:_lim(d, 25)]:
        tk = p.get("tokens") or {}
        st = p.get("serving_state") or "not_published"
        rows.append(r.tr(f'<span class="mono small">{r.esc(r.url_path(p.get("url"), d.domain))}</span>',
                         r.status(STATE_KIND.get(st, "unchecked"), STATE_TEXT.get(st, st)),
                         f"v{p['deployed_version_no']}" if p.get("deployed_version_no") else "—",
                         f'<span class="mono">{tk.get("original_html", "—")} → {tk.get("markdown", "—")}</span>',
                         pct(tk.get("content_preservation_pct")), r.esc(str(p.get("validation") or "—").replace("_", " "))))
    if rows:
        out.append("<h4>Pages</h4>" + r.table([("Page", ""), ("Delivery", "width:17%"), ("Live", "width:7%"), ("Tokens (HTML → MD)", "width:17%"),
                                              ("Text kept", "width:10%"), ("Safety checks", "width:13%")], rows))
    reasons = req.get("fallback_reasons") or {}
    if reasons:
        out.append(f'<p class="small"><b>Why crawlers got the normal page:</b> {r.esc("; ".join(f"{k.replace("_", " ")} ({v})" for k, v in reasons.items()))}.</p>')
    out.append(f'<p class="small muted">{r.esc(((a.get("tokens") or {}).get("method") or "").capitalize())}.</p>')
    out.append(_source_line(d, "Agent Pages"))
    return "".join(out)


# ------------------------------------------------------------------------------ AEO: conversations & fan-out
def journeys_block(d: BookData) -> str:
    r = _r()
    j = mod(d, "journeys")
    convs = (j or {}).get("conversations") or []
    opps = [o for o in (j or {}).get("opportunities") or [] if o.get("status") in (None, "open", "new")]
    if not j or (not convs and not opps):
        return _missing(d, "journeys", "Conversations and query fan-out", "Create conversations or collect fan-out in Conversations & Query Fanout.")
    out = []
    if convs:
        rows = [r.tr(f"<b>{r.esc(c.get('name'))}</b>", f'<span class="mono">{c.get("turns", 0)}</span>', r.esc(", ".join(c.get("engines") or [])),
                     f'<span class="mono">{c.get("journeys", 0)}</span>', pct(c.get("brand_mention_rate")),
                     r.esc(str((c.get("last_run") or {}).get("started_at") or "never")[:10])) for c in convs[:_lim(d, 15)]]
        out.append("<h4>Multi-turn conversations</h4>" + r.table([("Conversation", ""), ("Turns", "width:8%"), ("Engines", "width:22%"),
                                                                 ("Journeys run", "width:11%"), ("Brand mentioned", "width:13%"), ("Last run", "width:11%")], rows))
    if opps:
        rows = [r.tr(r.esc(o.get("label") or o.get("type")), r.esc(clean(o.get("question") or o.get("detail"), 140)),
                     f'<span class="small">{r.esc(clean(o.get("action"), 140))}</span>', f'<span class="mono">{o.get("score", "")}</span>')
                for o in sorted(opps, key=lambda o: -(o.get("score") or 0))[:_lim(d, 15)]]
        out.append(f"<h4>Open fan-out opportunities ({len(opps)}, top {min(len(opps), _lim(d, 15))} by score)</h4>"
                   + r.table([("Type", "width:16%"), ("Question", ""), ("Action", "width:32%"), ("Score", "width:8%")], rows))
    elif j.get("opportunities_note"):
        out.append(f'<p class="small muted">Fan-out opportunities: {r.esc(j["opportunities_note"])}</p>')
    out.append(_source_line(d, "Conversations & Query Fanout"))
    return "".join(out)


# ------------------------------------------------------------------------------ AEO: AI shopping
def shopping_block(d: BookData) -> str:
    r = _r()
    sh = mod(d, "shopping")
    ov = (sh or {}).get("overview") or {}
    cat = ov.get("catalogue") or {}
    if not sh or (not cat.get("active_products") and not ov.get("prompts")):
        return _missing(d, "shopping", "AI shopping", "Import a product catalogue and add shopping questions in AI Shopping.")
    rows_ = ov.get("rows") or {}
    out = [r.kpis([
        ("Products in catalogue", str(cat.get("active_products", 0)), f"{cat.get('seen', 0)} seen in AI answers"),
        ("Never shown", str(cat.get("never_seen", 0)), "products not seen on any surface"),
        ("Displayed products matched", str(rows_.get("matched", 0)), f"of {rows_.get('total', 0)} · {rows_.get('unmatched', 0)} unmatched kept"),
        ("Competitor products", str(rows_.get("competitor", 0)), "shown in the same answers"),
    ])]
    srows = []
    for key, s in (ov.get("surfaces") or {}).items():
        if not s.get("observable"):
            srows.append(r.tr(f"<b>{r.esc(s.get('name') or key)}</b>", r.status("unchecked", "Unobservable"), "—", "—",
                              f'<span class="small">{r.esc(clean(s.get("note"), 160))}</span>'))
            continue
        fs = s.get("field_status") or {}
        unobs = [f for f, v in fs.items() if v == "UNOBSERVABLE"]
        srows.append(r.tr(f"<b>{r.esc(s.get('name') or key)}</b>", f'<span class="mono">{s.get("answered", 0)}/{s.get("observations", 0)}</span>',
                          pct(s.get("own_presence_rate")), f'<span class="mono">{s.get("products_displayed", 0)}</span>',
                          f'<span class="small">{("Not exposed: " + r.esc(", ".join(f.replace("_", " ") for f in unobs))) if unobs else "All fields observable"}</span>'))
    if srows:
        out.append("<h4>AI shopping surfaces</h4>" + r.table([("Surface", "width:22%"), ("Answered", "width:10%"), ("Your products shown", "width:14%"),
                                                            ("Products displayed", "width:12%"), ("What it does not expose", "")], srows))
    skus = (sh.get("skus") or {}).get("products") or []
    shown = [p for p in skus if not p.get("never_appeared")]
    if shown:
        rows = [r.tr(r.esc(clean(p.get("title"), 70)), f'<span class="mono small">{r.esc(p.get("sku") or p.get("gtin") or "—")}</span>',
                     f'<span class="mono">{p.get("appearances", 0)}</span>', pct(p.get("appearance_rate")),
                     f'<span class="mono">{p.get("recommended", 0)}</span>', f"{p['avg_position']}" if p.get("avg_position") is not None else "—",
                     r.esc(", ".join(f"{k.replace('_', ' ')} {v}" for k, v in (p.get("issues") or {}).items()) or "—"))
                for p in sorted(shown, key=lambda p: -(p.get("appearances") or 0))[:_lim(d, 15)]]
        out.append("<h4>SKU visibility (products seen in AI answers)</h4>"
                   + r.table([("Product", ""), ("SKU / GTIN", "width:13%"), ("Shown", "width:7%"), ("Rate", "width:8%"), ("Recommended", "width:10%"),
                              ("Avg pos.", "width:8%"), ("Issues seen (price, link, stock…)", "width:22%")], rows))
    h = sh.get("health") or {}
    counts = {k: v for k, v in (h.get("counts") or {}).items() if v}
    if counts:
        labels = {k: (v or {}).get("label", k) for k, v in (h.get("checks") or {}).items()}
        out.append("<h4>Product data health</h4>" + r.table([("Check", ""), ("Products affected", "width:18%")],
                   [r.tr(r.esc(labels.get(k, k.replace("_", " "))), f'<span class="mono">{v}</span>') for k, v in sorted(counts.items(), key=lambda x: -x[1])]))
    out.append('<p class="small muted">Every displayed product, price and position is kept with the AI answer it came from; '
               'fields a surface does not expose are reported as unobservable, never as zero. Amazon Rufus has no observation method.</p>')
    out.append(_source_line(d, "AI Shopping"))
    return "".join(out)


# ------------------------------------------------------------------------------ Entity: Brand Knowledge Vault
def brand_vault_block(d: BookData) -> str:
    r = _r()
    bv = mod(d, "brand_vault")
    ov = (bv or {}).get("overview") or {}
    set_up = bool((ov.get("profile") or {}).get("approved_version") or any(((ov.get("claims") or {}).get("by_status") or {}).values())
                  or (ov.get("documents") or {}).get("count"))
    if not bv or not set_up:
        return "<h3>Approved brand facts (Brand Knowledge Vault)</h3>" + _missing(
            d, "brand_vault", "The Brand Knowledge Vault", "Approve a brand profile and claims in the Brand Knowledge Vault.")
    fc = bv.get("factcheck") or {}
    claims = ov.get("claims") or {}
    out = ["<h3>Approved brand facts &amp; how AI engines state them (Brand Knowledge Vault)</h3>"]
    out.append(r.kpis([
        ("Approved claims", str((claims.get("by_status") or {}).get("approved", 0)), f"profile v{(ov.get('profile') or {}).get('approved_version') or '—'}"),
        ("AI answers checked", str(fc.get("answers_checked", 0)), f"last {fc.get('days', 30)} days"),
        ("Accuracy", rate(fc.get("accuracy")), "statements matching approved facts"),
        ("Error rate", rate(fc.get("error_rate")), "contradicted or outdated"),
    ]))
    st = {k: v for k, v in (fc.get("statuses") or {}).items() if v}
    if st:
        out.append(f'<p class="small">Statement outcomes: {r.esc(", ".join(f"{k.replace("_", " ").lower()} {v}" for k, v in st.items()))}. '
                   f'{r.esc(fc.get("accuracy_basis") or "")}</p>')
    erows = [r.tr(f"<b>{r.esc(e.get('engine_key'))}</b>", rate(e.get("accuracy")),
                  r.esc(", ".join(f"{k.replace('_', ' ').lower()} {v}" for k, v in (e.get("statuses") or {}).items() if v)))
             for e in fc.get("engines") or []]
    if erows:
        out.append("<h4>By AI engine</h4>" + r.table([("Engine", "width:20%"), ("Accuracy", "width:16%"), ("Outcomes", "")], erows))
    probs = (fc.get("recent_problems") or [])[:_lim(d, 8)]
    if probs:
        rows = [r.tr(r.esc(str(p.get("status", "")).replace("_", " ").lower()), r.esc(p.get("engine_key")),
                     r.esc(clean(p.get("statement"), 160)), f'<span class="small">{r.esc(clean(p.get("explanation"), 180))}</span>') for p in probs]
        out.append("<h4>Recent AI statements that conflict with approved facts</h4>"
                   + r.table([("Outcome", "width:13%"), ("Engine", "width:12%"), ("What the AI said", ""), ("Why", "width:34%")], rows))
    imp = ov.get("impersonation") or {}
    if imp.get("candidates"):
        out.append(f'<p class="small"><b>Possible impersonation:</b> {imp.get("candidates")} candidate domains or profiles '
                   f'({imp.get("high", 0)} high risk) cited in AI answers.</p>')
    if claims.get("awaiting_review") or claims.get("expired"):
        out.append(f'<p class="small">{claims.get("awaiting_review", 0)} claims awaiting review · {claims.get("expired", 0)} expired.</p>')
    out.append(_source_line(d, "Brand Knowledge Vault"))
    return "".join(out)


# ------------------------------------------------------------------------------ chapter hooks
# ------------------------------------------------------------------------------ GEO: AI crawler telemetry
def crawler_block(d: BookData) -> str:
    r = _r()
    c = mod(d, "crawler_telemetry")
    sm = (c or {}).get("summary") or {}
    if not c or not sm.get("has_data"):
        return _missing(d, "crawler_telemetry", "AI crawler telemetry",
                        "Connect Cloudflare Logpush, CloudFront, Fastly or Vercel logs in AI Crawler Telemetry.")
    t = sm["totals"]
    e = t.get("errors") or {}
    out = [r.kpis([
        ("Crawler requests", f"{t['requests']:,}", f"{t['ai_crawler_requests']:,} by AI-operated crawlers"),
        ("IP-verified", f"{t['verified_requests']:,}", "in the operator's published ranges / DNS"),
        ("Not verified", f"{t['unverified_ip_requests'] + t['user_agent_only_requests']:,}",
         f"{t['unverified_ip_requests']:,} failed the IP check · {t['user_agent_only_requests']:,} user agent only"),
        ("Errors to crawlers", f"{e.get('403', 0) + e.get('404', 0) + e.get('5xx', 0):,}",
         f"403 {e.get('403', 0)} · 404 {e.get('404', 0)} · 5xx {e.get('5xx', 0)}"),
    ])]
    rows = [r.tr(f"<b>{r.esc(b['bot'])}</b>", r.esc(b.get("operator") or ""), f'<span class="mono">{b["requests"]:,}</span>', rate(b.get("verified_share")),
                 f'<span class="mono">{b["unverified"]:,}</span>', f'<span class="mono">{b["urls"]:,}</span>', f'<span class="mono">{b["errors"]:,}</span>')
            for b in (sm.get("bots") or [])[:_lim(d, 12)]]
    if rows:
        out.append("<h4>Crawlers seen in your CDN logs</h4>" + r.table([("Crawler", "width:18%"), ("Operator", "width:14%"), ("Requests", ""),
                                                                      ("Verified", ""), ("Failed IP check", ""), ("URLs", ""), ("Errors", "")], rows))
    intents = [r.tr(r.esc(i["label"]), f'<span class="mono">{i["requests"]:,}</span>', rate(i.get("share")), f"{round((i.get('avg_confidence') or 0) * 100)}%")
               for i in sm.get("intents") or []]
    if intents:
        out.append("<h4>Why they come (intent)</h4>" + r.table([("Intent", "width:34%"), ("Requests", ""), ("Share", ""), ("Avg confidence", "")], intents))
    pc = sm.get("product_coverage") or {}
    if pc.get("status") == "MEASURED":
        out.append(f'<p class="small"><b>Product pages:</b> {pc["products"]:,} catalogue products; crawled by AI crawlers {rate(pc.get("crawled_by_ai"))}, '
                   f'by verified crawlers {rate(pc.get("crawled_by_verified"))}.</p>')
    fails = [x for x in ((c.get("errors") or {}).get("by_url") or [])][:_lim(d, 8)]
    if fails:
        out.append("<h4>URLs failing for crawlers</h4>" + r.table([("URL", "width:52%"), ("Errors", ""), ("Statuses", ""), ("Crawlers", "")],
                   [r.tr(f'<span class="mono small">{r.esc(x["url_key"])}</span>', str(x["n"]), r.esc(x.get("statuses") or ""), r.esc(x.get("bots") or "")) for x in fails]))
    al = c.get("alerts") or []
    if al:
        out.append("<h4>Open crawler alerts</h4>" + r.bullets([f"{a['severity'].upper()}: {a['title']}" for a in al[:_lim(d, 8)]]))
    out.append('<p class="small muted">A request counts as verified only when its IP is in the operator\'s published ranges or passes reverse and '
               'forward DNS; a matching user agent alone is never counted as verified.</p>')
    out.append(_source_line(d, "AI Crawler Telemetry"))
    return "".join(out)


# ------------------------------------------------------------------------------ GEO: AI readiness grades
BAND_KIND = {"strong": "pass", "fair": "risk", "weak": "risk", "poor": "broken", "not_scored": "unchecked"}


def readiness_block(d: BookData) -> str:
    r = _r()
    m = mod(d, "readiness")
    ov = (m or {}).get("overview") or {}
    if not m or not ov.get("pages_graded"):
        return _missing(d, "readiness", "The AI Readiness Grader", "Grade pages in AI Readiness to score how well AI engines can read and cite them.")
    q = ov.get("queue") or {}
    ac = ov.get("actual_citations") or {}
    rate_txt = (f"<b>{round(ac['rate'] * 100, 1)}%</b>" if ac.get("rate") is not None else '<span class="muted">Not measured</span>')
    out = [r.kpis([
        ("Pages graded", str(ov["pages_graded"]), "latest grade of each page"),
        ("Average readiness", f"<b>{ov['average']}</b>" if ov.get("average") is not None else '<span class="muted">Not scored</span>', "0–100"),
        ("Open fixes", str(m.get("open_total", 0)), " · ".join(f"{k} {v}" for k, v in sorted((q.get("open_by_priority") or {}).items())) or "none open"),
        ("Cited in AI answers (30 d)", rate_txt, f"{ac.get('runs_citing_you', 0)} of {ac.get('runs_30d', 0)} tracked answers"),
    ])]
    dims = [r.tr(r.esc(x["label"]), f'<span class="mono">{x["weight"]}</span>',
                 f"<b>{x['average']}</b>" if x.get("average") is not None else '<span class="muted">Not scored</span>') for x in ov.get("dimensions") or []]
    if dims:
        out.append("<h4>Readiness by dimension</h4>" + r.table([("Dimension", "width:50%"), ("Weight", ""), ("Average", "")], dims))
    low = [r.tr(f'<span class="mono small">{r.esc(r.url_path(g.get("url"), d.domain))}</span>', f"<b>{g.get('overall')}</b>",
                r.status(BAND_KIND.get(str(g.get("band")), "unchecked"), str(g.get("band") or "—").replace("_", " ")), r.esc(g.get("page_type") or ""),
                r.esc(str(g.get("created_at") or "")[:10])) for g in (ov.get("lowest") or [])[:_lim(d, 8)]]
    if low:
        out.append("<h4>Lowest-scoring pages</h4>" + r.table([("Page", ""), ("Score", "width:9%"), ("Band", "width:14%"), ("Type", "width:14%"),
                                                            ("Graded", "width:12%")], low))
    recs = [r.tr(f"<b>{r.esc(x.get('priority'))}</b>", f'<span class="mono small">{r.esc(r.url_path(x.get("url"), d.domain))}</span>',
                 r.esc(x.get("finding")), r.esc(x.get("suggested_correction"))) for x in (m.get("open_recommendations") or [])[:_lim(d, 10)]]
    if recs:
        out.append("<h4>Open fixes, highest priority first</h4>" + r.table([("Priority", "width:8%"), ("Page", "width:22%"), ("Finding", "width:35%"),
                                                                          ("Fix", "")], recs))
    md = ov.get("model") or {}
    out.append(f'<p class="small muted">Scores are deterministic checks (scoring version {r.esc(ov.get("scoring_version"))}). '
               + ("The citation-likelihood model is validated on your own citation data." if md.get("status") == "validated"
                  else "The citation-likelihood model is not validated for this project yet, so no likelihood is claimed.") + '</p>')
    out.append(_source_line(d, "AI Readiness Grader"))
    return "".join(out)


# ------------------------------------------------------------------------------ GEO: AI files
def _http_kind(code: Any) -> Tuple[str, str]:
    if not isinstance(code, int):
        return "unchecked", "Not reachable"
    return ("pass" if code == 200 else "risk" if code < 400 else "broken"), f"HTTP {code}"


def ai_files_block(d: BookData) -> str:
    r = _r()
    m = mod(d, "ai_files")
    if not m:
        return _missing(d, "ai_files", "AI files (llms.txt and the AI crawler policy)", "Generate and publish them in AI Files.")
    pub, lv = m.get("published") or {}, m.get("last_validation") or {}
    lv_status = str(lv.get("status") or "")
    out = [r.kpis([
        ("Published release", f"v{pub['version_no']}" if pub.get("version_no") else '<span class="muted">None</span>',
         f"published {str(pub.get('published_at') or '')[:10]}" if pub else "nothing published yet"),
        ("Releases", str(m.get("releases", 0)), f"{m.get('pending_review', 0)} awaiting review · {m.get('approved_unpublished', 0)} approved, not published"),
        ("Live check", r.status({"passed": "pass", "warning": "risk", "failed": "broken"}.get(lv_status, "unchecked"), lv_status.title() or "Not checked"),
         f"{str(lv.get('created_at') or '')[:16].replace('T', ' ')}" if lv else "never checked"),
        ("Live files match", r.status("broken", "Drift") if lv.get("drift") else (r.status("pass", "Yes") if lv else r.status("unchecked")),
         "what the site serves vs the published release"),
    ])]
    files = [r.tr(f'<span class="mono">{r.esc(name)}</span>', r.status(*_http_kind(v.get("status"))),
                  "yes" if v.get("managed") else "no", f'<span class="mono small">{r.esc(v.get("url") or "")}</span>')
             for name, v in (m.get("live_files") or {}).items()]
    if files:
        out.append("<h4>Files the site serves</h4>" + r.table([("File", "width:18%"), ("Status", "width:16%"), ("Managed by Dristik", "width:16%"), ("URL", "")], files))
    deps = [r.tr(r.esc(str(x.get("created_at") or "")[:16].replace("T", " ")), r.esc(x.get("action")), r.esc(x.get("target")),
                 r.status("pass" if x.get("status") in ("written", "notified") else "broken" if x.get("status") == "failed" else "unchecked", str(x.get("status"))))
            for x in (m.get("deployments") or [])[:_lim(d, 5)]]
    if deps:
        out.append("<h4>Recent deployments</h4>" + r.table([("When", "width:20%"), ("Action", "width:18%"), ("Target", ""), ("Result", "width:14%")], deps))
    out.append('<p class="small muted">Releases are generated from the crawled site and approved by a person before publishing. The live check fetches '
               'each file from the site and compares it with the published release.</p>')
    out.append(_source_line(d, "AI Files"))
    return "".join(out)


# ------------------------------------------------------------------------------ GEO: content studio & outreach
CONTENT_KIND = {"PUBLISHED": "pass", "APPROVED": "pass", "IN_REVIEW": "unchecked", "DRAFT": "unchecked", "CHANGES_REQUESTED": "risk",
                "REJECTED": "broken", "PUBLISH_FAILED": "broken", "ARCHIVED": "unchecked"}


def geo_studio_block(d: BookData) -> str:
    r = _r()
    m = mod(d, "geo_studio")
    if not m:
        return _missing(d, "geo_studio", "GEO Content Studio and citation outreach", "Create content or discover outreach prospects in the GEO Content Studio.")
    items = m.get("content") or []
    perf = m.get("outreach") or {}
    by: Dict[str, int] = {}
    for c in items:
        by[c["status"]] = by.get(c["status"], 0) + 1
    resp = perf.get("response_rate")
    out = [r.kpis([
        ("Content pieces", str(len(items)), " · ".join(f"{k.replace('_', ' ').lower()} {v}" for k, v in sorted(by.items())) or "none"),
        ("Published", str(by.get("PUBLISHED", 0)), "live through a connected CMS"),
        ("Outreach contacted", str(perf.get("contacted", 0)), f"{perf.get('messages_sent', 0)} messages sent"),
        ("Response rate", f"<b>{resp}%</b>" if resp is not None else '<span class="muted">Not measured</span>',
         f"{perf.get('published', 0)} placements · {perf.get('verified_backlinks', 0)} verified links"),
    ])]
    rows = [r.tr(r.esc(c.get("title")), r.esc(str(c.get("format") or "").replace("_", " ")), r.esc(c.get("target_prompt") or c.get("target_keyword") or "—"),
                 r.status(CONTENT_KIND.get(c["status"], "unchecked"), c["status"].replace("_", " ").title()),
                 f'<span class="mono small">{r.esc(r.url_path(c.get("published_url"), d.domain))}</span>' if c.get("published_url") else "—")
            for c in items[:_lim(d, 12)]]
    if rows:
        out.append("<h4>Content</h4>" + r.table([("Title", "width:28%"), ("Format", "width:12%"), ("Target prompt / keyword", ""), ("Status", "width:13%"),
                                               ("Published at", "width:18%")], rows))
    if perf.get("delivery_not_configured") or perf.get("delivery_failed"):
        out.append(_note(f"<b>Outreach delivery:</b> {perf.get('delivery_not_configured', 0)} message(s) were not sent because email delivery is not "
                         f"configured; {perf.get('delivery_failed', 0)} failed. These are not counted as contacted."))
    camps = [r.tr(r.esc(c.get("name")), r.esc(str(c.get("outreach_type") or "").replace("_", " ")), r.esc(c.get("status") or "")) for c in (m.get("campaigns") or [])[:_lim(d, 6)]]
    if camps:
        out.append("<h4>Outreach campaigns</h4>" + r.table([("Campaign", "width:45%"), ("Type", ""), ("Status", "width:16%")], camps))
    out.append('<p class="small muted">Each piece passes research, brand fact-check, duplicate and evidence gates and a human approval before it can be '
               'published. A placement counts as a verified link only after Dristik has fetched the page and found the link.</p>')
    out.append(_source_line(d, "GEO Content Studio"))
    return "".join(out)


# ------------------------------------------------------------------------------ CRO: revenue attribution
def _money(v: float, cur: str) -> str:
    return f"{cur + ' ' if cur and cur != '?' else ''}{v:,.0f}"


def attribution_block(d: BookData) -> str:
    r = _r()
    m = mod(d, "attribution")
    if m and "_restricted" in m:
        return _note("<b>Revenue attribution is restricted in your organisation</b> to these roles: "
                     f"{r.esc(', '.join(x.replace('_', ' ') for x in m['_restricted']))}. It is left out of this shared report; people with "
                     "access can download the Revenue Attribution report from the Integrations Center.")
    if not m:
        return _missing(d, "attribution", "Revenue attribution", "Connect HubSpot, Salesforce or Adobe Analytics in the Integrations Center.")
    crm, ana = m.get("crm") or {}, m.get("analytics") or {}
    out = [f'<p class="small">Period {r.esc(m.get("start"))} to {r.esc(m.get("end"))}.</p>']
    if crm.get("status") == "MEASURED" and crm.get("rows"):
        rows = crm["rows"]
        leads = [x for x in rows if x["kind"] == "lead"]
        deals = [x for x in rows if x["kind"] == "deal_won"]
        ai_leads = [x for x in leads if x.get("ai_engine")]
        ai_deals = [x for x in deals if x.get("ai_engine")]
        curs = sorted({x.get("currency") or "?" for x in deals})
        cur = curs[0] if len(curs) == 1 else ""
        out.append(r.kpis([
            ("CRM leads", str(len(leads)), f"{sum(x.get('converted') or 0 for x in leads)} converted"),
            ("From AI engines", str(len(ai_leads)), "lead's first touch was an AI referrer"),
            ("Won deals", str(len(deals)), _money(sum(x.get("amount") or 0 for x in deals), cur) + (" (mixed currencies)" if len(curs) > 1 else "")),
            ("Won revenue from AI", _money(sum(x.get("amount") or 0 for x in ai_deals), cur), f"{len(ai_deals)} deal(s)"),
        ]))
        by: Dict[str, Dict[str, float]] = {}
        for x in rows:
            k = x.get("ai_engine") or x.get("channel") or "unknown"
            b = by.setdefault(k, {"leads": 0, "deals": 0, "revenue": 0.0})
            if x["kind"] == "lead":
                b["leads"] += 1
            else:
                b["deals"] += 1
                b["revenue"] += x.get("amount") or 0
        trs = [r.tr(r.esc(k.replace("_", " ")), str(int(v["leads"])), str(int(v["deals"])), _money(v["revenue"], cur))
               for k, v in sorted(by.items(), key=lambda kv: -kv[1]["revenue"])[:_lim(d, 10)]]
        out.append("<h4>Leads and won revenue by source (AI engine where known, otherwise channel)</h4>"
                   + r.table([("Source", "width:40%"), ("Leads", ""), ("Won deals", ""), ("Won revenue", "")], trs))
        for n in crm.get("notes") or []:
            out.append(f'<p class="small muted">{r.esc(n)}</p>')
    else:
        out.append(_note(f"<b>CRM:</b> {r.esc(crm.get('reason') or 'No CRM data.')}"))
    if ana.get("status") == "MEASURED" and ana.get("rows"):
        agg: Dict[str, Dict[str, float]] = {}
        for x in ana["rows"]:
            a = agg.setdefault(x.get("channel") or "unknown", {"sessions": 0, "conversions": 0, "revenue": 0.0})
            for f in ("sessions", "conversions", "revenue"):
                a[f] += x.get(f) or 0
        trs = [r.tr(r.esc(k), f"{int(v['sessions']):,}", f"{int(v['conversions']):,}", f"{v['revenue']:,.0f}")
               for k, v in sorted(agg.items(), key=lambda kv: -kv[1]["sessions"])[:_lim(d, 10)]]
        out.append("<h4>Adobe Analytics by channel</h4>" + r.table([("Channel", "width:40%"), ("Sessions", ""), ("Conversions", ""), ("Revenue", "")], trs))
    elif ana.get("status") != "NOT_CONNECTED":
        out.append(_note(f"<b>Adobe Analytics:</b> {r.esc(ana.get('reason') or 'No data.')}"))
    out.append('<p class="small muted">A won deal is attributed to the first touch of its earliest associated contact (HubSpot) or the lead it was converted '
               'from (Salesforce). Amounts are in the CRM currency and are not converted. Data synchronised from the customer\'s own systems.</p>')
    out.append(_source_line(d, "Integrations Center (CRM and analytics)"))
    return "".join(out)


# ------------------------------------------------------------------------------ SEO: backlinks
LINK_KIND = {"live": "pass", "missing": "broken", "broken": "broken", "unreachable": "unchecked"}


def backlinks_block(d: BookData) -> str:
    r = _r()
    m = mod(d, "backlinks")
    if not m:
        return _missing(d, "backlinks", "Backlink data", "Open Backlinks to collect the link profile; Dristik then verifies links itself.")
    sm = (m.get("summary") or {}).get("metrics") or {}
    vs = m.get("verified_states") or {}
    total_v = m.get("verified_total", 0)
    live = vs.get("live", 0)
    dec = m.get("decisions") or {}
    fmt = lambda v: f"{v:,}" if isinstance(v, int) else '<span class="muted">Not measured</span>'  # noqa: E731
    out = [r.kpis([
        ("Referring domains", fmt(sm.get("referring_domains")), "link index estimate (DataForSEO)"),
        ("Backlinks", fmt(sm.get("backlinks")), f"domain rank {sm.get('domain_rank') if sm.get('domain_rank') is not None else '—'} (0–1000, not Google's)"),
        ("Links verified by Dristik", f"{total_v:,}", f"{live:,} live · {vs.get('missing', 0):,} gone · {vs.get('broken', 0):,} page broken"),
        ("Disavow review", str(dec.get("reviewed", 0)), f"{dec.get('disavow', 0)} marked disavow · {dec.get('keep', 0)} keep"),
    ])]
    if total_v:
        out.append(_note(f"<b>{round(live / total_v * 100, 1)}% of the links Dristik checked are live.</b> The link index reports links it has seen; "
                         "Dristik fetched each linking page itself to confirm the link is still there."))
    rows = [r.tr(f'<span class="mono small">{r.esc(x.get("source_url"))}</span>', r.status(LINK_KIND.get(str(x.get("link_state")), "unchecked"),
                 str(x.get("link_state") or "—")), r.esc(x.get("anchor") or "—"),
                 "follow" if x.get("dofollow") else ("nofollow" if x.get("dofollow") == 0 else "—"), r.esc(str(x.get("last_verified") or "")[:10]))
            for x in (m.get("verified") or [])[:_lim(d, 12)]]
    if rows:
        out.append("<h4>Recently verified links</h4>" + r.table([("Linking page", "width:42%"), ("State", "width:12%"), ("Anchor", ""), ("Rel", "width:10%"),
                                                                ("Checked", "width:12%")], rows))
    out.append('<p class="small muted">Index figures are third-party estimates (EXTERNAL). Verified link states are MEASURED by Dristik and obey robots.txt; '
               'pages Dristik could not reach are reported as unreachable, never as lost links. Only cached index data is used in reports.</p>')
    out.append(_source_line(d, "Backlinks"))
    return "".join(out)


GEO_SECTIONS: List[tuple] = [
    ("Continuous AI visibility monitoring", ai_visibility_block),
    ("AI visibility by country & language", regional_block),
    ("How AI engines describe the brand (perception)", perception_block),
    ("Sources AI engines cite", sources_block),
    ("Agent Pages for AI crawlers", agent_pages_block),
    ("AI crawlers seen in your CDN logs", crawler_block),
    ("AI readiness of your pages", readiness_block),
    ("AI files: llms.txt & AI crawler policy", ai_files_block),
    ("GEO content & citation outreach", geo_studio_block),
]
SEO_SECTIONS: List[tuple] = [
    ("Backlinks: link index & Dristik-verified links", backlinks_block),
]
CRO_SECTIONS: List[tuple] = [
    ("Revenue attribution: AI referrals, leads & won deals", attribution_block),
]
AEO_SECTIONS: List[tuple] = [
    ("Multi-turn conversations & query fan-out", journeys_block),
    ("AI shopping surfaces & SKU visibility", shopping_block),
]


def numbered_sections(d: BookData, prefix: str, start: int, sections: List[tuple]) -> str:
    """For chapters with fixed numbering (no Subchapters helper): ``prefix.start``, ``prefix.start+1`` …"""
    if snap(d) is None:
        return ""
    return "".join(f"<h3>{prefix}.{start + i} {_r().esc(title)}</h3>" + _safe(fn, d) for i, (title, fn) in enumerate(sections))


def chapter_sections(d: BookData, S: Any, sections: List[tuple]) -> str:
    """Numbered subsections after the chapter's own; nothing at all when no project exists (one note instead)."""
    if snap(d) is None:
        return no_project_note(d)
    out = []
    for title, fn in sections:
        out.append(S.h(S.next_key(), title))
        out.append(_safe(fn, d))
    return "".join(out)


def _safe(fn: Callable[[BookData], str], d: BookData) -> str:
    try:
        return fn(d)
    except Exception as exc:  # noqa: BLE001 - a rendering problem in one section must not lose the book
        return _note(f"<b>This section could not be rendered.</b> {_r().esc(exc.__class__.__name__)}")


def entity_section(d: BookData) -> str:
    if snap(d) is None:
        return ""
    return _safe(brand_vault_block, d)
