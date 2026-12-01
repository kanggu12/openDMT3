#!/bin/bash
# The services apart under faults, with a light load (DESIGN 12): the server's image built from this tree, a PostgreSQL
# and a Valkey beside it (each a container of its own, its data in memory), and the game, site and admin services each
# a container of the image (2 processors each) on one data volume, told the cache is faults.py's proxy so it can be
# slowed. A load container runs faults.py: cabinets on the game service, a visitor signed in on the site, the admin
# site asked, each service's metrics and the rows of presence read every second. Then a fault at a time, with a quiet
# while after each: the cache stopped, slowed past the server's wait, slowed within it, restarted (its keys lost), and
# each service stopped and started again. faults.py judge then says, fault by fault, whether each part did what it
# should; the services' logs must hold no traceback. Everything goes when the run ends, whatever its end.
#
#   tests/e2e/split/faults.sh OUT        (OPENDMT3_E2E_NAME names the containers)
set -u
OUT=$(realpath -m "${1:?usage: faults.sh OUT}")
REPO=${OPENDMT3_REPO:-$(cd "$(dirname "$0")/../../.." && pwd)}
NAME=${OPENDMT3_E2E_NAME:-odt3-split}-faults-$$
NET=$NAME-net
IMAGE=$NAME-image:local
PYTHON=python:3.12-slim-bookworm
CACHE_IMAGE=valkey/valkey:8.1.12
# The libraries the image carries (tests/e2e/db/run.sh's) with the test client.
LIBRARIES="starlette==0.47.3 jinja2==3.1.6 uvicorn==0.35.0 python-multipart==0.0.20 pillow==11.3.0 httpx==0.28.1
pg8000==1.31.5 scramp==1.4.17 asn1crypto==1.5.1 python-dateutil==2.9.0.post0 six==1.17.0 PyMySQL==1.2.3
cryptography==50.0.2 cffi==2.1.1 pycparser==2.23 redis==8.1.0"
# Made-up passwords for a database and a cache that live as long as the run.
PASSWORD=made-up-$$
cleanup() {
  for c in "$NAME-game" "$NAME-site" "$NAME-admin" "$NAME-db" "$NAME-cache" "$NAME-load"; do
    docker rm -f -v "$c" >/dev/null 2>&1
  done
  docker volume rm "$NAME-data" >/dev/null 2>&1
  docker network rm "$NET" >/dev/null 2>&1
  docker image rm "$IMAGE" >/dev/null 2>&1
}
trap cleanup EXIT
rm -rf "$OUT" && mkdir -p "$OUT" && chmod 777 "$OUT"
: > "$OUT/events.txt"
# A line of the schedule: its moment (the clock faults.py's timeline uses), the fault, start or end, and words.
event() { echo "$(date +%s.%N) $*" >> "$OUT/events.txt"; echo "$(date +%H:%M:%S) $*"; }
docker build -q -f "$REPO/packaging/docker/Dockerfile" -t "$IMAGE" "$REPO" > "$OUT/build.log" 2>&1 \
  || { echo "FAIL: the image did not build"; tail -20 "$OUT/build.log"; exit 2; }
docker network create "$NET" >/dev/null || { echo "FAIL: no network"; exit 2; }
docker run -d --name "$NAME-db" --network "$NET" --cpus 2 --memory 1g --tmpfs /var/lib/postgresql/data:size=1g \
  -e POSTGRES_USER=odt3 -e POSTGRES_PASSWORD="$PASSWORD" -e POSTGRES_DB=odt3 postgres:17 >/dev/null || exit 2
docker run -d --name "$NAME-cache" --network "$NET" --cpus 1 --memory 256m "$CACHE_IMAGE" valkey-server \
  --requirepass "$PASSWORD" --save "" --appendonly no >/dev/null || exit 2
# The load: the tree read only, the run's folder written; its proxy listens on 6390 for the services.
docker run -d --name "$NAME-load" --network "$NET" --cpus 2 --memory 2g -e PYTHONDONTWRITEBYTECODE=1 \
  -v "$REPO:/src:ro" -v "$OUT:/out" -w /src -e FAULTS_GAME="$NAME-game:4725" -e FAULTS_SITE="http://$NAME-site:4730" \
  -e FAULTS_ADMIN="http://$NAME-admin:4731" \
  -e FAULTS_OPS="game=http://$NAME-game:4729 site=http://$NAME-site:4729 admin=http://$NAME-admin:4729" \
  -e FAULTS_PROXY="6390 $NAME-cache:6379" -e FAULTS_DATABASE="postgresql://odt3:$PASSWORD@$NAME-db:5432/odt3" \
  "$PYTHON" sleep infinity >/dev/null || exit 2
# shellcheck disable=SC2086
docker exec "$NAME-load" pip install -q --no-cache-dir --root-user-action=ignore --disable-pip-version-check \
  $LIBRARIES || { echo "FAIL: the libraries did not install"; exit 2; }
