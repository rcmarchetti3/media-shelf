#!/usr/bin/env bash
# Throwaway copy of MediaShelf for testing a branch on the server, next to the
# live stack. Own project name (so its own database volume) and port 8094. The
# Cloudflare tunnel isn't part of compose, so nothing public points at it.
#   scripts/dev-stack.sh up     build and start (copies the live .env if missing)
#   scripts/dev-stack.sh seed   copy the live database into it (read-only on live)
#   scripts/dev-stack.sh down   stop it and delete its data
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
LIVE_DIR="$HOME/docker/media-shelf"
LIVE_PROJECT="media-shelf"
DEV_PROJECT="mediashelf-turntable"
DEV_PORT=8094
cd "$REPO"

dev() { WEB_PORT=$DEV_PORT docker compose -p "$DEV_PROJECT" "$@"; }

case "${1:-}" in
  up)
    if [ ! -f .env ]; then
      cp "$LIVE_DIR/.env" .env
      # Don't let the copy's hourly loop spend the model on recommendation refreshes
      echo "RECOMMENDATIONS_REFRESH_HOURS=100000" >> .env
    fi
    dev up -d --build
    echo "Dev stack on http://localhost:$DEV_PORT"
    ;;
  seed)
    # Start from an empty schema so tables this branch added don't survive the
    # live dump's older alembic_version (the migration would then fail on restart)
    dev exec -T db sh -c 'psql -q -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"'
    (cd "$LIVE_DIR" && docker compose -p "$LIVE_PROJECT" exec -T db \
      sh -c 'pg_dump --no-owner -U "$POSTGRES_USER" "$POSTGRES_DB"') \
      | dev exec -T db sh -c 'psql -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' >/dev/null
    dev restart api
    echo "Seeded from live and restarted api (migrations run on start)"
    ;;
  down)
    dev down -v
    ;;
  *)
    echo "usage: $0 up|seed|down" >&2
    exit 1
    ;;
esac
