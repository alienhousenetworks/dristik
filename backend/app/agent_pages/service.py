"""Agent Pages lifecycle: compile → validate → review → publish → serve to verified AI crawlers → keep fresh.

Versions are immutable. Publishing, rolling back or withdrawing only changes which version a page points
to, so the edge (which caches bodies under their version id) never serves a withdrawn version: every bot
request first asks ``decide`` which version, if any, to serve, and that answer is never cached.

A page is served only when every condition holds; otherwise the edge falls back to the normal page:
delivery is on, the bot is identified, allowed and verified, the page is active, a version is
published, that version still matches what humans see (parity), and it was confirmed recently
(freshness).
"""
from __future__ import annotations

import asyncio
import base64
import difflib
import hashlib
import hmac
import json
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional, Set, Tuple
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit

import httpx

from app.agent_pages import bots, compiler, store

logger = logging.getLogger(__name__)
HUMAN_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36 DristikAgentPages/1.0"
MAX_BYTES = 5 * 1024 * 1024
MAX_PAGES = 500
FetchFn = Callable[[str], Awaitable[Tuple[int, str, str, Dict[str, str]]]]
STATUSES = ("pending_review", "failed_validation", "approved", "published", "superseded", "rolled_back", "withdrawn", "rejected")


class Conflict(Exception):
    """A state transition that is not allowed (mapped to HTTP 409)."""


class Forbidden(Exception):
    """An action this user may not take (mapped to HTTP 403)."""


# ------------------------------------------------------------------------------ URLs
_DROP_PARAMS = re.compile(r"^(utm_|gclid$|fbclid$|msclkid$|mc_|_ga$|ref$)", re.I)


