"""
Paid Execution Add-Ons & Per-Fix Credit Metering.

Lets Dristik monetize remediation execution (GitHub Sprint PRs, WordPress/Shopify/Webflow
in-place deploys, Edge SEO rules, and Managed Agency Retainers) on top of core audits using
the existing atomic org credit wallet in `identity_store`.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional, Tuple

from app.domain.commercial.tiers import CREDIT_LIST_PRICE_INR, CREDIT_LIST_PRICE_USD
from app.domain.models import RemediationPatch

SPRINT_BUNDLE_DISCOUNT_PCT = 0.20
SPRINT_MAX_CREDITS_PER_15_PATCHES = 40


@dataclass(frozen=True)
class ExecutionAddonSku:
    id: str
    name: str
    category: str  # credit_pack | autopilot | managed_retainer
    billing_cycle: str  # one_time | monthly
    price_inr: int
    price_usd: int
    included_credits: int
    highlights: Tuple[str, ...]


EXECUTION_ADDON_CATALOG: Tuple[ExecutionAddonSku, ...] = (
    ExecutionAddonSku(
        id="fix_pack_50",
        name="Fix Execution Pack (50 Credits)",
        category="credit_pack",
        billing_cycle="one_time",
        price_inr=500,
        price_usd=6,
        included_credits=50,
        highlights=(
            "Deploy up to 10 technical/meta fixes or 1 bundled Sprint PR",
            "Works across GitHub PRs and WordPress in-place updates",
            "Automatic credit refund if remote platform rejects deployment",
        ),
    ),
    ExecutionAddonSku(
        id="fix_pack_200",
        name="Growth Fix Pack (200 Credits)",
        category="credit_pack",
        billing_cycle="one_time",
        price_inr=1800,
        price_usd=22,
        included_credits=200,
        highlights=(
            "Deploy up to 5 bundled Monthly Sprint PRs or 25 schema/AEO fixes",
            "Durable pre-patch rollback snapshots included",
            "T+1d technical recrawl certification after every deploy",
        ),
    ),
    ExecutionAddonSku(
        id="autopilot_growth_monthly",
        name="Autopilot Growth Add-On",
        category="autopilot",
        billing_cycle="monthly",
        price_inr=7999,
        price_usd=99,
        included_credits=250,
        highlights=(
            "Recurring monthly audit + 250 fix execution credits / month",
            "Bundled GitHub Sprint PRs & WordPress in-place SEO/schema deploys",
            "Closed-loop GSC + GA4 + AI citation before/after attribution",
        ),
    ),
    ExecutionAddonSku(
        id="managed_agency_retainer",
        name="Managed AI + Human Agency Retainer",
        category="managed_retainer",
        billing_cycle="monthly",
        price_inr=29999,
        price_usd=360,
        included_credits=1000,
        highlights=(
            "Done-for-you monthly SEO, GEO, AEO & CRO execution + specialist QA",
            "Client approval portal + verified monthly ROI executive deck",
            "Up to 15 fixes, 4 entity-rich articles & authority outreach per month",
        ),
    ),
)


def credits_for_patch(patch: RemediationPatch) -> int:
    """Deterministic per-patch execution credit tariff based on operation & scope."""
    op = str(getattr(getattr(patch, "operation", ""), "value", getattr(patch, "operation", ""))).upper()
    title = (patch.title or "").lower()
    if op in {"INSERT_BODY", "REWRITE_CONTENT", "CREATE_PAGE"} or "rewrite" in title or "article" in title:
        return 15
    if op in {"UPDATE_JSONLD", "INJECT_SCHEMA", "ADD_FAQ"} or "schema" in title or "json-ld" in title or "faq" in title:
        return 8
    return 5


def quote_sprint_credits(patches: List[RemediationPatch]) -> Dict[str, Any]:
    """Quote credits for deploying a batch of patches as a Sprint (20% bundle discount, capped at 40 per 15 patches)."""
    per_patch = [{"patch_id": p.patch_id, "title": p.title, "credits": credits_for_patch(p)} for p in patches]
    raw_total = sum(item["credits"] for item in per_patch)
    if len(patches) <= 1:
        final_credits = raw_total
    else:
        discounted = max(1, int(round(raw_total * (1.0 - SPRINT_BUNDLE_DISCOUNT_PCT))))
        bundle_cap = SPRINT_MAX_CREDITS_PER_15_PATCHES * max(1, (len(patches) + 14) // 15)
        final_credits = min(discounted, bundle_cap)

    return {
        "patch_count": len(patches),
        "raw_credits": raw_total,
        "final_credits": final_credits,
        "discount_credits": max(0, raw_total - final_credits),
        "estimated_price_inr": final_credits * CREDIT_LIST_PRICE_INR,
        "estimated_price_usd": round(final_credits * CREDIT_LIST_PRICE_USD, 2),
        "items": per_patch,
    }


def list_execution_addons() -> List[Dict[str, Any]]:
    return [asdict(sku) for sku in EXECUTION_ADDON_CATALOG]


class ExecutionBillingGuard:
    """Atomically charges and refunds execution credits against an org's existing credit wallet."""

    def __init__(self, wallet_store: Any = None):
        self._wallet_store = wallet_store

    @property
    def wallet(self) -> Any:
        if self._wallet_store is not None:
            return self._wallet_store
        from app.identity.store import get_store
        return get_store()

    def authorize_and_debit(
        self,
        *,
        org_id: str,
        credits: int,
        reference_id: str,
        note: str,
        patch_count: int = 1,
    ) -> Tuple[bool, int]:
        if credits <= 0:
            return True, self.wallet.get_credit_balance(org_id)
        return self.wallet.debit_credits(
            org_id,
            credits,
            reference_id=reference_id,
            audit_tier="fix_execution",
            pages_count=max(1, patch_count),
            note=note,
            entry_type="EXECUTION_DEBIT",
        )

    def refund(self, *, org_id: str, credits: int, reference_id: str, reason: str) -> int:
        if credits <= 0:
            return self.wallet.get_credit_balance(org_id)
        # Uses AUDIT_REFUND idempotency class in identity_store so repeated error paths never double-refund.
        return self.wallet.add_credits(
            org_id,
            credits,
            entry_type="AUDIT_REFUND",
            reference_id=f"exec_refund:{reference_id}",
            note=f"Execution refund: {reason}"[:240],
        )


execution_billing = ExecutionBillingGuard()
