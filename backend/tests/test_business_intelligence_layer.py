"""Business Intelligence & Understanding Layer (Agents 0-5, Waves 0-5): contract and acceptance tests.

LLM agents are replaced by scripted runners; everything deterministic (Wave 0, routing, validator,
market collection, canonical post-processing, persistence, bridge) runs for real.
"""
from __future__ import annotations

import asyncio
import inspect
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import pytest

from app.orchestration.business_intelligence import (
    AgentUnavailable,
    BusinessBlackboard,
    BusinessIntelligenceLayer,
    ClaimContract,
    ClaimType,
    DeterministicValidator,
    SharedInputEnvelope,
    SharedOutputEnvelope,
    VerificationStatus,
    mint_stable_id,
    parse_envelope,
    pre_classify_site,
    run_wave0,
)
from app.orchestration.business_intelligence.blackboard import NamespacePermissionError
from app.orchestration.business_intelligence.contracts import (
    UNKNOWN,
    AuditContext,
    EntityRegistry,
    EntityType,
    ExternalEvidenceItem,
    OfferingCandidate,
)
from app.orchestration.business_intelligence.schemas import (
    AGENT_0, AGENT_1, AGENT_2, AGENT_3, AGENT_4, AGENT_5, REQUIRED_DIMENSIONS, RESULT_KEYS, validate_result,
)

# ============================================================== fixtures and helpers
HOME_HTML = """<html lang="en"><head><title>Acme Cloud</title>
<script type="application/ld+json">{"@context":"https://schema.org","@type":"Organization","name":"Acme Software Inc."}</script>
<script type="application/ld+json">{"@type":"SoftwareApplication","name":"Acme Close"}</script></head>
<body><header><nav><a href="/pricing">Pricing</a><a href="/our-story">Our story</a><a href="/who-we-help">Customers</a></nav></header>
<main><h1>Close your books faster</h1><p>Acme Close helps finance teams close the books faster.</p>
<button class="btn">Start free trial</button></main>
<footer><a href="/terms">Terms of service</a> © 2026 Acme Software Inc.</footer></body></html>"""

PRICING_HTML = """<html><body><main><h1>Plans</h1><div class="toggle">Monthly / Annual</div>
<table><tr><th>Plan</th><th>Price</th></tr><tr><td>Starter</td><td>$49 per user per month</td></tr>
<tr><td>Pro</td><td>$99 per user per month, billed annually</td></tr><tr><td>Enterprise</td><td>Contact sales</td></tr></table>
<details><summary>Billing FAQ</summary>Refunds within 30 days.</details></main></body></html>"""


def saas_pages() -> List[Dict[str, Any]]:
    return [
        {"url": "https://acme.example/", "html": HOME_HTML,
         "text": "Close your books faster\nAcme Close helps finance teams close the books faster. Trusted by 300 companies.\n"
                 "© 2026 Acme Software Inc.", "internal_links": ["/pricing", "/our-story", "/who-we-help", "/terms"]},
        {"url": "https://acme.example/pricing", "html": PRICING_HTML, "title": "Plans",
         "text": "Plans\nStarter $49 per user per month.\nPro $99 per user per month, billed annually.\n"
                 "Enterprise: Contact sales.\nMonthly / Annual"},
        {"url": "https://acme.example/our-story", "title": "Our story",
         "text": "Founded in 2015, Acme Software Inc. is headquartered in Austin, Texas. Our mission is to make month-end calm."},
        {"url": "https://acme.example/who-we-help", "title": "Who we help",
         "text": "Built for CFOs and finance teams. Case study: “Acme cut our close time in half.” — Jane Doe, CFO at Globex"},
        {"url": "https://acme.example/terms", "title": "Terms",
         "text": "Terms of service. Refund policy: refunds within 30 days. Subscriptions auto-renew. Cancel anytime."},
        {"url": "https://acme.example/blog/office-party", "title": "Office party",
         "text": "We had a lovely office party with cake."},
    ]


def ctx(**kw: Any) -> AuditContext:
    base = dict(audit_id="aud_1", tenant_id="org_1", domain="acme.example", website_url="https://acme.example",
                crawl_completeness=1.0)
    base.update(kw)
    return AuditContext(**base)


def full_result(agent_id: str, **overrides: Any) -> Dict[str, Any]:
    """A result that satisfies the agent's schema (every required dimension explicitly UNKNOWN)."""
    res: Dict[str, Any] = {k: [] for k in RESULT_KEYS[agent_id]}
    for k in ("holistic_business_thesis", "semantic_routing_table", "entity_registry", "identity", "classification",
              "footprint_and_channels", "positioning", "ecosystem_and_context", "thesis_comparison",
              "catalogue_summary", "customer_model_summary", "journey_and_lifecycle", "existing_vs_potential",
              "revenue_architecture", "free_offerings", "commercial_terms", "sales_and_conversion_funnel",
              "financial_indicators", "canonical_business_profile", "arbitration_log", "epistemic_ledger",
              "completeness_scores", "downstream_context_summary"):
        if k in res:
            res[k] = {}
    if agent_id in REQUIRED_DIMENSIONS and agent_id != AGENT_5:
        res["dimensions"] = {d: UNKNOWN for d in REQUIRED_DIMENSIONS[agent_id]}
    res.update(overrides)
    return res


def ev_with(env: SharedInputEnvelope, text: str) -> str:
    for e in env.routed_evidence:
        if text in e.content:
            return e.evidence_id
    raise AssertionError(f"no routed evidence contains {text!r}")


class Script:
    """Scripted agent runner. handlers: {agent_id | (agent_id, task_mode): dict | callable | Exception}."""

    def __init__(self, handlers: Optional[Dict[Any, Any]] = None):
        self.handlers = handlers or {}
        self.calls: List[tuple] = []

    async def __call__(self, agent_id: str, env: SharedInputEnvelope) -> SharedOutputEnvelope:
        self.calls.append((agent_id, env.task_mode, env))
        h = self.handlers.get((agent_id, env.task_mode), self.handlers.get(agent_id))
        if h is None:
            h = {"result": full_result(agent_id)} if agent_id in RESULT_KEYS else {"result": {}}
        r = h(env) if callable(h) else h
        if inspect.isawaitable(r):
            r = await r
        if isinstance(r, BaseException):
            raise r
        if isinstance(r, SharedOutputEnvelope):
            return r
        out, _ = parse_envelope(agent_id, env.audit_context.audit_id, r)
        return out

    def count(self, agent_id: str, mode: Optional[str] = None) -> int:
        return sum(1 for a, m, _ in self.calls if a == agent_id and (mode is None or m == mode))


def agent0_ok(env: SharedInputEnvelope) -> Dict[str, Any]:
    pages = {(urlparse(p.url).path.strip("/").rsplit("/", 1)[-1] or "home"): p.page_id for p in env.page_index}
    home = next(p.page_id for p in env.page_index if p.url == "https://acme.example/")
    return {"result": full_result(
        AGENT_0,
        holistic_business_thesis={"company_name": "Acme", "business_classification": {"primary": "B2B"},
                                  "thesis_confidence": 0.7, "supporting_page_ids": [home]},
        page_classification_table=[{"page_id": pages["pricing"], "domain_tags": ["commercial"]},
                                   {"page_id": pages["our-story"], "domain_tags": ["identity"]}],
        semantic_routing_table={"agent_4_commercial": {"page_ids": [pages["pricing"], "pg_does_not_exist"]}},
        entity_registry={"company_id": "comp_acme",
                         "offering_candidates": [{"candidate_id": "off_c01", "name": "Acme Close", "page_ids": [home]},
                                                 {"candidate_id": "off_c02", "name": "Ghost", "page_ids": ["pg_nope"]}]},
        excluded_pages=[{"page_id": pages["office-party"], "reason": "blog noise"},
                        {"page_id": pages["terms"], "reason": "legal boilerplate"}],
    )}


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "bi.db"))
    return tmp_path


# ============================================================== Wave 0
def test_stable_ids_and_rerun_idempotency():
    assert mint_stable_id("off", "Acme Cloud Pro", "comp_1") == mint_stable_id("off", "  acme   cloud pro ", "comp_1")
    a, b = run_wave0(saas_pages()), run_wave0(saas_pages())
    assert [p.page_id for p in a.page_index] == [p.page_id for p in b.page_index]
    assert [e.evidence_id for e in a.evidence_store] == [e.evidence_id for e in b.evidence_store]


