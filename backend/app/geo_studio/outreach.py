"""Citation and PR outreach: discover → inspect → score → qualify → draft → approve → send → follow up → verify.

Prospect pipeline: DISCOVERED → QUALIFIED → DRAFTED → AWAITING_APPROVAL → APPROVED → SENT → RESPONDED → PUBLISHED,
plus REJECTED (not pursued) and CLOSED (finished without publication).

Every prospect keeps why it was selected (its evidence from AI answers, AI Overviews, monitoring and the backlink gap),
an eight-factor score where unmeasured factors are shown as unmeasured rather than guessed, and a contact history.
Nothing is sent without (1) an active written authorisation from the customer naming the sender, the reply-to address,
the outreach types and a daily limit, and (2) approval of that exact message. Messages only state approved brand facts;
the evidence checker and Brand FactCheck run on every draft. If SMTP is not configured nothing is marked as sent.
"""
from __future__ import annotations
from app.db.compat import connect as db_connect

import asyncio
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin, urlsplit

from app.geo_studio import evidence, research, store
from app.geo_studio.store import j, new_id, now

PROSPECT_STATUSES = ("DISCOVERED", "QUALIFIED", "DRAFTED", "AWAITING_APPROVAL", "APPROVED", "SENT", "RESPONDED", "PUBLISHED", "REJECTED", "CLOSED")
TYPES = {
    "correction_request": {"label": "Correction request", "goal": "Ask the publisher to correct inaccurate or outdated information about the brand, citing the approved fact."},
    "updated_information": {"label": "Updated information", "goal": "Offer current, verified information for a page that mentions the brand or its category."},
    "product_inclusion": {"label": "Product inclusion", "goal": "Ask to be considered for a comparison, list or review page, with verified product facts."},
    "expert_contribution": {"label": "Expert contribution", "goal": "Offer an expert quote or contribution on a topic the brand has verified expertise in."},
    "resource_recommendation": {"label": "Resource recommendation", "goal": "Suggest one of the brand's pages as a resource for an existing resource page."},
    "original_research_submission": {"label": "Original research submission", "goal": "Share the brand's own published research or data with a publisher covering the topic."},
}
FACTORS = [("topical_relevance", "Topical relevance", 0.20), ("domain_quality", "Domain quality", 0.12), ("competitor_citations", "Competitor citations", 0.18),
           ("customer_content_relevance", "Your content relevance", 0.12), ("editorial_suitability", "Editorial suitability", 0.13),
           ("contact_availability", "Contact availability", 0.10), ("evidence_strength", "Evidence strength", 0.15)]
KIND_RULES = [
    ("review", re.compile(r"review(s|ed)?\b|\brating(s)?\b|g2\.com|capterra|trustpilot|trustradius|getapp|softwareadvice", re.I)),
    ("comparison", re.compile(r"\bvs\.?\b|versus|\bcompar|alternatives?\b|\bbest\b|\btop \d+", re.I)),
    ("resource", re.compile(r"\bresources?\b|\btools?\b|\blinks\b|\bdirectory\b|\bguide to\b|\blist of\b|awesome-", re.I)),
    ("editorial", re.compile(r"\bnews\b|\bblog\b|\barticle\b|\bmagazine\b|\bjournal\b|\bpress\b|\btimes\b|\bpost\b|/20\d\d/", re.I)),
]
CHANNELS = {"FORUM", "SOCIAL", "VIDEO", "UGC", "COMMUNITY"}
EMAIL = re.compile(r"mailto:([A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,})", re.I)
CONTACT_LINK = re.compile(r"contact|write-for-us|contribute|submit|pitch|tips|editorial|advertise|about", re.I)


class Invalid(Exception):
    pass


# ------------------------------------------------------------------------------ helpers
def _prospect(org: str, pid: str, prid: str) -> Dict[str, Any]:
    p = store.one("SELECT * FROM gs_prospects WHERE org_id=? AND project_id=? AND prospect_id=?", (org, pid, prid),
                  ("factors_json", "reasons_json", "evidence_json", "contacts_json", "inspection_json", "verification_json"))
    if not p:
        raise KeyError(prid)
    return p


def _message(org: str, pid: str, mid: str) -> Dict[str, Any]:
    m = store.one("SELECT * FROM gs_messages WHERE org_id=? AND project_id=? AND message_id=?", (org, pid, mid),
                  ("evidence_json", "validation_json", "generation_json"))
    if not m:
        raise KeyError(mid)
    return m


def log(org: str, pid: str, prid: str, kind: str, summary: str, actor: str, detail: Optional[Dict[str, Any]] = None) -> None:
    store.insert("gs_contact_log", {"event_id": new_id("evt"), "org_id": org, "project_id": pid, "prospect_id": prid, "kind": kind,
                                    "summary": summary[:1000], "detail_json": j(detail or {}), "actor": actor, "at": now()})


def _set_status(org: str, pid: str, p: Dict[str, Any], to: str, actor: str, why: str = "") -> None:
    if p["status"] == to:
        return
    store.update("gs_prospects", "prospect_id", p["prospect_id"], {"status": to, "updated_at": now()})
    log(org, pid, p["prospect_id"], "status", f"{p['status']} → {to}" + (f": {why}" if why else ""), actor)
    p["status"] = to


def classify(domain: str, url: Optional[str], title: str, category: str, channel: bool) -> str:
    if channel or (category or "").upper() in CHANNELS:
        return "community"
    hay = " ".join(x for x in (domain, url or "", title or "") if x)
    for kind, rx in KIND_RULES:
        if rx.search(hay):
            return kind
    if (category or "").upper() in ("NEWS", "MEDIA", "PUBLISHER", "EDITORIAL"):
        return "editorial"
    if (category or "").upper() in ("INDUSTRY", "ASSOCIATION", "GOVERNMENT", "EDUCATION", "ACADEMIC"):
        return "industry"
    return "competitor_citer"


def _topic_terms(org: str, project: Dict[str, Any], extra: str = "") -> set:
    import sqlite3

    from app.workspace.store import get_registry

    t = research.terms(extra)
    c = db_connect(get_registry().db_path, timeout=15)
    try:
        for (txt,) in c.execute("SELECT prompt_text FROM project_prompts WHERE org_id=? AND project_id=? LIMIT 300", (org, project["project_id"])):
            t |= research.terms(txt)
        for (kw,) in c.execute("SELECT keyword FROM project_keywords WHERE org_id=? AND project_id=? LIMIT 300", (org, project["project_id"])):
            t |= research.terms(kw)
    except sqlite3.OperationalError:
        pass
    finally:
        c.close()
    return t


