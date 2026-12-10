"""Crawler registry, IP verification and bot intent classification.

Identity is a claim made by the user agent. Verification decides whether the claim holds:

* ``VERIFIED_IP``     – the client IP is in the operator's published ranges (or customer-supplied ranges), or reverse DNS
                        resolves under the operator's domain and the forward lookup returns the same IP.
* ``UNVERIFIED_IP``   – the operator publishes a way to verify and the IP failed it (very likely a spoofed user agent).
* ``USER_AGENT_ONLY`` – the user agent names a crawler but there is nothing to check it against: the operator publishes
                        no ranges or DNS names, the log has no client IP, or the operator's list could not be loaded.
* ``UNKNOWN``         – no recognised crawler is claimed (unknown automation, or generic tooling).

A user-agent-only request is never reported as IP-verified.

Intent is RETRIEVAL (live fetch for an AI answer), INDEXER (search/content indexing), TRAINING (model training
collection), SHOPPING_AGENT (product discovery), OTHER (other known automation) or UNKNOWN (insufficient evidence).
Each classification carries a confidence (0–1) and the evidence it rests on.
"""
from __future__ import annotations

import asyncio
import re
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from app.agent_pages import bots as _bots

VERIFIED_IP, UNVERIFIED_IP, USER_AGENT_ONLY, UNKNOWN = "VERIFIED_IP", "UNVERIFIED_IP", "USER_AGENT_ONLY", "UNKNOWN"
VERIFICATION_STATES = (VERIFIED_IP, UNVERIFIED_IP, USER_AGENT_ONLY, UNKNOWN)
RETRIEVAL, INDEXER, TRAINING, SHOPPING_AGENT, OTHER = "RETRIEVAL", "INDEXER", "TRAINING", "SHOPPING_AGENT", "OTHER"
INTENTS = (RETRIEVAL, INDEXER, TRAINING, SHOPPING_AGENT, OTHER, UNKNOWN)
INTENT_LABELS = {RETRIEVAL: "AI search retrieval", INDEXER: "Search / content indexing", TRAINING: "Training-oriented crawling",
                 SHOPPING_AGENT: "Product discovery", OTHER: "Other known automation", UNKNOWN: "Insufficient evidence"}

_GOOGLE_RANGES = ["https://developers.google.com/static/crawling/ipranges/common-crawlers.json"]
_GOOGLE_SPECIAL = ["https://developers.google.com/static/crawling/ipranges/special-crawlers.json"]
_GOOGLE_USER = ["https://developers.google.com/static/crawling/ipranges/user-triggered-fetchers-google.json"]

