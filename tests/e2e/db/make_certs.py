"""The certificates of tests/e2e/db/run.sh's TLS servers, made by an internal CA of the run's own (made-up names):
the CA, a server certificate for each server's host name, a client certificate for PostgreSQL's user odt3cert, and
PostgreSQL's pg_hba.conf asking that user for one. Each key its server's user's alone (uid 999 in the three images).

    python tests/e2e/db/make_certs.py FOLDER HOST...      (in the tests' container: the tree at /src)
"""

import os
import sys

sys.path.insert(0, os.getcwd())

from tests.server import tls_fixtures as fx  # noqa: E402

# The servers' own user in the postgres, mysql and mariadb images.
SERVER_UID = 999

where, hosts = sys.argv[1], sys.argv[2:]
os.makedirs(where, exist_ok=True)
ca = fx.authority(where, "Made-up Database Root CA", name="ca")
for host in hosts:
    made = fx.signed(where, ca, common=host, names=(host,), name=host)
    # The key read by the server's own user alone, its certificate by anyone.
    os.chown(made.key_file, SERVER_UID, SERVER_UID)
    os.chmod(made.key_file, 0o600)
    os.chown(made.cert_file, SERVER_UID, SERVER_UID)
    os.chmod(made.cert_file, 0o644)
client = fx.signed(where, ca, common="odt3cert", client=True, name="client")
os.chmod(client.key_file, 0o600)
os.chmod(ca.cert_file, 0o644)
# PostgreSQL: the user odt3cert signs in with its certificate alone (its common name is its name), everyone else with
# a password, over TLS or not: md5, which signs in with SCRAM where the password is kept as SCRAM (14 and later) and
# with MD5 where it is kept so (13, the oldest taken).
with open(os.path.join(where, "pg_hba.conf"), "w", encoding="ascii") as f:
    f.write("local all all trust\n"
            "hostssl all odt3cert all cert\n"
            "hostssl all all all md5\n"
            "host all all all md5\n")
os.chmod(os.path.join(where, "pg_hba.conf"), 0o644)
os.chown(os.path.join(where, "pg_hba.conf"), SERVER_UID, SERVER_UID)
print("made", ", ".join(hosts))
