#!/bin/sh
set -eu
psql -v ON_ERROR_STOP=1 -f /migration.sql
psql -v ON_ERROR_STOP=1 -v writer="$WRITER" <<'SQL'
SELECT format('GRANT SELECT, INSERT, DELETE ON thermostat_address_events TO %I', :'writer') \gexec
SELECT format('GRANT SELECT, INSERT, UPDATE ON thermostat_address_status TO %I', :'writer') \gexec
SQL

sh /prepare-readings-maintainer.sh