# ------------------------------------------------------------------------------ discovery and inspection
def discover(org: str, project: Dict[str, Any], actor: str, *, include_backlink_gap: bool = False) -> Dict[str, Any]:
    from app.workspace import pr_prospects

    pid = project["project_id"]
    found = pr_prospects.discover(org, project, include_backlink_gap=include_backlink_gap)
    added = updated = 0
    for p in found.get("prospects") or []:
        ev = p.get("evidence") or []
        url = next((e["url"] for e in ev if e.get("url")), None)
        kind = classify(p["domain"], url, "", p.get("source_category") or "", bool(p.get("channel")))
        reasons = [f"{e['detail']} (source: {e['source'].replace('_', ' ')})" for e in ev if e.get("detail")]
        extra = {k: p[k] for k in ("domain_rank", "spam_score") if p.get(k) is not None}
        disc = {"ai_citations": p["ai_citations"], "competitor_links": p["competitor_links"], "sources": p["sources"],
                "source_category": p.get("source_category"), "channel": bool(p.get("channel")), **extra}
        old = store.one("SELECT prospect_id, inspection_json FROM gs_prospects WHERE org_id=? AND project_id=? AND domain=?", (org, pid, p["domain"]))
        if old:
            store.update("gs_prospects", "prospect_id", old["prospect_id"], {"evidence_json": j(ev), "reasons_json": j(reasons),
                                                                              "factors_json": j({"discovery": disc}), "updated_at": now()})
            updated += 1
        else:
            prid = new_id("prs")
            store.insert("gs_prospects", {"prospect_id": prid, "org_id": org, "project_id": pid, "domain": p["domain"], "url": url, "kind": kind,
                                          "status": "DISCOVERED", "factors_json": j({"discovery": disc}), "reasons_json": j(reasons),
                                          "evidence_json": j(ev), "discovered_at": now(), "updated_at": now()})
            log(org, pid, prid, "discovered", f"Discovered from {', '.join(p['sources'])}", actor, {"evidence": ev})
            added += 1
    store.audit(org, pid, actor, "outreach.discovered", None, {"added": added, "updated": updated, "backlink_gap": include_backlink_gap})
    claims = _claims(org, pid)
    for r in store.select("SELECT prospect_id FROM gs_prospects WHERE org_id=? AND project_id=? AND status NOT IN ('REJECTED','CLOSED')", (org, pid)):
        rescore(org, project, r["prospect_id"], claims)
    return {"added": added, "updated": updated, "sources": found.get("sources"), "reason": found.get("reason"), "score_method": method()}


async def inspect(org: str, project: Dict[str, Any], prid: str, actor: str) -> Dict[str, Any]:
    """Fetch the prospect's page (SSRF-checked): title, byline, public contact routes, links and mentions."""
    from bs4 import BeautifulSoup

    from app.agent_pages.service import own_hosts
    from app.readiness.extract import extract
    from app.readiness.service import fetch_page
    from app.research.link_verifier import extract_links

    pid = project["project_id"]
    p = _prospect(org, pid, prid)
    url = p["url"] or f"https://{p['domain']}/"
    st, final, body, _h, _c, err = await fetch_page(url)
    if err or not st or st >= 400 or not body:
        insp = {"status": "unavailable", "url": url, "reason": err or f"HTTP {st}", "checked_at": now()}
        store.update("gs_prospects", "prospect_id", prid, {"inspection_json": j(insp), "updated_at": now()})
        log(org, pid, prid, "inspected", f"Page unavailable: {insp['reason']}", actor)
        return rescore(org, project, prid)
    doc = extract(body, final)
    soup = BeautifulSoup(body, "lxml")
    emails = sorted({m.lower() for m in EMAIL.findall(body)} - {""})[:10]
    contact_pages = []
    for a in soup.find_all("a", href=True):
        href, text = str(a["href"]), a.get_text(" ", strip=True)
        full = urljoin(final, href)
        if (urlsplit(full).hostname or "").removeprefix("www.").endswith(p["domain"]) and CONTACT_LINK.search(href + " " + text):
            contact_pages.append({"url": full.split("#")[0], "text": text[:80]})
    contact_pages = list({c["url"]: c for c in contact_pages}.values())[:8]
    links = []
    for h in sorted(own_hosts(project)):
        links += extract_links(body, final, h)
    rivals = [c["hostname"].lower().removeprefix("www.") for c in project.get("competitors") or []]
    rival_links = {r: len(extract_links(body, final, r)) for r in rivals}
    text = doc.get("main_text", "")
    from app.brand_vault.knowledge import knowledge

    k = await asyncio.to_thread(knowledge, org, pid, consumer="pr_outreach", actor=actor, query="", reference_limit=0, claim_limit=1)
    brand = ((k.get("profile") or {}).get("brand_name") or "").strip()
    mention = bool(brand) and re.search(r"(?<!\w)" + re.escape(brand) + r"(?!\w)", text, re.I) is not None
    insp = {"status": "ok", "url": final, "http_status": st, "title": doc.get("title"), "byline": doc.get("byline"), "dates": doc.get("dates"),
            "words": doc["stats"]["main_words"], "headings": [h["text"] for h in doc.get("headings") or []][:15],
            "terms": sorted(research.terms(" ".join([doc.get("title") or ""] + [h["text"] for h in doc.get("headings") or []])))[:80],
            "emails": emails, "contact_pages": contact_pages, "links_to_you": links[:20], "mentions_brand": mention,
            "competitor_links": {r: n for r, n in rival_links.items() if n}, "checked_at": now()}
    contacts = [{"email": e, "source": final, "basis": "Published on the prospect's page"} for e in emails]
    old = [c for c in p["contacts"] if c.get("basis", "").startswith("Added by")]
    title = doc.get("title") or p["title"]
    kind = classify(p["domain"], final, title or "", (p["factors"].get("discovery") or {}).get("source_category") or "",
                    bool((p["factors"].get("discovery") or {}).get("channel")))
    store.update("gs_prospects", "prospect_id", prid, {"inspection_json": j(insp), "contacts_json": j(contacts + old), "title": (title or "")[:300],
                                                       "kind": kind, "url": final, "updated_at": now()})
    log(org, pid, prid, "inspected", f"{len(emails)} public email(s), {len(contact_pages)} contact page(s), {len(links)} link(s) to you", actor)
    return rescore(org, project, prid)


def add_contact(org: str, pid: str, prid: str, actor: str, email: str, name: str = "", source: str = "") -> Dict[str, Any]:
    p = _prospect(org, pid, prid)
    email = (email or "").strip().lower()
    if not re.fullmatch(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}", email):
        raise Invalid("Enter a valid email address.")
    if not source.strip():
        raise Invalid("Say where this contact was published (a URL or source), so the contact is traceable.")
    contacts = [c for c in p["contacts"] if c.get("email") != email] + [{"email": email, "name": name[:120], "source": source[:300],
                                                                         "basis": f"Added by {actor}"}]
    store.update("gs_prospects", "prospect_id", prid, {"contacts_json": j(contacts), "updated_at": now()})
    log(org, pid, prid, "contact_added", f"Contact {email} added (source: {source[:120]})", actor)
    return _prospect(org, pid, prid)