# The load's run in the background (its proxy first, then it waits for the services).
docker exec -d "$NAME-load" sh -c \
  "python tests/e2e/split/faults.py run /out > /out/run.log 2>&1; echo \$? > /out/run.code"
for _ in $(seq 1 60); do grep -q '"proxy"' "$OUT/timeline.jsonl" 2>/dev/null && break; sleep 0.5; done
# The volume handed to the image's own user once (a fresh volume is root's), then the three at once on the database
# still starting, each told of the cache (through the proxy) and with its metrics on.
docker volume create "$NAME-data" >/dev/null
docker run --rm -v "$NAME-data:/data" --entrypoint sh "$IMAGE" -c "true" >/dev/null 2>&1
for role in game site admin; do
  # The admin site on the container's every address, as compose.split.yaml gives it, so the load reaches it.
  docker run -d --name "$NAME-$role" --network "$NET" --cpus 2 --memory 1g -v "$NAME-data:/data" \
    -e OPENDMT3_ROLE=$role -e OPENDMT3_ADMIN_HOST=0.0.0.0 -e OPENDMT3_DATABASE="postgresql://odt3@$NAME-db:5432/odt3" \
    -e OPENDMT3_DB_PASSWORD="$PASSWORD" -e OPENDMT3_CACHE="redis://$NAME-load:6390/0" \
    -e OPENDMT3_CACHE_PASSWORD="$PASSWORD" -e OPENDMT3_METRICS=1 "$IMAGE" >/dev/null || exit 2
done
# Up to five minutes for the load to begin (the services ready, the players made).
for _ in $(seq 1 600); do
  [ -e "$OUT/load-ready" ] && break
  [ -e "$OUT/run.code" ] && { echo "FAIL: the load ended at its start"; cat "$OUT/run.log"; exit 2; }
  sleep 0.5
done
[ -e "$OUT/load-ready" ] || { echo "FAIL: the load never began"; tail -20 "$OUT/run.log"; exit 2; }
echo "the load runs ($(date +%H:%M:%S)); a quiet minute first"
sleep 60
# The cache stopped for 45 s, then started again.
event cache-stop start
docker stop "$NAME-cache" >/dev/null
sleep 45
docker start "$NAME-cache" >/dev/null
event cache-stop end
sleep 55
# Its answers held back 0.5 s for 45 s (past the server's 0.2 s), then none.
event cache-slow start
docker exec "$NAME-load" sh -c 'echo 0.5 > /tmp/slow'
sleep 45
docker exec "$NAME-load" sh -c 'echo 0 > /tmp/slow'
event cache-slow end
sleep 55
# Held back 0.05 s for 30 s: within the server's wait, never away.
event cache-slowish start
docker exec "$NAME-load" sh -c 'echo 0.05 > /tmp/slow'
sleep 30
docker exec "$NAME-load" sh -c 'echo 0 > /tmp/slow'
event cache-slowish end
sleep 20
# Restarted: its keys gone, its links cut.
event cache-restart start
docker restart "$NAME-cache" >/dev/null
event cache-restart end
sleep 55
# Each service stopped for 20 s while the others serve, then started again: docker stop's seconds and exit code said.
for role in game site admin; do
  begun=$(date +%s.%N)
  docker stop "$NAME-$role" >/dev/null
  took=$(awk "BEGIN { printf \"%.2f\", $(date +%s.%N) - $begun }")
  # The start's line carries the stop's facts (its moment is before docker stop: the row is gone within 5 s of it).
  echo "$begun $role-stop start stop $took exit $(docker inspect -f '{{.State.ExitCode}}' "$NAME-$role")" \
    >> "$OUT/events.txt"
  echo "$(date +%H:%M:%S) $role-stop start stop $took s exit $(docker inspect -f '{{.State.ExitCode}}' "$NAME-$role")"
  sleep 20
  docker start "$NAME-$role" >/dev/null
  event "$role-stop" end
  sleep 45
done
# The load told to stop, its results counted.
touch "$OUT/stop"
for _ in $(seq 1 120); do [ -e "$OUT/run.code" ] && break; sleep 1; done
for role in game site admin; do docker logs "$NAME-$role" > "$OUT/log-$role.txt" 2>&1; done
status=0
if grep -l "Traceback" "$OUT"/log-*.txt >/dev/null 2>&1; then
  echo "FAIL: a traceback in $(grep -l Traceback "$OUT"/log-*.txt | xargs -n1 basename | paste -sd, -)"
  status=1
fi
if [ "$(cat "$OUT/run.code" 2>/dev/null)" != 0 ]; then
  echo "FAIL: the load's run ended with $(cat "$OUT/run.code" 2>/dev/null)"
  status=1
fi
docker exec "$NAME-load" python tests/e2e/split/faults.py judge /out | tee "$OUT/judged.txt"
[ "${PIPESTATUS[0]}" = 0 ] || status=1
[ $status -eq 0 ] && echo "PASS: the services apart through every fault" || echo "FAIL: see above"
exit $status
