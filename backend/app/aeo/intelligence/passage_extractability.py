"""
Passage Extractability Intelligence — HTML DOM Parsing + LLM Judge

Parses real DOM heading/paragraph blocks using stdlib `html.parser` (no brittle
HTML regexes) and evaluates extractability via LLM judge when configured, with
clean structural fallback provenance when offline.
"""
from __future__ import annotations

import hashlib
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Tuple
from pydantic import BaseModel, Field

from app.aeo.intelligence.semantic_judge import llm_judge_json


class ExtractablePassageEvidence(BaseModel):
    evidence_id: str
    url: str
    heading_context: Optional[str] = None
    passage_text: str
    content_hash: str
    word_count: int
    is_self_contained: bool
    has_explicit_definition: bool
    factual_density_pct: float
    source_attribution_found: bool
    extractability_grade: str  # "A_DIRECT_ANSWER", "B_EXTRACTABLE", "C_AMBIGUOUS", "D_UNEXTRACTABLE"
    recommendation: Optional[str] = None
    evaluation_mode: str = "STRUCTURAL_FALLBACK"


class PassageExtractabilityReport(BaseModel):
    url: str
    total_passages_analyzed: int
    direct_answer_passages_count: int
    average_factual_density: float
    passages: List[ExtractablePassageEvidence] = Field(default_factory=list)
    overall_extractability_score: float  # 0.0 to 100.0
    evaluation_mode: str = "STRUCTURAL_FALLBACK"


class _HeadingPassageParser(HTMLParser):
    """Lightweight stdlib HTML parser extracting (heading, paragraph) pairs."""

    def __init__(self) -> None:
        super().__init__()
        self._in_heading = False
        self._in_p = False
        self._skip_depth = 0
        self._current_heading: Optional[str] = None
        self._buf: List[str] = []
        self.sections: List[Tuple[Optional[str], str]] = []

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        t = tag.lower()
        if t in {"script", "style", "noscript", "nav", "footer"}:
            self._skip_depth += 1
        elif self._skip_depth == 0:
            if t in {"h1", "h2", "h3"}:
                self._in_heading = True
                self._buf = []
            elif t == "p":
                self._in_p = True
                self._buf = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in {"script", "style", "noscript", "nav", "footer"} and self._skip_depth > 0:
            self._skip_depth -= 1
        elif self._skip_depth == 0:
            if t in {"h1", "h2", "h3"} and self._in_heading:
                self._current_heading = " ".join("".join(self._buf).split()).strip() or None
                self._in_heading = False
                self._buf = []
            elif t == "p" and self._in_p:
                text = " ".join("".join(self._buf).split()).strip()
                if len(text.split()) >= 8:
                    self.sections.append((self._current_heading, text))
                self._in_p = False
                self._buf = []

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0 and (self._in_heading or self._in_p):
            self._buf.append(data)


class PassageExtractabilityEngine:
    """Evaluates DOM sections for passage-level quotation and extractability by LLMs."""

    @classmethod
    def analyze_page_extractability(
        cls,
        url: str,
        html: str,
        use_llm: bool = True,
    ) -> PassageExtractabilityReport:
        parser = _HeadingPassageParser()
        try:
            parser.feed(html or "")
        except Exception:
            pass

        sections = parser.sections[:12]
        if not sections and (html or "").strip():
            # Plain text fallback if non-HTML text was passed
            plain = " ".join((html or "").split())
            if len(plain.split()) >= 8:
                sections = [(None, plain[:600])]

        evidences: List[ExtractablePassageEvidence] = []
        direct_count = 0
        density_sum = 0.0
        score_sum = 0.0
        used_mode = "STRUCTURAL_FALLBACK"

        for idx, (heading, passage) in enumerate(sections):
            words = passage.split()
            word_count = len(words)
            content_hash = hashlib.sha256(passage.encode("utf-8")).hexdigest()[:16]

            llm_res = None
            provider = None
            if use_llm:
                llm_res, provider = llm_judge_json(
                    system_prompt=(
                        "You are an AEO passage extractability judge. Return strict JSON with keys: "
                        "is_self_contained (bool), has_explicit_definition (bool), "
                        "factual_density_pct (0-100 number), source_attribution_found (bool), "
                        "extractability_grade ('A_DIRECT_ANSWER'|'B_EXTRACTABLE'|'C_AMBIGUOUS'|'D_UNEXTRACTABLE'), "
                        "recommendation (string or null)."
                    ),
                    user_prompt=f"Heading: {heading or 'None'}\nPassage: {passage}",
                )

            if llm_res and provider:
                used_mode = provider
                is_self_contained = bool(llm_res.get("is_self_contained", False))
                has_def = bool(llm_res.get("has_explicit_definition", False))
                density = max(0.0, min(100.0, float(llm_res.get("factual_density_pct") or 0.0)))
                has_attr = bool(llm_res.get("source_attribution_found", False))
                grade = str(llm_res.get("extractability_grade") or "C_AMBIGUOUS")
                if grade not in {"A_DIRECT_ANSWER", "B_EXTRACTABLE", "C_AMBIGUOUS", "D_UNEXTRACTABLE"}:
                    grade = "C_AMBIGUOUS"
                rec = llm_res.get("recommendation")
            else:
                # Clean structural fallback (word-count & sentence completeness, no brittle regex lists)
                is_self_contained = 20 <= word_count <= 140 and bool(heading)
                has_def = bool(heading) and word_count >= 15
                numeric_tokens = sum(1 for w in words if any(c.isdigit() for c in w))
                density = round(min(100.0, (numeric_tokens / max(1, word_count)) * 250.0 + (20.0 if heading else 0.0)), 1)
                has_attr = "http" in passage.lower() or "source:" in passage.lower()
                if is_self_contained and density >= 25.0:
                    grade = "A_DIRECT_ANSWER"
                    rec = None
                elif is_self_contained:
                    grade = "B_EXTRACTABLE"
                    rec = "Add concrete numbers or citations to increase factual density."
                else:
                    grade = "C_AMBIGUOUS"
                    rec = "Pair this passage with a clear H2/H3 heading and keep the direct answer concise (25–80 words)."

            if grade == "A_DIRECT_ANSWER":
                direct_count += 1
                score_sum += 100.0
            elif grade == "B_EXTRACTABLE":
                score_sum += 75.0
            elif grade == "C_AMBIGUOUS":
                score_sum += 45.0
            else:
                score_sum += 15.0

            density_sum += density
            evidences.append(
                ExtractablePassageEvidence(
                    evidence_id=f"PAS-{idx + 1:03d}-{content_hash[:6]}",
                    url=url,
                    heading_context=heading,
                    passage_text=passage,
                    content_hash=content_hash,
                    word_count=word_count,
                    is_self_contained=is_self_contained,
                    has_explicit_definition=has_def,
                    factual_density_pct=round(density, 1),
                    source_attribution_found=has_attr,
                    extractability_grade=grade,
                    recommendation=rec,
                    evaluation_mode=provider or "STRUCTURAL_FALLBACK",
                )
            )

        total = len(evidences)
        return PassageExtractabilityReport(
            url=url,
            total_passages_analyzed=total,
            direct_answer_passages_count=direct_count,
            average_factual_density=round(density_sum / total, 1) if total else 0.0,
            passages=evidences,
            overall_extractability_score=round(score_sum / total, 1) if total else 0.0,
            evaluation_mode=used_mode,
        )