# ------------------------------------------------------------------------------ scoring
def method() -> Dict[str, Any]:
    return {"factors": [{"key": k, "label": lbl, "weight": w} for k, lbl, w in FACTORS],
            "rule": "Weighted average over measured factors only; a factor with no data is shown as not measured and its weight is "
                    "redistributed. Outreach eligibility is a separate pass/fail check, not part of the score."}


def _claims(org: str, pid: str) -> List[Dict[str, Any]]:
    from app.brand_vault.knowledge import knowledge

    try:
        return knowledge(org, pid, consumer="pr_outreach", actor="system", query="", reference_limit=0, claim_limit=200)["claims"]
    except Exception:  # noqa: BLE001 - no approved profile means no claims
        return []


def rescore(org: str, project: Dict[str, Any], prid: str, claims: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    pid = project["project_id"]
    p = _prospect(org, pid, prid)
    d = p["factors"].get("discovery") or {}
    insp = p.get("inspection") or {}
    f: Dict[str, Dict[str, Any]] = {}
    topic = _topic_terms(org, project, p.get("our_url") or "")
    page_terms = set(insp.get("terms") or [])
    if insp.get("status") == "ok" and topic:
        ov = len(topic & page_terms)
        f["topical_relevance"] = {"score": min(100, ov * 15), "detail": f"{ov} of the page's title/heading terms match your tracked prompts and keywords"
                                  + (f" ({', '.join(sorted(topic & page_terms)[:6])})" if ov else "")}
    else:
        f["topical_relevance"] = {"score": None, "detail": "Inspect the page to measure relevance." if insp.get("status") != "ok" else "No tracked prompts or keywords."}
    if d.get("domain_rank") is not None:
        sc = min(100, round(float(d["domain_rank"]) / 10))
        if d.get("spam_score"):
            sc = max(0, sc - int(d["spam_score"]))
        f["domain_quality"] = {"score": sc, "detail": f"Domain rank {d['domain_rank']} (provider backlink data)" + (f", spam score {d['spam_score']}" if d.get("spam_score") else "")}
    else:
        f["domain_quality"] = {"score": None, "detail": "Not sourced: run discovery with the backlink gap to get provider domain rank."}
    ai, ln = int(d.get("ai_citations") or 0), int(d.get("competitor_links") or 0)
    rl = sum((insp.get("competitor_links") or {}).values())
    f["competitor_citations"] = {"score": min(100, ai * 20 + ln * 15 + rl * 10), "detail": f"Cited in {ai} AI answer(s) without you; links to {ln} competitor(s) in backlink data"
                                 + (f"; {rl} competitor link(s) on the page" if rl else "")}
    own = research._own_pages(org, project, " ".join(sorted(page_terms)) or p["domain"], "")  # noqa: SLF001
    if page_terms and own:
        best = own[0]
        f["customer_content_relevance"] = {"score": min(100, best.get("match", 1) * 20), "detail": f"Best matching page of yours: {best.get('url')}"}
    else:
        f["customer_content_relevance"] = {"score": None if not page_terms else 0,
                                           "detail": "Inspect the page first." if not page_terms else "None of your graded pages matches this topic."}
    kind_score = {"editorial": 85, "industry": 85, "comparison": 90, "review": 80, "resource": 80, "competitor_citer": 55, "community": 10}[p["kind"]]
    bonus = 10 if insp.get("byline") else 0
    f["editorial_suitability"] = {"score": min(100, kind_score + bonus), "detail": f"{p['kind'].replace('_', ' ')} site" + (", with a named author" if bonus else "")}
    if insp:
        sc = 100 if p["contacts"] else 55 if insp.get("contact_pages") else 0
        f["contact_availability"] = {"score": sc, "detail": f"{len(p['contacts'])} public email(s)" if p["contacts"] else
                                     ("A contact page, no public email" if sc else "No public contact found")}
    else:
        f["contact_availability"] = {"score": None, "detail": "Not inspected."}
    if claims is None:
        claims = _claims(org, pid)
    backed = [c for c in claims if c.get("evidence")]
    if page_terms:
        backed = [c for c in backed if research.terms(f"{c.get('subject', '')} {c.get('statement', '')}") & (page_terms | topic)]
    f["evidence_strength"] = ({"score": min(100, len(backed) * 20), "detail": f"{len(backed)} approved brand claim(s) with evidence relevant to this topic"}
                              if claims else {"score": 0, "detail": "No approved brand claims, so there is no verified information to offer."})
    measured = [(f[k]["score"], w) for k, _, w in FACTORS if f[k]["score"] is not None]
    total = round(sum(s * w for s, w in measured) / sum(w for _, w in measured), 1) if measured else None
    blockers = []
    if p["do_not_contact"]:
        blockers.append("Marked do not contact.")
    if p["kind"] == "community":
        blockers.append("Community, forum or social site: not an outreach target.")
    if not backed:
        blockers.append("No approved, evidenced brand facts to offer.")
    if insp and not p["contacts"] and not insp.get("contact_pages"):
        blockers.append("No public contact route.")
    if insp.get("links_to_you") and insp.get("mentions_brand"):
        blockers.append("Already links to and mentions you (use a correction or update request only if something is wrong).")
    elig = {"eligible": not blockers and bool(insp), "blockers": blockers if insp else blockers + ["Inspect the page before qualifying."]}
    reasons = list(p["reasons"] or [])
    store.update("gs_prospects", "prospect_id", prid, {"score": total, "factors_json": j({"discovery": d, "factors": f, "eligibility": elig}),
                                                       "reasons_json": j(reasons), "updated_at": now()})
    return _prospect(org, pid, prid)


def list_prospects(org: str, pid: str, *, status: Optional[str] = None, campaign_id: Optional[str] = None, kind: Optional[str] = None) -> List[Dict[str, Any]]:
    q, a = "SELECT * FROM gs_prospects WHERE org_id=? AND project_id=?", [org, pid]
    for col, v in (("status", status), ("campaign_id", campaign_id), ("kind", kind)):
        if v:
            q += f" AND {col}=?"
            a.append(v)
    return store.select(q + " ORDER BY COALESCE(score,-1) DESC, domain LIMIT 1000", a,
                        ("factors_json", "reasons_json", "evidence_json", "contacts_json", "inspection_json", "verification_json"))


def get_prospect(org: str, pid: str, prid: str) -> Dict[str, Any]:
    p = _prospect(org, pid, prid)
    p["messages"] = store.select("SELECT * FROM gs_messages WHERE prospect_id=? ORDER BY created_at DESC", (prid,), ("evidence_json", "validation_json", "generation_json"))
    p["history"] = history(org, pid, prid)
    return p


def history(org: str, pid: str, prid: str) -> List[Dict[str, Any]]:
    return store.select("SELECT * FROM gs_contact_log WHERE org_id=? AND project_id=? AND prospect_id=? ORDER BY at DESC, rowid DESC", (org, pid, prid), ("detail_json",))


def decide(org: str, project: Dict[str, Any], prid: str, actor: str, action: str, note: str = "", campaign_id: Optional[str] = None) -> Dict[str, Any]:
    pid = project["project_id"]
    p = rescore(org, project, prid)
    if action == "qualify":
        if p["status"] != "DISCOVERED":
            raise Invalid("Only discovered prospects can be qualified.")
        el = p["factors"]["eligibility"]
        if not el["eligible"]:
            raise Invalid("Not eligible: " + " ".join(el["blockers"]))
        if campaign_id:
            _campaign(org, pid, campaign_id)
            store.update("gs_prospects", "prospect_id", prid, {"campaign_id": campaign_id})
        why = f"score {p['score']}; " + "; ".join(p["reasons"][:3]) + (f"; {note}" if note else "")
        _set_status(org, pid, p, "QUALIFIED", actor, why)
    elif action == "reject":
        if p["status"] in ("SENT", "RESPONDED", "PUBLISHED"):
            raise Invalid("Close the prospect instead: outreach has already happened.")
        if len(note.strip()) < 3:
            raise Invalid("Say why it is rejected.")
        _set_status(org, pid, p, "REJECTED", actor, note)
    elif action == "close":
        _set_status(org, pid, p, "CLOSED", actor, note or "Closed")
        _cancel_pending(org, pid, prid, "prospect closed")
    elif action == "reopen":
        if p["status"] not in ("REJECTED", "CLOSED"):
            raise Invalid("Only rejected or closed prospects can be reopened.")
        _set_status(org, pid, p, "DISCOVERED", actor, note)
    elif action in ("do_not_contact", "allow_contact"):
        store.update("gs_prospects", "prospect_id", prid, {"do_not_contact": 1 if action == "do_not_contact" else 0, "updated_at": now()})
        log(org, pid, prid, action, note or action.replace("_", " "), actor)
        if action == "do_not_contact":
            _cancel_pending(org, pid, prid, "do not contact")
    elif action == "assign":
        if campaign_id:
            _campaign(org, pid, campaign_id)
        store.update("gs_prospects", "prospect_id", prid, {"campaign_id": campaign_id, "updated_at": now()})
        log(org, pid, prid, "assigned", f"Assigned to campaign {campaign_id}" if campaign_id else "Removed from campaign", actor)
    else:
        raise Invalid("Unknown action.")
    store.audit(org, pid, actor, f"outreach.prospect.{action}", prid, {"note": note[:300]})
    return get_prospect(org, pid, prid)


def _cancel_pending(org: str, pid: str, prid: str, why: str) -> None:
    store.update("gs_messages", "prospect_id", prid, {"status": "CANCELLED", "delivery_detail": f"Cancelled: {why}", "updated_at": now()},
                 "status IN ('DRAFTED','AWAITING_APPROVAL','APPROVED') AND org_id=? AND project_id=?", (org, pid))


# ------------------------------------------------------------------------------ campaigns
def _campaign(org: str, pid: str, cid: str) -> Dict[str, Any]:
    c = store.one("SELECT * FROM gs_campaigns WHERE org_id=? AND project_id=? AND campaign_id=?", (org, pid, cid))
    if not c:
        raise KeyError(cid)
    return c


def create_campaign(org: str, project: Dict[str, Any], actor: str, *, name: str, outreach_type: str, goal: str = "", our_url: str = "",
                    follow_up_days: int = 7, max_follow_ups: int = 1) -> Dict[str, Any]:
    from app.readiness.service import _is_own  # noqa: PLC2701

    if outreach_type not in TYPES:
        raise Invalid(f"Unknown outreach type. Choose one of: {', '.join(TYPES)}.")
    if not name.strip():
        raise Invalid("Name the campaign.")
    if our_url and not _is_own(project, our_url):
        raise Invalid("The page you are promoting must be on one of this project's domains.")
    if not 2 <= int(follow_up_days) <= 60 or not 0 <= int(max_follow_ups) <= 3:
        raise Invalid("Follow-ups: every 2–60 days, at most 3.")
    cid = new_id("cmp")
    store.insert("gs_campaigns", {"campaign_id": cid, "org_id": org, "project_id": project["project_id"], "name": name.strip()[:120], "goal": goal[:1000],
                                  "outreach_type": outreach_type, "our_url": our_url or None, "follow_up_days": int(follow_up_days),
                                  "max_follow_ups": int(max_follow_ups), "created_by": actor, "created_at": now()})
    store.audit(org, project["project_id"], actor, "outreach.campaign_created", cid, {"type": outreach_type})
    return campaign(org, project["project_id"], cid)


def close_campaign(org: str, pid: str, cid: str, actor: str, reason: str) -> Dict[str, Any]:
    _campaign(org, pid, cid)
    store.update("gs_campaigns", "campaign_id", cid, {"status": "closed", "closed_at": now(), "closed_reason": reason[:300]})
    for p in store.select("SELECT prospect_id FROM gs_prospects WHERE campaign_id=? AND status NOT IN ('PUBLISHED','REJECTED','CLOSED')", (cid,)):
        _cancel_pending(org, pid, p["prospect_id"], "campaign closed")
    store.audit(org, pid, actor, "outreach.campaign_closed", cid, {"reason": reason[:300]})
    return campaign(org, pid, cid)


def campaigns(org: str, pid: str) -> List[Dict[str, Any]]:
    return [campaign(org, pid, c["campaign_id"]) for c in store.select("SELECT campaign_id FROM gs_campaigns WHERE org_id=? AND project_id=? ORDER BY created_at DESC", (org, pid))]


def campaign(org: str, pid: str, cid: str) -> Dict[str, Any]:
    c = _campaign(org, pid, cid)
    c["type_label"] = TYPES[c["outreach_type"]]["label"]
    c["performance"] = performance(org, pid, cid)
    return c


def performance(org: str, pid: str, cid: Optional[str] = None) -> Dict[str, Any]:
    wc, a = ("AND campaign_id=?", [org, pid, cid]) if cid else ("", [org, pid])
    st = {r["status"]: r["n"] for r in store.select(f"SELECT status, COUNT(*) n FROM gs_prospects WHERE org_id=? AND project_id=? {wc} GROUP BY status", a)}
    msgs = store.select(f"SELECT status, delivery_status, kind FROM gs_messages WHERE org_id=? AND project_id=? {wc}", a)
    sent = [m for m in msgs if m["status"] == "SENT"]
    contacted = sum(st.get(s, 0) for s in ("SENT", "RESPONDED", "PUBLISHED")) + sum(1 for p in store.select(
        f"SELECT prospect_id FROM gs_prospects WHERE org_id=? AND project_id=? {wc} AND status='CLOSED' AND prospect_id IN "
        "(SELECT prospect_id FROM gs_messages WHERE status='SENT')", a))
    responded = sum(st.get(s, 0) for s in ("RESPONDED", "PUBLISHED"))
    ver = store.select(f"SELECT verification_json FROM gs_prospects WHERE org_id=? AND project_id=? {wc} AND status='PUBLISHED'", a, ("verification_json",))
    links = sum(1 for v in ver if (v.get("verification") or {}).get("links_to_you"))
    cites = sum(int((v.get("verification") or {}).get("ai_citations") or 0) for v in ver)
    return {"prospects": sum(st.values()), "by_status": st, "messages_sent": len(sent), "follow_ups_sent": sum(1 for m in sent if m["kind"] == "follow_up"),
            "delivery_not_configured": sum(1 for m in msgs if m["delivery_status"] == "not_configured"),
            "delivery_failed": sum(1 for m in msgs if m["delivery_status"] == "failed"), "contacted": contacted, "responded": responded,
            "response_rate": round(responded / contacted * 100, 1) if contacted else None, "published": st.get("PUBLISHED", 0),
            "verified_backlinks": links, "ai_citations_of_published": cites}


# ------------------------------------------------------------------------------ authorisation
def authorisation(org: str, pid: str) -> Optional[Dict[str, Any]]:
    return store.one("SELECT * FROM gs_authorisations WHERE org_id=? AND project_id=? AND revoked_at IS NULL ORDER BY authorised_at DESC", (org, pid),
                     ("outreach_types_json",))


def authorise(org: str, pid: str, actor: str, *, sender_name: str, reply_to: str, postal_address: str, outreach_types: List[str], daily_limit: int,
              statement: str) -> Dict[str, Any]:
    if not sender_name.strip() or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}", reply_to or ""):
        raise Invalid("Give the sender name and a valid reply-to email address.")
    bad = [t for t in outreach_types if t not in TYPES]
    if not outreach_types or bad:
        raise Invalid("Choose the outreach types you authorise.")
    if not 1 <= int(daily_limit) <= 200:
        raise Invalid("The daily limit must be between 1 and 200.")
    if len(statement.strip()) < 20:
        raise Invalid("Write the authorisation statement (at least 20 characters), e.g. who approves outreach on whose behalf.")
    for a in store.select("SELECT auth_id FROM gs_authorisations WHERE org_id=? AND project_id=? AND revoked_at IS NULL", (org, pid)):
        store.update("gs_authorisations", "auth_id", a["auth_id"], {"revoked_at": now(), "revoked_by": f"{actor} (superseded)"})
    aid = new_id("aut")
    store.insert("gs_authorisations", {"auth_id": aid, "org_id": org, "project_id": pid, "authorised_by": actor, "sender_name": sender_name.strip()[:120],
                                       "reply_to": reply_to.strip(), "postal_address": postal_address.strip()[:300], "outreach_types_json": j(outreach_types),
                                       "daily_limit": int(daily_limit), "statement": statement.strip()[:2000], "authorised_at": now()})
    store.audit(org, pid, actor, "outreach.authorised", aid, {"types": outreach_types, "daily_limit": int(daily_limit)})
    return authorisation(org, pid) or {}


