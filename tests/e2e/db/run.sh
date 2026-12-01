#!/bin/bash
# The database layer's tests on the three server backends: PostgreSQL, MySQL and MariaDB, each in a container of its
# own (2 processors, its data in memory), and the tests in a Python container beside them on a network of their own,
# with the drivers the server's packages carry (pinned below, as the image pins them). Every server named in
# tests/server/test_db_servers.py gets its address from here; then the layer's own tests, the settings', the copy's,
# the Server tab's and SQLite's upgrade tests run too, so one run says the whole layer works, and the sign-in's step and
# services on each server (tests/server/test_signin_schema.py, test_signin_servers.py), and the rows of state a
# split's services share (tests/server/test_state.py, test_launchers_seen.py, test_presence_rows.py), and the
# first account made once on each (test_first_account.py), the admin's Status (test_status_servers.py), and the site's
# lists shared through the cache, every one held whatever its driver gives its rows as (test_shared_lists.py). Then
# the TLS run: the three servers again with certificates an internal CA of the run's own signed
# (tests/e2e/db/make_certs.py), verify mode and PostgreSQL's client certificate (tests/server/test_db_tls.py).
#
#   tests/e2e/db/run.sh                   the release of each the layer was made on (POSTGRES, MYSQL, MARIADB below)
#   OPENDMT3_DB_IMAGES=oldest tests/e2e/db/run.sh     the oldest openDMT3 takes (OLDEST in db/postgresql.py and
#                                                     db/mysql.py; docs/server.md names them): the release gate's
#   OPENDMT3_DB_IMAGES=latest tests/e2e/db/run.sh     the latest release of each
#
# Exit 0 when every test passes; the containers and the network go when the run ends, whatever its end.
set -u
REPO=${OPENDMT3_REPO:-$(cd "$(dirname "$0")/../../.." && pwd)}
case ${OPENDMT3_DB_IMAGES:-newest} in
  newest) POSTGRES=postgres:17 MYSQL=mysql:8.4 MARIADB=mariadb:11.8 ;;
  oldest) POSTGRES=postgres:13 MYSQL=mysql:8.0.23 MARIADB=mariadb:10.6 ;;
  latest) POSTGRES=postgres:19.0 MYSQL=mysql:9.7.4 MARIADB=mariadb:12.3.3 ;;
  *) echo "FAIL: OPENDMT3_DB_IMAGES is newest, oldest or latest"; exit 2 ;;
esac
PYTHON=python:3.12-slim-bookworm
# The libraries the server needs (packaging/docker/Dockerfile's) and the drivers with what they need, exact versions.
LIBRARIES="starlette==0.47.3 jinja2==3.1.6 uvicorn==0.35.0 python-multipart==0.0.20 pillow==11.3.0 httpx==0.28.1
pg8000==1.31.5 scramp==1.4.17 asn1crypto==1.5.1 python-dateutil==2.9.0.post0 six==1.17.0 PyMySQL==1.2.3
cryptography==50.0.2 cffi==2.1.1 pycparser==2.23 redis==8.1.0"
# Names of this run's own (its process number), so two runs at once never stop each other's.
NAME=${OPENDMT3_E2E_NAME:-odt3-db}-$$
NET=$NAME-net
# Made-up passwords for databases that live as long as the run.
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
  for c in "$NAME-pg" "$NAME-my" "$NAME-maria" "$NAME-pgtls" "$NAME-mytls" "$NAME-mariatls" "$NAME-tests"; do
    docker rm -f -v "$c" >/dev/null 2>&1
  done
  docker volume rm "$NAME-certs" >/dev/null 2>&1
  docker network rm "$NET" >/dev/null 2>&1
}
trap cleanup EXIT
docker network create "$NET" >/dev/null || { echo "FAIL: no network"; exit 2; }
docker run -d --name "$NAME-pg" --network "$NET" --cpus 2 --memory 1g --tmpfs "$(pg_mount "$POSTGRES"):size=2g" \
  -e POSTGRES_USER=odt3 -e POSTGRES_PASSWORD="$PASSWORD" -e POSTGRES_DB=odt3 "$POSTGRES" >/dev/null || exit 2
docker run -d --name "$NAME-my" --network "$NET" --cpus 2 --memory 1500m --tmpfs /var/lib/mysql:size=2g \
  -e MYSQL_ROOT_PASSWORD="$PASSWORD" "$MYSQL" >/dev/null || exit 2
docker run -d --name "$NAME-maria" --network "$NET" --cpus 2 --memory 1g --tmpfs /var/lib/mysql:size=2g \
  -e MARIADB_ROOT_PASSWORD="$PASSWORD" "$MARIADB" >/dev/null || exit 2
