"""Composable BI: a governed semantic layer (datasets, dimensions, metrics), a constrained query-plan engine,
saved reports, sharing and exports, and a conversational analyst that turns questions into validated plans.

No generated SQL is ever executed. Every dataset is read by a fixed, parameterised fetcher scoped to the caller's
organisation and project; questions become JSON query plans that may only reference catalogue keys."""