def revoke(org: str, pid: str, actor: str) -> None:
    a = authorisation(org, pid)
    if not a:
        raise Invalid("There is no active authorisation.")
    store.update("gs_authorisations", "auth_id", a["auth_id"], {"revoked_at": now(), "revoked_by": actor})
    store.audit(org, pid, actor, "outreach.authorisation_revoked", a["auth_id"], {})


# ------------------------------------------------------------------------------ drafting and validation
DRAFTER = """You write short, honest outreach emails to publishers on behalf of a brand. Rules:
1. State facts about the brand ONLY from APPROVED BRAND CLAIMS, each followed by its marker [C:<claim_id>].
2. Refer to the publisher's page only as described in PROSPECT PAGE; cite it as [S1]. Our page is [S2].
3. Never invent statistics, quotes, testimonials, customers, awards, research or credentials. If something is needed
   that is not provided, write [VERIFY: what must be confirmed].
4. No flattery, no pressure, no false familiarity, no promises of payment or links in exchange.
5. 90-180 words. Plain text. First line: "Subject: <subject>". Then the body. No signature: it is added later."""


def _validate(org: str, project: Dict[str, Any], body: str, claims: List[Dict[str, Any]], sources: List[Dict[str, Any]]) -> Dict[str, Any]:
    from app.agent_pages.service import own_hosts
    from app.brand_vault import factcheck

    ev = evidence.check(body, claims=claims, sources=sources, own_hosts=own_hosts(project))
    plain = evidence.MARK.sub("", body)
    fc = [r for r in factcheck.check_text(org, project, plain) if r["status"] in ("CONTRADICTED", "OUTDATED")]
    spam = [w for w in ("guarantee", "act now", "limited time", "100% free", "click here", "risk-free", "paid link", "dofollow") if w in plain.lower()]
    problems = [f"“{r['text'][:140]}”: {'; '.join(r['problems']) or 'needs verification'}" for r in ev["statements"] if r["state"] != "supported"]
    problems += [f"Conflicts with approved brand facts: “{r['statement'][:140]}” — {r['explanation']}" for r in fc]
    problems += [f"Spam-trigger or link-scheme wording: {', '.join(spam)}"] if spam else []
    blocking = ev["status"] == "fail" or bool(fc) or bool(spam)
    return {"status": "fail" if blocking else ev["status"], "problems": problems, "evidence": ev["counts"], "checked_at": now(),
            "statements": [{"text": r["text"], "state": r["state"], "support": r["support"]} for r in ev["statements"]]}


