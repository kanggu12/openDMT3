#!/bin/bash
# The game's results while the database goes away and the game server is killed (tests/e2e/db/crash.py), on each
# server database in turn: 200 results, one every quarter of a second, kept through the game server's own path with
# its spool. The database is stopped after 8 seconds (its files on a volume: it comes back with them) and started
# again 22 seconds later; while it is away, after 18 seconds, the sender is killed (SIGKILL: no goodbye, the spool's
# file as the crash left it) and a new one goes on from the next result, taking the spool the first left. In the end
# every result sent must be in the database exactly once, and the spool empty. OUT/crash-<backend>/ keeps each run's
# lines; OUT/crash.txt the numbers of all.
#
#   tests/e2e/db/crash.sh OUT [BACKEND...]          (default: postgresql mysql mariadb)
set -u
OUT=$(realpath -m "${1:?usage: crash.sh OUT [BACKEND...]}")
shift
BACKENDS=${*:-postgresql mysql mariadb}
REPO=${OPENDMT3_REPO:-$(cd "$(dirname "$0")/../../.." && pwd)}
PYTHON=python:3.12-slim-bookworm
# The libraries the image carries, with the drivers (as tests/e2e/db/run.sh).
LIBRARIES="starlette==0.47.3 jinja2==3.1.6 uvicorn==0.35.0 python-multipart==0.0.20 pillow==11.3.0 httpx==0.28.1
pg8000==1.31.5 scramp==1.4.17 asn1crypto==1.5.1 python-dateutil==2.9.0.post0 six==1.17.0 PyMySQL==1.2.3
cryptography==50.0.2 cffi==2.1.1 pycparser==2.23 redis==8.1.0"
NAME=${OPENDMT3_E2E_NAME:-odt3-db}-crash-$$
NET=$NAME-net
# A made-up password for databases that live as long as the run.
PASSWORD=made-up-$$
cleanup() {
  for c in "$NAME-db" "$NAME-load"; do docker rm -f -v "$c" >/dev/null 2>&1; done
  docker volume rm "$NAME-dbdata" >/dev/null 2>&1
  docker network rm "$NET" >/dev/null 2>&1
}
trap cleanup EXIT
mkdir -p "$OUT" && chmod 777 "$OUT"
docker network create "$NET" >/dev/null || { echo "FAIL: no network"; exit 2; }
docker run -d --name "$NAME-load" --network "$NET" --cpus 2 --memory 2g -e PYTHONDONTWRITEBYTECODE=1 \
  -v "$REPO:/src:ro" -v "$OUT:/out" -w /src "$PYTHON" sleep infinity >/dev/null || exit 2
# shellcheck disable=SC2086
docker exec "$NAME-load" pip install -q --no-cache-dir --root-user-action=ignore --disable-pip-version-check \
  $LIBRARIES || { echo "FAIL: the libraries did not install"; exit 2; }
status=0
: > "$OUT/crash.txt"
for backend in $BACKENDS; do
  docker rm -f -v "$NAME-db" >/dev/null 2>&1
  docker volume rm "$NAME-dbdata" >/dev/null 2>&1
  case $backend in
    postgresql)
      docker run -d --name "$NAME-db" --network "$NET" --cpus 2 --memory 1g \
        -v "$NAME-dbdata:/var/lib/postgresql/data" -e POSTGRES_USER=odt3 -e POSTGRES_PASSWORD="$PASSWORD" \
        -e POSTGRES_DB=odt3 postgres:17 >/dev/null || exit 2
      address="postgresql://odt3:$PASSWORD@$NAME-db:5432/odt3" ;;
    mysql|mariadb)
      image=mysql:8.4
      [ "$backend" = mariadb ] && image=mariadb:11.8
      docker run -d --name "$NAME-db" --network "$NET" --cpus 2 --memory 1500m -v "$NAME-dbdata:/var/lib/mysql" \
        -e MYSQL_ROOT_PASSWORD="$PASSWORD" -e MARIADB_ROOT_PASSWORD="$PASSWORD" -e MYSQL_DATABASE=odt3 \
        -e MARIADB_DATABASE=odt3 "$image" >/dev/null || exit 2
      address="$backend://root:$PASSWORD@$NAME-db:3306/odt3" ;;
    *) echo "FAIL: no backend named $backend"; exit 2 ;;
  esac
  data=/out/crash-$backend
  docker exec "$NAME-load" sh -c "rm -rf $data && mkdir -p $data"
  # The database answering first (its first start makes its files), two minutes at most.
  docker exec -e ADDRESS="$address" "$NAME-load" python -c "
import os, time
from opendmt3.server.db import config, servers
from opendmt3.server import db
end = time.monotonic() + 120
while True:
    try:
        c = config.parse(os.environ['ADDRESS'])
        d = servers.Database(c, db.dialect_for(c.kind))
        d.connect('site').close()
        d.close()
        break
    except Exception as e:
        if time.monotonic() > end:
            raise SystemExit('FAIL: the database never answered: %s' % e)
        time.sleep(1)
" || { status=1; continue; }
  echo "== $backend" | tee -a "$OUT/crash.txt"
  docker exec -d "$NAME-load" sh -c "python tests/e2e/db/crash.py send $data '$address' 1 200 0.25 \
    > $data/send1.txt 2>&1"
  sleep 8
  docker stop -t 10 "$NAME-db" >/dev/null
  echo "the database stopped" >> "$OUT/crash-$backend/events.txt"
  sleep 10
  # The sender killed while the database is away: exactly that process, by its number.
  docker exec "$NAME-load" sh -c "kill -9 \$(cat $data/pid)"
  echo "the sender killed after $(grep -vc start "$OUT/crash-$backend/sent.txt") results" \
    >> "$OUT/crash-$backend/events.txt"
  # From past the last result begun (one in flight at the kill is never sent twice: a cabinet sends a result once).
  next=$(( $(tail -1 "$OUT/crash-$backend/sent.txt" | cut -d' ' -f1) + 1 ))
  sleep 2
  # A new sender goes on from the next result while the database is still away (into the spool the first left).
  docker exec -d "$NAME-load" sh -c "python tests/e2e/db/crash.py send $data '$address' $next 200 0.25 \
    > $data/send2.txt 2>&1"
  sleep 10
  docker start "$NAME-db" >/dev/null
  echo "the database started" >> "$OUT/crash-$backend/events.txt"
  # The second sender ends once its results are sent and the spool written back (two minutes at most past them).
  for _ in $(seq 1 240); do
    grep -q "done" "$OUT/crash-$backend/send2.txt" 2>/dev/null && break
    sleep 1
  done
  timeout 300 docker exec "$NAME-load" python tests/e2e/db/crash.py count "$data" "$address" 200 \
    | tee -a "$OUT/crash.txt" || status=1
done
exit $status
