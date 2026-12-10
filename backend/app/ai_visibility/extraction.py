"""Deterministic extraction of brand and competitor visibility from one AI response.

Everything here is read from the response text and its citation list; nothing is inferred from the
website. Matching is whole-word and case-insensitive. Recommendation and sentiment are lexical
heuristics (``METHOD``), reported with the passages that triggered them so a reader can check them.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlsplit

METHOD = "lexical_v1"

_REC_CUES = re.compile(
    r"\b(recommend(?:ed|s)?|best|top (?:pick|choice|option)|go[- ]to|leading|ideal (?:for|choice)|"
    r"great (?:choice|option)|excellent (?:choice|option)|consider(?:ing)?|worth (?:considering|trying)|"
    r"popular choice|stands out|first choice|you (?:can|could|should) (?:try|use))\b", re.I)
_NEG_REC = re.compile(r"\b(not recommend(?:ed)?|avoid|steer clear|wouldn'?t recommend|don'?t recommend|"
                      r"isn'?t (?:a )?(?:good|great)|not (?:a )?(?:good|great) (?:fit|choice|option))\b", re.I)
_POS = ("excellent", "great", "reliable", "trusted", "leading", "popular", "best", "strong", "innovative",
        "affordable", "easy", "intuitive", "powerful", "robust", "secure", "fast", "recommended", "loved",
        "well-regarded", "reputable", "comprehensive", "flexible", "praised", "award-winning", "top-rated")
_NEG = ("poor", "bad", "expensive", "overpriced", "slow", "unreliable", "complaints", "lawsuit", "scam",
        "difficult", "confusing", "limited", "lacks", "outdated", "buggy", "criticized", "criticised", "issues",
        "problems", "breach", "fraud", "weak", "clunky", "costly", "negative")
_WORD = re.compile(r"[a-z][a-z'-]+")
_LIST_ITEM = re.compile(r"^\s*(?:(\d+)[\.\)]|[-*•])\s+")
_URL_RE = re.compile(r"https?://[^\s\)\],>'\"]+")


def host_of(url: str) -> str:
    raw = (url or "").strip().lower()
    if not raw:
        return ""
    try:
        host = (urlsplit(raw if "://" in raw else f"//{raw}").hostname or "").rstrip(".")
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def host_matches(host: str, domain: str) -> bool:
    domain = host_of(domain)
    return bool(host and domain) and (host == domain or host.endswith("." + domain))


def entity_terms(name: str = "", hostname: str = "", aliases: Iterable[str] = ()) -> List[str]:
    """Terms that identify an entity in text: its name, aliases, its domain and the domain's stem."""
    terms: List[str] = []
    for t in [name, *aliases]:
        t = (t or "").strip()
        if len(t) >= 2:
            terms.append(t)
    host = host_of(hostname)
    if host:
        terms.append(host)
        stem = host.split(".")[0]
        if len(stem) >= 3:
            terms.append(stem)
    seen, out = set(), []
    for t in sorted(terms, key=len, reverse=True):  # longest first so "Acme Cloud" wins over "Acme"
        if t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return out


def _pattern(terms: List[str]) -> Optional[re.Pattern]:
    terms = [t for t in terms if t]
    if not terms:
        return None
    return re.compile(r"(?<![\w.-])(?:" + "|".join(re.escape(t) for t in terms) + r")(?![\w-])", re.I)


def _sentences(text: str) -> List[Tuple[int, str]]:
    out, pos = [], 0
    for part in re.split(r"(?<=[.!?])\s+|\n+", text):
        idx = text.find(part, pos)
        if part.strip():
            out.append((max(idx, 0), part.strip()))
            pos = max(idx, 0) + len(part)
    return out


def _sentiment(sentences: List[str]) -> Tuple[Optional[str], Optional[float]]:
    if not sentences:
        return None, None
    pos = neg = 0
    for s in sentences:
        low = s.lower()
        words = set(_WORD.findall(low))
        neg_hit = sum(1 for w in _NEG if w in words) + (1 if _NEG_REC.search(s) else 0)
        pos_hit = 0 if _NEG_REC.search(s) else sum(1 for w in _POS if w in words)
        pos, neg = pos + pos_hit, neg + neg_hit
    if pos == 0 and neg == 0:
        return "neutral", 0.0
    score = round((pos - neg) / (pos + neg), 2)
    if pos and neg and abs(score) <= 0.2:
        return "mixed", score
    return ("positive" if score > 0 else "negative" if score < 0 else "neutral"), score


def _list_rank(lines: List[str], pattern: re.Pattern) -> Optional[int]:
    """1-based rank of the entity within the first list it appears in (numbered or bulleted)."""
    rank = 0
    for line in lines:
        m = _LIST_ITEM.match(line)
        if not m:
            if line.strip() and rank and not line.startswith((" ", "\t")):
                rank = 0  # a paragraph ends the current list
            continue
        rank = int(m.group(1)) if m.group(1) else rank + 1
        if pattern.search(line):
            return rank
    return None


