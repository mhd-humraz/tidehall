#!/bin/sh
set -eu
case "${PGDATABASE:-}" in *_restore) ;; *) echo "Use an empty isolated database ending in _restore"; exit 1;; esac
pg_restore --exit-on-error --single-transaction --no-owner --no-acl -d "$PGDATABASE" "$1"
psql -v ON_ERROR_STOP=1 -c 'SELECT count(*) AS registrations FROM registration; SELECT count(*) AS tickets FROM ticket WHERE pdf IS NOT NULL; SELECT count(*) AS certificates FROM award WHERE pdf IS NOT NULL;'
