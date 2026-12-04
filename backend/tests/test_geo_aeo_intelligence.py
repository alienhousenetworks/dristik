"""Code-enforced rules of the GEO/AEO intelligence layer."""
from app.domain.models import PageEvidence
from app.orchestration.geo_aeo_intelligence import (
    _Corpus,
    build_live_tests,
    entity_names,
    guard_facts,
    scrub_unmeasured,
    validate_eval,
    validate_geo,
)

B = "https://acme.example"


def _pages():
    return [
        PageEvidence(url=B, title="ACME | Digital Ecosystems", h1=["Beyond"], body_text="We build world-class platforms.",
                     raw_schema=[{"@type": "Organization", "name": "Acme Networks"}]),
        PageEvidence(url=B + "/services/data", title="Data | Acme Systems", h1=["Data"],
                     body_text="Acme Networks builds data pipelines and dashboards for retailers. Projects start at $5,000."),
        PageEvidence(url=B + "/blog", title="Blog | Acme Systems", h1=["Blog"], body_text="Notes."),
        PageEvidence(url=B + "/privacy", title="Privacy | ACME", h1=["Privacy"], body_text="What information do we collect? Email."),
    ]


def test_answer_requires_verified_direct_complete_supported_quote():
    corpus = _Corpus(_pages())
    from app.orchestration.finding_ai import norm_url
    cu = {norm_url(B + "/services/data"): B + "/services/data"}
    q = {"question": "What does Acme build?", "intent": "informational"}
    ok = validate_eval({"best_url": B + "/services/data", "answer_quote": "Acme Networks builds data pipelines and dashboards for retailers.",
                        "directness": "direct", "completeness": "complete", "evidence": "supported"}, q, cu, corpus, [])
    assert ok["verdict"] == "answered"
    fake = validate_eval({"best_url": B + "/services/data", "answer_quote": "We have 200 enterprise clients worldwide.",
                          "directness": "direct", "completeness": "complete", "evidence": "supported"}, q, cu, corpus, [])
    assert fake["verdict"] == "unanswered" and not fake["answer_quote"]
    partial = validate_eval({"best_url": B + "/services/data", "answer_quote": "Acme Networks builds data pipelines and dashboards for retailers.",
                             "directness": "direct", "completeness": "partial", "evidence": "supported"}, q, cu, corpus, [])
    assert partial["verdict"] == "partial"


def test_invented_facts_replaced_and_visibility_claims_removed():
    corpus = _Corpus(_pages())
    removed = []
    assert "$5,000" in guard_facts("Projects start at $5,000.", corpus.site, removed)
    out = guard_facts("Delivery in 6 weeks, ISO 27001 certified, 40% faster.", corpus.site, removed)
    assert "6 weeks" not in out and "ISO 27001" not in out and "40%" not in out
    assert "[business to confirm]" in out
    text = scrub_unmeasured("Add FAQ blocks. The site is invisible to ChatGPT. Publishing llms.txt will improve citations.",
                            live_measured=False, removed=removed)
    assert "invisible" not in text and "llms.txt" not in text and "Add FAQ blocks." in text


def test_citable_passage_needs_all_four_conditions_and_claim_proof_must_differ():
    corpus = _Corpus(_pages())
    raw = {
        "claims": [{"claim_quote": "We build world-class platforms.", "url": B, "status": "verified_on_site",
                    "support_quote": "world-class platforms"}],
        "passages": [
            {"url": B + "/services/data", "quote": "Acme Networks builds data pipelines and dashboards for retailers.",
             "self_contained": True, "specific": True, "entity_named": True, "supported": True, "verdict": "citable"},
            {"url": B, "quote": "We build world-class platforms.", "self_contained": True, "specific": False,
             "entity_named": False, "supported": False, "verdict": "citable"},
            {"url": B + "/privacy", "quote": "What information do we collect?", "verdict": "citable"},
        ],
    }
    out = validate_geo(raw, corpus, [], live_measured=False)
    assert out["claims"][0]["status"] == "unsupported"
    verdicts = [p["verdict"] for p in out["passages"]]
    assert verdicts == ["citable", "needs_work"]  # legal passage dropped, weak one downgraded


