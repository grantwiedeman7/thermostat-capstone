# Database initialization scripts

- [02-writer.sh](02-writer.sh) runs once when PostgreSQL initializes a new `pgdata` volume. It connects as the configured database owner, creates the collector writer role if it is absent, and grants database connection, schema usage, and the required permissions on the four core thermostat tables.
- [README.md](README.md) describes this folder.

Compose mounts the script as `/docker-entrypoint-initdb.d/02-writer.sh`, after the three SQL files in [database](../README.md). This initialization does not rerun for an existing data volume. Address-table grants are applied separately by the Compose `address-migrate` service. Credentials come from the environment.
