#!/bin/bash
# The server's three services apart (DESIGN 11) started at the same moment on an empty database server, round after
# round: the server's image built from this tree, a database in a container of its own (its data in memory), and the
# game, site and admin services each a container of the image (2 processors each, --role by OPENDMT3_ROLE) on one data
# volume, all started at once. A round passes when every service is ready (its operations port's /health/ready) with no
# traceback in its log, the database is at this version, made once, and every service's row of presence is there.
# Each round's seconds to ready by service go to OUT/race.txt with the rounds' median and slowest. With a cache named,
# a Valkey or Redis of that image starts with the database each round (its password apart), and every service must also
# say it answers (its metrics' opendmt3_cache_up 1).
#
#   tests/e2e/split/race.sh OUT [ROUNDS] [BACKEND]       (default: 5 rounds on postgresql; or mariadb)
#   OPENDMT3_DB_IMAGES=oldest|newest|latest              the database's release, as tests/e2e/db/run.sh names them
#                                                        (PostgreSQL 13, 17 or 19.0; MariaDB 10.6, 11.8 or 12.3.3)
#   OPENDMT3_CACHE_IMAGE=valkey/valkey:8.1.12            a cache beside them (none by default)
set -u
OUT=$(realpath -m "${1:?usage: race.sh OUT [ROUNDS] [BACKEND]}")
ROUNDS=${2:-5}
BACKEND=${3:-postgresql}
case ${OPENDMT3_DB_IMAGES:-newest} in
  newest) POSTGRES=postgres:17 MARIADB=mariadb:11.8 ;;
  oldest) POSTGRES=postgres:13 MARIADB=mariadb:10.6 ;;
  latest) POSTGRES=postgres:19.0 MARIADB=mariadb:12.3.3 ;;
  *) echo "FAIL: OPENDMT3_DB_IMAGES is newest, oldest or latest"; exit 2 ;;
esac
CACHE_IMAGE=${OPENDMT3_CACHE_IMAGE:-}
REPO=${OPENDMT3_REPO:-$(cd "$(dirname "$0")/../../.." && pwd)}
NAME=${OPENDMT3_E2E_NAME:-odt3-db}-race-$$
NET=$NAME-net
IMAGE=$NAME-image:local
# A made-up password for a database that lives as long as the run.
PASSWORD=made-up-$$
# Where a PostgreSQL image keeps its data, for the tmpfs (tests/e2e/db/run.sh's pg_mount): from 18 all of
# /var/lib/postgresql.
pg_mount() {
  case $(docker image inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$1" | sed -n 's/^PGDATA=//p') in
    /var/lib/postgresql/data) echo /var/lib/postgresql/data ;;
    *) echo /var/lib/postgresql ;;
  esac
}
cleanup() {
  for c in "$NAME-game" "$NAME-site" "$NAME-admin" "$NAME-db" "$NAME-cache"; do
    docker rm -f -v "$c" >/dev/null 2>&1
  done
  docker volume rm "$NAME-data" >/dev/null 2>&1
  docker network rm "$NET" >/dev/null 2>&1
  docker image rm "$IMAGE" >/dev/null 2>&1
}
trap cleanup EXIT
mkdir -p "$OUT"
docker build -q -f "$REPO/packaging/docker/Dockerfile" -t "$IMAGE" "$REPO" > "$OUT/build.log" 2>&1 \
  || { echo "FAIL: the image did not build"; tail -20 "$OUT/build.log"; exit 2; }