def url_key(url: str) -> str:
    p = urlsplit(url.strip())
    host = (p.hostname or "").lower().removeprefix("www.")
    path = re.sub(r"/{2,}", "/", p.path or "/")
    if len(path) > 1:
        path = path.rstrip("/")
    q = sorted((k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not _DROP_PARAMS.match(k))
    return f"{host}{path}" + (f"?{urlencode(q)}" if q else "")


def own_hosts(project: Dict[str, Any]) -> Set[str]:
    hosts = {(d.get("hostname") or "").lower().removeprefix("www.") for d in project.get("domains") or []}
    if project.get("primary_domain"):
        hosts.add(project["primary_domain"].lower().removeprefix("www."))
    return {h for h in hosts if h}


def check_url(project: Dict[str, Any], url: str) -> str:
    url = (url or "").strip()
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    p = urlsplit(url)
    host = (p.hostname or "").lower().removeprefix("www.")
    if host not in own_hosts(project):
        raise ValueError(f"{host or 'That URL'} is not one of this project's domains.")
    return url.split("#")[0]


# ------------------------------------------------------------------------------ fetching
async def fetch(url: str, ua: str = HUMAN_UA, extra_headers: Optional[Dict[str, str]] = None) -> Tuple[int, str, str, Dict[str, str]]:
    from app.core.security.safe_http import safe_async_client
    from app.core.security.ssrf import is_safe_url

    headers = {"User-Agent": ua, "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5", **(extra_headers or {})}
    current = url
    async with safe_async_client(timeout=20, headers=headers, follow_redirects=False) as client:
        for _ in range(6):
            ok, why = await asyncio.to_thread(is_safe_url, current)
            if not ok:
                raise ValueError(f"Refused to fetch {current}: {why}")
            async with client.stream("GET", current) as r:
                if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                    current = urljoin(current, r.headers["location"])
                    continue
                body = b""
                async for chunk in r.aiter_bytes():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        break
                return r.status_code, str(r.url), body.decode(r.encoding or "utf-8", "replace"), {k.lower(): v for k, v in r.headers.items()}
    raise ValueError("Too many redirects.")


# ------------------------------------------------------------------------------ validation (safety and parity)
def validate(art: Dict[str, Any], project: Dict[str, Any], st: Dict[str, Any], *, http_status: int,
             headers: Dict[str, str], fact_issues: List[Dict[str, Any]]) -> Dict[str, Any]:
    ex, rep, tok = art["extraction"], art["report"], art["tokens"]
    checks: List[Dict[str, Any]] = []

    def add(code: str, label: str, status: str, detail: str) -> None:
        checks.append({"code": code, "label": label, "status": status, "detail": detail})

    add("source_ok", "Source page loads", "pass" if http_status == 200 else "fail", f"HTTP {http_status}.")
    final_host = (urlsplit(art["source_url"]).hostname or "").lower().removeprefix("www.")
    add("same_site", "Source stays on the project's domains", "pass" if final_host in own_hosts(project) else "fail",
        f"Final URL host: {final_host}.")
    robots = " ".join([ex.get("robots") or "", (headers.get("x-robots-tag") or "").lower()])
    blocked = [d for d in ("noindex", "none", "noai") if re.search(rf"\b{d}\b", robots)]
    add("indexable", "Page allows indexing", "fail" if blocked else "pass",
        f"robots directives: {', '.join(blocked)}." if blocked else "No noindex, none or noai directive.")
    words = art["metadata"]["word_count"]
    add("not_empty", "Agent Page has content", "pass" if words >= 20 else "fail", f"{words} words.")
    pres = tok["content_preservation_pct"]
    add("preservation", "Page text preserved", "pass" if pres >= st["min_preservation"] else "fail",
        f"{pres}% of the main content's words (excluding removed navigation and widgets) are in the Agent Page; minimum {st['min_preservation']}%.")
    added = art["added_words"]
    add("no_added_content", "No content that is not on the page", "pass" if added <= st["max_added_words"] else "fail",
        f"{added} words in the Agent Page body are not on the source page; maximum {st['max_added_words']}.")
    miss = rep["preserved"]["prices_missing"]
    add("prices_preserved", "Every price preserved", "fail" if miss else "pass", f"Missing: {', '.join(miss)}." if miss else
        f"{len(ex['prices'])} prices found and kept.")
    nums = rep["preserved"]["numbers_missing"]
    add("numbers_preserved", "Figures preserved", "warn" if nums else "pass", f"Not in the Agent Page: {', '.join(nums[:10])}." if nums else
        "Every figure in the main content is kept.")
    canon_host = (urlsplit(ex["canonical"]).hostname or "").lower().removeprefix("www.")
    add("canonical", "Canonical points to the same site", "pass" if canon_host in own_hosts(project) else "fail", f"Canonical: {ex['canonical']}.")
    bad = [x for x in art["jsonld"]["source"] if isinstance(x, dict) and "_unparsed" in x]
    add("structured_data", "Structured data parses", "warn" if bad else "pass", f"{len(bad)} JSON-LD blocks could not be parsed (kept out)." if bad
        else f"{len(art['jsonld']['source'])} blocks parsed.")
    add("brand_facts", "Consistent with approved brand facts", "review" if fact_issues else "pass",
        f"{len(fact_issues)} statements contradict or are older than the Brand Knowledge Vault." if fact_issues else
        "No statement contradicts the approved Brand Knowledge Vault (or no vault is set up).")
    status = "failed" if any(c["status"] == "fail" for c in checks) else "needs_review" if any(c["status"] in ("review", "warn") for c in checks) else "passed"
    return {"status": status, "checks": checks, "fact_issues": fact_issues, "checked_at": store.now()}


def _fact_issues(org: str, project: Dict[str, Any], text: str) -> List[Dict[str, Any]]:
    try:
        from app.brand_vault import factcheck

        return [{"statement": r.get("statement"), "status": r["status"], "explanation": r.get("explanation")}
                for r in factcheck.check_text(org, project, text[:20000]) if r.get("status") in ("CONTRADICTED", "OUTDATED")]
    except Exception:  # noqa: BLE001 - the vault is optional
        return []


def _brand_profile(org: str, pid: str) -> Optional[Dict[str, Any]]:
    try:
        from app.brand_vault.profile import approved_data

        return approved_data(org, pid)
    except Exception:  # noqa: BLE001
        return None


# ------------------------------------------------------------------------------ pages
def add_pages(org: str, project: Dict[str, Any], urls: List[str], actor: str) -> Dict[str, Any]:
    pid = project["project_id"]
    st = store.settings(org, pid)
    have = len(store.pages(org, pid))
    added, skipped = [], []
    for raw in urls:
        try:
            u = check_url(project, raw)
        except ValueError as exc:
            skipped.append({"url": raw, "reason": str(exc)})
            continue
        if store.page_by_key(org, pid, url_key(u)):
            skipped.append({"url": raw, "reason": "Already added."})
            continue
        if have + len(added) >= MAX_PAGES:
            skipped.append({"url": raw, "reason": f"A project can have at most {MAX_PAGES} Agent Pages."})
            continue
        added.append(store.add_page(org, pid, u, url_key(u), int(st["check_interval_hours"]), actor))
    return {"added": added, "skipped": skipped}


SEVERITY_WEIGHT = {"critical": 10, "high": 6, "medium": 3, "low": 1, "info": 0}


def _latest_audit(org: str, project: Dict[str, Any]) -> Optional[str]:
    from app.workspace.connections import audits_for_hosts

    done = [r for r in audits_for_hosts(org, sorted(own_hosts(project)), limit=10, project_id=project.get("project_id")) if str(r.get("status") or "").lower() == "completed"]
    return done[0]["analysis_id"] if done else None


def page_intelligence(org: str, project: Dict[str, Any]) -> Dict[str, Any]:
    """Audit findings per page (url_key) from the latest completed audit of the project's domains, plus crawled pages."""
    out: Dict[str, Any] = {"analysis_id": None, "by_url": {}, "pages": []}
    try:
        aid = _latest_audit(org, project)
        if not aid:
            return out
        out["analysis_id"] = aid
        from app.orchestration.orchestrator import orchestrator
        from app.workspace.competitive import _load_report

        for pg in orchestrator.repository.load_crawl_pages(aid):
            out["pages"].append({"url": getattr(pg, "final_url", None) or getattr(pg, "url", None), "title": getattr(pg, "title", None),
                                 "status": getattr(pg, "status_code", None), "word_count": getattr(pg, "word_count", None)})
        for f in (_load_report(org, aid) or {}).get("findings") or []:
            if str(f.get("status") or "OPEN").upper() in ("RESOLVED", "DISMISSED", "FALSE_POSITIVE"):
                continue
            sev = str(f.get("severity") or "medium").lower()
            slim = {"title": f.get("title") or f.get("rule_id") or "Finding", "severity": sev, "category": f.get("category"),
                    "pillar": f.get("pillar"), "rule_id": f.get("rule_id"), "recommendation": (f.get("recommendation_text") or "")[:400]}
            for u in f.get("affected_urls") or []:
                try:
                    out["by_url"].setdefault(url_key(u), []).append(slim)
                except Exception:  # noqa: BLE001
                    continue
    except Exception:  # noqa: BLE001 - no audit yet: the customer adds URLs by hand
        pass
    return out


def _weakness(findings: List[Dict[str, Any]]) -> int:
    return sum(SEVERITY_WEIGHT.get(f.get("severity") or "medium", 3) for f in findings)


def audit_findings(org: str, project: Dict[str, Any], url: str, intel: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    intel = intel or page_intelligence(org, project)
    fs = sorted(intel["by_url"].get(url_key(url), []), key=lambda f: -SEVERITY_WEIGHT.get(f["severity"], 3))
    return {"analysis_id": intel["analysis_id"], "findings": fs, "weakness": _weakness(fs)}


def candidates(org: str, project: Dict[str, Any], limit: int = 100) -> List[Dict[str, Any]]:
    """Pages from the latest crawl that are not Agent Pages yet, weakest first (by the audit's open findings on each page)."""
    pid = project["project_id"]
    have = {p["url_key"] for p in store.pages(org, pid)}
    intel = page_intelligence(org, project)
    out = []
    for p in intel["pages"]:
        u = p.get("url")
        if u and p.get("status") in (None, 200) and url_key(u) not in have:
            have.add(url_key(u))
            fs = intel["by_url"].get(url_key(u), [])
            out.append({"url": u, "title": p.get("title"), "word_count": p.get("word_count"), "findings": len(fs),
                        "weakness": _weakness(fs), "top_issues": [f["title"] for f in sorted(fs, key=lambda f: -SEVERITY_WEIGHT.get(f["severity"], 3))[:3]],
                        "audit_analysis_id": intel["analysis_id"]})
    out.sort(key=lambda c: -c["weakness"])
    return out[:limit]


# ------------------------------------------------------------------------------ compile
async def compile_page(org: str, project: Dict[str, Any], page_id: str, *, actor: str, origin: str = "manual",
                       options: Optional[Set[str]] = None, fetch_fn: Optional[FetchFn] = None,
                       base_version_id: Optional[str] = None) -> Dict[str, Any]:
    pid = project["project_id"]
    page = store.get_page(org, pid, page_id)
    if not page:
        raise KeyError(page_id)
    st = store.settings(org, pid)
    try:
        code, final, html, headers = await (fetch_fn or fetch)(page["url"])
    except Exception as exc:  # noqa: BLE001
        store.update_page(org, pid, page_id, last_checked_at=store.now(), source_status=0)
        store.add_event(org, pid, page_id, "source_unreachable", {"error": str(exc)[:300]})
        raise ValueError(f"Could not fetch {page['url']}: {exc}")
    art = compiler.compile_page(html, page["url"], final_url=final, status_code=code, project=project,
                                brand_profile=_brand_profile(org, pid) if options and "add_publisher_from_vault" in options else None,
                                options=options)
    facts = _fact_issues(org, project, art["main_text"])
    val = validate(art, project, st, http_status=code, headers=headers, fact_issues=facts)
    prev = store.get_version(org, pid, page["latest_version_id"]) if page.get("latest_version_id") else None
    v = store.insert_version(org, pid, page_id, {
        "origin": origin, "status": "failed_validation" if val["status"] == "failed" else "pending_review",
        "source_url": art["source_url"], "source_html_sha256": art["source_html_sha256"], "content_hash": art["content_hash"],
        "artifact_hash": art["artifact_hash"], "clean_html": art["clean_html"], "markdown": art["markdown"], "jsonld": art["jsonld"],
        "metadata": art["metadata"], "extraction": art["extraction"], "report": art["report"], "tokens": art["tokens"],
        "validation": val, "parity": {"status": "match", "checked_at": store.now(), "detail": "Compiled from the page humans see."},
        "issues": compiler.page_issues(art), "proposal": {"options": sorted(options or [])} if options else None,
        "fact_review": {"issues": facts} if facts else None,
        "base_version_id": base_version_id or (prev["version_id"] if prev else None)}, actor)
    store.update_page(org, pid, page_id, latest_version_id=v["version_id"], source_status=code, source_final_url=final,
                      source_hash=art["content_hash"], last_checked_at=store.now(),
                      **({"last_changed_at": store.now()} if not prev or prev["content_hash"] != art["content_hash"] else {}))
    store.add_event(org, pid, page_id, "compiled", {"version_id": v["version_id"], "version_no": v["version_no"], "origin": origin,
                                                     "validation": val["status"]})
    return v


def recommendations(version: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Issues that a compiler option fixes in the Agent Page (never on the live page)."""
    applied = set(((version.get("proposal") or {}).get("options")) or [])
    return [{**i, "option": i["fix"], "option_label": compiler.OPTIONS[i["fix"]], "applied": i["fix"] in applied}
            for i in version.get("issues") or [] if i.get("fix")]


# ------------------------------------------------------------------------------ review / publish
def _version(org: str, pid: str, vid: str) -> Dict[str, Any]:
    v = store.get_version(org, pid, vid)
    if not v:
        raise KeyError(vid)
    return v


def approve(org: str, pid: str, vid: str, actor: str, note: Optional[str] = None, *, system: bool = False) -> Dict[str, Any]:
    v = _version(org, pid, vid)
    if v["status"] == "failed_validation":
        raise Conflict("This version failed a safety check and cannot be approved. Fix the page or the settings and recompile.")
    if v["status"] != "pending_review":
        raise Conflict(f"Only versions waiting for review can be approved (this one is {v['status']}).")
    st = store.settings(org, pid)
    if not system and st.get("require_separate_approver") and v["created_by"] == actor:
        raise Forbidden("This project requires a different person to approve than the one who compiled the version.")
    if (v.get("validation") or {}).get("fact_issues") and not system and not (note or "").strip():
        raise Conflict("This version has statements that conflict with the Brand Knowledge Vault. Add a review note to approve it anyway.")
    store.update_version(org, pid, vid, status="approved", approved_by=actor, approved_at=store.now(), review_note=note)
    store.add_event(org, pid, v["page_id"], "approved", {"version_id": vid, "by": actor, "note": note})
    return _version(org, pid, vid)


def reject(org: str, pid: str, vid: str, actor: str, note: Optional[str]) -> Dict[str, Any]:
    v = _version(org, pid, vid)
    if v["status"] not in ("pending_review", "approved", "failed_validation"):
        raise Conflict(f"A {v['status']} version cannot be rejected.")
    store.update_version(org, pid, vid, status="rejected", review_note=note, approved_by=actor, approved_at=store.now())
    store.add_event(org, pid, v["page_id"], "rejected", {"version_id": vid, "by": actor, "note": note})
    return _version(org, pid, vid)


def _point(org: str, pid: str, page: Dict[str, Any], vid: Optional[str], action: str, actor: str, detail: Dict[str, Any]) -> Dict[str, Any]:
    st = store.settings(org, pid)
    old = page.get("deployed_version_id")
    store.update_page(org, pid, page["page_id"], deployed_version_id=vid)
    return store.add_deployment(org, pid, page["page_id"], vid, action, st.get("platform") or "unconfigured", "completed",
                                {"previous_version_id": old, **detail}, actor)


def publish(org: str, pid: str, vid: str, actor: str) -> Dict[str, Any]:
    v = _version(org, pid, vid)
    if v["status"] != "approved":
        raise Conflict(f"Only approved versions can be published (this one is {v['status']}).")
    page = store.get_page(org, pid, v["page_id"])
    if page.get("latest_version_id") != vid and page.get("source_hash") != v["content_hash"]:
        raise Conflict("The page has changed since this version was compiled. Publish the newer version, or recompile.")
    if page.get("deployed_version_id"):
        store.update_version(org, pid, page["deployed_version_id"], status="superseded")
    store.update_version(org, pid, vid, status="published", published_at=store.now())
    dep = _point(org, pid, page, vid, "publish", actor, {"version_no": v["version_no"]})
    store.add_event(org, pid, page["page_id"], "published", {"version_id": vid, "version_no": v["version_no"], "by": actor})
    return dep


def rollback(org: str, pid: str, page_id: str, vid: str, actor: str) -> Dict[str, Any]:
    page = store.get_page(org, pid, page_id)
    if not page:
        raise KeyError(page_id)
    v = _version(org, pid, vid)
    if v["page_id"] != page_id:
        raise KeyError(vid)
    if not v.get("published_at") or v["status"] == "failed_validation":
        raise Conflict("You can only roll back to a version that was published before.")
    if vid == page.get("deployed_version_id"):
        raise Conflict("That version is already live.")
    if page.get("deployed_version_id"):
        store.update_version(org, pid, page["deployed_version_id"], status="rolled_back")
    store.update_version(org, pid, vid, status="published")
    warn = None if v["content_hash"] == page.get("source_hash") else "This version no longer matches the live page, so it will not be served until the page matches again (parity)."
    dep = _point(org, pid, page, vid, "rollback", actor, {"version_no": v["version_no"], "warning": warn})
    store.add_event(org, pid, page_id, "rolled_back", {"version_id": vid, "by": actor})
    return dep


def withdraw(org: str, pid: str, page_id: str, actor: str, reason: Optional[str] = None) -> Dict[str, Any]:
    page = store.get_page(org, pid, page_id)
    if not page:
        raise KeyError(page_id)
    if not page.get("deployed_version_id"):
        raise Conflict("Nothing is published for this page.")
    store.update_version(org, pid, page["deployed_version_id"], status="withdrawn")
    dep = _point(org, pid, page, None, "withdraw", actor, {"reason": reason})
    store.add_event(org, pid, page_id, "withdrawn", {"by": actor, "reason": reason})
    return dep


def set_page_status(org: str, pid: str, page_id: str, status: str, actor: str) -> Dict[str, Any]:
    if status not in ("active", "paused"):
        raise ValueError("status must be active or paused.")
    if not store.get_page(org, pid, page_id):
        raise KeyError(page_id)
    store.update_page(org, pid, page_id, status=status)
    store.add_event(org, pid, page_id, f"page_{status}", {"by": actor})
    return store.get_page(org, pid, page_id)


def diff(org: str, pid: str, a: str, b: str) -> Dict[str, Any]:
    va, vb = _version(org, pid, a), _version(org, pid, b)
    lines = list(difflib.unified_diff(va["markdown"].splitlines(), vb["markdown"].splitlines(),
                                      f"v{va['version_no']}", f"v{vb['version_no']}", lineterm="", n=2))
    added = sum(1 for l in lines if l.startswith("+") and not l.startswith("+++"))
    removed = sum(1 for l in lines if l.startswith("-") and not l.startswith("---"))
    return {"from": {"version_id": a, "version_no": va["version_no"]}, "to": {"version_id": b, "version_no": vb["version_no"]},
            "lines_added": added, "lines_removed": removed, "diff": "\n".join(lines[:4000]),
            "tokens": {"from": va["tokens"].get("markdown"), "to": vb["tokens"].get("markdown")}}


# ------------------------------------------------------------------------------ automatic updates
async def check_page(org: str, project: Dict[str, Any], page_id: str, *, fetch_fn: Optional[FetchFn] = None,
                     actor: str = "system:auto-update") -> Dict[str, Any]:
    """Fetch the page as a human sees it; record changes; recompile (and publish, if allowed) when it changed."""
    pid = project["project_id"]
    page = store.get_page(org, pid, page_id)
    if not page:
        raise KeyError(page_id)
    st = store.settings(org, pid)
    try:
        code, final, html, headers = await (fetch_fn or fetch)(page["url"])
    except Exception as exc:  # noqa: BLE001
        store.update_page(org, pid, page_id, last_checked_at=store.now(), source_status=0)
        store.add_event(org, pid, page_id, "source_unreachable", {"error": str(exc)[:300]})
        return {"page_id": page_id, "result": "unreachable"}
    leaked = headers.get("x-agent-page")
    if code != 200:
        kind = "source_gone" if code in (404, 410) else "source_error"
        store.update_page(org, pid, page_id, last_checked_at=store.now(), source_status=code, source_final_url=final)
        store.add_event(org, pid, page_id, kind, {"http_status": code})
        return {"page_id": page_id, "result": kind, "http_status": code}
    if url_key(final) != url_key(page.get("source_final_url") or page["url"]):
        store.add_event(org, pid, page_id, "redirected", {"from": page.get("source_final_url") or page["url"], "to": final})
    art = compiler.compile_page(html, page["url"], final_url=final, status_code=code, project=project)
    if leaked:
        store.add_event(org, pid, page_id, "parity_leak", {"detail": "A request with a browser user agent received an Agent Page.", "version": leaked})
    was_restored = page.get("source_status") not in (None, 200)
    if was_restored:
        store.add_event(org, pid, page_id, "source_restored", {"http_status": code})
    if art["content_hash"] == page.get("source_hash"):
        store.update_page(org, pid, page_id, last_checked_at=store.now(), source_status=code, source_final_url=final)
        if page.get("deployed_version_id"):
            store.update_version(org, pid, page["deployed_version_id"],
                                 parity_json={"status": "match", "checked_at": store.now(), "detail": "Live page unchanged since compile."})
        return {"page_id": page_id, "result": "unchanged"}
    old_text = ""
    if page.get("latest_version_id"):
        lv = store.get_version(org, pid, page["latest_version_id"])
        old_text = (lv or {}).get("markdown") or ""
    ratio = round(difflib.SequenceMatcher(None, old_text[:20000], art["markdown"][:20000]).ratio(), 3) if old_text else 0.0
    store.update_page(org, pid, page_id, source_hash=art["content_hash"], last_changed_at=store.now())
    store.add_event(org, pid, page_id, "source_changed", {"old_hash": page.get("source_hash"), "new_hash": art["content_hash"],
                                                          "similarity": ratio, "words": art["metadata"]["word_count"]})
    if page.get("deployed_version_id"):
        store.update_version(org, pid, page["deployed_version_id"], parity_json={
            "status": "drift", "checked_at": store.now(), "detail": "The live page changed; this version is no longer served until a new one is published."})
    if not st.get("auto_update"):
        return {"page_id": page_id, "result": "changed_not_recompiled"}
    prev = store.get_version(org, pid, page["latest_version_id"]) if page.get("latest_version_id") else None
    opts = set(((prev or {}).get("proposal") or {}).get("options") or [])

    async def same(_u: str) -> Tuple[int, str, str, Dict[str, str]]:
        return code, final, html, headers

    v = await compile_page(org, project, page_id, actor=actor, origin="auto", options=opts or None, fetch_fn=same)
    if st.get("auto_publish") and v["status"] == "pending_review" and v["validation"]["status"] == "passed":
        approve(org, pid, v["version_id"], "system:auto-publish", "Published automatically: every safety check passed.", system=True)
        publish(org, pid, v["version_id"], "system:auto-publish")
        store.add_event(org, pid, page_id, "auto_published", {"version_id": v["version_id"]})
        return {"page_id": page_id, "result": "recompiled_published", "version_id": v["version_id"]}
    store.add_event(org, pid, page_id, "held_for_review", {"version_id": v["version_id"], "validation": v["validation"]["status"]})
    return {"page_id": page_id, "result": "recompiled_pending_review", "version_id": v["version_id"]}


MAX_CHECKS_PER_TICK = 200


async def check_all_due() -> Dict[str, int]:
    from app.workspace.store import ProjectNotFound, get_registry

    done = 0
    projects: Dict[Tuple[str, str], Optional[Dict[str, Any]]] = {}
    for page in store.all_pages_due():
        if done >= MAX_CHECKS_PER_TICK:
            break
        key = (page["org_id"], page["project_id"])
        if key not in projects:
            try:
                projects[key] = get_registry().get_project(*key) if store.settings(*key).get("auto_update") else None
            except ProjectNotFound:
                projects[key] = None
        project = projects[key]
        if project is None:
            continue
        try:
            done += 1
            await check_page(page["org_id"], project, page["page_id"])
        except Exception as exc:  # noqa: BLE001
            logger.warning("Agent Page check failed for %s: %s", page["page_id"], exc)
    return {"checked": done}


# ------------------------------------------------------------------------------ delivery decision (the edge asks this)
def _probe_secret() -> bytes:
    from app.core.config import settings

    return hashlib.sha256(("axp-probe:" + settings.AUTH_SECRET).encode()).digest()


def probe_token(org: str, pid: str, ttl: int = 300) -> str:
    exp = int(time.time()) + ttl
    msg = f"{org}|{pid}|{exp}"
    sig = hmac.new(_probe_secret(), msg.encode(), hashlib.sha256).hexdigest()[:32]
    return base64.urlsafe_b64encode(f"{exp}.{sig}".encode()).decode()


def probe_ok(org: str, pid: str, token: Optional[str]) -> bool:
    try:
        exp_s, sig = base64.urlsafe_b64decode((token or "").encode()).decode().split(".", 1)
        exp = int(exp_s)
    except (ValueError, UnicodeDecodeError):
        return False
    want = hmac.new(_probe_secret(), f"{org}|{pid}|{exp}".encode(), hashlib.sha256).hexdigest()[:32]
    return exp >= time.time() and hmac.compare_digest(want, sig)


def _fresh(page: Dict[str, Any], st: Dict[str, Any]) -> bool:
    if not page.get("last_checked_at"):
        return False
    age = datetime.now(timezone.utc) - datetime.fromisoformat(page["last_checked_at"])
    return age <= timedelta(hours=float(st["freshness_max_hours"]))


async def decide(org: str, pid: str, url: str, user_agent: str, ip: Optional[str], *, accept: str = "",
                 probe: Optional[str] = None, fetch_json: Optional[bots.FetchJson] = None, log: bool = True) -> Dict[str, Any]:
    st = await asyncio.to_thread(store.settings, org, pid)
    key = url_key(url)
    page = await asyncio.to_thread(store.page_by_key, org, pid, key)
    bot = bots.identify(user_agent)
    out: Dict[str, Any] = {"decision": "origin", "bot": bot["token"] if bot else None, "operator": bot["operator"] if bot else None,
                           "verification": None, "page_id": page["page_id"] if page else None}

    async def done(reason: str, **kw: Any) -> Dict[str, Any]:
        out.update(kw, reason=reason)
        if log and page:
            await asyncio.to_thread(store.log_delivery, org, pid, page["page_id"], out["bot"] or "-", out["verification"] or "-", out["decision"], reason)
        return out

    if not page:
        return await done("no_agent_page")
    is_probe = bool(probe) and probe_ok(org, pid, probe)
    if not st.get("enabled") and not is_probe:
        return await done("delivery_disabled")
    if page["status"] != "active":
        return await done("page_paused")
    if not page.get("deployed_version_id"):
        return await done("not_published")
    if is_probe:
        out["verification"] = bots.PROBE
    else:
        if not bot:
            return await done("not_an_ai_crawler")
        if bot["token"] in (st.get("blocked_bots") or []):
            return await done("bot_blocked")
        if bot["operator"] not in (st.get("allowed_operators") or []):
            return await done("operator_not_allowed")
        ver = await bots.verify(bot, ip, (st.get("custom_ranges") or {}).get(bot["token"]), fetch_json)
        out["verification"] = ver["status"]
        out["verification_detail"] = ver["detail"]
        if ver["status"] == bots.UNVERIFIABLE and not st.get("allow_unverifiable"):
            return await done("unverifiable")
        if ver["status"] in (bots.FAILED, bots.ERROR):
            return await done("verification_failed" if ver["status"] == bots.FAILED else "verification_error")
    v = await asyncio.to_thread(store.get_version, org, pid, page["deployed_version_id"])
    if not v:
        return await done("version_missing")
    if v["content_hash"] != page.get("source_hash"):
        return await done("parity_drift")
    if not _fresh(page, st):
        return await done("stale")
    fmt = "markdown" if st.get("serve_markdown_on_accept") and "text/markdown" in (accept or "").lower() else "html"
    return await done("served", decision="serve", version_id=v["version_id"], version_no=v["version_no"], format=fmt,
                canonical=v["metadata"].get("canonical"), artifact_hash=v["artifact_hash"])


def body(org: str, pid: str, vid: str, fmt: str = "html") -> Tuple[str, str, Dict[str, Any]]:
    v = _version(org, pid, vid)
    if not v.get("published_at"):
        raise KeyError(vid)  # never hand out a body that was not published
    if fmt == "markdown":
        return v["markdown"], "text/markdown; charset=utf-8", v
    return v["clean_html"], "text/html; charset=utf-8", v


async def verify_deployment(org: str, project: Dict[str, Any], page_id: str, *, fetch_fn: Optional[FetchFn] = None,
                            actor: str = "user") -> Dict[str, Any]:
    """Check the live edge: a probe request gets the published version, a spoofed crawler does not, a person does not."""
    pid = project["project_id"]
    page = store.get_page(org, pid, page_id)
    if not page:
        raise KeyError(page_id)
    f = fetch_fn or fetch
    want = page.get("deployed_version_id")
    gpt = "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); compatible; GPTBot/1.2; +https://openai.com/gptbot"
    results = []

    async def run(label: str, ua: str, headers: Optional[Dict[str, str]], expect_served: bool) -> None:
        try:
            if fetch_fn:
                code, _final, _html, h = await f(page["url"], ua, headers)  # type: ignore[call-arg]
            else:
                code, _final, _html, h = await fetch(page["url"], ua, headers)
            got = h.get("x-agent-page")
            ok = (got == want) if expect_served else not got
            results.append({"check": label, "status": "pass" if ok else "fail", "http_status": code, "agent_page_header": got,
                            "expected": want if expect_served else None})
        except Exception as exc:  # noqa: BLE001
            results.append({"check": label, "status": "error", "detail": str(exc)[:200]})

    if want:
        await run("Verified crawler receives the published Agent Page", gpt, {"X-AXP-Probe": probe_token(org, pid)}, True)
    await run("Crawler user agent from an unverified IP receives the normal page", gpt, None, False)
    await run("A person receives the normal page", HUMAN_UA, None, False)
    status = "pass" if all(r["status"] == "pass" for r in results) else "fail"
    store.add_deployment(org, pid, page_id, want, "verify", store.settings(org, pid).get("platform") or "unconfigured", status,
                         {"results": results}, actor)
    return {"status": status, "results": results, "deployed_version_id": want}


# ------------------------------------------------------------------------------ reporting
def overview(org: str, pid: str) -> Dict[str, Any]:
    st = store.settings(org, pid)
    pages = store.pages(org, pid)
    served, origin, by_bot, by_reason = 0, 0, {}, {}
    since = (datetime.now(timezone.utc) - timedelta(days=30)).date().isoformat()
    for r in store.delivery(org, pid, since):
        if r["decision"] == "serve":
            served += r["requests"]
            by_bot[r["bot"]] = by_bot.get(r["bot"], 0) + r["requests"]
        else:
            origin += r["requests"]
            by_reason[r["reason"]] = by_reason.get(r["reason"], 0) + r["requests"]
    rows = [page_row(org, pid, p, st) for p in pages]
    saved = [r for r in rows if r.get("tokens")]
    return {"settings": st, "pages": len(pages), "published": sum(1 for r in rows if r["deployed_version_id"]),
            "serving": sum(1 for r in rows if r["serving_state"] == "serving"),
            "pending_review": sum(1 for r in rows if r["latest_status"] == "pending_review"),
            "failed_validation": sum(1 for r in rows if r["latest_status"] == "failed_validation"),
            "drift": sum(1 for r in rows if r["serving_state"] == "parity_drift"),
            "stale": sum(1 for r in rows if r["serving_state"] == "stale"),
            "avg_token_reduction_pct": round(sum(r["tokens"]["token_reduction_pct"] or 0 for r in saved) / len(saved), 1) if saved else None,
            "requests_30d": {"served": served, "fell_back": origin, "by_bot": by_bot, "fallback_reasons": by_reason},
            "rows": rows}


def serving_state(page: Dict[str, Any], v: Optional[Dict[str, Any]], st: Dict[str, Any]) -> str:
    if page["status"] != "active":
        return "paused"
    if not v:
        return "not_published"
    if v["content_hash"] != page.get("source_hash"):
        return "parity_drift"
    if not _fresh(page, st):
        return "stale"
    if not st.get("enabled"):
        return "delivery_off"
    return "serving"


def page_row(org: str, pid: str, p: Dict[str, Any], st: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    st = st or store.settings(org, pid)
    dv = store.get_version(org, pid, p["deployed_version_id"]) if p.get("deployed_version_id") else None
    lv = store.get_version(org, pid, p["latest_version_id"]) if p.get("latest_version_id") else None
    return {**p, "serving_state": serving_state(p, dv, st), "latest_status": lv["status"] if lv else None,
            "latest_version_no": lv["version_no"] if lv else None, "deployed_version_no": dv["version_no"] if dv else None,
            "validation": (lv or {}).get("validation", {}).get("status") if lv else None,
            "tokens": (dv or lv or {}).get("tokens"), "issues": len((lv or {}).get("issues") or []),
            "title": ((lv or {}).get("metadata") or {}).get("title")}


def delivery_report(org: str, pid: str, days: int = 30) -> Dict[str, Any]:
    since = (datetime.now(timezone.utc) - timedelta(days=days)).date().isoformat()
    rows = store.delivery(org, pid, since)
    titles = {p["page_id"]: p["url"] for p in store.pages(org, pid)}
    by_day: Dict[str, Dict[str, int]] = {}
    by_verification: Dict[str, int] = {}
    for r in rows:
        d = by_day.setdefault(r["day"], {"served": 0, "fell_back": 0})
        d["served" if r["decision"] == "serve" else "fell_back"] += r["requests"]
        by_verification[r["verification"]] = by_verification.get(r["verification"], 0) + r["requests"]
    return {"days": days, "by_day": [{"day": k, **v} for k, v in sorted(by_day.items())], "by_verification": by_verification,
            "rows": [{**r, "url": titles.get(r["page_id"])} for r in rows]}


def token_report(org: str, pid: str) -> Dict[str, Any]:
    out = []
    for p in store.pages(org, pid):
        vid = p.get("deployed_version_id") or p.get("latest_version_id")
        v = store.get_version(org, pid, vid) if vid else None
        if v:
            out.append({"page_id": p["page_id"], "url": p["url"], "version_no": v["version_no"], **{k: v["tokens"].get(k) for k in (
                "original_html", "main_content_html", "extracted_content", "clean_html", "markdown", "jsonld",
                "removed_markup_overhead", "content_to_markup_ratio", "token_reduction_pct", "content_preservation_pct")}})
    tot_o = sum(r["original_html"] or 0 for r in out)
    tot_m = sum(r["markdown"] or 0 for r in out)
    return {"method": compiler.TOKEN_METHOD, "pages": out, "total_original": tot_o, "total_markdown": tot_m,
            "total_reduction_pct": round((1 - tot_m / tot_o) * 100, 1) if tot_o else None}


def performance(org: str, project: Dict[str, Any], page_id: str, days: int = 90) -> Dict[str, Any]:
    """How a page performs for AI crawlers and AI answers, before vs after its Agent Page was first published."""
    pid = project["project_id"]
    page = store.get_page(org, pid, page_id)
    if not page:
        raise KeyError(page_id)
    since = (datetime.now(timezone.utc) - timedelta(days=days)).date().isoformat()
    pubs = sorted(d["created_at"] for d in store.deployments(org, pid, page_id, 1000) if d["action"] in ("publish", "rollback")
                  and d["status"] in ("ok", "succeeded", "success", "published", "done"))
    if not pubs:
        pubs = sorted(d["created_at"] for d in store.deployments(org, pid, page_id, 1000) if d["action"] == "publish")
    first_pub = pubs[0] if pubs else None
    by_day: Dict[str, Dict[str, int]] = {}
    by_bot: Dict[str, Dict[str, int]] = {}
    reasons: Dict[str, int] = {}
    for r in store.delivery(org, pid, since):
        if r["page_id"] != page_id:
            continue
        k = "served" if r["decision"] == "serve" else "fell_back"
        by_day.setdefault(r["day"], {"served": 0, "fell_back": 0})[k] += r["requests"]
        by_bot.setdefault(r["bot"], {"served": 0, "fell_back": 0})[k] += r["requests"]
        if k == "fell_back":
            reasons[r["reason"]] = reasons.get(r["reason"], 0) + r["requests"]
    cites: Dict[str, Any] = {"status": "NOT_MEASURED", "reason": "AI visibility monitoring has no answers for this project yet."}
    try:
        from app.ai_visibility import store as av

        key = url_key(page["url"])
        rows = [c for c in av.query_citations(org, pid, since=since, domains=sorted(own_hosts(project)))
                if key in (url_key(c.get("canonical_url") or c.get("url") or ""), url_key(c.get("url") or ""))]
        obs = av.query_observations(org, pid, since=since)
        valid = [o for o in obs if str(o.get("status") or "").lower() in ("ok", "valid", "success", "completed")] or obs

        def split(items: List[Dict[str, Any]], ts: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
            if not first_pub:
                return items, []
            return [i for i in items if (i.get(ts) or "") < first_pub], [i for i in items if (i.get(ts) or "") >= first_pub]

        if obs:
            cb, ca = split(rows, "observed_at")
            ob, oa = split(valid, "observed_at")

            def rate(c: List[Dict[str, Any]], o: List[Dict[str, Any]]) -> Dict[str, Any]:
                answers = len({x["observation_id"] for x in c})
                return {"value": round(answers / len(o) * 100, 1) if o else None, "numerator": answers, "denominator": len(o),
                        "status": "MEASURED" if o else "NOT_MEASURED"}

            engines: Dict[str, int] = {}
            for c in rows:
                engines[c["engine_key"]] = engines.get(c["engine_key"], 0) + 1
            cites = {"status": "MEASURED", "citations": len(rows), "engines": engines,
                     "before": rate(cb, ob), "after": rate(ca, oa) if first_pub else None,
                     "recent": [{"observed_at": c["observed_at"], "engine_key": c["engine_key"], "url": c.get("url"),
                                 "observation_id": c["observation_id"]} for c in rows[:10]],
                     "basis": "Share of valid AI answers (all tracked prompts) that cite this page."}
    except Exception as exc:  # noqa: BLE001
        cites = {"status": "NOT_MEASURED", "reason": f"AI visibility data unavailable: {exc.__class__.__name__}."}
    served = sum(v["served"] for v in by_day.values())
    fell = sum(v["fell_back"] for v in by_day.values())
    v = store.get_version(org, pid, page["deployed_version_id"]) if page.get("deployed_version_id") else None
    return {"page_id": page_id, "url": page["url"], "days": days, "first_published_at": first_pub,
            "serving_state": serving_state(page, v, store.settings(org, pid)),
            "delivery": {"served": served, "fell_back": fell, "by_day": [{"day": k, **x} for k, x in sorted(by_day.items())],
                         "by_bot": by_bot, "fallback_reasons": reasons},
            "tokens_saved_per_request": max(0, (v["tokens"].get("original_html") or 0) - (v["tokens"].get("markdown") or 0)) if v else None,
            "ai_citations": cites}


def dumps(x: Any) -> str:
    return json.dumps(x, default=str)


# ------------------------------------------------------------------------------ cache health, invalidation, bot access
def _age_hours(ts: Optional[str]) -> Optional[float]:
    if not ts:
        return None
    return round((datetime.now(timezone.utc) - datetime.fromisoformat(ts)).total_seconds() / 3600, 1)


def cache_health(org: str, pid: str) -> Dict[str, Any]:
    st = store.settings(org, pid)
    since = (datetime.now(timezone.utc) - timedelta(days=7)).date().isoformat()
    per: Dict[str, Dict[str, Any]] = {}
    for r in store.delivery(org, pid, since):
        d = per.setdefault(r["page_id"], {"served": 0, "fell_back": 0, "reasons": {}, "last_served_at": None})
        if r["decision"] == "serve":
            d["served"] += r["requests"]
            d["last_served_at"] = max(d["last_served_at"] or "", r["last_at"])
        else:
            d["fell_back"] += r["requests"]
            d["reasons"][r["reason"]] = d["reasons"].get(r["reason"], 0) + r["requests"]
    rows = []
    for p in store.pages(org, pid):
        dv = store.get_version(org, pid, p["deployed_version_id"]) if p.get("deployed_version_id") else None
        age = _age_hours(p.get("last_checked_at"))
        rows.append({"page_id": p["page_id"], "url": p["url"], "state": serving_state(p, dv, st),
                     "deployed_version_id": p.get("deployed_version_id"), "deployed_version_no": dv["version_no"] if dv else None,
                     "edge_cache_key": f"/api/v1/axp/edge/page/{dv['version_id']}" if dv else None,
                     "parity": (dv or {}).get("parity") if dv else None,
                     "checked_hours_ago": age, "freshness_max_hours": st["freshness_max_hours"],
                     "fresh": age is not None and age <= float(st["freshness_max_hours"]),
                     "next_check_in_hours": round(max(0.0, p["check_interval_hours"] - (age or p["check_interval_hours"])), 1),
                     "source_status": p.get("source_status"), "last_changed_at": p.get("last_changed_at"),
                     "requests_7d": per.get(p["page_id"], {"served": 0, "fell_back": 0, "reasons": {}, "last_served_at": None})})
    return {"policy": {"resolve": "never cached: publish, rollback, withdraw and invalidation apply to the next request",
                       "agent_page_body": "cached at the edge under its immutable version id (max-age one year)",
                       "response_to_crawler": "private, no-store; Vary: User-Agent, Accept",
                       "freshness_max_hours": st["freshness_max_hours"], "check_interval_hours": st["check_interval_hours"]},
            "pages": rows}


def invalidate(org: str, pid: str, page_id: str, actor: str) -> Dict[str, Any]:
    """Stop serving the cached Agent Page until the page has been re-checked against the live site."""
    page = store.get_page(org, pid, page_id)
    if not page:
        raise KeyError(page_id)
    store.update_page(org, pid, page_id, last_checked_at=None)
    store.add_event(org, pid, page_id, "invalidated", {"by": actor})
    return store.add_deployment(org, pid, page_id, page.get("deployed_version_id"), "invalidate",
                                store.settings(org, pid).get("platform") or "unconfigured", "completed",
                                {"detail": "Not served until the next successful check confirms the live page."}, actor)


async def bot_access(org: str, project: Dict[str, Any], fetch_fn: Optional[FetchFn] = None) -> Dict[str, Any]:
    from urllib.robotparser import RobotFileParser

    pid = project["project_id"]
    st = store.settings(org, pid)
    pages = store.pages(org, pid)
    robots: Dict[str, Optional[RobotFileParser]] = {}
    robots_status: Dict[str, str] = {}
    for host in sorted({urlsplit(p["url"]).scheme + "://" + urlsplit(p["url"]).netloc for p in pages})[:10]:
        try:
            code, _f, text, _h = await (fetch_fn or fetch)(host + "/robots.txt")
            if code == 200:
                rp = RobotFileParser()
                rp.parse(text.splitlines())
                robots[host], robots_status[host] = rp, "loaded"
            else:
                robots[host], robots_status[host] = None, f"HTTP {code}: everything allowed"
        except Exception as exc:  # noqa: BLE001
            robots[host], robots_status[host] = None, f"could not load ({str(exc)[:80]})"
    since = (datetime.now(timezone.utc) - timedelta(days=30)).date().isoformat()
    traffic: Dict[str, Dict[str, int]] = {}
    for r in store.delivery(org, pid, since):
        t = traffic.setdefault(r["bot"], {})
        k = "served" if r["decision"] == "serve" else r["reason"]
        t[k] = t.get(k, 0) + r["requests"]
    out = []
    for b in bots.public():
        custom = (st.get("custom_ranges") or {}).get(b["token"])
        if b["token"] in (st.get("blocked_bots") or []):
            policy = "blocked"
        elif b["operator"] not in (st.get("allowed_operators") or []):
            policy = "operator_not_allowed"
        elif not b["verifiable"] and not custom and not st.get("allow_unverifiable"):
            policy = "unverifiable"
        else:
            policy = "eligible"
        disallowed = []
        for p in pages:
            host = urlsplit(p["url"]).scheme + "://" + urlsplit(p["url"]).netloc
            rp = robots.get(host)
            if rp is not None and not rp.can_fetch(b["token"], p["url"]):
                disallowed.append(p["url"])
        out.append({**b, "verification_method": bots.method(b, custom), "policy": policy,
                    "robots_disallowed_pages": disallowed, "requests_30d": traffic.get(b["token"], {})})
    return {"enabled": st.get("enabled"), "robots": robots_status, "pages": len(pages), "bots": out,
            "unknown_traffic": traffic.get("-", {})}