def test_wave0_chunks_without_cutting_sentences_and_extracts_structure():
    long_text = " ".join(f"Sentence number {i} explains a detail of the product." for i in range(200))
    w0 = run_wave0([{"url": "https://acme.example/", "text": long_text}])
    blocks = [e for e in w0.evidence_store if e.evidence_type == "text_block"]
    assert len(blocks) > 1
    assert all(b.content.rstrip().endswith(".") for b in blocks)
    assert " ".join(b.content for b in blocks).split() == long_text.split()

    w0 = run_wave0(saas_pages())
    by_url = {p.url: p for p in w0.page_index}
    home, pricing = by_url["https://acme.example/"], by_url["https://acme.example/pricing"]
    assert w0.homepage_page_id == home.page_id and home.depth == 0
    assert by_url["https://acme.example/pricing"].nav_location == "header"
    assert by_url["https://acme.example/terms"].nav_location == "footer"
    assert by_url["https://acme.example/blog/office-party"].nav_location == "orphan"
    assert {"Organization", "SoftwareApplication"} <= set(home.json_ld_types)
    assert {"price_toggle_detected", "accordion_or_tab_detected"} <= set(pricing.hidden_content_flags)
    assert any(e.evidence_type == "table" for e in w0.evidence_store if e.page_id == pricing.page_id)
    assert any(e.evidence_type == "cta_list" and "Start free trial" in e.content for e in w0.evidence_store)
    assert home.copyright_year == 2026
    cands = w0.price_candidates
    assert any(c["amount"] == "49" and c["unit"] == "user" and c["frequency"] == "month" for c in cands)
    assert any(c["amount"] == "99" and c["billed"] == "billed annually" for c in cands)
    assert any(c["price_visibility"] == "custom_quote_only" and c["amount"] is None for c in cands)


def test_pre_classifier_routes_non_standard_urls_and_flags_toggles():
    pages = [
        {"url": "https://acme.example/manifesto", "title": "Our Manifesto",
         "text": "Founded in 2019. Acme Inc. is headquartered in Austin. Our mission is simple."},
        {"url": "https://acme.example/investment", "title": "Investment",
         "text": "Starter plan $49/month billed annually (monthly/annual toggle). Contact sales for Enterprise."},
        {"url": "https://acme.example/who-we-help", "title": "Who We Help",
         "text": "Trusted by 200+ enterprises. Case study: Built for CTOs and engineering teams."},
    ]
    index, evs, safety_routes, price_cands = pre_classify_site(pages)
    by_url = {p.url: p for p in index}
    assert by_url["https://acme.example/manifesto"].page_id in safety_routes["agent_1_discovery"]
    assert by_url["https://acme.example/investment"].page_id in safety_routes["agent_4_commercial"]
    assert by_url["https://acme.example/who-we-help"].page_id in safety_routes["agent_3_customer"]
    assert "price_toggle_detected" in by_url["https://acme.example/investment"].hidden_content_flags
    assert any(c["amount"] == "49" and c["currency"] == "$" for c in price_cands)


def test_blackboard_enforces_namespace_ownership_and_never_overwrites():
    bb = BusinessBlackboard(audit_id="aud_1", crawl_id="crw_1")
    assert bb.write("business.identity", "business.discovery.v3", {"v": 1}) == 1
    assert bb.write("business.identity", "business.discovery.v3", {"v": 2}) == 2
    assert bb.read_version("business.identity", 1) == {"v": 1}
    with pytest.raises(NamespacePermissionError):
        bb.write("business.identity", "business.commercial.v3", {"hack": True})


# ============================================================== Wave 1 routing
def test_routing_post_processing_recall_safety_net_and_integrity():
    from app.orchestration.business_intelligence.routing import finalize_routing

    w0 = run_wave0(saas_pages())
    env = SharedInputEnvelope(audit_context=ctx(), page_index=w0.page_index)
    plan = finalize_routing(ctx(), w0, agent0_ok(env)["result"])
    ids = {(urlparse(p.url).path.strip("/").rsplit("/", 1)[-1] or "home"): p.page_id for p in w0.page_index}
    classified = {r["page_id"] for r in plan.classification_table}
    excluded = {r["page_id"] for r in plan.excluded_pages}
    assert classified | excluded == {p.page_id for p in w0.page_index} and not classified & excluded
    assert any("pg_does_not_exist" in w for w in plan.warnings)
    # /terms was excluded by Agent 0 but has strong legal/billing signals: safety net force-adds it.
    add = [a for a in plan.safety_net_additions if a["page_id"] == ids["terms"]]
    assert add and add[0]["agent"] == "agent_4_commercial" and add[0]["was_excluded_by_agent0"]
    assert ids["terms"] in plan.routes["agent_4_commercial"]["page_ids"]
    assert ids["office-party"] not in plan.routes["agent_4_commercial"]["page_ids"]
    # The homepage serves every specialist.
    assert all(ids["home"] in r["page_ids"] for r in plan.routes.values())
    assert any("Ghost" in w for w in plan.warnings)
    assert any(b["severity"] == "minor" and "incompletely captured" in b["description"] for b in plan.blind_spots)


def test_budget_trimming_drops_whole_low_ranked_pages(monkeypatch):
    from app.orchestration.business_intelligence.routing import deterministic_plan, routed_evidence

    monkeypatch.setenv("BI_EVIDENCE_TOKEN_CAP", "60")
    pages = saas_pages() + [{"url": f"https://acme.example/pricing-{i}", "text": f"Plan {i} costs $1{i} per month. " * 20}
                            for i in range(5)]
    w0 = run_wave0(pages)
    plan = deterministic_plan(ctx(), w0, reason="test")
    chosen = routed_evidence(plan, "agent_4_commercial", w0)
    chosen_pages = {e.page_id for e in chosen}
    for pid in chosen_pages:  # whole pages only
        assert {e.evidence_id for e in w0.evidence_store if e.page_id == pid} <= {e.evidence_id for e in chosen}
    assert plan.dropped_for_budget["agent_4_commercial"]
    dropped = plan.dropped_for_budget["agent_4_commercial"][0]
    assert "agent_4_commercial" in next(p for p in w0.page_index if p.page_id == dropped).dropped_for_budget


@pytest.mark.asyncio
async def test_agent0_retries_twice_then_routes_deterministically():
    runner = Script({AGENT_0: RuntimeError("model down")})
    layer = BusinessIntelligenceLayer(agent_runner=runner)
    profile, bb, _ = await layer.run(audit_context=ctx(), crawled_pages=saas_pages())
    assert runner.count(AGENT_0, "main") == 3
    master = bb.read_latest("business.master")
    assert master["result"]["routing_degraded"] is True
    assert bb.history("business.master")[0]["writer"] == "wave_1_fallback"
    # Fallback candidates come from JSON-LD, so the ID space still exists.
    assert any(c["name"] == "Acme Close" for c in master["result"]["entity_registry"]["offering_candidates"])
    assert profile.mode == "partial" and profile.reduced_confidence


@pytest.mark.asyncio
async def test_large_site_two_pass_classification_on_fast_model():
    pages = [{"url": f"https://big.example/p{i}", "text": f"Page {i} features and integrations."} for i in range(320)]
    pages.insert(0, {"url": "https://big.example/", "text": "Big Co. Pricing from $10 per month."})
    runner = Script({(AGENT_0, "classify_batch"): lambda env: {"result": {"page_classification_table": [
        {"page_id": r["page_id"], "domain_tags": ["offering"]} for r in env.task_payload["batch"]]}}})
    layer = BusinessIntelligenceLayer(agent_runner=runner)
    await layer.run(audit_context=ctx(domain="big.example", website_url="https://big.example"), crawled_pages=pages)
    batches = [env for a, m, env in runner.calls if m == "classify_batch"]
    assert len(batches) == 4 and all(env.model_tier_override == "fast_slm" for env in batches)
    final = next(env for a, m, env in runner.calls if a == AGENT_0 and m == "main")
    assert final.agent0_inputs["large_site"] is True
    assert len(final.agent0_inputs["batch_classifications"]) == 321
    assert sum(1 for r in final.agent0_inputs["site_inventory"] if not r.get("compact")) == 150


# ============================================================== Wave 3 validator
def _env(agent_id: str, result: Dict[str, Any], claims: Optional[List[ClaimContract]] = None, **kw: Any) -> SharedOutputEnvelope:
    return SharedOutputEnvelope(agent_id=agent_id, audit_id="aud_1", result=result, claims=claims or [], **kw)


def _claim(agent: str, cid: str, dim: str, value: Any, ev: List[str], quote: str = "", **kw: Any) -> ClaimContract:
    return ClaimContract(claim_id=cid, agent_id=agent, entity_type=kw.pop("entity_type", EntityType.COMPANY),
                         entity_id=kw.pop("entity_id", "comp_1"), dimension=dim, value=value,
                         claim_type=kw.pop("claim_type", ClaimType.OBSERVED), evidence_ids=ev, supporting_quote=quote, **kw)


