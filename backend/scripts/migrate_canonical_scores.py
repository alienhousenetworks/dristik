"""
One-time migration: unify stored audit scores on the canonical scorecard.

Older runs were saved with several competing totals (legacy rollup, honest-lens
total, CRO element audit). This rewrites each stored run through
``reconcile_report_scores`` and saves it back via the repository, so the
database columns (``overall_score``, ``score_overall``, ``score_band``) and the
stored report JSON all carry the canonical values.

Usage (from backend/):
    venv/bin/python scripts/migrate_canonical_scores.py            # dry run: report changes only
    venv/bin/python scripts/migrate_canonical_scores.py --apply    # back up (SQLite) and write

Safe to run repeatedly; already-unified runs are skipped.
"""
from __future__ import annotations

import argparse
import logging
import shutil
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
logging.disable(logging.WARNING)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--apply", action="store_true", help="write changes (default is a dry run)")
    args = ap.parse_args()

    from app.domain.models import ExecutiveReport
    from app.domain.scoring.canonical_view import reconcile_report_scores
    from app.orchestration.orchestrator import orchestrator

    repo = orchestrator.repository
    if args.apply and not getattr(repo, "_use_postgres", False):
        src = Path(repo.db_path)
        backup = src.with_name(f"{src.name}.{datetime.now().strftime('%Y%m%d-%H%M%S')}.pre-canonical-scores.bak")
        shutil.copy2(src, backup)
        print(f"backup: {backup}")

    if getattr(repo, "_use_postgres", False):
        from sqlalchemy import text
        from app.db.connection import get_unified_engine

        with get_unified_engine(repo.database_url).connect() as conn:
            rows = conn.execute(text("SELECT analysis_id, score_overall, raw_report_json FROM audits WHERE raw_report_json IS NOT NULL")).mappings().all()
    else:
        import sqlite3

        with sqlite3.connect(repo.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT analysis_id, score_overall, raw_report_json FROM audits WHERE raw_report_json IS NOT NULL").fetchall()

    changed = skipped = failed = 0
    for row in rows:
        aid = row["analysis_id"]
        try:
            report = ExecutiveReport.model_validate_json(row["raw_report_json"])
        except Exception as exc:
            failed += 1
            print(f"  skip {aid}: unreadable report ({type(exc).__name__})")
            continue
        before = report.scores.overall_score if report.scores else None
        cs = reconcile_report_scores(report)
        after = cs["composite"]
        stored_col = row["score_overall"]
        if after is None or (before == after and stored_col == after):
            skipped += 1
            continue
        changed += 1
        print(f"  {aid}: column {stored_col} / report {before} -> {after} ({cs['grade']}, {cs['label']})")
        if args.apply:
            run = orchestrator.get_run(aid)
            if run is None:
                failed += 1
                print(f"    could not load run {aid}; not written")
                continue
            run.report = report
            repo.save_run(run, findings=report.findings)

    mode = "applied" if args.apply else "dry run"
    print(f"\n{mode}: {changed} run(s) to unify, {skipped} already canonical/unscored, {failed} failed")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
