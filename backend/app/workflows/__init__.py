"""No-code marketing workflows: a customer-built graph of nodes, executed durably.

* ``catalog``  – node types, event types and their configuration fields.
* ``tools``    – the only operations agents and data-source nodes can perform: deterministic, read-mostly,
  each behind a named permission. Agents never get arbitrary code, SQL, HTTP or file access.
* ``validate`` – graph and configuration checks before a workflow can be published.
* ``engine``   – runs: sequential, parallel and conditional execution, retries, timeouts, a checkpoint per
  node, resume after failure, idempotency, cancellation, pausing, leases for distributed locking and
  human approval. Every state change is in the audit log.
* ``events``   – detectors that turn stored observations into trigger events (citation lost, …).
* ``templates`` – the six default enterprise workflows.
"""