def test_validator_grounding_hallucinations_mapping_and_hybrid_conflict():
    w0 = run_wave0([{"url": "https://acme.example/pricing", "text": "Acme Pro costs $99/month. Contact sales for Enterprise."}])
    ev_id = w0.evidence_store[0].evidence_id
    outputs = {
        AGENT_1: _env(AGENT_1, {"classification": {"customer_classification": "B2B"}}, [
            _claim(AGENT_1, "cl_ok", "pro_price", "$99/month", [ev_id], "Acme Pro costs $99/month",
                   entity_type=EntityType.PRICE, entity_id="off_c01"),
            _claim(AGENT_1, "cl_bad_ev", "revenue", "$10M", ["ev_nonexistent"], "$10M"),
        ]),
        AGENT_2: _env(AGENT_2, {"candidate_resolution": [{"candidate_id": "off_c01", "final_id": "off_pro_final", "decision": "CONFIRM"}],
                                "offerings": [{"offering_id": "off_pro_final", "name": "Acme Pro"}]}),
        AGENT_3: _env(AGENT_3, {"customer_segments": [
            {"segment_type": "B2B", "name": "Enterprises", "served_offering_candidate_ids": ["off_c01"]},
            {"segment_type": "B2C", "name": "Consumers", "served_offering_candidate_ids": ["off_c01"]}]}),
        AGENT_4: _env(AGENT_4, {"pricing_records": [
            {"pricing_id": "p1", "offering_link": "off_c01", "package_name": "Pro", "amount": 99, "currency": "$",
             "price_visibility": "public_exact", "evidence_ids": [ev_id], "original_text": "$99/month",
             "billing_unit": "flat", "billing_frequency": "monthly"},
            {"pricing_id": "p2", "offering_link": "off_c01", "package_name": "Enterprise", "amount": 500,
             "price_visibility": "custom_quote_only", "evidence_ids": [ev_id]}]}),
    }
    report = DeterministicValidator().validate(outputs=outputs, evidence_store=w0.evidence_store, crawl_completeness=0.5)
    assert [c.claim_id for c in report.verified_claims] == ["cl_ok"]
    assert report.verified_claims[0].entity_id == "off_pro_final"
    assert any(r["reason"] == "HALLUCINATED_EVIDENCE_ID" for r in report.rejected_claims)
    assert any(c.conflict_type == "custom_quote_has_numeric_amount" for c in report.conflicts)
    # "Contact sales" never becomes a number in what downstream reads.
    p2 = next(r for r in report.corrected_outputs[AGENT_4]["pricing_records"] if r["pricing_id"] == "p2")
    assert p2["amount"] is None
    assert outputs[AGENT_4].result["pricing_records"][1]["amount"] == 500  # the agent's own output is untouched
    hybrid = next(c for c in report.conflicts if c.conflict_type == "customer_model_hybrid_check")
    assert hybrid.status == "compatible_needs_confirmation"
    assert report.crawl_completeness_capped is True
    assert report.coverage_summary[AGENT_1].coverage_ratio <= 0.5


def test_content_grounding_requires_value_in_quote():
    w0 = run_wave0([{"url": "https://acme.example/", "text": "Pro costs $99 per month. We have 12 offices. "
                     "Acme Software Inc. builds accounting automation for finance teams."}])
    ev = w0.evidence_store[0].evidence_id
    claims = [
        _claim(AGENT_1, "price_wrong", "price", "$12", [ev], "Pro costs $99 per month"),          # number not in quote
        _claim(AGENT_1, "no_quote", "brand_name", "Acme", [ev], ""),                               # observed without quote
        _claim(AGENT_1, "bad_quote", "brand_name", "Acme", [ev], "Acme is the best"),              # quote not in evidence
        _claim(AGENT_1, "desc_ok", "value_proposition", "accounting automation for finance teams", [ev],
               "builds accounting automation for finance teams"),
        _claim(AGENT_1, "desc_weak", "value_proposition", "the most secure banking platform worldwide", [ev],
               "builds accounting automation for finance teams"),
        _claim(AGENT_1, "inferred", "business_type", "SaaS", [ev], claim_type=ClaimType.INFERRED),
        _claim(AGENT_1, "hypo", "market_size", "large", [ev], claim_type=ClaimType.HYPOTHESIS),
    ]
    report = DeterministicValidator().validate(outputs={AGENT_1: _env(AGENT_1, {}, claims)}, evidence_store=w0.evidence_store)
    status = {c.claim_id: c.verification_status for c in report.verified_claims + report.pending_claims}
    assert status["desc_ok"] == VerificationStatus.VERIFIED
    for cid in ("price_wrong", "no_quote", "bad_quote", "desc_weak", "inferred"):
        assert status[cid] == VerificationStatus.PENDING_VERIFICATION, cid
    assert "hypo" not in status and any(r["reason"] == "HYPOTHESIS_NOT_ALLOWED" for r in report.rejected_claims)


def test_conflicting_grounded_claims_become_conflicted_and_agent1_rules():
    w0 = run_wave0([
        {"url": "https://acme.example/terms", "text": "These terms are between you and Acme Holdings Ltd."},
        {"url": "https://acme.example/about", "text": "Acme Software was started by two friends in 2015. We sell in India."},
    ])
    terms, about = (e.evidence_id for e in w0.evidence_store)
    claims = [
        _claim(AGENT_1, "ln1", "legal_name", "Acme Holdings Ltd", [terms], "Acme Holdings Ltd"),
        _claim(AGENT_1, "ln2", "legal_name", "Acme Software", [about], "Acme Software was started"),
        _claim(AGENT_1, "fy", "founding_history", "Founded 2012", [about], "started by two friends"),
    ]
    result = full_result(AGENT_1, footprint_and_channels={"countries": ["India", "Atlantis"]})
    report = DeterministicValidator().validate(outputs={AGENT_1: _env(AGENT_1, result, claims)},
                                               evidence_store=w0.evidence_store, page_index=w0.page_index)
    status = {c.claim_id: c.verification_status for c in report.verified_claims + report.pending_claims}
    rules = {v["rule"] for v in report.rule_violations}
    assert "legal_name_unsupported" in rules          # "Acme Software": no suffix, not from a legal block
    assert status["ln2"] == VerificationStatus.PENDING_VERIFICATION
    assert status["ln1"] == VerificationStatus.VERIFIED
    assert status["fy"] != VerificationStatus.VERIFIED and "founding_year_not_in_evidence" in rules
    assert "unknown_country" in rules and not any("India" in v["detail"] for v in report.rule_violations if v["rule"] == "unknown_country")

    claims2 = [_claim(AGENT_1, "a", "headquarters", "Austin", [about], "Acme Software was started by two friends in 2015",
                      ), _claim(AGENT_1, "b", "headquarters", "Berlin", [terms], "Acme Holdings Ltd")]
    w1 = run_wave0([{"url": "https://acme.example/a", "text": "HQ: Austin."}, {"url": "https://acme.example/b", "text": "HQ: Berlin."}])
    a, b = (e.evidence_id for e in w1.evidence_store)
    claims2 = [_claim(AGENT_1, "a", "headquarters", "Austin", [a], "HQ: Austin"),
               _claim(AGENT_1, "b", "headquarters", "Berlin", [b], "HQ: Berlin")]
    rep2 = DeterministicValidator().validate(outputs={AGENT_1: _env(AGENT_1, {}, claims2)}, evidence_store=w1.evidence_store)
    assert {c.verification_status for c in rep2.pending_claims} == {VerificationStatus.CONFLICTED}
    conflict = next(c for c in rep2.conflicts if c.conflict_type == "claim_value_conflict")
    assert set(conflict.claim_ids) == {"a", "b"}


