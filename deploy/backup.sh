#!/usr/bin/env bash
# Daily backup for cron / a systemd timer:  0 3 * * *  /srv/webmodel/deploy/backup.sh /srv/backups/webmodel
# Keeps the last 14 archives. The vault key is not in the archive (see `webmodel backup --help`).
set -euo pipefail
DEST=${1:?usage: backup.sh DEST_DIR}
WEBMODEL=${WEBMODEL:-/srv/webmodel/venv/bin/webmodel}
export WM_DATA=${WM_DATA:-/srv/webmodel/data}
"$WEBMODEL" backup "$DEST"
ls -1t "$DEST"/webmodel-backup-*.tar.gz | tail -n +15 | xargs -r rm -f
