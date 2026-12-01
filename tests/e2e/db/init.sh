#!/bin/bash
# The first start on clean database servers, each version in turn (tests/e2e/db/init.py: the cases): a server of each
# image in a container of its own (2 processors, its data in memory), the server's Python beside it with the libraries
# the image carries, every case run against it, then the next. OUT/init-<image>.json keeps each version's rows,
# OUT/init.txt the table of them all: each case running, or refused in one plain line, never a traceback.
#
#   tests/e2e/db/init.sh OUT [IMAGE...]      (default: the versions docs/server.md names, and those just outside them)
set -u
OUT=$(realpath -m "${1:?usage: init.sh OUT [IMAGE...]}")
shift
IMAGES=${*:-postgres:12 postgres:13 postgres:15 postgres:17 postgres:18 postgres:19.0
mysql:5.7 mysql:8.0.23 mysql:8.0 mysql:8.4 mysql:9.7.4
mariadb:10.5 mariadb:10.6 mariadb:10.11 mariadb:11.4 mariadb:11.8 mariadb:12.3.3}
REPO=${OPENDMT3_REPO:-$(cd "$(dirname "$0")/../../.." && pwd)}
PYTHON=python:3.12-slim-bookworm
LIBRARIES="starlette==0.47.3 jinja2==3.1.6 uvicorn==0.35.0 python-multipart==0.0.20 pillow==11.3.0 httpx==0.28.1
pg8000==1.31.5 scramp==1.4.17 asn1crypto==1.5.1 python-dateutil==2.9.0.post0 six==1.17.0 PyMySQL==1.2.3
cryptography==50.0.2 cffi==2.1.1 pycparser==2.23 redis==8.1.0"
NAME=${OPENDMT3_E2E_NAME:-odt3-db}-init-$$
NET=$NAME-net
# A made-up password for servers that live as long as the run.
PASSWORD=made-up-$$
# Where a PostgreSQL image keeps its data, for the tmpfs: /var/lib/postgresql/data up to 17; from 18 the image keeps
# it under /var/lib/postgresql/MAJOR/docker and refuses a mount at the old place, so all of /var/lib/postgresql then.
pg_mount() {
  case $(docker image inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$1" | sed -n 's/^PGDATA=//p') in
    /var/lib/postgresql/data) echo /var/lib/postgresql/data ;;
    *) echo /var/lib/postgresql ;;
  esac
}
cleanup() {
  for c in "$NAME-db" "$NAME-load"; do docker rm -f -v "$c" >/dev/null 2>&1; done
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
: > "$OUT/init.txt"
for image in $IMAGES; do
  docker rm -f -v "$NAME-db" >/dev/null 2>&1
  case $image in
    postgres*)
      kind=postgresql
      docker run -d --name "$NAME-db" --network "$NET" --cpus 2 --memory 1g --tmpfs "$(pg_mount "$image"):size=2g" \
        -e POSTGRES_USER=odt3admin -e POSTGRES_PASSWORD="$PASSWORD" -e POSTGRES_DB=odt3admin "$image" >/dev/null \
        || exit 2
      admin="postgresql://odt3admin:$PASSWORD@$NAME-db:5432/odt3admin" ;;
    mysql*|mariadb*)
      kind=mysql
      [ "${image%%:*}" = mariadb ] && kind=mariadb
      docker run -d --name "$NAME-db" --network "$NET" --cpus 2 --memory 1500m --tmpfs /var/lib/mysql:size=2g \
        -e MYSQL_ROOT_PASSWORD="$PASSWORD" -e MARIADB_ROOT_PASSWORD="$PASSWORD" "$image" >/dev/null || exit 2
      # The server's own schema named (an address names its database; the admin's statements name theirs).
      admin="$kind://root:$PASSWORD@$NAME-db:3306/mysql" ;;
    *) echo "FAIL: no image named $image"; exit 2 ;;
  esac
  # The server answering first (its first start makes its files), two minutes at most.
  docker exec -e ADMIN="$admin" "$NAME-load" python -c "
import os, time, sys
sys.path.insert(0, 'tests/e2e/db')
import init
end = time.monotonic() + 120
while True:
    try:
        init.Admin(os.environ['ADMIN']).run('SELECT 1')
        break
    except Exception as e:
        if time.monotonic() > end:
            raise SystemExit('FAIL: the server never answered: %s' % e)
        time.sleep(1)
" || { status=1; continue; }
  label=${image//[:\/]/-}
  echo "== $image" | tee -a "$OUT/init.txt"
  timeout 2400 docker exec -e PYTHONPATH=/src "$NAME-load" python tests/e2e/db/init.py "$kind" "$admin" \
    "/out/init-$label.json" ${OPENDMT3_INIT_SWEEP:-} > "$OUT/init-$label.txt" 2>&1 || status=1
  python3 - "$OUT/init-$label.json" >> "$OUT/init.txt" <<'PY' || status=1
import json, sys
for row in json.load(open(sys.argv[1])):
    extra = {k: v for k, v in row.items() if k not in ("case", "state", "said", "traceback")}
    print("  %-16s %-8s %s%s%s" % (row["case"], row["state"], "TRACEBACK " if row["traceback"] else "",
                                    row["said"][:150], (" " + json.dumps(extra, ensure_ascii=False)) if extra else ""))
PY
  tail -n +1 "$OUT/init.txt" | sed -n '/== '"${image//\//\\/}"'/,$p' | tail -n +2
done
exit $status