# token, operator, intent, ai (True for AI-operated crawlers), verification overrides, note
_SPEC: List[Tuple[str, str, str, bool, Dict[str, Any], str]] = [
    ("GPTBot", "OpenAI", TRAINING, True, {}, "Collects content that may be used to train OpenAI models."),
    ("OAI-SearchBot", "OpenAI", INDEXER, True, {}, "Indexes pages for ChatGPT search results."),
    ("ChatGPT-User", "OpenAI", RETRIEVAL, True, {}, "Fetches a page live when a ChatGPT user or agent asks for it."),
    ("ClaudeBot", "Anthropic", TRAINING, True, {}, "Collects content that may be used to train Anthropic models."),
    ("Claude-SearchBot", "Anthropic", INDEXER, True, {}, "Indexes pages for Claude's search results."),
    ("Claude-User", "Anthropic", RETRIEVAL, True, {}, "Fetches a page live when a Claude user asks for it."),
    ("PerplexityBot", "Perplexity", INDEXER, True, {}, "Indexes pages for Perplexity answers."),
    ("Perplexity-User", "Perplexity", RETRIEVAL, True, {}, "Fetches a page live for a Perplexity user's question."),
    ("Google-CloudVertexBot", "Google", RETRIEVAL, True, {"ranges": _GOOGLE_SPECIAL}, "Fetches pages for Vertex AI agents."),
    ("Storebot-Google", "Google", SHOPPING_AGENT, True, {"ranges": _GOOGLE_RANGES, "rdns": ["googlebot.com", "google.com"]},
     "Crawls product and checkout pages for Google Shopping."),
    ("Googlebot", "Google", INDEXER, False, {}, "Google Search indexing. Gemini training opt-out (Google-Extended) is a "
     "robots.txt token only: Google never crawls with a Google-Extended user agent, so that collection appears here as Googlebot."),
    ("GoogleOther", "Google", OTHER, False, {"ranges": _GOOGLE_RANGES, "rdns": ["googlebot.com", "google.com"]},
     "Google research and one-off crawls."),
    ("Google-Extended", "Google", TRAINING, True, {"robots_token_only": True},
     "A robots.txt control for Gemini training; it never appears as a user agent."),
    ("bingbot", "Microsoft", INDEXER, False, {}, "Bing and Copilot search indexing."),
    ("Applebot-Extended", "Apple", TRAINING, True, {"robots_token_only": True},
     "A robots.txt control for Apple Intelligence training; requests arrive as Applebot."),
    ("Applebot", "Apple", INDEXER, False, {}, "Siri, Spotlight and Apple Intelligence indexing."),
    ("Amazonbot", "Amazon", INDEXER, True, {}, "Indexing for Alexa and Amazon AI answers."),
    ("Meta-ExternalAgent", "Meta", TRAINING, True, {}, "Collects content for Meta AI training and indexing."),
    ("Meta-ExternalFetcher", "Meta", RETRIEVAL, True, {}, "Fetches a page live for a Meta AI user."),
    ("Bytespider", "ByteDance", TRAINING, True, {}, "ByteDance AI collection."),
    ("CCBot", "Common Crawl", TRAINING, True, {}, "Common Crawl corpus, widely used for model training."),
    ("cohere-ai", "Cohere", TRAINING, True, {}, "Cohere AI collection."),
    ("DuckAssistBot", "DuckDuckGo", RETRIEVAL, True, {}, "Fetches pages for DuckAssist answers."),
    ("MistralAI-User", "Mistral", RETRIEVAL, True, {}, "Fetches a page live for a Le Chat user."),
    ("YouBot", "You.com", INDEXER, True, {}, "You.com AI search indexing."),
]
_BASE = {b["token"]: b for b in _bots.BOTS}


def _entry(token: str, operator: str, intent: str, ai: bool, extra: Dict[str, Any], note: str) -> Dict[str, Any]:
    base = _BASE.get(token, {})
    e = {"token": token, "operator": operator, "intent": intent, "ai": ai, "note": note,
         "ranges": extra.get("ranges", base.get("ranges") or []), "rdns": extra.get("rdns", base.get("rdns") or []),
         "robots_token_only": bool(extra.get("robots_token_only"))}
    e["pattern"] = re.compile(r"(?<![a-z0-9-])" + re.escape(token.lower()) + r"(?![a-z0-9-])")
    return e


CRAWLERS: List[Dict[str, Any]] = [_entry(*s) for s in _SPEC]
_ORDERED = sorted([c for c in CRAWLERS if not c["robots_token_only"]], key=lambda c: -len(c["token"]))

