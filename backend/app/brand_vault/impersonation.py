"""Brand impersonation detection: a pipeline separate from FactCheck.

Candidates come from (1) domains and social profiles AI answers cite or link, (2) typo / homoglyph /
TLD variants of the official domains that actually resolve in DNS, (3) manual additions. Each
candidate is checked against its live page and the approved brand profile.

The decisive distinction (an impersonator vs an ordinary business with a similar name):
* impersonation risk needs the page to present itself *as the brand*: it names the brand AND claims
  affiliation, copies official text, or asks for credentials/payment, while naming no other company;
* a page that names its own, different organization and not the brand is a similar-name business;
* registry competitors and official domains (or redirects to them) are never flagged.
A similar name alone is never enough for a high risk.
"""
from __future__ import annotations

import asyncio
import re
import socket
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from app.brand_vault import profile as profile_mod, store

FetchFn = Callable[[str], Awaitable[Tuple[Optional[int], str, str]]]
ResolveFn = Callable[[str], Awaitable[bool]]
SOCIAL = {"facebook.com": "Facebook", "instagram.com": "Instagram", "x.com": "X", "twitter.com": "X",
          "linkedin.com": "LinkedIn", "youtube.com": "YouTube", "tiktok.com": "TikTok", "threads.net": "Threads",
          "pinterest.com": "Pinterest"}
_TWO_LEVEL = ("co.in", "co.uk", "com.au", "co.jp", "com.br", "co.nz", "org.uk", "net.in", "org.in", "ac.in", "gov.in")
_TLDS = ("com", "net", "org", "co", "in", "io", "info", "biz", "online", "site", "xyz", "co.in", "us", "uk")
_GLYPHS = {"0": "o", "1": "l", "3": "e", "5": "s", "7": "t", "4": "a", "rn": "m", "vv": "w", "cl": "d"}
_KEYWORDS = ("official", "login", "support", "help", "secure", "app", "pay", "store", "shop", "online")
SIMILARITY_MIN = 0.8
MAX_VARIANTS = 80


def label_of(host: str) -> Tuple[str, str]:
    host = host.lower().strip(".")
    for suf in _TWO_LEVEL:
        if host.endswith("." + suf):
            return host[: -len(suf) - 1].split(".")[-1], suf
    parts = host.split(".")
    return (parts[-2] if len(parts) >= 2 else parts[0]), parts[-1]


def _deglyph(s: str) -> str:
    for k, v in _GLYPHS.items():
        s = s.replace(k, v)
    return s


def _dl(a: str, b: str) -> int:
    """Damerau-Levenshtein (optimal string alignment) distance."""
    d = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(len(a) + 1):
        d[i][0] = i
    for j in range(len(b) + 1):
        d[0][j] = j
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[-1][-1]


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def similarity(host: str, brand_names: List[str], official: List[str]) -> Dict[str, Any]:
    lab, tld = label_of(host)
    flat = _slug(lab)
    targets = {_slug(label_of(o)[0]) for o in official} | {_slug(n) for n in brand_names if len(_slug(n)) >= 3}
    best, reason = 0.0, ""
    for t in targets:
        if not t:
            continue
        if flat == t:
            s, r = 1.0, "same name on another domain or TLD"
        elif _deglyph(flat) == _deglyph(t):
            s, r = 0.97, "look-alike characters (homoglyphs)"
        elif t in flat and len(t) >= 4:
            extra = flat.replace(t, "", 1)
            s, r = (0.9, f"brand name plus “{extra}”") if extra in _KEYWORDS or len(extra) <= 3 else (0.82, f"contains the brand name (“{extra}” added)")
        else:
            dist = _dl(flat, t)
            s = max(0.0, 1 - dist / max(len(t), 1))
            r = f"{dist} character edit(s) from {t}"
        if s > best:
            best, reason = s, r
    return {"score": round(best, 3), "reason": reason, "label": lab, "tld": tld}


