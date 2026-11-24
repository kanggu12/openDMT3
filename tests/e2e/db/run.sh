#!/bin/bash
# The database layer's tests on the three server backends: PostgreSQL, MySQL and MariaDB, each in a container of its
# own (2 processors, its data in memory), and the tests in a Python container beside them on a network of their own,
# with the drivers the server's packages carry (pinned below, as the image pins them). Every server named in
# tests/server/test_db_servers.py gets its address from here; then the layer's own tests, the settings' and SQLite's
# upgrade tests run too, so one run says the whole layer works.
#
#   tests/e2e/db/run.sh                   the newest maintained release of each (POSTGRES, MYSQL, MARIADB below)
#   OPENDMT3_DB_IMAGES=oldest tests/e2e/db/run.sh     the oldest each still maintains (the release gate's)
#
# Exit 0 when every test passes; the containers and the network go when the run ends, whatever its end.
set -u
REPO=${OPENDMT3_REPO:-$(cd "$(dirname "$0")/../../.." && pwd)}
case ${OPENDMT3_DB_IMAGES:-newest} in
  newest) POSTGRES=postgres:17 MYSQL=mysql:8.4 MARIADB=mariadb:11.8 ;;
  oldest) POSTGRES=postgres:15 MYSQL=mysql:8.0 MARIADB=mariadb:10.11 ;;
  *) echo "FAIL: OPENDMT3_DB_IMAGES is newest or oldest"; exit 2 ;;
esac
PYTHON=python:3.12-slim-bookworm
# The libraries the server needs (packaging/docker/Dockerfile's) and the drivers with what they need, exact versions.
LIBRARIES="starlette==0.47.3 jinja2==3.1.6 uvicorn==0.35.0 python-multipart==0.0.20 pillow==11.3.0 httpx==0.28.1
pg8000==1.31.6 scramp==1.5.0 asn1crypto==1.5.1 python-dateutil==2.9.0.post0 six==1.17.0 PyMySQL==1.2.3
cryptography==50.0.2 cffi==2.1.1 pycparser==2.23"
# Names of this run's own (its process number), so two runs at once never stop each other's.
NAME=${OPENDMT3_E2E_NAME:-odt3-db}-$$
NET=$NAME-net
# Made-up passwords for databases that live as long as the run.
PASSWORD=made-up-$$
cleanup() {
  for c in "$NAME-pg" "$NAME-my" "$NAME-maria" "$NAME-tests"; do docker rm -f -v "$c" >/dev/null 2>&1; done
  docker network rm "$NET" >/dev/null 2>&1
}
trap cleanup EXIT
docker network create "$NET" >/dev/null || { echo "FAIL: no network"; exit 2; }
docker run -d --name "$NAME-pg" --network "$NET" --cpus 2 --memory 1g --tmpfs /var/lib/postgresql/data:size=2g \
  -e POSTGRES_USER=odt3 -e POSTGRES_PASSWORD="$PASSWORD" -e POSTGRES_DB=odt3 "$POSTGRES" >/dev/null || exit 2
docker run -d --name "$NAME-my" --network "$NET" --cpus 2 --memory 1500m --tmpfs /var/lib/mysql:size=2g \
  -e MYSQL_ROOT_PASSWORD="$PASSWORD" "$MYSQL" >/dev/null || exit 2
docker run -d --name "$NAME-maria" --network "$NET" --cpus 2 --memory 1g --tmpfs /var/lib/mysql:size=2g \
  -e MARIADB_ROOT_PASSWORD="$PASSWORD" "$MARIADB" >/dev/null || exit 2
# The tests' own container: the tree read only, the bytecode never written into it.
docker run -d --name "$NAME-tests" --network "$NET" --cpus 2 --memory 2g -e PYTHONDONTWRITEBYTECODE=1 \
  -v "$REPO:/src:ro" -w /src "$PYTHON" sleep infinity >/dev/null || exit 2
# shellcheck disable=SC2086
docker exec "$NAME-tests" pip install -q --no-cache-dir --root-user-action=ignore --disable-pip-version-check \
  $LIBRARIES || { echo "FAIL: the libraries did not install"; exit 2; }
# Each server takes its time to start the first time: asked until it answers, two minutes at most.
docker exec -e PW="$PASSWORD" -e PG="$NAME-pg" -e MY="$NAME-my" -e MARIA="$NAME-maria" "$NAME-tests" python -c "
import os, time, pg8000.dbapi, pymysql
end = time.monotonic() + 120
for kind, host in (('pg', os.environ['PG']), ('my', os.environ['MY']), ('maria', os.environ['MARIA'])):
    while True:
        try:
            if kind == 'pg':
                pg8000.dbapi.connect(user='odt3', password=os.environ['PW'], host=host, database='odt3').close()
            else:
                pymysql.connect(host=host, user='root', password=os.environ['PW']).close()
            break
        except Exception as e:
            if time.monotonic() > end:
                raise SystemExit('FAIL: %s never answered: %s' % (host, e))
            time.sleep(1)
" || exit 2
docker exec \
  -e OPENDMT3_TEST_POSTGRESQL="postgresql://odt3:$PASSWORD@$NAME-pg:5432/odt3" \
  -e OPENDMT3_TEST_MYSQL="mysql://root:$PASSWORD@$NAME-my:3306/mysql" \
  -e OPENDMT3_TEST_MARIADB="mariadb://root:$PASSWORD@$NAME-maria:3306/mysql" \
  "$NAME-tests" python -m unittest tests.server.test_db_servers tests.server.test_db_layer tests.server.test_settings \
  tests.server.test_db
status=$?
[ $status -eq 0 ] && echo "PASS: the database layer on $POSTGRES, $MYSQL and $MARIADB" || echo "FAIL: see above"
exit $status
