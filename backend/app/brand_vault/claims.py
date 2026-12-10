"""Verified brand claims registry: the rules around store operations.

* Nothing becomes ``approved`` without a person approving it and at least one piece of evidence.
* AI or document sources may only *propose*. ``approve`` refuses actors that are not people.
* Editing an approved claim opens a new version; the approved one stays in force until the
  revision is approved (then it is kept as ``superseded`` with its validity closed).
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from app.brand_vault import facts, store

NON_HUMAN_ACTORS = ("system", "ai", "factcheck", "ingest")
EDITABLE = ("category", "subject", "statement", "value", "disallowed_values", "entity", "is_exhaustive", "key_fact",
            "valid_from", "valid_until", "review_interval_days")


def _iso(v: Optional[str], field: str) -> Optional[str]:
    if not v:
        return None
    try:
        return datetime.fromisoformat(v.replace("Z", "+00:00")).isoformat()
    except ValueError:
        raise ValueError(f"{field} must be an ISO date or date-time.")


def clean(data: Dict[str, Any], partial: bool = False) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    unknown = set(data) - set(EDITABLE)
    if unknown:
        raise ValueError(f"Unknown claim field(s): {', '.join(sorted(unknown))}.")
    if "category" in data or not partial:
        if data.get("category") not in facts.CATEGORIES:
            raise ValueError(f"category must be one of {', '.join(facts.CATEGORIES)}.")
        out["category"] = data["category"]
    for k, n, required in (("subject", 200, True), ("statement", 1000, True), ("value", 500, False), ("entity", 200, False)):
        if k in data or not partial:
            v = " ".join(str(data.get(k) or "").split())
            if required and len(v) < 3:
                raise ValueError(f"{k} is required.")
            if len(v) > n:
                raise ValueError(f"{k} is longer than {n} characters.")
            out[k] = v
    if "disallowed_values" in data or not partial:
        vals = [" ".join(str(x).split()) for x in data.get("disallowed_values") or [] if str(x).strip()]
        if len(vals) > 30 or any(len(x) > 200 for x in vals):
            raise ValueError("At most 30 disallowed values of up to 200 characters.")
        out["disallowed_values"] = vals
    for k in ("is_exhaustive", "key_fact"):
        if k in data or not partial:
            out[k] = bool(data.get(k))
    for k in ("valid_from", "valid_until"):
        if k in data or not partial:
            out[k] = _iso(data.get(k), k)
    if out.get("valid_from") and out.get("valid_until") and out["valid_until"] <= out["valid_from"]:
        raise ValueError("valid_until must be after valid_from.")
    if "review_interval_days" in data or not partial:
        d = int(data.get("review_interval_days") or 180)
        if not 7 <= d <= 1095:
            raise ValueError("review_interval_days must be between 7 and 1095.")
        out["review_interval_days"] = d
    return out


def create(org_id: str, project_id: str, data: Dict[str, Any], actor: str, *, source_type: str = "manual",
           evidence: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    if source_type not in store.CLAIM_SOURCES:
        raise ValueError("Unknown source type.")
    claim = store.insert_claim(org_id, project_id, clean(data), actor=actor, source_type=source_type)
    for ev in evidence or []:
        claim = add_evidence(org_id, project_id, claim["claim_id"], ev, actor)
    return claim


def edit(org_id: str, project_id: str, claim_id: str, data: Dict[str, Any], actor: str) -> Dict[str, Any]:
    """Proposed: edited in place. Approved: a new proposed version (the approved one stays in force)."""
    claim = store.get_claim(org_id, project_id, claim_id)
    if claim is None:
        raise KeyError(claim_id)
    patch = clean(data, partial=True)
    if claim["status"] == "proposed":
        return store.update_proposed(org_id, project_id, claim_id, patch, actor)
    if claim["status"] != "approved":
        raise ValueError(f"A {claim['status']} claim cannot be edited.")
    pending = [c for c in store.query_claims(org_id, project_id, lineage_id=claim["lineage_id"], statuses=["proposed"])]
    if pending:
        raise ValueError(f"Version {pending[0]['version']} of this claim is already awaiting approval; edit that one.")
    base = {k: claim[k] for k in EDITABLE}
    rev = store.insert_claim(org_id, project_id, {**base, **patch}, actor=actor, source_type=claim["source_type"],
                             lineage_id=claim["lineage_id"],
                             version=max(c["version"] for c in store.query_claims(org_id, project_id,
                                                                                  lineage_id=claim["lineage_id"])) + 1,
                             note=f"Revision of version {claim['version']}.")
    for ev in claim["evidence"]:  # carried forward; the reviewer can add more before approving
        store.add_evidence(org_id, project_id, rev["claim_id"], {k: ev.get(k) for k in ("kind", "doc_id", "chunk_id", "url", "quote")},
                           actor)
    return store.get_claim(org_id, project_id, rev["claim_id"])  # type: ignore[return-value]


def add_evidence(org_id: str, project_id: str, claim_id: str, ev: Dict[str, Any], actor: str) -> Dict[str, Any]:
    kind = ev.get("kind")
    if kind == "url":
        url = str(ev.get("url") or "")
        if not url.startswith(("http://", "https://")) or len(url) > 1000:
            raise ValueError("A URL evidence item needs an http(s) URL.")
        ev = {"kind": "url", "url": url, "quote": str(ev.get("quote") or "")[:2000]}
    elif kind == "document_chunk":
        ch = [c for c in store.chunks(org_id, project_id, ev.get("doc_id")) if c["chunk_id"] == ev.get("chunk_id")]
        if not ch:
            raise ValueError("That document section is not in this project's knowledge base.")
        quote = str(ev.get("quote") or "").strip()
        if quote and " ".join(quote.split()) not in " ".join(ch[0]["text"].split()):
            raise ValueError("The quote does not appear in that document section.")
        ev = {"kind": kind, "doc_id": ev["doc_id"], "chunk_id": ev["chunk_id"], "quote": quote or ch[0]["text"][:400]}
    elif kind == "note":
        q = str(ev.get("quote") or "").strip()
        if len(q) < 10:
            raise ValueError("A note used as evidence must explain the source (at least 10 characters).")
        ev = {"kind": "note", "quote": q[:2000]}
    else:
        raise ValueError("Evidence kind must be url, document_chunk or note.")
    return store.add_evidence(org_id, project_id, claim_id, ev, actor)


def approve(org_id: str, project_id: str, claim_id: str, actor: str, note: str = "") -> Dict[str, Any]:
    if not actor or actor in NON_HUMAN_ACTORS:
        raise PermissionError("Only a person can approve a brand claim.")
    claim = store.get_claim(org_id, project_id, claim_id)
    if claim is None:
        raise KeyError(claim_id)
    if claim["status"] != "proposed":
        raise ValueError(f"Only a proposed claim can be approved (this one is {claim['status']}).")
    if not [e for e in claim["evidence"] if e["kind"] != "document_removed"]:
        raise ValueError("Add supporting evidence (a URL, a document passage or a sourced note) before approving.")
    return store.set_claim_status(org_id, project_id, claim_id, "approved", actor, note)


def reject(org_id: str, project_id: str, claim_id: str, actor: str, note: str = "") -> Dict[str, Any]:
    claim = store.get_claim(org_id, project_id, claim_id)
    if claim is None:
        raise KeyError(claim_id)
    if claim["status"] != "proposed":
        raise ValueError("Only a proposed claim can be rejected.")
    return store.set_claim_status(org_id, project_id, claim_id, "rejected", actor, note)


def retire(org_id: str, project_id: str, claim_id: str, actor: str, note: str = "") -> Dict[str, Any]:
    claim = store.get_claim(org_id, project_id, claim_id)
    if claim is None:
        raise KeyError(claim_id)
    if claim["status"] != "approved":
        raise ValueError("Only an approved claim can be retired.")
    return store.set_claim_status(org_id, project_id, claim_id, "retired", actor, note or "No longer true.")


def import_legacy_facts(org_id: str, project_id: str) -> int:
    """Canonical brand facts from the earlier editor become *proposed* claims (never auto-approved)."""
    from app.workspace import brand_facts

    mapping = {"pricing": "pricing", "product": "product_specification", "compliance": "certification",
               "leadership": "founder", "positioning": "company", "integrations": "partnership", "other": "company"}
    have = {(c["subject"].lower(), c["statement"].lower()) for c in store.query_claims(org_id, project_id)}
    n = 0
    for f in brand_facts.list_facts(org_id, project_id):
        key = (f["subject"][:200].lower(), f["claim"][:1000].lower())
        if key in have:
            continue
        claim = store.insert_claim(org_id, project_id, {
            "category": mapping.get(f["category"], "company"), "subject": f["subject"][:200], "statement": f["claim"][:1000],
            "value": f["expected_value"][:500],
            "disallowed_values": [x.strip() for x in (f.get("disallowed_values") or "").split(",") if x.strip()][:30],
            "entity": "", "is_exhaustive": False, "key_fact": False, "valid_from": None, "valid_until": None,
            "review_interval_days": 180}, actor=f.get("updated_by") or "import", source_type="legacy_fact",
            note="Imported from canonical brand facts; review the evidence before approving.")
        if f.get("source_url"):
            store.add_evidence(org_id, project_id, claim["claim_id"], {"kind": "url", "url": f["source_url"]}, "import")
        n += 1
    return n