def variants(official: List[str]) -> List[str]:
    """Typo, homoglyph, keyword and TLD variants of the official domains, most likely first:
    same name on other TLDs, homoglyphs, brand+keyword, then single-character typos."""
    tiers: List[List[str]] = [[], [], [], [], []]
    for host in official:
        lab, tld = label_of(host)
        tiers[0] += [f"{lab}.{t}" for t in _TLDS if t != tld]
        for real, fake in (("o", "0"), ("l", "1"), ("m", "rn"), ("e", "3"), ("i", "1")):
            if real in lab:
                tiers[1].append(f"{lab.replace(real, fake, 1)}.{tld}")
        tiers[2] += [f"{lab}{k}.{tld}" for k in ("official", "login", "support", "online")]
        tiers[2] += [f"{lab}-{k}.{t}" for k in ("official", "login", "support") for t in (tld, "com")]
        typos = set()
        for i in range(len(lab)):
            typos.add(lab[:i] + lab[i + 1:])
            typos.add(lab[:i] + lab[i] + lab[i:])
            if i < len(lab) - 1:
                typos.add(lab[:i] + lab[i + 1] + lab[i] + lab[i + 2:])
        typos = {t for t in typos if len(t) >= 3 and t != lab}
        tiers[3] += [f"{t}.{tld}" for t in sorted(typos)]
        tiers[4] += [f"{t}.com" for t in sorted(typos) if tld != "com"]
    seen, uniq = set(official), []
    for d in (x for tier in tiers for x in tier):
        if d not in seen:
            seen.add(d)
            uniq.append(d)
    return uniq


async def default_resolve(host: str) -> bool:
    try:
        await asyncio.wait_for(asyncio.to_thread(socket.getaddrinfo, host, 443), timeout=3.0)
        return True
    except Exception:  # noqa: BLE001
        return False


# ------------------------------------------------------------------------------ discovery
def _context(org_id: str, project: Dict[str, Any]) -> Dict[str, Any]:
    p = profile_mod.approved_data(org_id, project["project_id"]) or profile_mod.defaults_from_project(project)
    official = list(dict.fromkeys(p.get("official_domains") or [project["primary_domain"]]))
    social = [s.lower().rstrip("/") for s in p.get("official_social_profiles") or []]
    comps = {c["hostname"] for c in project.get("competitors") or [] if c.get("hostname")}
    return {"profile": p, "official": official, "social": social, "competitors": comps,
            "names": [n for n in [p.get("brand_name"), p.get("legal_name"), *(p.get("aliases") or [])] if n]}


def _is_official(host: str, official: List[str]) -> bool:
    return any(host == o or host.endswith("." + o) for o in official)


def _social(url: str) -> Optional[Tuple[str, str]]:
    m = re.match(r"https?://(?:www\.|m\.)?([^/]+)/(@?[\w.\-]+)", url or "", re.I)
    if not m:
        return None
    host = m.group(1).lower()
    platform = next((v for k, v in SOCIAL.items() if host == k or host.endswith("." + k)), None)
    handle = m.group(2).lstrip("@").lower()
    if not platform or handle in ("company", "in", "pages", "channel", "user", "c", "watch", "p", "share", "sharer"):
        if platform and handle in ("company", "in", "channel", "c", "user"):
            m2 = re.match(r"https?://[^/]+/[^/]+/([\w.\-]+)", url, re.I)
            return (platform, m2.group(1).lower()) if m2 else None
        return None
    return platform, handle


