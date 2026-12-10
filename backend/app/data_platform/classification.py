"""The six evidence classifications every displayed value carries, and the mapping from older vocabularies.

RAW                 — the original artefact exactly as collected: an AI answer's text, a server log line, a page fetch.
MEASURED            — a value Dristik observed directly and deterministically (a status code, a citation the engine returned).
DERIVED             — computed deterministically from measured or raw data (a rate, a parsed mention, a score).
ESTIMATED           — a model inference, projection, sample-based or provider-modelled figure. Never shown as a measurement.
EXTERNAL            — reported by a third party Dristik does not control (DataForSEO, a SERP provider, a link index).
CUSTOMER_SUPPLIED   — entered or synchronised by the customer (Brand Vault claims, CRM records, uploads).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

RAW, MEASURED, DERIVED, ESTIMATED, EXTERNAL, CUSTOMER_SUPPLIED = "RAW", "MEASURED", "DERIVED", "ESTIMATED", "EXTERNAL", "CUSTOMER_SUPPLIED"
CLASSES = (RAW, MEASURED, DERIVED, ESTIMATED, EXTERNAL, CUSTOMER_SUPPLIED)

DESCRIPTIONS = {
    RAW: "The original artefact exactly as collected.",
    MEASURED: "Observed directly by Dristik with a deterministic method.",
    DERIVED: "Computed deterministically from measured or raw data.",
    ESTIMATED: "A model inference, projection or provider-modelled figure — not a measurement.",
    EXTERNAL: "Reported by a third-party data provider.",
    CUSTOMER_SUPPLIED: "Entered or synchronised by the customer.",
}

# Older vocabularies used across the codebase, mapped conservatively: anything inferred by a model is ESTIMATED.
_ALIASES = {
    # app.domain.enums.ProvenanceType
    "RAW": RAW, "MEASURED": MEASURED, "DERIVED": DERIVED, "EXTERNAL": EXTERNAL, "INFERRED": ESTIMATED,
    # app.domain.enums.EvidenceClass
    "OBSERVED": MEASURED, "EXTERNALLY_VERIFIED": EXTERNAL, "MODEL_INFERRED": ESTIMATED, "HYPOTHESIS": ESTIMATED, "RECOMMENDATION": DERIVED,
    # research warehouse data_classification
    "DRISTIK_OBSERVED": MEASURED, "PROVIDER_LICENSED": EXTERNAL, "EXTERNAL_MEASURED": EXTERNAL,
    # evidence store provenance states
    "RAW_TELEMETRY": RAW, "VERIFIED": MEASURED,
    # BI evidence tags and misc
    "ESTIMATED": ESTIMATED, "CUSTOMER_SUPPLIED": CUSTOMER_SUPPLIED, "CUSTOMER": CUSTOMER_SUPPLIED, "USER_SUPPLIED": CUSTOMER_SUPPLIED,
    "SYNTHETIC": ESTIMATED, "SIMULATED": ESTIMATED,
}


def normalize(value: Any, default: Optional[str] = None) -> Optional[str]:
    """Map any classification label in use to one of the six; ``default`` when unknown (never a guess at MEASURED)."""
    v = str(getattr(value, "value", value) or "").strip().upper().replace("-", "_").replace(" ", "_")
    return _ALIASES.get(v, default)


def is_measurement(cls: Optional[str]) -> bool:
    """True only for classes that may be presented as a measured fact."""
    return cls in (RAW, MEASURED)


# ------------------------------------------------------------------------------ validation of an evidence envelope
def validate(envelope: Dict[str, Any]) -> List[str]:
    """Rule violations for a provenance envelope (empty = valid). Enforces the evidence rules:
    no measurement without a collection time and a reference to the original; no external value without its source;
    no estimate labelled as a measurement; a missing observation is 'not collected', never a negative result."""
    errs: List[str] = []
    cls = envelope.get("classification")
    if cls not in CLASSES:
        errs.append(f"Unknown classification {cls!r}.")
    if cls in (RAW, MEASURED):
        if not envelope.get("collected_at"):
            errs.append("A measurement must carry its collection time.")
        if not envelope.get("reference"):
            errs.append("A measurement must reference the original evidence.")
        if envelope.get("method_kind") == "model":
            errs.append("A model inference cannot be classified as a measurement.")
    if cls == EXTERNAL and not envelope.get("source"):
        errs.append("An external value must name its provider.")
    if envelope.get("state") == "not_collected" and envelope.get("value") not in (None, ""):
        errs.append("A value that was not collected cannot carry a result.")
    if envelope.get("synthetic") and cls in (RAW, MEASURED):
        errs.append("A synthetic or test observation cannot be presented as real.")
    return errs
