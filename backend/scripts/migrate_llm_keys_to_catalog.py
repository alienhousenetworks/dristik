"""Copy legacy BYOK model-provider keys (uc_provider_credentials) into the unified
connector store as catalog AI connections.

Idempotent: rows already migrated (settings.migrated_from == "uc:<id>") are skipped.
The legacy rows are left in place, so existing audits that reference them keep working.

Usage (from backend/):  venv/bin/python scripts/migrate_llm_keys_to_catalog.py [--dry-run]
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

LEGACY_TO_CATALOG = {
    "openai": "openai",
    "anthropic": "anthropic",
    "gemini": "gemini",
    "openrouter": "openrouter",
    "deepseek": "deepseek",
    "grok": "xai",
    "kimi": "moonshot",
}


def main(dry_run: bool = False) -> int:
    from app.api.routes.integrations import provider_adapters
    from app.connectors import catalog as cat
    from app.connectors.base.models import ConnectorCredentials
    from app.connectors.store import connector_store
    from app.domain.enums import ConnectorHealthStatus

    migrated = skipped = failed = 0
    with provider_adapters._db() as conn:
        rows = conn.execute(
            "SELECT id, org_id, provider, label, model, encrypted_secret, status, updated_at FROM uc_provider_credentials"
        ).fetchall()
    for row in rows:
        key = LEGACY_TO_CATALOG.get(row["provider"])
        spec = cat.get_spec(key) if key else None
        if spec is None or row["status"] == "revoked":
            skipped += 1
            continue
        marker = f"uc:{row['id']}"
        if any((i.settings or {}).get("migrated_from") == marker for i in connector_store.list_integrations(row["org_id"])):
            skipped += 1
            continue
        try:
            api_key = provider_adapters._cipher().decrypt(row["encrypted_secret"].encode()).decode()
        except Exception as exc:
            print(f"  ! {row['id']}: cannot decrypt legacy key ({type(exc).__name__})")
            failed += 1
            continue
        healthy = row["status"] == "healthy"
        print(f"  {'(dry-run) ' if dry_run else ''}{row['org_id']}: {row['provider']} -> {spec.key} ({'verified' if healthy else 'needs test'})")
        if dry_run:
            migrated += 1
            continue
        integ = connector_store.add_integration(
            provider=spec.connector_type,
            name=row["label"] or spec.label,
            target_url=spec.label,
            credentials=ConnectorCredentials(
                provider=spec.connector_type, credential_mode="byok", api_key=api_key,
                extra={"api_key": api_key, **({"model": row["model"]} if row["model"] else {})},
            ),
            org_id=row["org_id"],
            settings={
                "catalog_key": spec.key,
                "credential_mode": "byok",
                "model": row["model"],
                "migrated_from": marker,
                "secret_hint": f"…{api_key[-4:]}" if len(api_key) >= 8 else "saved",
            },
        )
        if healthy:
            integ.status = ConnectorHealthStatus.CONNECTED
            integ.settings["last_verified_at"] = datetime.fromtimestamp(
                float(row["updated_at"] or 0), tz=timezone.utc
            ).isoformat()
            integ.settings["verification_message"] = "Verified by the previous provider test (migrated)."
            connector_store.persist(integ)
        migrated += 1
    print(f"migrated={migrated} skipped={skipped} failed={failed}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main(dry_run="--dry-run" in sys.argv))
