#!/bin/sh
# Web container startup: wait for Postgres, apply migrations, ensure cache table, exec CMD.
# The db service is not published to the host; only web (Gunicorn) and frontend (Nginx) are.
# Station CSV import is intentional and manual — nothing network-fetches data on boot.
set -eu

if [ "${WAIT_FOR_DB:-1}" = "1" ]; then
  echo "Waiting for PostgreSQL..."
  until python - <<'PY'
import os, sys, time
import psycopg
dsn = (
    f"host={os.environ.get('POSTGRES_HOST','db')} "
    f"port={os.environ.get('POSTGRES_PORT','5432')} "
    f"dbname={os.environ.get('POSTGRES_DB','fuelroute')} "
    f"user={os.environ.get('POSTGRES_USER','fuelroute')} "
    f"password={os.environ.get('POSTGRES_PASSWORD','fuelroute')}"
)
for i in range(60):
    try:
        with psycopg.connect(dsn, connect_timeout=3):
            sys.exit(0)
    except Exception:
        time.sleep(1)
sys.exit(1)
PY
  do
    sleep 1
  done
fi

python manage.py migrate --noinput
python manage.py createcachetable
exec "$@"