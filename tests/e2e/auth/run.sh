#!/bin/bash
# Signing in through real providers: Keycloak (OpenID Connect), OpenLDAP and Samba as an Active Directory domain
# controller, each in a container of its own on a network of this run's (no port published), and the sign-in modules'
# tests (tests/server/test_oidc.py, tests/server/test_directory.py) run against them in a container with the server's
# Python and the sign-in libraries at the server's pins. Then a crowd of sign-ins on Samba and through Keycloak, and
# Samba paused while sign-ins come, measured (tests/e2e/auth/crowd.py, judged by judge.py). Then the first time
# through on a new server, the server image made from this tree on a new data volume (tests/e2e/auth/first_run.py):
# the Sign-in tab with no provider, one that cannot be reached when it is added, the first provider of each kind,
# each new-people choice's first sign-in, and the launcher's first start with an account a provider made. OpenLDAP
# runs twice, with the memberOf overlay and without it. Every person, password, domain and certificate is made up for
# the run; nothing reaches the PC's own network or screen.
#
#   tests/e2e/auth/run.sh OUT_DIR
#   OPENDMT3_E2E_KEYCLOAK=quay.io/keycloak/keycloak:24.0.5 tests/e2e/auth/run.sh OUT_DIR   (another Keycloak)
#   OPENDMT3_E2E_ONLY=first-run tests/e2e/auth/run.sh OUT_DIR     (the first time through alone, after the servers)
#
# OUT_DIR must be new or empty: the tests' lines go to OUT_DIR/tests.txt, the numbers to OUT_DIR/crowd.json and
# OUT_DIR/paused.json, each server's log beside them. The containers and the network carry OPENDMT3_E2E_NAME (opendmt3
# when it is not set) and go at the end, passed or not; each container has two CPUs at most. OPENDMT3_REPO points the
# run at another copy of the tree.
set -u
OUT=$(realpath -m "${1:?usage: tests/e2e/auth/run.sh OUT_DIR}")
REPO=${OPENDMT3_REPO:-$(cd "$(dirname "$0")/../../.." && pwd)}
HERE=$REPO/tests/e2e/auth
N=${OPENDMT3_E2E_NAME:-opendmt3}-auth
NET=$N-net
KEYCLOAK=${OPENDMT3_E2E_KEYCLOAK:-quay.io/keycloak/keycloak:26.8.2}
[ -z "$(ls -A "$OUT" 2>/dev/null)" ] || { echo "$OUT is not empty"; exit 2; }
mkdir -p "$OUT/certs" "$OUT/realm"
logs() { for c in kc ldap ldap-plain dc srv; do docker logs "$N-$c" > "$OUT/$c.log" 2>&1; done; }
finish() {
  logs
  # A DC left paused by a run cut short is let go before it is removed.
  docker unpause "$N-dc" >/dev/null 2>&1
  # OPENDMT3_E2E_KEEP=1 leaves everything up to be looked at (removed by hand: the containers, volume and network
  # that carry $N).
  [ "${OPENDMT3_E2E_KEEP:-}" = 1 ] && { echo "kept: $N-* and $NET"; return; }
  docker rm -f "$N-kc" "$N-ldap" "$N-ldap-plain" "$N-dc" "$N-srv" "$N-tester" >/dev/null 2>&1
  docker volume rm "$N-srv-data" >/dev/null 2>&1
  docker network rm "$NET" >/dev/null 2>&1
}
trap finish EXIT
fail() { echo "FAIL: $*"; exit 1; }
# A made-up password for this run alone: letters, digits and a dash (Active Directory's complexity rules take it).
made() { python3 -c "import secrets; print('Odt3-' + secrets.token_urlsafe(12).replace('_', 'x') + '-9a')"; }
for name in KC_ADMIN KC_ALICE KC_BOB KC_SECRET KC_OTHER LDAP_ROOT LDAP_SVC LDAP_ALICE LDAP_BOB LDAP_CAROL LDAP_DAVE \
            AD_ADMIN AD_SVC AD_ALICE AD_BOB AD_CAROL AD_DAVE AD_ERIN AD_FRANK AD_LONG \
            KC_SITE KC_LONG1 KC_LONG2 KC_HELD KC_INVITED KC_OFF; do
  printf -v "$name" '%s' "$(made)"
