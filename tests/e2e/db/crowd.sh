#!/bin/bash
# The crowd on each database (tests/e2e/load/cabinets.py: 64 cabinets, a bad one, 20 visitors on the site and a
# greedy program, on a made-up history of 300,000 plays), one after another so each has the same machine: SQLite (the
# data folder's file, as before), then PostgreSQL, MySQL and MariaDB, each in a container of its own beside the
# load's (2 processors each), the history copied there by the server's own start. Each run's lines go to
# OUT/crowd-<backend>.txt, and the summary of all of them to OUT/crowd.txt.
#
#   tests/e2e/db/crowd.sh OUT [MINUTES] [BACKEND...]      (default: 10 minutes; sqlite postgresql mysql mariadb)
#   a BACKEND may name its image: mariadb=mariadb:10.6 (default postgres:17, mysql:8.4, mariadb:11.8), and a server
#   BACKEND ending +split runs the server as its three services apart (postgresql+split: cabinets.py --split); +cache
#   gives the server a cache the run starts beside it (OPENDMT3_CACHE_IMAGE, default valkey/valkey:8.1.12; its
#   password apart), whose hits and misses the run's summary says (postgresql+split+cache)
set -u
OUT=$(realpath -m "${1:?usage: crowd.sh OUT [MINUTES] [BACKEND...]}")
MINUTES=${2:-10}
shift 2 2>/dev/null || shift $#
BACKENDS=${*:-sqlite postgresql mysql mariadb}
REPO=${OPENDMT3_REPO:-$(cd "$(dirname "$0")/../../.." && pwd)}
PYTHON=python:3.12-slim-bookworm
# The libraries the image carries, with the drivers (as tests/e2e/db/run.sh).
LIBRARIES="starlette==0.47.3 jinja2==3.1.6 uvicorn==0.35.0 python-multipart==0.0.20 pillow==11.3.0 httpx==0.28.1
pg8000==1.31.5 scramp==1.4.17 asn1crypto==1.5.1 python-dateutil==2.9.0.post0 six==1.17.0 PyMySQL==1.2.3
cryptography==50.0.2 cffi==2.1.1 pycparser==2.23 redis==8.1.0"
NAME=${OPENDMT3_E2E_NAME:-odt3-db}-crowd-$$
NET=$NAME-net
# A made-up password for databases that live as long as the run.
PASSWORD=made-up-$$
CACHE_IMAGE=${OPENDMT3_CACHE_IMAGE:-valkey/valkey:8.1.12}
cleanup() {
  for c in "$NAME-db" "$NAME-load" "$NAME-cache"; do docker rm -f -v "$c" >/dev/null 2>&1; done
  docker network rm "$NET" >/dev/null 2>&1
}
trap cleanup EXIT
mkdir -p "$OUT" && chmod 777 "$OUT"
docker network create "$NET" >/dev/null || { echo "FAIL: no network"; exit 2; }
docker run -d --name "$NAME-load" --network "$NET" --cpus 2 --memory 3g -e PYTHONDONTWRITEBYTECODE=1 \
  -v "$REPO:/src:ro" -v "$OUT:/out" -w /src "$PYTHON" sleep infinity >/dev/null || exit 2
# shellcheck disable=SC2086
docker exec "$NAME-load" pip install -q --no-cache-dir --root-user-action=ignore --disable-pip-version-check \
  $LIBRARIES || { echo "FAIL: the libraries did not install"; exit 2; }
