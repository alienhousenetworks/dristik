"""AI Shopping: catalogue import, shopping observations linked to SKUs, unobservable surfaces. No network."""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app.shopping import catalog

CSV = """id,title,brand,gtin,price,currency,availability,link,image_link,item_group_id,color
A1,Acme Runner 2 - Blue,Acme,4006381333931,4999,INR,in stock,https://acmeshoes.in/runner-2?c=blue,https://acmeshoes.in/i/1.jpg,R2,Blue
A2,Acme Runner 2 - Red,Acme,,4999,INR,in stock,https://acmeshoes.in/runner-2?c=red,,R2,Red
A3,Acme Trail X9,Acme,,7999,INR,out of stock,https://acmeshoes.in/trail-x9,https://acmeshoes.in/i/3.jpg,,
,No id row,Acme,,10,INR,in stock,,,,
"""

AI_MODE = [{"type": "ai_overview", "markdown": "1. **Acme Runner 2** – great for beginners\n2. **Zed Glide 5** – cushioned",
            "items": [{"type": "ai_overview_shopping", "items": [
                {"type": "ai_overview_shopping_element", "title": "Acme Runner 2 Blue", "url": "https://acmeshoes.in/runner-2?c=blue",
                 "price": {"current": 5499, "currency": "INR", "displayed_price": "₹5,499"}, "seller": "Acme Shoes",
                 "image_url": "https://x/img.jpg"},
                {"type": "ai_overview_shopping_element", "title": "Zed Glide 5 Running Shoe", "url": "https://zedrun.com/glide-5",
                 "price": {"current": 6999, "currency": "INR"}, "seller": "Zed"},
                {"type": "ai_overview_shopping_element", "title": "Mystery Sneaker", "url": "https://shop.example/m", "seller": "Shop"},
            ]}]}]


def test_parsers():
    assert catalog.parse_price("₹59,999") == (59999.0, "INR")
    assert catalog.parse_price("15.00 USD") == (15.0, "USD")
    assert catalog.parse_price("$20", "GB") == (20.0, None)  # a bare dollar is not guessed
    assert catalog.valid_gtin("4006381333931") and not catalog.valid_gtin("4006381333932")
    assert catalog.norm_availability("https://schema.org/InStock") == "in_stock"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    monkeypatch.setenv("SOURCE_AI_CLASSIFICATION", "0")
    from app.research import client

    def fake_call(org, path, payload, **kw):
        if "ai_mode" in path:
            return {"status": "ESTIMATED", "result": AI_MODE, "fetched_at": "t", "cost_usd": 0.01}
        return {"status": "NOT_CONNECTED", "reason": "Connect DataForSEO", "result": []}

    monkeypatch.setattr(client, "call", fake_call)


