#!/usr/bin/env bash
# Back up the data that cannot be re-created (ADR-0039): human labels, models, vision metadata, the guide log.
# Needs rclone with an R2 remote named "closedsnow-r2" (see deploy/README.md). Disabled until you set that up.
set -euo pipefail
BUCKET="${CLOSEDSNOW_BACKUP_BUCKET:?set CLOSEDSNOW_BACKUP_BUCKET (an R2 bucket name)}"
DATA="${CLOSEDSNOW_DATA:-/srv/closedsnow}"
STAMP="$(date -u +%Y-%m-%dT%H-%M-%SZ)"
STAGE="$(mktemp -d)"; trap 'rm -rf "$STAGE"' EXIT
# SQLite: take a consistent copy with .backup, never copy a live database file.
[ -f "$DATA/vision/metadata.sqlite3" ] && sqlite3 "$DATA/vision/metadata.sqlite3" ".backup '$STAGE/metadata.sqlite3'"
GUIDE_DB="$(podman volume inspect closedsnow-guide-data --format '{{.Mountpoint}}' 2>/dev/null || true)/guide-log.sqlite3"
[ -f "$GUIDE_DB" ] && sqlite3 "$GUIDE_DB" ".backup '$STAGE/guide-log.sqlite3'"
tar -C "$DATA/vision" -czf "$STAGE/vision-labels-models.tar.gz" --ignore-failed-read labels models datasets 2>/dev/null || true
# Mountain notes (ADR-0029) are included once they exist.
[ -d "$DATA/notes" ] && tar -C "$DATA" -czf "$STAGE/notes.tar.gz" notes
rclone copy "$STAGE" "closedsnow-r2:$BUCKET/$STAMP" --s3-no-check-bucket
echo "backup $STAMP done"