# The tests' own container: the tree read only, the bytecode never written into it.
# The TLS run's certificates, made in the tests' container (an internal CA of the run's own), read by the servers.
docker volume create "$NAME-certs" >/dev/null || exit 2
docker run -d --name "$NAME-tests" --network "$NET" --cpus 2 --memory 2g -e PYTHONDONTWRITEBYTECODE=1 \
  -v "$REPO:/src:ro" -v "$NAME-certs:/certs" -w /src "$PYTHON" sleep infinity >/dev/null || exit 2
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
  tests.server.test_db tests.server.test_copy tests.server.test_server_tab tests.server.test_switch \
  tests.server.test_services_servers tests.server.test_signin_schema tests.server.test_signin_servers \
  tests.server.test_state tests.server.test_launchers_seen tests.server.test_presence_rows \
  tests.server.test_first_account tests.server.test_status_servers tests.server.test_shared_lists
status=$?
[ $status -eq 0 ] && echo "PASS: the database layer on $POSTGRES, $MYSQL and $MARIADB" || echo "FAIL: see above"

# TLS: the three servers again with certificates the run's internal CA signed, the tests in verify mode; PostgreSQL
# asks its user odt3cert for a client certificate (pg_hba.conf's cert).
docker exec "$NAME-tests" python tests/e2e/db/make_certs.py /certs "$NAME-pgtls" "$NAME-mytls" "$NAME-mariatls" \
  || exit 2
docker run -d --name "$NAME-pgtls" --network "$NET" --cpus 2 --memory 1g --tmpfs "$(pg_mount "$POSTGRES"):size=1g" \
  -v "$NAME-certs:/certs:ro" -e POSTGRES_USER=odt3 -e POSTGRES_PASSWORD="$PASSWORD" -e POSTGRES_DB=odt3 "$POSTGRES" \
  -c ssl=on -c "ssl_cert_file=/certs/$NAME-pgtls.crt" -c "ssl_key_file=/certs/$NAME-pgtls.key" \
  -c ssl_ca_file=/certs/ca.crt -c hba_file=/certs/pg_hba.conf >/dev/null || exit 2
for server in my maria; do
  image=$MYSQL; [ "$server" = maria ] && image=$MARIADB
  docker run -d --name "$NAME-${server}tls" --network "$NET" --cpus 2 --memory 1500m --tmpfs /var/lib/mysql:size=1g \
    -v "$NAME-certs:/certs:ro" -e MYSQL_ROOT_PASSWORD="$PASSWORD" -e MARIADB_ROOT_PASSWORD="$PASSWORD" "$image" \
    --ssl-ca=/certs/ca.crt "--ssl-cert=/certs/$NAME-${server}tls.crt" "--ssl-key=/certs/$NAME-${server}tls.key" \
    >/dev/null || exit 2
done
# Each answers over TLS first (two minutes at most); then PostgreSQL's certificate user.
docker exec -e PW="$PASSWORD" -e PG="$NAME-pgtls" -e MY="$NAME-mytls" -e MARIA="$NAME-mariatls" "$NAME-tests" python -c "
import os, ssl, time, pg8000.dbapi, pymysql
context = ssl.create_default_context(cafile='/certs/ca.crt')
end = time.monotonic() + 120
for kind, host in (('pg', os.environ['PG']), ('my', os.environ['MY']), ('maria', os.environ['MARIA'])):
    while True:
        try:
            if kind == 'pg':
                pg8000.dbapi.connect(user='odt3', password=os.environ['PW'], host=host, database='odt3',
                                     ssl_context=context).close()
            else:
                pymysql.connect(host=host, user='root', password=os.environ['PW'], ssl=context).close()
            break
        except Exception as e:
            if time.monotonic() > end:
                raise SystemExit('FAIL: %s never answered over TLS: %s' % (host, e))
            time.sleep(1)
" || exit 2
docker exec "$NAME-pgtls" psql -U odt3 -d odt3 -q -c "CREATE ROLE odt3cert LOGIN" \
  -c "GRANT ALL ON SCHEMA public TO odt3cert" >/dev/null || exit 2
docker exec \
  -e OPENDMT3_TEST_TLS_POSTGRESQL="postgresql://odt3:$PASSWORD@$NAME-pgtls:5432/odt3" \
  -e OPENDMT3_TEST_TLS_MYSQL="mysql://root:$PASSWORD@$NAME-mytls:3306/mysql" \
  -e OPENDMT3_TEST_TLS_MARIADB="mariadb://root:$PASSWORD@$NAME-mariatls:3306/mysql" \
  -e OPENDMT3_TEST_TLS_CERTS=/certs \
  "$NAME-tests" python -m unittest tests.server.test_db_tls
tls=$?
[ $tls -eq 0 ] && echo "PASS: TLS in verify mode and a client certificate on $POSTGRES, $MYSQL and $MARIADB" \
  || echo "FAIL: the TLS run, see above"
[ $status -eq 0 ] && [ $tls -eq 0 ]
