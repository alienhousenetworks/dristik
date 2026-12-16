"""
AEO Remediation Lifecycle & Re-Test Engine — Phase 5.10

Manages the complete lifecycle for unanswered or partial questions:
1. Information gap diagnosis
2. Destination page assignment
3. Structured answer drafting (50-word declarative blocks)
4. Schema recommendations (FAQPage JSON-LD)
5. Source material requirements
6. Pre/post remediation re-test verification
"""
from __future__ import annotations

import html
import json
import re
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class RemediationTaskStatus(str, Enum):
    PROPOSED = "PROPOSED"
    IN_PROGRESS = "IN_PROGRESS"
    CONTENT_DRAFTED = "CONTENT_DRAFTED"
    VERIFIED_FIXED = "VERIFIED_FIXED"
    STILL_UNANSWERED = "STILL_UNANSWERED"


_WORD = re.compile(r"[a-z0-9]+")
_STOP = set("""a an and are as at be by can do does for from how i in is it its me my of on or should
the to what when where which who why will with you your we our there this that than then into about""".split())
_SENT = re.compile(r"(?<=[.!?])\s+")
MIN_COVERAGE = 0.6      # share of the question's content words a passage must contain
MAX_ANSWER_WORDS = 70


_QUESTION_FILLER = set("long take takes much many get need offer provide have has any there".split())


def _stem(w: str) -> str:
    for suf in ("ies", "ing", "ed", "es", "s", "y"):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            return w[: -len(suf)]
    return w


def _content_words(text: str) -> set:
    return {_stem(w) for w in _WORD.findall((text or "").lower())
            if w not in _STOP and w not in _QUESTION_FILLER and len(w) >= 2}


def find_site_answer(question: str, pages: Dict[str, str]) -> Optional[Dict[str, Any]]:
    """The passage on the customer's own site that best answers the question, or None.

    A passage is 1–3 consecutive sentences. It must contain most of the question's content words;
    the answer is then quoted, never invented, so the draft only restructures what the site already says.
    """
    q = _content_words(question)
    if not q:
        return None
    best = None
    for url, text in (pages or {}).items():
        sents = [x.strip() for x in _SENT.split(re.sub(r"\s+", " ", text or "")) if 6 <= len(x.split()) <= 60]
        for i in range(len(sents)):
            for span in (1, 2, 3):
                passage = " ".join(sents[i:i + span])
                if len(passage.split()) > MAX_ANSWER_WORDS:
                    break
                words = _content_words(passage)
                coverage = len(q & words) / len(q)
                # Prefer high coverage, then shorter (more direct) passages.
                score = coverage - 0.002 * len(passage.split())
                if coverage >= MIN_COVERAGE and (best is None or score > best["score"]):
                    best = {"url": url, "passage": passage, "coverage": round(coverage, 2), "score": score}
    return best


class AeoRemediationProposal(BaseModel):
    proposal_id: str
    question_id: str
    question_text: str
    target_destination_url: str
    information_gap_summary: str
    required_answer_structure: str
    drafted_answer_block: str
    recommended_faq_schema_patch: str
    source_material_needed: str
    status: RemediationTaskStatus = RemediationTaskStatus.PROPOSED
    # GROUNDED_IN_SITE / GROUNDED_IN_BRAND_FACTS: deployable after review. NEEDS_FACTS: not deployable.
    grounding: str = "NEEDS_FACTS"
    source_url: Optional[str] = None
    deployable: bool = False
    expected_answer: Optional[str] = None


class AeoRemediationReport(BaseModel):
    domain: str
    total_remediations_generated: int
    proposals: List[AeoRemediationProposal] = Field(default_factory=list)
    retested_questions_count: int = 0
    resolved_questions_count: int = 0


