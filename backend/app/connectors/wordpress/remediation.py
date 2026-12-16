"""
Dristik AI WordPress Remediation Adapter
Supports in-place WordPress page/post updates (meta title/desc via Yoast/RankMath,
surgical content updates, JSON-LD injection), safe draft creation, and verified remote rollback.
"""
from __future__ import annotations

import html as html_lib
import re
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlparse

import httpx

from app.connectors.base.models import PatchApplicationResult, RollbackResult
from app.connectors.base.permissions import ConnectorSecurityGuard
from app.connectors.wordpress.client import WordPressClient
from app.core.security.ssrf import is_safe_url
from app.domain.enums import ConnectorType, PatchApprovalStatus, PatchOperation
from app.domain.models import RemediationPatch
from app.remediation.rollback import rollback_engine
from app.remediation.seo_fields import seo_field_for, seo_value, _strip  # noqa: F401  (re-exported)


def _slug_from_url(target_url: Optional[str]) -> str:
    if not target_url:
        return ""
    path = urlparse(target_url).path.strip("/")
    if not path:
        return ""
    return path.split("/")[-1]


_SEO_META_KEYS = {
    "title": ("_yoast_wpseo_title", "rank_math_title"),
    "description": ("_yoast_wpseo_metadesc", "rank_math_description"),
}

