"""The certificates of tests/e2e/auth/run.sh, made up for one run: an authority and, signed by it, the OpenLDAP
server's certificate (ldap.odt3.test) and one whose time is over (for the expired-certificate test).

    python certs.py OUT_DIR      (run in the tester image, which has cryptography)

Writes ca.pem, ldap.pem, ldap.key, expired.pem and expired.key into OUT_DIR. Nothing here is a real name or key.
"""

import datetime
import os
import sys

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID


def write(path, data):
    with open(path, "wb") as f:
        f.write(data)
    # The keys are read by slapd's own user in its container, which runs as another user than this one.
    os.chmod(path, 0o644)


def main(out):
    os.makedirs(out, exist_ok=True)
    now = datetime.datetime.now(datetime.timezone.utc)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "odt3 e2e authority")])
    ca = (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name).public_key(ca_key.public_key())
          .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
          .not_valid_after(now + datetime.timedelta(days=7))
          .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
          .sign(ca_key, hashes.SHA256()))
    write(os.path.join(out, "ca.pem"), ca.public_bytes(serialization.Encoding.PEM))
    for name, start, end in (("ldap", now - datetime.timedelta(days=1), now + datetime.timedelta(days=7)),
                             ("expired", now - datetime.timedelta(days=10), now - datetime.timedelta(days=1))):
        key = ec.generate_private_key(ec.SECP256R1())
        # The OpenLDAP container's name on the run's network; the expired one answers as localhost inside the tester.
        names = ["ldap.odt3.test"] if name == "ldap" else ["localhost"]
        cert = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, names[0])]))
                .issuer_name(ca_name).public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(start).not_valid_after(end)
                .add_extension(x509.SubjectAlternativeName([x509.DNSName(n) for n in names]), critical=False)
                .sign(ca_key, hashes.SHA256()))
        write(os.path.join(out, name + ".pem"), cert.public_bytes(serialization.Encoding.PEM))
        write(os.path.join(out, name + ".key"), key.private_bytes(serialization.Encoding.PEM,
                                                                  serialization.PrivateFormat.PKCS8,
                                                                  serialization.NoEncryption()))


if __name__ == "__main__":
    main(sys.argv[1])