def test_offering_customer_commercial_rules_and_cross_agent_contradictions():
    w0 = run_wave0([
        {"url": "https://acme.example/pricing", "text": "Acme Pro: ₹999 per month. Acme Free is free forever."},
        {"url": "https://acme.example/customers", "text": "Trusted by retailers. We love shoppers."},
    ])
    price_ev, cust_ev = (e.evidence_id for e in w0.evidence_store)
    pages = [p.page_id for p in w0.page_index]
    registry = EntityRegistry(company_id="comp", offering_candidates=[
        OfferingCandidate(candidate_id="off_c01", name="Acme Pro"), OfferingCandidate(candidate_id="off_c02", name="Lost")])
    outputs = {
        AGENT_1: _env(AGENT_1, {"classification": {"customer_classification": "B2C"},
                                "footprint_and_channels": {"countries": ["United States"]}}),
        AGENT_2: _env(AGENT_2, {
            "candidate_resolution": [{"candidate_id": "off_c01", "final_id": "off_pro", "decision": "CONFIRM"}],
            "offerings": [
                {"offering_id": "off_pro", "name": "Acme Pro", "mapped_candidate_ids": ["off_c01"], "access_model": "freemium",
                 "variants_and_tiers": ["Pro", "Team"], "evidence_ids": [price_ev], "source_page_ids": [pages[0]],
                 "dependencies": ["off_missing"]},
                {"offering_id": "off_csv", "name": "CSV export", "newly_discovered": True, "evidence_ids": [],
                 "source_page_ids": []},
                {"offering_id": "off_pro_dup", "name": "acme pro", "newly_discovered": True, "evidence_ids": [price_ev],
                 "source_page_ids": [pages[0]]}]}),
        AGENT_3: _env(AGENT_3, {
            "customer_segments": [
                {"segment_id": "s1", "name": "Shoppers", "segment_type": ["B2B", "B2C"], "customer_status": "confirmed",
                 "evidence_ids": [cust_ev], "size": "5000 stores"},
                {"segment_id": "s2", "name": "Lonely", "segment_type": "B2C", "customer_status": "targeted",
                 "evidence_ids": [cust_ev]}],
            "icps": [{"icp_id": "i1", "evidence_ids": [], "buying_committee": [{"role": "chief vibes officer"}]}]}),
        AGENT_4: _env(AGENT_4, {
            "pricing_records": [{"pricing_id": "p1", "offering_link": "off_c01", "package_name": "Pro", "amount": "999",
                                 "currency": "INR", "evidence_ids": [price_ev], "original_text": "₹999 per month",
                                 "billing_unit": "flat", "billing_frequency": "monthly", "price_visibility": "public_exact"},
                                {"pricing_id": "p2", "offering_link": "off_c01", "package_name": "Pro annual",
                                 "amount": "9000", "currency": "INR", "evidence_ids": [price_ev], "original_text": "x",
                                 "billing_unit": "per_user", "billing_frequency": "annual"},
                                {"pricing_id": "p3", "offering_link": "unresolved", "package_name": "Mystery",
                                 "amount": None, "price_visibility": "undisclosed", "unresolved_reason": "no product named"}],
            "price_range_summaries": [{"pricing_ids": ["p1", "p2"], "entry": "4999"}],
            "financial_indicators": {"arr": "$5M ARR"}}),
    }
    report = DeterministicValidator().validate(outputs=outputs, evidence_store=w0.evidence_store,
                                               page_index=w0.page_index, entity_registry=registry)
    rules = {v["rule"] for v in report.rule_violations}
    expected = {"candidate_not_resolved", "offering_without_evidence", "feature_named_as_offering", "dangling_dependency",
            "b2b_b2c_merged", "confirmed_without_proof", "numeric_statistic_not_in_evidence", "icp_without_evidence",
            "unknown_buyer_role", "price_not_in_evidence", "range_mixes_incomparable_records",
            "range_value_not_a_published_price", "unpublished_financial_figure", "regional_pricing_unknown"}
    assert expected <= rules, expected - rules
    kinds = {c.conflict_type for c in report.conflicts}
    assert {"free_vs_paid", "tier_missing_from_pricing", "geography_currency_mismatch", "orphan_segment"} <= kinds
    assert any(d["kind"] == "offering" and set(d["ids"]) == {"off_pro", "off_pro_dup"} for d in report.entity_duplicates)
    assert report.unresolved_price_links[0]["pricing_id"] == "p3"
    a4 = report.corrected_outputs[AGENT_4]
    assert a4["financial_indicators"]["arr"] == UNKNOWN
    assert a4["pricing_records"][0]["price_verified"] is True and a4["pricing_records"][1]["price_verified"] is False
    assert report.corrected_outputs[AGENT_3]["customer_segments"][0]["validated_status"] == "not_confirmed"


def test_coverage_counts_required_dimensions_not_model_claims():
    w0 = run_wave0([{"url": "https://acme.example/", "text": "Acme Software Inc. Our mission is calm month-ends."}])
    ev = w0.evidence_store[0].evidence_id
    dims = {d: UNKNOWN for d in REQUIRED_DIMENSIONS[AGENT_1]}
    dims.update({"legal_name": "Acme Software Inc.", "seasonal_patterns": "NOT_APPLICABLE"})
    del dims["vision"]
    env = _env(AGENT_1, full_result(AGENT_1, dimensions=dims),
               [_claim(AGENT_1, "c1", "legal_name", "Acme Software Inc.", [ev], "Acme Software Inc.")])
    env.coverage.coverage_ratio = 0.99  # model-reported numbers are ignored
    report = DeterministicValidator().validate(outputs={AGENT_1: env}, evidence_store=w0.evidence_store)
    cov = report.coverage_summary[AGENT_1]
    assert cov.required_dimensions == len(REQUIRED_DIMENSIONS[AGENT_1])
    assert cov.supported_dimensions == 2
    assert cov.coverage_ratio == round(2 / len(REQUIRED_DIMENSIONS[AGENT_1]), 3)
    assert report.dimension_status[AGENT_1]["vision"] == "not_evaluated"
    assert any("not evaluated" in e for e in report.schema_report[AGENT_1])


# ============================================================== Wave 2 runtime behaviour
@pytest.mark.asyncio
async def test_evidence_request_tool_grants_pages_and_logs_requests():
    def commercial(env: SharedInputEnvelope) -> Dict[str, Any]:
        if not env.evidence_requests_log:
            return {"status": "needs_evidence", "evidence_requests": [
                {"semantic_query": "founded headquartered mission", "reason": "company story not routed"},
                {"requested_page_ids": ["pg_fake"], "reason": "typo"}]}
        return {"result": full_result(AGENT_4)}

    runner = Script({AGENT_0: agent0_ok, AGENT_4: commercial})
    w0 = run_wave0(saas_pages())
    story = next(p.page_id for p in w0.page_index if p.url.endswith("/our-story"))
    layer = BusinessIntelligenceLayer(agent_runner=runner)
    _, bb, report = await layer.run(audit_context=ctx(), crawled_pages=saas_pages())
    first, second = [env for a, m, env in runner.calls if a == AGENT_4][:2]
    assert story not in {e.page_id for e in first.routed_evidence}
    assert story in {e.page_id for e in second.routed_evidence}
    reqs = bb.read_latest("business.commercial")["evidence_requests"]
    assert reqs[0]["granted"] and story in reqs[0]["granted_page_ids"]
    assert not reqs[1]["granted"] and reqs[1]["denied_reason"]
    assert report.routing_quality_report["total_evidence_requests"] == 2


@pytest.mark.asyncio
async def test_timeout_retry_and_structure_only_repair():
    w0 = run_wave0(saas_pages())
    story = next(e for e in w0.evidence_store if "Founded in 2015" in e.content)
    calls = {"n": 0}

    def discovery(env: SharedInputEnvelope) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            return asyncio.TimeoutError()
        claim = {"entity_type": "company", "entity_id": "comp", "dimension": "founding_history", "value": "2015",
                 "claim_type": "observed", "evidence_ids": [story.evidence_id], "supporting_quote": "Founded in 2015"}
        if env.task_mode == "repair":
            return {"result": full_result(AGENT_1), "claims": [claim]}
        return {"result": {"identity": {}}, "claims": [claim]}   # missing most of the schema

    def offering(env: SharedInputEnvelope) -> Any:
        if env.task_mode == "repair":  # a "repair" that invents a fact must be rejected
            return {"result": full_result(AGENT_2), "claims": [{"entity_type": "offering", "entity_id": "x",
                    "dimension": "features", "value": "Teleportation", "evidence_ids": [], "supporting_quote": ""}]}
        return {"result": {"offerings": []}}

    runner = Script({AGENT_0: agent0_ok, AGENT_1: discovery, AGENT_2: offering})
    _, bb, _ = await BusinessIntelligenceLayer(agent_runner=runner).run(audit_context=ctx(), crawled_pages=saas_pages())
    a1 = bb.read_latest("business.identity")
    assert a1["provenance"]["attempts"] == 2 and a1["provenance"]["repair_attempts"] == 1
    assert a1["status"] == "completed" and "structure repaired" in " ".join(a1["warnings"])
    a2 = bb.read_latest("business.offerings")
    assert a2["status"] == "partial" and any("changed claimed facts" in w for w in a2["warnings"])
    assert not any(c["value"] == "Teleportation" for c in a2["claims"])


@pytest.mark.asyncio
async def test_specialist_failure_marks_domain_unavailable_and_reduced_confidence():
    runner = Script({AGENT_0: agent0_ok, AGENT_3: AgentUnavailable("budget exceeded")})
    profile, _, report = await BusinessIntelligenceLayer(agent_runner=runner).run(audit_context=ctx(), crawled_pages=saas_pages())
    assert report.agent_status[AGENT_3] == "failed"
    assert profile.domain_status["customers"] == "unavailable"
    assert profile.completeness_scores["customers"] == 0.0
    assert profile.mode == "partial" and profile.reduced_confidence
    agent5_env = next(env for a, m, env in runner.calls if a == AGENT_5)
    assert agent5_env.task_payload["domain_status"]["customers"] == "unavailable"