status=0
: > "$OUT/crowd.txt"
for spec in $BACKENDS; do
  # The backend, and the image it names after = (or its own default); the run's files named after both. +split: the
  # server's three services apart on it.
  split=""
  cache=""
  case $spec in *+cache*) cache=yes; spec=${spec//+cache/}; esac
  case $spec in *+split*) split=--split; spec=${spec//+split/}; esac
  backend=${spec%%=*}
  given=""
  [ "$spec" != "$backend" ] && given=${spec#*=}
  label=${spec//[:=\/]/-}${split:+-split}${cache:+-cache}
  address=""
  docker rm -f -v "$NAME-db" "$NAME-cache" >/dev/null 2>&1
  # The cache, when asked for: a fresh one for the run, nothing saved; the server told of it through the environment.
  cached=()
  if [ -n "$cache" ]; then
    server=redis-server
    case $CACHE_IMAGE in valkey/*) server=valkey-server ;; esac
    docker run -d --name "$NAME-cache" --network "$NET" --cpus 1 --memory 256m "$CACHE_IMAGE" "$server" \
      --requirepass "$PASSWORD" --save "" --appendonly no >/dev/null || exit 2
    cached=(-e OPENDMT3_CACHE="redis://$NAME-cache:6379/0" -e OPENDMT3_CACHE_PASSWORD="$PASSWORD")
  fi
  case $backend in
    sqlite) ;;
    postgresql)
      image=${given:-postgres:17}
      # From 18 the image keeps its data under /var/lib/postgresql/MAJOR/docker (init.sh's pg_mount).
      mount=/var/lib/postgresql/data
      [ "$(docker image inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$image" | sed -n 's/^PGDATA=//p')" \
        != /var/lib/postgresql/data ] && mount=/var/lib/postgresql
      docker run -d --name "$NAME-db" --network "$NET" --cpus 2 --memory 1g --tmpfs "$mount:size=3g" \
        -e POSTGRES_USER=odt3 -e POSTGRES_PASSWORD="$PASSWORD" -e POSTGRES_DB=odt3 "$image" >/dev/null || exit 2
      address="postgresql://odt3:$PASSWORD@$NAME-db:5432/odt3" ;;
    mysql|mariadb)
      image=${given:-mysql:8.4}
      [ "$backend" = mariadb ] && image=${given:-mariadb:11.8}
      docker run -d --name "$NAME-db" --network "$NET" --cpus 2 --memory 1500m --tmpfs /var/lib/mysql:size=3g \
        -e MYSQL_ROOT_PASSWORD="$PASSWORD" -e MARIADB_ROOT_PASSWORD="$PASSWORD" -e MYSQL_DATABASE=odt3 \
        -e MARIADB_DATABASE=odt3 "$image" >/dev/null || exit 2
      address="$backend://root:$PASSWORD@$NAME-db:3306/odt3" ;;
    *) echo "FAIL: no backend named $backend"; exit 2 ;;
  esac
  if [ -n "$address" ]; then
    # Asked until it answers (its first start makes its files), two minutes at most.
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
  fi
  # Named as its files are (postgresql-split for the services apart).
  echo "== $label: $MINUTES minutes" | tee -a "$OUT/crowd.txt"
  timeout $(( MINUTES * 60 + 1200 )) docker exec "${cached[@]}" "$NAME-load" python tests/e2e/load/cabinets.py \
    --cabinets 64 \
    --minutes "$MINUTES" --sample 60 --plays 300000 --site 20 ${address:+--database "$address"} $split \
    --keep-log "/out/server-$label.log" \
    > "$OUT/crowd-$label.txt" 2>&1 || status=1
  # The run's own summary: its last lines (the counts, the site's, the program's, its problems, PASS or FAIL).
  grep -E "cabinets, |^site, |calls: |problem: |^PASS|^FAIL" "$OUT/crowd-$label.txt" | tee -a "$OUT/crowd.txt"
  if [ -n "$cache" ]; then
    # What the services asked of the cache over the run: its keys found and not found.
    docker exec "$NAME-cache" "${server/server/cli}" -a "$PASSWORD" --no-auth-warning info stats \
      | grep -E "^keyspace_(hits|misses):" | tr -d '\r' | paste -sd " " - | sed 's/^/cache: /' | tee -a "$OUT/crowd.txt"
  fi
done
exit $status
