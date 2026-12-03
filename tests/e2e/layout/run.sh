#!/bin/bash
# ./dmt3 layout for real (REPO-131): a server made by ./dmt3 setup, its services taken apart on a database beside it and
# back, stopped on the way, its data read after ./dmt3 down, removed with it, and gone on with in volumes made by hand
# (a server moved to another PC), and a cache beside it put on and taken off (./dmt3 cache), on Docker.
#   tests/e2e/layout/run.sh [IMAGE]
# IMAGE: this tree's server image (built here as odt3-e2e-layout:local when not named). Every container, volume and
# network is of the projects odt3-e2e-layout-*, on ports from 24725 up, and gone at the end; the tree is copied, so a
# .env of yours is never read. Each check prints PASS or FAIL; the last line is how many, and the exit code says whether
# all passed.
set -u
HERE=$(cd "$(dirname "$0")/../../.." && pwd)
IMAGE=${1:-odt3-e2e-layout:local}
TMP=$(mktemp -d)
passed=0; failed=0
trap 'for p in a b c; do COMPOSE_PROJECT_NAME=odt3-e2e-layout-$p; export COMPOSE_PROJECT_NAME
  docker ps -aq --filter "label=com.docker.compose.project=$COMPOSE_PROJECT_NAME" | xargs -r docker rm -f >/dev/null
  docker volume ls -q --filter "name=^${COMPOSE_PROJECT_NAME}_" | xargs -r docker volume rm >/dev/null
  docker network rm "${COMPOSE_PROJECT_NAME}_default" >/dev/null 2>&1
  docker image rm "$COMPOSE_PROJECT_NAME:local" >/dev/null 2>&1; done; rm -rf "$TMP"' EXIT

pass() { passed=$((passed + 1)); echo "PASS  $1"; }
fail() { failed=$((failed + 1)); echo "FAIL  $1"; sed 's/^/        /' "$TMP/out" | tail -25; }
# check NAME COMMAND...: the command's exit code is the check.
check() { local name=$1; shift; if "$@" >/dev/null 2>&1; then pass "$name"; else fail "$name"; fi; }
# dmt3 ARGS...: run in the project's copy; its output in $TMP/out.
dmt3() { (cd "$DIR" && ./dmt3 "$@" </dev/null) >"$TMP/out" 2>&1; }
ok() { local name=$1; shift; if dmt3 "$@"; then pass "$name"; else fail "$name"; fi; }
refused() { local name=$1; shift; if dmt3 "$@"; then fail "$name"; else pass "$name"; fi; }
said() { tr -s ' \n' '  ' <"$TMP/out" | grep -qF -- "$1"; }
env_is() { grep -qF -- "$1" "$DIR/.env"; }
has_volume() { docker volume inspect "${COMPOSE_PROJECT_NAME}_$1"; }
no_volume() { ! docker volume inspect "${COMPOSE_PROJECT_NAME}_$1"; }
# accounts SERVICE: how many the database that service serves from has, asked in its container.
accounts() { (cd "$DIR" && docker compose $(files) exec -T "$1" python -m opendmt3.server --data /data \
  --count-accounts </dev/null 2>/dev/null | tail -1); }
files() { if grep -q LAYOUT .env; then echo "-f compose.split.yaml"; else echo "-f compose.yaml"; fi; }
count_is() { [ "$(accounts "$1")" = "$2" ]; }
not_there() { ! docker ps -a --format '{{.Names}}' | grep -q "^$COMPOSE_PROJECT_NAME-$1-"; }
# cache_up SERVICE: the cache that service's own settings name passes the server's checks, asked in its container.
cache_up() { (cd "$DIR" && docker compose $(files) exec -T "$1" python -m opendmt3.server --data /data --cache-check \
  </dev/null); }
runs() { [ "$(docker inspect -f '{{.State.Running}}' "$COMPOSE_PROJECT_NAME-$1-1")" = true ]; }

