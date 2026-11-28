"""
Dristik AI DataForSEO Live SERP & Backlink Connector
Integrates with DataForSEO APIs to pull:
- Real keyword search volumes
- Live SERP competitor rankings
- Backlink graphs and referring domains
"""
import os
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone
import base64
import httpx

from app.core.config import settings
from app.connectors.base.interface import BaseConnector
from app.connectors.base.models import (
    ConnectorCredentials,
    ConnectorHealth,
    PatchApplicationResult,
    RollbackResult,
)
from app.domain.enums import ConnectorType, ConnectorHealthStatus
from app.domain.models import RemediationPatch


class DataForSeoConnector(BaseConnector):
    """
    Connects to DataForSEO live keyword and backlink APIs.
    Honors explicit credential_mode ('env' vs 'byok' vs 'auto').
    """

    def _resolve_login_password(self) -> tuple[Optional[str], Optional[str], str]:
        mode = str(getattr(self.credentials, "credential_mode", "auto") or "auto").lower().strip()
        user_login = (getattr(self.credentials, "username", None) or "").strip() or None
        user_pwd = (getattr(self.credentials, "app_password", None) or getattr(self.credentials, "api_key", None) or "").strip() or None
        env_login = (getattr(settings, "DATAFORSEO_LOGIN", None) or os.getenv("DATAFORSEO_LOGIN") or "").strip() or None
        env_pwd = (getattr(settings, "DATAFORSEO_PASSWORD", None) or os.getenv("DATAFORSEO_PASSWORD") or "").strip() or None

        if mode == "byok":
            return user_login, user_pwd, "byok"
        if mode == "env":
            return env_login, env_pwd, "env"
        if user_login and user_pwd:
            return user_login, user_pwd, "byok"
        if user_login or user_pwd:
            # Partial BYOK provided — do not silently mix one half from user and one half from env
            return user_login, user_pwd, "byok"
        return env_login, env_pwd, "env"

    async def test_connection(self) -> ConnectorHealth:
        login, password, source = self._resolve_login_password()

        if not login or not password:
            mode_label = "custom BYOK" if source == "byok" else "server .env (DATAFORSEO_LOGIN / DATAFORSEO_PASSWORD)"
            return ConnectorHealth(
                provider=ConnectorType.DATAFORSEO,
                status=ConnectorHealthStatus.UNAUTHORIZED,
                authenticated=False,
                credential_source=source,
                message=f"Missing DataForSEO API Login / Password for {mode_label}.",
                last_checked_at=datetime.now(timezone.utc).isoformat(),
            )

        # Check live credentials against DataForSEO user endpoint
        try:
            auth_str = f"{login}:{password}"
            encoded_auth = base64.b64encode(auth_str.encode()).decode()
            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.get(
                    "https://api.dataforseo.com/v3/appendix/user_data",
                    headers={"Authorization": f"Basic {encoded_auth}"},
                )
                if res.status_code == 200:
                    data = res.json()
                    api_status = data.get("status_code")
                    tasks = data.get("tasks") or []
                    first_task = tasks[0] if tasks else {}
                    task_status = first_task.get("status_code")

                    # DataForSEO API status_code 20000 indicates success
                    if api_status in (None, 200, 20000) and task_status in (None, 200, 20000):
                        results = first_task.get("result") or []
                        user_info = results[0] if results else {}
                        raw_balance = user_info.get("money_balance")
                        if raw_balance is None:
                            raw_balance = user_info.get("money", 0.0)
                        try:
                            balance = float(raw_balance or 0.0)
                        except (ValueError, TypeError):
                            balance = 0.0

                        source_tag = "Server .env" if source == "env" else "Custom BYOK"
                        return ConnectorHealth(
                            provider=ConnectorType.DATAFORSEO,
                            status=ConnectorHealthStatus.CONNECTED,
                            authenticated=True,
                            credential_source=source,
                            message=f"DataForSEO connected ({source_tag}). Active balance: ${balance:.2f}",
                            last_checked_at=datetime.now(timezone.utc).isoformat(),
                            permissions_granted=["serp_api", "backlinks_api", "keywords_data"],
                        )
                    else:
                        error_msg = data.get("status_message") or first_task.get("status_message") or "Authentication failed"
                        return ConnectorHealth(
                            provider=ConnectorType.DATAFORSEO,
                            status=ConnectorHealthStatus.DISCONNECTED,
                            authenticated=False,
                            credential_source=source,
                            message=f"DataForSEO API error ({source}): {error_msg}",
                            last_checked_at=datetime.now(timezone.utc).isoformat(),
                        )
        except Exception as e:
            return ConnectorHealth(
                provider=ConnectorType.DATAFORSEO,
                status=ConnectorHealthStatus.DISCONNECTED,
                authenticated=False,
                credential_source=source,
                message=f"DataForSEO credentials configured ({source}) but endpoint unreachable: {str(e)}",
                last_checked_at=datetime.now(timezone.utc).isoformat(),
            )

        return ConnectorHealth(
            provider=ConnectorType.DATAFORSEO,
            status=ConnectorHealthStatus.DISCONNECTED,
            authenticated=False,
            credential_source=source,
            message=f"DataForSEO authentication rejected invalid login credentials ({source}).",
            last_checked_at=datetime.now(timezone.utc).isoformat(),
        )

    async def discover_site_structure(self) -> Dict[str, Any]:
        return {"endpoints": ["serp/google/organic", "backlinks/summary", "keywords_data/google/search_volume"]}

    async def preview_patch(self, patch: RemediationPatch) -> Dict[str, Any]:
        return {"status": "read_only_index"}

    async def apply_patch(self, patch: RemediationPatch) -> PatchApplicationResult:
        return PatchApplicationResult(
            patch_id=patch.patch_id,
            success=False,
            message="DataForSEO connector is read-only telemetry",
            applied_at=datetime.now(timezone.utc).isoformat(),
        )

    async def rollback_patch(self, patch: RemediationPatch) -> RollbackResult:
        return RollbackResult(
            patch_id=patch.patch_id,
            success=False,
            message="DataForSEO connector cannot be rolled back",
            rolled_back_at=datetime.now(timezone.utc).isoformat(),
        )
