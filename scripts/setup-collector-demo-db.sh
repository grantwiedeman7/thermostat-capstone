#!/usr/bin/env bash
# Prepares the collector demo's database for this repo's Grafana dashboards.
# Creates the read-only grafana_reader login, the outdoor_temps table, and the
# recovery_events view. Safe to run more than once.
#
# Usage (from the repo root, with the collector demo running):
#   bash scripts/setup-collector-demo-db.sh /path/to/thermostat-capstone-collector-demo
set -euo pipefail

DEMO_DIR="${1:?Usage: bash scripts/setup-collector-demo-db.sh /path/to/thermostat-capstone-collector-demo}"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
COMPOSE_DIR="$REPO/databases & schema/dummy_data/dummyDB-compose"

[ -f "$DEMO_DIR/compose.yaml" ] || { echo "No compose.yaml in $DEMO_DIR. Point this at the collector demo folder."; exit 1; }
[ -f "$COMPOSE_DIR/.env" ] || { echo "Missing $COMPOSE_DIR/.env (copy .env.example first)."; exit 1; }

PW="$(grep -E '^DEMO_GRAFANA_DB_PASSWORD=' "$COMPOSE_DIR/.env" | tail -1 | cut -d= -f2-)"
if [ -z "$PW" ] || [ "$PW" = "replace_with_a_demo_reader_password" ]; then
  echo "Set DEMO_GRAFANA_DB_PASSWORD in $COMPOSE_DIR/.env first."; exit 1
fi

demo_psql() {
  (cd "$DEMO_DIR" && docker compose exec -T db sh -c \
    'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" "$@"' psql "$@")
}

echo "1/3 Creating or updating the grafana_reader login..."
demo_psql -v pw="$PW" <<'SQL'
SELECT format('CREATE ROLE grafana_reader LOGIN PASSWORD %L', :'pw')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'grafana_reader') \gexec
SELECT format('ALTER ROLE grafana_reader LOGIN PASSWORD %L', :'pw') \gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO grafana_reader', current_database()) \gexec
GRANT USAGE ON SCHEMA public TO grafana_reader;
SQL

echo "2/3 Creating outdoor_temps and recovery_events..."
demo_psql < "$COMPOSE_DIR/init/03-outdoor-and-efficiency.sql"

echo "3/3 Granting read access to all tables..."
demo_psql -c "GRANT SELECT ON ALL TABLES IN SCHEMA public TO grafana_reader;"

echo "Done. Restart Grafana if it was already running:"
echo "  cd \"$COMPOSE_DIR\" && docker compose up -d"
