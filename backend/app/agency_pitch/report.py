"""White-label pitch reports: evidence-labelled sections, a frozen snapshot, an expiring read-only link and a PDF.

A report is a snapshot taken when it is generated: the share link shows only that snapshot (no live data, no ids
of the agency's organisation or project). Every section and figure carries its evidence class so the reader can
tell what was measured, what was derived or estimated, and what was not available.
"""
from __future__ import annotations
from app.db.compat import connect as db_connect

import html
import secrets
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

from app.agency_pitch import policy, store
from app.agency_pitch.store import j, new_id, now, token_hash

CLASSES = {
    "MEASURED": "Measured — observed directly (live AI answers, crawled pages, graded pages).",
    "DERIVED": "Derived — calculated from measured data by a stated rule.",
    "ESTIMATED": "Estimated — modelled or third-party figures; directional, not exact.",
    "NOT_MEASURED": "Not available — the analysis was not run, not permitted, or returned no data.",
}
RENDER: Optional[Callable[[str], Any]] = None  # tests inject a PDF renderer


class Invalid(Exception):
    pass


def _sec(key: str, title: str, cls: str, *, reason: str = "", kpis: Optional[List[Dict[str, Any]]] = None, tables: Optional[List[Dict[str, Any]]] = None,
         findings: Optional[List[str]] = None, method: str = "", as_of: Optional[str] = None) -> Dict[str, Any]:
    return {"key": key, "title": title, "evidence_class": cls, "reason": reason, "kpis": kpis or [], "tables": tables or [], "findings": findings or [],
            "method": method, "as_of": as_of}


def _kpi(label: str, value: Any, unit: str = "", cls: str = "MEASURED", basis: str = "") -> Dict[str, Any]:
    return {"label": label, "value": value, "unit": unit, "evidence_class": cls if value is not None else "NOT_MEASURED", "basis": basis}


def _runs(p: Dict[str, Any]) -> List[Dict[str, Any]]:
    import json
    import sqlite3

    from app.workspace.store import get_registry

    c = db_connect(get_registry().db_path, timeout=15)
    c.row_factory = sqlite3.Row
    try:
        rows = c.execute("SELECT prompt_text, engine_id, engine_name, brand_mentioned, brand_cited, cited_urls_json, competitors_mentioned_json, observed_at "
                         "FROM project_prompt_runs WHERE org_id=? AND project_id=? AND is_live=1 AND (error IS NULL OR error='') ORDER BY observed_at DESC",
                         (p["org_id"], p["project_id"])).fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        c.close()
    out = []
    for r in rows:
        d = dict(r)
        for k in ("cited_urls_json", "competitors_mentioned_json"):
            try:
                d[k[:-5]] = json.loads(d.pop(k) or "[]")
            except ValueError:
                d[k[:-5]] = []
        out.append(d)
    return out


def _pct(a: int, n: int) -> Optional[float]:
    return round(a / n * 100, 1) if n else None


def _comp_names(r: Dict[str, Any]) -> List[str]:
    out = []
    for c in r.get("competitors_mentioned") or []:
        out.append(c.get("name") or c.get("hostname") if isinstance(c, dict) else str(c))
    return [x for x in out if x]