done
# The new server's owner: a password as the game's keypad takes one (6 to 16 letters and digits).
OWNER=$(python3 -c "import secrets, string; print(''.join(secrets.choice(string.ascii_letters + string.digits)
for _ in range(12)))")

# ---- the images: the tests' Python, OpenLDAP, Samba (each from its Dockerfile here); Keycloak's official one
docker build -q -f "$HERE/Dockerfile.tester" -t "$N-tester:local" "$HERE" >/dev/null || fail "the tester image did not build"
docker build -q -f "$HERE/Dockerfile.slapd" -t "$N-slapd:local" "$HERE" >/dev/null || fail "the OpenLDAP image did not build"
docker build -q -f "$HERE/Dockerfile.samba" -t "$N-samba:local" "$HERE" >/dev/null || fail "the Samba image did not build"
docker image inspect "$KEYCLOAK" >/dev/null 2>&1 || docker pull -q "$KEYCLOAK" >/dev/null || fail "no $KEYCLOAK"
docker network create "$NET" >/dev/null || fail "the network $NET could not be made"

# ---- the run's certificates (OpenLDAP's, and an expired one), made with no network
docker run --rm --network none -v "$OUT/certs:/out" -v "$HERE:/setup:ro" "$N-tester:local" \
  python /setup/certs.py /out || fail "the certificates were not made"
sed -e "s|@ALICE@|$KC_ALICE|" -e "s|@BOB@|$KC_BOB|" -e "s|@SECRET@|$KC_SECRET|" -e "s|@OTHER@|$KC_OTHER|" \
  -e "s|@SITE@|$KC_SITE|" -e "s|@LONG1@|$KC_LONG1|" -e "s|@LONG2@|$KC_LONG2|" -e "s|@HELD@|$KC_HELD|" \
  -e "s|@INVITED@|$KC_INVITED|" -e "s|@OFF@|$KC_OFF|" "$HERE/realm.json" > "$OUT/realm/odt3-realm.json"

# ---- the three servers
docker run -d --name "$N-ldap" --cpus 2 --memory 512m --network "$NET" --network-alias ldap.odt3.test \
  --network-alias ldap-other.odt3.test -v "$HERE:/setup:ro" -v "$OUT/certs:/certs:ro" \
  -e LDAP_ROOT_PASSWORD="$LDAP_ROOT" -e LDAP_SVC_PASSWORD="$LDAP_SVC" -e LDAP_ALICE_PASSWORD="$LDAP_ALICE" \
  -e LDAP_BOB_PASSWORD="$LDAP_BOB" -e LDAP_CAROL_PASSWORD="$LDAP_CAROL" -e LDAP_DAVE_PASSWORD="$LDAP_DAVE" \
  "$N-slapd:local" >/dev/null || fail "OpenLDAP did not start"
# The same directory as many installs leave it: no memberOf overlay (its people's groups only on the groups' side).
docker run -d --name "$N-ldap-plain" --cpus 2 --memory 512m --network "$NET" --network-alias ldap-plain.odt3.test \
  -v "$HERE:/setup:ro" -v "$OUT/certs:/certs:ro" -e ODT3_MEMBEROF=0 \
  -e LDAP_ROOT_PASSWORD="$LDAP_ROOT" -e LDAP_SVC_PASSWORD="$LDAP_SVC" -e LDAP_ALICE_PASSWORD="$LDAP_ALICE" \
  -e LDAP_BOB_PASSWORD="$LDAP_BOB" -e LDAP_CAROL_PASSWORD="$LDAP_CAROL" -e LDAP_DAVE_PASSWORD="$LDAP_DAVE" \
  "$N-slapd:local" >/dev/null || fail "OpenLDAP without memberOf did not start"