async def _context(org: str, project: Dict[str, Any], p: Dict[str, Any], our_url: Optional[str], actor: str) -> Dict[str, Any]:
    from app.brand_vault.knowledge import knowledge

    insp = p.get("inspection") or {}
    query = " ".join((insp.get("terms") or [])[:30]) or p["domain"]
    k = await asyncio.to_thread(knowledge, org, project["project_id"], consumer="pr_outreach", actor=actor, query=query, reference_limit=4, claim_limit=25)
    sources = []
    if insp.get("status") == "ok":
        sources.append({"id": "S1", "kind": "prospect_page", "origin": "external", "url": insp["url"], "title": insp.get("title") or p["domain"],
                        "text": " ".join([insp.get("title") or ""] + (insp.get("headings") or []))})
    if our_url:
        page = await research._page(our_url)  # noqa: SLF001
        if page.get("status") == "ok":
            sources.append({"id": "S2", "kind": "our_page", "origin": "customer", "url": page["url"], "title": page.get("title") or our_url,
                            "text": page.get("text", "")[:20000]})
    return {"knowledge": k, "sources": sources}


async def draft(org: str, project: Dict[str, Any], prid: str, actor: str, *, outreach_type: str, our_url: str = "", model: str = "platform",
                instructions: str = "") -> Dict[str, Any]:
    from app.brand_vault.knowledge import prompt_block
    from app.readiness.service import _is_own  # noqa: PLC2701
    from app.workflows import llm

    pid = project["project_id"]
    p = _prospect(org, pid, prid)
    if p["status"] not in ("QUALIFIED", "DRAFTED", "AWAITING_APPROVAL", "APPROVED", "RESPONDED"):
        raise Invalid("Qualify the prospect before drafting outreach.")
    if p["do_not_contact"]:
        raise Invalid("This prospect is marked do not contact.")
    if outreach_type not in TYPES:
        raise Invalid("Unknown outreach type.")
    camp = _campaign(org, pid, p["campaign_id"]) if p["campaign_id"] else None
    our_url = our_url or (camp or {}).get("our_url") or p.get("our_url") or ""
    if our_url and not _is_own(project, our_url):
        raise Invalid("The page you are promoting must be on one of this project's domains.")
    ctx = await _context(org, project, p, our_url, actor)
    k = ctx["knowledge"]
    if not k.get("profile"):
        raise Invalid("Approve a brand profile in the Brand Knowledge Vault first: outreach may only use verified brand information.")
    insp = p.get("inspection") or {}
    user = "\n".join([f"OUTREACH TYPE: {TYPES[outreach_type]['label']} — {TYPES[outreach_type]['goal']}",
                      f"PROSPECT: {p['domain']} ({p['kind']})",
                      f"PROSPECT PAGE [S1]: {insp.get('title')} — {insp.get('url')}; headings: {'; '.join((insp.get('headings') or [])[:8])}",
                      f"WHY THIS PROSPECT: {'; '.join(p['reasons'][:4])}",
                      f"PAGE MENTIONS THE BRAND: {insp.get('mentions_brand')}; LINKS TO THE BRAND: {len(insp.get('links_to_you') or [])}",
                      f"OUR PAGE [S2]: {our_url}" if any(s['id'] == 'S2' for s in ctx['sources']) else "OUR PAGE: none",
                      f"CAMPAIGN GOAL: {(camp or {}).get('goal')}" if camp and camp.get("goal") else "",
                      f"EXTRA INSTRUCTIONS: {instructions[:1000]}" if instructions.strip() else ""])
    try:
        from app.data_platform.ai_ledger import ai_context

        with ai_context(org, feature="citation_outreach"):
            out = await llm.complete(org, model, DRAFTER + "\n\n" + prompt_block(k), user, max_tokens=700, timeout_s=90)
    except llm.ModelUnavailable as exc:
        raise Invalid(str(exc))
    except asyncio.TimeoutError:
        raise Invalid("The model did not answer in time.")
    text = (out["text"] or "").strip()
    m = re.match(r"(?is)\s*subject:\s*(.+?)\n+(.*)", text)
    subject, body = (m.group(1).strip(), m.group(2).strip()) if m else (f"About {insp.get('title') or p['domain']}", text)
    gen = {k2: out.get(k2) for k2 in ("model", "provider", "input_tokens", "output_tokens", "cost_usd")} | {"profile_version": k.get("profile_version"),
                                                                                                          "registry_hash": k.get("registry_hash")}
    return _save_message(org, project, p, actor, kind="initial", outreach_type=outreach_type, subject=subject, body=body, claims=k["claims"],
                         sources=ctx["sources"], generation=gen, campaign_id=p["campaign_id"])


