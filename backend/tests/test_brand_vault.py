"""Brand Knowledge Vault, FactCheck and impersonation. No network: fetchers and DNS are fakes."""
from __future__ import annotations

import asyncio
import base64
import io
import json
import uuid
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.ai_visibility import engines, runner
from app.brand_vault import claims, factcheck, impersonation, ingest, knowledge, store
from tests.test_geo_regional_observation import GeoAdapter


# ------------------------------------------------------------------------------ fixtures
def _pdf(text: str) -> bytes:
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
    return out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (len(objs) + 1, xref)


def _docx(paragraphs) -> bytes:
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    body = "".join(
        f'<w:p>{"<w:pPr><w:pStyle w:val=\"Heading1\"/></w:pPr>" if h else ""}<w:r><w:t>{t}</w:t></w:r></w:p>'
        for h, t in paragraphs)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", f'<?xml version="1.0"?><w:document {w}><w:body>{body}</w:body></w:document>')
        z.writestr("docProps/core.xml", '<?xml version="1.0"?><cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/'
                   'package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Company '
                   'facts</dc:title><dc:creator>Ops</dc:creator></cp:coreProperties>')
    return buf.getvalue()


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    monkeypatch.setenv("SOURCE_AI_CLASSIFICATION", "0")
    monkeypatch.setenv("BRAND_VAULT_EMBEDDINGS", "0")
    monkeypatch.setattr(engines, "RETRY_BACKOFF_S", 0.0)
    answer = {"text": "Acme was founded in 2012. Plans start at ₹49,999 per month. See https://acme-login.com/start"}
    adapter = GeoAdapter("google_ai_overview", lambda p, kw: answer["text"])
    monkeypatch.setattr(engines, "adapter_factory", lambda aid: adapter if aid == "google_ai_overview" else None)

    async def no_enrich(org_id, project, **kw):
        return {}

    monkeypatch.setattr(runner, "enrich_sources", no_enrich)
    return answer


