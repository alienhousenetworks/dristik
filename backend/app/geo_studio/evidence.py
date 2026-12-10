"""Evidence-aware writing: find important factual statements, check what supports them, flag what does not.

Writers (people or models) cite evidence inline:
  ``[C:<claim_id>]``  an approved brand claim (customer-supplied fact),
  ``[S<n>]``          a research source (external page, the customer's own page),
  ``[VERIFY: …]``     a fact the writer needs someone to confirm.

The checker is deterministic. A statement *needs* evidence when it contains a statistic, a product
specification, a comparison, a quotation or testimonial, a customer success story, a reference to
research, or an absolute claim. It is *supported* only when it cites evidence that exists and every
number in it appears in that evidence. Links must point at the customer's own domains, research sources,
or approved claim evidence. A testimonial or success story must rest on an approved brand claim.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set
from urllib.parse import urlsplit

MARK = re.compile(r"\[(C:[A-Za-z0-9_\-]+|S\d+)\]")
VERIFY = re.compile(r"\[VERIFY:\s*([^\]]{1,400})\]", re.I)
LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)|(?<![(<\"'])\b(https?://[^\s)\]>\"']+)")
NUM = re.compile(r"(?<![\w.])(?:[$€£¥₹]\s?)?\d[\d,]*(?:\.\d+)?\s?(?:%|percent|x|×|k|m|bn|million|billion)?", re.I)
KINDS = [
    ("testimonial", re.compile(r"[“\"][^”\"]{12,}[”\"]\s*(?:—|-|–|,)?\s*(?:said|says|according to|—|-|–)|\btestimonial\b|\bin (?:his|her|their) words\b", re.I), "fail"),
    ("success_story", re.compile(r"\b(?:helped|enabled|allowed)\s+[A-Z][\w&.\- ]{1,40}\s+(?:to\s+)?(?:increase|reduce|grow|cut|save|boost|achieve)|\bcase study\b|\bcustomer[s]? (?:saw|reported|achieved)\b", re.I), "fail"),
    ("research_reference", re.compile(r"\baccording to\b|\b(?:study|survey|report|research|analysis|data)\s+(?:by|from|shows|found|suggests|indicates)\b|\bresearchers?\b", re.I), "fail"),
    ("statistic", re.compile(r"\d[\d,]*(?:\.\d+)?\s?(?:%|percent|x\b|×|times\b)|\b\d[\d,]*(?:\.\d+)?\+?\s?(?:[a-z\-]+\s){0,2}(?:million|billion|thousand|users|customers|clients|companies|businesses|teams|brands|countries|hours|days|weeks|minutes|employees|downloads|installs|reviews)\b|\b\d{1,3}(?:,\d{3})+\b", re.I), "fail"),
    ("specification", re.compile(r"[$€£¥₹]\s?\d|\b\d[\d,]*(?:\.\d+)?\s?(?:gb|tb|mb|ms|ghz|mah|kg|lbs?|mm|cm|inch(?:es)?|watts?|w)\b|\b(?:soc ?2|iso ?27001|gdpr|hipaa|pci[- ]dss|fedramp)\b|\b(?:certified|compliant|integrates with|supports? up to|uptime|sla)\b", re.I), "fail"),
    ("comparison", re.compile(r"\b(?:faster|cheaper|better|more (?:\w+ )?than|less than|vs\.?|versus|compared (?:to|with)|outperforms?|unlike)\b", re.I), "warn"),
    ("absolute_claim", re.compile(r"\b(?:the best|best-in-class|#1|number one|leading|the only|the first|fastest|guaranteed?|proven|award[- ]winning|world[- ]class|never fails|always)\b", re.I), "warn"),
]
_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9“\"\[(])|\n+")


def _host(u: str) -> str:
    return (urlsplit(u).hostname or "").lower().removeprefix("www.")


def _norm_num(s: str) -> str:
    s = s.lower().replace(",", "").replace(" ", "")
    s = re.sub(r"percent$", "%", s)
    s = s.lstrip("$€£¥₹")
    s = re.sub(r"\.0+(?=\D|$)", "", s)
    return s.rstrip("x×")


def numbers(text: str) -> List[str]:
    out = []
    for m in NUM.finditer(MARK.sub("", text or "")):
        raw = m.group(0).strip()
        n = _norm_num(raw)
        if re.fullmatch(r"(19|20)\d\d", n) or not re.search(r"\d", n):
            continue  # years are dates, not statistics
        out.append(n)
    return out


def _plain(n: str) -> str:
    return re.sub(r"[^\d.]", "", n)


def statements(markdown: str) -> List[Dict[str, Any]]:
    """Sentences (and list items/table cells) with their position, ignoring headings and code."""
    out: List[Dict[str, Any]] = []
    pos = 0
    for line in (markdown or "").split("\n"):
        start = pos
        pos += len(line) + 1
        s = line.strip()
        if not s or s.startswith(("#", "```", "<script", "|---", "---")):
            continue
        s = re.sub(r"^[-*+]\s+|^\d+\.\s+|^>\s*", "", s)
        cells = [c.strip() for c in s.strip("|").split("|")] if s.startswith("|") or s.count("|") >= 2 else [s]
        for cell in cells:
            for part in _SENT.split(cell):
                p = part.strip()
                if len(p) >= 4:
                    out.append({"text": p, "line_offset": start})
    return out


def check(markdown: str, *, claims: List[Dict[str, Any]], sources: List[Dict[str, Any]], own_hosts: Set[str],
          approved_urls: Optional[Set[str]] = None) -> Dict[str, Any]:
    """Evidence report for a document. ``claims`` are approved brand claims, ``sources`` research sources."""
    by_claim = {c["claim_id"]: c for c in claims}
    by_src = {s["id"]: s for s in sources}
    allowed_urls = {(s.get("url") or "").rstrip("/") for s in sources if s.get("url")} | {u.rstrip("/") for u in (approved_urls or set())}
    for c in claims:
        for e in c.get("evidence") or []:
            if e.get("url"):
                allowed_urls.add(e["url"].rstrip("/"))
    rows: List[Dict[str, Any]] = []
    for st in statements(markdown):
        text = st["text"]
        kinds = [(k, sev) for k, rx, sev in KINDS if rx.search(MARK.sub("", text))]
        marks = MARK.findall(text)
        verifies = VERIFY.findall(text)
        links = [(m.group(2) or m.group(3)) for m in LINK.finditer(text)]
        if not kinds and not marks and not verifies and not links:
            continue
        problems: List[str] = []
        support: List[Dict[str, Any]] = []
        evidence_text = []
        for mk in marks:
            if mk.startswith("C:"):
                c = by_claim.get(mk[2:])
                if not c:
                    problems.append(f"Cites [{mk}], which is not an approved brand claim (fabricated or out-of-date reference).")
                    continue
                support.append({"ref": mk, "type": "customer_fact", "subject": c.get("subject"), "statement": c.get("statement"),
                                "evidence": [e.get("url") or e.get("quote") for e in c.get("evidence") or []][:3]})
                evidence_text.append(f"{c.get('statement', '')} {c.get('value', '')} " + " ".join(str(e.get("quote") or "") for e in c.get("evidence") or []))
            else:
                s = by_src.get(mk)
                if not s:
                    problems.append(f"Cites [{mk}], which is not one of the research sources (fabricated citation).")
                    continue
                support.append({"ref": mk, "type": "customer_page" if s.get("origin") == "customer" else "external", "title": s.get("title"),
                                "url": s.get("url")})
                evidence_text.append(s.get("text") or "")
        kind_names = [k for k, _ in kinds]
        if ("testimonial" in kind_names or "success_story" in kind_names) and not any(x["type"] == "customer_fact" for x in support):
            problems.append("Testimonials and customer success stories must come from an approved brand claim; none is cited.")
        if kinds and not support and not verifies:
            problems.append("No evidence is cited for this " + " / ".join(k.replace("_", " ") for k in kind_names) + ".")
        if support:
            ev = " ".join(evidence_text).lower()
            ev_nums = {_plain(n) for n in numbers(ev)} | {_plain(_norm_num(x)) for x in re.findall(r"\d[\d,]*(?:\.\d+)?", ev)}
            missing = [n for n in numbers(text) if _plain(n) and _plain(n) not in ev_nums]
            if missing:
                problems.append(f"{', '.join(dict.fromkeys(missing))} does not appear in the cited evidence.")
        for u in links:
            u2 = u.rstrip("/.,;")
            if _host(u2) in own_hosts or u2.rstrip("/") in allowed_urls:
                continue
            problems.append(f"Links to {u2}, which is not one of your domains, a research source or approved evidence (possible invented citation).")
        severity = "fail" if any(sev == "fail" for _, sev in kinds) or any("fabricated" in p or "invented" in p or "Testimonials" in p for p in problems) else "warn"
        if verifies:
            state = "needs_verification"
        elif problems:
            state = "unsupported"
        elif support:
            state = "supported"
        else:
            state = "no_claim"
        if state == "no_claim":
            continue
        origin = sorted({x["type"] for x in support})
        rows.append({"text": re.sub(r"\s+([.,;:!?])", r"\1", MARK.sub("", text)).strip(), "raw": text, "kinds": kind_names, "state": state, "severity": severity if state != "supported" else None,
                     "support": support, "origin": origin, "problems": problems, "verification_requests": verifies})
    unsupported = [r for r in rows if r["state"] == "unsupported"]
    verify = [r for r in rows if r["state"] == "needs_verification"]
    blocking = [r for r in unsupported if r["severity"] == "fail"] + verify
    status = "fail" if blocking else ("warn" if unsupported else "pass")
    return {"status": status, "statements": rows,
            "counts": {"checked": len(rows), "supported": sum(r["state"] == "supported" for r in rows), "unsupported": len(unsupported),
                       "needs_verification": len(verify), "customer_facts": sum("customer_fact" in r["origin"] for r in rows),
                       "external": sum("external" in r["origin"] for r in rows)},
            "method": "Statements with statistics, specifications, comparisons, quotations, success stories, research references or absolute "
                      "claims must cite an approved brand claim [C:id] or a research source [S#]; every number must appear in the cited "
                      "evidence; links must be your domains, research sources or approved evidence. [VERIFY: …] blocks until resolved."}


def brand_compliance(markdown: str, profile: Optional[Dict[str, Any]], *, market: str = "") -> Dict[str, Any]:
    """Deterministic checks against the approved brand profile; what cannot be machine-checked is listed for the reviewer."""
    text = MARK.sub("", markdown or "")
    low = text.lower()
    findings: List[Dict[str, Any]] = []
    manual: List[str] = []
    if not profile:
        return {"status": "fail", "findings": [{"severity": "fail", "message": "No approved brand profile: tone, positioning and terminology cannot be applied. "
                                                                              "Approve a profile in the Brand Knowledge Vault."}], "manual_checks": [], "used_terms": []}
    for term in profile.get("forbidden_terminology") or []:
        hits = [m.start() for m in re.finditer(r"(?<!\w)" + re.escape(term.lower()) + r"(?!\w)", low)]
        if hits:
            findings.append({"severity": "fail", "message": f"Uses forbidden term “{term}” ({len(hits)}×).", "term": term, "offsets": hits[:10]})
    for r in profile.get("compliance_restrictions") or []:
        quoted = re.findall(r"[“\"']([^“”\"']{2,60})[”\"']", r)
        bad = [q for q in quoted if re.search(r"(?<!\w)" + re.escape(q.lower()) + r"(?!\w)", low)]
        if bad and re.search(r"\b(never|don't|do not|must not|avoid|no)\b", r, re.I):
            findings.append({"severity": "fail", "message": f"Breaks the restriction “{r}”: uses {', '.join(bad)}."})
        else:
            manual.append(f"Compliance: {r}")
    used = [t for t in profile.get("approved_terminology") or [] if t.lower() in low]
    name = profile.get("brand_name") or ""
    if name:
        variants = {m.group(0) for m in re.finditer(re.escape(name), text, re.I)}
        wrong = sorted(v for v in variants if v != name)
        if wrong:
            findings.append({"severity": "warn", "message": f"Brand name written as {', '.join(wrong)}; the approved form is “{name}”."})
        if name.lower() not in low:
            findings.append({"severity": "warn", "message": f"The brand name “{name}” does not appear."})
    if profile.get("brand_tone"):
        manual.append(f"Tone matches: {profile['brand_tone']}")
    if profile.get("brand_positioning"):
        manual.append(f"Positioning is consistent with: {profile['brand_positioning'][:300]}")
    icps = [i.get("name") for i in profile.get("ideal_customer_profiles") or [] if isinstance(i, dict) and i.get("name")]
    if icps:
        manual.append(f"Written for the target customer: {', '.join(icps[:4])}")
    if market:
        manual.append(f"Correct for the target market: {market}")
    status = "fail" if any(f["severity"] == "fail" for f in findings) else ("warn" if findings else "pass")
    return {"status": status, "findings": findings, "manual_checks": manual, "used_terms": used}


def strip_markers(markdown: str, sources: List[Dict[str, Any]]) -> str:
    """Publishable text: evidence markers removed, cited external sources listed at the end."""
    cited = [s for s in sources if s.get("origin") == "external" and s.get("url") and f"[{s['id']}]" in (markdown or "")]
    out = MARK.sub("", markdown or "")
    out = re.sub(r"[ \t]+([.,;:!?])", r"\1", out)
    out = re.sub(r"[ \t]{2,}", " ", out)
    if cited:
        out = out.rstrip() + "\n\n## Sources\n\n" + "\n".join(f"- [{s['title']}]({s['url']})" for s in cited) + "\n"
    return out
