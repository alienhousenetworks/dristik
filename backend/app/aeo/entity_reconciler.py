"""
Enterprise Entity Reconciler & Authority Linker
Reconciles extracted brand, product, and leadership entities against the live
Wikidata MediaWiki API (`wbsearchentities`). Never fabricates Wikipedia,
Crunchbase, LinkedIn, or Wikidata URLs when no verified match exists.
"""
from __future__ import annotations

import logging
from typing import Any, List, Optional
from urllib.parse import quote_plus

import httpx
from pydantic import BaseModel, Field

logger = logging.getLogger("dristik.entity_reconciler")


class ReconciledEntity(BaseModel):
    query_name: str
    entity_type: str  # Organization, Person, SoftwareApplication, Product
    wikidata_id: Optional[str] = None
    wikidata_url: Optional[str] = None
    wikipedia_url: Optional[str] = None
    same_as_recommendations: List[str] = Field(default_factory=list)
    confidence: float = 0.0
    disambiguation_description: str = ""
    verification_status: str = "UNVERIFIED"  # "VERIFIED_WIKIDATA" | "UNVERIFIED"


class EntityReconciler:
    """Disambiguates extracted entities against live Wikidata open knowledge graph."""

    def __init__(self, http_client: Optional[Any] = None, timeout: float = 6.0):
        self.http_client = http_client
        self.timeout = timeout

    async def reconcile_entity(
        self,
        name: str,
        entity_type: str = "Organization",
        industry_context: Optional[str] = None,
    ) -> ReconciledEntity:
        """Reconciles an entity name via live Wikidata API. Zero fabricated URLs."""
        clean_name = (name or "").strip()
        result = ReconciledEntity(
            query_name=clean_name,
            entity_type=entity_type,
        )
        if not clean_name:
            return result

        url = (
            "https://www.wikidata.org/w/api.php"
            f"?action=wbsearchentities&format=json&language=en&limit=3&search={quote_plus(clean_name)}"
        )

        try:
            if self.http_client is not None:
                resp = await self.http_client.get(url)
            else:
                async with httpx.AsyncClient(
                    timeout=self.timeout,
                    headers={"User-Agent": "dristik-entity-reconciler/1.0"},
                ) as client:
                    resp = await client.get(url)

            if resp.status_code != 200:
                return result

            hits = resp.json().get("search") or []
            if not hits:
                return result

            top = hits[0]
            qid = top.get("id")
            label = str(top.get("label") or "").strip()
            desc = str(top.get("description") or "").strip()
            if not qid:
                return result

            exact_match = label.lower() == clean_name.lower()
            result.wikidata_id = qid
            result.wikidata_url = f"https://www.wikidata.org/wiki/{qid}"
            result.disambiguation_description = desc or f"Wikidata entity {qid} ({label})"
            result.confidence = 0.92 if exact_match else 0.72
            result.same_as_recommendations = [result.wikidata_url]
            result.verification_status = "VERIFIED_WIKIDATA"
        except Exception as exc:
            logger.debug("Wikidata reconciliation unavailable for %s: %s", clean_name, exc)

        return result