def test_live_errors_are_failed_to_retrieve_not_non_mentions():
    bench = {"evaluations": [
        {"query_text": "best data agency", "engine_id": "chatgpt", "engine_name": "ChatGPT", "status": "ERROR",
         "error_message": "HTTP 403: Key limit exceeded (total limit)", "raw_response": ""},
        {"query_text": "best data agency", "engine_id": "gemini", "engine_name": "Gemini", "status": "SUCCESS",
         "raw_response": "Acme Networks builds data pipelines and dashboards.", "citations": [B + "/services/data"],
         "was_mentioned": True},
    ]}
    live = build_live_tests(bench, _pages(), B, "Acme Networks")
    by = {t["engine"]: t for t in live["tests"]}
    assert by["ChatGPT"]["status"] == "Failed to retrieve" and "spending limit" in by["ChatGPT"]["reason"]
    assert by["Gemini"]["status"] == "Cited" and by["Gemini"]["cited_page_supports_answer"] == "supported"
    assert live["counts"]["Not mentioned"] == 0
    all_failed = build_live_tests({"evaluations": bench["evaluations"][:1]}, _pages(), B, "Acme Networks")
    assert all_failed["state"] == "failed" and "not zero" in all_failed["headline"].lower()


def test_entity_name_variants_detected():
    names = entity_names(_pages(), {"name": "Acme Networks"}, B)
    assert names["verdict"] == "inconsistent"
    assert {"Acme Networks", "Acme Systems"} <= {v["name"] for v in names["variants"]}


def test_inner_page_topic_title_is_not_an_identity_conflict():
    from app.geo.entity_graph import _identity_conflicts
    pages = [PageEvidence(url=B, title="Acme Networks | Home", raw_schema=[{"@type": "Organization", "name": "Acme Networks"}]),
             PageEvidence(url=B + "/services/cyber", title="Cybersecurity")]
    conflicts, _ = _identity_conflicts(pages)
    assert not [c for c in conflicts if c.right_value == "Cybersecurity"]


def test_sandbox_questions_drop_legal_and_duplicates():
    from app.orchestration.geo_aeo_intelligence import sandbox_questions_from
    core = [{"question": "What does Acme Networks build for retailers?"}]
    recs = [
        {"generated_question": "What does Acme Networks build for retailers", "facet": "Identity"},
        {"generated_question": "How does Acme secure personal information collected on its site?", "facet": "Trust"},
        {"generated_question": "How much does an Acme data project cost?", "facet": "Pricing, Packaging",
         "evidence_url": B + "/privacy"},
    ]
    qs = sandbox_questions_from(recs, core)
    assert [q["question"] for q in qs] == ["How much does an Acme data project cost?"]
    assert qs[0]["intent"] == "commercial" and qs[0]["hint_url"] == ""


def test_answered_needs_independent_confirmation():
    import asyncio
    import json

    class Router:
        def __init__(self, confirm):
            self.confirm = confirm

        async def generate_structured(self, **kw):
            sch, c = kw["output_schema_desc"], kw["task_contract"]
            if '"checks"' in sch:
                items = json.loads(c.split("ITEMS: ", 1)[1].split("\nPAGE TEXT:", 1)[0])
                if self.confirm is None:
                    return {}
                return {"checks": [{"id": i["id"], "answers_the_question": self.confirm, "complete_for_buyer": True,
                                    "quote_says_it": True, "reason": "Names the topic only."} for i in items]}
            if '"evaluations"' in sch:
                qs = json.loads(c.split("QUESTIONS (with candidate urls): ", 1)[1].split("\nCANDIDATE PAGE DIGESTS:", 1)[0])
                return {"evaluations": [{"question": q["question"], "best_url": B + "/services/data",
                                         "answer_quote": "Acme Networks builds data pipelines and dashboards for retailers.",
                                         "directness": "direct", "completeness": "complete", "evidence": "supported"} for q in qs]}
            if '"questions"' in sch:
                return {"questions": [{"question": "What does Acme build for retailers?", "intent": "informational"}]}
            return {}

    from app.orchestration.geo_aeo_intelligence import build_geo_aeo_intelligence

    def run(confirm):
        return asyncio.run(build_geo_aeo_intelligence(model_router=Router(confirm), pages=_pages(), website_url=B,
                                                      brief={"name": "Acme Networks"}, run_geo=False))["aeo"]
    assert run(True)["answered"] == 1
    rejected = run(False)
    assert rejected["answered"] == 0 and rejected["partial"] == 1
    assert rejected["evaluations"][0]["gap"].startswith("Independent check")
    unavailable = run(None)
    assert unavailable["answered"] == 0 and unavailable["evaluations"][0]["independent_check"] == "unavailable"
