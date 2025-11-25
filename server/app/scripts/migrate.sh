#!/usr/bin/env bash
set -euo pipefail
DIR="$(dirname "$0")/../supabase/migrations"
for f in $(ls "$DIR" | sort); do
  echo "Applying $f …" >&2
  psql "$DATABASE_TRANSACTION_DSN" -f "$DIR/$f"
done