# ============================================================== Wave 4/5 Agent 5 and canonical profile
def agent5_result(env: SharedInputEnvelope) -> Dict[str, Any]:
    ext = [e.ext_ev_id for e in env.external_evidence]
    report = env.upstream_outputs["validator_report"]
    some_conflict = report["conflicts"][0]["conflict_id"] if report["conflicts"] else None
    return {"result": full_result(AGENT_5, canonical_business_profile={
        "company_identity": {"brand_name": "Acme"},
        "canonical_offerings": [{"offering_id": "off_close", "name": "Acme Close", "linked_pricing_ids": ["p_ghost"],
                                 "linked_segment_ids": ["seg_fin"], "linked_icp_ids": ["icp_x"]}],
        "canonical_customer_segments": [{"segment_id": "seg_fin", "name": "Finance teams"},
                                        {"segment_id": "seg_orphan", "name": "Students"}],
        "competitors": [{"name": "Rival", "evidence_ids": ext[:1],
                         "price_comparison": {"currency": "$", "billing_unit": "per_user"}},
                        {"name": "Hallucinated Rival", "evidence_ids": ["ext_ev_nope"]}],
        "strengths": [{"statement": "Fast close", "label": "FACT", "evidence_ids": []},
                      {"statement": "Loved by CFOs"}],
        "market_profile": {"market_category": "Accounting software"},
        "market_dimensions": {"market_category": "Accounting software"},
    }, arbitration_log={"resolved_conflicts": [{"conflict_id": some_conflict, "decision": "x"}] if some_conflict else []},
        completeness_scores={"overall": 0.99})}


@pytest.mark.asyncio
async def test_canonical_post_processing_enforces_evidence_links_labels_and_conflict_traceability():
    async def collector(ctx_, report):
        return [ExternalEvidenceItem(ext_ev_id="ext_ev_1", source_url="https://rival.example/",
                                     source_type="competitor_site", content="Rival accounting tools")]

    runner = Script({AGENT_0: agent0_ok, AGENT_5: agent5_result})
    profile, bb, report = await BusinessIntelligenceLayer(agent_runner=runner, market_collector=collector).run(
        audit_context=ctx(), crawled_pages=saas_pages())
    assert [c["name"] for c in profile.competitors] == ["Rival"]
    assert "price_comparison" not in profile.competitors[0]                      # not comparable
    off = profile.canonical_offerings[0]
    assert off["linked_pricing_ids"] == [] and off["no_public_price"] is True       # dangling link removed
    assert off["linked_icp_ids"] == []
    segs = {s["segment_id"]: s for s in profile.canonical_customer_segments}
    assert segs["seg_fin"]["orphan"] is False and segs["seg_orphan"]["orphan"] is True
    assert {s["label"] for s in profile.strengths} == {"HYPOTHESIS"}               # FACT without evidence, unlabelled
    assert profile.completeness_scores["overall"] < 0.99                          # system value wins
    assert profile.integrity_report["agent_reported_completeness"] == {"overall": 0.99}
    # Every validator conflict is either resolved with a rationale or still listed as unresolved.
    unresolved = {u["conflict_id"] for u in profile.arbitration_log["unresolved_conflicts"]}
    assert {c.conflict_id for c in report.conflicts} <= unresolved
    assert profile.mode == "full" and bb.latest_version("business.canonical") == 1


@pytest.mark.asyncio
async def test_prices_owned_by_agent4_are_published_when_agent5_omits_them():
    def a4(env):
        ev = ev_with(env, "Starter $49")
        return {"result": full_result(AGENT_4, pricing_records=[
            {"pricing_id": "p1", "offering_link": "company-level", "package_name": "Starter", "amount": "49",
             "currency": "$", "billing_unit": "per_user", "billing_frequency": "monthly", "evidence_ids": [ev],
             "original_text": "Starter $49 per user per month"},
            {"pricing_id": "p2", "offering_link": "company-level", "package_name": "Enterprise", "amount": "1000",
             "price_visibility": "custom_quote_only", "evidence_ids": [ev], "original_text": "Contact sales"}])}

    runner = Script({AGENT_0: agent0_ok, AGENT_4: a4})
    profile, _, _ = await BusinessIntelligenceLayer(agent_runner=runner).run(audit_context=ctx(), crawled_pages=saas_pages())
    recs = {r["pricing_id"]: r for r in profile.pricing_structure["records"]}
    assert profile.pricing_structure["source"] == "business.commercial.v3 (validated)"
    assert recs["p1"]["price_verified"] is True
    assert recs["p2"]["amount"] is None          # "Contact sales" never becomes a number


@pytest.mark.asyncio
async def test_internal_only_mode_keeps_market_unknown():
    runner = Script({AGENT_0: agent0_ok, AGENT_5: agent5_result})
    profile, _, _ = await BusinessIntelligenceLayer(agent_runner=runner).run(
        audit_context=ctx(), crawled_pages=saas_pages(), allow_external_research=False)
    assert profile.mode == "internal_only"
    assert profile.competitors == []
    assert profile.market_profile["status"] == UNKNOWN
    assert profile.completeness_scores["market"] == 0.0


@pytest.mark.asyncio
async def test_agent5_fallback_and_deterministic_assembly():
    def judge_down(env: SharedInputEnvelope) -> Any:
        if env.model_tier_override == "reasoning_model":
            return agent5_result(env)
        return RuntimeError("judge unavailable")

    runner = Script({AGENT_0: agent0_ok, AGENT_5: judge_down})
    profile, _, _ = await BusinessIntelligenceLayer(agent_runner=runner).run(audit_context=ctx(), crawled_pages=saas_pages())
    assert profile.profile_metadata["arbitrated_by_fallback"] is True and profile.reduced_confidence

    runner = Script({AGENT_0: agent0_ok, AGENT_5: RuntimeError("everything down")})
    profile, _, _ = await BusinessIntelligenceLayer(agent_runner=runner).run(audit_context=ctx(), crawled_pages=saas_pages())
    assert profile.mode == "partial" and profile.profile_metadata["arbitration_status"] == "unavailable"
    assert profile.arbitration_log["unresolved_conflicts"] is not None


@pytest.mark.asyncio
async def test_staged_synthesis_for_large_payloads(monkeypatch):
    monkeypatch.setenv("BI_AGENT5_MAX_PAYLOAD_TOKENS", "10")
    runner = Script({AGENT_0: agent0_ok, (AGENT_5, "domain_reconcile"): lambda env: {"result": {"domain": env.task_payload["domain"], "reconciled": {}}},
                     (AGENT_5, "final_assembly"): agent5_result_final})
    profile, _, _ = await BusinessIntelligenceLayer(agent_runner=runner).run(audit_context=ctx(), crawled_pages=saas_pages())
    assert runner.count(AGENT_5, "domain_reconcile") == 4 and runner.count(AGENT_5, "final_assembly") == 1
    final = next(env for a, m, env in runner.calls if m == "final_assembly")
    assert set(final.upstream_outputs["domain_reconciliations"]) == {"identity", "offerings_pricing", "customers", "market"}
    assert profile.profile_metadata["staged_synthesis"] is True


def agent5_result_final(env: SharedInputEnvelope) -> Dict[str, Any]:
    return {"result": full_result(AGENT_5, canonical_business_profile={"company_identity": {"brand_name": "Acme"}})}


@pytest.mark.asyncio
async def test_adversarial_conflicting_upstream_is_preserved_not_guessed():
    def disc(env):
        story = ev_with(env, "Founded in 2015")
        return {"result": full_result(AGENT_1, classification={"customer_classification": "B2C"}), "claims": [
            {"entity_type": "company", "entity_id": "comp", "dimension": "headquarters", "value": "Austin",
             "evidence_ids": [story], "supporting_quote": "headquartered in Austin"}]}

    def icp(env):
        return {"result": full_result(AGENT_3, customer_segments=[{"segment_id": "s", "name": "Finance teams",
                                                                    "segment_type": "B2B", "served_offering_candidate_ids": ["off_c01"]}])}

    def agent5_silent(env):  # arbitrates nothing
        return {"result": full_result(AGENT_5, canonical_business_profile={"company_identity": {"brand_name": "Acme"}})}

    runner = Script({AGENT_0: agent0_ok, AGENT_1: disc, AGENT_3: icp, AGENT_5: agent5_silent})
    profile, _, report = await BusinessIntelligenceLayer(agent_runner=runner).run(audit_context=ctx(), crawled_pages=saas_pages())
    mismatch = next(c for c in report.conflicts if c.conflict_type == "customer_model_mismatch")
    unresolved = {u["conflict_id"]: u for u in profile.arbitration_log["unresolved_conflicts"]}
    assert mismatch.conflict_id in unresolved and unresolved[mismatch.conflict_id]["note"] == "not addressed by Agent 5"
    assert any(d["disagreement"] == {"point": "business_classification", "agent_0": "B2B", "agent_1": "B2C"}
               for d in report.thesis_deltas)


# ============================================================== persistence, versioning, cache
@pytest.mark.asyncio
async def test_persistence_versions_profiles_and_reuses_classifications(db):
    from app.orchestration.business_intelligence import store

    runner = Script({AGENT_0: agent0_ok})
    layer = BusinessIntelligenceLayer(agent_runner=runner, persist=True, org_id="org_1")
    p1, _, _ = await layer.run(audit_context=ctx(), crawled_pages=saas_pages())
    runner2 = Script({AGENT_0: agent0_ok})
    p2, bb2, _ = await BusinessIntelligenceLayer(agent_runner=runner2, persist=True, org_id="org_1").run(
        audit_context=ctx(), crawled_pages=saas_pages())
    assert (p1.profile_version, p2.profile_version) == (1, 2)
    assert store.get_canonical("org_1", "acme.example")["version"] == 2
    assert store.get_canonical("org_1", "acme.example", version=1)["profile"]["audit_id"] == "aud_1"
    assert bb2.latest_version("business.canonical") == 2  # rerun of the same audit continues, never overwrites
    assert store.read_blackboard("aud_1", "business.canonical", version=1) is not None
    agent0_env = next(env for a, m, env in runner2.calls if a == AGENT_0)
    assert agent0_env.agent0_inputs["cached_classifications"]
    runs = store.agent_runs("aud_1")
    assert {r["agent_id"] for r in runs} >= {AGENT_0, AGENT_1, AGENT_2, AGENT_3, AGENT_4, AGENT_5}


