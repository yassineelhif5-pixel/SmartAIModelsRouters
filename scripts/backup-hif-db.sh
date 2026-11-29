#!/usr/bin/env bash
# Consistent online backup of the HIF SQLite database (sessions, memory, usage, spend guard).
# Usage: scripts/backup-hif-db.sh [database] [backup-dir] [days-to-keep]
#   Local install:  scripts/backup-hif-db.sh ~/.local/share/HIF/hif.sqlite3 ~/hif-backups 14
#   Docker compose: docker compose exec hif python -c "import sqlite3; s=sqlite3.connect('/data/hif.sqlite3'); d=sqlite3.connect('/data/backup.sqlite3'); s.backup(d)"
#                   then docker compose cp hif:/data/backup.sqlite3 ./hif-$(date +%F).sqlite3
# Restore: stop HIF, copy the backup over the database file, start HIF again.
set -euo pipefail
db="${1:-${XDG_DATA_HOME:-$HOME/.local/share}/HIF/hif.sqlite3}"
dir="${2:-$HOME/hif-backups}"
keep="${3:-14}"
mkdir -p "$dir"
target="$dir/hif-$(date -u +%Y%m%dT%H%M%SZ).sqlite3"
python3 - "$db" "$target" <<'PY'
import sqlite3, sys
source, target = sqlite3.connect(sys.argv[1]), sqlite3.connect(sys.argv[2])
with target:
    source.backup(target)
ok = target.execute("PRAGMA integrity_check").fetchone()[0]
source.close(); target.close()
if ok != "ok":
    sys.exit(f"Backup integrity check failed: {ok}")
PY
find "$dir" -name 'hif-*.sqlite3' -mtime "+$keep" -delete
echo "Backup written: $target"