docker run -d --name "$N-dc" --cpus 2 --memory 1g --network "$NET" --network-alias dc1.odt3.test \
  --network-alias dc-other.odt3.test --hostname dc1 -v "$HERE:/setup:ro" \
  -e AD_ADMIN_PASSWORD="$AD_ADMIN" -e AD_SVC_PASSWORD="$AD_SVC" -e AD_ALICE_PASSWORD="$AD_ALICE" \
  -e AD_BOB_PASSWORD="$AD_BOB" -e AD_CAROL_PASSWORD="$AD_CAROL" -e AD_DAVE_PASSWORD="$AD_DAVE" \
  -e AD_ERIN_PASSWORD="$AD_ERIN" -e AD_FRANK_PASSWORD="$AD_FRANK" -e AD_LONG_PASSWORD="$AD_LONG" \
  "$N-samba:local" >/dev/null || fail "Samba did not start"
# Keycloak on http (the sign-in flows) and on https with the run's authority, asking every https client for a
# certificate the run's clients authority signed (the providers' TLS: tests/server/test_oidc.py KeycloakTlsTest).
docker run -d --name "$N-kc" --cpus 2 --memory 1536m --network "$NET" --network-alias kc.odt3.test \
  --network-alias kc-other.odt3.test -v "$OUT/certs:/certs:ro" \
  -e KC_BOOTSTRAP_ADMIN_USERNAME=e2eadmin -e KC_BOOTSTRAP_ADMIN_PASSWORD="$KC_ADMIN" \
  -e KEYCLOAK_ADMIN=e2eadmin -e KEYCLOAK_ADMIN_PASSWORD="$KC_ADMIN" \
  -v "$OUT/realm:/opt/keycloak/data/import:ro" "$KEYCLOAK" start-dev --import-realm \
  --https-port=8443 --https-certificate-file=/certs/kc.pem --https-certificate-key-file=/certs/kc.key \
  --https-client-auth=required --truststore-paths=/certs/clients-ca.pem >/dev/null \
  || fail "Keycloak did not start"

# ---- each answers (OpenLDAP says so in its log; Samba's LDAPS is asked; Keycloak says it listens)
ready=
for _ in $(seq 1 180); do
  docker logs "$N-ldap" 2>&1 | grep -q ODT3-LDAP-READY && ready=ldap && break
  docker ps -q -f name="^$N-ldap$" | grep -q . || break
  sleep 1
done
[ "$ready" = ldap ] || fail "OpenLDAP did not get ready"
ready=
for _ in $(seq 1 180); do
  docker logs "$N-ldap-plain" 2>&1 | grep -q ODT3-LDAP-READY && ready=ldap && break
  docker ps -q -f name="^$N-ldap-plain$" | grep -q . || break
  sleep 1
done
[ "$ready" = ldap ] || fail "OpenLDAP without memberOf did not get ready"
ready=
for _ in $(seq 1 240); do
  docker exec -e LDAPTLS_REQCERT=never "$N-dc" ldapsearch -x -H ldaps://127.0.0.1 -b "" -s base dn >/dev/null 2>&1 \
    && ready=dc && break
  docker ps -q -f name="^$N-dc$" | grep -q . || break
  sleep 1
done
[ "$ready" = dc ] || fail "Samba did not get ready"
docker exec "$N-dc" cat /var/lib/samba/private/tls/ca.pem > "$OUT/certs/samba-ca.pem" || fail "no Samba authority"
ready=
for _ in $(seq 1 240); do
  docker logs "$N-kc" 2>&1 | grep -q "Listening on:" && ready=kc && break
  docker ps -q -f name="^$N-kc$" | grep -q . || break
  sleep 1
done
[ "$ready" = kc ] || fail "Keycloak did not get ready"