def _entity(text: str, lines: List[str], sents: List[Tuple[int, str]], pattern: Optional[re.Pattern]) -> Dict[str, Any]:
    if pattern is None:
        return {"mentioned": False, "mention_count": 0, "first_offset": None, "list_rank": None,
                "recommended": False, "passages": []}
    hits = list(pattern.finditer(text))
    if not hits:
        return {"mentioned": False, "mention_count": 0, "first_offset": None, "list_rank": None,
                "recommended": False, "passages": []}
    mine = [s for _, s in sents if pattern.search(s)]
    rec_by_sentence = any(_REC_CUES.search(s) and not _NEG_REC.search(s) for s in mine)
    rank = _list_rank(lines, pattern)
    negated = any(_NEG_REC.search(s) for s in mine)
    return {"mentioned": True, "mention_count": len(hits), "first_offset": hits[0].start(), "list_rank": rank,
            "recommended": bool(rec_by_sentence or (rank is not None and not negated)),
            "passages": mine[:5]}


def classify_citations(urls: Iterable[Any], own_hosts: List[str], competitors: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Ownership of visibly cited sources. Items are URLs (in provider order) or normalized source
    records from ``sources.normalize`` (which carry their own position, role and canonical URL)."""
    out, seen = [], set()
    for item in urls:
        rec = item if isinstance(item, dict) else None
        clean = str((rec or {}).get("url") if rec else item or "").rstrip(".,);]>'\"")
        host = (rec or {}).get("domain") or host_of(clean)
        key = (rec or {}).get("canonical_url") or clean
        if not host or key in seen:
            continue
        seen.add(key)
        owner, comp = "third_party", None
        if any(host_matches(host, h) for h in own_hosts):
            owner = "owned"
        else:
            for c in competitors:
                if c.get("hostname") and host_matches(host, c["hostname"]):
                    owner, comp = "competitor", c["hostname"]
                    break
        row = {"url": clean, "host": host, "position": (rec or {}).get("position") or len(out) + 1,
               "ownership": owner, "competitor": comp}
        if rec:
            row.update({k: rec.get(k) for k in ("canonical_url", "state", "citation_type", "citation_role",
                                                 "retrieval_state", "title")})
        out.append(row)
    return out


def extract(text: str, citations: Iterable[str], *, brand: Dict[str, Any], competitors: List[Dict[str, Any]],
            products: Iterable[str] = (), records: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Visibility facts for one response.

    ``brand``: {"name", "aliases", "hosts"}; ``competitors``: [{"name", "hostname", "aliases"}].
    ``records``: normalized sources (``sources.normalize``); when given, only visibly cited records
    count as citations. Otherwise ``citations`` (the provider's structured list) is used. URLs typed
    into the answer text are never citations; they are returned as ``text_links``.
    """
    raw = text or ""
    own_hosts = [host_of(h) for h in brand.get("hosts") or [] if host_of(h)]
    if records is not None:
        visible = sorted((r for r in records if r.get("state") in ("cited_inline", "cited_footnote")),
                         key=lambda r: r.get("position") or 10_000)
        cites = classify_citations(visible, own_hosts, competitors)
    else:
        cites = classify_citations(list(citations or []), own_hosts, competitors)
    cited_keys = {c["url"] for c in cites}
    text_links = [u.rstrip(".,);]>'\"") for u in dict.fromkeys(_URL_RE.findall(raw)) if u.rstrip(".,);]>'\"") not in cited_keys]
    # A link is a citation, not a mention: blank URLs out (same length, so offsets hold) before matching names.
    text = _URL_RE.sub(lambda m: " " * len(m.group()), raw)
    lines = text.splitlines()
    sents = _sentences(text)

    brand_pat = _pattern(entity_terms(brand.get("name") or "", own_hosts[0] if own_hosts else "",
                                      brand.get("aliases") or []))
    b = _entity(text, lines, sents, brand_pat)
    owned = [c for c in cites if c["ownership"] == "owned"]
    b.update(cited=bool(owned), citation_position=owned[0]["position"] if owned else None,
             citation_count=len(owned))
    b["sentiment"], b["sentiment_score"] = _sentiment(b["passages"]) if b["mentioned"] else (None, None)

    comps = []
    for c in competitors:
        pat = _pattern(entity_terms(c.get("name") or "", c.get("hostname") or "", c.get("aliases") or []))
        e = _entity(text, lines, sents, pat)
        theirs = [x for x in cites if x["competitor"] and host_matches(x["host"], c.get("hostname") or "")]
        e.update(name=c.get("name") or c.get("hostname"), hostname=c.get("hostname"), cited=bool(theirs),
                 citation_position=theirs[0]["position"] if theirs else None, citation_count=len(theirs))
        e["passages"] = e["passages"][:2]
        comps.append(e)

    # Position in the response: order of first appearance among every mentioned tracked entity.
    order = sorted([("__brand__", b["first_offset"])] * b["mentioned"] +
                   [(c["hostname"], c["first_offset"]) for c in comps if c["mentioned"]], key=lambda x: x[1])
    rank = {k: i + 1 for i, (k, _) in enumerate(order)}
    b["position"] = rank.get("__brand__")
    for c in comps:
        c["position"] = rank.get(c["hostname"])

    prods = []
    for p in products:
        pat = _pattern([p]) if p and len(p.strip()) >= 3 else None
        if pat:
            prods.append({"name": p.strip(), "mentioned": bool(pat.search(text))})
    return {"method": METHOD, "brand": b, "competitors": comps, "products": prods, "citations": cites,
            "entities_mentioned": len(order), "text_links": text_links}
