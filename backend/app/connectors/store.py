"""
Dristik AI Connector Integration Store
Stores configured integrations, manages encrypted credentials, and provides active connector instances.
Credentials are persisted in SQLite and encrypted with AES-256-GCM under
CREDENTIAL_ENCRYPTION_KEY (see app.connectors.crypto_keyring). Legacy rows keyed
from AUTH_SECRET still decrypt and are re-encrypted with the active key on load.
"""
import base64
import hashlib
import hmac
import json
import logging
import os
import sqlite3
from app.db.compat import connect as db_connect, tables_ready
import uuid
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional


from app.core.config import settings, data_path
from app.domain.models import Integration
from app.domain.enums import ConnectorType, ConnectorHealthStatus
from app.connectors.base.models import ConnectorCredentials
from app.connectors.base.interface import BaseConnector
from app.connectors.wordpress import WordPressConnector
from app.connectors.github import GitHubConnector
from app.connectors.shopify import ShopifyConnector
from app.connectors.webflow import WebflowConnector
from app.connectors.edge_seo import CloudflareEdgeConnector
from app.connectors.generic import GenericWebsiteConnector
from app.connectors.google.connector import GoogleSearchConsoleConnector


from app.connectors import crypto_keyring as _keyring

logger = logging.getLogger(__name__)


def _encrypt(plaintext: str) -> str:
    return _keyring.encrypt(plaintext)


def _decrypt(payload: str) -> str:
    return _keyring.decrypt(payload)


