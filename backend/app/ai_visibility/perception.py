"""Sentiment and attribute perception from AI answers.

Every claim is a passage of a real response: its exact character span in the stored answer, the
brand or competitor it is about, the attribute it describes (or ``overall``), a sentiment label and,
unless the label is ``uncertain``, a 0-100 score. Nothing is scored without a passage.

How a passage is cut: the answer is split into sentences (list lines count as sentences), then into
clauses at contrast words ("but", "however", "while", ";"). A clause belongs to the tracked entity it
names; a clause that names none inherits the entity of the clause before it in the same sentence; a
sentence that starts with "It/They/The company..." right after a sentence about exactly one entity
continues that entity (lower confidence).

Labels: positive, negative, neutral, mixed, uncertain. ``uncertain`` is a first-class result, never
forced into a polarity: hedged statements ("may", "might", "reportedly", "it depends"), possible
sarcasm ("so-called", "supposedly", scare quotes, "yeah right"), questions, conditionals and
comparisons between tracked brands stay uncertain and carry no score.

Score bands (Dristik's own, not a universal standard): 0-19 strongly negative, 20-39 negative,
40-59 neutral or mixed, 60-79 positive, 80-100 strongly positive.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.ai_visibility import extraction

METHOD = "perception_lexical_v2"
LABELS = ("positive", "negative", "neutral", "mixed", "uncertain")
OVERALL = "overall"

BANDS = ((80, "strongly_positive", "Strongly positive"), (60, "positive", "Positive"),
         (40, "neutral_or_mixed", "Neutral or mixed"), (20, "negative", "Negative"),
         (0, "strongly_negative", "Strongly negative"))

# attribute -> (topic terms, positive cues, negative cues). Cues also count as topic terms.
ATTRIBUTES: Dict[str, Tuple[str, Tuple[str, ...], Tuple[str, ...], Tuple[str, ...]]] = {
    "product_quality": ("Product quality",
                        ("quality", "build quality", "craftsmanship", "workmanship", "finish"),
                        ("high-quality", "high quality", "well-made", "well made", "well-built", "polished",
                         "durable", "premium quality", "top-notch", "quality work"),
                        ("low-quality", "low quality", "poor quality", "cheaply made", "flimsy", "shoddy", "defective",
                         "sloppy")),
    "pricing": ("Pricing",
                ("price", "prices", "pricing", "cost", "costs", "fee", "fees", "subscription", "plans", "rates",
                 "quote", "charges", "budget"),
                ("affordable", "inexpensive", "low-cost", "low cost", "budget-friendly", "reasonably priced",
                 "competitive pricing", "competitively priced", "transparent pricing", "free plan", "free tier",
                 "free trial", "cheap"),
                ("expensive", "pricey", "overpriced", "costly", "steep price", "hidden fees", "hidden costs",
                 "price hikes", "price increase", "high prices", "premium-priced", "not cheap")),
    "customer_support": ("Customer support",
                         ("support", "customer service", "help desk", "helpdesk", "support team", "account manager",
                          "customer care", "response time", "communication"),
                         ("responsive", "helpful", "attentive", "24/7", "prompt support", "dedicated support",
                          "excellent support", "great support", "proactive", "communicative"),
                         ("unresponsive", "slow to respond", "slow response", "poor support", "hard to reach",
                          "no support", "poor communication", "slow support", "unhelpful", "ignored")),
    "reliability": ("Reliability",
                    ("reliability", "uptime", "downtime", "stability", "track record", "consistency"),
                    ("reliable", "dependable", "stable", "consistent", "rock-solid", "proven"),
                    ("unreliable", "outage", "outages", "crashes", "buggy", "unstable", "inconsistent", "glitches",
                     "glitchy", "bugs")),
    "ease_of_use": ("Ease of use",
                    ("ease of use", "usability", "interface", "learning curve", "onboarding", "setup", "dashboard",
                     "user experience"),
                    ("easy to use", "user-friendly", "user friendly", "intuitive", "straightforward", "simple to use",
                     "easy setup", "seamless", "beginner-friendly"),
                    ("complicated", "confusing", "steep learning curve", "clunky", "cumbersome", "hard to use",
                     "difficult to use", "complex setup")),
    "performance": ("Performance",
                    ("performance", "speed", "latency", "results", "scalability", "throughput", "outcomes"),
                    ("fast", "quick", "efficient", "scalable", "high-performing", "strong results", "effective",
                     "measurable results", "proven results"),
                    ("slow", "sluggish", "laggy", "inefficient", "poor results", "ineffective", "underperforms",
                     "underperforming")),
    "innovation": ("Innovation",
                   ("innovation", "technology stack", "new features", "roadmap"),
                   ("innovative", "cutting-edge", "cutting edge", "modern", "pioneering", "forward-thinking",
                    "state-of-the-art", "ai-powered", "creative"),
                   ("outdated", "dated", "behind the times", "stagnant", "old-fashioned")),
    "trust": ("Trust",
              ("trust", "reputation", "credibility", "transparency", "privacy", "security", "compliance",
               "accreditation"),
              ("trusted", "trustworthy", "reputable", "credible", "secure", "certified", "accredited", "transparent",
               "established", "well-established", "ethical", "award-winning"),
              ("scam", "fraud", "fraudulent", "lawsuit", "lawsuits", "breach", "data leak", "untrustworthy", "shady",
               "controversy", "controversial", "misleading", "fined", "unethical", "privacy concerns",
               "security concerns")),
    "customer_satisfaction": ("Customer satisfaction",
                              ("reviews", "ratings", "rated", "satisfaction", "testimonials", "feedback",
                               "customers", "clients"),
                              ("highly rated", "top-rated", "well-reviewed", "satisfied", "loved", "praised",
                               "positive reviews", "5-star", "five-star", "happy clients", "happy customers",
                               "loyal customers", "glowing reviews"),
                              ("complaints", "negative reviews", "dissatisfied", "unhappy", "poorly rated", "low ratings",
                               "bad reviews", "criticized", "criticised", "frustrated customers")),
    "value_for_money": ("Value for money",
                        ("value", "value for money", "roi", "return on investment", "bang for the buck"),
                        ("good value", "great value", "excellent value", "worth it", "worth the price",
                         "worth the money", "cost-effective", "cost effective", "strong roi"),
                        ("poor value", "not worth", "waste of money", "overpriced for", "poor roi")),
    "delivery_experience": ("Delivery experience",
                            ("delivery", "shipping", "turnaround", "deadline", "deadlines", "timelines", "lead time",
                             "implementation", "project delivery", "execution"),
                            ("on time", "on-time", "fast delivery", "quick turnaround", "fast turnaround", "timely", "meets deadlines",
                             "on schedule", "smooth implementation"),
                            ("delays", "delayed", "late delivery", "missed deadlines", "slow delivery",
                             "slow turnaround", "behind schedule")),
    "technical_capabilities": ("Technical capabilities",
                               ("features", "integrations", "api", "capabilities", "functionality", "analytics",
                                "automation", "expertise", "technical", "tools", "toolset"),
                               ("feature-rich", "powerful", "robust", "comprehensive", "advanced", "extensive",
                                "expert", "full-service", "end-to-end", "specialized", "specialised", "data-driven"),
                               ("limited features", "limited", "lacks", "lacking", "missing", "basic features",
                                "few integrations", "no api", "bare-bones")),
}
ATTRIBUTE_LABELS = {k: v[0] for k, v in ATTRIBUTES.items()} | {OVERALL: "Overall"}

GENERIC_POS = ("excellent", "great", "good", "strong", "best", "outstanding", "impressive", "solid", "recommended",
               "leading", "popular", "well-regarded", "well regarded", "reputable", "praised", "standout",
               "exceptional", "notable", "renowned", "respected", "top choice", "go-to", "known for")
GENERIC_NEG = ("poor", "bad", "weak", "terrible", "awful", "disappointing", "mediocre", "worst", "problematic",
               "issues", "problems", "concerns", "drawbacks", "downsides", "avoid", "not recommended")
INTENSIFIERS = ("very", "extremely", "highly", "exceptionally", "incredibly", "remarkably", "consistently", "truly",
                "outstanding", "exceptional", "terrible", "awful", "worst", "best")

_NEGATOR = re.compile(r"\b(?:not|no|never|isn'?t|aren'?t|wasn'?t|weren'?t|doesn'?t|don'?t|didn'?t|without|hardly|"
                      r"barely|nor|lacks?)\b(?:\W+\w+){0,2}\W*$", re.I)
_HEDGE = re.compile(r"\b(?:may|might|could be|possibly|perhaps|reportedly|allegedly|rumou?red|unclear|uncertain|"
                    r"it depends|depending on|depends on|varies|vary|mixed reviews|not sure|hard to say|"
                    r"some say|it is said|is said to|appears to|seems to|seem to)\b", re.I)
_SARCASM = re.compile(r"(?:\b(?:so-called|supposedly|yeah,? right|oh,? great|as if|sure,? if)\b|/s\b|🙄|😂|"
                      r"[\"“'‘](?:great|amazing|best|excellent|reliable|affordable|helpful|innovative)[\"”'’])", re.I)
_CONDITIONAL = re.compile(r"^\W*(?:if|unless|when|whether|in case)\b", re.I)
_COMPARE = re.compile(r"\b(?:than|compared (?:to|with)|versus|vs\.?|relative to|unlike|whereas)\b", re.I)
_REPORTED = re.compile(r"\b(?:some|many|several|a few) (?:users|customers|clients|reviewers|people)\b|\breviews? "
                       r"(?:say|mention|note|suggest)\b", re.I)
_CONTINUATION = re.compile(r"^\W*(?:(?:however|but|also|additionally|moreover|still|unfortunately|that said|overall|"
                           r"in addition|on the other hand|notably),?\s+)?(?:it|they|its|their|the (?:company|firm|agency|platform|tool|brand|team|service|"
                           r"product|solution|provider))\b", re.I)
_CLAUSE_SPLIT = re.compile(r"\s*(?:;|,?\s+\b(?:but|however|although|though|while|whereas|yet)\b|\s+-\s+|\s+—\s+)\s*",
                           re.I)
_OUTDATED = re.compile(r"\b(?:formerly|previously|used to|once was|was known as|originally|legacy|older version|"
                       r"no longer|until (?:recently|20\d\d))\b", re.I)
_YEAR = re.compile(r"\b(?:in|as of|since|until|from) ((?:19|20)\d\d)\b", re.I)
_POSSIBLE_WRONG = re.compile(r"\b(?:discontinued|shut down|out of business|went bankrupt|defunct|ceased operations|"
                             r"no longer (?:operat|available|offer|exist)\w*|acquired by|merged with|rebranded as|"
                             r"does not offer|doesn'?t offer|no free (?:plan|trial|tier))\b", re.I)
_TRUST_ALARM = re.compile(r"\b(?:scam|fraud\w*|lawsuits?|data (?:breach|leak)|breach(?:ed)?|fined|"
                          r"privacy concerns?|security concerns?|controvers\w+|misleading|unethical)\b", re.I)


def band(score: Optional[float]) -> Optional[Dict[str, str]]:
    if score is None:
        return None
    for lo, key, label in BANDS:
        if score >= lo:
            return {"key": key, "label": label}
    return {"key": "strongly_negative", "label": "Strongly negative"}


def _rx(terms: Sequence[str]) -> Optional[re.Pattern]:
    terms = sorted({t for t in terms if t}, key=len, reverse=True)
    if not terms:
        return None
    return re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(t) for t in terms) + r")(?![\w-])", re.I)


_ATTR_TOPIC = {k: _rx(v[1] + v[2] + v[3]) for k, v in ATTRIBUTES.items()}
_ATTR_POS = {k: _rx(v[2]) for k, v in ATTRIBUTES.items()}
_ATTR_NEG = {k: _rx(v[3]) for k, v in ATTRIBUTES.items()}
_GEN_POS, _GEN_NEG, _INTENS = _rx(GENERIC_POS), _rx(GENERIC_NEG), _rx(INTENSIFIERS)


def _polar(text: str, pos: Optional[re.Pattern], neg: Optional[re.Pattern]) -> Tuple[List[str], List[str]]:
    """Cues in ``text``; a cue preceded by a negator counts toward the other pole ("not expensive")."""
    p: List[str] = []
    n: List[str] = []
    taken: List[Tuple[int, int]] = []
    for pattern, own, other in ((neg, n, p), (pos, p, n)):  # negative first: "not cheap" is listed as negative
        if pattern is None:
            continue
        for m in pattern.finditer(text):
            if any(m.start() < e and s < m.end() for s, e in taken):
                continue
            taken.append((m.start(), m.end()))
            cue = m.group(0).lower()
            if _NEGATOR.search(text[max(0, m.start() - 40):m.start()]):
                other.append(f"not {cue}")
            else:
                own.append(cue)
    return p, n


def _label_score(pos: List[str], neg: List[str], text: str) -> Tuple[str, Optional[int]]:
    if not pos and not neg:
        return "neutral", 50
    total = len(pos) + len(neg)
    s = (len(pos) - len(neg)) / total
    if pos and neg and abs(s) < 0.34:
        return "mixed", 50
    mag = min(1.0, 0.55 + 0.15 * (max(len(pos), len(neg)) - 1) + (0.25 if _INTENS and _INTENS.search(text) else 0.0))
    score = int(round(50 + 50 * s * mag))
    score = max(5, min(95, score))  # a word list cannot justify the extremes
    return ("positive" if score >= 60 else "negative" if score < 40 else "mixed" if pos and neg else "neutral"), score


def _uncertainty(text: str, entities_in_clause: int) -> Optional[str]:
    if text.rstrip().endswith("?"):
        return "question: a question, not a statement about the brand"
    if _SARCASM.search(text):
        return "possible sarcasm or irony"
    if _HEDGE.search(text):
        return "hedged: the answer qualifies the statement (may, might, reportedly, it depends)"
    if _CONDITIONAL.search(text):
        return "conditional: true only in some circumstances"
    if entities_in_clause > 1 and _COMPARE.search(text):
        return "comparison between tracked brands: which side the judgement applies to depends on context"
    return None


class _Entity:
    def __init__(self, key: str, name: str, pattern: Optional[re.Pattern]):
        self.key, self.name, self.pattern = key, name, pattern


def _entities(brand: Dict[str, Any], competitors: List[Dict[str, Any]]) -> List[_Entity]:
    own_hosts = [extraction.host_of(h) for h in brand.get("hosts") or [] if extraction.host_of(h)]
    out = [_Entity("brand", brand.get("name") or "Your brand",
                   extraction._pattern(extraction.entity_terms(brand.get("name") or "", own_hosts[0] if own_hosts else "",
                                                               brand.get("aliases") or [])))]
    for c in competitors:
        if c.get("hostname"):
            out.append(_Entity(c["hostname"], c.get("name") or c["hostname"],
                               extraction._pattern(extraction.entity_terms(c.get("name") or "", c["hostname"],
                                                                           c.get("aliases") or []))))
    return [e for e in out if e.pattern is not None]


def _clauses(sentence: str, start: int) -> List[Tuple[int, str]]:
    out, pos = [], 0
    for m in _CLAUSE_SPLIT.finditer(sentence):
        if m.start() > pos:
            out.append((start + pos, sentence[pos:m.start()]))
        pos = m.end()
    if pos < len(sentence):
        out.append((start + pos, sentence[pos:]))
    return [(s, c) for s, c in out if c.strip()]


def analyze(text: str, *, brand: Dict[str, Any], competitors: List[Dict[str, Any]],
            asked_prompt: str = "") -> Dict[str, Any]:
    """Claims for one answer. Spans index into ``text`` exactly as stored (``raw_content``)."""
    raw = text or ""
    blanked = extraction._URL_RE.sub(lambda m: " " * len(m.group()), raw)  # links are citations, not descriptions
    ents = _entities(brand, competitors)
    claims: List[Dict[str, Any]] = []
    prev_single: Optional[_Entity] = None
    for s_start, sentence in extraction._sentences(blanked):
        s_start = blanked.find(sentence, s_start)
        in_sentence = [e for e in ents if e.pattern.search(sentence)]
        continuation = None
        if not in_sentence and prev_single is not None and _CONTINUATION.search(sentence):
            continuation = prev_single
        prev_single = in_sentence[0] if len(in_sentence) == 1 else (continuation if continuation else None)
        if not in_sentence and continuation is None:
            continue
        current: Optional[_Entity] = continuation
        for c_start, clause in _clauses(sentence, s_start):
            named = [e for e in ents if e.pattern.search(clause)]
            targets = named or ([current] if current else [])
            if named:
                current = named[-1]
            for ent in targets:
                claims.extend(_clause_claims(raw, clause, c_start, ent, len(named), inherited=not named,
                                             continuation=continuation is not None))
    return {"method": METHOD, "claims": claims, "asked_prompt": asked_prompt}


def _clause_claims(raw: str, clause: str, start: int, ent: _Entity, named: int, *, inherited: bool,
                   continuation: bool) -> List[Dict[str, Any]]:
    stripped = clause.strip()
    start += clause.find(stripped)
    end = start + len(stripped)
    passage = raw[start:end]
    unsure = _uncertainty(stripped, named)
    reported = bool(_REPORTED.search(stripped))
    conf = 0.75 - (0.15 if continuation or inherited else 0.0) - (0.1 if reported else 0.0) - (0.1 if named > 1 else 0.0)
    tags: List[str] = []
    if _OUTDATED.search(stripped):
        tags.append("outdated_cue")
    years = [int(y) for y in _YEAR.findall(stripped)]
    if years and min(years) <= datetime.now(timezone.utc).year - 3:
        tags.append("outdated_cue")
    if _POSSIBLE_WRONG.search(stripped):
        tags.append("possible_inaccuracy")
    if _TRUST_ALARM.search(stripped):
        tags.append("trust_alarm")
    base = {"entity": ent.key, "entity_name": ent.name, "passage": passage, "start": start, "end": end,
            "reported_by_users": reported, "inherited": inherited or continuation}

    def make(attribute: str, pos: List[str], neg: List[str]) -> Dict[str, Any]:
        if unsure:
            lean, _ = _label_score(pos, neg, stripped)
            return {**base, "attribute": attribute, "sentiment": "uncertain", "score": None, "confidence": 0.3,
                    "uncertain_reason": unsure, "lexical_lean": lean if (pos or neg) else None,
                    "cues": {"positive": pos, "negative": neg}, "tags": list(dict.fromkeys(tags))}
        label, score = _label_score(pos, neg, stripped)
        c = conf + (0.1 if len(pos) + len(neg) >= 2 and not (pos and neg) else 0.0)
        if not pos and not neg:
            c = min(c, 0.6)  # "neutral" here means no evaluative words were found
        t = list(tags)
        if label in ("negative", "mixed") and neg:
            t.append({"pricing": "pricing_criticism", "value_for_money": "pricing_criticism",
                      "customer_support": "support_complaint", "trust": "trust_concern"}.get(attribute, ""))
        return {**base, "attribute": attribute, "sentiment": label, "score": score, "confidence": round(min(c, 0.9), 2),
                "uncertain_reason": None, "lexical_lean": None, "cues": {"positive": pos, "negative": neg},
                "tags": [x for x in dict.fromkeys(t) if x]}

    out: List[Dict[str, Any]] = []
    all_pos, all_neg = _polar(stripped, _rx(GENERIC_POS + tuple(c for v in ATTRIBUTES.values() for c in v[2])),
                              _rx(GENERIC_NEG + tuple(c for v in ATTRIBUTES.values() for c in v[3])))
    out.append(make(OVERALL, all_pos, all_neg))
    for key, (p, n) in _attribute_cues(stripped).items():
        out.append(make(key, p, n))
    if any("trust_alarm" == t for t in tags) and not any(c["attribute"] == "trust" for c in out):
        out.append(make("trust", [], [m.group(0).lower() for m in _TRUST_ALARM.finditer(stripped)]))
    return out


_SUBSEG = re.compile(r",|\s+\b(?:and|with|plus|as well as)\b\s+", re.I)


def _attribute_cues(text: str) -> Dict[str, Tuple[List[str], List[str]]]:
    """Attributes described in a clause and the cues that apply to each.

    Overlapping phrases resolve longest-first ("fast turnaround" is delivery, not "fast" performance).
    An attribute with no cue of its own takes generic praise or criticism only from its own
    sub-phrase ("excellent customer support and fast turnaround": "excellent" applies to support)."""
    found: List[Tuple[int, int, str, str]] = []  # start, end, attribute, kind
    for key, (_, topics, pos, neg) in ATTRIBUTES.items():
        for kind, terms in (("pos", pos), ("neg", neg), ("topic", topics)):
            rx = _rx(terms)
            for m in rx.finditer(text) if rx else ():
                found.append((m.start(), m.end(), key, kind))
    found.sort(key=lambda x: (-(x[1] - x[0]), x[0]))
    kept: List[Tuple[int, int, str, str]] = []
    for f in found:
        if not any(f[0] < k[1] and k[0] < f[1] for k in kept):
            kept.append(f)
    bounds = [0] + [m.end() for m in _SUBSEG.finditer(text)] + [len(text) + 1]
    seg_of = lambda i: max(j for j, b in enumerate(bounds) if b <= i)  # noqa: E731
    out: Dict[str, Tuple[List[str], List[str]]] = {}
    for start, end, key, kind in sorted(kept):
        p, n = out.setdefault(key, ([], []))
        if kind == "topic":
            continue
        cue = text[start:end].lower()
        negated = bool(_NEGATOR.search(text[max(0, start - 40):start]))
        ((n if negated else p) if kind == "pos" else (p if negated else n)).append(f"not {cue}" if negated else cue)
    for key, (p, n) in out.items():
        if p or n:
            continue
        segs = {seg_of(s) for s, _, k, _ in kept if k == key}
        for seg in segs:
            part = text[bounds[seg]:bounds[seg + 1] if seg + 1 < len(bounds) else len(text)]
            gp, gn = _polar(part, _GEN_POS, _GEN_NEG)
            p.extend(gp)
            n.extend(gn)
    return out


def summarize_observation(claims: List[Dict[str, Any]], entity: str = "brand") -> Dict[str, Any]:
    """Per-answer sentiment for an entity, from its ``overall`` passage claims."""
    mine = [c for c in claims if c["entity"] == entity and c["attribute"] == OVERALL]
    if not mine:
        return {"sentiment": None, "score": None}
    scored = [c for c in mine if c["sentiment"] != "uncertain"]
    if not scored:
        return {"sentiment": "uncertain", "score": None}
    score = round(sum(c["score"] for c in scored) / len(scored), 1)
    labels = {c["sentiment"] for c in scored}
    if "positive" in labels and "negative" in labels and 40 <= score < 60:
        label = "mixed"
    elif score >= 60:
        label = "positive"
    elif score < 40:
        label = "negative"
    else:
        label = "mixed" if "mixed" in labels else "neutral"
    return {"sentiment": label, "score": score}
