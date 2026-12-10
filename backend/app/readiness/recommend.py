"""Recommendations: one per failing or weak check, each traceable to its evidence.

Every recommendation carries the nine fields the improvement queue needs: finding, affected URL, related
prompt, evidence, business impact, suggested correction, priority, expected measurable outcome and the
validation procedure. The expected outcome is computed, not guessed: the overall readiness score the page
would have if that one check passed (``grader.what_if``), and for prompt-level gaps the citation readiness
factor that would move.

Priority = severity of the check × weight of its dimension × importance of the page (observed citations,
prompts it is the best page for, page type). P1 is fixed first.
"""
from __future__ import annotations

import hashlib
from typing import Any, Dict, List, Optional, Sequence

from app.readiness import grader as g

# check id -> (suggested correction, business impact)
RULES: Dict[str, tuple] = {
    "http_status": ("Make the URL answer 200 OK, or redirect it permanently (301) to the page that replaced it and update links.",
                    "A page that does not answer 200 cannot be crawled, indexed or cited."),
    "redirects": ("Link and list the final URL directly so it is reached without intermediate redirects.",
                  "Each extra redirect delays crawling and some AI fetchers give up after a few."),
    "indexing": ("Remove noindex / nosnippet / max-snippet:0 from the meta robots tag and X-Robots-Tag header if the page should be found and quoted.",
                 "Search indexes, and AI answers built on them, drop or refuse to quote the page."),
    "robots_search": ("Remove the robots.txt rule that blocks Googlebot or Bingbot from this path (AI Robots Manager → Policy).",
                      "Google AI Overviews and Microsoft Copilot answer from these indexes; a blocked page is invisible to them."),
    "ai_crawlers": ("Allow the AI search and answer crawlers listed in the evidence for this path (AI Robots Manager → Policy). Training crawlers can stay blocked.",
                    "Assistants that cannot fetch the page cannot cite it."),
    "blocked_resources": ("Allow Googlebot to fetch the scripts and stylesheets listed so the page renders as visitors see it.",
                          "Google renders the page without them and may miss content or layout."),
    "canonical": ("Add one <link rel=\"canonical\"> pointing to this URL, or confirm the page is meant to defer to the canonical shown.",
                  "Engines choose which URL to cite from the canonical; a wrong one sends citations elsewhere."),
    "sitemap": ("Add the URL to the XML sitemap with an accurate <lastmod>.",
                "Pages missing from the sitemap are discovered and refreshed more slowly."),
    "rendering": ("Render the main content on the server (SSR or static HTML) so it is in the HTML response.",
                  "GPTBot, ClaudeBot and PerplexityBot read the HTML only; content drawn by JavaScript is invisible to them."),
    "main_content": ("Wrap the primary content in <main> (or <article>) and make sure it has enough substance to answer questions.",
                     "Extractors that cannot find the main content quote navigation or nothing."),
    "semantic_html": ("Use <main>, <article>, <section>, <header>, <nav>, <footer> and <time> instead of generic <div> elements.",
                      "Semantic elements tell parsers which text is content and which is chrome."),
    "headings": ("Use exactly one H1 and nest H2/H3 in order without skipping levels; give long sections their own headings.",
                 "Headings are how answer engines segment a page into answerable passages."),
    "paragraphs": ("Split paragraphs longer than 200 words into focused paragraphs of 40–120 words.",
                   "Long paragraphs are hard to quote; engines prefer self-contained passages."),
    "tables": ("Give every data table a header row (<th>) and avoid nested or single-column layout tables.",
               "Without headers, extracted table rows lose their meaning."),
    "lists": ("Mark up bullet points as <ul>/<ol> with <li> items instead of typed characters.",
              "Real lists are extracted as lists; typed bullets become run-on text."),
    "faq_structure": ("Put each question in a heading, <summary> or <dt> with its answer directly after it.",
                      "Engines match prompts to questions; unstructured Q&A is matched less reliably."),
    "navigation_overhead": ("Reduce repeated header, mega-menu and footer text, or move it out of the main HTML.",
                            "Navigation text dilutes the page and consumes crawler token budgets."),
    "duplicate_content": ("Consolidate near-duplicate pages (canonical or merge) and remove repeated paragraphs.",
                          "Engines pick one of the duplicates and may cite a page you did not choose."),
    "schema_syntax": ("Fix the JSON-LD syntax errors shown in the evidence and validate with the Schema.org validator.",
                      "A JSON-LD block that does not parse is ignored entirely."),
    "schema_coverage": ("Add the missing schema types for this page type (see evidence).",
                        "Structured data states the page's entity, author and dates unambiguously to machines."),
    "schema_organization": ("Complete the Organization markup (name, url, logo, sameAs) and make sure the name matches the visible brand.", ""),
    "schema_product": ("Complete the Product markup (name, offers with price and currency, brand) and make the marked-up price visible on the page.", ""),
    "schema_article": ("Complete the Article markup (headline matching the H1, author, datePublished, dateModified, image, publisher).", ""),
    "schema_breadcrumblist": ("Give every breadcrumb item a position and name, ending with the current page.", ""),
    "schema_service": ("Complete the Service markup (name, provider, serviceType, areaServed) consistent with the page.", ""),
    "schema_faqpage": ("Mark up only questions and answers that are visible on the page.", ""),
    "schema_aggregaterating": ("Mark up ratings that are shown on the page, with ratingCount; do not mark up reviews of your own business.", ""),
    "schema_review": ("Mark up only real, visible reviews of the item, with author and rating.", ""),
    "content_ratio": ("Move inline scripts and styles to external files and remove unused markup so content is a larger share of the HTML.",
                      "Crawlers with size limits read less of the content."),
    "html_size": ("Reduce the HTML size (inline data, repeated components, embedded SVG).",
                  "Some AI fetchers truncate large pages; content late in the HTML is lost."),
    "nav_tokens": ("Trim navigation and footer text that repeats on every page.", "Less boilerplate means more of each crawl is content."),
    "repeated_markup": ("Replace repeated inline SVG with <use> references or images, and reduce utility-class bloat.",
                        "Repeated markup inflates every fetch without adding content."),
    "content_position": ("Place the main content early in the HTML, before large navigation or promotional blocks.",
                         "Readers that take the first part of a page see the content instead of navigation."),
    "author": ("Show the author's name with a link to an author page, and add author to the Article markup.",
               "Answer engines weigh who stands behind a claim; anonymous pages are cited less for expert topics."),
    "published_date": ("Show the publication date in a <time datetime> element and in datePublished.",
                       "Engines cannot tell whether undated content is current."),
    "modified_date": ("Show the last-updated date and add dateModified when content changes materially.",
                      "Recently updated pages are preferred for changing topics."),
    "freshness": ("Review and update the content, then update dateModified.",
                  "Stale content loses to recent sources in AI answers on changing topics."),
    "external_references": ("Cite and link the primary sources behind the page's claims.",
                            "Sources let engines verify claims and make the page a safer citation."),
    "statistics": ("Add specific, sourced figures (numbers, percentages, dates) that support the page's main points.",
                   "Specific facts are the sentences AI answers quote most."),
    "attribution": ("Name or link the source of each figure next to it (“according to …”).",
                    "Unattributed figures are hard to trust and to quote."),
    "unsupported_claims": ("Replace superlatives with verifiable facts, or support each with a figure or a source.",
                           "Engines avoid quoting promotional claims they cannot verify."),
    "definitions": ("Open the page or section with one plain sentence that defines the subject (“X is a …”).",
                    "Definitions are among the most frequently quoted sentences in AI answers."),
    "direct_answers": ("Answer each question heading in the first sentence below it, in 40 words or fewer, then elaborate.",
                       "Answer engines lift short, direct answers; buried answers are skipped."),
    "specific_facts": ("Replace general statements with specific ones: numbers, names, dates, conditions.",
                       "Specific statements are quotable; generic ones are not."),
    "comparisons": ("Add a comparison table with a header row (criteria as columns, options as rows).",
                    "Engines reproduce comparison tables directly in answers."),
    "supporting_evidence": ("Back key passages with a figure, an example or a source.", "Evidence makes passages safer to cite."),
    "concise_passages": ("Rewrite key paragraphs as self-contained passages of 25–120 words that name their subject instead of “it” or “this”.",
                         "Self-contained passages can be quoted without the surrounding text."),
}
FACTOR_RULES: Dict[str, tuple] = {
    "direct_answerability": "Add a passage that answers the prompt in its first sentence (40 words or fewer), under a heading that asks the question.",
    "question_alignment": "Add a heading phrased like the prompt (as a question) with the answer directly below it.",
    "relevance": "Cover the prompt's missing terms (see evidence) where they belong in the content.",
    "entity_coverage": "Mention the missing entities that the cited pages cover, where they are relevant to your offering.",
    "topical_completeness": "Add sections for the missing subtopics that the cited pages cover.",
    "evidence_quality": "Add sourced figures and remove unsupported claims.",
    "clarity": "Shorten sentences and replace pronoun openings with the subject's name.",
    "freshness": "Update the content and its dateModified.",
    "source_credibility": "Show the author or publisher, a self canonical and Organization markup.",
    "supporting_references": "Link the primary sources behind the claims.",
    "structured_data": "Fix and complete the page's structured data.",
    "token_efficiency": "Reduce markup and boilerplate around the content.",
}
SEVERITY = {"fail": 1.0, "warn": 0.5}
TYPE_IMPORTANCE = {"home": 1.0, "pricing": 1.0, "product": 0.95, "service": 0.95, "comparison": 0.9, "docs": 0.8,
                   "article": 0.75, "faq": 0.75, "about": 0.6, "other": 0.5}