# ---- the tests, with the servers' addresses and the run's passwords (one list for every run of the tester)
ENV=(-e PYTHONDONTWRITEBYTECODE=1
  -e OPENDMT3_TEST_KEYCLOAK=http://kc.odt3.test:8080/realms/odt3 -e OPENDMT3_TEST_KEYCLOAK_ADMIN="$KC_ADMIN"
  -e OPENDMT3_TEST_KEYCLOAK_TLS=https://kc.odt3.test:8443/realms/odt3 -e OPENDMT3_TEST_CLIENT_CERT=/certs/client
  -e OPENDMT3_TEST_KEYCLOAK_ALICE="$KC_ALICE" -e OPENDMT3_TEST_KEYCLOAK_BOB="$KC_BOB"
  -e OPENDMT3_TEST_KEYCLOAK_SECRET="$KC_SECRET" -e OPENDMT3_TEST_KEYCLOAK_OTHER="$KC_OTHER"
  -e OPENDMT3_TEST_LDAP=ldap.odt3.test -e OPENDMT3_TEST_LDAP_CA=/certs/ca.pem
  -e OPENDMT3_TEST_LDAP_PLAIN=ldap-plain.odt3.test
  -e OPENDMT3_TEST_LDAP_SVC="$LDAP_SVC" -e OPENDMT3_TEST_LDAP_ALICE="$LDAP_ALICE"
  -e OPENDMT3_TEST_LDAP_BOB="$LDAP_BOB" -e OPENDMT3_TEST_LDAP_CAROL="$LDAP_CAROL"
  -e OPENDMT3_TEST_LDAP_DAVE="$LDAP_DAVE" -e OPENDMT3_TEST_EXPIRED=/certs/expired
  -e OPENDMT3_TEST_AD=dc1.odt3.test -e OPENDMT3_TEST_AD_CA=/certs/samba-ca.pem
  -e OPENDMT3_TEST_AD_ADMIN="$AD_ADMIN" -e OPENDMT3_TEST_AD_SVC="$AD_SVC" -e OPENDMT3_TEST_AD_ALICE="$AD_ALICE"
  -e OPENDMT3_TEST_AD_BOB="$AD_BOB" -e OPENDMT3_TEST_AD_CAROL="$AD_CAROL" -e OPENDMT3_TEST_AD_DAVE="$AD_DAVE"
  -e OPENDMT3_TEST_AD_ERIN="$AD_ERIN" -e OPENDMT3_TEST_AD_FRANK="$AD_FRANK" -e OPENDMT3_TEST_AD_LONG="$AD_LONG")
tester() {
  # The tester on the run's network as $N-tester (Keycloak's back-channel logout reaches it as tester.odt3.test).
  docker rm -f "$N-tester" >/dev/null 2>&1
  docker run --name "$N-tester" --cpus 2 --memory 1g --network "$NET" --network-alias tester.odt3.test \
    -v "$REPO:/src:ro" -v "$OUT/certs:/certs:ro" -v "$OUT:/out" "${ENV[@]}" "$N-tester:local" "$@"
}
if [ "${OPENDMT3_E2E_ONLY:-}" != first-run ]; then
tester python -m unittest -v tests.server.test_oidc tests.server.test_directory > "$OUT/tests.txt" 2>&1
STATUS=$?
tail -n 3 "$OUT/tests.txt"
# Every real-server class must have passed tests: a skip there means the run checked nothing of that server.
for class in KeycloakTest KeycloakTlsTest OpenLdapTest OpenLdapPlainTest SambaAdTest; do
  grep -q "\.$class\.test_.*\.\.\. ok$" "$OUT/tests.txt" || fail "no test of $class passed"
  if grep "\.$class\." "$OUT/tests.txt" | grep -q "skipped"; then fail "$class was skipped"; fi
done
[ "$STATUS" = 0 ] || fail "the tests failed (see $OUT/tests.txt)"

# ---- a crowd of sign-ins: on Samba (pooled connections, and one Directory each) and through Keycloak's page
tester python -m tests.e2e.auth.crowd /out/crowd.json > "$OUT/crowd.txt" 2>&1 \
  || fail "the crowd's run failed (see $OUT/crowd.txt)"