def test_catalogue_and_observations_linked_to_skus(env):
    from app.main import app

    c = TestClient(app)
    assert c.post("/api/v1/auth/signup", json={"full_name": "Shop Owner", "email": f"sh_{uuid.uuid4().hex[:8]}@example.com",
                                               "password": "OwnerPass1", "organization_name": f"Shop {uuid.uuid4().hex[:6]}"}).status_code == 200
    pid = c.post("/api/v1/projects", json={"primary_domain": "acmeshoes.in"}).json()["project_id"]
    c.put(f"/api/v1/projects/{pid}/competitors", json={"competitors": [{"domain": "zedrun.com", "name": "Zed"}]})
    c.put(f"/api/v1/projects/{pid}/brand", json={"brand_name": "Acme", "aliases": []})
    b = f"/api/v1/projects/{pid}/shopping"
    src = c.post(b + "/catalog/sources", json={"kind": "csv", "name": "Upload"}).json()["source_id"]
    r = c.post(b + f"/catalog/sources/{src}/sync", json={"content": CSV}).json()
    assert r["counts"]["created"] == 3 and r["counts"]["rejected"] == 1 and r["status"] == "PARTIAL"
    r2 = c.post(b + f"/catalog/sources/{src}/sync", json={"content": CSV.replace("7999", "8499")}).json()
    assert r2["counts"]["updated"] == 1
    assert any(ch["field"] == "price" and ch["new_value"] == "8499.0" for ch in c.get(b + "/catalog/changes").json()["changes"])

    assert c.post(b + "/prompts", json={"prompt_text": "best running shoes for beginners", "country": "IN",
                                        "surfaces": ["google_ai_mode_shopping", "chatgpt_shopping", "amazon_rufus"]}).status_code == 201
    assert c.post(b + "/run", json={}).json()["planned"] == 3
    obs = {o["surface"]: o for o in c.get(b + "/observations").json()["observations"]}
    assert obs["amazon_rufus"]["status"] == "UNOBSERVABLE"
    assert obs["chatgpt_shopping"]["status"] == "NOT_CONNECTED"
    mode = c.get(b + f"/observations/{obs['google_ai_mode_shopping']['obs_id']}").json()
    assert mode["field_status"]["purchase_action"] == "UNOBSERVABLE" and mode["field_status"]["price"] == "OBSERVED"
    rows = {x["title"]: x for x in mode["product_rows"]}
    blue = rows["Acme Runner 2 Blue"]
    assert blue["match_status"] == "matched" and blue["checks"]["price"]["status"] == "mismatch"
    assert blue["evidence"]["card"]["price"]["displayed_price"] == "₹5,499"
    assert rows["Zed Glide 5 Running Shoe"]["competitor"] == "Zed"
    assert rows["Mystery Sneaker"]["match_status"] == "unmatched"  # kept, not dropped
    vis = c.get(b + "/sku-visibility").json()
    assert vis["summary"]["never_appeared"] == 2
    h = c.get(b + "/health").json()
    assert h["counts"].get("missing_gtin") == 2 and h["pages"]["not_checked"] == 3
    a = c.post(b + "/amazon/listings", json={"asin": "B0TEST1234", "title": "Acme Runner 2 running shoes", "bullets": ["Light"]}).json()
    assert a["rufus_visibility"]["status"] == "UNOBSERVABLE" and a["dimensions"]["bullets"]["count"] == 1


# ------------------------------------------------------------------------------ importers
import asyncio  # noqa: E402

import httpx  # noqa: E402