def rec_key(url_key: str, check_id: str, prompt_id: Optional[str]) -> str:
    return hashlib.sha256(f"{url_key}|{check_id}|{prompt_id or ''}".encode()).hexdigest()[:24]


def _priority(score: float) -> str:
    return "P1" if score >= 0.6 else "P2" if score >= 0.35 else "P3"


def importance(ptype: str, citations: int, prompts: int) -> float:
    return min(1.0, TYPE_IMPORTANCE.get(ptype, 0.5) + 0.05 * min(citations, 6) + 0.05 * min(prompts, 4))


def from_grade(grade_row: Dict[str, Any], *, citations: int = 0, prompts: Sequence[Dict[str, Any]] = ()) -> List[Dict[str, Any]]:
    """Recommendations for every failing or weak check of one stored grade."""
    res = grade_row["result"]
    url, ukey = grade_row["url"], grade_row["url_key"]
    ptype = res["page_type"]
    imp = importance(ptype, citations, len(prompts))
    related = prompts[0] if prompts else None
    out = []
    for dk, dim in res["dimensions"].items():
        for c in dim["checks"]:
            if c["status"] not in SEVERITY:
                continue
            fix, impact = RULES.get(c["id"], ("Resolve the issue shown in the evidence.", ""))
            if c["id"].startswith("schema_") and not impact:
                impact = "Markup that is incomplete or disagrees with the page is ignored or distrusted by search and AI systems."
            after = g.what_if(res, c["id"], dk)
            gain = None if after is None or res.get("overall") is None else round(after - res["overall"], 1)
            raw = SEVERITY[c["status"]] * (0.5 + dim["weight"] / 40) * c["weight"] / 2 * imp
            pr = _priority(min(1.0, raw))
            impact_txt = impact + (f" This page was cited in {citations} observed AI answer(s)." if citations else "") \
                + (f" It is the best page for {len(prompts)} tracked prompt(s)." if prompts else "")
            out.append({
                "rec_key": rec_key(ukey, c["id"], None),
                "kind": "readiness",
                "check_id": c["id"], "dimension": dk, "status_at_finding": c["status"],
                "finding": f"{c['label']}: {c['detail']}",
                "url": url, "url_key": ukey,
                "prompt_id": related.get("prompt_id") if related else None,
                "prompt_text": related.get("prompt_text") if related else None,
                "evidence": {"grade_id": grade_row["grade_id"], "check": c["id"], "status": c["status"], "data": c["evidence"],
                             "graded_at": grade_row["created_at"], "content_sha256": grade_row.get("content_sha256")},
                "business_impact": impact_txt.strip(),
                "suggested_correction": fix,
                "priority": pr, "priority_score": round(min(1.0, raw), 4),
                "expected_outcome": (f"Check “{c['label']}” passes; overall readiness {res['overall']} → {after} (+{gain})."
                                     if gain is not None else f"Check “{c['label']}” passes on re-grade."),
                "expected": {"metric": "readiness.overall", "from": res.get("overall"), "to": after, "check_passes": c["id"]},
                "validation": f"Re-grade {url} (URL Grader or Re-grade in the queue). The check “{c['label']}” must report pass; "
                              "the queue marks it verified automatically. Then follow the page's citations over the next four "
                              "weekly prompt runs" + (f", starting with “{related['prompt_text']}”." if related else "."),
            })
    return out