async def discover(org_id: str, project: Dict[str, Any], *, resolve_fn: Optional[ResolveFn] = None,
                   check_variants: bool = True) -> Dict[str, Any]:
    from app.ai_visibility import store as aiv

    pid = project["project_id"]
    ctx = _context(org_id, project)
    found = {"ai_domains": 0, "ai_social": 0, "product_pages": 0, "variants_resolving": 0, "variants_checked": 0}
    products = [p.lower() for p in (ctx["profile"].get("products") or []) if len(p) >= 4]
    seen_urls: List[Tuple[str, str]] = []
    for r in aiv.query_citations(org_id, pid):
        seen_urls.append((r.get("url") or "", r["observation_id"]))
    for o in aiv.query_observations(org_id, pid, statuses=["SUCCESS"], full=True, limit=2000):
        seen_urls += [(u, o["observation_id"]) for u in o.get("text_links") or []]
    for url, oid in seen_urls:
        m = re.match(r"https?://([^/:]+)", url or "", re.I)
        if not m:
            continue
        host = m.group(1).lower().removeprefix("www.")
        soc = _social(url)
        if soc:
            platform, handle = soc
            if any(handle in s for s in ctx["social"]):
                continue
            sim = similarity(handle + ".x", ctx["names"], ctx["official"])
            if sim["score"] >= SIMILARITY_MIN:
                store.upsert_candidate(org_id, pid, "social", f"{platform}:{handle}",
                                       {"source": "ai_answer", "observation_id": oid, "url": url}, {**sim, "platform": platform})
                found["ai_social"] += 1
            continue
        if _is_official(host, ctx["official"]) or host in ctx["competitors"]:
            continue
        sim = similarity(host, ctx["names"], ctx["official"])
        if sim["score"] >= SIMILARITY_MIN:
            store.upsert_candidate(org_id, pid, "domain", host, {"source": "ai_answer", "observation_id": oid, "url": url}, sim)
            found["ai_domains"] += 1
            if any(p in url.lower() for p in products):
                store.upsert_candidate(org_id, pid, "product_page", url[:500],
                                       {"source": "ai_answer", "observation_id": oid}, sim)
                found["product_pages"] += 1
    if check_variants:
        resolve_fn = resolve_fn or default_resolve
        cands = [v for v in variants(ctx["official"]) if label_of(v)[0] not in {label_of(c)[0] for c in ctx["competitors"]}]
        cands = cands[:MAX_VARIANTS]
        results = await asyncio.gather(*(resolve_fn(v) for v in cands))
        found["variants_checked"] = len(cands)
        for host, ok in zip(cands, results):
            if ok:
                store.upsert_candidate(org_id, pid, "domain", host, {"source": "dns_variant"},
                                       similarity(host, ctx["names"], ctx["official"]))
                found["variants_resolving"] += 1
    return found


def add_manual(org_id: str, project: Dict[str, Any], target: str, actor: str) -> Dict[str, Any]:
    ctx = _context(org_id, project)
    target = target.strip()
    soc = _social(target) if target.startswith("http") else None
    if soc:
        kind, key = "social", f"{soc[0]}:{soc[1]}"
        sim = {**similarity(soc[1] + ".x", ctx["names"], ctx["official"]), "platform": soc[0]}
    else:
        m = re.match(r"(?:https?://)?([^/:\s]+)(/\S*)?", target, re.I)
        if not m or "." not in m.group(1):
            raise ValueError("Enter a domain, a URL or a social profile URL.")
        host = m.group(1).lower().removeprefix("www.")
        if _is_official(host, ctx["official"]):
            raise ValueError("That domain is one of your official domains.")
        kind, key = ("product_page", target) if m.group(2) and m.group(2) != "/" else ("domain", host)
        sim = similarity(host, ctx["names"], ctx["official"])
    store.upsert_candidate(org_id, project["project_id"], kind, key[:500], {"source": "manual", "by": actor}, sim)
    return next(c for c in store.candidates(org_id, project["project_id"], kind=kind) if c["target"] == key[:500])


# ------------------------------------------------------------------------------ checking
_PARKED = re.compile(r"\b(?:domain (?:is )?for sale|buy this domain|parked (?:free|domain)|this domain may be for sale|"
                     r"sedo|dan\.com|afternic|godaddy\.com/forsale|domain parking)\b", re.I)
_AFFILIATION = r"\b(?:official(?:\s+(?:site|website|store|page|partner|distributor|reseller))?\s+(?:of|for)\s+{b}|{b}\s+official|" \
               r"authori[sz]ed\s+(?:\w+\s+)?(?:of|for|by)\s+{b}|(?:part|member|division|subsidiary)\s+of\s+{b}|" \
               r"{b}\s+(?:customer\s+)?(?:support|helpline|login|account))\b"


def _shingles(t: str, k: int = 5) -> set:
    w = re.findall(r"[a-z0-9]+", t.lower())
    return {" ".join(w[i:i + k]) for i in range(max(0, len(w) - k + 1))}


