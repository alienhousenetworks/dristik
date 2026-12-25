"""The ten content formats: structure the writer follows, length, and the schema.org types they publish with."""
from __future__ import annotations

from typing import Any, Dict, List

FORMATS: Dict[str, Dict[str, Any]] = {
    "blog_post": {"label": "Blog post", "words": 1200, "schema": ["Article", "FAQPage"],
                  "structure": "H1; a 2–3 sentence direct answer; 4–6 H2 sections, each opening with a self-contained answer; a short FAQ; a conclusion."},
    "product_description": {"label": "Product description", "words": 350, "schema": ["Product"],
                            "structure": "H1 with the product name; one-sentence summary; key benefits as bullets; specifications as a table (approved values only); who it is for."},
    "landing_page": {"label": "Landing page", "words": 700, "schema": ["WebPage", "FAQPage"],
                     "structure": "H1 value proposition; sub-headline; 3–5 benefit sections; proof (approved claims only); FAQ; call to action."},
    "comparison_page": {"label": "Comparison page", "words": 1400, "schema": ["Article", "FAQPage"],
                        "structure": "H1 “X vs Y”; summary verdict; comparison table; sections per criterion with sources; who should choose which; FAQ. Competitor facts need an external source."},
    "faq": {"label": "FAQ", "words": 800, "schema": ["FAQPage"],
            "structure": "H1; 8–12 H2 questions phrased as users ask them; each answer starts with a direct one-sentence answer."},
    "service_page": {"label": "Service page", "words": 800, "schema": ["Service", "FAQPage"],
                     "structure": "H1 naming the service; what it is; who it is for; process steps; deliverables; FAQ; call to action."},
    "documentation": {"label": "Documentation", "words": 900, "schema": ["TechArticle"],
                      "structure": "H1; purpose; prerequisites; numbered steps; reference table; troubleshooting."},
    "knowledge_base": {"label": "Knowledge-base article", "words": 600, "schema": ["TechArticle", "FAQPage"],
                       "structure": "H1 as the question; direct answer; step-by-step; related questions."},
    "editorial_brief": {"label": "Editorial brief", "words": 600, "schema": [],
                        "structure": "Goal; audience; target prompt and keyword; angle; outline with H2s; must-cite evidence; questions to answer; forbidden claims."},
    "content_refresh": {"label": "Content refresh", "words": 1200, "schema": ["Article", "FAQPage"],
                        "structure": "Keep what works on the existing page; update outdated facts; add missing subtopics and questions; mark every change against research."},
}


def public() -> List[Dict[str, Any]]:
    """The formats as the list the studio page reads."""
    return [{"key": key, **spec} for key, spec in FORMATS.items()]