class ConnectorStore:
    def __init__(self):
        self._integrations: Dict[str, Integration] = {}
        self._credentials: Dict[str, ConnectorCredentials] = {}
        self._version: int = -1
        self._schema_ready: set = set()
        self.unreadable_rows: int = 0
        self._load()

    def _db_path(self) -> str:
        return settings.AUTH_DATABASE_PATH or data_path("dristik.db")

    def _connect(self) -> sqlite3.Connection:
        path = self._db_path()
        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        # Every integration lookup opens a connection, so the tables are created once per process and database.
        conn = db_connect(path)
        if not tables_ready(conn, path, self._schema_ready, "connector_store_meta"):
            self._create_tables(conn)
            conn.commit()
            self._schema_ready.add(path)
        return conn

    @staticmethod
    def _create_tables(conn: sqlite3.Connection) -> None:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS connector_integrations (
                integration_id TEXT PRIMARY KEY,
                integration_json TEXT NOT NULL,
                credentials_json TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS connector_audit_events (
                event_id TEXT PRIMARY KEY,
                org_id TEXT NOT NULL,
                integration_id TEXT,
                actor_id TEXT,
                action TEXT NOT NULL,
                result TEXT NOT NULL,
                details_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_connector_audit_org_time ON connector_audit_events(org_id, created_at)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS connector_oauth_state_nonces (
                nonce TEXT PRIMARY KEY,
                expires_at INTEGER NOT NULL,
                consumed_at TEXT NOT NULL
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_connector_oauth_nonce_expiry ON connector_oauth_state_nonces(expires_at)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS connector_action_runs (
                org_id TEXT NOT NULL,
                integration_id TEXT NOT NULL,
                idempotency_key TEXT NOT NULL,
                action TEXT NOT NULL,
                status TEXT NOT NULL,
                result_json TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (org_id, integration_id, idempotency_key)
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_connector_action_runs_status ON connector_action_runs(org_id, status, updated_at)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS connector_webhook_events (
                org_id TEXT NOT NULL,
                provider TEXT NOT NULL,
                integration_id TEXT NOT NULL,
                event_key TEXT NOT NULL,
                event_type TEXT NOT NULL,
                payload_sha256 TEXT NOT NULL,
                received_at TEXT NOT NULL,
                PRIMARY KEY (provider, integration_id, event_key)
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_connector_webhook_org_time ON connector_webhook_events(org_id, received_at)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS connector_store_meta (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                version INTEGER NOT NULL
            )
        """)
        conn.execute("INSERT OR IGNORE INTO connector_store_meta (id, version) VALUES (1, 0)")

    def _db_version(self, conn: sqlite3.Connection) -> int:
        row = conn.execute("SELECT version FROM connector_store_meta WHERE id = 1").fetchone()
        return int(row[0]) if row else 0

    def _bump_version(self, conn: sqlite3.Connection) -> None:
        conn.execute("UPDATE connector_store_meta SET version = version + 1 WHERE id = 1")
        new = self._db_version(conn)
        # Skipping a number means another process changed something this one has not read yet: stay stale, reload next time.
        if new == self._version + 1:
            self._version = new

    def _refresh_if_stale(self) -> None:
        """Reload when another worker process changed integrations since our last read."""
        try:
            with self._connect() as conn:
                current = self._db_version(conn)
        except Exception:
            return
        if current != self._version:
            self._load()

    def _load(self) -> None:
        try:
            with self._connect() as conn:
                version = self._db_version(conn)
                rows = conn.execute(
                    "SELECT integration_id, integration_json, credentials_json FROM connector_integrations"
                ).fetchall()
        except Exception:
            return
        integrations: Dict[str, Integration] = {}
        credentials_map: Dict[str, ConnectorCredentials] = {}
        to_reencrypt: List[tuple] = []
        unreadable = 0
        for integration_id, integration_json, credentials_json in rows:
            try:
                integration = Integration.model_validate(json.loads(integration_json))
            except Exception as exc:
                unreadable += 1
                logger.debug("Connector integration %s has an invalid record (%s).", integration_id, type(exc).__name__)
                continue
            try:
                plaintext = _decrypt(credentials_json)
                credentials = ConnectorCredentials.model_validate(json.loads(plaintext))
            except Exception as exc:
                # The record is fine but its secret cannot be read (the encryption key changed). Keep
                # it visible to its tenant as "reconnect required" instead of making it vanish. No
                # credentials are loaded, so it cannot be used, and _write() never overwrites the row.
                unreadable += 1
                logger.debug("Connector integration %s could not be decrypted (%s).", integration_id, type(exc).__name__)
                integration.status = ConnectorHealthStatus.AUTH_REQUIRED
                integration.error_message = ("The saved credentials can no longer be read (the encryption key changed). "
                                             "Reconnect this integration to use it again.")
                integration.settings = {**(integration.settings or {}), "credentials_unreadable": True}
                integrations[integration_id] = integration
                continue
            integrations[integration_id] = integration
            credentials_map[integration_id] = credentials
            if _keyring.needs_reencrypt(credentials_json):
                to_reencrypt.append((integration_id, plaintext))
        if unreadable and unreadable != self.unreadable_rows:
            logger.warning(
                "%d connector integration row(s) could not be decrypted with the configured keys; "
                "they are shown to their tenants as reconnect-required until reconnected or removed.", unreadable,
            )
        self._integrations = integrations
        self._credentials = credentials_map
        self.unreadable_rows = unreadable
        self._version = version
        if to_reencrypt:
            try:
                with self._connect() as conn:
                    for integration_id, plaintext in to_reencrypt:
                        conn.execute(
                            "UPDATE connector_integrations SET credentials_json = ? WHERE integration_id = ?",
                            (_encrypt(plaintext), integration_id),
                        )
                    conn.commit()
                logger.info("Re-encrypted %d connector credential rows with the active key.", len(to_reencrypt))
            except Exception as exc:
                logger.warning("Credential re-encryption deferred (%s).", type(exc).__name__)

    def _write(self, integration: Integration) -> None:
        credentials = self._credentials.get(integration.integration_id)
        if credentials is None:
            return
        payload = _encrypt(credentials.model_dump_json())
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO connector_integrations (integration_id, integration_json, credentials_json)
                VALUES (?, ?, ?)
                ON CONFLICT(integration_id) DO UPDATE SET
                    integration_json = excluded.integration_json,
                    credentials_json = excluded.credentials_json
                """,
                (integration.integration_id, integration.model_dump_json(), payload),
            )
            self._bump_version(conn)
            conn.commit()

    def persist(self, integration: Integration) -> None:
        """Write the current integration row, including a status updated after a health check."""
        self._refresh_if_stale()  # never write back credentials another process has replaced, or a deleted row
        if integration.integration_id in self._integrations:
            self._integrations[integration.integration_id] = integration
            self._write(integration)

    def list_integrations(self, org_id: Optional[str] = None) -> List[Integration]:
        if not org_id or not isinstance(org_id, str) or not org_id.strip() or org_id.strip() in ("org_default", "default"):
            return []
        self._refresh_if_stale()
        clean_org = org_id.strip()
        return [i for i in self._integrations.values() if i.org_id == clean_org]

    def all_integrations(self, provider: ConnectorType) -> List[Integration]:
        """Every organisation's integrations of one provider: only for webhooks that name an account, not a tenant."""
        self._refresh_if_stale()
        return [i for i in self._integrations.values() if i.provider == provider]

    def begin_action(self, org_id: str, integration_id: str, idempotency_key: str, action: str) -> Dict[str, Any]:
        """Reserve an action key exactly once per tenant/integration."""
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            try:
                conn.execute(
                    """INSERT INTO connector_action_runs
                    (org_id, integration_id, idempotency_key, action, status, result_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, NULL, ?, ?)""",
                    (org_id, integration_id, idempotency_key, action, "RUNNING", now, now),
                )
                conn.commit()
                return {"created": True, "status": "RUNNING", "result": None}
            except sqlite3.IntegrityError:
                row = conn.execute(
                    """SELECT action, status, result_json FROM connector_action_runs
                    WHERE org_id = ? AND integration_id = ? AND idempotency_key = ?""",
                    (org_id, integration_id, idempotency_key),
                ).fetchone()
                if not row:
                    raise
                existing_action, status, result_json = row
                try:
                    result = json.loads(result_json) if result_json else None
                except (TypeError, ValueError):
                    result = None
                return {"created": False, "action": existing_action, "status": status, "result": result}

    def complete_action(self, org_id: str, integration_id: str, idempotency_key: str, status: str, result: Dict[str, Any]) -> None:
        """Persist a small, sanitized action outcome for safe idempotent retries."""
        with self._connect() as conn:
            cursor = conn.execute(
                """UPDATE connector_action_runs SET status = ?, result_json = ?, updated_at = ?
                WHERE org_id = ? AND integration_id = ? AND idempotency_key = ? AND status = ?""",
                (status, json.dumps(result, sort_keys=True, default=str), datetime.now(timezone.utc).isoformat(),
                 org_id, integration_id, idempotency_key, "RUNNING"),
            )
            conn.commit()
            if cursor.rowcount != 1:
                raise RuntimeError("Action run was not in RUNNING state; refusing to overwrite its outcome.")

    def consume_oauth_nonce(self, nonce: str, expires_at: int) -> bool:
        """Atomically consume a signed OAuth state nonce once; reject replay."""
        if not nonce:
            return False
        now = int(datetime.now(timezone.utc).timestamp())
        if expires_at < now:
            return False
        with self._connect() as conn:
            conn.execute("DELETE FROM connector_oauth_state_nonces WHERE expires_at < ?", (now,))
            try:
                conn.execute(
                    "INSERT INTO connector_oauth_state_nonces (nonce, expires_at, consumed_at) VALUES (?, ?, ?)",
                    (nonce, expires_at, datetime.now(timezone.utc).isoformat()),
                )
                conn.commit()
                return True
            except sqlite3.IntegrityError:
                return False

    def get_integration_for_org(self, integration_id: str, org_id: str) -> Optional[Integration]:
        """Resolve an integration only inside its tenant boundary."""
        integration = self.get_integration(integration_id)
        if integration is None or integration.org_id != org_id:
            return None
        return integration

    def record_webhook_event(
        self, org_id: str, provider: str, integration_id: str, event_key: str,
        event_type: str, payload_sha256: str,
    ) -> bool:
        """Persist webhook metadata once. Raw payloads and secrets are intentionally not stored."""
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            cursor = conn.execute(
                """INSERT OR IGNORE INTO connector_webhook_events
                (org_id, provider, integration_id, event_key, event_type, payload_sha256, received_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (org_id, provider, integration_id, event_key, event_type[:120], payload_sha256, now),
            )
            conn.commit()
            return cursor.rowcount == 1

    def record_event(
        self, org_id: str, action: str, result: str,
        integration_id: Optional[str] = None, actor_id: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Persist lifecycle events. Callers must never pass credential values."""
        event_id = f"cevt_{uuid.uuid4().hex}"
        created_at = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO connector_audit_events
                (event_id, org_id, integration_id, actor_id, action, result, details_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (event_id, org_id, integration_id, actor_id, action, result,
                 json.dumps(details or {}, sort_keys=True, default=str), created_at),
            )
            conn.commit()

    def list_events(self, org_id: str, limit: int = 100) -> List[Dict[str, Any]]:
        """Return only audit events scoped to the requesting organization."""
        bounded_limit = max(1, min(int(limit), 500))
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT event_id, integration_id, actor_id, action, result, details_json, created_at
                FROM connector_audit_events WHERE org_id = ? ORDER BY created_at DESC LIMIT ?""",
                (org_id, bounded_limit),
            ).fetchall()
        events = []
        for event_id, integration_id, actor_id, action, result, details_json, created_at in rows:
            try:
                details = json.loads(details_json)
            except (TypeError, ValueError):
                details = {}
            events.append({
                "event_id": event_id, "integration_id": integration_id, "actor_id": actor_id,
                "action": action, "result": result, "details": details, "created_at": created_at,
            })
        return events

    def get_integration(self, integration_id: str) -> Optional[Integration]:
        self._refresh_if_stale()  # another API server may have disconnected it
        return self._integrations.get(integration_id)

    def get_connector_for_org(self, integration_id: str, org_id: str) -> Optional[BaseConnector]:
        """Instantiate an adapter only after tenant-scoped integration lookup."""
        if self.get_integration_for_org(integration_id, org_id) is None:
            return None
        return self.get_connector(integration_id)

    def add_integration(
        self,
        provider: ConnectorType,
        name: str,
        target_url: str,
        credentials: ConnectorCredentials,
        org_id: str,
        workspace_id: Optional[str] = None,
        repository: Optional[str] = None,
        branch: Optional[str] = "main",
        settings: Optional[Dict[str, Any]] = None,
    ) -> Integration:
        if not org_id or not isinstance(org_id, str) or not org_id.strip() or org_id.strip() in ("org_default", "default"):
            raise ValueError(f"Valid tenant org_id required for integration; '{org_id}' is forbidden.")
        clean_org_id = org_id.strip()
        integration_id = f"int_{provider.value}_{uuid.uuid4().hex[:8]}"
        now = datetime.now(timezone.utc).isoformat()
        
        # Zero-Fake Rule: Never initialize as CONNECTED before health verification passes
        integration = Integration(
            integration_id=integration_id,
            org_id=clean_org_id,
            workspace_id=workspace_id or f"ws_default_{clean_org_id}",
            provider=provider,
            name=name,
            target_url=target_url,
            status=ConnectorHealthStatus.DISCONNECTED,
            scopes=credentials.scopes,
            repository=repository,
            branch=branch,
            created_at=now,
            last_synced_at=None,
            settings=settings or {}
        )
        self._integrations[integration_id] = integration
        self._credentials[integration_id] = credentials
        try:
            self._write(integration)
        except Exception:
            self._integrations.pop(integration_id, None)
            self._credentials.pop(integration_id, None)
            raise
        return integration


    def get_credentials(self, integration_id: str) -> Optional[ConnectorCredentials]:
        """Internal-only credential access for adapter and update operations; never serialize to clients."""
        self._refresh_if_stale()
        return self._credentials.get(integration_id)

    def update_credentials(self, integration_id: str, credentials: ConnectorCredentials) -> Optional[Integration]:
        """Replace encrypted credentials and roll back in-memory state if persistence fails."""
        self._refresh_if_stale()
        integration = self._integrations.get(integration_id)
        if integration is None:
            return None
        previous_credentials = self._credentials.get(integration_id)
        previous_status = integration.status
        self._credentials[integration_id] = credentials
        integration.status = ConnectorHealthStatus.DISCONNECTED
        if (integration.settings or {}).get("credentials_unreadable"):
            integration.settings = {k: v for k, v in integration.settings.items() if k != "credentials_unreadable"}
            integration.error_message = None
        self._integrations[integration_id] = integration
        try:
            self._write(integration)
        except Exception:
            if previous_credentials is not None:
                self._credentials[integration_id] = previous_credentials
            integration.status = previous_status
            self._integrations[integration_id] = integration
            raise
        return integration

    def delete_integration(self, integration_id: str) -> bool:
        if integration_id not in self._integrations:
            return False
        # Commit the durable delete before mutating process memory. Never report success
        # while encrypted credentials remain persisted.
        with self._connect() as conn:
            conn.execute("DELETE FROM connector_integrations WHERE integration_id = ?", (integration_id,))
            self._bump_version(conn)
            conn.commit()
        del self._integrations[integration_id]
        self._credentials.pop(integration_id, None)
        return True

    def get_connector(self, integration_id: str) -> Optional[BaseConnector]:
        integ = self.get_integration(integration_id)
        if not integ or (integ.settings or {}).get("credentials_unreadable"):
            return None
        creds = self._credentials.get(integration_id, ConnectorCredentials(provider=integ.provider, api_url=integ.target_url))
        # Synchronize credential_mode from integration settings when present
        integ_mode = (integ.settings or {}).get("credential_mode")
        if not integ_mode and (integ.settings or {}).get("auth_mode") == "oauth2":
            integ_mode = "oauth2"
        if integ_mode and getattr(creds, "credential_mode", "auto") in ("auto", "", None):
            creds = creds.model_copy(update={"credential_mode": str(integ_mode)})
        
        if integ.provider == ConnectorType.WORDPRESS:
            return WordPressConnector(creds)
        elif integ.provider == ConnectorType.GITHUB:
            return GitHubConnector(creds)
        elif integ.provider == ConnectorType.SHOPIFY:
            return ShopifyConnector(creds)
        elif integ.provider == ConnectorType.WEBFLOW:
            return WebflowConnector(creds)
        elif integ.provider == ConnectorType.CLOUDFLARE_EDGE:
            return CloudflareEdgeConnector(creds)
        elif integ.provider == ConnectorType.GOOGLE_SEARCH_CONSOLE:
            return GoogleSearchConsoleConnector(creds)
        elif integ.provider in (ConnectorType.GOOGLE_ANALYTICS_4, ConnectorType.GOOGLE_ANALYTICS):
            from app.connectors.google.ga4_connector import GoogleAnalytics4Connector
            return GoogleAnalytics4Connector(creds)
        elif integ.provider == ConnectorType.CRM:
            from app.connectors.crm.connector import CrmRevenueConnector
            return CrmRevenueConnector(creds)
        elif integ.provider == ConnectorType.DATAFORSEO:
            from app.connectors.dataforseo.connector import DataForSeoConnector
            return DataForSeoConnector(creds)
        elif integ.provider == ConnectorType.LIVE_AI_SEARCH:
            from app.connectors.ai_search.connector import LiveAiSearchConnector
            return LiveAiSearchConnector(creds)
        elif integ.provider == ConnectorType.CRUX:
            from app.connectors.crux.connector import CruxConnector
            return CruxConnector(creds)
        elif integ.provider in (
            ConnectorType.FRAMER, ConnectorType.WIX, ConnectorType.SANITY,
            ConnectorType.OPENAI_SEARCH, ConnectorType.PERPLEXITY, ConnectorType.CLAUDE,
            ConnectorType.GEMINI, ConnectorType.LINKEDIN, ConnectorType.X,
            ConnectorType.TIKTOK, ConnectorType.INSTAGRAM, ConnectorType.WHATSAPP_BUSINESS,
            ConnectorType.TELEGRAM, ConnectorType.SLACK, ConnectorType.HUBSPOT,
            ConnectorType.SALESFORCE, ConnectorType.STRIPE,
        ):
            from app.connectors.provider_api import ProviderApiConnector
            return ProviderApiConnector(creds)
        else:
            return GenericWebsiteConnector(creds)

    def get_telemetry_service(self, org_id: Optional[str] = None) -> Any:
        """Build telemetry adapters for one organization; missing scope fails closed."""
        from app.connectors.telemetry_service import ExternalTelemetryService
        from app.connectors.google.connector import GoogleSearchConsoleConnector
        from app.connectors.google.ga4_connector import GoogleAnalytics4Connector
        from app.connectors.crux.connector import CruxConnector
        from app.connectors.external_seo.connector import ExternalSeoConnector

        gsc = None
        ga4 = None
        crux = None
        seo = None

        if not org_id:
            # Never pick another tenant's first connected provider when caller omits scope.
            return ExternalTelemetryService(gsc=None, ga4=None, crux=None, external_seo=None)

        self._refresh_if_stale()
        for integ_id, integ in list(self._integrations.items()):
            if integ.org_id != org_id:
                continue
            creds = self._credentials.get(integ_id, ConnectorCredentials(provider=integ.provider))
            integ_mode = (integ.settings or {}).get("credential_mode")
            if integ_mode and getattr(creds, "credential_mode", "auto") in ("auto", "", None):
                creds = creds.model_copy(update={"credential_mode": str(integ_mode)})
            if integ.provider == ConnectorType.GOOGLE_SEARCH_CONSOLE and not gsc:
                gsc = GoogleSearchConsoleConnector(creds)
            elif integ.provider in (ConnectorType.GOOGLE_ANALYTICS_4, ConnectorType.GOOGLE_ANALYTICS) and not ga4:
                ga4 = GoogleAnalytics4Connector(creds)
            elif integ.provider == ConnectorType.CRUX and not crux:
                crux = CruxConnector(creds)
            elif integ.provider == ConnectorType.DATAFORSEO and not seo:
                seo = ExternalSeoConnector(creds)

        for adapter in (gsc, ga4, crux, seo):
            if adapter is not None:
                # Lets adapters bill built-in calls to the right organization.
                setattr(adapter, "org_id", org_id)
        return ExternalTelemetryService(gsc=gsc, ga4=ga4, crux=crux, external_seo=seo)

connector_store = ConnectorStore()
