"""
Dristik AI Cloudflare Edge SEO Connector
Zero-dev "Instant Fix" execution layer using Cloudflare Workers KV + HTMLRewriter.
Publishes per-URL edge rules (title, meta description, canonical, JSON-LD, 301 redirect)
with durable snapshots and instant 1-click KV rollback.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any, Dict, Optional
from urllib.parse import quote, urlparse

import httpx

from app.connectors.base.interface import BaseConnector
from app.connectors.base.models import (
    ConnectorCredentials,
    ConnectorHealth,
    PatchApplicationResult,
    RollbackResult,
)
from app.domain.enums import ConnectorHealthStatus, ConnectorType, PatchApprovalStatus, PatchOperation
from app.domain.models import RemediationPatch
from app.remediation.rollback import rollback_engine
from app.remediation.seo_fields import seo_field_for, seo_value

CF_API_BASE = "https://api.cloudflare.com/client/v4"


def _rule_key_from_url(target_url: Optional[str]) -> str:
    """One rule per page; "/pricing" and "/pricing/" are the same page (the worker normalises the same way)."""
    if not target_url:
        return "dristik:edge:/"
    path = urlparse(target_url).path or "/"
    path = path.rstrip("/") or "/"
    return f"dristik:edge:{path}"


_HREF = re.compile(r"href=[\"']([^\"']+)[\"']", re.I)
_SCRIPT_BODY = re.compile(r"<script[^>]*>(.*?)</script>", re.I | re.S)
_RULE_FIELDS = ("title", "meta_description", "canonical", "jsonld", "redirect_301")


class EdgeRuleError(ValueError):
    pass


def render_edge_worker_js() -> str:
    """Cloudflare Worker using HTMLRewriter backed by DRISTIK_EDGE_KV.

    Replaces the title, meta description and canonical when the page has them and inserts them before
    </head> when it does not (a "missing meta description" fix must add one). JSON-LD is escaped so it
    cannot close its own <script> tag.
    """
    return """export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const path = url.pathname.replace(/\\/+$/, "") || "/";
    const ruleRaw = await env.DRISTIK_EDGE_KV.get(`dristik:edge:${path}`);
    if (!ruleRaw) return fetch(request);
    const rule = JSON.parse(ruleRaw);
    if (rule.redirect_301) return Response.redirect(new URL(rule.redirect_301, url).toString(), 301);
    const originResp = await fetch(request);
    const ct = originResp.headers.get("content-type") || "";
    if (!ct.includes("text/html")) return originResp;
    const esc = (v) => String(v).replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;");
    const seen = { title: false, meta: false, canonical: false };
    let rewriter = new HTMLRewriter();
    if (rule.title) rewriter = rewriter.on("head title", { element(el) { seen.title = true; el.setInnerContent(rule.title); } });
    if (rule.meta_description) rewriter = rewriter.on('meta[name="description"]', { element(el) { seen.meta = true; el.setAttribute("content", rule.meta_description); } });
    if (rule.canonical) rewriter = rewriter.on('link[rel="canonical"]', { element(el) { seen.canonical = true; el.setAttribute("href", rule.canonical); } });
    rewriter = rewriter.on("head", { element(el) { el.onEndTag((end) => {
      let add = "";
      if (rule.title && !seen.title) add += `<title>${esc(rule.title)}</title>`;
      if (rule.meta_description && !seen.meta) add += `<meta name="description" content="${esc(rule.meta_description)}">`;
      if (rule.canonical && !seen.canonical) add += `<link rel="canonical" href="${esc(rule.canonical)}">`;
      if (rule.jsonld) add += `<script type="application/ld+json">${String(rule.jsonld).replace(/<\\//g, "<\\\\/")}</script>`;
      if (add) end.before(add, { html: true });
    }); } });
    return rewriter.transform(originResp);
  }
};"""


class CloudflareEdgeConnector(BaseConnector):
    execution_mode = "LIVE"

    def __init__(self, credentials: ConnectorCredentials):
        super().__init__(credentials)
        extra = getattr(credentials, "extra", None) or {}
        self.account_id = str(extra.get("account_id") or "").strip()
        self.namespace_id = str(extra.get("namespace_id") or "").strip()
        self.token = str(credentials.api_key or credentials.access_token or "").strip()

    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
        }

    def _kv_url(self, key: str) -> str:
        return (
            f"{CF_API_BASE}/accounts/{self.account_id}"
            f"/storage/kv/namespaces/{self.namespace_id}/values/{quote(key, safe='')}"
        )

    async def test_connection(self, http_client: Optional[httpx.AsyncClient] = None) -> ConnectorHealth:
        if not self.token or not self.account_id or not self.namespace_id:
            return ConnectorHealth(
                provider=ConnectorType.CLOUDFLARE_EDGE,
                status=ConnectorHealthStatus.AUTH_REQUIRED,
                authenticated=False,
                message="Cloudflare API token, account_id, and KV namespace_id are required.",
            )
        verify_url = f"{CF_API_BASE}/user/tokens/verify"
        try:
            if http_client is not None:
                resp = await http_client.get(verify_url, headers=self._headers(), timeout=15.0)
            else:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    resp = await client.get(verify_url, headers=self._headers())
            ok = resp.status_code == 200 and bool(resp.json().get("success"))
            return ConnectorHealth(
                provider=ConnectorType.CLOUDFLARE_EDGE,
                status=ConnectorHealthStatus.CONNECTED if ok else ConnectorHealthStatus.UNAUTHORIZED,
                authenticated=ok,
                message="Cloudflare Edge SEO KV connected." if ok else f"Cloudflare token verify returned HTTP {resp.status_code}",
                last_checked_at=datetime.now(timezone.utc).isoformat(),
            )
        except Exception as exc:
            return ConnectorHealth(
                provider=ConnectorType.CLOUDFLARE_EDGE,
                status=ConnectorHealthStatus.ERROR,
                authenticated=False,
                message=f"Cloudflare verification failed: {exc}",
            )

    async def discover_site_structure(self) -> Dict[str, Any]:
        return {
            "platform": "Cloudflare Edge SEO",
            "account_id": self.account_id,
            "namespace_id": self.namespace_id,
            "capabilities": ["edge_title", "edge_meta_description", "edge_jsonld", "edge_canonical", "edge_301_redirect"],
            "worker_script": render_edge_worker_js(),
        }

    def _rule_changes(self, patch: RemediationPatch) -> Dict[str, str]:
        """The rule fields this fix sets. Raises EdgeRuleError for a change the edge cannot make."""
        meta = patch.metadata_payload or {}
        after = (patch.after_snippet or "").strip()
        if meta.get("redirect_to") or meta.get("redirect_destination"):
            return {"redirect_301": str(meta.get("redirect_to") or meta.get("redirect_destination"))}
        if patch.operation == PatchOperation.UPDATE_JSONLD or "application/ld+json" in after.lower():
            body = _SCRIPT_BODY.search(after)
            raw = (body.group(1) if body else after).strip()
            try:
                json.loads(raw)
            except ValueError as exc:
                raise EdgeRuleError("The structured data in this fix is not valid JSON.") from exc
            return {"jsonld": raw}
        if "rel=\"canonical\"" in after.lower().replace("'", '"') or "canonical" in (patch.title or "").lower():
            href = _HREF.search(after)
            value = href.group(1) if href else after
            if not value.startswith(("http://", "https://", "/")):
                raise EdgeRuleError("The canonical fix has no URL to point to.")
            return {"canonical": value}
        field = seo_field_for(patch)
        if field is None:
            raise EdgeRuleError("The edge layer can change titles, meta descriptions, canonicals, structured data and "
                                "redirects only; this content change must be made on the site itself.")
        value = seo_value(after, field)
        if not value:
            raise EdgeRuleError("The fix has no value for the SEO field.")
        return {"title" if field == "title" else "meta_description": value}

    def _build_rule_patch(self, patch: RemediationPatch, existing_rule: Dict[str, Any]) -> Dict[str, Any]:
        rule = dict(existing_rule or {})
        rule.update(self._rule_changes(patch))
        rule["updated_by_patch_id"] = patch.patch_id
        rule["updated_at"] = datetime.now(timezone.utc).isoformat()
        return rule

    async def preview_patch(self, patch: RemediationPatch) -> Dict[str, Any]:
        key = _rule_key_from_url(patch.target_url)
        return {
            "platform": "Cloudflare Edge SEO",
            "kv_key": key,
            "proposed_rule": self._build_rule_patch(patch, {}),
            "reversible": True,
        }

    async def apply_patch(
        self,
        patch: RemediationPatch,
        *,
        dry_run: bool = False,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> PatchApplicationResult:
        applied_at = datetime.now(timezone.utc).isoformat()
        key = _rule_key_from_url(patch.target_url)
        if dry_run or not self.token or not self.account_id or not self.namespace_id:
            return PatchApplicationResult(
                success=False,
                patch_id=patch.patch_id,
                provider=ConnectorType.CLOUDFLARE_EDGE,
                applied_at=applied_at,
                target_resource=key,
                execution_mode="PREVIEW_ONLY",
                message="Cloudflare Edge KV was not updated (dry_run enabled or missing credentials).",
            )

        url = self._kv_url(key)
        headers = self._headers()

        async def _execute(client: httpx.AsyncClient) -> PatchApplicationResult:
            prev_rule: Optional[Dict[str, Any]] = None
            get_r = await client.get(url, headers=headers, timeout=15.0)
            if get_r.status_code == 200 and get_r.text.strip():
                try:
                    prev_rule = json.loads(get_r.text)
                except ValueError:
                    prev_rule = None

            try:
                changes = self._rule_changes(patch)
            except EdgeRuleError as exc:
                return PatchApplicationResult(
                    success=False, patch_id=patch.patch_id, provider=ConnectorType.CLOUDFLARE_EDGE,
                    applied_at=applied_at, target_resource=key, execution_mode="LIVE",
                    message=f"{exc} Nothing was changed.",
                )
            next_rule = self._build_rule_patch(patch, prev_rule or {})
            put_r = await client.put(url, headers=headers, content=json.dumps(next_rule), timeout=15.0)
            if put_r.status_code in (200, 201):
                chk = await client.get(url, headers=headers, timeout=15.0)
                try:
                    stored = json.loads(chk.text) if chk.status_code == 200 else {}
                except ValueError:
                    stored = {}
                if any(stored.get(k) != v for k, v in changes.items()):
                    return PatchApplicationResult(
                        success=False, patch_id=patch.patch_id, provider=ConnectorType.CLOUDFLARE_EDGE,
                        applied_at=applied_at, target_resource=key, execution_mode="LIVE",
                        message="The edge rule could not be read back from Workers KV; it is not reported as deployed.",
                    )
                rollback_engine.capture_pre_patch_snapshot(
                    patch,
                    {
                        "platform": "cloudflare_edge",
                        "account_id": self.account_id,
                        "namespace_id": self.namespace_id,
                        "kv_key": key,
                        "had_previous": prev_rule is not None,
                        "previous_rule": prev_rule,
                        # Field-level undo: rolling back this fix must not undo later fixes on the same page.
                        "changed_fields": {k: (prev_rule or {}).get(k) for k in changes},
                        "applied_values": changes,
                    },
                )
                patch.approval_status = PatchApprovalStatus.APPLIED
                patch.applied_via = "cloudflare_edge"
                return PatchApplicationResult(
                    success=True,
                    patch_id=patch.patch_id,
                    provider=ConnectorType.CLOUDFLARE_EDGE,
                    applied_at=applied_at,
                    target_resource=key,
                    execution_mode="LIVE",
                    diff_summary={"kv_key": key, "rule": next_rule},
                    message=f"Published Cloudflare Edge SEO rule for '{key}'.",
                )
            return PatchApplicationResult(
                success=False,
                patch_id=patch.patch_id,
                provider=ConnectorType.CLOUDFLARE_EDGE,
                applied_at=applied_at,
                target_resource=key,
                execution_mode="LIVE",
                message=f"Cloudflare KV write failed: HTTP {put_r.status_code}",
            )

        try:
            if http_client is not None:
                return await _execute(http_client)
            async with httpx.AsyncClient(timeout=15.0) as client:
                return await _execute(client)
        except Exception as exc:
            return PatchApplicationResult(
                success=False,
                patch_id=patch.patch_id,
                provider=ConnectorType.CLOUDFLARE_EDGE,
                applied_at=applied_at,
                target_resource=key,
                execution_mode="LIVE",
                message=f"Cloudflare Edge KV update failed: {exc}",
            )

    async def rollback_patch(
        self,
        patch: RemediationPatch,
        *,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> RollbackResult:
        snapshot = rollback_engine.get_latest_snapshot(patch.patch_id)
        state = (snapshot or {}).get("original_state") or {}
        key = state.get("kv_key") or _rule_key_from_url(patch.target_url)

        if not self.token or not self.account_id or not self.namespace_id or not snapshot:
            res = rollback_engine.rollback(
                patch,
                remote_confirmed=False,
                message="Cannot rollback Cloudflare Edge rule: missing credentials or snapshot.",
            )
            return RollbackResult(
                success=False, patch_id=patch.patch_id, rolled_back_at=res["rolled_back_at"], message=res["message"]
            )

        url = self._kv_url(key)
        headers = self._headers()

        async def _execute(client: httpx.AsyncClient) -> RollbackResult:
            if "changed_fields" in state:
                cur_r = await client.get(url, headers=headers, timeout=15.0)
                try:
                    current = json.loads(cur_r.text) if cur_r.status_code == 200 and cur_r.text.strip() else {}
                except ValueError:
                    current = {}
                applied = state.get("applied_values") or {}
                for field, previous in (state.get("changed_fields") or {}).items():
                    if current.get(field) != applied.get(field):
                        continue  # a later fix changed this field since; leave it alone
                    if previous is None:
                        current.pop(field, None)
                    else:
                        current[field] = previous
                if any(current.get(f) for f in _RULE_FIELDS):
                    resp = await client.put(url, headers=headers, content=json.dumps(current), timeout=15.0)
                else:
                    resp = await client.delete(url, headers=headers, timeout=15.0)
            elif state.get("had_previous") and state.get("previous_rule") is not None:
                resp = await client.put(url, headers=headers, content=json.dumps(state["previous_rule"]), timeout=15.0)
            else:
                resp = await client.delete(url, headers=headers, timeout=15.0)

            if resp.status_code in (200, 201, 204):
                res = rollback_engine.rollback(
                    patch,
                    remote_confirmed=True,
                    message=f"Reverted Cloudflare Edge KV rule '{key}' instantly.",
                )
                return RollbackResult(
                    success=True, patch_id=patch.patch_id, rolled_back_at=res["rolled_back_at"], message=res["message"]
                )
            res = rollback_engine.rollback(
                patch,
                remote_confirmed=False,
                message=f"Cloudflare Edge KV rollback returned HTTP {resp.status_code}",
            )
            return RollbackResult(
                success=False, patch_id=patch.patch_id, rolled_back_at=res["rolled_back_at"], message=res["message"]
            )

        try:
            if http_client is not None:
                return await _execute(http_client)
            async with httpx.AsyncClient(timeout=15.0) as client:
                return await _execute(client)
        except Exception as exc:
            res = rollback_engine.rollback(patch, remote_confirmed=False, message=f"Cloudflare rollback failed: {exc}")
            return RollbackResult(
                success=False, patch_id=patch.patch_id, rolled_back_at=res["rolled_back_at"], message=res["message"]
            )

    async def verify_patch(self, patch: RemediationPatch) -> Dict[str, Any]:
        return {
            # A KV write is not proof: the worker must be routed on the zone. Only the live re-check verifies.
            "verified": False,
            "patch_id": patch.patch_id,
            "citation_score_delta": None,
            "notes": "Edge rule active immediately on KV propagation; run T+1d recrawl to certify HTML.",
        }