# ============================================================== bridge with the real pipeline objects
@pytest.mark.asyncio
async def test_runtime_bridge_reads_real_crawl_fields_and_wires_downstream(db):
    from app.domain.models import BusinessProfile, CrawlManifest, PageEvidence
    from app.orchestration.business_intelligence.runtime_bridge import run_business_intelligence_into_blackboard
    from app.orchestration.cognition.blackboard import CognitiveBlackboard

    seen: List[Dict[str, Any]] = []

    class FakeModelRouter:
        client = type("C", (), {"provider": "anthropic"})()

        async def generate_structured(self, **kwargs):
            seen.append(kwargs)
            if kwargs["agent_role"] == "Semantic Business Strategist":
                return {"result": full_result(AGENT_5, canonical_business_profile={
                    "company_identity": {"brand_name": "Acme"}, "industries": ["Accounting software"],
                    "canonical_offerings": [{"offering_id": "off_close", "name": "Acme Close", "offering_type": "saas"}]},
                    downstream_context_summary={"seo": "Focus on close automation"})}
            return {"result": {}}

    bb = CognitiveBlackboard("run_1", "https://acme.example")
    pages = [
        PageEvidence(url="https://acme.example/", title="Acme", h1=["Close faster"],
                     body_text="Acme Close helps finance teams. Starter $49 per user per month.",
                     rendered_html=HOME_HTML, footer_info={"text_excerpt": "© 2026 Acme Software Inc.",
                                                           "legal_links": [{"label": "Terms", "href": "https://acme.example/terms"}]},
                     nav_items=[{"label": "Pricing", "href": "https://acme.example/pricing", "is_cta": False}]),
        PageEvidence(url="https://acme.example/pricing", title="Pricing", text_content="Pro $99 per user per month.",
                     render_status="static_ok"),
    ]
    bb.pages = pages
    bb.crawl_manifest = CrawlManifest(domain="acme.example", base_url="https://acme.example", pages=pages,
                                      total_pages_discovered=10, total_pages_crawled=2)
    bb.business_profile = BusinessProfile(business_name="Old guess")
    canonical = await run_business_intelligence_into_blackboard(analysis_id="aud_bridge", blackboard=bb,
                                                                model_router=FakeModelRouter(), org_id="")
    assert canonical is not None
    discovery_call = next(k for k in seen if k["agent_role"] == "Business Discovery Agent")
    import json
    payload = json.loads(discovery_call["additional_context"])
    texts = " ".join(e["content"] for e in payload["routed_evidence"])
    assert "Acme Close helps finance teams" in texts and "© 2026 Acme Software Inc." in texts
    assert payload["audit_context"]["domain"] == "acme.example"
    assert payload["audit_context"]["crawl_completeness"] == 0.2
    assert "$49" in discovery_call["grounding_text"]                 # prices are not stripped as ungrounded
    assert discovery_call["max_claims"] >= 1000 and "OUTPUT CONTRACT" in discovery_call["task_card"]
    strategist_call = next(k for k in seen if k["agent_role"] == "Semantic Business Strategist")
    assert "business.commercial.v3" in strategist_call["grounding_text"]   # upstream records ground Agent 5's numbers
    assert canonical.mode == "partial"                                # 2 of 10 pages crawled
    assert bb.blackboard_state["business_canonical"]["company_identity"]["brand_name"] == "Acme"
    assert bb.site_facts["business_canonical"]["version"] == canonical.profile_version
    assert bb.site_facts["business_canonical"]["downstream_context_summary"]["seo"] == "Focus on close automation"
    assert bb.business_profile.business_name == "Acme" and bb.business_profile.products == ["Acme Close"]
    assert bb.blackboard_state["business_profile_source"] == f"business.canonical v{canonical.profile_version}"


@pytest.mark.asyncio
async def test_agent5_fallback_refused_on_small_context_provider():
    from app.orchestration.business_intelligence.runtime_bridge import make_model_router_runner

    class Router:
        client = type("C", (), {"provider": "groq"})()

        async def generate_structured(self, **kwargs):  # pragma: no cover - must not be reached
            raise AssertionError("fallback should be refused before calling the model")

    env = SharedInputEnvelope(audit_context=ctx(), model_tier_override="reasoning_model")
    with pytest.raises(AgentUnavailable):
        await make_model_router_runner(Router())(AGENT_5, env)


# ============================================================== Wave 3.5 market evidence
@pytest.mark.asyncio
async def test_market_collector_seeds_from_validated_claims_and_logs_unreachable():
    from app.orchestration.business_intelligence.contracts import ValidatorReport
    from app.orchestration.business_intelligence.market import collect_market_evidence

    report = ValidatorReport(
        verified_claims=[ClaimContract(claim_id="c", agent_id=AGENT_1, entity_type=EntityType.COMPANY, entity_id="x",
                                       dimension="primary_industry", value="accounting software",
                                       verification_status=VerificationStatus.VERIFIED),
                         ClaimContract(claim_id="g", agent_id=AGENT_1, entity_type=EntityType.COMPANY, entity_id="x",
                                       dimension="countries", value=["India"], verification_status=VerificationStatus.VERIFIED)],
        pending_claims=[ClaimContract(claim_id="p", agent_id=AGENT_1, entity_type=EntityType.COMPANY, entity_id="x",
                                      dimension="primary_industry", value="crypto casino")])
    queries: List[tuple] = []

    async def serp(q, loc, lang):
        queries.append((q, loc))
        return [{"url": "https://rival.example/", "title": "Rival", "description": "Accounting software"},
                {"url": "https://www.g2.com/compare", "title": "G2"},
                {"url": "https://acme.example/", "title": "us"}]

    async def fetch(url):
        if url.endswith("/about"):
            raise PermissionError("robots_blocked")
        return 200, "<html><body><main>Rival accounting software. Plans from $20.</main></body></html>"

    bundle = await collect_market_evidence(ctx(), report, serp_fn=serp, fetch_fn=fetch)
    assert any("accounting software" in q for q, _ in queries) and not any("casino" in q for q, _ in queries)
    assert all(loc == 2356 for _, loc in queries)                       # India
    types = {i.source_type for i in bundle.items}
    assert {"review_site", "search_result", "competitor_site"} <= types
    assert not any("acme.example" in i.source_url for i in bundle.items)
    assert bundle.competitor_candidates[0]["domain"] == "rival.example"
    assert {"url": "https://rival.example/about", "reason": "robots_blocked"} in bundle.unreachable
    assert all(0 < i.source_quality_score <= 1 for i in bundle.items)

    none = await collect_market_evidence(ctx(), report, org_id="")
    assert none.mode == "internal_only" and not none.items


# ============================================================== Part 12 business types
SITES: Dict[str, List[Dict[str, Any]]] = {
    "b2b_saas": saas_pages(),
    "b2c_ecommerce": [
        {"url": "https://shoe.example/", "text": "Shoe Co. Free shipping on orders over $50. Shop running shoes."},
        {"url": "https://shoe.example/products/runner", "text": "Runner X. $120. Add to cart. In stock. Sizes 6-12."},
        {"url": "https://shoe.example/returns", "text": "Refund policy: returns within 30 days."}],
    "hybrid_retail": [
        {"url": "https://mix.example/", "text": "Mix supplies offices and families."},
        {"url": "https://mix.example/business", "text": "For teams: volume pricing. Request a quote."},
        {"url": "https://mix.example/shop", "text": "Home desk $199. Add to cart."}],
    "agency": [
        {"url": "https://agency.example/", "text": "We are a design agency. Our services: branding, web design."},
        {"url": "https://agency.example/packages", "text": "Retainer from £3,000 per month. Hourly $150 per hour."},
        {"url": "https://agency.example/work", "text": "Case study: Globex rebrand. Testimonial from the CMO."}],
    "marketplace": [
        {"url": "https://mkt.example/", "text": "Buy and sell handmade goods. Sellers pay a 5% commission."},
        {"url": "https://mkt.example/sell", "text": "Designed for makers. Listing fee $0.20 per item."}],
    "fintech": [
        {"url": "https://pay.example/", "text": "Pay Ltd. is regulated by the FCA. Payments for startups."},
        {"url": "https://pay.example/pricing", "text": "1.4% + 20p per transaction. Contact sales for custom pricing."}],
    "healthcare": [
        {"url": "https://clinic.example/", "text": "City Clinic. Book an appointment. Our doctors. Since 1998."},
        {"url": "https://clinic.example/fees", "text": "Consultation ₹800. Insurance accepted."}],
    "education": [
        {"url": "https://learn.example/", "text": "Learn Python online. Built for students."},
        {"url": "https://learn.example/courses", "text": "Course: Python 101 $49 one-time. Free trial for 7 days."}],
    "manufacturing": [
        {"url": "https://steel.example/", "text": "Steel GmbH manufactures fasteners. Specifications and SKU lists."},
        {"url": "https://steel.example/distributors", "text": "Our distributors in Germany and Austria. Request a quote."}],
    "travel": [
        {"url": "https://trip.example/", "text": "Trip tours to Bali. Packages from $899 per person."},
        {"url": "https://trip.example/cancellation", "text": "Cancellation policy: full refund 30 days before."}],
    "local_business": [
        {"url": "https://bakery.example/", "text": "Joe's Bakery, 12 Main St, Springfield. Open 7am-7pm. Our story since 1990."}],
    "non_english": [
        {"url": "https://firma.example/", "html": "<html lang='de'><body><main>Firma GmbH. Preise ab 29 € pro Monat.</main></body></html>",
         "text": "Firma GmbH. Preise ab 29 EUR pro Monat."}],
    "js_heavy": [
        {"url": "https://spa.example/", "html": "<html><body><div id=\"root\"></div></body></html>", "text": ""},
        {"url": "https://spa.example/pricing", "html": "<div id=\"root\"></div>", "text": "", "status_code": 200}],
    "minimal": [{"url": "https://tiny.example/", "text": "Welcome."}],
}