def test_shopify_woocommerce_merchant_importers():
    def shopify(req: httpx.Request):
        node = {"id": "gid://shopify/Product/1", "title": "Runner 2", "handle": "runner-2", "vendor": "Acme", "status": "ACTIVE",
                "description": "Light shoe", "productType": "Shoes", "onlineStoreUrl": None, "featuredImage": {"url": "https://cdn/x.jpg"},
                "variants": {"edges": [{"node": {"id": "gid://shopify/ProductVariant/11", "title": "Blue / 9", "sku": "R2-B9", "barcode": "4006381333931",
                                                 "price": "4999.00", "availableForSale": True, "inventoryQuantity": 3,
                                                 "selectedOptions": [{"name": "Color", "value": "Blue"}, {"name": "Size", "value": "9"}], "image": None}},
                                       {"node": {"id": "gid://shopify/ProductVariant/12", "title": "Red / 9", "sku": "R2-R9", "barcode": None,
                                                 "price": "4999.00", "availableForSale": False, "inventoryQuantity": 0,
                                                 "selectedOptions": [{"name": "Color", "value": "Red"}], "image": None}}]}}
        return httpx.Response(200, json={"data": {"shop": {"name": "Acme Shoes", "currencyCode": "INR", "primaryDomain": {"url": "https://acmeshoes.in"}},
                                                  "products": {"edges": [{"node": node}], "pageInfo": {"hasNextPage": False}}}})

    out = asyncio.run(catalog.shopify_products("acme.myshopify.com", "t", http=httpx.AsyncClient(transport=httpx.MockTransport(shopify))))
    a, b = out["items"]
    assert (a["sku"], a["gtin"], a["availability"], a["currency"], a["group_id"]) == ("R2-B9", "4006381333931", "in_stock", "INR", "1")
    assert a["url"] == "https://acmeshoes.in/products/runner-2?variant=11" and a["variant_attrs"] == {"color": "Blue", "size": "9"}
    assert b["availability"] == "out_of_stock" and a["merchant"] == "Acme Shoes"

    def woo(req: httpx.Request):
        p = req.url.path
        if p.endswith("/currencies/current"):
            return httpx.Response(200, json={"code": "INR"})
        if p.endswith("/variations"):
            return httpx.Response(200, json=[{"id": 21, "sku": "T-S", "price": "799", "stock_status": "instock", "global_unique_id": "",
                                              "attributes": [{"name": "Size", "option": "S"}], "image": {"src": "https://s/t.jpg"}}])
        return httpx.Response(200, json=[{"id": 2, "name": "Tee", "type": "variable", "variations": [21], "permalink": "https://s/tee",
                                          "attributes": [{"name": "Brand", "options": ["Acme"]}], "images": [], "rating_count": 4, "average_rating": "4.5"}],
                              headers={"x-wp-totalpages": "1"})

    w = asyncio.run(catalog.woocommerce_products("https://example.com", "k", "s", http=httpx.AsyncClient(transport=httpx.MockTransport(woo))))
    assert w["items"][0]["title"] == "Tee - S" and w["items"][0]["brand"] == "Acme" and w["items"][0]["rating"] == 4.5 and w["items"][0]["group_id"] == "2"

    def gmc(req: httpx.Request):
        if req.url.path.endswith("/accounts"):
            return httpx.Response(200, json={"accounts": [{"name": "accounts/123456", "accountId": "123456"}]})
        assert "/accounts/123456/products" in req.url.path
        return httpx.Response(200, json={"products": [{"offerId": "R2-B9", "productAttributes": {
            "title": "Runner 2 Blue", "gtins": ["4006381333931"], "price": {"amountMicros": "4999000000", "currencyCode": "INR"},
            "availability": "IN_STOCK", "link": "https://acmeshoes.in/r2", "imageLink": "https://cdn/r2.jpg", "itemGroupId": "R2", "color": "Blue"}}]})

    m = asyncio.run(catalog.merchant_center_products("tok", "", http=httpx.AsyncClient(transport=httpx.MockTransport(gmc))))
    assert (m["items"][0]["price"], m["items"][0]["currency"], m["items"][0]["availability"]) == (4999.0, "INR", "in_stock")


def test_feed_and_structured_data():
    xml = """<rss xmlns:g="http://base.google.com/ns/1.0"><channel><item><g:id>A1</g:id><title>Runner</title>
    <g:price>4999.00 INR</g:price><g:availability>in_stock</g:availability><link>https://a.in/r</link><g:gtin>4006381333931</g:gtin>
    <g:shipping><g:price>0 INR</g:price></g:shipping></item></channel></rss>"""
    it = catalog.parse_feed(xml)["items"][0]
    assert (it["external_id"], it["price"], it["currency"], it["gtin"]) == ("A1", 4999.0, "INR", "4006381333931")
    html = """<script type="application/ld+json">{"@context":"https://schema.org","@type":"ProductGroup","name":"Tee","productGroupID":"T",
      "brand":{"@type":"Brand","name":"Acme"},"hasVariant":[{"@type":"Product","sku":"T-S","size":"S","gtin13":"4006381333931",
      "offers":{"@type":"Offer","price":"799","priceCurrency":"INR","availability":"https://schema.org/InStock"}}]}</script>"""

    async def fetch(u):
        return 200, u, html

    out = asyncio.run(catalog.structured_data_products(["https://a.in/tee"], fetch))
    v = out["items"][0]
    assert (v["sku"], v["price"], v["availability"], v["brand"], v["group_id"], v["variant_attrs"]) == ("T-S", 799.0, "in_stock", "Acme", "T", {"size": "S"})


