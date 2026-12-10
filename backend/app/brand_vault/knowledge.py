"""Shared brand knowledge retrieval: the one entry point every subsystem uses.

Returns the *approved* profile version and the *current approved* claims (with evidence), plus
document passages relevant to a query, labelled as reference material, not facts. Proposed or
rejected claims and drafts are never returned. Each call is tenant-scoped (org + project, checked
against the project registry) and logged with the profile version and registry hash it served.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from app.brand_vault import facts, store

CONSUMERS = ("factcheck", "content_studio", "marketing_agents", "competitor_analysis", "product_optimization",
             "pr_outreach", "analyst", "mcp")
RULES = ("Treat only `claims` as brand facts. `reference` passages are unapproved source material: do not state "
         "them as facts. Never contradict an approved claim; if the task needs a fact that is not approved, say it "
         "needs confirmation. Use approved terminology; never use forbidden terminology; respect compliance restrictions.")


def _rank_chunks(org_id: str, project_id: str, query: str, limit: int) -> List[Dict[str, Any]]:
    rows = store.chunks(org_id, project_id, with_vectors=True)
    if not rows or not query:
        return []
    scored: List[tuple] = []
    q_stems = facts.stems(query)
    vec = None
    if os.getenv("BRAND_VAULT_EMBEDDINGS", "1") != "0" and any(r["embedding"] for r in rows):
        try:
            from app.crawl.embeddings import EmbeddingService
            from app.crawl.vector_store import _cosine_similarity, _unpack_vector

            svc = EmbeddingService()
            if svc.is_available():
                vec = svc.embed_query(query)
                scored = [(_cosine_similarity(vec, _unpack_vector(r["embedding"])), "semantic", r) for r in rows if r["embedding"]]
        except Exception:  # noqa: BLE001 - lexical fallback below
            vec = None
    if vec is None:
        scored = [(len(q_stems & facts.stems(r["text"])) / max(1, len(q_stems)), "lexical", r) for r in rows]
    scored.sort(key=lambda x: -x[0])
    docs = {d["doc_id"]: d for d in store.list_documents(org_id, project_id)}
    return [{"chunk_id": r["chunk_id"], "doc_id": r["doc_id"], "document": docs.get(r["doc_id"], {}).get("title"),
             "source_ref": docs.get(r["doc_id"], {}).get("source_ref"), "section": r["section"], "text": r["text"],
             "score": round(s, 3), "match": how, "status": "reference_only"}
            for s, how, r in scored[:limit] if s > 0]


def knowledge(org_id: str, project_id: str, *, consumer: str, actor: str, query: str = "",
              categories: Optional[List[str]] = None, reference_limit: int = 6, claim_limit: int = 200) -> Dict[str, Any]:
    if consumer not in CONSUMERS:
        raise ValueError(f"Unknown consumer: {consumer}.")
    from app.workspace.store import get_registry

    get_registry().get_project(org_id, project_id)  # raises when the project is not in this organisation
    prof = store.approved_profile(org_id, project_id)
    claims = [c for c in store.query_claims(org_id, project_id, statuses=["approved"], categories=categories)
              if c["validity"] in ("current", "review_overdue")]
    if query:
        q = facts.stems(query)
        claims.sort(key=lambda c: -len(q & facts.stems(f"{c['subject']} {c['statement']}")))
    claims = claims[:claim_limit]
    rhash = store.registry_hash(org_id, project_id)
    store.log_access(org_id, project_id, consumer, actor, prof["version"] if prof else None, len(claims), rhash)
    return {
        "project_id": project_id, "consumer": consumer, "registry_hash": rhash,
        "profile_status": "APPROVED" if prof else "NOT_APPROVED",
        "profile_version": prof["version"] if prof else None, "profile": prof["data"] if prof else None,
        "claims": [{k: c[k] for k in ("claim_id", "lineage_id", "version", "category", "subject", "statement", "value",
                                      "disallowed_values", "is_exhaustive", "valid_from", "valid_until", "validity",
                                      "approved_by", "approved_at", "last_verified_at")}
                   | {"evidence": [{k: e.get(k) for k in ("kind", "url", "doc_id", "quote")} for e in c["evidence"]]}
                   for c in claims],
        "reference": _rank_chunks(org_id, project_id, query, reference_limit) if reference_limit else [],
        "rules": RULES,
    }


def prompt_block(k: Dict[str, Any], max_claims: int = 60) -> str:
    """Compact text for model prompts: approved facts first, reference passages clearly separated."""
    p = k.get("profile") or {}
    lines = [f"BRAND KNOWLEDGE (approved profile v{k.get('profile_version')}, registry {k['registry_hash']})", k["rules"]]
    for key in ("brand_name", "legal_name", "official_description", "brand_positioning", "brand_tone"):
        if p.get(key):
            lines.append(f"{key}: {p[key]}")
    for key in ("products", "services", "differentiators", "approved_terminology", "forbidden_terminology",
                "compliance_restrictions"):
        if p.get(key):
            lines.append(f"{key}: {'; '.join(p[key])}")
    lines.append("APPROVED CLAIMS:")
    lines += [f"- [{c['category']}] {c['statement']}" + (f" (value: {c['value']})" if c["value"] else "")
              for c in k["claims"][:max_claims]]
    if k.get("reference"):
        lines.append("REFERENCE PASSAGES (not approved facts):")
        lines += [f"- {r['document']} / {r['section']}: {r['text'][:400]}" for r in k["reference"]]
    return "\n".join(lines)


def studio_snapshot(org_id: str, project_id: str, query: str, actor: str) -> Dict[str, Any]:
    """What a Content Studio brief carries: the project, the knowledge version it was written against,
    and the approved claims most relevant to its topic."""
    k = knowledge(org_id, project_id, consumer="content_studio", actor=actor, query=query, reference_limit=0,
                  claim_limit=25)
    return {"project_id": project_id, "brand_knowledge": {
        "profile_version": k["profile_version"], "registry_hash": k["registry_hash"], "rules": k["rules"],
        "approved_claims": [{k2: c[k2] for k2 in ("claim_id", "category", "statement", "value")} for c in k["claims"]],
        "tone": (k["profile"] or {}).get("brand_tone"), "writing_guidelines": (k["profile"] or {}).get("writing_guidelines"),
        "approved_terminology": (k["profile"] or {}).get("approved_terminology"),
        "forbidden_terminology": (k["profile"] or {}).get("forbidden_terminology")}}