def from_citation(assessment: Dict[str, Any], *, url_key: str, prompt_id: Optional[str], assessment_id: str,
                  min_gap: float = 60.0) -> List[Dict[str, Any]]:
    """Prompt-level recommendations for factors scoring below ``min_gap``."""
    res = assessment
    out = []
    for f in res["factors"]:
        if f["score"] is None or f["score"] >= min_gap or f["key"] not in FACTOR_RULES:
            continue
        gap = (100 - f["score"]) * f["weight"] / sum(x["weight"] for x in res["factors"] if x["score"] is not None)
        sev = 1.0 if f["score"] < 30 else 0.6
        pr = _priority(min(1.0, sev * (0.4 + f["weight"] / 25)))
        out.append({
            "rec_key": rec_key(url_key, "citation." + f["key"], prompt_id),
            "kind": "citation",
            "check_id": "citation." + f["key"], "dimension": "citation", "status_at_finding": "fail" if f["score"] < 30 else "warn",
            "finding": f"For “{res['prompt']}”: {f['label']} {f['score']:.0f}/100. {f['detail']}",
            "url": res["url"], "url_key": url_key, "prompt_id": prompt_id, "prompt_text": res["prompt"],
            "evidence": {"assessment_id": assessment_id, "factor": f["key"], "data": f["evidence"], "basis": f.get("basis"),
                         "compared_with": res.get("compared_with")},
            "business_impact": f"Lifts how well this page answers “{res['prompt']}”, a prompt you track. "
                               "Pages that answer a prompt directly and completely are the ones engines can cite for it.",
            "suggested_correction": FACTOR_RULES[f["key"]],
            "priority": pr, "priority_score": round(min(1.0, sev * (0.4 + f["weight"] / 25)), 4),
            "expected_outcome": f"{f['label']} rises from {f['score']:.0f} toward 100; citation readiness for this prompt "
                                f"{res['score']} → up to {round(min(100.0, (res['score'] or 0) + gap), 1)}.",
            "expected": {"metric": f"citation.{f['key']}", "from": f["score"], "to": 100, "score_to": round(min(100.0, (res['score'] or 0) + gap), 1)},
            "validation": "Re-run the citation readiness check for this prompt and page; the factor must reach 60 or more. "
                          "Then compare the page's observed citations for this prompt in the next four weekly runs with the four before.",
        })
    return out
