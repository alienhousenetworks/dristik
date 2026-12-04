"""
Dristik AI WordPress Remediation Adapter
Supports in-place WordPress page/post updates (meta title/desc via Yoast/RankMath,
surgical content updates, JSON-LD injection), safe draft creation, and verified remote rollback.
"""
from __future__ import annotations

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


def _slug_from_url(target_url: Optional[str]) -> str:
    if not target_url:
        return ""
    path = urlparse(target_url).path.strip("/")
    if not path:
        return ""
    return path.split("/")[-1]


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

        async def _execute(client: httpx.AsyncClient) -> PatchApplicationResult:
            slug = _slug_from_url(patch.target_url)
            resolved = await self._resolve_existing_resource(client, base_url, headers, slug)

            # In-place update when an existing WordPress page or post matches the audited URL slug.
            if resolved is not None:
                resource_type, existing = resolved
                wp_id = existing["id"]
                raw_content = (
                    (existing.get("content") or {}).get("raw")
                    or (existing.get("content") or {}).get("rendered")
                    or ""
                )
                existing_meta = dict(existing.get("meta") or {})
                update_payload: Dict[str, Any] = {}
                op = patch.operation

                if op == PatchOperation.INSERT_HEAD or any(k in (patch.title or "").lower() for k in ("meta", "title")):
                    meta_patch = {}
                    snippet = (patch.after_snippet or "").strip()
                    if "title" in (patch.title or "").lower():
                        meta_patch["_yoast_wpseo_title"] = snippet
                        meta_patch["rank_math_title"] = snippet
                    else:
                        meta_patch["_yoast_wpseo_metadesc"] = snippet
                        meta_patch["rank_math_description"] = snippet
                    update_payload["meta"] = meta_patch
                elif op == PatchOperation.UPDATE_JSONLD:
                    jsonld_block = patch.after_snippet or ""
                    if "<script" not in jsonld_block.lower():
                        jsonld_block = f'<script type="application/ld+json">{jsonld_block}</script>'
                    update_payload["content"] = f"{raw_content}\n{jsonld_block}".strip()
                else:
                    before = (patch.before_snippet or "").strip()
                    after = patch.after_snippet or ""
                    if before and before in raw_content:
                        update_payload["content"] = raw_content.replace(before, after, 1)
                    else:
                        update_payload["content"] = f"{raw_content}\n{after}".strip()

                endpoint = f"{base_url}/wp-json/wp/v2/{resource_type}/{wp_id}"
                resp = await client.post(endpoint, headers=headers, json=update_payload, timeout=20.0)
                if resp.status_code in (200, 201):
                    data = resp.json()
                    post_url = str(data.get("link") or patch.target_url or endpoint)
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
                            "mode": "in_place_update",
                            "resource_type": resource_type,
                            "wp_id": wp_id,
                            "url": post_url,
                        },
                        message=f"Updated WordPress {resource_type[:-1]} (id={wp_id}) in-place.",
                    )
                return PatchApplicationResult(
                    success=False,
                    patch_id=patch.patch_id,
                    provider=ConnectorType.WORDPRESS,
                    applied_at=applied_at,
                    target_resource=endpoint,
                    execution_mode="LIVE",
                    message=f"WordPress in-place update returned HTTP {resp.status_code}: {resp.text[:200]}",
                )

            # Fallback: create a safe draft post when no existing slug matched.
            endpoint = f"{base_url}/wp-json/wp/v2/posts"
            payload = {
                "title": patch.title or f"Dristik Update {patch.patch_id}",
                "content": patch.after_snippet or "",
                "status": "draft",
            }
            resp = await client.post(endpoint, headers=headers, json=payload, timeout=20.0)
            if resp.status_code in (200, 201):
                data = resp.json()
                post_url = str(data.get("link") or "")
                post_id = data.get("id")
                rollback_engine.capture_pre_patch_snapshot(
                    patch,
                    {
                        "platform": "wordpress",
                        "base_url": base_url,
                        "created_new": True,
                        "resource_type": "posts",
                        "wp_id": post_id,
                        "target": post_url or endpoint,
                    },
                )
                patch.approval_status = PatchApprovalStatus.APPLIED
                patch.applied_via = "wordpress"
                return PatchApplicationResult(
                    success=True,
                    patch_id=patch.patch_id,
                    provider=ConnectorType.WORDPRESS,
                    applied_at=applied_at,
                    target_resource=post_url or endpoint,
                    execution_mode="LIVE",
                    diff_summary={
                        "operation": patch.operation.value,
                        "mode": "draft_post",
                        "wp_post_id": post_id,
                        "wp_status": data.get("status", "draft"),
                        "url": post_url,
                    },
                    message=f"Created WordPress draft post (id={post_id}). Review and publish in WP Admin.",
                )
            return PatchApplicationResult(
                success=False,
                patch_id=patch.patch_id,
                provider=ConnectorType.WORDPRESS,
                applied_at=applied_at,
                target_resource=endpoint,
                execution_mode="LIVE",
                message=f"WordPress REST API returned HTTP {resp.status_code}: {resp.text[:200]}",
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
