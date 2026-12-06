"""Evidence-Backed Narrative Drivers Extraction.

Clusters recurring positive, negative, and product-attribute narratives from stored
AI answers (audit GEO evaluations + Prompt Lab runs). Every narrative links directly
back to the exact supporting answers, prompts, engines, and cited URLs.
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Any, Dict, List

_NARRATIVE_THEMES: Dict[str, Dict[str, Any]] = {
    "pricing_value": {
        "label": "Pricing & Value",
        "cues": ("price", "pricing", "affordable", "expensive", "cost", "free tier", "enterprise pricing", "roi", "value"),
    },
    "ease_of_use": {
        "label": "Ease of Use & UX",
        "cues": ("easy to use", "intuitive", "user-friendly", "steep learning curve", "complex", "onboarding", "interface"),
    },
    "accuracy_evidence": {
        "label": "Data Accuracy & Evidence",
        "cues": ("accurate", "reliable", "evidence", "verified", "deterministic", "inaccurate", "outdated", "hallucinat"),
    },
    "integrations_ecosystem": {
        "label": "Integrations & Ecosystem",
        "cues": ("integration", "api", "webhook", "shopify", "wordpress", "ga4", "search console", "plugin", "connector"),
    },
    "security_compliance": {
        "label": "Security & Enterprise Governance",
        "cues": ("security", "soc 2", "gdpr", "sso", "saml", "enterprise", "compliance", "privacy", "permissions"),
    },
    "performance_scale": {
        "label": "Performance & Scale",
        "cues": ("fast", "scalable", "scale", "slow", "latency", "real-time", "automated", "automation"),
    },
    "customer_support": {
        "label": "Support & Documentation",
        "cues": ("support", "documentation", "docs", "customer service", "responsive", "community"),
    },
}

_POS_SENTENCE_CUES = (
    "strong", "best", "leading", "stands out", "excel", "ideal", "recommended", "reliable",
    "comprehensive", "accurate", "intuitive", "fast", "transparent", "verified", "popular", "trusted",
)
_NEG_SENTENCE_CUES = (
    "expensive", "limited", "lacks", "missing", "complex", "steep learning curve", "slow",
    "outdated", "drawback", "weakness", "concern", "not ideal", "harder", "costly", "basic",
)


def _split_sentences(text: str) -> List[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text or "") if len(s.strip()) >= 20]


def _classify_polarity(sentence: str) -> str:
    low = sentence.lower()
    pos = sum(1 for c in _POS_SENTENCE_CUES if c in low)
    neg = sum(1 for c in _NEG_SENTENCE_CUES if c in low)
    if neg > pos:
        return "negative"
    if pos > neg:
        return "positive"
    return "neutral"


def extract_narrative_drivers(
    brand_terms: List[str],
    answers: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Extract evidence-linked narrative drivers from stored AI answers."""
    if not answers:
        return {
            "status": "NOT_MEASURED",
            "reason": "No AI answer observations available yet. Run a GEO audit or Prompt Lab test first.",
            "answers_analyzed": 0,
            "positive_drivers": [],
            "negative_drivers": [],
            "themes": [],
            "influencing_sources": [],
        }

    clean_brand = [t.lower() for t in brand_terms if t and len(t.strip()) >= 2]
    theme_buckets: Dict[str, Dict[str, Any]] = {}
    source_influence: Dict[str, Dict[str, Any]] = defaultdict(lambda: {"url": "", "positive": 0, "negative": 0, "neutral": 0, "mentions": 0})

    for ans in answers:
        text = str(ans.get("raw_content") or ans.get("response") or "")
        if not text:
            continue
        cited_urls = list(ans.get("cited_urls") or [])
        engine = str(ans.get("engine_name") or ans.get("engine_id") or "unknown")
        prompt = str(ans.get("prompt_text") or ans.get("query") or "")

        for sent in _split_sentences(text):
            low = sent.lower()
            if clean_brand and not any(b in low for b in clean_brand):
                continue
            pol = _classify_polarity(sent)
            for theme_id, cfg in _NARRATIVE_THEMES.items():
                if any(cue in low for cue in cfg["cues"]):
                    bucket = theme_buckets.setdefault(theme_id, {
                        "theme_id": theme_id,
                        "label": cfg["label"],
                        "positive_count": 0,
                        "negative_count": 0,
                        "neutral_count": 0,
                        "total_mentions": 0,
                        "evidence": [],
                    })
                    bucket[f"{pol}_count"] += 1
                    bucket["total_mentions"] += 1
                    if len(bucket["evidence"]) < 8:
                        bucket["evidence"].append({
                            "polarity": pol,
                            "sentence": sent[:300],
                            "engine": engine,
                            "prompt": prompt[:200],
                            "cited_urls": cited_urls[:5],
                        })
                    for u in cited_urls[:5]:
                        src = source_influence[u]
                        src["url"] = u
                        src[pol] += 1
                        src["mentions"] += 1

    themes = sorted(theme_buckets.values(), key=lambda t: -t["total_mentions"])
    positive_drivers = [t for t in themes if t["positive_count"] > 0]
    negative_drivers = [t for t in themes if t["negative_count"] > 0]
    influencing_sources = sorted(source_influence.values(), key=lambda s: -s["mentions"])[:20]

    return {
        "status": "MEASURED",
        "reason": None,
        "answers_analyzed": len(answers),
        "positive_drivers": sorted(positive_drivers, key=lambda t: -t["positive_count"]),
        "negative_drivers": sorted(negative_drivers, key=lambda t: -t["negative_count"]),
        "themes": themes,
        "influencing_sources": influencing_sources,
    }
