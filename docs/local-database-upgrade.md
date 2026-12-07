# Upgrade an existing local database volume

Fresh Compose volumes initialize PostgreSQL as `station_pulse`. To keep the telemetry in an existing default local volume, rename its database and login in place. Close the API and any open database sessions first. Run the following from the repository while the existing database container is running.

```sh
docker compose exec -T db psql -U fleetpulse -d postgres -v ON_ERROR_STOP=1 -c "CREATE ROLE station_pulse_migration LOGIN SUPERUSER"
docker compose exec -T db psql -U station_pulse_migration -d postgres -v ON_ERROR_STOP=1 -c "ALTER ROLE fleetpulse RENAME TO station_pulse; ALTER ROLE station_pulse PASSWORD 'station_pulse'"
docker compose exec -T db psql -U station_pulse_migration -d postgres -v ON_ERROR_STOP=1 -c "ALTER DATABASE fleetpulse RENAME TO station_pulse"
docker compose exec -T db psql -U station_pulse -d postgres -v ON_ERROR_STOP=1 -c "DROP ROLE station_pulse_migration"
```

Update `POSTGRES_DB`, `POSTGRES_USER`, and `POSTGRES_PASSWORD` in `.env` to `station_pulse`, then run `docker compose up -d --wait` and restart the API. PostgreSQL retains the existing rows and ownership. Experiment database names are independent of the default database name.

To check the migrated volume, open `make psql` and run `select current_user, current_database();`. Both values should read `station_pulse`.
