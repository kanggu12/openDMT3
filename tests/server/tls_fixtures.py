"""An internal certificate authority made for the tests (cryptography): authorities, servers' certificates signed by
them (for localhost, valid, expired, for another name), client certificates, and a TLS server on this PC that
answers one connection. Made-up names only."""

import datetime
import os
import socket
import ssl
import threading

try:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
    HAVE = True
except ImportError:
    HAVE = False

NOW = datetime.datetime.now(datetime.timezone.utc)


class Made:
    """A certificate and its key, as PEM text and as files in `where`."""

    def __init__(self, cert, key, where, name):
        self.cert, self.key = cert, key
        self.cert_pem = cert.public_bytes(serialization.Encoding.PEM).decode("ascii")
        self.key_pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                         serialization.NoEncryption()).decode("ascii")
        self.cert_file = os.path.join(where, name + ".crt")
        self.key_file = os.path.join(where, name + ".key")
        for path, text in ((self.cert_file, self.cert_pem), (self.key_file, self.key_pem)):
            with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="ascii") as f:
                f.write(text)


def _name(common):
    return x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Made-up Arcade"),
                      x509.NameAttribute(NameOID.COMMON_NAME, common)])


def authority(where, common="Made-up Arcade Root CA", days=3650, start=-1, ca=True, name="ca"):
    """A self-signed authority (ca=False: a self-signed server's own, no authority), valid from `start` days to
    `days` days from now."""
    key = ec.generate_private_key(ec.SECP256R1())
    builder = (x509.CertificateBuilder().subject_name(_name(common)).issuer_name(_name(common))
               .public_key(key.public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(NOW + datetime.timedelta(days=start)).not_valid_after(NOW + datetime.timedelta(days=days))
               .add_extension(x509.BasicConstraints(ca=ca, path_length=None if ca else None), critical=True))
    if ca:
        builder = builder.add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True,
                                                      content_commitment=False, key_encipherment=False,
                                                      data_encipherment=False, key_agreement=False,
                                                      encipher_only=False, decipher_only=False), critical=True)
    return Made(builder.sign(key, hashes.SHA256()), key, where, name)


def signed(where, by, common="localhost", names=("localhost",), days=365, start=-1, client=False, name="leaf"):
    """A certificate signed by the authority `by`: a server's for `names` (DNS names, or IP addresses), or a
    client's."""
    import ipaddress
    key = ec.generate_private_key(ec.SECP256R1())
    alternatives = []
    for entry in names:
        try:
            alternatives.append(x509.IPAddress(ipaddress.ip_address(entry)))
        except ValueError:
            alternatives.append(x509.DNSName(entry))
    builder = (x509.CertificateBuilder().subject_name(_name(common)).issuer_name(by.cert.subject)
               .public_key(key.public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(NOW + datetime.timedelta(days=start)).not_valid_after(NOW + datetime.timedelta(days=days))
               .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
               .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH if client
                                                     else ExtendedKeyUsageOID.SERVER_AUTH]), critical=False))
    if alternatives and not client:
        builder = builder.add_extension(x509.SubjectAlternativeName(alternatives), critical=False)
    return Made(builder.sign(by.key, hashes.SHA256()), key, where, name)


class Server:
    """A TLS server on this PC for one connection at a time: its certificate `leaf`; with `clients` (an authority's
    Made), a client certificate signed by it asked for. Each connection is answered b"ok" once its handshake ends."""

    def __init__(self, leaf, clients=None):
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(leaf.cert_file, leaf.key_file)
        if clients is not None:
            self.context.verify_mode = ssl.CERT_REQUIRED
            self.context.load_verify_locations(cafile=clients.cert_file)
        self.socket = socket.socket()
        self.socket.bind(("127.0.0.1", 0))
        self.socket.listen(4)
        self.port = self.socket.getsockname()[1]
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        while True:
            try:
                raw, _ = self.socket.accept()
            except OSError:
                return
            try:
                with self.context.wrap_socket(raw, server_side=True) as tls:
                    tls.sendall(b"ok")
            except (ssl.SSLError, OSError):
                pass

    def ask(self, made, host="localhost"):
        """One connection with the client context `made`, to `host` (the name its certificate is checked for): what
        the server said."""
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as raw:
            with made.wrap_socket(raw, server_hostname=host) as tls:
                return tls.recv(16)

    def close(self):
        self.socket.close()
