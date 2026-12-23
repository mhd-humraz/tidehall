#!/bin/sh
set -eu
umask 077
: "${PGDATABASE:?set PGDATABASE}"
: "${BACKUP_DIR:?set an encrypted destination}"
dest="$BACKUP_DIR/tidehall-$(date -u +%Y%m%dT%H%M%SZ).dump"
pg_dump -Fc --no-owner -f "$dest.partial"
pg_restore --list "$dest.partial" >/dev/null
mv "$dest.partial" "$dest"