class AeoRemediationEngine:
    """
    Generates structured remediation proposals and verifies re-tested question resolutions.
    """

    @classmethod
    def generate_remediation_plan(
        cls,
        domain: str,
        brand_name: str,
        unanswered_questions: List[Dict[str, Any]],  # {"id": str, "question": str, "category": str, "target_url": Optional[str]}
        brand_facts: Optional[Dict[str, Any]] = None,
        pages_content: Optional[Dict[str, str]] = None,
    ) -> AeoRemediationReport:
        """Answer blocks grounded in the brand's approved facts or the site's own words; never invented.

        A question with no grounding gets a brief for the customer (NEEDS_FACTS) and is not deployable.
        """
        proposals: List[AeoRemediationProposal] = []
        facts = {str(k): str(v).strip() for k, v in (brand_facts or {}).items() if v and str(v).strip()}

        for idx, item in enumerate(unanswered_questions):
            qid = item.get("id", f"AEO-Q-{idx + 1:03d}")
            q_text = (item.get("question") or "").strip()
            cat = item.get("category", "General")
            q_words = _content_words(q_text)

            answer: Optional[str] = None
            grounding, source_url = "NEEDS_FACTS", None
            # 1. An approved brand fact whose *whole* key names the topic of the question.
            for fk, fv in facts.items():
                key_words = _content_words(fk.replace("_", " "))
                if key_words and key_words <= q_words:
                    answer, grounding = fv, "GROUNDED_IN_BRAND_FACTS"
                    break
            # 2. A passage the site already publishes (quoted, not paraphrased).
            if answer is None:
                hit = find_site_answer(q_text, pages_content or {})
                if hit:
                    answer, grounding, source_url = hit["passage"], "GROUNDED_IN_SITE", hit["url"]

            target_url = item.get("target_url") or source_url or f"https://{domain}/faq"
            deployable = answer is not None
            if deployable:
                body = html.escape(answer)
                gap = (f"'{q_text}' is answered on the site only indirectly; this block states the answer directly"
                       + (f", quoting {source_url}." if source_url else ", from the approved brand facts."))
                material = "None: the answer is quoted from your own published content or approved facts. Review before publishing."
            else:
                body = html.escape(f"[CONFIRM_WITH_BRAND_FACTS: a 40–60 word direct answer to “{q_text}” using "
                                   f"{brand_name}'s verified facts.]", quote=False)
                gap = f"No passage on the crawled pages and no approved brand fact answers '{q_text}'."
                material = ("Add the verified fact to the Brand Vault (or publish it on the site), then regenerate. "
                            "This block is a brief and must not be published as is.")

            draft_text = (
                f"<section class=\"direct-answer\" data-question-id=\"{html.escape(str(qid))}\">\n"
                f"  <h2>{html.escape(q_text)}</h2>\n"
                f"  <p>{body}</p>\n"
                f"</section>"
            )
            # FAQPage is the valid wrapper for a site-authored question and answer; the text must match the visible block.
            schema_patch = {
                "@context": "https://schema.org",
                "@type": "FAQPage",
                "mainEntity": [{"@type": "Question", "name": q_text,
                                "acceptedAnswer": {"@type": "Answer", "text": answer or ""}}],
            }
            proposals.append(
                AeoRemediationProposal(
                    proposal_id=f"AEO-REM-{idx + 1:03d}",
                    question_id=qid,
                    question_text=q_text,
                    target_destination_url=target_url,
                    information_gap_summary=gap,
                    required_answer_structure="Visible H2 with the question, then a 40–60 word declarative answer that names the subject.",
                    drafted_answer_block=draft_text,
                    recommended_faq_schema_patch=json.dumps(schema_patch, indent=2) if deployable else "",
                    source_material_needed=material,
                    status=RemediationTaskStatus.CONTENT_DRAFTED if deployable else RemediationTaskStatus.PROPOSED,
                    grounding=grounding,
                    source_url=source_url,
                    deployable=deployable,
                    expected_answer=answer,
                )
            )

        return AeoRemediationReport(
            domain=domain,
            total_remediations_generated=len(proposals),
            proposals=proposals,
        )

    @classmethod
    def verify_retest(
        cls,
        proposal: AeoRemediationProposal,
        crawled_page_text: str,
    ) -> AeoRemediationProposal:
        """Fixed only when the page now states an answer: the question (or most of it) followed by answer text,
        and, for a drafted answer, the answer itself."""
        page = re.sub(r"\s+", " ", crawled_page_text or "").lower()
        expected = (proposal.expected_answer or "").lower().strip()
        if expected:
            fixed = re.sub(r"\s+", " ", expected) in page
        else:
            hit = find_site_answer(proposal.question_text, {"page": crawled_page_text or ""})
            fixed = bool(hit and hit["coverage"] >= 0.8)
        proposal.status = RemediationTaskStatus.VERIFIED_FIXED if fixed else RemediationTaskStatus.STILL_UNANSWERED
        return proposal