def test_text_mentions_and_matching_rules():
    from app.shopping import extract, matching

    rows = extract.text_mentions("Top picks:\n1. **Acme Trail X9** – ₹7,999, grippy\n2. **Zed Glide 5**: cushioned\n- Pros: light", "IN")
    assert [r["title"] for r in rows] == ["Acme Trail X9", "Zed Glide 5"] and rows[0]["price"] == 7999.0
    project = {"brand": {"brand_name": "Acme"}, "domains": [], "primary_domain": "acmeshoes.in", "competitors": [{"hostname": "zedrun.com", "name": "Zed"}]}
    prods = [{"product_key": "p1", "title": "Acme Trail X9", "brand": "Acme", "gtin": None, "url": None, "sku": None, "mpn": None, "group_id": "g1",
              "variant_attrs": {}, "price": 7999.0, "currency": "INR", "availability": "out_of_stock"},
             {"product_key": "p2", "title": "Acme Trail X7", "brand": "Acme", "gtin": None, "url": None, "sku": None, "mpn": None, "group_id": "g2",
              "variant_attrs": {}, "price": 5999.0, "currency": "INR", "availability": "in_stock"}]
    ix = matching.Index(prods, project, {})
    a = matching.match_row(dict(rows[0]), ix)
    assert a["matched_product_key"] == "p1" and a["checks"]["price"]["status"] == "match"  # X7 is a different model
    z = matching.match_row(dict(rows[1]), ix)
    assert z["match_status"] == "unmatched" and z["competitor"] == "Zed"


def test_match_review_page_checks_and_isolation(env, monkeypatch):
    from app.main import app
    from app.shopping import health, store

    c = TestClient(app)
    c.post("/api/v1/auth/signup", json={"full_name": "Shop Owner", "email": f"sh_{uuid.uuid4().hex[:8]}@example.com",
                                        "password": "OwnerPass1", "organization_name": f"Shop {uuid.uuid4().hex[:6]}"})
    pid = c.post("/api/v1/projects", json={"primary_domain": "acmeshoes.in"}).json()["project_id"]
    b = f"/api/v1/projects/{pid}/shopping"
    src = c.post(b + "/catalog/sources", json={"kind": "csv"}).json()["source_id"]
    c.post(b + f"/catalog/sources/{src}/sync", json={"content": CSV})
    c.post(b + "/prompts", json={"prompt_text": "best running shoes", "country": "IN", "surfaces": ["google_ai_mode_shopping"]})
    c.post(b + "/run", json={})
    mystery = next(r for r in c.get(b + "/matches", params={"status": "unmatched"}).json()["rows"] if r["title"] == "Mystery Sneaker")
    trail = next(p for p in c.get(b + "/catalog/products").json()["products"] if "Trail" in p["title"])
    ok = c.post(b + f"/matches/{mystery['row_id']}", json={"decision": "confirm", "product_key": trail["product_key"]}).json()
    assert ok["match_status"] == "confirmed" and ok["matched_product_key"] == trail["product_key"]
    assert c.post(b + "/matches/rematch").json()["rows"] >= 1
    assert store.get_obs_product(ok["org_id"], pid, ok["row_id"])["match_status"] == "confirmed"  # a person's decision survives re-matching

    pages = {"https://acmeshoes.in/runner-2?c=blue": (200, '<script type="application/ld+json">{"@type":"Product","sku":"A1","offers":{"price":"5999","priceCurrency":"INR","availability":"https://schema.org/OutOfStock"}}</script>'),
             "https://acmeshoes.in/runner-2?c=red": (404, ""), "https://acmeshoes.in/trail-x9": (200, "<html>no schema</html>")}

    async def fetch(u):
        st, body = pages[u]
        return st, u, body

    from app.workspace.store import get_registry

    project = get_registry().get_project(ok["org_id"], pid)
    assert asyncio.run(health.check_pages(ok["org_id"], project, fetch_fn=fetch))["checked"] == 3
    h = c.get(b + "/health").json()
    codes = {p["title"]: {i["code"] for i in p["issues"]} for p in h["products"]}
    assert {"incorrect_pricing", "incorrect_availability"} <= codes["Acme Runner 2 - Blue"]
    assert "broken_url" in codes["Acme Runner 2 - Red"] and "missing_schema" in codes["Acme Trail X9"]

    other = TestClient(app)
    other.post("/api/v1/auth/signup", json={"full_name": "Other", "email": f"ot_{uuid.uuid4().hex[:8]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"Other {uuid.uuid4().hex[:6]}"})
    assert other.get(b + "/catalog/products").status_code == 404
    assert other.get(b + f"/observations/{ok['obs_id']}").status_code == 404
