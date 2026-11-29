"""Remove the legacy canned regression history from stored audit reports.

Older builds injected a fixed demo snapshot chain (three hard-coded evidence seals, runs labelled
"Sep 24" / "Oct 02") into reports for domains with no real history. Readers filter it out, but the
rows remain in stored report JSON. This script removes those snapshots from every stored report.

Usage (from backend/):
    python scripts/purge_demo_snapshots.py            # dry run: report what would change
    python scripts/purge_demo_snapshots.py --apply    # back up (SQLite) and rewrite affected reports

Works with SQLite and PostgreSQL through DATABASE_URL. Safe to run repeatedly.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text  # noqa: E402

from app.core.monitoring.regression_detector import _DEMO_RUNS, _DEMO_SEALS  # noqa: E402
from app.db.connection import get_database_url, get_unified_engine, sqlite_path_from_url  # noqa: E402

SNAPSHOT_LIST_KEYS = ("historical_timeline", "historical_snapshots")


def _is_demo(snap: dict) -> bool:
    if not isinstance(snap, dict):
        return False
    if str(snap.get("evidence_seal") or "") in _DEMO_SEALS:
        return True
    try:
        return (str(snap.get("run_label") or snap.get("date") or ""), float(snap.get("score"))) in _DEMO_RUNS
    except (TypeError, ValueError):
        return False


def _strip(node) -> int:
    """Remove demo snapshots from any snapshot list anywhere in the report. Returns how many were removed."""
    removed = 0
    if isinstance(node, dict):
        for key, value in node.items():
            if key in SNAPSHOT_LIST_KEYS and isinstance(value, list):
                kept = [s for s in value if not _is_demo(s)]
                removed += len(value) - len(kept)
                node[key] = kept
            else:
                removed += _strip(value)
    elif isinstance(node, list):
        for item in node:
            removed += _strip(item)
    return removed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="rewrite affected reports (default is a dry run)")
    args = parser.parse_args()

    url = get_database_url()
    engine = get_unified_engine()
    if args.apply:
        db_file = sqlite_path_from_url(url)
        if db_file and os.path.exists(db_file):
            backup = f"{db_file}.before-demo-purge-{datetime.now():%Y%m%d%H%M%S}"
            shutil.copy2(db_file, backup)
            print(f"Backup written: {backup}")
        else:
            print("PostgreSQL detected: take a database backup before continuing (pg_dump).")

    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT analysis_id, raw_report_json FROM audits WHERE raw_report_json IS NOT NULL AND raw_report_json <> ''"
        )).mappings().all()

    affected = []
    for row in rows:
        try:
            report = json.loads(row["raw_report_json"])
        except (TypeError, ValueError):
            continue
        removed = _strip(report)
        if removed:
            affected.append((row["analysis_id"], removed, json.dumps(report, default=str)))

    total = sum(n for _, n, _ in affected)
    print(f"Scanned {len(rows)} stored reports: {len(affected)} contain {total} demo snapshot(s).")
    for analysis_id, n, _ in affected[:50]:
        print(f"  {analysis_id}: {n}")

    if not args.apply:
        print("Dry run only. Re-run with --apply to rewrite these reports.")
        return 0
    with engine.begin() as conn:
        for analysis_id, _, payload in affected:
            conn.execute(
                text("UPDATE audits SET raw_report_json = :p WHERE analysis_id = :aid"),
                {"p": payload, "aid": analysis_id},
            )
    print(f"Rewrote {len(affected)} report(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