docker network create "$NET" >/dev/null || { echo "FAIL: no network"; exit 2; }
: > "$OUT/race.txt"
status=0
for round in $(seq 1 "$ROUNDS"); do
  for c in "$NAME-game" "$NAME-site" "$NAME-admin" "$NAME-db" "$NAME-cache"; do
    docker rm -f -v "$c" >/dev/null 2>&1
  done
  docker volume rm "$NAME-data" >/dev/null 2>&1
  docker volume create "$NAME-data" >/dev/null
  # The image's own user writes the volume: its folder handed to it once (a fresh volume is root's).
  docker run --rm -v "$NAME-data:/data" --entrypoint sh "$IMAGE" -c "true" >/dev/null 2>&1
  # The cache, when one is named, before the database (so the database starts as near the services with a cache as
  # without one): its password apart, nothing saved; the services told of it, their metrics on to say whether it
  # answers.
  cached=()
  if [ -n "$CACHE_IMAGE" ]; then
    server=redis-server
    case $CACHE_IMAGE in valkey/*) server=valkey-server ;; esac
    docker run -d --name "$NAME-cache" --network "$NET" --cpus 1 --memory 256m "$CACHE_IMAGE" "$server" \
      --requirepass "$PASSWORD" --save "" --appendonly no >/dev/null || exit 2
    cached=(-e OPENDMT3_CACHE="redis://$NAME-cache:6379/0" -e OPENDMT3_CACHE_PASSWORD="$PASSWORD"
            -e OPENDMT3_METRICS=1)
  fi
  case $BACKEND in
    postgresql)
      docker run -d --name "$NAME-db" --network "$NET" --cpus 2 --memory 1g \
        --tmpfs "$(pg_mount "$POSTGRES"):size=1g" -e POSTGRES_USER=odt3 -e POSTGRES_PASSWORD="$PASSWORD" \
        -e POSTGRES_DB=odt3 "$POSTGRES" >/dev/null || exit 2
      address="postgresql://odt3@$NAME-db:5432/odt3" ;;
    mariadb)
      docker run -d --name "$NAME-db" --network "$NET" --cpus 2 --memory 1g --tmpfs /var/lib/mysql:size=1g \
        -e MARIADB_ROOT_PASSWORD="$PASSWORD" -e MARIADB_DATABASE=odt3 "$MARIADB" >/dev/null || exit 2
      address="mariadb://root@$NAME-db:3306/odt3" ;;
    *) echo "FAIL: no backend named $BACKEND"; exit 2 ;;
  esac
  # The three at the same moment, the database still starting: each waits for it (the start's wait, 90 s), then one
  # makes the tables under the schema's lock and the others find them made.
  begun=$(date +%s.%N)
  for role in game site admin; do
    docker run -d --name "$NAME-$role" --network "$NET" --cpus 2 --memory 1g -v "$NAME-data:/data" \
      -e OPENDMT3_ROLE=$role -e OPENDMT3_DATABASE="$address" -e OPENDMT3_DB_PASSWORD="$PASSWORD" "${cached[@]}" \
      "$IMAGE" >/dev/null &
  done
  wait
  line="round $round:"
  for role in game site admin; do
    ready=""
    for _ in $(seq 1 600); do
      if docker exec "$NAME-$role" python -c "import urllib.request
urllib.request.urlopen('http://127.0.0.1:4729/health/ready', timeout=2)" >/dev/null 2>&1; then
        ready=$(awk "BEGIN { printf \"%.1f\", $(date +%s.%N) - $begun }")
        break
      fi
      sleep 0.2
    done
    if [ -z "$ready" ]; then
      echo "FAIL: round $round: $role was not ready within 120 s"; docker logs "$NAME-$role" 2>&1 | tail -15
      status=1
      ready=-
    fi
    # A traceback, or the start's own refusal (a line of its own: the wait's "does not answer yet" is no failure).
    if docker logs "$NAME-$role" 2>&1 | grep -q "Traceback\|^refused:"; then
      echo "FAIL: round $round: $role's log:"
      docker logs "$NAME-$role" 2>&1 | grep -B3 -A10 "Traceback\|^refused:" | head -30
      status=1
    fi
    line="$line $role $ready"
  done
  # The database at this version, made once, and the three rows of presence (written within 10 s of each start).
  sleep 11
  checked=$(docker exec "$NAME-admin" python -c "
from opendmt3.server import db
from opendmt3.server.db import config, upgrade
import os
c = config.parse(os.environ['OPENDMT3_DATABASE'], password=os.environ['OPENDMT3_DB_PASSWORD'])
d = db.open_database(c)
x = d.connect('site')
version = upgrade.version_of(x, c.kind)
services = sorted(r[0] for r in x.execute('SELECT service FROM service_presence').fetchall())
x.close(); d.close()
print('version', version, 'of', db.VERSION, 'services', ','.join(services))
" 2>&1 | tail -1)
  line="$line | $checked"
  if [ -n "$CACHE_IMAGE" ]; then
    # Each service's word on the cache: its metrics' opendmt3_cache_up (1 answers, 0 away, none: never asked).
    answers=""
    for role in game site admin; do
      up=$(docker exec "$NAME-$role" python -c "import urllib.request
text = urllib.request.urlopen('http://127.0.0.1:4729/metrics', timeout=2).read().decode()
print([l.split()[-1] for l in text.splitlines() if l.startswith('opendmt3_cache_up ')] or ['none'])" 2>&1 | tail -1)
      answers="$answers $role=$up"
      if [ "$up" != "['1']" ]; then
        echo "FAIL: round $round: $role says the cache answers $up"
        status=1
      fi
    done
    line="$line | cache$answers"
  fi
  echo "$line" | tee -a "$OUT/race.txt"
  expected="version $(docker exec "$NAME-admin" python -c 'from opendmt3.server import db; print(db.VERSION)') of"
  if ! echo "$checked" | grep -q "^$expected .* services admin,game,site$"; then
    echo "FAIL: round $round: $checked"
    status=1
  fi
done
# Each service's median and slowest seconds to ready over the rounds.
python3 - "$OUT/race.txt" > "$OUT/race-summary.txt" <<'PY'
import statistics, sys
times = {"game": [], "site": [], "admin": []}
for line in open(sys.argv[1]):
    if not line.startswith("round"):
        continue
    words = line.split("|")[0].split()[2:]
    for role, value in zip(words[0::2], words[1::2]):
        if value != "-":
            times[role].append(float(value))
for role, found in times.items():
    if found:
        print("%s: median %.1f s, slowest %.1f s to ready over %d rounds" % (role, statistics.median(found), max(found),
                                                                           len(found)))
PY
# Said, then kept with the rounds (read whole before it is added to).
cat "$OUT/race-summary.txt" | tee -a "$OUT/race.txt"
[ $status -eq 0 ] && echo "PASS: $ROUNDS rounds, the three services started at once on $BACKEND" \
  "(${OPENDMT3_DB_IMAGES:-newest}${CACHE_IMAGE:+, a cache of $CACHE_IMAGE})" || echo "FAIL: see above"
exit $status
