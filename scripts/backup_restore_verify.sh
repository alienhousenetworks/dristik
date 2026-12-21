#!/usr/bin/env bash
# Backup & restore verification for every Dristik database.
#
#   scripts/backup_restore_verify.sh [DATA_DIR] [BACKUP_DIR]
#
# SQLite mode (default): Dristik keeps one SQLite file per store (projects, audits, GEO, enterprise,
# AEO, authority, ...). Every *.db / *.sqlite3 file in DATA_DIR is copied with the online backup API
# (safe while the app runs, WAL included), then each copy is restored to a scratch file and checked
# with PRAGMA integrity_check. The run fails if any file fails.
#
# PostgreSQL mode (DATABASE_URL=postgresql...): pg_dump -Fc of the whole database (every sq_* schema),
# then pg_restore --list must read the archive back. Restoring into a scratch database is done with
# RESTORE_VERIFY_URL=postgresql://.../scratch (it is dropped and recreated: never point it at production).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DATA_DIR="${1:-${DATA_DIR:-$ROOT/backend/data}}"
BACKUP_DIR="${2:-${BACKUP_DIR:-/tmp/dristik_backups}}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DEST="$BACKUP_DIR/$STAMP"
mkdir -p "$DEST"

if [[ "${DATABASE_URL:-}" == postgres* ]]; then
  PG_URL="${DATABASE_URL/postgresql+psycopg:/postgresql:}"
  OUT="$DEST/dristik.pgdump"
  pg_dump --format=custom --no-owner --dbname="$PG_URL" --file="$OUT"
  TABLES=$(pg_restore --list "$OUT" | grep -c " TABLE " || true)
  [[ "$TABLES" -gt 0 ]] || { echo "pg_dump archive has no tables: FAILED" >&2; exit 2; }
  if [[ -n "${RESTORE_VERIFY_URL:-}" ]]; then
    pg_restore --clean --if-exists --no-owner --dbname="$RESTORE_VERIFY_URL" "$OUT"
    echo "Restored into scratch database."
  fi
  echo "PostgreSQL backup PASSED ($TABLES tables) -> $OUT"
  exit 0
fi

[[ -d "$DATA_DIR" ]] || { echo "Data directory not found: $DATA_DIR" >&2; exit 1; }
shopt -s nullglob
FILES=("$DATA_DIR"/*.db "$DATA_DIR"/*.sqlite3)
[[ ${#FILES[@]} -gt 0 ]] || { echo "No SQLite databases in $DATA_DIR" >&2; exit 1; }

python3 - "$DEST" "${FILES[@]}" <<'PY'
import os, sqlite3, sys, tempfile

dest, files = sys.argv[1], sys.argv[2:]
failed = 0
for src_path in files:
    name = os.path.basename(src_path)
    out = os.path.join(dest, name)
    try:
        src = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True)
        dst = sqlite3.connect(out)
        with dst:
            src.backup(dst)
        src.close(); dst.close()
        fd, scratch = tempfile.mkstemp(suffix=".db"); os.close(fd)
        r, s = sqlite3.connect(out), sqlite3.connect(scratch)
        with s:
            r.backup(s)
        r.close()
        ok = s.execute("PRAGMA integrity_check").fetchone()[0]
        tables = s.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
        s.close(); os.remove(scratch)
        status = "ok" if ok == "ok" else f"FAILED ({ok})"
    except Exception as exc:
        status, tables = f"FAILED ({type(exc).__name__}: {exc})", 0
    failed += status != "ok"
    print(f"{status:>6}  {tables:>4} tables  {name}")
print(f"{len(files) - failed}/{len(files)} databases backed up and verified -> {dest}")
sys.exit(2 if failed else 0)
PY
