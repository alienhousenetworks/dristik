"""Shared platform services used by every Dristik feature.

* ai_ledger     — every AI model call (platform router and AI-visibility engines), attributed to organisation,
                  project, feature, workflow and execution, with tokens and actual or estimated cost; budgets.
* executions    — one view over all background work (durable jobs, workflow runs, AI visibility runs, integration
                  syncs), dead-letter handling, cancellation, retry, tenant and feature quotas, distributed locks.
* evidence      — the six evidence classifications and provenance tracing from a result to its original evidence.
* integrity     — data-consistency checks: references, duplicates, statuses, timestamps, freshness, indexes.
* entities      — the catalogue of shared entities: where each lives, its identity, tenancy and history policy.

Storage follows the existing workspace pattern (the tenant registry database), next to the data it describes.
"""