def _save_message(org: str, project: Dict[str, Any], p: Dict[str, Any], actor: str, *, kind: str, outreach_type: str, subject: str, body: str,
                  claims: List[Dict[str, Any]], sources: List[Dict[str, Any]], generation: Dict[str, Any], campaign_id: Optional[str],
                  message_id: Optional[str] = None) -> Dict[str, Any]:
    pid = project["project_id"]
    val = _validate(org, project, body, claims, sources)
    status = "DRAFTED" if val["status"] == "fail" else "AWAITING_APPROVAL"
    to = p["contacts"][0]["email"] if p["contacts"] else None
    data = {"subject": subject[:200], "body": body[:6000], "evidence_json": j({"claims": [c["claim_id"] for c in claims], "sources": sources}),
            "validation_json": j(val), "status": status, "updated_at": now()}
    if message_id:
        store.update("gs_messages", "message_id", message_id, data)
        mid = message_id
    else:
        mid = new_id("msg")
        store.insert("gs_messages", {"message_id": mid, "org_id": org, "project_id": pid, "prospect_id": p["prospect_id"], "campaign_id": campaign_id,
                                     "kind": kind, "outreach_type": outreach_type, "generation_json": j(generation), "to_email": to, "created_by": actor,
                                     "created_at": now(), **data})
    if kind == "initial" and p["status"] in ("QUALIFIED", "DRAFTED", "AWAITING_APPROVAL", "APPROVED"):
        _set_status(org, pid, p, "AWAITING_APPROVAL" if status == "AWAITING_APPROVAL" else "DRAFTED", actor)
    log(org, pid, p["prospect_id"], "drafted", f"{kind.replace('_', ' ').title()} {'saved' if message_id else 'drafted'}: "
        f"{'awaiting approval' if status == 'AWAITING_APPROVAL' else 'needs changes — ' + '; '.join(val['problems'][:2])}", actor, {"message_id": mid})
    store.audit(org, pid, actor, "outreach.drafted", mid, {"status": status, "kind": kind})
    return _message(org, pid, mid)


def edit_message(org: str, project: Dict[str, Any], mid: str, actor: str, *, subject: str, body: str, to_email: Optional[str] = None) -> Dict[str, Any]:
    pid = project["project_id"]
    m = _message(org, pid, mid)
    if m["status"] not in ("DRAFTED", "AWAITING_APPROVAL", "APPROVED"):
        raise Invalid("Only unsent drafts can be edited.")
    p = _prospect(org, pid, m["prospect_id"])
    if to_email is not None:
        if to_email and to_email.lower() not in {c["email"] for c in p["contacts"]}:
            raise Invalid("The recipient must be one of the prospect's recorded contacts (add it with its source first).")
        store.update("gs_messages", "message_id", mid, {"to_email": to_email.lower() or None})
    from app.brand_vault.knowledge import knowledge

    k = knowledge(org, pid, consumer="pr_outreach", actor=actor, query="", reference_limit=0, claim_limit=200)
    store.update("gs_messages", "message_id", mid, {"approved_by": None, "approved_at": None})
    return _save_message(org, project, p, actor, kind=m["kind"], outreach_type=m["outreach_type"], subject=subject, body=body, claims=k["claims"],
                         sources=(m.get("evidence") or {}).get("sources") or [], generation=m.get("generation") or {}, campaign_id=m["campaign_id"], message_id=mid)


