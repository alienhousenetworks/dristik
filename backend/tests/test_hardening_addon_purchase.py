"""Paying for an execution add-on must grant the credits it advertises, exactly once."""
import uuid

import pytest

from app.api.routes.platform.payments import _all_purchasable_plans, _fulfil_order
from app.domain.commercial.execution_addons import EXECUTION_ADDON_CATALOG
from app.domain.commercial.payments.store import OrderRecord, get_payment_store
from app.identity.store import get_store


def _pay(plan_id: str, times: int = 1) -> int:
    ids = get_store()
    org = ids.create_organization(f"Org {uuid.uuid4().hex[:6]}", f"o-{uuid.uuid4().hex[:8]}", "professional")["org_id"]
    before = ids.get_credit_balance(org)
    plan = next(p for p in _all_purchasable_plans() if p["id"] == plan_id)
    oid, pid = f"order_{uuid.uuid4().hex}", f"pay_{uuid.uuid4().hex}"
    get_payment_store().save_order(OrderRecord(
        order_id=oid, plan_id=plan_id, plan_name=plan["name"], amount_inr=plan["price_inr"],
        amount_paise=plan["price_inr"] * 100, target_url="https://a.example", org_id=org, status="created"))
    for _ in range(times):  # browser callback and webhook both fulfil
        _fulfil_order(oid, pid, "sig", target_url=None, org_id=None)
    return ids.get_credit_balance(org) - before


@pytest.mark.parametrize("sku", EXECUTION_ADDON_CATALOG, ids=lambda s: s.id)
def test_addon_grants_its_credits_once(sku):
    assert _pay(sku.id, times=2) == sku.included_credits
