#!/bin/bash
# The cache on each release openDMT3 takes, and on one it refuses: Redis 6.0 (refused: too old), 6.2, 7.2, 7.4 and 8,
# Valkey 7.2, 8.0 and 8.1, each in a container of its own (1 processor, its data in memory), signed in four ways: none,
# a password, a narrow ACL user (its keys and channels under openDMT3's prefix, the commands it needs and no more),
# and TLS with its certificate checked against an internal authority of the run's own. Each cell runs cell.py: the
# sheet's checks, then the calls the server makes and two services sharing a list. Without signing in, the cache is
# then stopped (every call None within its wait, away) and started again (answering again). A line a cell into
# OUT/matrix.txt; the exit code is the number of cells that did not do what they should.
#
#   tests/e2e/cache/run.sh OUT [IMAGE...]        (PYTHON: a Python with the server's libraries and redis-py)
set -u
OUT=$(realpath -m "${1:?usage: run.sh OUT [IMAGE...]}")
shift
IMAGES=${*:-redis:6.0 redis:6.2 redis:7.2 redis:7.4 redis:8 valkey/valkey:7.2 valkey/valkey:8.0 valkey/valkey:8.1}
REPO=$(cd "$(dirname "$0")/../../.." && pwd)
PYTHON=${PYTHON:-python3}
NAME=${OPENDMT3_E2E_NAME:-odt3-cache}-$$
# Made-up passwords for caches that live as long as the run.
PASSWORD=made-up-$$
NARROW=narrow-$$
mkdir -p "$OUT/certs"
cleanup() { docker rm -f -v "$NAME" >/dev/null 2>&1; }
trap cleanup EXIT
# The run's authority and the cache's certificate for the name the cells connect by (127.0.0.1, by its address).
(cd "$REPO" && "$PYTHON" -c "
import sys
sys.path.insert(0, '.')
from tests.server import tls_fixtures as fx
ca = fx.authority('$OUT/certs', 'Made-up Cache Root CA', name='ca')
fx.signed('$OUT/certs', ca, common='127.0.0.1', names=('127.0.0.1',), name='cache')
") || { echo "FAIL: no certificates"; exit 2; }
chmod 644 "$OUT/certs/"*
: > "$OUT/matrix.txt"
failed=0
cell() {
  # $1 image, $2 mode, then cell.py's words; the cell's line (and its JSON) into the matrix.
  local image=$1 mode=$2
  shift 2
  local said
  said=$(cd "$REPO" && "$PYTHON" tests/e2e/cache/cell.py "$@" 2>&1 | tail -1)
  local ok=FAIL
  echo "$said" | grep -q '"ok": true' && ok=PASS
  # Redis 6.0 is refused by its release: the check's refusal is what it should do.
  if [ "$image" = redis:6.0 ] && [ "$1" = check ]; then
    echo "$said" | grep -q 'version:too_old' && ok=PASS || ok=FAIL
  fi
  [ "$ok" = PASS ] || failed=$((failed + 1))
  printf '%-20s %-9s %-6s %s %s\n' "$image" "$mode" "$1" "$ok" "$said" | tee -a "$OUT/matrix.txt"
}
for image in $IMAGES; do
  server=redis-server; cli=redis-cli
  case $image in valkey/*) server=valkey-server; cli=valkey-cli ;; esac
  for mode in none password acl tls; do
    cleanup
    args=(--save "" --appendonly no)
    case $mode in
      password|acl) args+=(--requirepass "$PASSWORD") ;;
      tls) args+=(--port 0 --tls-port 6379 --tls-cert-file /certs/cache.crt --tls-key-file /certs/cache.key
                  --tls-ca-cert-file /certs/ca.crt --tls-auth-clients no) ;;
    esac
    docker run -d --name "$NAME" --cpus 1 --memory 256m -p 127.0.0.1::6379 -v "$OUT/certs:/certs:ro" \
      --entrypoint "$server" "$image" "${args[@]}" >/dev/null || { echo "FAIL: $image did not start"; failed=$((failed + 1)); continue; }
    port=$(docker port "$NAME" 6379/tcp | head -1 | sed 's/.*://')
    # Up within ten seconds (its own ping, inside its container).
    for _ in $(seq 50); do
      if [ "$mode" = tls ]; then
        docker exec "$NAME" "$cli" --tls --cacert /certs/ca.crt -h 127.0.0.1 ping >/dev/null 2>&1 && break
      else
        docker exec "$NAME" "$cli" -a "$PASSWORD" --no-auth-warning ping 2>/dev/null | grep -q PONG && break
        docker exec "$NAME" "$cli" ping 2>/dev/null | grep -q PONG && break
      fi
      sleep 0.2
    done
    case $mode in
      none) cell "$image" "$mode" check 127.0.0.1 "$port"
            docker stop -t 1 "$NAME" >/dev/null
            cell "$image" "$mode" away 127.0.0.1 "$port"
            docker start "$NAME" >/dev/null
            port=$(docker port "$NAME" 6379/tcp | head -1 | sed 's/.*://')
            for _ in $(seq 50); do docker exec "$NAME" "$cli" ping 2>/dev/null | grep -q PONG && break; sleep 0.2; done
            cell "$image" "$mode" back 127.0.0.1 "$port" ;;
      password) cell "$image" "$mode" check 127.0.0.1 "$port" --password "$PASSWORD" ;;
      acl)
        # The narrow user: openDMT3's keys and channels, the commands the server sends (cache.RIGHTS), no more.
        rights=$(cd "$REPO" && "$PYTHON" -c "import sys; sys.path.insert(0, '.')
from opendmt3.server.services import cache; print(' '.join(cache.RIGHTS))")
        # shellcheck disable=SC2086
        if [ "$image" = redis:6.0 ]; then
          # Redis 6.0 has no channel rules (its release is refused anyway): no narrow user to make there.
          printf '%-20s %-9s %-6s %s %s\n' "$image" "$mode" check SKIP "(no channel rules before Redis 6.2)" \
            | tee -a "$OUT/matrix.txt"
          continue
        fi
        # resetchannels first: Redis 6.2 starts a new user on every channel (as cache.acl_command says it).
        docker exec "$NAME" "$cli" -a "$PASSWORD" --no-auth-warning ACL SETUSER opendmt3 on ">$NARROW" \
          resetchannels '~opendmt3:*' '&opendmt3:*' $rights >/dev/null
        cell "$image" "$mode" check 127.0.0.1 "$port" --user opendmt3 --password "$NARROW" ;;
      tls) cell "$image" "$mode" check 127.0.0.1 "$port" --tls verify --ca "$OUT/certs/ca.crt" ;;
    esac
  done
done
echo "failed: $failed"
exit "$failed"
