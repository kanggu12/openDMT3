#!/bin/bash
# Samba as an Active Directory DC for tests/e2e/auth/run.sh: a made-up domain (ODT3.TEST) provisioned at the first
# start, the made-up people and groups tests/server/test_directory.py SambaAdTest reads, then the DC in the foreground.
# Passwords come from the environment. Mounted at /setup.
set -eu
if [ ! -f /var/lib/samba/private/sam.ldb ]; then
  # Debian leaves a member server's smb.conf: the provision writes the DC's own.
  rm -f /etc/samba/smb.conf
  # The NT ACLs in a user.* attribute: an unprivileged container cannot write security.* ones.
  samba-tool domain provision --realm=ODT3.TEST --domain=ODT3 --server-role=dc --dns-backend=SAMBA_INTERNAL \
    --host-name=dc1 --adminpass="$AD_ADMIN_PASSWORD" --use-rfc2307 \
    --option="acl_xattr:security_acl_name = user.NTACL" >/tmp/provision.log 2>&1 \
    || { cat /tmp/provision.log; exit 1; }
  samba-tool user create svc-odt3 "$AD_SVC_PASSWORD" >/dev/null
  samba-tool user create alice "$AD_ALICE_PASSWORD" --given-name=Alice --surname=Example \
    --mail-address=alice@odt3.test >/dev/null
  samba-tool user create bob "$AD_BOB_PASSWORD" >/dev/null
  samba-tool user disable bob >/dev/null
  samba-tool user create carol "$AD_CAROL_PASSWORD" >/dev/null
  # dave's account expires now; erin must choose a new password before signing in anywhere.
  samba-tool user create dave "$AD_DAVE_PASSWORD" >/dev/null
  samba-tool user setexpiry dave --days=0 >/dev/null
  samba-tool user create erin "$AD_ERIN_PASSWORD" --must-change-at-next-login >/dev/null
  # frank is changed by the tests themselves (disabled, taken out of a group, deleted) for the standing check.
  samba-tool user create frank "$AD_FRANK_PASSWORD" >/dev/null
  # The longest sAMAccountName Active Directory takes (20 characters).
  samba-tool user create verylongname12345678 "$AD_LONG_PASSWORD" >/dev/null
  samba-tool group add dmt3-players >/dev/null
  samba-tool group add dmt3-admins >/dev/null
  samba-tool group add dmt3-ops >/dev/null
  samba-tool group addmembers dmt3-players alice,carol,frank,verylongname12345678 >/dev/null
  # carol is an admin only through the nested group: admins <- ops <- carol.
  samba-tool group addmembers dmt3-ops carol >/dev/null
  samba-tool group addmembers dmt3-admins dmt3-ops >/dev/null
fi
cp /opt/samba-version.txt /tmp/samba-version.txt
# The DC makes its own self-signed TLS certificate at its first start (private/tls/); run.sh copies its ca.pem out.
exec samba --foreground --no-process-group --debug-stdout
