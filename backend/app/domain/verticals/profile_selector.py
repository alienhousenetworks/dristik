"""Automatic Vertical Profile Selector with Customer Override (Part 9)."""
from __future__ import annotations

from typing import Any, Optional, Union

from app.domain.business_model import CanonicalBusinessModel
from app.domain.verticals.models import VerticalProfile, VerticalSelection

_MODEL_TO_VERTICAL = {
    CanonicalBusinessModel.ECOMMERCE_D2C: VerticalProfile.ECOMMERCE,
    CanonicalBusinessModel.MARKETPLACE: VerticalProfile.ECOMMERCE,
    CanonicalBusinessModel.B2B_COMMERCE: VerticalProfile.ECOMMERCE,
    CanonicalBusinessModel.DIGITAL_PRODUCTS: VerticalProfile.ECOMMERCE,
    CanonicalBusinessModel.B2B_SAAS: VerticalProfile.SAAS,
    CanonicalBusinessModel.SUBSCRIPTION: VerticalProfile.SAAS,
    CanonicalBusinessModel.LOCAL_BUSINESS: VerticalProfile.LOCAL_BUSINESS,
    CanonicalBusinessModel.BOOKING_APPOINTMENT: VerticalProfile.LOCAL_BUSINESS,
}


def _coerce_profile(val: Union[VerticalProfile, str]) -> VerticalProfile:
    if isinstance(val, VerticalProfile):
        return val
    norm = str(val).strip().upper()
    if norm in ("LOCAL", "LOCAL_SEO"):
        return VerticalProfile.LOCAL_BUSINESS
    return VerticalProfile(norm)


def select_vertical_profile(
    classification: Any = None,
    *,
    customer_override: Optional[Union[VerticalProfile, str]] = None,
) -> VerticalSelection:
    """Select the specialized audit vertical automatically from BusinessModelClassification,
    with an explicit customer override option.
    """
    primary = getattr(classification, "primary_model", None)
    if primary is None and isinstance(classification, dict):
        primary = classification.get("primary_model")
    if isinstance(primary, str):
        try:
            primary = CanonicalBusinessModel(primary.upper())
        except ValueError:
            primary = None

    auto_profile = _MODEL_TO_VERTICAL.get(primary, VerticalProfile.GENERAL)
    if customer_override is not None:
        chosen = _coerce_profile(customer_override)
        return VerticalSelection(
            selected_profile=chosen,
            auto_detected_profile=auto_profile,
            override_applied=True,
            selection_reason=f"Customer overrode auto-detected profile ({auto_profile.value}) to {chosen.value}.",
        )

    return VerticalSelection(
        selected_profile=auto_profile,
        auto_detected_profile=auto_profile,
        override_applied=False,
        selection_reason=f"Auto-selected {auto_profile.value} from business model {getattr(primary, 'value', 'UNKNOWN')}.",
    )
