#!/bin/bash
# OpenLDAP for tests/e2e/auth/run.sh: a new directory at every start from slapd-config.ldif and slapd-data.ldif, TLS
# with the run's own certificate (/certs), the made-up passwords from the environment. Mounted at /setup.
set -eu
rm -rf /etc/ldap/slapd.d /var/lib/ldap
mkdir -p /etc/ldap/slapd.d /var/lib/ldap /run/slapd /etc/ldap/tls
# slapd drops to its own user, which must read the key; the mounted copy belongs to whoever made it.
cp /certs/ca.pem /certs/ldap.pem /certs/ldap.key /etc/ldap/tls/
chown -R openldap:openldap /etc/ldap/tls
chmod 600 /etc/ldap/tls/ldap.key
sed "s|@ROOTPW@|$(slappasswd -s "$LDAP_ROOT_PASSWORD")|" /setup/slapd-config.ldif > /tmp/config.ldif
if [ "${ODT3_MEMBEROF:-1}" = 0 ]; then
  # A directory as many installs leave it: no memberOf overlay (its module, its entry), the password policy then the
  # first overlay. Its people's groups are only on the groups' side (member, memberUid).
  awk '/^dn: olcOverlay=\{0\}memberof,/ {skip = 1} skip && /^$/ {skip = 0; next} skip {next}
       /^olcModuleLoad: memberof$/ {next} {print}' /tmp/config.ldif \
    | sed -e 's/olcOverlay={1}ppolicy/olcOverlay={0}ppolicy/' -e 's/^olcOverlay: {1}ppolicy/olcOverlay: {0}ppolicy/' \
          -e 's/^olcDbIndex: member,memberOf,memberUid eq$/olcDbIndex: member,memberUid eq/' \
    > /tmp/config-plain.ldif
  mv /tmp/config-plain.ldif /tmp/config.ldif
fi
slapadd -n 0 -F /etc/ldap/slapd.d -l /tmp/config.ldif
chown -R openldap:openldap /etc/ldap/slapd.d /var/lib/ldap /run/slapd
slapd -h "ldap:/// ldaps:/// ldapi:///" -u openldap -g openldap -F /etc/ldap/slapd.d -d 256 &
SLAPD=$!
for _ in $(seq 1 100); do
  ldapsearch -Q -Y EXTERNAL -H ldapi:/// -b cn=config -s base dn >/dev/null 2>&1 && break
  sleep 0.1
done
# The entries through the running server, so the memberOf overlay writes memberOf on each member.
sed -e "s|@SVC@|$(slappasswd -s "$LDAP_SVC_PASSWORD")|" \
    -e "s|@ALICE@|$(slappasswd -s "$LDAP_ALICE_PASSWORD")|" \
    -e "s|@BOB@|$(slappasswd -s "$LDAP_BOB_PASSWORD")|" \
    -e "s|@CAROL@|$(slappasswd -s "$LDAP_CAROL_PASSWORD")|" \
    -e "s|@DAVE@|$(slappasswd -s "$LDAP_DAVE_PASSWORD")|" /setup/slapd-data.ldif > /tmp/data.ldif
ldapadd -x -H ldapi:/// -D cn=admin,dc=odt3,dc=test -w "$LDAP_ROOT_PASSWORD" -f /tmp/data.ldif >/dev/null
# dave locked for good by the password policy, as an admin locks a person (pwdAccountLockedTime 000001010000Z).
ldapmodify -x -H ldapi:/// -D cn=admin,dc=odt3,dc=test -w "$LDAP_ROOT_PASSWORD" >/dev/null <<'EOF'
dn: uid=dave,ou=people,dc=odt3,dc=test
changetype: modify
add: pwdAccountLockedTime
pwdAccountLockedTime: 000001010000Z
EOF
echo "ODT3-LDAP-READY"
wait "$SLAPD"