# project LETTER FIRST_PORT: a copy of this tree as a server of its own.
project() {
  export COMPOSE_PROJECT_NAME=odt3-e2e-layout-$1
  DIR=$TMP/$1; mkdir "$DIR"
  (cd "$HERE" && git ls-files -z dmt3 compose.yaml compose.split.yaml packaging opendmt3 | tar --null -T - -cf -) | tar -xf - -C "$DIR"
  # The image under a name of the project's own: ./dmt3 remove takes the one its server runs.
  docker tag "$IMAGE" "$COMPOSE_PROJECT_NAME:local"
  printf "OPENDMT3_IMAGE='%s'\nGAME_PORT='%s'\nWEB_PORT='%s'\nADMIN_PORT='%s'\n" "$COMPOSE_PROJECT_NAME:local" "$2" $(($2 + 5)) $(($2 + 6)) >"$DIR/.env"
}

# stopped SIGNAL WHEN ARGS...: ./dmt3 ARGS in a session of its own, the signal sent to its whole group (as a terminal
# sends Ctrl-C, or goes away) once its output says WHEN ("the move": once the container that moves the data runs; "the
# database": once the one beside the stopped server does; "the backup": once the container that makes one does).
stopped() {
  python3 - "$DIR" "$TMP/out" "$@" <<'PY'
import os, signal, subprocess, sys, time
folder, out, name, when, args = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5:]
with open(out, "w") as f:
    child = subprocess.Popen(["./dmt3"] + args, cwd=folder, stdin=subprocess.DEVNULL, stdout=f, stderr=f,
                             start_new_session=True)
moves = ["docker", "ps", "--no-trunc", "--format", "{{.Command}} {{.Names}}", "--filter",
         "label=com.docker.compose.project=" + os.environ["COMPOSE_PROJECT_NAME"]]
runs = {"the move": "--switch-only", "the database": "-db-1", "the backup": "--backup"}
for _ in range(3000):
    if child.poll() is not None:
        break
    if when in runs:
        if runs[when] in subprocess.run(moves, capture_output=True, text=True).stdout:
            print("in " + when)
            break
        time.sleep(0.02)
    elif when in open(out).read():
        time.sleep(0.7)
        break
    else:
        time.sleep(0.1)
os.killpg(child.pid, getattr(signal, name))
time.sleep(1)
if child.poll() is None:
    # Pressed again while things are put back: left alone.
    os.killpg(child.pid, getattr(signal, name))
sys.exit(child.wait(timeout=600))
PY
}

