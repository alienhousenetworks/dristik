"""
Dristik AI Webflow Connector
Supports live Webflow Data API v2 for Page SEO metadata, site-wide inline JSON-LD custom code,
durable pre-patch snapshots, and verified remote rollback.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, Optional
from urllib.parse import urlparse

import httpx

from app.connectors.base.interface import BaseConnector
from app.connectors.base.models import (
    ConnectorCredentials,
    ConnectorHealth,
    PatchApplicationResult,
    RollbackResult,
)
from app.connectors.base.permissions import ConnectorSecurityGuard
from app.domain.enums import ConnectorHealthStatus, ConnectorType, PatchApprovalStatus, PatchOperation
from app.domain.models import RemediationPatch
from app.remediation.rollback import rollback_engine

WEBFLOW_API_BASE = "https://api.webflow.com/v2"


def _health_from_probe(provider, result, source=None):
    """Map a live probe result to ConnectorHealth. Only a passing probe is CONNECTED."""
    from app.connectors import probes as _p

    status = {
        _p.OK: ConnectorHealthStatus.CONNECTED,
        _p.AUTH_FAILED: ConnectorHealthStatus.UNAUTHORIZED,
        _p.RATE_LIMITED: ConnectorHealthStatus.DEGRADED,
        _p.UNAVAILABLE: ConnectorHealthStatus.UNAVAILABLE,
    }.get(result.code, ConnectorHealthStatus.ERROR)
    kwargs = dict(
        provider=provider,
        status=status,
        authenticated=bool(result.ok),
        message=result.message,
        last_checked_at=datetime.now(timezone.utc).isoformat(),
    )
    if source is not None:
        kwargs["credential_source"] = source
    return ConnectorHealth(**kwargs)


def _slug_from_url(target_url: Optional[str]) -> str:
    if not target_url:
        return ""
    path = urlparse(target_url).path.strip("/")
    return path.split("/")[-1] if path else ""


class WebflowConnector(BaseConnector):
    execution_mode = "LIVE"

    def __init__(self, credentials: ConnectorCredentials):
        super().__init__(credentials)
        self.site_id = (credentials.api_url or "").strip()

    def _extract_token(self) -> str:
        token = self.credentials.access_token or self.credentials.api_key or self.credentials.app_password or ""
        if token and str(token).lstrip().startswith("{"):
            try:
                token = (json.loads(token) or {}).get("access_token") or ""
            except ValueError:
                token = ""
        return str(token).strip()

    def _headers(self, token: str) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "accept": "application/json",
        }

    async def test_connection(self) -> ConnectorHealth:
        token = self._extract_token()
        if not token:
            return ConnectorHealth(
                provider=ConnectorType.WEBFLOW,
                status=ConnectorHealthStatus.UNAUTHORIZED,
                authenticated=False,
                message="Webflow API token is required to authenticate.",
            )
        from app.connectors.probes import run_probe

        return _health_from_probe(ConnectorType.WEBFLOW, await run_probe("webflow", {"access_token": token}))

    async def discover_site_structure(self) -> Dict[str, Any]:
        return {
            "platform": "Webflow",
            "site_id": self.site_id,
            "capabilities": ["page_seo_meta", "custom_code_head_jsonld"],
            "collections_found": None,
        }

    async def preview_patch(self, patch: RemediationPatch) -> Dict[str, Any]:
        slug = _slug_from_url(patch.target_url)
        return {
            "platform": "Webflow",
            "site_id": self.site_id,
            "target": "Site Custom Code <head>" if patch.operation == PatchOperation.UPDATE_JSONLD else f"Page '{slug or 'home'}' SEO",
            "operation": patch.operation.value,
            "snippet": patch.after_snippet,
            "reversible": True,
        }

    async def apply_patch(
        self,
        patch: RemediationPatch,
        *,
        dry_run: bool = False,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> PatchApplicationResult:
        ConnectorSecurityGuard.validate_patch_permissions(patch, "webflow")

        applied_at = datetime.now(timezone.utc).isoformat()
        token = self._extract_token()
        site_id = self.site_id

        if dry_run or not token or not site_id:
            return PatchApplicationResult(
                success=False,
                patch_id=patch.patch_id,
                provider=ConnectorType.WEBFLOW,
                applied_at=applied_at,
                target_resource=site_id or "",
                execution_mode="PREVIEW_ONLY",
                message="Webflow was not updated (dry_run enabled or missing Webflow site_id/token).",
            )

        headers = self._headers(token)

        async def _execute(client: httpx.AsyncClient) -> PatchApplicationResult:
            # 1. JSON-LD / Custom Head Code registration & attach
            if patch.operation == PatchOperation.UPDATE_JSONLD:
                prev_cc_r = await client.get(f"{WEBFLOW_API_BASE}/sites/{site_id}/custom_code", headers=headers, timeout=20.0)
                prev_scripts = prev_cc_r.json().get("scripts", []) if prev_cc_r.status_code == 200 else []

                source_code = patch.after_snippet or ""
                if "<script" not in source_code.lower():
                    source_code = f'<script type="application/ld+json">{source_code}</script>'
                reg_r = await client.post(
                    f"{WEBFLOW_API_BASE}/sites/{site_id}/registered_scripts/inline",
                    headers=headers,
                    json={
                        "displayName": f"DristikSchema{patch.patch_id[:8]}",
                        "version": "1.0.0",
                        "sourceCode": source_code,
                        "canCopy": True,
                    },
                    timeout=20.0,
                )
                if reg_r.status_code not in (200, 201):
                    return PatchApplicationResult(
                        success=False, patch_id=patch.patch_id, provider=ConnectorType.WEBFLOW,
                        applied_at=applied_at, target_resource=site_id, execution_mode="LIVE",
                        message=f"Webflow inline script registration failed: HTTP {reg_r.status_code}",
                    )
                script_id = reg_r.json().get("id")
                next_scripts = list(prev_scripts) + [
                    {"id": script_id, "location": "header", "version": "1.0.0"}
                ]
                put_r = await client.put(
                    f"{WEBFLOW_API_BASE}/sites/{site_id}/custom_code",
                    headers=headers,
                    json={"scripts": next_scripts},
                    timeout=20.0,
                )
                if put_r.status_code in (200, 201):
                    rollback_engine.capture_pre_patch_snapshot(
                        patch,
                        {
                            "platform": "webflow",
                            "site_id": site_id,
                            "mode": "custom_code",
                            "script_id": script_id,
                            "previous_scripts": prev_scripts,
                        },
                    )
                    patch.approval_status = PatchApprovalStatus.APPLIED
                    patch.applied_via = "webflow"
                    return PatchApplicationResult(
                        success=True,
                        patch_id=patch.patch_id,
                        provider=ConnectorType.WEBFLOW,
                        applied_at=applied_at,
                        target_resource=f"webflow:{site_id}/custom_code",
                        execution_mode="LIVE",
                        diff_summary={"mode": "custom_code", "script_id": script_id},
                        message=f"Attached Webflow inline JSON-LD script '{script_id}' to site header.",
                    )
                return PatchApplicationResult(
                    success=False, patch_id=patch.patch_id, provider=ConnectorType.WEBFLOW,
                    applied_at=applied_at, target_resource=site_id, execution_mode="LIVE",
                    message=f"Webflow custom_code attach returned HTTP {put_r.status_code}",
                )

            # 2. Page SEO metadata update (title / description)
            pages_r = await client.get(f"{WEBFLOW_API_BASE}/sites/{site_id}/pages", headers=headers, timeout=20.0)
            if pages_r.status_code != 200:
                return PatchApplicationResult(
                    success=False, patch_id=patch.patch_id, provider=ConnectorType.WEBFLOW,
                    applied_at=applied_at, target_resource=site_id, execution_mode="LIVE",
                    message=f"Webflow pages lookup failed: HTTP {pages_r.status_code}",
                )
            pages = pages_r.json().get("pages") or []
            slug = _slug_from_url(patch.target_url)
            target_page = next(
                (p for p in pages if (p.get("slug") or "") == slug),
                pages[0] if pages else None,
            )
            if not target_page:
                return PatchApplicationResult(
                    success=False, patch_id=patch.patch_id, provider=ConnectorType.WEBFLOW,
                    applied_at=applied_at, target_resource=site_id, execution_mode="LIVE",
                    message=f"No Webflow page found matching slug '{slug}'.",
                )

            page_id = target_page["id"]
            prev_seo = dict(target_page.get("seo") or {})
            next_seo = dict(prev_seo)
            if "title" in (patch.title or "").lower():
                next_seo["title"] = (patch.after_snippet or "").strip()
            else:
                next_seo["description"] = (patch.after_snippet or "").strip()

            put_r = await client.put(
                f"{WEBFLOW_API_BASE}/pages/{page_id}",
                headers=headers,
                json={"seo": next_seo},
                timeout=20.0,
            )
            if put_r.status_code in (200, 201):
                rollback_engine.capture_pre_patch_snapshot(
                    patch,
                    {
                        "platform": "webflow",
                        "site_id": site_id,
                        "mode": "page_seo",
                        "page_id": page_id,
                        "previous_seo": prev_seo,
                    },
                )
                patch.approval_status = PatchApprovalStatus.APPLIED
                patch.applied_via = "webflow"
                return PatchApplicationResult(
                    success=True,
                    patch_id=patch.patch_id,
                    provider=ConnectorType.WEBFLOW,
                    applied_at=applied_at,
                    target_resource=f"webflow:{site_id}/pages/{page_id}",
                    execution_mode="LIVE",
                    diff_summary={"mode": "page_seo", "page_id": page_id, "seo": next_seo},
                    message=f"Updated Webflow page SEO metadata (page_id={page_id}).",
                )
            return PatchApplicationResult(
                success=False, patch_id=patch.patch_id, provider=ConnectorType.WEBFLOW,
                applied_at=applied_at, target_resource=site_id, execution_mode="LIVE",
                message=f"Webflow page SEO update returned HTTP {put_r.status_code}: {put_r.text[:200]}",
            )

        try:
            if http_client is not None:
                return await _execute(http_client)
            async with httpx.AsyncClient(timeout=20.0) as client:
                return await _execute(client)
        except Exception as exc:
            return PatchApplicationResult(
                success=False, patch_id=patch.patch_id, provider=ConnectorType.WEBFLOW,
                applied_at=applied_at, target_resource=site_id, execution_mode="LIVE",
                message=f"Webflow API update failed: {exc}",
            )

    async def rollback_patch(
        self,
        patch: RemediationPatch,
        *,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> RollbackResult:
        snapshot = rollback_engine.get_latest_snapshot(patch.patch_id)
        state = (snapshot or {}).get("original_state") or {}
        token = self._extract_token()
        site_id = state.get("site_id") or self.site_id
        mode = state.get("mode")

        if not token or not site_id or not mode:
            res = rollback_engine.rollback(
                patch,
                remote_confirmed=False,
                message="Cannot rollback Webflow patch: missing API token or durable snapshot.",
            )
            return RollbackResult(
                success=False, patch_id=patch.patch_id, rolled_back_at=res["rolled_back_at"], message=res["message"]
            )

        headers = self._headers(token)

        async def _execute(client: httpx.AsyncClient) -> RollbackResult:
            if mode == "custom_code":
                resp = await client.put(
                    f"{WEBFLOW_API_BASE}/sites/{site_id}/custom_code",
                    headers=headers,
                    json={"scripts": state.get("previous_scripts") or []},
                    timeout=20.0,
                )
            else:
                resp = await client.put(
                    f"{WEBFLOW_API_BASE}/pages/{state['page_id']}",
                    headers=headers,
                    json={"seo": state.get("previous_seo") or {}},
                    timeout=20.0,
                )

            if resp.status_code in (200, 201, 204):
                res = rollback_engine.rollback(
                    patch,
                    remote_confirmed=True,
                    message=f"Reverted Webflow {mode} change from durable snapshot.",
                )
                return RollbackResult(
                    success=True, patch_id=patch.patch_id, rolled_back_at=res["rolled_back_at"], message=res["message"]
                )
            res = rollback_engine.rollback(
                patch,
                remote_confirmed=False,
                message=f"Webflow rollback failed: HTTP {resp.status_code}",
            )
            return RollbackResult(
                success=False, patch_id=patch.patch_id, rolled_back_at=res["rolled_back_at"], message=res["message"]
            )

        try:
            if http_client is not None:
                return await _execute(http_client)
            async with httpx.AsyncClient(timeout=20.0) as client:
                return await _execute(client)
        except Exception as exc:
            res = rollback_engine.rollback(patch, remote_confirmed=False, message=f"Webflow rollback failed: {exc}")
            return RollbackResult(
                success=False, patch_id=patch.patch_id, rolled_back_at=res["rolled_back_at"], message=res["message"]
            )

    async def verify_patch(self, patch: RemediationPatch) -> Dict[str, Any]:
        return {
            "verified": patch.approval_status == PatchApprovalStatus.APPLIED,
            "patch_id": patch.patch_id,
            "citation_score_delta": None,
            "notes": "Publish Webflow staging/production site and run T+1d recrawl to certify.",
        }
