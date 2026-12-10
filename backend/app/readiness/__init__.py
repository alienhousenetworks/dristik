"""AI Readiness Grader (product A) and Citation Readiness Engine (product B).

Kept apart on purpose:

* ``grader`` scores what a page *is*: crawlable, parseable, marked up, efficient, trustworthy, quotable.
  Deterministic: the same HTML and context always give the same score (``SCORING_VERSION``).
* ``citation`` scores how well a page *answers one prompt*, also deterministic. It is not a probability.
* ``model`` estimates citation likelihood only after a model trained on observed citations passes
  held-out validation and calibration. Without that, no likelihood is shown.
* Actual citations are what the prompt runs observed. They are never inferred.
"""