if [ $# = 0 ]; then
  docker build -q -f "$HERE/packaging/docker/Dockerfile" -t "$IMAGE" "$HERE" >/dev/null || exit 1
fi

echo "== apart on a PostgreSQL, back, apart again, its data after ./dmt3 down, removed"
project a 24725
ok "a server is set up" setup --admin BOSS --password Test1234
ok "a player is added" add-player NOVA --password Test1234
ok "its services go apart" layout split
check ".env is its owner's alone" test "$(stat -c %a "$DIR/.env")" = 600
check "the two accounts moved" count_is admin 2
ok "status answers apart" status
ok "a backup apart" backup
ok "a cache is put on, apart" cache on
for service in game site admin; do check "it answers $service" cache_up $service; done
ok "./dmt3 cache says so too" cache
check "every check of it" said "The cache passed every check."
ok "down" down
check "the database's container is gone with it" not_there db
ok "a backup while it is down" backup
check "the database's container is gone again" not_there db
for signal in SIGTERM SIGHUP SIGINT; do
  check "$signal comes while the database starts for a backup" test "$(stopped $signal "the database" backup)" = "in the database"
  check "and the database's container goes" not_there db
  check "$signal comes while the backup is made" test "$(stopped $signal "the backup" backup)" = "in the backup"
  check "and no container is left" test -z "$(docker ps -aq --filter "label=com.docker.compose.project=$COMPOSE_PROJECT_NAME")"
done
ok "a player added while it is down" add-player RIO --password Test1234
ok "up" up
check "the three accounts are there" count_is admin 3
ok "one process again" layout one
check "on the same database" count_is server 3
refused "another kind of database is refused" layout split --database mariadb
check "which says the data is in PostgreSQL" said "data is in PostgreSQL beside it already"
cp "$DIR/.env" "$TMP/env"
export OPENDMT3_DB_PASSWORD=wrong
refused "a wrong password for the database in use is refused" layout split --database postgresql://opendmt3@db:5432/opendmt3
unset OPENDMT3_DB_PASSWORD
check "before the services go apart" said "step 2 did not finish"
check ".env has the right one still" cmp "$DIR/.env" "$TMP/env"
check "the three accounts are there" count_is server 3
ok "apart again, without naming the database" layout split
check "which says the data is there already" said "already: nothing to move"
check "the three accounts are there still" count_is admin 3
check "the cache is there still" cache_up admin
ok "and is taken off" cache off
check "its container is gone" not_there cache
check "nothing of it is in .env" bash -c "! grep -q CACHE '$DIR/.env'"
check "the three run without it" test -z "$(cd "$DIR" && docker compose -f compose.split.yaml ps --format '{{.Health}}' | grep -v healthy)"
ok "down again" down
for volume in data postgresql; do
  # Its data for another server of its own, below: in volumes made by hand.
  docker volume create "odt3-e2e-layout-c_$volume" >/dev/null
  docker run --rm --network none --user 0 --entrypoint sh -v "${COMPOSE_PROJECT_NAME}_$volume:/from:ro" \
    -v "odt3-e2e-layout-c_$volume:/to" "$IMAGE" -c "cp -a /from/. /to/"
done
grep -h "^DB_PASSWORD=" "$DIR/.env" >"$TMP/password"
ok "setup on it again, from nothing running" setup --no-start
ok "removed with its data" remove --delete-data --yes
check "after a backup kept beside it" compgen -G "$DIR/opendmt3-backup-*.sqlite"
check "no volume of it is left" test -z "$(docker volume ls -q --filter "label=com.docker.compose.project=$COMPOSE_PROJECT_NAME")"
check "no container of it is left" test -z "$(docker ps -aq --filter "label=com.docker.compose.project=$COMPOSE_PROJECT_NAME")"

echo "== on a MariaDB: stopped on the way, then apart"
project b 24745
ok "a server is set up" setup --admin BOSS --password Test1234
ok "a cache is put on, one process" cache on
check "it answers the server" cache_up server
ok "and is taken off" cache off
check "its container is gone" not_there cache
stopped SIGINT "1/4" layout split --database mariadb
check "Ctrl-C at the first step is put back" said "The server runs as before, one process."
check "no database is left of it" no_volume mariadb
check "nothing of it is in .env" bash -c "! grep -q 'DATABASE\|DB_' '$DIR/.env'"
check "the server runs" runs server
check "Ctrl-C comes in the move itself" test "$(stopped SIGINT "the move" layout split --database mariadb)" = "in the move"
check "and ends with the server running" runs server
check "its account is there" count_is server 1
check "no service apart is left" not_there site
stopped SIGHUP "3/4" layout split --database mariadb
check "the terminal closed at the third step: one process runs" runs server
check "on the database its data had moved to" env_is "DATABASE_BESIDE='mariadb'"
check "its account is there" count_is server 1
check "no service apart is left" not_there site
ok "apart after all, without naming the database" layout split
check "its account is there" count_is admin 1
ok "a player is added" add-player NOVA --password Test1234
ok "one process again" layout one
check "the two accounts are there" count_is server 2
ok "removed with its data" remove --delete-data --yes
check "no volume of it is left" test -z "$(docker volume ls -q --filter "label=com.docker.compose.project=$COMPOSE_PROJECT_NAME")"

echo "== the first one's data on another PC, in volumes made by hand"
project c 24765
refused "apart without the database's password is refused" layout split
check "which says to put it back" said "put DB_PASSWORD back in .env"
echo "DB_PASSWORD=another" >>"$DIR/.env"; cp "$DIR/.env" "$TMP/env"
refused "a wrong one is refused" layout split
check "before the services go apart" said "step 2 did not finish"
check ".env is as it was" cmp "$DIR/.env" "$TMP/env"
check "the players' volume is there" has_volume postgresql
sed -i "/^DB_PASSWORD=/d" "$DIR/.env"; cat "$TMP/password" >>"$DIR/.env"
ok "apart with the right one" layout split
check "the three accounts are there" count_is admin 3
ok "removed with its data" remove --delete-data --yes
check "no volume of it is left" test -z "$(docker volume ls -q --filter "name=^${COMPOSE_PROJECT_NAME}_")"

echo "$passed passed, $failed failed"
[ $failed = 0 ]
