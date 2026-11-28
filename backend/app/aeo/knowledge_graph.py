"""
Enterprise Semantic Knowledge Graph & Sitewide Schema Consolidator
Maintains persistent (Subject, Predicate, Object) entity triples across crawled pages,
reconciles duplicate entities, flags schema contradictions, and synthesizes a single sitewide @graph.
"""
from __future__ import annotations

import hashlib
import json
import logging
from typing import Any, Dict, List, Optional, Set, Tuple
from pydantic import BaseModel, Field

logger = logging.getLogger("dristik.knowledge_graph")


class SemanticTriple(BaseModel):
    subject: str
    predicate: str
    object: str
    confidence: float = 1.0
    source_url: str = ""
    provenance_hash: str = ""


class SemanticContradiction(BaseModel):
    subject: str
    predicate: str
    conflicting_values: List[str]
    source_urls: List[str]
    severity: str = "HIGH"
    description: str = ""


class SemanticTripleStore:
    """Persistent semantic entity graph store and Schema.org @graph consolidator."""

    def __init__(self):
        self._triples: List[SemanticTriple] = []
        self._contradictions: List[SemanticContradiction] = []

    def add_triple(
        self,
        subject: str,
        predicate: str,
        obj: str,
        confidence: float = 1.0,
        source_url: str = "",
    ) -> SemanticTriple:
        raw = f"{subject}|{predicate}|{obj}|{source_url}"
        prov_hash = hashlib.sha256(raw.encode()).hexdigest()[:16]
        triple = SemanticTriple(
            subject=subject.strip(),
            predicate=predicate.strip(),
            object=obj.strip(),
            confidence=confidence,
            source_url=source_url,
            provenance_hash=prov_hash,
        )
        self._triples.append(triple)
        return triple

    def get_triples(
        self,
        subject: Optional[str] = None,
        predicate: Optional[str] = None,
        obj: Optional[str] = None,
    ) -> List[SemanticTriple]:
        results = self._triples
        if subject:
            results = [t for t in results if t.subject.lower() == subject.lower()]
        if predicate:
            results = [t for t in results if t.predicate.lower() == predicate.lower()]
        if obj:
            results = [t for t in results if t.object.lower() == obj.lower()]
        return results

    def detect_contradictions(self) -> List[SemanticContradiction]:
        """Flags cross-page attribute mismatches (e.g., disparate prices or founding dates)."""
        single_value_predicates = {
            "foundingdate",
            "founder",
            "legalname",
            "price",
            "pricecurrency",
            "telephonenumber",
        }

        # Group by subject and predicate
        grouped: Dict[Tuple[str, str], List[SemanticTriple]] = {}
        for t in self._triples:
            key = (t.subject.lower(), t.predicate.lower())
            grouped.setdefault(key, []).append(t)

        self._contradictions.clear()
        for (subj, pred), triples in grouped.items():
            if pred in single_value_predicates:
                distinct_values = list(dict.fromkeys([t.object for t in triples]))
                if len(distinct_values) > 1:
                    sources = list(dict.fromkeys([t.source_url for t in triples]))
                    contra = SemanticContradiction(
                        subject=subj,
                        predicate=pred,
                        conflicting_values=distinct_values,
                        source_urls=sources,
                        severity="HIGH",
                        description=f"Conflicting values for {pred} across pages: {', '.join(distinct_values)}",
                    )
                    self._contradictions.append(contra)

        return self._contradictions

    def merge_page_schemas(self, page_schemas: List[Dict[str, Any]], base_domain: str) -> Dict[str, Any]:
        """
        Parses all page JSON-LD blocks and builds a single consolidated @graph JSON-LD structure.
        """
        consolidated_nodes: Dict[str, Dict[str, Any]] = {}

        for item in page_schemas:
            url = item.get("url", "")
            raw_schemas = item.get("schemas", [])
            for schema in raw_schemas:
                if not isinstance(schema, dict):
                    continue
                # Handle @graph inside single page
                nodes = schema.get("@graph", [schema]) if "@graph" in schema else [schema]
                for node in nodes:
                    if not isinstance(node, dict):
                        continue
                    ntype = node.get("@type", "Thing")
                    # Build or reuse @id
                    node_id = node.get("@id") or f"https://{base_domain}/#{str(ntype).lower()}"

                    if node_id not in consolidated_nodes:
                        consolidated_nodes[node_id] = {
                            "@type": ntype,
                            "@id": node_id,
                        }

                    # Merge non-empty fields
                    for k, v in node.items():
                        if k in ("@context", "@id"):
                            continue
                        if v and k not in consolidated_nodes[node_id]:
                            consolidated_nodes[node_id][k] = v

                        # Register triples for key properties
                        if isinstance(v, str) and k in ("name", "legalName", "price", "founder", "foundingDate"):
                            self.add_triple(
                                subject=str(node.get("name") or node_id),
                                predicate=k,
                                obj=v,
                                source_url=url,
                            )

        # Produce consolidated sitewide payload
        sitewide_graph = {
            "@context": "https://schema.org",
            "@graph": list(consolidated_nodes.values()),
        }
        return sitewide_graph