def _setup():
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/signup", json={"full_name": "Vault Owner", "email": f"bv_{uuid.uuid4().hex[:10]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"Vault {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    pid = c.post("/api/v1/projects", json={"primary_domain": "acme.in"}).json()["project_id"]
    c.put(f"/api/v1/projects/{pid}/competitors", json={"competitors": [{"domain": "rival.in", "name": "Rival"}]})
    c.put(f"/api/v1/projects/{pid}/brand", json={"brand_name": "Acme", "industry": "marketing"})
    me = c.get("/api/v1/auth/me").json()["user"]
    return c, pid, me.get("org_id") or me["organization"]["org_id"], me.get("user_id") or me.get("id")


def _approved(org, pid, actor, **data):
    base = {"subject": "s", "statement": "x", "value": "", "disallowed_values": [], "entity": "", "is_exhaustive": False,
            "key_fact": False, "valid_from": None, "valid_until": None, "review_interval_days": 180}
    c = claims.create(org, pid, {**base, **data}, actor, evidence=[{"kind": "url", "url": "https://acme.in/about"}])
    return claims.approve(org, pid, c["claim_id"], actor)


# ------------------------------------------------------------------------------ profile & approval
def test_profile_draft_approval_and_sync(env):
    c, pid, org, _ = _setup()
    base = f"/api/v1/projects/{pid}/brand-vault"
    v = c.get(base + "/profile").json()
    assert v["approved"] is None and v["defaults"]["brand_name"] == "Acme" and v["defaults"]["official_domains"] == ["acme.in"]
    k = c.get(base + "/knowledge").json()
    assert k["profile_status"] == "NOT_APPROVED" and k["profile"] is None
    data = {**v["defaults"], "legal_name": "Acme Digital Pvt Ltd", "brand_positioning": "Performance marketing for D2C brands.",
            "approved_terminology": ["growth partner"], "forbidden_terminology": ["cheap"], "products": ["Acme Insights"],
            "ideal_customer_profiles": [{"name": "D2C founders", "company_size": "10-200"}]}
    assert c.put(base + "/profile", json={"data": {**data, "forbidden_terminology": ["growth partner"]}}).status_code == 400
    draft = c.put(base + "/profile", json={"data": data}).json()
    assert draft["status"] == "draft"
    assert c.get(base + "/knowledge").json()["profile"] is None  # a draft is never served
    ok = c.post(base + "/profile/approve", json={"version": draft["version"]}).json()
    assert ok["status"] == "approved" and ok["data"]["competitors"][0]["domain"] == "rival.in"
    k = c.get(base + "/knowledge", params={"consumer": "content_studio"}).json()
    assert k["profile_version"] == draft["version"] and k["profile"]["legal_name"] == "Acme Digital Pvt Ltd"
    proj = c.get(f"/api/v1/projects/{pid}").json()
    assert (proj.get("project") or proj)["brand"]["focus_areas"] == ["Acme Insights"]
    d2 = c.put(base + "/profile", json={"data": {**data, "brand_positioning": "Changed"}}).json()
    assert d2["version"] == draft["version"] + 1
    assert c.get(base + "/knowledge").json()["profile"]["brand_positioning"].startswith("Performance")
    assert c.get(base + "/knowledge", params={"consumer": "nope"}).status_code == 400
    log = c.get(base + "/access-log").json()["access"]
    assert {a["consumer"] for a in log} >= {"analyst", "content_studio"}


# ------------------------------------------------------------------------------ ingestion
def test_document_ingestion_formats_and_claims_stay_proposed(env):
    c, pid, org, _ = _setup()
    base = f"/api/v1/projects/{pid}/brand-vault"
    md = "# About Acme\nAcme was founded in 2015 by Priya Sharma.\n\n# Certifications\nAcme is ISO 27001 certified.\n"

    def up(kind, filename, data, **kw):
        return c.post(base + "/documents", json={"kind": kind, "filename": filename,
                                                 "content_base64": base64.b64encode(data).decode(), **kw})

    r = up("markdown", "about.md", md.encode())
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["sections"] == 2 and doc["chunks"] == 2 and doc["claims_proposed"] == 2 and len(doc["sha256"]) == 64
    assert up("markdown", "again.md", md.encode()).json()["duplicate"] is True
    detail = c.get(base + f"/documents/{doc['doc_id']}").json()
    full = "About Acme"  # chunk offsets point into the extracted text
    assert detail["chunks"][0]["section"] == full and detail["chunks"][0]["text"].startswith("Acme was founded")
    assert all(cl["status"] == "proposed" and cl["source_type"] == "document" for cl in detail["claims"])
    assert detail["claims"][0]["evidence"][0]["kind"] == "document_chunk"

    assert up("pdf", "facts.pdf", _pdf("Acme serves 500+ clients in 12 countries.")).json()["metadata"]["pages"] == 1
    d = up("docx", "facts.docx", _docx([(True, "Pricing"), (False, "The Starter plan costs Rs 39,999 per month.")])).json()
    assert d["metadata"]["title"] == "Company facts" and d["sections"] == 1 and d["claims_proposed"] == 1
    h = up("html", "page.html", b"<html><head><title>Acme</title></head><body><nav>menu</nav><h1>Team</h1>"
                                b"<p>Acme has 40 employees.</p></body></html>").json()
    assert h["metadata"]["title"] == "Acme" and h["chunks"] == 1
    cat = up("catalog", "products.csv", b"name,price,description\nAcme Insights,$99,Analytics dashboard\n").json()
    assert cat["sections"] == 1 and cat["metadata"]["columns"] == ["description", "name", "price"]
    api = up("api_docs", "openapi.json", json.dumps({"openapi": "3.0.0", "info": {"title": "Acme API", "version": "2"},
                                                      "paths": {"/reports": {"get": {"summary": "List reports"}}}}).encode()).json()
    assert api["metadata"]["format"] == "openapi" and api["sections"] == 2
    assert up("txt", "e.txt", b"   ").status_code == 400
    assert up("notion", "n", b"x").status_code == 400
    assert up("pdf", "bad.pdf", b"not a pdf").status_code == 400
    assert c.get(base + "/knowledge").json()["claims"] == []  # nothing approved by ingestion

    pages = {"https://acme.in/sitemap.xml": "<urlset><url><loc>https://acme.in/a</loc></url><url><loc>https://other.com/x</loc></url></urlset>",
             "https://acme.in/a": "<html><body><h1>A</h1><p>Acme offers SEO services in Kolkata.</p></body></html>"}

    async def fetch(url):
        return 200, url, pages[url]

    out = asyncio.run(ingest.ingest_url(org, pid, "https://acme.in/sitemap.xml", kind="sitemap", actor="u", fetch_fn=fetch))
    assert out["pages_listed"] == 1 and out["pages_ingested"] == 1  # other hosts are ignored


# ------------------------------------------------------------------------------ claims registry
def test_claim_approval_rules_versions_and_history(env):
    c, pid, org, uid = _setup()
    base = f"/api/v1/projects/{pid}/brand-vault"
    body = {"category": "pricing", "subject": "Starter plan price", "statement": "The Starter plan costs ₹49,999 per month.",
            "value": "₹49,999 per month"}
    cl = c.post(base + "/claims", json=body).json()
    assert cl["status"] == "proposed"
    r = c.post(base + f"/claims/{cl['claim_id']}/approve", json={})
    assert r.status_code == 400 and "evidence" in r.json()["detail"]
    with pytest.raises(PermissionError):
        claims.approve(org, pid, cl["claim_id"], "ai")
    assert c.post(base + f"/claims/{cl['claim_id']}/evidence", json={"kind": "note", "quote": "short"}).status_code == 400
    c.post(base + f"/claims/{cl['claim_id']}/evidence", json={"kind": "url", "url": "https://acme.in/pricing"})
    v1 = c.post(base + f"/claims/{cl['claim_id']}/approve", json={}).json()
    assert v1["status"] == "approved" and v1["validity"] == "current" and v1["review_due_at"]

    rev = c.patch(base + f"/claims/{v1['claim_id']}", json={"statement": "The Starter plan costs ₹39,999 per month.",
                                                           "value": "₹39,999 per month"}).json()
    assert rev["version"] == 2 and rev["status"] == "proposed" and rev["evidence"]
    assert store.get_claim(org, pid, v1["claim_id"])["status"] == "approved"  # still in force
    assert c.patch(base + f"/claims/{v1['claim_id']}", json={"value": "x"}).status_code == 400  # one pending revision
    c.post(base + f"/claims/{rev['claim_id']}/approve", json={"note": "Price change in April"})
    old = store.get_claim(org, pid, v1["claim_id"])
    assert old["status"] == "superseded" and old["superseded_by"] == rev["claim_id"] and old["valid_until"]
    hist = c.get(base + f"/claims/{rev['claim_id']}/history").json()
    assert [v["version"] for v in hist["versions"]] == [2, 1]
    assert [e["action"] for e in hist["events"]] == ["proposed", "evidence_added", "approved", "revision_proposed",
                                                     "evidence_added", "superseded", "approved"]
    k = c.get(base + "/knowledge").json()
    assert [x["value"] for x in k["claims"]] == ["₹39,999 per month"]

    from app.workspace import brand_facts

    brand_facts.upsert_fact(org, pid, category="leadership", subject="CEO", claim="Priya Sharma is CEO",
                            expected_value="Priya Sharma", user_id=uid)
    review = c.get(base + "/review").json()
    legacy = [x for x in review["proposed_claims"] if x["source_type"] == "legacy_fact"]
    assert legacy and legacy[0]["category"] == "founder" and legacy[0]["status"] == "proposed"


# ------------------------------------------------------------------------------ factcheck statuses
def test_factcheck_statuses(env):
    c, pid, org, uid = _setup()
    from app.workspace.store import get_registry

    project = get_registry().get_project(org, pid)
    _approved(org, pid, uid, category="company", subject="Founding year", statement="Acme was founded in 2015.", value="2015")
    _approved(org, pid, uid, category="founder", subject="Founders", statement="Acme was founded by Priya Sharma.",
              value="Priya Sharma")
    p1 = _approved(org, pid, uid, category="pricing", subject="Starter plan price", statement="The Starter plan costs ₹49,999 per month.",
                   value="₹49,999")
    p2 = claims.edit(org, pid, p1["claim_id"], {"statement": "The Starter plan costs ₹39,999 per month.", "value": "₹39,999",
                                                "key_fact": True}, uid)
    claims.approve(org, pid, p2["claim_id"], uid)
    _approved(org, pid, uid, category="certification", subject="Certifications (complete list)",
              statement="Acme holds ISO 27001.", value="ISO 27001", is_exhaustive=True)
    ctx = factcheck.context(org, project)

    def status(text, prompt="best agency"):
        res = factcheck.check_observation({"raw_content": text, "prompt_text": prompt, "brand_mentioned": True,
                                           "citations": [], "text_links": []}, ctx)
        return [(r["status"], r["issue_type"]) for r in res]

    assert status("Acme was founded in 2015.") == [("VERIFIED", None)]
    assert status("Acme was founded in 2012.") == [("CONTRADICTED", "incorrect_company_info")]
    assert status("Acme's Starter plan costs ₹49,999 per month.") == [("OUTDATED", "incorrect_pricing")]
    assert status("Acme's Starter plan costs ₹59,999 per month.") == [("CONTRADICTED", "incorrect_pricing")]
    assert status("Acme is SOC 2 certified.") == [("CONTRADICTED", "incorrect_certification")]
    assert status("Acme is ISO 27001 certified.") == [("VERIFIED", None)]
    assert status("Acme has 500 employees.") == [("UNVERIFIABLE", None)]  # no evidence is not "false"
    assert ("PARTIALLY_SUPPORTED", None) in status("Acme was founded by Priya Sharma and John Doe.")
    assert ("OMITTED", "missing_information") in status("Acme is a good agency.", prompt="How much does the Starter plan cost?")
    assert status("Acme is a good agency.", prompt="best agency") == []  # opinions are not factual claims
    assert status("Acme is a marketing agency. Plans start at ₹59,999 per month.", prompt="Acme pricing") == [
        ("CONTRADICTED", "incorrect_pricing")]  # the next sentence is read as about the brand
    assert status("Acme is a marketing agency. Rival plans start at ₹59,999 per month.", prompt="Acme pricing") == []
    assert status("Acme is a marketing agency. Plans start at ₹59,999 per month.", prompt="best agency") == []
    res = factcheck.check_text(org, project, "Acme was founded in 2012.")
    assert res[0]["status"] == "CONTRADICTED" and "2015" in res[0]["explanation"]


# ------------------------------------------------------------------------------ impersonation
def _ctx(**profile):
    return {"names": ["Acme"], "official": ["acme.in"], "competitors": {"rival.in"},
            "profile": {"official_description": "Acme is a performance marketing agency for direct to consumer brands "
                                                "across India with offices in Kolkata and Mumbai.", "products": ["Acme Insights", "Acme Ads"],
                        **profile}}


def _cand(target, score=0.97, kind="domain"):
    return {"kind": kind, "target": target, "similarity": {"score": score, "reason": "test"}}


def test_impersonation_distinguishes_impostors_from_similar_names():
    ctx = _ctx()
    impostor = ("<html><head><title>Acme Official Login</title></head><body><p>Welcome to the official site of Acme. "
                "Acme is a performance marketing agency for direct to consumer brands across India with offices in Kolkata "
                "and Mumbai.</p><form><input type='password'></form></body></html>")
    v = impersonation.verdict(_cand("acme-login.com"), impersonation.analyze_page(impostor, "https://acme-login.com/", ctx), 200, ctx)
    assert (v["verdict"], v["risk"]) == ("impersonation_risk", "high")
    assert any("password" in s for s in v["signals"]) and any("copies" in s for s in v["signals"])
    plumber = ('<html><head><title>Acme Plumbing Ltd</title><script type="application/ld+json">{"@type": "Organization", '
               '"name": "Acme Plumbing Ltd"}</script></head><body><p>Acme Plumbing fixes pipes in Leeds since 1990.</p></body></html>')
    v = impersonation.verdict(_cand("acmeplumbing.co.uk", 0.82), impersonation.analyze_page(plumber, "https://acmeplumbing.co.uk/", ctx), 200, ctx)
    assert (v["verdict"], v["risk"]) == ("similar_name_business", "none")
    assert impersonation.verdict(_cand("rival.in"), None, 200, ctx)["verdict"] == "competitor"
    v = impersonation.verdict(_cand("acme.com"), impersonation.analyze_page("<p>hi</p>", "https://acme.in/", ctx), 200, ctx)
    assert v["verdict"] == "redirects_to_official"
    parked = "<html><title>acme.net</title><body>This domain is for sale. Buy this domain.</body></html>"
    assert impersonation.verdict(_cand("acme.net"), impersonation.analyze_page(parked, "https://acme.net/", ctx), 200, ctx)["verdict"] == "parked"
    review = "<html><title>Acme review</title><body><p>We reviewed Acme and Rival. Acme is fine.</p></body></html>"
    v = impersonation.verdict(_cand("agencyreviews.com", 0.8), impersonation.analyze_page(review, "https://agencyreviews.com/", ctx), 200, ctx)
    assert (v["verdict"], v["risk"]) == ("uses_brand_name", "low")


def test_impersonation_pipeline_and_factcheck_link(env):
    c, pid, org, uid = _setup()
    base = f"/api/v1/projects/{pid}/ai-visibility"
    assert c.post(base + "/prompts", json={"prompt_text": "Acme pricing", "engines": ["google_ai_overviews"],
                                           "locations": [{"country": "IN"}]}).status_code == 201
    assert c.post(base + "/run", json={}).json()["status"] == "QUEUED"
    from app.workspace.store import get_registry

    project = get_registry().get_project(org, pid)

    async def resolve(host):
        return host in ("acme.com", "acrne.in", "rival.in")

    found = asyncio.run(impersonation.discover(org, project, resolve_fn=resolve))
    assert found["ai_domains"] == 1 and found["variants_resolving"] == 2
    pages = {"https://acme-login.com/": "<title>Acme Login</title><p>Official site of Acme.</p><input type='password'>",
             "https://acme.com/": "<title>Acme Corp</title><p>Acme Corp makes anvils.</p>"
                                  '<script>{"@type": "Organization", "name": "Acme Corp"}</script>',
             "https://acrne.in/": "<title>For sale</title><p>This domain is for sale.</p>"}

    async def fetch(url):
        if url not in pages:
            raise ConnectionError
        return 200, url, pages[url]

    checked = {x["target"]: x for x in asyncio.run(impersonation.check(org, project, fetch_fn=fetch))}
    assert checked["acme-login.com"]["risk"] == "high" and checked["acme.com"]["verdict"] == "similar_name_business"
    assert checked["acrne.in"]["verdict"] == "parked"
    vb = f"/api/v1/projects/{pid}/brand-vault"
    imp = c.get(vb + "/impersonation").json()
    assert imp["candidates"][0]["target"] == "acme-login.com"
    assert imp["ai_answer_findings"][0]["status"] == "IMPERSONATION_RISK"  # re-checked after the risk appeared
    cid = imp["candidates"][0]["candidate_id"]
    assert c.put(vb + f"/impersonation/{cid}/review", json={"status": "bogus"}).status_code == 400
    assert c.put(vb + f"/impersonation/{cid}/review", json={"status": "confirmed"}).json()["review_status"] == "confirmed"


# ------------------------------------------------------------------------------ end to end
def test_factcheck_after_execution_alerts_and_recheck(env):
    c, pid, org, uid = _setup()
    base = f"/api/v1/projects/{pid}/ai-visibility"
    vb = f"/api/v1/projects/{pid}/brand-vault"
    assert c.post(base + "/prompts", json={"prompt_text": "Acme pricing", "engines": ["google_ai_overviews"],
                                           "locations": [{"country": "IN"}]}).status_code == 201
    assert c.post(base + "/run", json={}).json()["status"] == "QUEUED"
    oid = c.get(base + "/observations").json()["observations"][0]["observation_id"]
    first = c.get(vb + "/factcheck/results", params={"observation_id": oid}).json()["results"]
    assert {r["status"] for r in first} == {"UNVERIFIABLE", "IMPERSONATION_RISK"}  # nothing approved yet

    _approved(org, pid, uid, category="company", subject="Founding year", statement="Acme was founded in 2015.", value="2015")
    _approved(org, pid, uid, category="pricing", subject="Plans price", statement="Plans start at ₹39,999 per month.",
              value="₹39,999")
    dash = c.get(vb + "/factcheck").json()  # approved knowledge changed: answers are re-checked
    assert dash["statuses"]["CONTRADICTED"] == 2 and dash["accuracy"]["value"] == 0.0
    assert {i["issue_type"] for i in dash["issues"]} >= {"incorrect_company_info", "incorrect_pricing"}
    alerts = c.get(vb + "/alerts/contradictions").json()
    assert alerts["open"] == 2 and all(a["claim"] and a["results"] for a in alerts["alerts"])
    key = alerts["alerts"][0]["key"]
    assert c.put(vb + "/alerts/status", json={"key": key, "status": "resolved"}).status_code == 200
    assert c.get(vb + "/alerts/contradictions").json()["open"] == 1
    assert c.get(vb + "/alerts/outdated").json()["alerts"] == []
    ov = c.get(vb + "/overview").json()
    assert ov["claims"]["by_status"]["approved"] == 2 and ov["factcheck"]["statuses"]["CONTRADICTED"] == 2
    chk = c.post(vb + "/check-text", json={"text": "Acme was founded in 2012."}).json()
    assert chk["blocking"][0]["status"] == "CONTRADICTED"


def test_content_studio_cannot_silently_override_facts(env):
    c, pid, org, uid = _setup()
    _approved(org, pid, uid, category="company", subject="Founding year", statement="Acme was founded in 2015.", value="2015")
    from app.content_studio.pipeline import content_studio

    item = content_studio.create_item(analysis_id="ana_x", org_id=org, title="About Acme", target_query="acme history",
                                      brief={"project_id": pid}, created_by=uid)
    content_studio.build_draft_and_schema(item["item_id"], custom_markdown="# About\nAcme was founded in 2012.")
    url = f"/api/v1/content-studio/items/{item['item_id']}/approve"
    r = c.post(url)
    assert r.status_code == 409 and r.json()["detail"]["conflicts"][0]["status"] == "CONTRADICTED"
    assert c.post(url, json={"acknowledge_fact_conflicts": True, "note": "x"}).status_code == 400
    ok = c.post(url, json={"acknowledge_fact_conflicts": True, "note": "Historical article about the 2012 pilot."})
    assert ok.status_code == 200 and ok.json()["item"]["status"] == "APPROVED"
    assert content_studio.get_item(item["item_id"])["brief"]["fact_overrides"][0]["by"] == uid


def test_tenant_boundaries(env):
    c, pid, org, uid = _setup()
    _approved(org, pid, uid, category="company", subject="Founding year", statement="Acme was founded in 2015.", value="2015")
    c2, pid2, org2, _ = _setup()
    from app.workspace.store import ProjectNotFound

    with pytest.raises(ProjectNotFound):
        knowledge.knowledge(org2, pid, consumer="mcp", actor="x")
    assert c2.get(f"/api/v1/projects/{pid}/brand-vault/claims").status_code == 404
    assert store.query_claims(org2, pid) == []
    assert len(knowledge.knowledge(org, pid, consumer="mcp", actor="x")["claims"]) == 1