def _exclude_everything(env: SharedInputEnvelope) -> Dict[str, Any]:
    """Worst-case Agent 0: excludes every page. Recall must come from the deterministic safety net."""
    return {"result": full_result(AGENT_0, holistic_business_thesis={"thesis_confidence": 0.1},
                                  excluded_pages=[{"page_id": p.page_id, "reason": "noise"} for p in env.page_index])}


@pytest.mark.asyncio
@pytest.mark.parametrize("agent0", ["excludes_everything", "offline"])
@pytest.mark.parametrize("kind", sorted(SITES))
async def test_business_types_end_to_end_deterministic_guarantees(kind, agent0):
    pages = SITES[kind]
    host = pages[0]["url"].split("/")[2]
    runner = Script({AGENT_0: _exclude_everything if agent0 == "excludes_everything" else RuntimeError("offline")})
    profile, bb, report = await BusinessIntelligenceLayer(agent_runner=runner).run(
        audit_context=ctx(domain=host, website_url=f"https://{host}", crawl_completeness=0.9), crawled_pages=pages)
    inv = bb.read_latest("crawl.site_inventory")
    master = bb.read_latest("business.master")["result"]
    routes = master["semantic_routing_table"]
    pages_by_url = {p["url"]: p for p in inv["pages"]}
    # Pages with strong price/billing signals always reach the commercial agent, whatever Agent 0 did.
    for p in inv["pages"]:
        if max(p["signal_strength"].get("commercial", 0), p["signal_strength"].get("legal_terms", 0)) >= 1.0:
            assert p["page_id"] in routes["agent_4_commercial"]["page_ids"], (kind, p["url"])
    # Every specialist gets the homepage, so no agent is blind.
    home = pages_by_url[pages[0]["url"]]["page_id"]
    assert all(home in r["page_ids"] for r in routes.values())
    blind = " ".join(b["description"] for b in master["crawl_blind_spots"])
    if kind in ("minimal", "js_heavy", "local_business"):
        assert "No page with pricing signals" in blind
    if kind == "js_heavy":
        assert "failed to render" in blind
        assert any("script_loaded_content" in p["hidden_content_flags"] for p in inv["pages"])
    if kind == "non_english":
        assert pages_by_url[pages[0]["url"]]["language"] == "de"
    # No market evidence and/or degraded routing: never published as a complete ("full") profile.
    assert profile.mode == ("partial" if agent0 == "offline" else "internal_only")
    assert profile.completeness_scores["market"] == 0.0
    assert profile.completeness_scores["overall"] <= 0.9


# ============================================================== Part 12.3 evaluation
@pytest.mark.asyncio
async def test_evaluation_metrics_against_gold_set():
    from app.orchestration.business_intelligence.evaluation import aggregate, evaluate_run

    def a4(env):
        pricing = ev_with(env, "Starter $49")
        return {"result": full_result(AGENT_4, pricing_records=[
            {"pricing_id": "p1", "offering_link": "company-level", "package_name": "Starter", "amount": "49", "currency": "$",
             "billing_unit": "per_user", "billing_frequency": "monthly", "evidence_ids": [pricing], "original_text": "$49"}])}

    def a5(env):
        recs = env.upstream_outputs[AGENT_4]["result"]["pricing_records"]
        return {"result": full_result(AGENT_5, canonical_business_profile={
            "canonical_offerings": [{"offering_id": "o", "name": "Acme Close"}],
            "canonical_customer_segments": [{"name": "Finance teams", "segment_type": "B2B"}],
            "pricing_structure": {"records": recs}})}

    runner = Script({AGENT_0: agent0_ok, AGENT_4: a4, AGENT_5: a5})
    layer = BusinessIntelligenceLayer(agent_runner=runner)
    profile, _, report = await layer.run(audit_context=ctx(), crawled_pages=saas_pages())
    gold = {"offerings": ["Acme Close", "Acme Reports"],
            "prices": [{"package_name": "Starter", "amount": "49", "billing_unit": "per_user", "billing_frequency": "monthly"},
                       {"package_name": "Pro", "amount": "99", "billing_unit": "per_user", "billing_frequency": "monthly"}],
            "segments": [{"name": "Finance teams", "segment_type": "B2B"}],
            "seeded_conflicts": ["orphan_segment"]}
    m = evaluate_run(profile, report, gold, routing=layer.diagnostics["routing"], run_log=layer.run_log)
    assert m["offerings"]["precision"] == 1.0 and m["offerings"]["recall"] == 0.5
    assert m["price_accuracy"] == 0.5 and m["segment_agreement"] == 1.0
    assert m["hallucinated_evidence_id_rate"] == 0.0 and m["agent_calls"] >= 6
    assert set(aggregate([m])) >= {"offering_f1", "price_accuracy", "completeness_calibration_error"}


def test_schema_validator_catches_enum_and_null_violations():
    errs = validate_result(AGENT_4, full_result(AGENT_4, pricing_records=[{"price_visibility": "maybe",
                                                                           "billing_frequency": "fortnightly"}],
                                                financial_indicators=None))
    assert any("price_visibility" in e for e in errs) and any("billing_frequency" in e for e in errs)
    assert any("financial_indicators is null" in e for e in errs)
    assert validate_result(AGENT_4, full_result(AGENT_4)) == []


def test_downstream_brief_is_size_capped_for_every_agent_prompt():
    import json

    from app.orchestration.business_intelligence.contracts import CanonicalBusinessProfile
    from app.orchestration.business_intelligence.runtime_bridge import BRIEF_MAX_CHARS, downstream_brief

    big = CanonicalBusinessProfile(audit_id="a", profile_version=3,
                                   canonical_offerings=[{"offering_id": f"o{i}", "name": "x" * 80} for i in range(300)],
                                   downstream_context_summary={"seo": "y" * 20000})
    brief = downstream_brief(big)
    assert len(json.dumps(brief)) <= BRIEF_MAX_CHARS and brief["version"] == 3 and brief["truncated"]


# ============================================================== one AI run, reused by the reports
def _payload_ev(kwargs: Dict[str, Any], text: str) -> str:
    import json

    payload = json.loads(kwargs["additional_context"])
    for e in payload.get("routed_evidence") or []:
        if text in e["content"]:
            return e["evidence_id"]
    raise AssertionError(text)


class _CountingRouter:
    """Fake ModelRouter: scripted BI agents; records every call so second runs are visible."""

    client = type("C", (), {"provider": "anthropic"})()

    def __init__(self, fail_roles: tuple = ()):
        self.calls: List[str] = []
        self.fail_roles = fail_roles

    async def generate_structured(self, **kwargs):
        role = kwargs.get("agent_role") or ""
        self.calls.append(role)
        if kwargs.get("capability") != "business_intelligence":
            return {"status": "completed", "claims": [], "observations": {}}
        if role in self.fail_roles:
            return {"status": "unavailable", "unavailable_reason": "model down"}
        if role == "Business Discovery Agent":
            return {"result": full_result(AGENT_1), "claims": [
                {"entity_type": "company", "entity_id": "comp", "dimension": "headquarters", "value": "Austin",
                 "evidence_ids": [_payload_ev(kwargs, "headquartered in Austin")], "supporting_quote": "headquartered in Austin"},
                {"entity_type": "company", "entity_id": "comp", "dimension": "headquarters", "value": "Berlin",
                 "evidence_ids": [_payload_ev(kwargs, "Berlin office")], "supporting_quote": "Our head office is in Berlin"},
                {"entity_type": "company", "entity_id": "comp", "dimension": "founding_history", "value": "2015",
                 "evidence_ids": [_payload_ev(kwargs, "Founded in 2015")], "supporting_quote": "Founded in 2015"},
                {"entity_type": "company", "entity_id": "comp", "dimension": "business_type", "value": "SaaS",
                 "claim_type": "inferred", "evidence_ids": [_payload_ev(kwargs, "Founded in 2015")]},
                {"entity_type": "company", "entity_id": "comp", "dimension": "revenue", "value": "$10M",
                 "evidence_ids": ["ev_made_up"], "supporting_quote": "$10M"}]}
        if role == "Semantic Business Strategist":
            return {"result": full_result(AGENT_5, canonical_business_profile={
                "company_identity": {"brand_name": "Acme", "value_proposition": "Close the books faster"},
                "canonical_offerings": [{"offering_id": "off_close", "name": "Acme Close"}]})}
        return {"result": {}}