# Other known automation (not AI crawlers): SEO tools, monitors, link previews, HTTP libraries, headless browsers.
OTHER_AUTOMATION: List[Tuple[str, str, re.Pattern]] = [
    (name, kind, re.compile(rx, re.I)) for name, kind, rx in (
        ("AhrefsBot", "SEO tool", r"AhrefsBot"), ("SemrushBot", "SEO tool", r"SemrushBot"), ("MJ12bot", "SEO tool", r"MJ12bot"),
        ("DotBot", "SEO tool", r"\bDotBot\b"), ("Screaming Frog", "SEO tool", r"Screaming Frog"), ("rogerbot", "SEO tool", r"rogerbot"),
        ("DataForSeoBot", "SEO tool", r"DataForSeoBot"), ("BLEXBot", "SEO tool", r"BLEXBot"),
        ("YandexBot", "Search engine", r"YandexBot"), ("Baiduspider", "Search engine", r"Baiduspider"),
        ("DuckDuckBot", "Search engine", r"DuckDuckBot"), ("PetalBot", "Search engine", r"PetalBot"),
        ("UptimeRobot", "Uptime monitor", r"UptimeRobot"), ("Pingdom", "Uptime monitor", r"Pingdom"),
        ("StatusCake", "Uptime monitor", r"StatusCake"), ("Site24x7", "Uptime monitor", r"Site24x7"),
        ("facebookexternalhit", "Link preview", r"facebookexternalhit"), ("Twitterbot", "Link preview", r"Twitterbot"),
        ("LinkedInBot", "Link preview", r"LinkedInBot"), ("Slackbot", "Link preview", r"Slackbot"),
        ("Discordbot", "Link preview", r"Discordbot"), ("WhatsApp", "Link preview", r"WhatsApp/"),
        ("HeadlessChrome", "Headless browser", r"HeadlessChrome"), ("Playwright", "Headless browser", r"Playwright"),
        ("python-requests", "HTTP library", r"python-requests|python-urllib|aiohttp|httpx"),
        ("curl", "HTTP library", r"^curl/|\bcurl/"), ("Wget", "HTTP library", r"\bWget/"),
        ("Go-http-client", "HTTP library", r"Go-http-client"), ("node-fetch", "HTTP library", r"node-fetch|axios/|undici"),
        ("Java", "HTTP library", r"^Java/|Apache-HttpClient|okhttp"), ("Scrapy", "Scraping framework", r"Scrapy"),
    )]
GENERIC_BOT = re.compile(r"bot\b|crawl|spider|scrap|fetch|slurp|agent\b|headless|http[-_ ]?client", re.I)
BROWSER = re.compile(r"Mozilla/5\.0 \((Windows|Macintosh|X11|Linux|iPhone|iPad|Android)", re.I)
PRODUCT_PATH = re.compile(r"/(products?|p|item|items|dp|shop|store)/[^/]+", re.I)


def public() -> List[Dict[str, Any]]:
    out = []
    for c in CRAWLERS:
        out.append({k: c[k] for k in ("token", "operator", "intent", "ai", "note", "ranges", "rdns", "robots_token_only")}
                   | {"verification_method": "robots.txt token only (never a user agent)" if c["robots_token_only"]
                      else _bots.method(c), "verifiable": bool(c["ranges"] or c["rdns"])})
    return out


def identify(ua: Optional[str]) -> Optional[Dict[str, Any]]:
    low = (ua or "").lower()
    if not low:
        return None
    for c in _ORDERED:
        if c["pattern"].search(low):
            return c
    return None


def other_automation(ua: Optional[str]) -> Optional[Tuple[str, str]]:
    for name, kind, rx in OTHER_AUTOMATION:
        if rx.search(ua or ""):
            return name, kind
    return None


def is_automation(ua: Optional[str]) -> bool:
    """True when the request is from automation (stored as a crawler event); False for ordinary browser traffic."""
    if not ua or not ua.strip() or ua.strip() == "-":
        return True
    if identify(ua) or other_automation(ua):
        return True
    return bool(GENERIC_BOT.search(ua)) and not (BROWSER.search(ua) and not re.search(r"bot|crawl|spider", ua, re.I))


# ------------------------------------------------------------------------------ verification
async def verify_one(crawler: Dict[str, Any], ip: Optional[str], custom: Optional[List[str]] = None) -> Dict[str, Any]:
    if not ip:
        return {"status": USER_AGENT_ONLY, "method": "none", "detail": "The log has no client IP, so the claim could not be checked."}
    if not custom and not crawler["ranges"] and not crawler["rdns"]:
        return {"status": USER_AGENT_ONLY, "method": "none published",
                "detail": f"{crawler['operator']} publishes no IP ranges or DNS names for {crawler['token']}. Add them in IP "
                          "Verification settings if the operator gives them to you."}
    r = await _bots.verify(crawler, ip, custom)
    if r["status"] == _bots.VERIFIED:
        return {"status": VERIFIED_IP, "method": r["method"], "detail": r["detail"]}
    if r["status"] == _bots.FAILED:
        return {"status": UNVERIFIED_IP, "method": r["method"], "detail": r["detail"]}
    # ERROR (list could not be loaded) / UNVERIFIABLE: nothing was proven either way.
    return {"status": USER_AGENT_ONLY, "method": r["method"], "detail": f"Verification unavailable: {r['detail']}"}


