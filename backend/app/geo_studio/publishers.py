"""Publishing content bodies to CMSs, using the organisation's existing integrations and their stored credentials.

Every publisher returns what actually happened, never more:
  ``live``           the CMS says the page is public;
  ``draft_created``  the CMS saved it unpublished (e.g. WordPress status "draft");
  ``pending_merge``  a pull request was opened (GitHub); it is live only after merge and deploy;
  ``failed``         nothing changed.
Before an update, the current content is captured, so rollback can restore it. Created pages roll back by
deletion (WordPress moves them to the trash). Base URLs are SSRF-checked and redirects are not followed.

Supported: WordPress (posts or pages), Shopify (pages; product descriptions), Webflow (CMS collection items),
GitHub (Markdown file through a pull request). Other integrations are submitted through their connector's
generic patch interface and reported as ``submitted`` only when the connector says it ran live.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, Optional
from urllib.parse import urlsplit

import httpx

TRANSPORT: Optional[httpx.AsyncBaseTransport] = None  # tests replace this
SUPPORTED = {"wordpress": "WordPress", "shopify": "Shopify", "webflow": "Webflow", "github": "GitHub"}
CMS_PROVIDERS = set(SUPPORTED) | {"generic", "custom_cms", "contentful", "sanity", "hubspot", "drupal", "ghost"}


class PublishError(Exception):
    pass


def render_html(markdown: str, schema_jsonld: str = "") -> str:
    """Markdown to HTML. Raw HTML in the Markdown is escaped (markdown-it default), so drafts cannot inject markup."""
    from markdown_it import MarkdownIt

    html = MarkdownIt("commonmark").enable("table").render(markdown or "")
    if schema_jsonld and schema_jsonld.strip():
        try:
            json.loads(schema_jsonld)
            safe = schema_jsonld.replace("</", "<\\/")
            html += f'\n<script type="application/ld+json">{safe}</script>\n'
        except ValueError:
            pass
    return html


def slug_of(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s[:80] or "article"


def _path_slug(url: Optional[str]) -> str:
    parts = [p for p in urlsplit(url or "").path.split("/") if p]
    return parts[-1] if parts else ""


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=25.0, follow_redirects=False, transport=TRANSPORT)


def _safe(url: str) -> None:
    from app.core.security.ssrf import is_safe_url

    ok, why = is_safe_url(url)
    if not ok:
        raise PublishError(f"The CMS address is not allowed: {why}.")


def _token(creds: Any) -> str:
    tok = creds.access_token or creds.api_key or creds.app_password or ""
    if tok and str(tok).lstrip().startswith("{"):
        try:
            tok = (json.loads(tok) or {}).get("access_token") or ""
        except ValueError:
            tok = ""
    return str(tok).strip()


def _fail(msg: str, **kw: Any) -> Dict[str, Any]:
    return {"status": "failed", "message": msg, "rollback_supported": False, **kw}


# ------------------------------------------------------------------------------ WordPress
async def _wordpress(integ: Any, creds: Any, req: Dict[str, Any]) -> Dict[str, Any]:
    from app.connectors.wordpress.client import WordPressClient

    base = (creds.api_url or integ.target_url or "").rstrip("/")
    headers = WordPressClient(creds)._get_auth_headers()  # noqa: SLF001 - the connector's own auth
    if not base or not ({"Authorization", "X-Dristik-Plugin-Key"} & set(headers)):
        return _fail("WordPress URL or credentials are missing on this integration.")
    _safe(f"{base}/wp-json/wp/v2/posts")
    kind = (integ.settings or {}).get("content_type") or ("pages" if req["format"] in ("landing_page", "service_page") else "posts")
    status = (integ.settings or {}).get("publish_status") or "publish"
    async with _client() as c:
        if req["mode"] == "update":
            slug = _path_slug(req["target_url"])
            found = None
            for k in ("pages", "posts"):
                r = await c.get(f"{base}/wp-json/wp/v2/{k}", params={"slug": slug, "context": "edit"}, headers=headers)
                if r.status_code == 200 and r.json():
                    found = (k, r.json()[0])
                    break
            if not found:
                return _fail(f"No WordPress page or post has the slug “{slug}”.")
            k, item = found
            prev = {"kind": k, "id": item["id"], "content": (item.get("content") or {}).get("raw"), "title": (item.get("title") or {}).get("raw")}
            r = await c.post(f"{base}/wp-json/wp/v2/{k}/{item['id']}", headers=headers, json={"content": req["html"], "title": req["title"]})
            if r.status_code not in (200, 201):
                return _fail(f"WordPress returned HTTP {r.status_code}: {r.text[:200]}")
            d = r.json()
            return {"status": "live" if d.get("status") == "publish" else "draft_created", "url": d.get("link") or req["target_url"],
                    "resource": f"{k}/{item['id']}", "previous": prev, "rollback_supported": prev["content"] is not None,
                    "message": f"Updated WordPress {k[:-1]} {item['id']} (status {d.get('status')})."}
        r = await c.post(f"{base}/wp-json/wp/v2/{kind}", headers=headers,
                         json={"title": req["title"], "content": req["html"], "status": status, "slug": req["slug"]})
        if r.status_code not in (200, 201):
            return _fail(f"WordPress returned HTTP {r.status_code}: {r.text[:200]}")
        d = r.json()
        return {"status": "live" if d.get("status") == "publish" else "draft_created", "url": d.get("link"), "resource": f"{kind}/{d.get('id')}",
                "previous": {"kind": kind, "id": d.get("id"), "created": True}, "rollback_supported": True,
                "message": f"Created WordPress {kind[:-1]} {d.get('id')} (status {d.get('status')})."}


async def _wordpress_rollback(integ: Any, creds: Any, prev: Dict[str, Any]) -> str:
    from app.connectors.wordpress.client import WordPressClient

    base = (creds.api_url or integ.target_url or "").rstrip("/")
    _safe(f"{base}/wp-json/wp/v2/posts")
    headers = WordPressClient(creds)._get_auth_headers()  # noqa: SLF001
    async with _client() as c:
        if prev.get("created"):
            r = await c.delete(f"{base}/wp-json/wp/v2/{prev['kind']}/{prev['id']}", headers=headers)
        else:
            r = await c.post(f"{base}/wp-json/wp/v2/{prev['kind']}/{prev['id']}", headers=headers,
                             json={"content": prev["content"], "title": prev.get("title")})
    if r.status_code not in (200, 201):
        raise PublishError(f"WordPress returned HTTP {r.status_code}.")
    return "Moved the created page to the WordPress trash." if prev.get("created") else "Restored the previous WordPress content."


# ------------------------------------------------------------------------------ Shopify
async def _shopify(integ: Any, creds: Any, req: Dict[str, Any]) -> Dict[str, Any]:
    from app.connectors.shopify.connector import SHOPIFY_API_VERSION, _normalize_shop_base

    shop = _normalize_shop_base(creds.api_url or "")
    tok = _token(creds)
    if not shop or not tok:
        return _fail("Shopify store URL or access token is missing on this integration.")
    api = f"{shop}/admin/api/{SHOPIFY_API_VERSION}"
    _safe(f"{api}/pages.json")
    h = {"X-Shopify-Access-Token": tok, "Content-Type": "application/json"}
    site = (integ.target_url or shop).rstrip("/")
    async with _client() as c:
        if req["format"] == "product_description":
            handle = _path_slug(req["target_url"])
            if req["mode"] != "update" or not handle:
                return _fail("Product descriptions update an existing product: set the target URL to the product page (/products/<handle>).")
            r = await c.get(f"{api}/products.json", params={"handle": handle, "fields": "id,handle,body_html"}, headers=h)
            items = r.json().get("products") if r.status_code == 200 else None
            if not items:
                return _fail(f"No Shopify product has the handle “{handle}”.")
            p = items[0]
            r = await c.put(f"{api}/products/{p['id']}.json", headers=h, json={"product": {"id": p["id"], "body_html": req["html"]}})
            if r.status_code != 200:
                return _fail(f"Shopify returned HTTP {r.status_code}: {r.text[:200]}")
            return {"status": "live", "url": req["target_url"], "resource": f"products/{p['id']}", "rollback_supported": True,
                    "previous": {"kind": "products", "id": p["id"], "body_html": p.get("body_html")}, "message": f"Updated product {handle}."}
        if req["mode"] == "update":
            handle = _path_slug(req["target_url"])
            r = await c.get(f"{api}/pages.json", params={"handle": handle}, headers=h)
            items = r.json().get("pages") if r.status_code == 200 else None
            if not items:
                return _fail(f"No Shopify page has the handle “{handle}”.")
            pg = items[0]
            r = await c.put(f"{api}/pages/{pg['id']}.json", headers=h, json={"page": {"id": pg["id"], "body_html": req["html"], "title": req["title"]}})
            if r.status_code != 200:
                return _fail(f"Shopify returned HTTP {r.status_code}: {r.text[:200]}")
            return {"status": "live" if pg.get("published_at") else "draft_created", "url": req["target_url"], "resource": f"pages/{pg['id']}",
                    "rollback_supported": True, "previous": {"kind": "pages", "id": pg["id"], "body_html": pg.get("body_html"), "title": pg.get("title")},
                    "message": f"Updated page {handle}."}
        r = await c.post(f"{api}/pages.json", headers=h, json={"page": {"title": req["title"], "body_html": req["html"], "handle": req["slug"], "published": True}})
        if r.status_code not in (200, 201):
            return _fail(f"Shopify returned HTTP {r.status_code}: {r.text[:200]}")
        pg = r.json().get("page") or {}
        return {"status": "live" if pg.get("published_at") else "draft_created", "url": f"{site}/pages/{pg.get('handle') or req['slug']}",
                "resource": f"pages/{pg.get('id')}", "rollback_supported": True, "previous": {"kind": "pages", "id": pg.get("id"), "created": True},
                "message": f"Created Shopify page {pg.get('id')}."}


async def _shopify_rollback(integ: Any, creds: Any, prev: Dict[str, Any]) -> str:
    from app.connectors.shopify.connector import SHOPIFY_API_VERSION, _normalize_shop_base

    api = f"{_normalize_shop_base(creds.api_url or '')}/admin/api/{SHOPIFY_API_VERSION}"
    _safe(f"{api}/pages.json")
    h = {"X-Shopify-Access-Token": _token(creds), "Content-Type": "application/json"}
    async with _client() as c:
        if prev.get("created"):
            r = await c.delete(f"{api}/{prev['kind']}/{prev['id']}.json", headers=h)
        else:
            key = "product" if prev["kind"] == "products" else "page"
            body = {"id": prev["id"], "body_html": prev.get("body_html") or ""}
            if prev.get("title"):
                body["title"] = prev["title"]
            r = await c.put(f"{api}/{prev['kind']}/{prev['id']}.json", headers=h, json={key: body})
    if r.status_code not in (200, 201):
        raise PublishError(f"Shopify returned HTTP {r.status_code}.")
    return "Deleted the created Shopify page." if prev.get("created") else "Restored the previous Shopify content."


# ------------------------------------------------------------------------------ Webflow (CMS items)
async def _webflow(integ: Any, creds: Any, req: Dict[str, Any]) -> Dict[str, Any]:
    st = integ.settings or {}
    cid, field = st.get("collection_id"), st.get("body_field") or "post-body"
    tok = _token(creds)
    if not cid or not tok:
        return _fail("Webflow publishing needs an access token and the CMS collection_id in the integration settings "
                     "(optionally body_field and collection_path).")
    api = "https://api.webflow.com/v2"
    h = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json", "accept": "application/json"}
    site = (integ.target_url or "").rstrip("/")
    path = "/" + (st.get("collection_path") or "blog").strip("/")
    async with _client() as c:
        if req["mode"] == "update":
            slug = _path_slug(req["target_url"])
            r = await c.get(f"{api}/collections/{cid}/items", params={"limit": 100}, headers=h)
            items = r.json().get("items") if r.status_code == 200 else []
            it = next((i for i in items or [] if (i.get("fieldData") or {}).get("slug") == slug), None)
            if not it:
                return _fail(f"No item in the Webflow collection has the slug “{slug}”.")
            prev = {"id": it["id"], "fieldData": {field: (it.get("fieldData") or {}).get(field), "name": (it.get("fieldData") or {}).get("name")}}
            r = await c.patch(f"{api}/collections/{cid}/items/{it['id']}/live", headers=h, json={"fieldData": {field: req["html"], "name": req["title"]}})
            if r.status_code not in (200, 202):
                return _fail(f"Webflow returned HTTP {r.status_code}: {r.text[:200]}")
            return {"status": "live", "url": req["target_url"], "resource": f"items/{it['id']}", "previous": prev, "rollback_supported": True,
                    "message": f"Updated and published Webflow item {it['id']}."}
        r = await c.post(f"{api}/collections/{cid}/items/live", headers=h,
                         json={"isDraft": False, "fieldData": {"name": req["title"], "slug": req["slug"], field: req["html"]}})
        if r.status_code not in (200, 201, 202):
            return _fail(f"Webflow returned HTTP {r.status_code}: {r.text[:200]}")
        d = r.json()
        return {"status": "live", "url": f"{site}{path}/{(d.get('fieldData') or {}).get('slug') or req['slug']}" if site else None,
                "resource": f"items/{d.get('id')}", "previous": {"id": d.get("id"), "created": True}, "rollback_supported": True,
                "message": f"Created and published Webflow item {d.get('id')}."}


async def _webflow_rollback(integ: Any, creds: Any, prev: Dict[str, Any]) -> str:
    cid = (integ.settings or {}).get("collection_id")
    api = "https://api.webflow.com/v2"
    h = {"Authorization": f"Bearer {_token(creds)}", "Content-Type": "application/json"}
    async with _client() as c:
        if prev.get("created"):
            r = await c.delete(f"{api}/collections/{cid}/items/{prev['id']}/live", headers=h)
        else:
            r = await c.patch(f"{api}/collections/{cid}/items/{prev['id']}/live", headers=h, json={"fieldData": prev["fieldData"]})
    if r.status_code not in (200, 202, 204):
        raise PublishError(f"Webflow returned HTTP {r.status_code}.")
    return "Unpublished and removed the created Webflow item." if prev.get("created") else "Restored the previous Webflow content."


# ------------------------------------------------------------------------------ GitHub and generic connectors
def _patch(req: Dict[str, Any], op: str, target_file: Optional[str]) -> Any:
    from app.domain.enums import Category, PatchApprovalStatus, PatchOperation, PatchRiskLevel
    from app.domain.models import RemediationPatch

    return RemediationPatch(
        patch_id=f"pat_{req['publish_id']}", finding_id=req["content_id"], category=Category.CONTENT, title=req["title"],
        explanation=f"GEO Content Studio publication ({req['mode']}) of version {req['version']}.", operation=PatchOperation(op),
        risk_level=PatchRiskLevel.HUMAN_APPROVAL, approval_status=PatchApprovalStatus.APPROVED, target_url=req.get("target_url"),
        target_file=target_file, after_snippet=req["markdown"] if op == "UPDATE_FILE" else req["html"],
        metadata_payload={"content_id": req["content_id"], "version": req["version"], "studio": "geo_content_studio"})


async def _connector(connector: Any, integ: Any, req: Dict[str, Any]) -> Dict[str, Any]:
    provider = str(getattr(integ.provider, "value", integ.provider))
    if provider == "github":
        folder = ((integ.settings or {}).get("content_dir") or "content").strip("/")
        target = f"{folder}/{_path_slug(req['target_url']) or req['slug']}.md"
        patch = _patch(req, "UPDATE_FILE", target)
    else:
        patch = _patch(req, "INSERT_BODY", None)
    res = await connector.apply_patch(patch)
    if not res.success or res.execution_mode != "LIVE":
        return _fail(res.message or "The connector did not run live.", provider_result=res.model_dump())
    if provider == "github":
        return {"status": "pending_merge", "url": res.pr_url, "resource": res.target_resource, "rollback_supported": bool(res.rollback_supported),
                "previous": {"patch": patch.model_dump(mode="json")}, "message": f"Opened a pull request: {res.pr_url}. Live after merge and deploy."}
    return {"status": "submitted", "url": res.target_resource if str(res.target_resource).startswith("http") else req.get("target_url"),
            "resource": res.target_resource, "rollback_supported": bool(res.rollback_supported), "previous": {"patch": patch.model_dump(mode="json")},
            "message": res.message}


async def publish(integ: Any, connector: Any, req: Dict[str, Any]) -> Dict[str, Any]:
    provider = str(getattr(integ.provider, "value", integ.provider))
    creds = getattr(connector, "credentials", None)
    try:
        if provider == "wordpress":
            return await _wordpress(integ, creds, req)
        if provider == "shopify":
            return await _shopify(integ, creds, req)
        if provider == "webflow":
            return await _webflow(integ, creds, req)
        if provider in CMS_PROVIDERS:
            return await _connector(connector, integ, req)
    except PublishError as exc:
        return _fail(str(exc))
    except httpx.HTTPError as exc:
        return _fail(f"The CMS could not be reached: {exc.__class__.__name__}.")
    return _fail(f"{provider} is not a content publishing integration.")


async def rollback(integ: Any, connector: Any, prev: Dict[str, Any]) -> str:
    provider = str(getattr(integ.provider, "value", integ.provider))
    creds = getattr(connector, "credentials", None)
    if provider == "wordpress":
        return await _wordpress_rollback(integ, creds, prev)
    if provider == "shopify":
        return await _shopify_rollback(integ, creds, prev)
    if provider == "webflow":
        return await _webflow_rollback(integ, creds, prev)
    if prev.get("patch"):
        from app.domain.models import RemediationPatch

        res = await connector.rollback_patch(RemediationPatch(**prev["patch"]))
        if not res.success:
            raise PublishError(res.message)
        return res.message
    raise PublishError("Rollback is not supported for this integration.")


def preview(integ: Any, req: Dict[str, Any]) -> Dict[str, Any]:
    """What publishing will do, without calling the CMS."""
    provider = str(getattr(integ.provider, "value", integ.provider))
    st = integ.settings or {}
    action = {
        "wordpress": f"{'Update the page/post with slug ' + _path_slug(req.get('target_url')) if req['mode'] == 'update' else 'Create a new ' + (st.get('content_type') or 'post')} "
                     f"with status “{st.get('publish_status') or 'publish'}”.",
        "shopify": "Update the product description." if req["format"] == "product_description" else
                   ("Update the page " + _path_slug(req.get("target_url")) if req["mode"] == "update" else "Create a published page."),
        "webflow": ("Update and publish the CMS item " + _path_slug(req.get("target_url")) if req["mode"] == "update" else "Create and publish a CMS item")
                   + (f" in collection {st.get('collection_id')}." if st.get("collection_id") else " (collection_id is not configured)."),
        "github": f"Open a pull request writing {(st.get('content_dir') or 'content').strip('/')}/{_path_slug(req.get('target_url')) or req['slug']}.md.",
    }.get(provider, "Submit through the connector's generic patch interface.")
    return {"provider": provider, "integration": integ.name, "action": action, "slug": req["slug"], "title": req["title"], "html": req["html"],
            "markdown": req["markdown"], "words": len(re.sub(r"<[^>]+>", " ", req["html"]).split())}
