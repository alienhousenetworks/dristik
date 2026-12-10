"""Citation Readiness Engine: how well one page answers one prompt.

Twelve factors, each 0–100 with the evidence it was scored on. Relevance is measured with terms (BM25 over
heading-scoped passages, light stemming, no synonyms), so the result is reproducible and explainable; it
does not understand paraphrase the way an embedding model would, and the factor says so.

Entity coverage and topical completeness compare the page with the pages AI engines actually cited for the
prompt, when there are any. Without them the expected entities and subtopics come from the prompt alone and
the factor is marked ``basis: prompt_only``.

The total is a deterministic readiness score, not a probability of being cited.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from app.readiness import grader as g
from app.readiness.extract import clean, is_question, sentences, words

CITATION_VERSION = "citation-1.0"
FACTORS: Dict[str, Dict[str, Any]] = {
    "direct_answerability": {"label": "Direct answerability", "weight": 15},
    "question_alignment": {"label": "Question-to-answer alignment", "weight": 10},
    "relevance": {"label": "Relevance (term-based)", "weight": 10},
    "entity_coverage": {"label": "Entity coverage", "weight": 10},
    "evidence_quality": {"label": "Evidence quality", "weight": 8},
    "structured_data": {"label": "Structured data completeness", "weight": 7},
    "clarity": {"label": "Content clarity", "weight": 8},
    "token_efficiency": {"label": "Token efficiency", "weight": 5},
    "topical_completeness": {"label": "Topical completeness", "weight": 10},
    "freshness": {"label": "Content freshness", "weight": 7},
    "source_credibility": {"label": "Source credibility", "weight": 5},
    "supporting_references": {"label": "Supporting references", "weight": 5},
}
STOP = set("""a an the and or but if of to in on at by for with from as is are was were be been being do does did
have has had this that these those it its into about over under than then so such can could should would will
what which who whom whose how why when where i you we they he she me my our your their them us vs versus not no
best top good great most more less any all some one two get use using used need want find there here also just
like out up down off very really much many each other own same make made""".split())


def stem(w: str) -> str:
    for suf in ("ies", "ing", "ed", "es", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)] + ("y" if suf == "ies" else "")
    return w


def terms(text: str) -> List[str]:
    return [stem(t) for t in re.findall(r"[a-z0-9][a-z0-9+#.\-]*[a-z0-9+#]|[a-z0-9]", (text or "").lower()) if t not in STOP]


# ------------------------------------------------------------------------------ passage retrieval
def bm25(query: Sequence[str], docs: List[List[str]], k1: float = 1.4, b: float = 0.75) -> List[float]:
    n = len(docs)
    if not n or not query:
        return [0.0] * n
    avg = sum(len(d) for d in docs) / n or 1.0
    df = Counter(t for d in docs for t in set(d))
    out = []
    for d in docs:
        tf = Counter(d)
        s = 0.0
        for q in set(query):
            if tf[q]:
                idf = math.log(1 + (n - df[q] + 0.5) / (df[q] + 0.5))
                s += idf * tf[q] * (k1 + 1) / (tf[q] + k1 * (1 - b + b * len(d) / avg))
        out.append(s)
    return out


def best_passages(doc: Dict[str, Any], prompt: str, k: int = 3) -> List[Dict[str, Any]]:
    ps = g.passages(doc)
    q = terms(prompt)
    toks = [terms(p["heading"] + " " + p["text"]) for p in ps]
    scores = bm25(q, toks)
    qs = set(q)
    ranked = []
    for i, (p, s) in enumerate(zip(ps, scores)):
        cov = len(qs & set(toks[i])) / len(qs) if qs else 0.0
        ranked.append({"index": i, "heading": p["heading"][:200], "text": p["text"][:900], "bm25": round(s, 3),
                       "term_coverage": round(cov, 3), "links": p["links"][:3]})
    ranked.sort(key=lambda r: (-r["bm25"], r["index"]))
    return ranked[:k]


# ------------------------------------------------------------------------------ expected entities and subtopics
_ENTITY = re.compile(r"\b([A-Z][a-zA-Z0-9&+.\-]{1,}(?:\s+[A-Z][a-zA-Z0-9&+.\-]{1,}){0,3})\b")


def _entity_spans(text: str) -> Tuple[Counter, Counter]:
    """(names found mid-sentence, single capitalised words found only at a sentence start)."""
    mid: Counter = Counter()
    initial: Counter = Counter()
    for snt in sentences(text)[:2000] or ([text] if text else []):
        for m in _ENTITY.finditer(snt):
            e = m.group(1).strip(" .-")
            if len(e) < 2 or e.lower() in STOP:
                continue
            if m.start() == 0 and " " not in e and not e.isupper():
                initial[e] += 1  # capitalised anyway; a name only if it also appears mid-sentence
            else:
                mid[e] += 1
    return mid, initial


def entities(text: str) -> Counter:
    """Capitalised names and acronyms: a cheap, deterministic named-entity pass."""
    mid, initial = _entity_spans(text)
    return mid + Counter({e: n for e, n in initial.items() if e in mid})


def doc_entities(doc: Dict[str, Any], known: Iterable[str] = ()) -> Counter:
    """Entities block by block, so a heading is never read as the start of the next sentence. A word that only
    ever starts sentences counts when this or another compared document uses it mid-sentence (``known``)."""
    mid: Counter = Counter()
    initial: Counter = Counter()
    for b in (doc.get("blocks") or [])[:1500] or [{"text": doc.get("main_text") or ""}]:
        m, i = _entity_spans(b["text"])
        mid.update(m)
        initial.update(i)
    names = set(mid) | set(known)
    return mid + Counter({e: n for e, n in initial.items() if e in names})


def expected_entities(prompt: str, competitor_docs: Sequence[Dict[str, Any]], brand: Optional[str] = None) -> List[str]:
    """Entities in the prompt, plus those that at least two cited pages (or the only one) mention."""
    want: List[str] = [e for e in entities(prompt[0].lower() + prompt[1:] if prompt else "")]
    if competitor_docs:
        known: set = set()
        for d in competitor_docs:
            for b in (d.get("blocks") or [])[:1500]:
                known |= set(_entity_spans(b["text"])[0])
        per = [set(doc_entities(d, known)) for d in competitor_docs]
        need = 2 if len(per) >= 2 else 1
        cnt = Counter(e for s in per for e in s)
        own = {(brand or "").lower()} | {(d.get("brand") or "").lower() for d in competitor_docs}
        for e, n in cnt.most_common(60):
            if n >= need and e.lower() not in own:
                want.append(e)
    seen, out = set(), []
    for e in want:
        if e.lower() not in seen:
            seen.add(e.lower())
            out.append(e)
    return out[:25]


def subtopics(prompt: str, competitor_docs: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Subtopics: H2/H3 headings of the cited pages grouped by their key terms, or the prompt's own terms."""
    groups: Dict[str, Dict[str, Any]] = {}
    for d in competitor_docs:
        for h in d.get("headings") or []:
            if h["level"] not in (2, 3):
                continue
            key_terms = [t for t in terms(h["text"]) if len(t) > 2][:4]
            if not key_terms:
                continue
            key = " ".join(sorted(key_terms[:2]))
            grp = groups.setdefault(key, {"label": h["text"][:120], "terms": key_terms, "sources": set()})
            grp["sources"].add(d.get("url"))
    need = 2 if len(competitor_docs) >= 2 else 1
    out = [{"label": v["label"], "terms": v["terms"], "sources": sorted(x for x in v["sources"] if x)}
           for v in groups.values() if len(v["sources"]) >= need]
    out.sort(key=lambda x: (-len(x["sources"]), x["label"]))
    if not out:
        out = [{"label": t, "terms": [t], "sources": []} for t in dict.fromkeys(terms(prompt)) if len(t) > 2]
    return out[:20]