def analyze_page(html: str, final_url: str, ctx: Dict[str, Any]) -> Dict[str, Any]:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "lxml")
    title = (soup.title.string or "").strip() if soup.title and soup.title.string else ""
    site_name = (soup.find("meta", attrs={"property": "og:site_name"}) or {}).get("content", "") if soup.find(
        "meta", attrs={"property": "og:site_name"}) else ""
    org_names = re.findall(r'"@type"\s*:\s*"Organization"[^}]*?"name"\s*:\s*"([^"]+)"', html)
    has_password = bool(soup.find("input", attrs={"type": "password"}))
    has_card = bool(re.search(r'(?:name|id|autocomplete)="(?:cc-number|card[-_ ]?number|cardnumber|cvv|cvc)"', html, re.I))
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    text = " ".join(soup.get_text(" ").split())
    names = ctx["names"]
    brand_rx = re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(n) for n in names) + r")(?![\w-])", re.I) if names else None
    mentions = len(brand_rx.findall(text + " " + title)) if brand_rx else 0
    in_title = bool(brand_rx and brand_rx.search(title + " " + site_name))
    aff = None
    if names:
        b = "(?:" + "|".join(re.escape(n) for n in names) + ")"
        m = re.search(_AFFILIATION.format(b=b), text + " " + title, re.I)
        aff = m.group(0) if m else None
    official_text = " ".join([ctx["profile"].get("official_description") or "", ctx["profile"].get("brand_positioning") or ""])
    a, o = _shingles(text), _shingles(official_text)
    copied = round(len(a & o) / len(o), 2) if o else 0.0
    brand_slugs = {_slug(n) for n in names}
    own = [n for n in dict.fromkeys(org_names + ([site_name] if site_name else []))
           if n and _slug(n) not in brand_slugs and _slug(re.sub(r"\b(?:ltd|llc|inc|pvt|private|limited|co)\b\.?", "", n, flags=re.I))
           not in brand_slugs]
    products = [p for p in ctx["profile"].get("products") or [] if len(p) >= 4 and p.lower() in text.lower()]
    return {"title": title[:200], "site_name": site_name[:200], "brand_mentions": mentions, "brand_in_title": in_title,
            "affiliation_claim": aff, "copied_official_text": copied, "credential_form": has_password,
            "payment_form": has_card, "parked": bool(_PARKED.search(text + " " + title)) and len(text) < 3000,
            "own_organization_names": own[:5], "products_named": products[:10], "final_url": final_url,
            "text_sample": text[:300]}


