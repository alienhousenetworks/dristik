"""Longitudinal AI visibility monitoring.

Tracked prompts are executed on a schedule against each monitored AI engine and stored as
immutable observations. Metrics are computed from those observations only:

* ``engines``    engine catalogue, per-engine collection methods, execution with retries
* ``extraction`` brand/competitor/citation/sentiment extraction from one response
* ``store``      prompts (stable ids + versions), observations, runs, settings
* ``prompts``    prompt management: create, edit, suggest, import, enable/disable
* ``metrics``    rates with explicit denominators, comparisons, trends, geography
* ``runner``     planning and executing monitoring runs (manual and scheduled)

A failed or unavailable observation is never counted as zero visibility: it is excluded from
every rate's denominator and reported separately as coverage.
"""
