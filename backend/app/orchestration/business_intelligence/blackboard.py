"""Audit-scoped, versioned, append-only Cognitive Blackboard for the Business Intelligence Layer.

Agents write only to their own namespace. Every write creates a new version; nothing is ever
overwritten. With ``persist=True`` each write is also appended to ``bi_blackboard_entries`` so reruns
continue the version sequence instead of starting again at 1.
"""
from __future__ import annotations

import copy
import logging
from typing import Any, Dict, List, Optional, Set

from app.orchestration.business_intelligence.contracts import utc_now_iso

logger = logging.getLogger(__name__)

NAMESPACE_WRITERS: Dict[str, Set[str]] = {
    "crawl.site_inventory": {"wave_0"},
    "crawl.evidence_store": {"wave_0"},
    "business.master": {"business.master_router.v3", "wave_1_fallback"},
    "business.identity": {"business.discovery.v3"},
    "business.offerings": {"business.offering.v3"},
    "business.customers": {"business.icp.v3"},
    "business.commercial": {"business.commercial.v3"},
    "business.claims": {"validator"},
    "business.conflicts": {"validator", "business.semantic_strategist.v3"},
    "market.external_evidence": {"wave_3_5"},
    "business.unknowns": {"validator", "business.semantic_strategist.v3"},
    "business.coverage": {"validator"},
    "business.canonical": {"business.semantic_strategist.v3"},
}


class NamespacePermissionError(PermissionError):
    """Raised when an agent attempts to write to a namespace it does not own."""


class BusinessBlackboard:
    """Append-only, versioned blackboard enforcing namespace ownership per audit."""

    def __init__(self, audit_id: str, crawl_id: str = "", *, persist: bool = False):
        self.audit_id = audit_id
        self.crawl_id = crawl_id
        self.persist = persist
        self._store: Dict[str, List[Dict[str, Any]]] = {ns: [] for ns in NAMESPACE_WRITERS}
        self._base_version: Dict[str, int] = {}
        if persist:
            try:
                from app.orchestration.business_intelligence import store

                self._base_version = {ns: store.latest_blackboard_version(audit_id, ns) for ns in NAMESPACE_WRITERS}
            except Exception as exc:  # noqa: BLE001 - persistence is best-effort, memory stays authoritative
                logger.warning("BI blackboard persistence unavailable: %s", exc)
                self.persist = False

    def write(self, namespace: str, writer: str, payload: Any) -> int:
        if namespace not in NAMESPACE_WRITERS:
            raise KeyError(f"Unknown blackboard namespace: {namespace}")
        if writer not in NAMESPACE_WRITERS[namespace]:
            raise NamespacePermissionError(
                f"Writer '{writer}' is not permitted to write to namespace '{namespace}'."
            )
        versions = self._store[namespace]
        version = self._base_version.get(namespace, 0) + len(versions) + 1
        entry = {
            "namespace": namespace,
            "version": version,
            "writer": writer,
            "audit_id": self.audit_id,
            "crawl_id": self.crawl_id,
            "written_at": utc_now_iso(),
            "payload": copy.deepcopy(payload),
        }
        versions.append(entry)
        if self.persist:
            try:
                from app.orchestration.business_intelligence import store

                store.append_blackboard(entry)
            except Exception as exc:  # noqa: BLE001
                logger.warning("BI blackboard write not persisted (%s/%s): %s", namespace, version, exc)
        return version

    def read_latest(self, namespace: str) -> Optional[Any]:
        versions = self._store.get(namespace) or []
        return copy.deepcopy(versions[-1]["payload"]) if versions else None

    def read_version(self, namespace: str, version: int) -> Optional[Any]:
        for entry in self._store.get(namespace) or []:
            if entry["version"] == version:
                return copy.deepcopy(entry["payload"])
        return None

    def history(self, namespace: str) -> List[Dict[str, Any]]:
        return copy.deepcopy(list(self._store.get(namespace) or []))

    def latest_version(self, namespace: str) -> int:
        versions = self._store.get(namespace) or []
        return versions[-1]["version"] if versions else self._base_version.get(namespace, 0)
