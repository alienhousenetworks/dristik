"""A connection whose secret can't be decrypted stays visible as reconnect-required, never usable."""
from __future__ import annotations

import sqlite3

from app.connectors.base.models import ConnectorCredentials
from app.connectors.store import ConnectorStore
from app.core.config import settings
from app.domain.enums import ConnectorHealthStatus, ConnectorType


def test_unreadable_row_listed_as_reconnect_required(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "AUTH_DATABASE_PATH", str(tmp_path / "c.db"))
    store = ConnectorStore()
    integ = store.add_integration(provider=ConnectorType.GENERIC, name="Site", target_url="https://example.com",
                                  credentials=ConnectorCredentials(provider=ConnectorType.GENERIC, api_key="k"),
                                  org_id="org_acme")
    # Simulate a key change: the stored ciphertext no longer decrypts.
    with sqlite3.connect(str(tmp_path / "c.db")) as conn:
        conn.execute("UPDATE connector_integrations SET credentials_json = 'garbage' WHERE integration_id = ?",
                     (integ.integration_id,))
        conn.commit()

    fresh = ConnectorStore()
    listed = fresh.list_integrations("org_acme")
    assert [i.integration_id for i in listed] == [integ.integration_id]
    assert listed[0].status == ConnectorHealthStatus.AUTH_REQUIRED
    assert "Reconnect" in (listed[0].error_message or "")
    assert fresh.unreadable_rows == 1
    assert fresh.get_credentials(integ.integration_id) is None
    assert fresh.get_connector(integ.integration_id) is None
    assert fresh.list_integrations("org_other") == []

    # Reconnecting replaces the secret and clears the flag.
    fresh.update_credentials(integ.integration_id, ConnectorCredentials(provider=ConnectorType.GENERIC, api_key="new"))
    again = ConnectorStore()
    assert again.unreadable_rows == 0
    assert again.get_credentials(integ.integration_id).api_key == "new"
    assert again.delete_integration(integ.integration_id) is True