class WordPressRemediation:
    execution_mode = "LIVE"

    def __init__(self, client: WordPressClient):
        self.client = client

    async def preview(self, patch: RemediationPatch) -> Dict[str, Any]:
        slug = _slug_from_url(patch.target_url)
        return {
            "platform": "WordPress",
            "operation": patch.operation.value,
            "target": patch.target_url or self.client.base_url,
            "resolved_slug": slug or None,
            "action_type": "wp_in_place_update" if slug else "wp_draft_post",
            "payload_preview": patch.after_snippet,
            "reversible": True,
        }

    async def _resolve_existing_resource(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        headers: Dict[str, str],
        slug: str,
    ) -> Optional[Tuple[str, Dict[str, Any]]]:
        if not slug:
            return None
        for resource_type in ("pages", "posts"):
            url = f"{base_url}/wp-json/wp/v2/{resource_type}"
            resp = await client.get(url, headers=headers, params={"slug": slug, "context": "edit"}, timeout=15.0)
            if resp.status_code == 200:
                items = resp.json()
                if isinstance(items, list) and items:
                    return resource_type, items[0]
        return None

    async def _resolve_front_page(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        headers: Dict[str, str],
    ) -> Optional[Tuple[str, Dict[str, Any]]]:
        """The static page WordPress serves as the homepage, if the site uses one."""
        resp = await client.get(f"{base_url}/wp-json/wp/v2/settings", headers=headers, timeout=15.0)
        if resp.status_code != 200:
            return None
        settings = resp.json() or {}
        page_id = settings.get("page_on_front")
        if settings.get("show_on_front") != "page" or not page_id:
            return None
        page = await client.get(f"{base_url}/wp-json/wp/v2/pages/{int(page_id)}", headers=headers,
                                params={"context": "edit"}, timeout=15.0)
        if page.status_code != 200:
            return None
        return "pages", page.json()

    async def _create_draft(self, client, base_url, headers, patch, applied_at) -> PatchApplicationResult:
        """New content the fix explicitly asks for. A draft is not live, so it is not a deployment."""
        endpoint = f"{base_url}/wp-json/wp/v2/posts"
        payload = {"title": patch.title or f"Dristik Update {patch.patch_id}", "content": patch.after_snippet or "",
                   "status": "draft"}
        resp = await client.post(endpoint, headers=headers, json=payload, timeout=20.0)
        if resp.status_code not in (200, 201):
            return PatchApplicationResult(
                success=False, patch_id=patch.patch_id, provider=ConnectorType.WORDPRESS, applied_at=applied_at,
                target_resource=endpoint, execution_mode="LIVE",
                message=f"WordPress REST API returned HTTP {resp.status_code}: {resp.text[:200]}",
            )
        data = resp.json()
        post_id = data.get("id")
        rollback_engine.capture_pre_patch_snapshot(
            patch,
            {"platform": "wordpress", "base_url": base_url, "created_new": True, "resource_type": "posts",
             "wp_id": post_id, "target": data.get("link") or endpoint},
        )
        return PatchApplicationResult(
            success=False,
            patch_id=patch.patch_id,
            provider=ConnectorType.WORDPRESS,
            applied_at=applied_at,
            target_resource=str(data.get("link") or endpoint),
            execution_mode="DRAFT",
            diff_summary={"mode": "draft_post", "wp_post_id": post_id, "wp_status": data.get("status", "draft")},
            message=f"Created WordPress draft (id={post_id}). It is not live until it is reviewed and published in WP Admin.",
        )

    async def apply(
        self,
        patch: RemediationPatch,
        *,
        dry_run: bool = False,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> PatchApplicationResult:
        ConnectorSecurityGuard.validate_patch_permissions(patch, "wordpress")

        applied_at = datetime.now(timezone.utc).isoformat()
        base_url = (self.client.base_url or "").rstrip("/")
        headers = self.client._get_auth_headers()
        has_auth = ("Authorization" in headers) or ("X-Dristik-Plugin-Key" in headers)

        if dry_run or not base_url or not has_auth:
            return PatchApplicationResult(
                success=False,
                patch_id=patch.patch_id,
                provider=ConnectorType.WORDPRESS,
                applied_at=applied_at,
                target_resource=base_url,
                execution_mode="PREVIEW_ONLY",
                diff_summary={"operation": patch.operation.value, "title": patch.title},
                message="WordPress was not updated (dry_run enabled or missing WordPress URL/credentials).",
            )

        op = patch.operation
        safe, reason = is_safe_url(f"{base_url}/wp-json/wp/v2/posts")
        if not safe:
            return PatchApplicationResult(
                success=False,
                patch_id=patch.patch_id,
                provider=ConnectorType.WORDPRESS,
                applied_at=applied_at,
                target_resource=base_url,
                execution_mode="LIVE",
                message=f"WordPress publish blocked by SSRF guard: {reason}",
            )

        def _fail(message: str, target: str = base_url) -> PatchApplicationResult:
            return PatchApplicationResult(
                success=False,
                patch_id=patch.patch_id,
                provider=ConnectorType.WORDPRESS,
                applied_at=applied_at,
                target_resource=target,
                execution_mode="LIVE",
                message=message,
            )

        async def _execute(client: httpx.AsyncClient) -> PatchApplicationResult:
            slug = _slug_from_url(patch.target_url)
            if slug:
                resolved = await self._resolve_existing_resource(client, base_url, headers, slug)
            else:
                resolved = await self._resolve_front_page(client, base_url, headers)

            if resolved is None:
                if (patch.metadata_payload or {}).get("create_new_content"):
                    return await self._create_draft(client, base_url, headers, patch, applied_at)
                where = patch.target_url or "/"
                hint = (
                    "The homepage is the latest-posts index, which is rendered by the theme, not a page."
                    if not slug else f"No WordPress page or post has the slug '{slug}'."
                )
                return _fail(f"Could not find the WordPress content for {where}. {hint} Nothing was changed.")

            resource_type, existing = resolved
            wp_id = existing["id"]
            raw_content = (
                (existing.get("content") or {}).get("raw")
                or (existing.get("content") or {}).get("rendered")
                or ""
            )
            existing_meta = dict(existing.get("meta") or {})
            update_payload: Dict[str, Any] = {}
            field = seo_field_for(patch)
            expected_meta: Dict[str, str] = {}
            expected_content: Optional[str] = None
            mode = "in_place_update"

            if field is not None:
                value = seo_value(patch.after_snippet or "", field)
                if not value:
                    return _fail("The fix has no value for the SEO field. Nothing was changed.")
                keys = _SEO_META_KEYS[field]
                expected_meta = {k: value for k in keys}
                update_payload["meta"] = dict(expected_meta)
                mode = f"seo_{field}"
            elif op == PatchOperation.UPDATE_JSONLD:
                jsonld_block = (patch.after_snippet or "").strip()
                if "<script" not in jsonld_block.lower():
                    jsonld_block = f'<script type="application/ld+json">{jsonld_block}</script>'
                before = (patch.before_snippet or "").strip()
                if jsonld_block in raw_content:
                    return PatchApplicationResult(
                        success=True, patch_id=patch.patch_id, provider=ConnectorType.WORDPRESS,
                        applied_at=applied_at, target_resource=str(existing.get("link") or patch.target_url),
                        execution_mode="LIVE", diff_summary={"mode": "no_change", "wp_id": wp_id},
                        message="This structured data is already on the page; nothing to change.",
                    )
                if before and before in raw_content:
                    expected_content = raw_content.replace(before, jsonld_block, 1)
                else:
                    expected_content = f"{raw_content}\n{jsonld_block}".strip()
                update_payload["content"] = expected_content
            else:
                before = (patch.before_snippet or "").strip()
                after = patch.after_snippet or ""
                if before and before in raw_content:
                    expected_content = raw_content.replace(before, after, 1)
                elif op == PatchOperation.INSERT_BODY and not before:
                    expected_content = f"{raw_content}\n{after}".strip()
                else:
                    # Appending a replacement to the bottom of a page duplicates or breaks content.
                    return _fail(
                        "The text this fix replaces was not found in the WordPress content "
                        "(it may come from the theme or a page builder, or was already edited). Nothing was changed.",
                        str(existing.get("link") or patch.target_url),
                    )
                update_payload["content"] = expected_content

            endpoint = f"{base_url}/wp-json/wp/v2/{resource_type}/{wp_id}"
            resp = await client.post(endpoint, headers=headers, json=update_payload, timeout=20.0)
            if resp.status_code not in (200, 201):
                return _fail(f"WordPress update returned HTTP {resp.status_code}: {resp.text[:200]}", endpoint)

            # WordPress answers 200 even when it ignores unregistered meta keys or strips <script> tags.
            # Read the resource back and only report success when the change is actually stored.
            try:
                stored = resp.json() or {}
            except ValueError:
                stored = {}
            needs_meta = bool(expected_meta) and "meta" not in stored
            needs_content = expected_content is not None and not ((stored.get("content") or {}).get("raw"))
            if needs_meta or needs_content:
                check = await client.get(endpoint, headers=headers, params={"context": "edit"}, timeout=15.0)
                if check.status_code != 200:
                    return _fail(
                        f"WordPress saved the request but the change could not be read back (HTTP {check.status_code}); "
                        "it is not reported as deployed.",
                        endpoint,
                    )
                stored = check.json() or {}
            stored_meta = dict(stored.get("meta") or {})
            stored_content = ((stored.get("content") or {}).get("raw")) if stored else None
            if expected_meta and not any(stored_meta.get(k) == v for k, v in expected_meta.items()):
                await client.post(endpoint, headers=headers, json={"meta": existing_meta}, timeout=20.0)
                return _fail(
                    "WordPress accepted the request but did not store the SEO field: Yoast/Rank Math fields are not "
                    "writable over the REST API on this site. Install the Dristik WordPress plugin (or register the "
                    "meta keys for REST) to let Dristik update titles and descriptions. Nothing was changed.",
                    endpoint,
                )
            if expected_content is not None and stored_content is not None and _strip(stored_content) != _strip(expected_content):
                await client.post(endpoint, headers=headers, json={"content": raw_content}, timeout=20.0)
                stripped = "<script" in expected_content.lower() and "<script" not in (stored_content or "").lower()
                return _fail(
                    "WordPress filtered the change before saving it"
                    + (" (the connected user cannot save <script> tags; give it the unfiltered_html capability or use the "
                       "Dristik plugin for structured data)" if stripped else "")
                    + ". The original content was restored.",
                    endpoint,
                )

            post_url = str(stored.get("link") or existing.get("link") or patch.target_url or endpoint)
            rollback_engine.capture_pre_patch_snapshot(
                patch,
                {
                    "platform": "wordpress",
                    "base_url": base_url,
                    "created_new": False,
                    "resource_type": resource_type,
                    "wp_id": wp_id,
                    "previous_content": raw_content,
                    "previous_meta": existing_meta,
                    "target": post_url,
                },
            )
            patch.approval_status = PatchApprovalStatus.APPLIED
            patch.applied_via = "wordpress"
            return PatchApplicationResult(
                success=True,
                patch_id=patch.patch_id,
                provider=ConnectorType.WORDPRESS,
                applied_at=applied_at,
                target_resource=post_url,
                execution_mode="LIVE",
                diff_summary={
                    "operation": op.value,
                    "mode": mode,
                    "resource_type": resource_type,
                    "wp_id": wp_id,
                    "url": post_url,
                    "stored_and_read_back": True,
                },
                message=f"Updated WordPress {resource_type[:-1]} (id={wp_id}); change confirmed stored.",
            )

        try:
            if http_client is not None:
                return await _execute(http_client)
            async with httpx.AsyncClient(timeout=20.0) as client:
                return await _execute(client)
        except Exception as exc:
            return PatchApplicationResult(
                success=False,
                patch_id=patch.patch_id,
                provider=ConnectorType.WORDPRESS,
                applied_at=applied_at,
                target_resource=base_url,
                execution_mode="LIVE",
                message=f"WordPress publish failed: {exc}",
            )

    async def rollback(
        self,
        patch: RemediationPatch,
        *,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> RollbackResult:
        """Restore prior WordPress page/post state or trash a newly created draft post."""
        snapshot = rollback_engine.get_latest_snapshot(patch.patch_id)
        state = (snapshot or {}).get("original_state") or {}
        base_url = (state.get("base_url") or self.client.base_url or "").rstrip("/")
        resource_type = state.get("resource_type") or "posts"
        wp_id = state.get("wp_id")
        headers = self.client._get_auth_headers()

        if not base_url or not wp_id or not headers:
            res = rollback_engine.rollback(
                patch,
                remote_confirmed=False,
                message="Cannot rollback WordPress patch: missing snapshot resource ID or credentials.",
            )
            return RollbackResult(
                success=False,
                patch_id=patch.patch_id,
                rolled_back_at=res["rolled_back_at"],
                message=res["message"],
            )

        endpoint = f"{base_url}/wp-json/wp/v2/{resource_type}/{wp_id}"
        safe, reason = is_safe_url(endpoint)
        if not safe:
            res = rollback_engine.rollback(
                patch,
                remote_confirmed=False,
                message=f"WordPress rollback blocked by SSRF guard: {reason}",
            )
            return RollbackResult(
                success=False,
                patch_id=patch.patch_id,
                rolled_back_at=res["rolled_back_at"],
                message=res["message"],
            )

        async def _execute(client: httpx.AsyncClient) -> RollbackResult:
            if state.get("created_new"):
                resp = await client.delete(endpoint, headers=headers, timeout=20.0)
            else:
                restore_body: Dict[str, Any] = {}
                if "previous_content" in state:
                    restore_body["content"] = state["previous_content"]
                if "previous_meta" in state:
                    restore_body["meta"] = state["previous_meta"]
                resp = await client.post(endpoint, headers=headers, json=restore_body, timeout=20.0)

            if resp.status_code in (200, 201, 204):
                res = rollback_engine.rollback(
                    patch,
                    remote_confirmed=True,
                    message=f"Reverted WordPress {resource_type[:-1]} (id={wp_id}) from durable snapshot.",
                )
                return RollbackResult(
                    success=True,
                    patch_id=patch.patch_id,
                    rolled_back_at=res["rolled_back_at"],
                    message=res["message"],
                )
            res = rollback_engine.rollback(
                patch,
                remote_confirmed=False,
                message=f"WordPress rollback failed with HTTP {resp.status_code}: {resp.text[:200]}",
            )
            return RollbackResult(
                success=False,
                patch_id=patch.patch_id,
                rolled_back_at=res["rolled_back_at"],
                message=res["message"],
            )

        try:
            if http_client is not None:
                return await _execute(http_client)
            async with httpx.AsyncClient(timeout=20.0) as client:
                return await _execute(client)
        except Exception as exc:
            res = rollback_engine.rollback(
                patch,
                remote_confirmed=False,
                message=f"WordPress rollback request failed: {exc}",
            )
            return RollbackResult(
                success=False,
                patch_id=patch.patch_id,
                rolled_back_at=res["rolled_back_at"],
                message=res["message"],
            )