async def verify_many(pairs: Iterable[Tuple[str, Optional[str]]], custom_ranges: Optional[Dict[str, List[str]]] = None,
                      concurrency: int = 32) -> Dict[Tuple[str, Optional[str]], Dict[str, Any]]:
    """Verify each distinct (crawler token, ip) once."""
    by_token = {c["token"]: c for c in CRAWLERS}
    sem = asyncio.Semaphore(concurrency)
    custom_ranges = custom_ranges or {}
    out: Dict[Tuple[str, Optional[str]], Dict[str, Any]] = {}

    async def run(pair: Tuple[str, Optional[str]]) -> None:
        async with sem:
            try:
                out[pair] = await verify_one(by_token[pair[0]], pair[1], custom_ranges.get(pair[0]))
            except Exception as exc:  # noqa: BLE001
                out[pair] = {"status": USER_AGENT_ONLY, "method": "error", "detail": f"Verification error: {exc.__class__.__name__}"}

    await asyncio.gather(*(run(p) for p in set(pairs) if p[0] in by_token))
    return out


# ------------------------------------------------------------------------------ intent
def classify(ua: Optional[str], path: str, verification: Optional[Dict[str, Any]], *, product_keys: Set[str], url_key: str,
             cdn_bot_category: Optional[str] = None, signature_agent: Optional[str] = None) -> Dict[str, Any]:
    """Return bot, operator, ai, intent, confidence and evidence for one request."""
    c = identify(ua)
    ev: List[str] = []
    if c:
        status = (verification or {}).get("status", USER_AGENT_ONLY)
        intent = c["intent"]
        ev.append(f"User agent names {c['token']} ({c['operator']}): {INTENT_LABELS[intent].lower()}.")
        conf = {VERIFIED_IP: 0.95, USER_AGENT_ONLY: 0.7, UNVERIFIED_IP: 0.25}.get(status, 0.5)
        ev.append({VERIFIED_IP: "Client IP verified against the operator's published ranges / DNS.",
                   USER_AGENT_ONLY: "Identity not IP-verified: the user agent alone supports it.",
                   UNVERIFIED_IP: "Client IP failed the operator's verification: the user agent is probably spoofed."}.get(status, ""))
        is_product = url_key in product_keys
        if intent == RETRIEVAL and (is_product or PRODUCT_PATH.search(path or "")):
            intent = SHOPPING_AGENT
            conf = round(conf * (0.85 if is_product else 0.6), 2)
            ev.append("A live AI fetch of a catalogue product page." if is_product else "A live AI fetch of a URL that looks like a product page.")
        if cdn_bot_category:
            ev.append(f"The CDN marks this request as a verified bot (category: {cdn_bot_category}).")
        if signature_agent:
            ev.append(f"Signed agent request (Signature-Agent: {signature_agent}).")
        return {"bot": c["token"], "operator": c["operator"], "ai": c["ai"], "intent": intent, "confidence": conf,
                "evidence": [e for e in ev if e], "verification": status}
    o = other_automation(ua)
    if o:
        return {"bot": o[0], "operator": o[1], "ai": False, "intent": OTHER, "confidence": 0.8,
                "evidence": [f"User agent matches {o[0]} ({o[1].lower()})."], "verification": UNKNOWN}
    if signature_agent:
        return {"bot": "Signed agent", "operator": signature_agent, "ai": True, "intent": SHOPPING_AGENT if PRODUCT_PATH.search(path or "") else RETRIEVAL,
                "confidence": 0.5, "evidence": [f"Signed agent request (Signature-Agent: {signature_agent}) with an unrecognised user agent."],
                "verification": UNKNOWN}
    why = "No user agent was sent." if not (ua or "").strip() or (ua or "").strip() == "-" else "Unrecognised automation user agent."
    return {"bot": None, "operator": None, "ai": False, "intent": UNKNOWN, "confidence": 0.2, "evidence": [why], "verification": UNKNOWN}
