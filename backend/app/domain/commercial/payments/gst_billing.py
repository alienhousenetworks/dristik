"""GST on checkout.

GST is charged only when the seller is GST-registered, i.e. `SELLER_GSTIN` is configured.
Collecting GST without a registration is not allowed, so with no GSTIN the rate is 0% and
invoices say so (the previous behaviour).

With a GSTIN: 18% is added on top of the plan / credit-pack price. On the invoice it is split
into CGST 9% + SGST 9% when the buyer is in the seller's state, or IGST 18% otherwise. The
buyer's state comes from their GSTIN (first two digits) or the state code they enter.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

STANDARD_GST_RATE = 0.18
_GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z0-9]{13}$")


def _settings() -> Any:
    from app.core.config import settings

    return settings


def seller_gstin() -> str:
    return str(getattr(_settings(), "SELLER_GSTIN", "") or "").strip().upper()


def gst_enabled() -> bool:
    return bool(_GSTIN_RE.match(seller_gstin()))


def current_gst_rate() -> float:
    return STANDARD_GST_RATE if gst_enabled() else 0.0


# Kept for imports that read the module constant; use current_gst_rate() for the live value.
GST_RATE = 0.0


def gst_amount_inr(base_inr: int, gstin: Optional[str] = None) -> int:
    del gstin  # B2B and B2C pay the same GST; the buyer's GSTIN only goes on the invoice.
    return int(round(int(base_inr or 0) * current_gst_rate()))


def total_with_gst_inr(base_inr: int) -> int:
    return int(base_inr or 0) + gst_amount_inr(base_inr)


def seller_state_code() -> str:
    configured = str(getattr(_settings(), "SELLER_STATE_CODE", "") or "").strip()
    if configured:
        return configured.zfill(2)
    g = seller_gstin()
    return g[:2] if g else ""


def buyer_state_code(buyer_gstin: Optional[str], state_code: Optional[str]) -> str:
    g = (buyer_gstin or "").strip().upper()
    if _GSTIN_RE.match(g):
        return g[:2]
    s = (state_code or "").strip()
    return s.zfill(2) if s.isdigit() else ""


def gst_split(base_inr: int, gst_inr: int, *, buyer_gstin: Optional[str] = None, state_code: Optional[str] = None) -> Dict[str, Any]:
    """CGST+SGST for the seller's own state, IGST otherwise (and when the state is unknown)."""
    seller = seller_state_code()
    buyer = buyer_state_code(buyer_gstin, state_code)
    gst_inr = int(gst_inr or 0)
    if gst_inr <= 0:
        return {"is_inter_state": False, "cgst": 0, "sgst": 0, "igst": 0}
    if seller and buyer and seller == buyer:
        cgst = gst_inr // 2
        return {"is_inter_state": False, "cgst": cgst, "sgst": gst_inr - cgst, "igst": 0}
    return {"is_inter_state": True, "cgst": 0, "sgst": 0, "igst": gst_inr}


def sac_code() -> str:
    return str(getattr(_settings(), "GST_SAC_CODE", "") or "").strip()