# ---- the directory stops answering (its container paused): sign-ins fail within the time limit, then the breaker
# answers at once without asking; once the DC is let go, the same sign-ins come back
docker pause "$N-dc" >/dev/null || fail "Samba could not be paused"
docker rm -f "$N-tester" >/dev/null 2>&1
docker run -d --name "$N-tester" --cpus 2 --memory 1g --network "$NET" --network-alias tester.odt3.test \
  -v "$REPO:/src:ro" -v "$OUT/certs:/certs:ro" -v "$OUT:/out" "${ENV[@]}" "$N-tester:local" \
  python -m tests.e2e.auth.crowd /out/paused.json paused /out >/dev/null || fail "the paused run did not start"
for _ in $(seq 1 240); do [ -f "$OUT/paused.done" ] && break; sleep 0.5; done
docker unpause "$N-dc" >/dev/null
touch "$OUT/unpaused"
PAUSED=$(docker wait "$N-tester")
docker logs "$N-tester" > "$OUT/paused.txt" 2>&1
[ "$PAUSED" = 0 ] || fail "the paused directory's run failed (see $OUT/paused.txt)"
python3 "$HERE/judge.py" "$OUT/crowd.json" "$OUT/paused.json" || exit 1
fi

# ---- the first time through on a new server: the server image from this tree, a new data volume, its owner made by
# its own command line (as ./dmt3 setup and the chart's init container make it), then served on the run's network
docker build -q -f "$REPO/packaging/docker/Dockerfile" -t "$N-server:local" "$REPO" >/dev/null \
  || fail "the server image did not build"
docker volume create "$N-srv-data" >/dev/null || fail "no data volume"
docker run --rm --network none -v "$N-srv-data:/data" "$N-server:local" --add-player BOSS --admin \
  --password "$OWNER" --setup-only > "$OUT/srv-setup.txt" 2>&1 || fail "the owner was not made (see srv-setup.txt)"
docker run -d --name "$N-srv" --cpus 2 --memory 1g --network "$NET" --network-alias srv.odt3.test \
  -v "$N-srv-data:/data" -e OPENDMT3_ADMIN_HOST=0.0.0.0 -e OPENDMT3_ADMIN_HOST_BIND=0.0.0.0 \
  -e OPENDMT3_SITE_ADDRESS=http://srv.odt3.test:4730 "$N-server:local" >/dev/null || fail "the server did not start"
ready=
for _ in $(seq 1 120); do
  docker exec "$N-srv" python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:4730/health', \
timeout=2)" >/dev/null 2>&1 && ready=srv && break
  sleep 1
done
[ "$ready" = srv ] || fail "the new server did not answer"
# The first-run driver's own: the new server's two sites, its owner, and the run's Keycloak people for it.
ENV+=(-e OPENDMT3_TEST_SITE=http://srv.odt3.test:4730 -e OPENDMT3_TEST_ADMIN_SITE=http://srv.odt3.test:4731
  -e OPENDMT3_TEST_OWNER="$OWNER" -e OPENDMT3_TEST_KEYCLOAK_SITE="$KC_SITE"
  -e OPENDMT3_TEST_KEYCLOAK_LONG1="$KC_LONG1" -e OPENDMT3_TEST_KEYCLOAK_LONG2="$KC_LONG2"
  -e OPENDMT3_TEST_KEYCLOAK_HELD="$KC_HELD" -e OPENDMT3_TEST_KEYCLOAK_INVITED="$KC_INVITED"
  -e OPENDMT3_TEST_KEYCLOAK_OFF="$KC_OFF")
tester python -m tests.e2e.auth.first_run /out > "$OUT/first-run.log" 2>&1
FIRST=$?
cat "$OUT/first-run.txt" 2>/dev/null
[ "$FIRST" = 0 ] || fail "the first time through failed (see $OUT/first-run.txt)"
echo "PASS: signing in through Keycloak, OpenLDAP (with and without memberOf) and Samba AD, a crowd of sign-ins, a"
echo "      directory that stops answering, and the first time through on a new server ($KEYCLOAK)"
