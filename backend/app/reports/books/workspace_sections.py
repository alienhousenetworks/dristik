"""Audit-book sections for the continuous workspace modules (see ``workspace_intel``).

Placement follows the book's pillars:
* GEO chapter: AI visibility monitoring, AI perception, citation sources, Agent Pages.
* AEO chapter: conversations & query fan-out, AI shopping.
* Entity chapter: Brand Knowledge Vault (approved facts and how AI engines state them).

Rules shared with the rest of the book: a rate with no denominator prints "Not measured" (never 0%);
what a surface cannot observe prints "Unobservable"; a module that is not set up says so in one line.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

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


GEO_SECTIONS: List[tuple] = [
    ("Continuous AI visibility monitoring", ai_visibility_block),
    ("AI visibility by country & language", regional_block),
    ("How AI engines describe the brand (perception)", perception_block),
    ("Sources AI engines cite", sources_block),
    ("Agent Pages for AI crawlers", agent_pages_block),
    ("AI crawlers seen in your CDN logs", crawler_block),
]
AEO_SECTIONS: List[tuple] = [
    ("Multi-turn conversations & query fan-out", journeys_block),
    ("AI shopping surfaces & SKU visibility", shopping_block),
]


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
