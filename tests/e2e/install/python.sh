#!/bin/bash
# The With Python install as docs/server.md gives it, on the oldest Python the guide names (3.10) and on the newest one
# the libraries are pinned for (3.13), each in a clean official image, as on a PC of its own: the guide's own pip line,
# read from the guide (what a reader types, never a copy of it here), then the server's first start on SQLite (its
# site's health, its first-run line, its stop by SIGTERM with exit 0), then its start on a PostgreSQL 17 beside it
# (pg8000: its tables made there, its health, the same stop). Before, pg8000 1.31.6 asked for a scramp that needs
# Python 3.11, and the guide's line failed on 3.10.
# Each step says PASS or FAIL; the exit code is the number that failed.
#
#   tests/e2e/install/python.sh OUT_DIR
#
# OPENDMT3_E2E_NAME names the containers and their network (two runs at once name their own).
set -u
REPO=$(cd "$(dirname "$0")/../../.." && pwd)

if [ "${1:-}" = "--inside" ]; then
  # ---- in each Python's container (this same file, called by the part below): the guide's steps, one by one.
  failed=0
  step() { if [ "$2" = 0 ]; then echo "PASS $IMAGE: $1"; else echo "FAIL $IMAGE: $1"; failed=$((failed + 1)); fi; }
  # A PC of its own, not a container to the server: the first-run line is said, and the stop is the command's own.
  rm -f /.dockerenv
  # The copy of the repository the guide starts from: the package and its licence (what the server reads).
  mkdir -p /work/openDMT3 && cp -r /src/opendmt3 /src/LICENSE /work/openDMT3/ && cd /work/openDMT3 || exit 9
  python3 -m venv .venv
  # The guide's line as a reader types it, in a shell.
  sh -c "$PIPLINE" > /out/pip.txt 2>&1
  r=$?
  # What it installed of the database drivers, said with the step.
  drivers=$(.venv/bin/pip list 2>/dev/null | grep -iE "^(pg8000|scramp) " | tr -s " " | paste -sd "," - \
    | sed "s/,/, /g")
  step "the guide's pip line installs on $(.venv/bin/python --version 2>&1) (${drivers:-nothing})" $r
  if [ $r != 0 ]; then
    # Why, from pip's own words; the steps after it have nothing to run.
    grep -E "ERROR|requires a different Python" /out/pip.txt | head -n 3
    echo "FAIL $IMAGE: the server's starts: not run, nothing installed"
    exit $((failed + 1))
  fi
  # Until the site answers its health check (two minutes at most), or the server has ended.
  up() {
    for _ in $(seq 1 240); do
      .venv/bin/python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:4730/health', timeout=2)" \
        2>/dev/null && return 0
      kill -0 "$1" 2>/dev/null || return 1
      sleep 0.5
    done
    return 1
  }
  # The stop a service manager asks for: SIGTERM, then the exit code and the log's words.
  stop() {
    kill -TERM "$1"
    wait "$1"
    code=$?
    [ $code = 0 ] && grep -q "stopping: asked by the system (SIGTERM)" "$2" && ! grep -q Traceback "$2"
  }
  # The guide's start, on a new data folder: SQLite's file.
  .venv/bin/python -m opendmt3.server --data data --host 0.0.0.0 > /out/sqlite.txt 2>&1 &
  pid=$!
  up $pid && [ -f data/openDMT3.sqlite ] && grep -q "First start: open http" /out/sqlite.txt
  step "the first start on SQLite answers, with its first-run line" $?
  stop $pid /out/sqlite.txt
  step "SIGTERM stops it cleanly (exit $code)" $?
  # The same start on a database server: the PostgreSQL beside it, through pg8000 (its password apart, as the guide's
  # settings take it).
  OPENDMT3_DB_PASSWORD=$PW .venv/bin/python -m opendmt3.server --data data-pg --host 0.0.0.0 \
    --database "postgresql://odt3@$PG:5432/odt3" > /out/postgresql.txt 2>&1 &
  pid=$!
  # Its tables there, counted through the driver it installed.
  up $pid && .venv/bin/python -c "
import os, pg8000.dbapi
connection = pg8000.dbapi.connect(user='odt3', password=os.environ['PW'], host=os.environ['PG'], database='odt3')
cursor = connection.cursor()
cursor.execute('SELECT COUNT(*) FROM accounts')
print('accounts on the server: %d' % cursor.fetchone()[0])
" > /out/postgresql-tables.txt 2>&1
  step "the start on PostgreSQL 17 through pg8000 answers, its tables made there ($(cat /out/postgresql-tables.txt))" $?
  stop $pid /out/postgresql.txt
  step "SIGTERM stops it cleanly (exit $code)" $?
  exit $failed
fi

# ---- the run: a PostgreSQL 17, then each Python's container beside it on a network of their own.
OUT=$(realpath -m "${1:?usage: tests/e2e/install/python.sh OUT_DIR}")
NAME=${OPENDMT3_E2E_NAME:-odt3-python}-$$
NET=$NAME-net
# A made-up password for a database that lives as long as the run.
PASSWORD=made-up-$$
# The oldest Python the guide names, and the newest the pinned libraries carry wheels for.
PYTHONS="python:3.10-slim python:3.13-slim"
POSTGRES=postgres:17
# The guide's pip line, its continued lines joined: the reader's command, word for word.
PIPLINE=$(awk '/^\.venv\/bin\/pip install /{on=1} on{print; if ($0 !~ /\\$/) exit}' "$REPO/docs/server.md" \
  | sed 's/\\$//' | tr '\n' ' ')
[ -n "$PIPLINE" ] || { echo "FAIL docs/server.md: no .venv/bin/pip install line under With Python"; exit 1; }
rm -rf "$OUT" && mkdir -p "$OUT"
cleanup() {
  for image in $PYTHONS; do docker rm -f -v "$NAME-${image#python:}" >/dev/null 2>&1; done
  docker rm -f -v "$NAME-pg" >/dev/null 2>&1
  docker network rm "$NET" >/dev/null 2>&1
}
trap cleanup EXIT
docker network create "$NET" >/dev/null || { echo "FAIL no network"; exit 1; }
# Its data in memory, 2 processors.
docker run -d --name "$NAME-pg" --network "$NET" --cpus 2 --memory 1g --tmpfs /var/lib/postgresql/data:size=1g \
  -e POSTGRES_USER=odt3 -e POSTGRES_PASSWORD="$PASSWORD" -e POSTGRES_DB=odt3 "$POSTGRES" >/dev/null \
  || { echo "FAIL $POSTGRES did not start"; exit 1; }
failed=0
for image in $PYTHONS; do
  c=$NAME-${image#python:}
  mkdir -p "$OUT/${image#python:}"
  # The package read only, this file to run inside, the output folder; the PostgreSQL by its name on the network.
  docker run -d --name "$c" --network "$NET" --cpus 2 --memory 2g -e IMAGE="$image" -e PIPLINE="$PIPLINE" \
    -e PG="$NAME-pg" -e PW="$PASSWORD" -v "$REPO/opendmt3:/src/opendmt3:ro" -v "$REPO/LICENSE:/src/LICENSE:ro" \
    -v "$REPO/tests/e2e/install/python.sh:/e2e/python.sh:ro" -v "$OUT/${image#python:}:/out" \
    "$image" sleep infinity >/dev/null || { echo "FAIL $image did not start"; failed=$((failed + 1)); continue; }
  docker exec "$c" bash /e2e/python.sh --inside
  failed=$((failed + $?))
done
echo "failed: $failed"
exit $failed
