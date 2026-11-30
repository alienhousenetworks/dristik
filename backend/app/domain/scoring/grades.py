"""
The one letter-grade scale for every score in Dristik.

Bands are the canonical scorecard's (the scorecard of record, sealed with a hash
into every stored audit), so adopting them everywhere changes no audit's grade
of record:

    A+ >= 90 · A >= 80 · B >= 70 · C >= 60 · D >= 40 · F < 40

Every grade helper in the codebase delegates here; each keeps its own label for
"not measured" (N/A, Unmeasured, UNGRADED) because callers compare against it.
"""
from __future__ import annotations

from typing import Optional, Tuple

GRADE_BANDS: Tuple[Tuple[float, str, str], ...] = (
    (90.0, "A+", "Exceptional"),
    (80.0, "A", "Excellent"),
    (70.0, "B", "Good"),
    (60.0, "C", "Moderate"),
    (40.0, "D", "Needs Attention"),
    (0.0, "F", "Low readiness"),
)


def letter_grade(score: Optional[float], unmeasured: str = "—") -> str:
    if score is None:
        return unmeasured
    for floor, grade, _ in GRADE_BANDS:
        if score >= floor:
            return grade
    return "F"


def grade_and_label(score: Optional[float]) -> Tuple[str, str]:
    if score is None:
        return "—", "Unmeasured"
    for floor, grade, label in GRADE_BANDS:
        if score >= floor:
            return grade, label
    return "F", "Low readiness"