def _covered(topic: Dict[str, Any], page_terms: set, heading_terms: set) -> bool:
    ts = [t for t in topic["terms"] if len(t) > 2]
    if not ts:
        return False
    hits = sum(1 for t in ts if t in page_terms)
    return hits / len(ts) >= 0.6 or any(t in heading_terms for t in ts[:1])


# ------------------------------------------------------------------------------ factors
def _f(key: str, score: Optional[float], detail: str, evidence: Any = None, basis: Optional[str] = None) -> Dict[str, Any]:
    return {"key": key, "label": FACTORS[key]["label"], "weight": FACTORS[key]["weight"],
            "score": None if score is None else round(max(0.0, min(100.0, score)), 1), "detail": detail,
            "evidence": evidence, "basis": basis}


def _check(result: Dict[str, Any], dim: str, cid: str) -> Optional[Dict[str, Any]]:
    return next((c for c in result["dimensions"][dim]["checks"] if c["id"] == cid), None)


def _cs(c: Optional[Dict[str, Any]]) -> Optional[float]:
    return None if not c or c["score"] is None or c["status"] not in ("pass", "warn", "fail") else c["score"] * 100


def evaluate(doc: Dict[str, Any], readiness: Dict[str, Any], prompt: str, *,
             competitor_docs: Sequence[Dict[str, Any]] = (), brand: Optional[str] = None) -> Dict[str, Any]:
    """Score ``doc`` (already graded as ``readiness``) for ``prompt``. Pure and deterministic."""
    prompt = clean(prompt)[:500]
    q = terms(prompt)
    qs = set(q)
    top = best_passages(doc, prompt)
    main_terms = set(terms(doc.get("main_text") or ""))
    heading_terms = set(terms(" ".join(h["text"] for h in doc.get("headings") or []) + " " + (doc.get("title") or "")))
    factors: List[Dict[str, Any]] = []

    # 1. Direct answerability: the best passage covers the prompt and opens with a short, standalone sentence.
    if top and top[0]["bm25"] > 0:
        p = top[0]
        first = (sentences(p["text"]) or [p["text"]])[0]
        short = words(first) <= 40
        standalone = not g._PRONOUN_START.match(first)
        score = 100 * p["term_coverage"] * (1.0 if short else 0.6) * (1.0 if standalone else 0.7)
        factors.append(_f("direct_answerability", score, f"Best passage covers {p['term_coverage']:.0%} of the prompt's terms; its first "
                          f"sentence is {words(first)} words" + ("" if standalone else " and leans on earlier text") + ".",
                          {"passage": p, "first_sentence": first[:300]}))
    else:
        factors.append(_f("direct_answerability", 0, "No passage on the page mentions the prompt's terms.", {"passage": None}))

    # 2. Question-to-answer alignment: a heading that asks (or names) what the prompt asks.
    best_h, best_cov = None, 0.0
    for h in doc.get("headings") or []:
        ht = set(terms(h["text"]))
        cov = len(qs & ht) / len(qs) if qs else 0.0
        if cov > best_cov:
            best_h, best_cov = h["text"], cov
    bonus = 15 if best_h and is_question(best_h) else 0
    factors.append(_f("question_alignment", 100 * best_cov + bonus if best_h else 0,
                      f"Closest heading: “{best_h}” ({best_cov:.0%} of the prompt's terms)." if best_h else "No heading uses the prompt's terms.",
                      {"heading": best_h, "coverage": round(best_cov, 3)}))

    # 3. Relevance: prompt terms in the title, headings and body.
    if qs:
        body_cov = len(qs & main_terms) / len(qs)
        head_cov = len(qs & heading_terms) / len(qs)
        score = 100 * (0.6 * body_cov + 0.4 * head_cov)
        missing = sorted(qs - main_terms)
        factors.append(_f("relevance", score, f"{body_cov:.0%} of the prompt's terms appear in the content, {head_cov:.0%} in the title "
                          "and headings. Term matching does not credit synonyms or paraphrase.",
                          {"prompt_terms": sorted(qs), "missing_terms": missing}, basis="terms"))
    else:
        factors.append(_f("relevance", None, "The prompt has no content words.", basis="terms"))

    # 4. Entity coverage.
    want = expected_entities(prompt, competitor_docs, brand)
    text_l = (doc.get("main_text") or "").lower()
    if want:
        have = [e for e in want if e.lower() in text_l]
        miss = [e for e in want if e.lower() not in text_l]
        factors.append(_f("entity_coverage", 100 * len(have) / len(want), f"Mentions {len(have)} of {len(want)} expected names "
                          f"(products, organisations, standards)." + (f" Missing: {', '.join(miss[:6])}." if miss else ""),
                          {"expected": want, "present": have, "missing": miss},
                          basis="cited_pages" if competitor_docs else "prompt_only"))
    else:
        factors.append(_f("entity_coverage", None, "No named entities expected: the prompt names none and no cited pages were compared.",
                          basis="prompt_only"))

    # 5–8, 10, 12. From the readiness checks of the same page.
    ev = [_cs(_check(readiness, "trust", c)) for c in ("statistics", "attribution", "unsupported_claims")]
    ev += [_cs(_check(readiness, "quotability", "supporting_evidence"))]
    ev_m = [x for x in ev if x is not None]
    factors.append(_f("evidence_quality", sum(ev_m) / len(ev_m) if ev_m else None,
                      "Figures, their sources and the absence of unsupported claims (from the readiness grade).",
                      {"statistics": ev[0], "attribution": ev[1], "unsupported_claims": ev[2], "supporting_evidence": ev[3]}))
    factors.append(_f("structured_data", readiness["dimensions"]["structured_data"]["score"],
                      "Structured data dimension of the readiness grade.",
                      {"checks": [c["id"] + ": " + c["status"] for c in readiness["dimensions"]["structured_data"]["checks"]]}))
    all_s = [s for p in g.passages(doc) for s in sentences(p["text"])]
    if all_s:
        avg = sum(words(s) for s in all_s) / len(all_s)
        pron = sum(1 for s in all_s if g._PRONOUN_START.match(s)) / len(all_s)
        hype = sum(1 for s in all_s if g._HYPE.search(s)) / len(all_s)
        len_score = 100 if 10 <= avg <= 24 else max(0, 100 - 5 * (avg - 24)) if avg > 24 else 70
        score = len_score * (1 - min(0.5, pron)) * (1 - min(0.5, hype))
        factors.append(_f("clarity", score, f"Average sentence {avg:.0f} words; {pron:.0%} of sentences start with a pronoun; "
                          f"{hype:.0%} use promotional wording.", {"average_sentence_words": round(avg, 1),
                                                                   "pronoun_start_share": round(pron, 3), "promotional_share": round(hype, 3)}))
    else:
        factors.append(_f("clarity", 0, "No sentences to read."))
    factors.append(_f("token_efficiency", readiness["dimensions"]["token_efficiency"]["score"],
                      "Token efficiency dimension of the readiness grade."))

    # 9. Topical completeness.
    tops = subtopics(prompt, competitor_docs)
    if tops:
        covered = [t for t in tops if _covered(t, main_terms, heading_terms)]
        miss = [t["label"] for t in tops if t not in covered]
        factors.append(_f("topical_completeness", 100 * len(covered) / len(tops),
                          f"Covers {len(covered)} of {len(tops)} subtopics" + (" that the cited pages cover." if competitor_docs else " in the prompt.")
                          + (f" Missing: {'; '.join(miss[:5])}." if miss else ""),
                          {"subtopics": tops, "covered": [t["label"] for t in covered], "missing": miss},
                          basis="cited_pages" if competitor_docs else "prompt_only"))
    else:
        factors.append(_f("topical_completeness", None, "No subtopics to compare against.", basis="prompt_only"))

    fr = _check(readiness, "trust", "freshness")
    factors.append(_f("freshness", _cs(fr), fr["detail"] if fr else "Not measured.", fr["evidence"] if fr else None))
    cred = []
    for dim, cid in (("trust", "author"), ("crawlability", "canonical"), ("structured_data", "schema_organization"),
                     ("crawlability", "http_status")):
        c = _check(readiness, dim, cid)
        if c and c["score"] is not None and c["status"] in ("pass", "warn", "fail"):
            cred.append((cid, c["score"] * 100))
    url = doc.get("url") or ""
    if url.startswith("http"):
        cred.append(("https", 100.0 if url.startswith("https://") else 0.0))
    factors.append(_f("source_credibility", sum(s for _, s in cred) / len(cred) if cred else None,
                      "Author or publisher, canonical URL, organisation markup and HTTPS (from the readiness grade).",
                      dict(cred)))
    refs = _check(readiness, "trust", "external_references")
    factors.append(_f("supporting_references", _cs(refs), refs["detail"] if refs else "Not measured.",
                      refs["evidence"] if refs else None))

    scored = [(f["weight"], f["score"]) for f in factors if f["score"] is not None]
    total = round(sum(w * s for w, s in scored) / sum(w for w, _ in scored), 1) if scored else None
    return {
        "citation_version": CITATION_VERSION,
        "prompt": prompt,
        "url": doc.get("url"),
        "score": total,
        "band": g.band(total),
        "factors": factors,
        "best_passages": top,
        "compared_with": [d.get("url") for d in competitor_docs],
        "note": "Citation readiness is a deterministic quality score for this prompt. It is not the probability of being cited.",
    }


def match_page(prompt: str, docs: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Rank the customer's pages for a prompt by BM25 over title, headings and text."""
    docs = list(docs)
    q = terms(prompt)
    toks = [terms((d.get("title") or "") + " " + " ".join(h["text"] for h in d.get("headings") or []) + " "
                  + (d.get("main_text") or "")[:20000]) for d in docs]
    sc = bm25(q, toks)
    ranked = sorted(zip(docs, sc), key=lambda x: (-x[1], x[0].get("url") or ""))
    return [{"url": d.get("url"), "title": d.get("title"), "score": round(s, 3)} for d, s in ranked if s > 0]