def _latest_audit(p: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    from app.workspace.connections import audits_for_hosts

    ids = set(p.get("analysis_ids") or [])
    return next((a for a in audits_for_hosts(p["org_id"], [p["website"]], limit=20)
                 if a["analysis_id"] in ids and str(a.get("status")).lower() == "completed"), None)


def build_sections(org: str, p: Dict[str, Any]) -> List[Dict[str, Any]]:
    caps = p["capabilities"]
    out: List[Dict[str, Any]] = []
    runs = _runs(p) if ("ai_visibility" in caps) else []
    n = len(runs)
    if "ai_visibility" in caps:
        if not runs:
            out.append(_sec("ai_visibility", "AI Visibility", "NOT_MEASURED", reason="The AI visibility analysis has not produced live answers yet."))
        else:
            by_engine: Dict[str, Dict[str, int]] = {}
            for r in runs:
                e = by_engine.setdefault(r["engine_name"] or r["engine_id"], {"answers": 0, "mentioned": 0, "cited": 0})
                e["answers"] += 1
                e["mentioned"] += r["brand_mentioned"]
                e["cited"] += r["brand_cited"]
            m = sum(r["brand_mentioned"] for r in runs)
            ci = sum(r["brand_cited"] for r in runs)
            prompts: Dict[str, Dict[str, Any]] = {}
            for r in runs:
                x = prompts.setdefault(r["prompt_text"], {"prompt": r["prompt_text"], "answers": 0, "mentioned": 0, "cited": 0})
                x["answers"] += 1
                x["mentioned"] += r["brand_mentioned"]
                x["cited"] += r["brand_cited"]
            out.append(_sec("ai_visibility", "AI Visibility", "MEASURED", as_of=runs[0]["observed_at"],
                            method=f"{n} live answers to {len(prompts)} buyer prompts on {len(by_engine)} AI engine(s). A mention is the brand name in "
                                   "the answer; a citation is a link to the prospect's site.",
                            kpis=[_kpi("Answers mentioning the brand", _pct(m, n), "%"), _kpi("Answers citing the website", _pct(ci, n), "%"),
                                  _kpi("Live answers analysed", n)],
                            tables=[{"title": "By AI engine", "columns": ["Engine", "Answers", "Mention rate %", "Citation rate %"],
                                     "rows": [[k, v["answers"], _pct(v["mentioned"], v["answers"]), _pct(v["cited"], v["answers"])] for k, v in by_engine.items()]},
                                    {"title": "By prompt", "columns": ["Prompt", "Answers", "Mentioned", "Cited"],
                                     "rows": [[x["prompt"], x["answers"], x["mentioned"], x["cited"]] for x in prompts.values()]}],
                            findings=[f"The brand is not mentioned in any answer on {k}." for k, v in by_engine.items() if v["answers"] and not v["mentioned"]]))
    if "competitor_visibility" in caps:
        if not runs:
            out.append(_sec("competitor_visibility", "Competitor Visibility", "NOT_MEASURED", reason="Needs live AI answers from the AI visibility analysis."))
        elif not p.get("competitors"):
            out.append(_sec("competitor_visibility", "Competitor Visibility", "NOT_MEASURED", reason="No competitors were set for this pitch."))
        else:
            cnt = Counter(c for r in runs for c in _comp_names(r))
            brand = sum(r["brand_mentioned"] for r in runs)
            total = brand + sum(cnt.values())
            rows = [[p["prospect_name"], brand, _pct(brand, n), _pct(brand, total)]] + [[k, v, _pct(v, n), _pct(v, total)] for k, v in cnt.most_common()]
            out.append(_sec("competitor_visibility", "Competitor Visibility", "MEASURED", as_of=runs[0]["observed_at"],
                            method="Counts of answers naming each company, in the same live answers. Share of mentions is each company's mentions over all mentions.",
                            kpis=[_kpi("Share of mentions (prospect)", _pct(brand, total), "%", "DERIVED", "brand mentions ÷ all company mentions")],
                            tables=[{"title": "Mentions in AI answers", "columns": ["Company", "Answers mentioning", "% of answers", "Share of mentions %"], "rows": rows}],
                            findings=[f"{k} is mentioned more often than {p['prospect_name']}." for k, v in cnt.items() if v > brand][:5]))
    audit = _latest_audit(p) if any(c in caps for c in ("seo_audit", "geo_audit", "website_intelligence")) else None
    for key, title, fields in (("seo_audit", "SEO Audit", [("Google search score", "score_google")]),
                               ("geo_audit", "GEO Audit", [("Site AI readiness (audit)", "score_ai_readiness"), ("AI visibility (audit)", "score_ai_visibility")]),
                               ("website_intelligence", "Website Intelligence", [("Overall score", "score_overall"), ("Human experience", "score_human"),
                                                                                 ("Pages crawled", "page_count")])):
        if key not in caps:
            continue
        if not audit:
            out.append(_sec(key, title, "NOT_MEASURED", reason="The website audit has not completed."))
            continue
        kp = [_kpi(lbl, audit.get(f), "" if f == "page_count" else "/100", "MEASURED", "computed from the audit crawl") for lbl, f in fields]
        cls = "MEASURED" if any(k["value"] is not None for k in kp) else "NOT_MEASURED"
        out.append(_sec(key, title, cls, as_of=audit.get("completed_at"), kpis=kp, reason="" if cls == "MEASURED" else "The audit produced no score for this area.",
                        method=f"Scores from a {audit.get('page_count') or '?'}-page crawl of {p['website']}; pages beyond the budget were not audited."))
    if "ai_readiness" in caps:
        from app.readiness import store as rd

        try:
            rows = rd.latest_per_url(org, p["project_id"], owner="own", limit=500)
        except Exception:  # noqa: BLE001
            rows = []
        scored = [r for r in rows if r.get("overall") is not None]
        if not scored:
            out.append(_sec("ai_readiness", "AI Readiness", "NOT_MEASURED", reason="No pages have been graded yet."))
        else:
            avg = round(sum(r["overall"] for r in scored) / len(scored), 1)
            worst = sorted(scored, key=lambda r: r["overall"])[:10]
            out.append(_sec("ai_readiness", "AI Readiness", "MEASURED", kpis=[_kpi("Average page AI readiness", avg, "/100"), _kpi("Pages graded", len(scored))],
                            tables=[{"title": "Pages needing the most work", "columns": ["Page", "AI readiness"], "rows": [[r["url"], r["overall"]] for r in worst]}],
                            method="Reproducible per-page grade of crawlability, parseability, structured data, token efficiency, trust and quotability. "
                                   "A readiness score, not a probability of being cited."))
    if "citation_opportunities" in caps:
        job = store.one("SELECT result_json, finished_at FROM ap_jobs WHERE pitch_id=? AND capability='citation_opportunities' AND status='succeeded' "
                        "ORDER BY finished_at DESC", (p["pitch_id"],))
        res = (job or {}).get("result") or {}
        if not res.get("prospects"):
            out.append(_sec("citation_opportunities", "Citation Opportunities", "NOT_MEASURED",
                            reason=res.get("reason") or "The citation opportunities analysis has not run or found no third-party sites."))
        else:
            out.append(_sec("citation_opportunities", "Citation Opportunities", "DERIVED", as_of=job["finished_at"],
                            method="Third-party sites cited in observed AI answers where the prospect is not; ranked by how often they are cited.",
                            tables=[{"title": "Sites AI engines cite instead of you", "columns": ["Site", "AI citations", "Why"],
                                     "rows": [[x["domain"], x["ai_citations"], "; ".join(x["evidence"])] for x in res["prospects"][:15]]}]))
    if "content_opportunities" in caps:
        gaps: Dict[str, Dict[str, Any]] = {}
        for r in runs:
            if r["brand_mentioned"] or r["brand_cited"]:
                continue
            g = gaps.setdefault(r["prompt_text"], {"answers": 0, "competitors": Counter(), "sources": Counter()})
            g["answers"] += 1
            g["competitors"].update(_comp_names(r))
            g["sources"].update((u.split("/")[2] if "://" in u else u) for u in r["cited_urls"][:5])
        if not runs:
            out.append(_sec("content_opportunities", "Content Opportunities", "NOT_MEASURED", reason="Needs live AI answers from the AI visibility analysis."))
        else:
            rows = [[k, v["answers"], ", ".join(c for c, _ in v["competitors"].most_common(3)) or "—", ", ".join(s for s, _ in v["sources"].most_common(3)) or "—"]
                    for k, v in sorted(gaps.items(), key=lambda kv: -kv[1]["answers"])]
            out.append(_sec("content_opportunities", "Content Opportunities", "DERIVED",
                            method="Buyer prompts whose answers never mention or cite the prospect, with who is mentioned and which sources are cited instead. "
                                   "Each is a page to create or improve.",
                            kpis=[_kpi("Prompts where the prospect is absent", len(gaps), "", "DERIVED", "from live answers")],
                            tables=[{"title": "Content gaps", "columns": ["Prompt", "Answers without you", "Who is mentioned", "Sources cited"], "rows": rows[:20]}]))
    return out


# ------------------------------------------------------------------------------ reports and links
def preview(org: str, pitch_id: str) -> Dict[str, Any]:
    from app.agency_pitch.service import _pitch, effective_branding

    p = _pitch(org, pitch_id)
    return {"sections": build_sections(org, p), "branding": effective_branding(org), "legend": CLASSES}


def create(org: str, pitch_id: str, actor: str, *, title: str, prospect_name: str = "", expires_days: int = 7,
           branding: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    from app.agency_pitch.service import _pitch, clean_branding, effective_branding

    p = _pitch(org, pitch_id)
    if p["status"] not in ("ACTIVE", "CONVERTED"):
        raise Invalid(f"Reports cannot be generated for a {p['status'].lower()} pitch workspace.")
    if p["status"] == "ACTIVE":
        try:
            policy.check(p, report=True, job=False)
        except policy.QuotaError as exc:
            raise Invalid(str(exc))
    if not (title or "").strip():
        raise Invalid("Give the report a title.")
    if not 1 <= int(expires_days) <= 30:
        raise Invalid("Report links can last 1–30 days.")
    brand = {**effective_branding(org), **clean_branding({k: v for k, v in (branding or {}).items() if v not in (None, "")})}
    exp = datetime.now(timezone.utc) + timedelta(days=int(expires_days))
    if p["status"] == "ACTIVE":
        exp = min(exp, datetime.fromisoformat(p["expires_at"]))  # links never outlive the pitch workspace
    token = secrets.token_urlsafe(24)
    try:
        from app.connectors import crypto_keyring

        enc = crypto_keyring.encrypt(token) if crypto_keyring.configured() else None
    except Exception:  # noqa: BLE001
        enc = None
    rid = new_id("rep")
    store.insert("ap_reports", {"report_id": rid, "pitch_id": pitch_id, "org_id": org, "title": title.strip()[:200],
                                "prospect_name": (prospect_name or p["prospect_name"]).strip()[:120], "branding_json": j(brand),
                                "sections_json": j(build_sections(org, p)), "token_hash": token_hash(token), "token_enc": enc, "expires_at": now(exp),
                                "created_by": actor, "created_at": now()})
    policy.record(p, "reports", 1, 0.0, None, "count")
    store.event(org, pitch_id, actor, "report.created", {"report_id": rid, "expires_at": now(exp)})
    out = get(org, pitch_id, rid)
    out["token"] = token
    return out


def get(org: str, pitch_id: str, rid: str) -> Dict[str, Any]:
    r = store.one("SELECT * FROM ap_reports WHERE org_id=? AND pitch_id=? AND report_id=?", (org, pitch_id, rid))
    if not r:
        raise KeyError(rid)
    token = None
    if r.get("token_enc"):
        try:
            from app.connectors import crypto_keyring

            token = crypto_keyring.decrypt(r["token_enc"])
        except Exception:  # noqa: BLE001
            token = None
    out = {k: v for k, v in r.items() if k not in ("token_hash", "token_enc")}
    out["token"] = token
    out["link_active"] = bool(r.get("token_hash")) and not r.get("revoked_at") and r["expires_at"] > now()
    out["legend"] = CLASSES
    return out


def revoke(org: str, pitch_id: str, rid: str, actor: str) -> Dict[str, Any]:
    if not store.update("ap_reports", "report_id", rid, {"revoked_at": now(), "revoked_reason": f"Revoked by {actor}."},
                        "org_id=? AND pitch_id=? AND revoked_at IS NULL", (org, pitch_id)):
        raise Invalid("The link is already revoked.")
    store.event(org, pitch_id, actor, "report.revoked", {"report_id": rid})
    return get(org, pitch_id, rid)


def rotate(org: str, pitch_id: str, rid: str, actor: str) -> Dict[str, Any]:
    from app.agency_pitch.service import _pitch

    p = _pitch(org, pitch_id)
    r = get(org, pitch_id, rid)
    if p["status"] not in ("ACTIVE", "CONVERTED") or r["expires_at"] <= now():
        raise Invalid("The report has expired; generate a new one.")
    token = secrets.token_urlsafe(24)
    try:
        from app.connectors import crypto_keyring

        enc = crypto_keyring.encrypt(token) if crypto_keyring.configured() else None
    except Exception:  # noqa: BLE001
        enc = None
    store.update("ap_reports", "report_id", rid, {"token_hash": token_hash(token), "token_enc": enc, "revoked_at": None, "revoked_reason": None})
    store.event(org, pitch_id, actor, "report.link_rotated", {"report_id": rid})
    out = get(org, pitch_id, rid)
    out["token"] = token
    return out


def public(token: str, *, count_view: bool = True) -> Dict[str, Any]:
    r = store.one("SELECT * FROM ap_reports WHERE token_hash=?", (token_hash(token),)) if token else None
    if not r:
        raise KeyError("report")
    if r.get("revoked_at"):
        raise PermissionError(r.get("revoked_reason") or "This report link was revoked.")
    if r["expires_at"] <= now():
        raise PermissionError("This report link has expired.")
    if count_view:
        with store.conn() as c:
            c.execute("UPDATE ap_reports SET views=views+1, last_viewed_at=? WHERE report_id=?", (now(), r["report_id"]))
    return {"title": r["title"], "prospect_name": r["prospect_name"], "branding": r["branding"], "sections": r["sections"], "legend": CLASSES,
            "generated_at": r["created_at"], "expires_at": r["expires_at"]}


def render_html(rep: Dict[str, Any]) -> str:
    b = rep["branding"] or {}
    e = html.escape
    color = b.get("primary_color") or "#0F766E"
    accent = b.get("accent_color") or "#F59E0B"
    badge = {"MEASURED": "#15803d", "DERIVED": "#1d4ed8", "ESTIMATED": "#b45309", "NOT_MEASURED": "#64748b"}
    parts = [f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{e(rep['title'])}</title><style>"
             f"body{{font-family:Helvetica,Arial,sans-serif;color:#0f172a;margin:32px}}h1{{color:{color};margin:0}}h2{{color:{color};border-bottom:2px solid {accent};"
             "padding-bottom:4px}table{border-collapse:collapse;width:100%;font-size:12px;margin:8px 0}td,th{border:1px solid #e2e8f0;padding:4px 6px;text-align:left}"
             ".b{display:inline-block;color:#fff;border-radius:3px;padding:1px 6px;font-size:10px}.k{display:inline-block;margin:4px 12px 4px 0}.m{color:#64748b;font-size:11px}"
             "</style></head><body>"]
    if b.get("logo_url"):
        parts.append(f"<img src='{e(b['logo_url'])}' alt='' style='max-height:48px'>")
    parts.append(f"<h1>{e(rep['title'])}</h1><p>Prepared for <strong>{e(rep['prospect_name'])}</strong>"
                 f"{' by ' + e(b['agency_name']) if b.get('agency_name') else ''} · {e(rep['generated_at'][:10])}</p>")
    parts.append("<p class='m'>" + " ".join(f"<span class='b' style='background:{badge[k]}'>{k.replace('_', ' ').title()}</span> {e(v)}" for k, v in rep["legend"].items()) + "</p>")
    for s in rep["sections"]:
        parts.append(f"<h2>{e(s['title'])} <span class='b' style='background:{badge.get(s['evidence_class'], '#64748b')}'>"
                     f"{e(s['evidence_class'].replace('_', ' ').title())}</span></h2>")
        if s.get("reason"):
            parts.append(f"<p class='m'>{e(s['reason'])}</p>")
        for k in s.get("kpis") or []:
            v = "n/a" if k["value"] is None else f"{k['value']}{k['unit']}"
            parts.append(f"<span class='k'><strong>{e(v)}</strong> {e(k['label'])} <span class='m'>({e(k['evidence_class'].replace('_', ' ').lower())})</span></span>")
        for t in s.get("tables") or []:
            parts.append(f"<p><strong>{e(t['title'])}</strong></p><table><tr>" + "".join(f"<th>{e(str(c))}</th>" for c in t["columns"]) + "</tr>"
                         + "".join("<tr>" + "".join(f"<td>{e('—' if c is None else str(c))}</td>" for c in row) + "</tr>" for row in t["rows"]) + "</table>")
        for f in s.get("findings") or []:
            parts.append(f"<p>• {e(f)}</p>")
        if s.get("method"):
            parts.append(f"<p class='m'>Method: {e(s['method'])}</p>")
    contact = " · ".join(e(x) for x in (b.get("contact_name"), b.get("contact_email"), b.get("contact_phone"), b.get("website")) if x)
    parts.append(f"<hr><p class='m'>{contact}</p><p class='m'>{e(b.get('footer_text') or '')}</p>")
    if not b.get("hide_platform_branding", True):
        parts.append("<p class='m'>Analysis by Dristik AI.</p>")
    parts.append(f"<p class='m'>This report is a snapshot from {e(rep['generated_at'][:10])}; the link expires {e(rep['expires_at'][:10])}.</p></body></html>")
    return "".join(parts)


async def pdf(rep: Dict[str, Any]) -> bytes:
    markup = render_html(rep)
    if RENDER is not None:
        return await RENDER(markup)
    from app.crawl.browser import BrowserRenderService

    out = await BrowserRenderService.render_pdf(markup, timeout_ms=60000)
    if not out:
        raise RuntimeError("PDF rendering is unavailable (headless browser not installed).")
    return out
