#!/bin/bash
# One container (D-117): Postgres, then the API and the worker (as pwuser, on the virtual screen and sound card of
# entrypoint.sh), then nginx for the UI. If any of them stops, the container stops (Docker's restart policy restarts it).
set -euo pipefail
: "${POSTGRES_PASSWORD:?POSTGRES_PASSWORD must be set (env file)}"

PG=$(ls -d /usr/lib/postgresql/*/bin | sort -V | tail -1)
DATA=/var/lib/postgresql/data
mkdir -p "$DATA" /run/postgresql
chown -R postgres:postgres "$DATA" /run/postgresql
chmod 700 "$DATA"

if [ ! -s "$DATA/PG_VERSION" ]; then  # first start on an empty volume: a new database
  pw=$(mktemp) && printf '%s' "$POSTGRES_PASSWORD" > "$pw" && chown postgres "$pw" && chmod 600 "$pw"
  # UTF8: the default here would be SQL_ASCII, and the migrations hold non-ASCII text
  runuser -u postgres -- "$PG/initdb" -D "$DATA" --encoding=UTF8 --locale=C.UTF-8 --auth=scram-sha-256 --username=postgres --pwfile="$pw" >/dev/null
  rm -f "$pw"
  fresh=1
fi
runuser -u postgres -- "$PG/pg_ctl" -D "$DATA" -o "-c listen_addresses=127.0.0.1" -l /tmp/postgres.log -w start >/dev/null
if [ -n "${fresh:-}" ]; then
  # CREATEDB: the test suite makes its own database per run (D-98). Password via a psql variable, so quotes are safe.
  echo "CREATE ROLE monitor LOGIN CREATEDB PASSWORD :'pw'; CREATE DATABASE monitor OWNER monitor;" |
    PGPASSWORD="$POSTGRES_PASSWORD" "$PG/psql" -h 127.0.0.1 -U postgres -q -v ON_ERROR_STOP=1 -v pw="$POSTGRES_PASSWORD"
  echo "start.sh: new database created"
fi

# Always this container's own database, whatever DATABASE_URL the env file has (tables are made on first connect).
DATABASE_URL="postgresql://monitor:$(python -c 'import os, urllib.parse; print(urllib.parse.quote(os.environ["POSTGRES_PASSWORD"], safe=""))')@127.0.0.1:5432/monitor"
export DATABASE_URL HOME=/home/pwuser

stop() {
  kill -TERM $(jobs -p) 2>/dev/null || true
  wait || true
  runuser -u postgres -- "$PG/pg_ctl" -D "$DATA" -m fast stop >/dev/null || true
}
trap stop TERM INT

# --proxy-headers: the client address is the one nginx saw, never 127.0.0.1 (see nginx.conf).
runuser -u pwuser -- /app/entrypoint.sh bash -c '
  cd /app
  uvicorn api.app:app --host 0.0.0.0 --port 5000 --proxy-headers --forwarded-allow-ips 127.0.0.1 &
  python -m monitor.worker &
  wait -n' &
nginx -g 'daemon off;' &
echo "start.sh: UI on :3000, API on :5000"

set +e
wait -n
code=$?
echo "start.sh: a process stopped (exit $code): stopping the container"
stop
exit "$code"