def verdict(cand: Dict[str, Any], page: Optional[Dict[str, Any]], status: Optional[int], ctx: Dict[str, Any],
            error: Optional[str] = None) -> Dict[str, Any]:
    sim = cand["similarity"].get("score", 0)
    signals: List[str] = []
    host = cand["target"].split("/")[2] if cand["kind"] == "product_page" and cand["target"].startswith("http") else cand["target"]
    host = host.lower().removeprefix("www.")
    if cand["kind"] != "social" and host in ctx["competitors"]:
        return {"verdict": "competitor", "risk": "none", "signals": ["registered competitor"],
                "explanation": "This domain belongs to a competitor in your project; it is not treated as impersonation."}
    if cand["kind"] == "social":
        risk = "medium" if sim >= 0.9 else "low"
        return {"verdict": "unverified_social_profile", "risk": risk, "signals": [cand["similarity"].get("reason", "")],
                "explanation": "An AI answer cited a social profile whose handle resembles your brand and is not one of your "
                               "official profiles. Dristik does not log in to social networks; review the profile yourself."}
    if error or not status or status >= 400 or not page:
        risk = "low" if sim >= 0.9 else "none"
        return {"verdict": "unreachable", "risk": risk, "signals": [error or f"HTTP {status}"],
                "explanation": "The domain resolves but no page could be read. A registered look-alike with no site is worth "
                               "watching, not evidence of impersonation."}
    final_host = re.sub(r"^https?://(?:www\.)?", "", page["final_url"]).split("/")[0].lower()
    if _is_official(final_host, ctx["official"]):
        return {"verdict": "redirects_to_official", "risk": "none", "signals": [f"redirects to {final_host}"],
                "explanation": "It redirects to your official site; likely a defensive registration. Mark it official if it is yours."}
    if page["parked"]:
        return {"verdict": "parked", "risk": "medium" if sim >= 0.95 else "low", "signals": ["parked / for-sale page"],
                "explanation": "A parked or for-sale page. Not impersonating today; a near-identical domain can be put to use later."}
    presents_as_brand = page["brand_in_title"] or page["brand_mentions"] >= 2
    strong = [s for s, on in (("claims affiliation: “%s”" % page["affiliation_claim"], bool(page["affiliation_claim"])),
                              ("copies %d%% of your official description" % int(page["copied_official_text"] * 100),
                               page["copied_official_text"] >= 0.3),
                              ("asks for a password", page["credential_form"]), ("asks for card details", page["payment_form"]),
                              ("names your products: %s" % ", ".join(page["products_named"][:3]), len(page["products_named"]) >= 2))
              if on]
    signals = [f"name similarity {sim} ({cand['similarity'].get('reason', '')})"] + strong
    if page["own_organization_names"] and not strong:
        return {"verdict": "similar_name_business", "risk": "none", "signals": signals + [
            "identifies itself as " + ", ".join(page["own_organization_names"][:2])],
            "explanation": "The site presents its own organisation and does not present itself as your brand: an ordinary "
                           "business with a similar name."}
    if presents_as_brand and strong and not page["own_organization_names"]:
        return {"verdict": "impersonation_risk", "risk": "high", "signals": signals,
                "explanation": "The site presents itself as your brand on a domain that is not yours, and " + "; ".join(strong) + "."}
    if presents_as_brand and strong:
        return {"verdict": "impersonation_risk", "risk": "medium", "signals": signals + [
            "also names " + ", ".join(page["own_organization_names"][:2])],
            "explanation": "The site uses your brand with affiliation or copied content but also names another organisation; "
                           "it may be a reseller or partner. Confirm whether it is authorised."}
    if presents_as_brand:
        return {"verdict": "uses_brand_name", "risk": "low", "signals": signals,
                "explanation": "The site mentions your brand without claiming to be you (for example a review, reseller or "
                               "news page)."}
    return {"verdict": "unrelated", "risk": "none", "signals": signals,
            "explanation": "The site does not mention your brand; the similar name looks coincidental."}


async def check(org_id: str, project: Dict[str, Any], candidate_ids: Optional[List[str]] = None, *,
                fetch_fn: Optional[FetchFn] = None, limit: int = 30) -> List[Dict[str, Any]]:
    ctx = _context(org_id, project)
    cands = [c for c in store.candidates(org_id, project["project_id"])
             if (candidate_ids is None and c["checked_at"] is None) or (candidate_ids and c["candidate_id"] in candidate_ids)]
    close = None
    if fetch_fn is None and any(c["kind"] != "social" for c in cands):
        from app.source_intel.service import default_fetch

        fetch_fn, close = default_fetch()
    out = []
    try:
        for c in cands[:limit]:
            page, status, err = None, None, None
            if c["kind"] != "social":
                url = c["target"] if c["target"].startswith("http") else f"https://{c['target']}/"
                try:
                    status, final, html = await fetch_fn(url)  # type: ignore[misc]
                    page = analyze_page(html, final or url, ctx) if html else None
                except PermissionError:
                    err = "robots.txt does not allow reading this site"
                except Exception as exc:  # noqa: BLE001
                    err = f"{type(exc).__name__}"
            res = {**verdict(c, page, status, ctx, err), "page": page, "http_status": status}
            store.save_check(c["candidate_id"], res)
            out.append({**c, "check": res, "verdict": res["verdict"], "risk": res["risk"]})
    finally:
        if close:
            await close()
    return out


def active_risks(org_id: str, project_id: str) -> List[Dict[str, Any]]:
    """Candidates FactCheck should treat as impersonation risks."""
    return [c for c in store.candidates(org_id, project_id)
            if (c["risk"] in ("high", "medium") and c["review_status"] in ("open", "confirmed"))
            or c["review_status"] == "confirmed"]