def _bridge_blackboard():
    from app.domain.models import CrawlManifest, PageEvidence
    from app.orchestration.cognition.blackboard import CognitiveBlackboard

    bb = CognitiveBlackboard("run_h", "https://acme.example")
    pages = [
        PageEvidence(url="https://acme.example/", title="Acme", h1=["Close the books faster"],
                     body_text="Acme Close helps finance teams close the books faster. Founded in 2015."),
        PageEvidence(url="https://acme.example/about", title="About",
                     body_text="Acme Software Inc. is headquartered in Austin, Texas."),
        PageEvidence(url="https://acme.example/contact", title="Contact us",
                     body_text="Contact Acme. Visit our Berlin office: our head office is in Berlin."),
        PageEvidence(url="https://acme.example/pricing", title="Pricing", body_text="Starter costs $49 per user per month."),
    ]
    bb.pages = pages
    bb.crawl_manifest = CrawlManifest(domain="acme.example", base_url="https://acme.example", pages=pages,
                                      total_pages_discovered=4, total_pages_crawled=4)
    return bb


@pytest.mark.asyncio
async def test_business_agents_run_with_ai_once_and_reports_reuse_that_run(db):
    from app.orchestration.business_intelligence.report_handoff import HANDOFF_AGENTS, HANDOFF_KEY
    from app.orchestration.business_intelligence.runtime_bridge import run_business_intelligence_into_blackboard
    from app.orchestration.runtime.registry import SPECIALIST_AGENTS_V3
    from app.orchestration.runtime.specialist import SpecialistAgent

    bb = _bridge_blackboard()
    router = _CountingRouter()
    await run_business_intelligence_into_blackboard(analysis_id="aud_h", blackboard=bb, model_router=router, org_id="")
    first_run_calls = len(router.calls)
    assert HANDOFF_KEY in bb.blackboard_state

    for aid in HANDOFF_AGENTS:
        result = await SpecialistAgent(SPECIALIST_AGENTS_V3[aid], router).run(bb)
        assert result["mode"] == "BUSINESS_LAYER" and result["observations"]["model_call"] is False
        assert bb.blackboard_state["agent_results"][aid] is result
    assert len(router.calls) == first_run_calls          # no second model call for Agents 0-5

    disc = bb.blackboard_state["agent_results"]["business.discovery.v3"]["claims"]
    by_label = {}
    for c in disc:
        by_label.setdefault(c.get("label"), []).append(c["statement"])
    assert any("Founding history: 2015" in s for s in by_label["FACT"])
    assert any("Business type: SaaS" in s for s in by_label["INFERENCE"])
    contradiction = next(s for s in by_label["CONFLICT"] if "contradicts itself" in s)
    assert "Austin" in contradiction and "Berlin" in contradiction
    assert not any("Austin" in s for s in by_label.get("FACT", []))   # conflicted values are not stated as facts
    assert not any("$10M" in c["statement"] for c in disc)              # rejected claims are dropped
    obs = bb.blackboard_state["agent_results"]["business.discovery.v3"]["observations"]
    assert obs["rejected_claims"] >= 1

    # Evidence links resolve in the audit's own evidence store, and the registry holds the findings.
    fact = next(c for c in disc if c.get("label") == "FACT")
    assert fact["evidence_refs"] and all(bb.evidence_store.get(r) for r in fact["evidence_refs"])
    stored = bb.evidence_store.get(fact["evidence_refs"][0])
    assert "Founded in 2015" in (stored.text or "") and stored.url == "https://acme.example/"
    registry_ids = {c.id for c in bb.claim_registry.get_all()}
    assert fact["claim_id"] in registry_ids

    strategist = bb.blackboard_state["agent_results"]["business.semantic_strategist.v3"]["claims"]
    assert any(c["statement"] == "Value proposition: Close the books faster" for c in strategist)

    # Search intent is not part of the business layer: it keeps its own model call.
    await SpecialistAgent(SPECIALIST_AGENTS_V3["business.intent.v3"], router).run(bb)
    assert len(router.calls) == first_run_calls + 1


@pytest.mark.asyncio
async def test_failed_first_run_agent_is_reported_unavailable_without_a_second_run(db):
    from app.orchestration.business_intelligence.runtime_bridge import run_business_intelligence_into_blackboard
    from app.orchestration.runtime.registry import SPECIALIST_AGENTS_V3
    from app.orchestration.runtime.specialist import SpecialistAgent

    bb = _bridge_blackboard()
    router = _CountingRouter(fail_roles=("Ideal Customer Profile Agent", "ICP & Customer Agent",
                                         SPECIALIST_AGENTS_V3["business.icp.v3"].agent_name))
    await run_business_intelligence_into_blackboard(analysis_id="aud_f", blackboard=bb, model_router=router, org_id="")
    icp_name = SPECIALIST_AGENTS_V3["business.icp.v3"].agent_name
    assert router.calls.count(icp_name) == 2          # primary + one fallback-tier retry, inside the first run
    before = len(router.calls)
    result = await SpecialistAgent(SPECIALIST_AGENTS_V3["business.icp.v3"], router).run(bb)
    assert len(router.calls) == before
    assert result["status"] == "unavailable"
    assert "business analysis unavailable" in result["unavailable_reason"]


@pytest.mark.asyncio
async def test_without_a_business_layer_run_the_agents_use_their_normal_single_run():
    from app.orchestration.cognition.blackboard import CognitiveBlackboard
    from app.orchestration.runtime.registry import SPECIALIST_AGENTS_V3
    from app.orchestration.runtime.specialist import SpecialistAgent

    bb = _bridge_blackboard()
    router = _CountingRouter()
    result = await SpecialistAgent(SPECIALIST_AGENTS_V3["business.discovery.v3"], router).run(bb)
    assert result.get("mode") != "BUSINESS_LAYER" and router.calls   # the bridge never ran, so this is the only run
    assert isinstance(bb, CognitiveBlackboard)


def test_handoff_labels_cross_agent_conflicts_and_unlabelled_prices():
    from app.orchestration.business_intelligence.contracts import CanonicalBusinessProfile, ConflictRecord, ValidatorReport
    from app.orchestration.business_intelligence.report_handoff import build_report_handoff

    report = ValidatorReport(
        conflicts=[ConflictRecord(conflict_id="c1", conflict_type="tier_missing_from_pricing", parties=[AGENT_2, AGENT_4],
                                  description="Tier 'Team' is named on product pages but missing from pricing."),
                   ConflictRecord(conflict_id="c2", conflict_type="orphan_segment", parties=[AGENT_3],
                                  description="Segment 'Students' is served by no offering."),
                   ConflictRecord(conflict_id="c3", conflict_type="unresolved_offering_link", parties=[AGENT_4],
                                  description="model problem")],
        corrected_outputs={AGENT_4: {"pricing_records": [
            {"pricing_id": "p1", "package_name": "Starter", "amount": "49", "original_text": "$49",
             "price_verified": True, "evidence_ids": ["ev_1"]},
            {"pricing_id": "p2", "package_name": "Pro", "amount": "99", "original_text": "$99 per month",
             "price_verified": True, "evidence_ids": ["ev_1"]}]}})
    canonical = CanonicalBusinessProfile(audit_id="a", arbitration_log={"unresolved_conflicts": [{"conflict_id": "c1"}]},
                                         strengths=[{"statement": "Fast", "label": "HYPOTHESIS"}])
    agents = build_report_handoff(canonical, report)["agents"]
    a4 = [f["statement"] for f in agents[AGENT_4]["findings"]]
    assert any("Inconsistent business messaging" in s and "Team" in s for s in a4)
    assert any('"$49"' in s and "without a billing period" in s for s in a4)
    assert not any("$99 per month" in s for s in a4)
    assert agents[AGENT_3]["findings"] == []        # c2 was resolved by Agent 5 (not in unresolved list)
    assert not any("model problem" in f["statement"] for a in agents.values() for f in a["findings"])
    assert not any("Fast" in f["statement"] for f in agents[AGENT_5]["findings"])   # hypotheses are not findings
