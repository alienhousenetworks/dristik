"""
Unit tests for Phase 1: Enterprise Schema, CAS Storage, and Distributed Event Engine.
"""
import os
import sqlite3
import tempfile

from app.persistence.enterprise_schema import init_enterprise_schema
from app.persistence.storage_cas import ContentAddressableStorage


def test_enterprise_schema_initialization():
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        temp_db = f.name

    try:
        init_enterprise_schema(temp_db)
        conn = sqlite3.connect(temp_db)
        cur = conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = {row[0] for row in cur.fetchall()}
        conn.close()

        expected_tables = {
            "organizations",
            "workspaces",
            "domains",
            "audit_runs",
            "evidence_nodes",
            "findings",
            "ai_citations",
            "enterprise_audit_logs",
        }
        for t in expected_tables:
            assert t in tables, f"Expected table {t} missing from enterprise schema"
    finally:
        if os.path.exists(temp_db):
            os.remove(temp_db)


def test_cas_storage_put_and_get():
    with tempfile.TemporaryDirectory() as temp_dir:
        cas = ContentAddressableStorage(base_dir=temp_dir)
        html_doc = "<html><head><title>Enterprise Intelligence</title></head><body><h1>Linear</h1></body></html>"

        content_hash, uri = cas.put(html_doc, extension="html")
        assert len(content_hash) == 64
        assert uri.startswith("cas://")
        assert cas.exists(content_hash)
        assert cas.exists(uri)

        retrieved_bytes = cas.get(uri)
        assert retrieved_bytes is not None
        assert retrieved_bytes.decode("utf-8") == html_doc

        # Check non-existent hash
        assert not cas.exists("deadbeef" * 8)
        assert cas.get("deadbeef" * 8) is None