def decide_message(org: str, project: Dict[str, Any], mid: str, actor: str, action: str, note: str = "") -> Dict[str, Any]:
    pid = project["project_id"]
    m = _message(org, pid, mid)
    p = _prospect(org, pid, m["prospect_id"])
    if action == "approve":
        if m["status"] != "AWAITING_APPROVAL":
            raise Invalid("Only drafts awaiting approval can be approved.")
        if (m.get("validation") or {}).get("status") == "fail":
            raise Invalid("The draft fails validation; edit it first.")
        if not m["to_email"]:
            raise Invalid("Choose a recipient from the prospect's recorded contacts first.")
        if p["do_not_contact"]:
            raise Invalid("This prospect is marked do not contact.")
        store.update("gs_messages", "message_id", mid, {"status": "APPROVED", "approved_by": actor, "approved_at": now(), "updated_at": now()})
        if m["kind"] == "initial":
            _set_status(org, pid, p, "APPROVED", actor)
        log(org, pid, p["prospect_id"], "approved", f"Message approved by {actor}" + (f": {note}" if note else ""), actor, {"message_id": mid})
    elif action == "reject":
        if m["status"] not in ("DRAFTED", "AWAITING_APPROVAL", "APPROVED"):
            raise Invalid("Only unsent drafts can be rejected.")
        store.update("gs_messages", "message_id", mid, {"status": "REJECTED", "delivery_detail": note[:300], "updated_at": now()})
        if m["kind"] == "initial" and p["status"] in ("AWAITING_APPROVAL", "APPROVED", "DRAFTED"):
            _set_status(org, pid, p, "QUALIFIED", actor, f"draft rejected: {note}")
        log(org, pid, p["prospect_id"], "rejected", f"Message rejected by {actor}: {note}", actor, {"message_id": mid})
    else:
        raise Invalid("Unknown action.")
    store.audit(org, pid, actor, f"outreach.message.{action}", mid, {"note": note[:300]})
    return _message(org, pid, mid)


def approval_queue(org: str, pid: str) -> List[Dict[str, Any]]:
    rows = store.select("SELECT m.*, p.domain, p.score, p.kind prospect_kind FROM gs_messages m JOIN gs_prospects p ON p.prospect_id=m.prospect_id "
                        "WHERE m.org_id=? AND m.project_id=? AND m.status IN ('AWAITING_APPROVAL','APPROVED','DRAFTED') ORDER BY m.updated_at",
                        (org, pid), ("evidence_json", "validation_json", "generation_json"))
    return rows


# ------------------------------------------------------------------------------ sending
def _sent_today(org: str, pid: str) -> int:
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    r = store.one("SELECT COUNT(*) n FROM gs_messages WHERE org_id=? AND project_id=? AND status='SENT' AND sent_at>=?", (org, pid, day))
    return int((r or {}).get("n") or 0)


def send(org: str, project: Dict[str, Any], mid: str, actor: str) -> Dict[str, Any]:
    from app.core.notifications import notify

    pid = project["project_id"]
    m = _message(org, pid, mid)
    p = _prospect(org, pid, m["prospect_id"])
    if m["status"] != "APPROVED":
        raise Invalid("Only approved messages can be sent.")
    if p["do_not_contact"]:
        raise Invalid("This prospect is marked do not contact.")
    auth = authorisation(org, pid)
    if not auth:
        raise Invalid("External outreach needs an active authorisation from the customer. Record one under Campaign Manager → Authorisation.")
    if m["outreach_type"] not in auth["outreach_types"]:
        raise Invalid(f"The authorisation does not cover {TYPES[m['outreach_type']]['label'].lower()} outreach.")
    if _sent_today(org, pid) >= auth["daily_limit"]:
        raise Invalid(f"The authorised daily limit of {auth['daily_limit']} messages is reached.")
    if m["to_email"] not in {c["email"] for c in p["contacts"]}:
        raise Invalid("The recipient is no longer one of the prospect's recorded contacts.")
    body = evidence.MARK.sub("", m["body"])
    body = re.sub(r"[ \t]+([.,;:!?])", r"\1", body).strip()
    footer = f"\n\n{auth['sender_name']}\n" + (f"{auth['postal_address']}\n" if auth["postal_address"] else "") + \
             "\nIf you would rather not hear from us again, reply with “unsubscribe” and we will not contact you."
    if not store.update("gs_messages", "message_id", mid, {"status": "SENDING", "updated_at": now()}, "status='APPROVED'"):
        raise Invalid("This message is already being sent.")
    try:
        res = notify(subject=m["subject"], body=body + footer, to_email=m["to_email"], event="geo_outreach", reply_to=auth["reply_to"], sender_name=auth["sender_name"])
    except Exception:
        store.update("gs_messages", "message_id", mid, {"status": "APPROVED", "updated_at": now()}, "status='SENDING'")
        raise
    ds = res.get("delivery_status")
    upd: Dict[str, Any] = {"status": "APPROVED", "delivery_status": ds, "delivery_detail": str(res.get("detail") or "")[:300], "updated_at": now()}
    if ds == "sent":
        camp = _campaign(org, pid, m["campaign_id"]) if m["campaign_id"] else None
        upd.update({"status": "SENT", "sent_at": now(), "follow_up_at": now(datetime.now(timezone.utc) + timedelta(days=(camp or {}).get("follow_up_days") or 7))})
        if p["status"] in ("APPROVED", "AWAITING_APPROVAL", "DRAFTED", "QUALIFIED"):
            _set_status(org, pid, p, "SENT", actor)
    store.update("gs_messages", "message_id", mid, upd)
    log(org, pid, p["prospect_id"], "email", {"sent": f"Sent “{m['subject']}” to {m['to_email']}", "not_configured": "Not sent: email delivery (SMTP) is not configured",
                                               "failed": f"Delivery failed: {res.get('detail')}"}.get(ds, f"Delivery status {ds}"), actor,
        {"message_id": mid, "delivery_status": ds, "authorisation": auth["auth_id"]})
    store.audit(org, pid, actor, "outreach.sent", mid, {"delivery_status": ds, "to": m["to_email"], "auth_id": auth["auth_id"]})
    out = _message(org, pid, mid)
    if ds != "sent":
        raise Invalid({"not_configured": "Not sent: email delivery is not configured (set SMTP_HOST and SMTP_FROM). The message stays approved.",
                       "failed": f"Delivery failed ({res.get('detail')}). The message stays approved; you can retry."}.get(ds, f"Not sent ({ds})."))
    return out


def prepare_follow_ups() -> int:
    """Draft follow-ups that are due. They still need approval and sending; nothing is sent automatically."""
    n = 0
    for m in store.select("SELECT * FROM gs_messages WHERE status='SENT' AND follow_up_at IS NOT NULL AND follow_up_at <= ?", (now(),)):
        p = store.one("SELECT * FROM gs_prospects WHERE prospect_id=?", (m["prospect_id"],), ("contacts_json",))
        if not store.update("gs_messages", "message_id", m["message_id"], {"follow_up_at": None}, "follow_up_at IS NOT NULL"):
            continue  # another worker took it
        if not p or p["status"] != "SENT" or p["do_not_contact"]:
            continue
        camp = store.one("SELECT * FROM gs_campaigns WHERE campaign_id=?", (m["campaign_id"],)) if m["campaign_id"] else None
        if camp and camp["status"] != "open":
            continue
        done = store.one("SELECT COUNT(*) n FROM gs_messages WHERE prospect_id=? AND kind='follow_up' AND status NOT IN ('REJECTED','CANCELLED')", (p["prospect_id"],))
        if int(done["n"]) >= ((camp or {}).get("max_follow_ups") if camp else 1):
            continue
        body = (f"Following up on my note from {m['sent_at'][:10]} about “{m['subject']}”. If it is useful, I am happy to send the details again "
                "or answer any questions. If not, no reply is needed and I will not follow up further.")
        mid = new_id("msg")
        store.insert("gs_messages", {"message_id": mid, "org_id": m["org_id"], "project_id": m["project_id"], "prospect_id": p["prospect_id"],
                                     "campaign_id": m["campaign_id"], "kind": "follow_up", "outreach_type": m["outreach_type"], "subject": f"Re: {m['subject']}",
                                     "body": body, "evidence_json": j({"claims": [], "sources": [], "follows": m["message_id"]}),
                                     "validation_json": j({"status": "pass", "problems": [], "note": "Template follow-up: makes no factual claims."}),
                                     "generation_json": j({"template": "follow_up"}), "status": "AWAITING_APPROVAL", "to_email": m["to_email"],
                                     "created_by": "system", "created_at": now(), "updated_at": now()})
        log(m["org_id"], m["project_id"], p["prospect_id"], "follow_up_due", "Follow-up drafted; it needs approval before sending.", "system", {"message_id": mid})
        n += 1
    return n


def record_response(org: str, project: Dict[str, Any], prid: str, actor: str, *, outcome: str, summary: str) -> Dict[str, Any]:
    pid = project["project_id"]
    p = _prospect(org, pid, prid)
    if outcome not in ("positive", "negative", "question", "unsubscribe", "bounced"):
        raise Invalid("Outcome must be positive, negative, question, unsubscribe or bounced.")
    if p["status"] not in ("SENT", "RESPONDED", "PUBLISHED", "CLOSED"):
        raise Invalid("Record responses after outreach has been sent.")
    if not summary.strip():
        raise Invalid("Summarise the response.")
    log(org, pid, prid, "response", f"{outcome}: {summary[:500]}", actor, {"outcome": outcome})
    _cancel_pending(org, pid, prid, f"response recorded ({outcome})")
    store.update("gs_messages", "prospect_id", prid, {"follow_up_at": None}, "status='SENT'")
    if outcome == "unsubscribe":
        store.update("gs_prospects", "prospect_id", prid, {"do_not_contact": 1})
        _set_status(org, pid, p, "CLOSED", actor, "unsubscribed")
    elif outcome in ("negative", "bounced"):
        _set_status(org, pid, p, "CLOSED", actor, outcome)
    elif p["status"] == "SENT":
        _set_status(org, pid, p, "RESPONDED", actor, outcome)
    store.audit(org, pid, actor, "outreach.response", prid, {"outcome": outcome})
    return get_prospect(org, pid, prid)


async def verify_publication(org: str, project: Dict[str, Any], prid: str, actor: str, url: Optional[str] = None) -> Dict[str, Any]:
    """Is there a live page on the prospect's site that links to or mentions the brand, and do AI engines cite it?"""
    from app.agent_pages.service import own_hosts, url_key
    from app.brand_vault.knowledge import knowledge
    from app.readiness import service as rs
    from app.readiness.extract import extract
    from app.research.link_verifier import extract_links

    pid = project["project_id"]
    p = _prospect(org, pid, prid)
    url = (url or p["published_url"] or "").strip()
    if not url:
        raise Invalid("Give the URL where the publisher published.")
    try:
        url = rs._norm_url(url)  # noqa: SLF001
    except ValueError as exc:
        raise Invalid(str(exc))
    host = (urlsplit(url).hostname or "").lower().removeprefix("www.")
    if not (host == p["domain"] or host.endswith("." + p["domain"])):
        raise Invalid(f"The URL must be on {p['domain']}.")
    st, final, body, _h, _c, err = await rs.fetch_page(url)
    v: Dict[str, Any] = {"url": url, "checked_at": now()}
    if err or not st or st >= 400 or not body:
        v.update({"status": "unreachable", "detail": err or f"HTTP {st}"})
    else:
        links = []
        for h in sorted(own_hosts(project)):
            links += extract_links(body, final, h)
        text = extract(body, final).get("main_text", "")
        brand = ((knowledge(org, pid, consumer="pr_outreach", actor=actor, query="", reference_limit=0, claim_limit=1).get("profile") or {}).get("brand_name") or "")
        mention = bool(brand) and re.search(r"(?<!\w)" + re.escape(brand) + r"(?!\w)", text, re.I) is not None
        key = url_key(final).split("?")[0]
        runs = rs._runs(org, pid, since_days=180)  # noqa: SLF001
        cites = [r for r in runs if key in r.get("cited", [])]
        v.update({"status": "verified" if links or mention else "not_found", "http_status": st, "final_url": final,
                  "links_to_you": [{"url": x["url"], "anchor": x["anchor"], "dofollow": x["dofollow"]} for x in links[:20]], "mentions_brand": mention,
                  "ai_citations": len(cites), "ai_engines": sorted({r.get("engine_name") or r.get("engine_id") for r in cites}),
                  "detail": f"{len(links)} link(s) to you; brand {'mentioned' if mention else 'not mentioned'}; cited in {len(cites)} tracked AI answer(s)"})
    store.update("gs_prospects", "prospect_id", prid, {"published_url": url, "verification_json": j(v), "updated_at": now()})
    if v["status"] == "verified" and p["status"] in ("SENT", "RESPONDED", "CLOSED"):
        _set_status(org, pid, p, "PUBLISHED", actor, v["detail"])
    elif p["status"] == "PUBLISHED" and v["status"] != "verified":
        log(org, pid, prid, "verification_lost", f"Publication no longer verified: {v.get('detail')}", actor)
    log(org, pid, prid, "verified", f"{v['status']}: {v.get('detail')}", actor, v)
    store.audit(org, pid, actor, "outreach.publication_verified", prid, {"status": v["status"]})
    return get_prospect(org, pid, prid)


async def reverify_published(limit: int = 25) -> int:
    from app.workspace.store import get_registry

    cutoff = now(datetime.now(timezone.utc) - timedelta(days=7))
    rows = store.select("SELECT org_id, project_id, prospect_id FROM gs_prospects WHERE status='PUBLISHED' AND updated_at < ? LIMIT ?", (cutoff, limit))
    for r in rows:
        try:
            await verify_publication(r["org_id"], get_registry().get_project(r["org_id"], r["project_id"]), r["prospect_id"], "system")
        except Exception:  # noqa: BLE001 - one bad page must not stop the others
            store.update("gs_prospects", "prospect_id", r["prospect_id"], {"updated_at": now()})
    return len(rows)


def results(org: str, pid: str) -> Dict[str, Any]:
    rows = store.select("SELECT prospect_id, domain, kind, status, campaign_id, published_url, verification_json, score FROM gs_prospects "
                        "WHERE org_id=? AND project_id=? AND status IN ('SENT','RESPONDED','PUBLISHED','CLOSED') ORDER BY updated_at DESC", (org, pid),
                        ("verification_json",))
    return {"overall": performance(org, pid), "prospects": rows}
