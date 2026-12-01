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
    """A certificate and its key, as PEM text and as files in `where` (pem: the certificate's text when it is not the
    one `cert` gives: one cryptography would not make)."""

    def __init__(self, cert, key, where, name, pem=None):
        self.cert, self.key = cert, key
        self.cert_pem = pem or cert.public_bytes(serialization.Encoding.PEM).decode("ascii")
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


def authority(where, common="Made-up Arcade Root CA", days=3650, start=-1, ca=True, name="ca", serial=None):
    """A self-signed authority (ca=False: a self-signed server's own, no authority), valid from `start` days to
    `days` days from now. serial: its serial number when it is 0 or below (as a Samba domain controller's own
    authority has: outside RFC 5280, which cryptography's builder refuses to make)."""
    key = ec.generate_private_key(ec.SECP256R1())
    builder = (x509.CertificateBuilder().subject_name(_name(common)).issuer_name(_name(common))
               .public_key(key.public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(NOW + datetime.timedelta(days=start)).not_valid_after(NOW + datetime.timedelta(days=days))
               .add_extension(x509.BasicConstraints(ca=ca, path_length=None if ca else None), critical=True)
               # Its key's identifier, which RFC 5280 asks of an authority (Python 3.13's strict checks too).
               .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False))
    if ca:
        builder = builder.add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True,
                                                      content_commitment=False, key_encipherment=False,
                                                      data_encipherment=False, key_agreement=False,
                                                      encipher_only=False, decipher_only=False), critical=True)
    cert = builder.sign(key, hashes.SHA256())
    if serial is None:
        return Made(cert, key, where, name)
    return Made(cert, key, where, name, pem=_with_serial(cert, key, serial))


def _element(at, der):
    """(tag, where its content starts, where it ends) of the DER element starting at `at`."""
    tag, length, at = der[at], der[at + 1], at + 2
    if length & 0x80:
        # The long form: the length in the next (length & 0x7f) bytes.
        count = length & 0x7F
        length, at = int.from_bytes(der[at:at + count], "big"), at + count
    return tag, at, at + length


def _encoded(tag, content):
    """A DER element: its tag, its length (short form under 128, else long), its content."""
    size = len(content)
    if size < 0x80:
        return bytes([tag, size]) + content
    body = size.to_bytes((size.bit_length() + 7) // 8, "big")
    return bytes([tag, 0x80 | len(body)]) + body + content


def _with_serial(cert, key, serial):
    """The PEM of `cert` with its serial number replaced by `serial` (any integer, as two's complement), signed
    again with `key` (ECDSA, SHA-256: as the certificate was): what a Samba domain controller's own authority is."""
    import base64
    der = cert.public_bytes(serialization.Encoding.DER)
    _, body, _ = _element(0, der)
    # The certificate: the part signed (tbsCertificate), the signature's algorithm, the signature.
    _, tbs_start, tbs_end = _element(body, der)
    _, _, algorithm_end = _element(tbs_end, der)
    # In the part signed: its version ([0]), then its serial number (INTEGER).
    tag, _, version_end = _element(tbs_start, der)
    serial_tag, _, serial_end = _element(version_end, der)
    if tag != 0xA0 or serial_tag != 0x02:
        raise ValueError("not a version 3 certificate")
    number = serial.to_bytes(max(1, (serial.bit_length() + 8) // 8), "big", signed=True)
    tbs = _encoded(0x30, der[tbs_start:version_end] + _encoded(0x02, number) + der[serial_end:tbs_end])
    signature = key.sign(tbs, ec.ECDSA(hashes.SHA256()))
    whole = _encoded(0x30, tbs + der[tbs_end:algorithm_end] + _encoded(0x03, b"\x00" + signature))
    lines = base64.encodebytes(whole).decode("ascii").replace("\n", "")
    return ("-----BEGIN CERTIFICATE-----\n" + "\n".join(lines[i:i + 64] for i in range(0, len(lines), 64))
            + "\n-----END CERTIFICATE-----\n")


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
               # The authority's key named, which RFC 5280 asks (Python 3.13's strict checks too).
               .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(by.key.public_key()), critical=False)
               .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH if client
                                                     else ExtendedKeyUsageOID.SERVER_AUTH]), critical=False))
    if alternatives and not client:
        builder = builder.add_extension(x509.SubjectAlternativeName(alternatives), critical=False)
    return Made(builder.sign(by.key, hashes.SHA256()), key, where, name)


class Server:
    """A TLS server on this PC for one connection at a time: its certificate `leaf`; with `clients` (an authority's
    Made), a client certificate signed by it asked for. Each connection is answered b"ok" once its handshake ends; one
    whose handshake it refuses is closed only once the client has closed it (handshake())."""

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
            tls = handshake(self.context, raw)
            if tls is None:
                # Refused: its alert read by the client, which has closed the connection since.
                continue
            with tls:
                try:
                    tls.sendall(b"ok")
                except OSError:
                    # The client left before the answer: nothing more to do for it.
                    pass

    def ask(self, made, host="localhost"):
        """One connection with the client context `made`, to `host` (the name its certificate is checked for): what
        the server said."""
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as raw:
            with made.wrap_socket(raw, server_hostname=host) as tls:
                return tls.recv(16)

    def close(self):
        self.socket.close()


def handshake(context, raw):
    """A TLS server's side of an accepted connection `raw` (the made-up servers' here and test_oidc's): the TLS socket
    once the handshake passes, or None once a handshake it refused (no client certificate, one it does not trust) is
    over. A refusal ends in TLS's alert, which the client reads after it believes its own handshake done (TLS 1.3)
    and has sent its first request (a directory's bind or search, an HTTP request): what the client sends is read
    until the client closes, so the close is never a reset. A reset loses the alert on its way: Windows drops what a
    reset connection had not read yet, and the client heard "connection reset" or the connection end where a real
    server's words would be read."""
    # A second handle on the connection: a refused handshake closes the TLS socket at once (wrap_socket's own close),
    # and what the client sends after it is read through this one.
    spare = raw.dup()
    try:
        return context.wrap_socket(raw, server_side=True)
    except (ssl.SSLError, OSError):
        # Refused, its alert sent: the client's request read until it closes (it does once it reads the alert).
        _drain(spare)
        return None
    finally:
        # The TLS socket has a handle of its own: this one's work is done either way.
        spare.close()


def _drain(connection, wait=5):
    """Read a connection until its other end closes it (or `wait` seconds pass with nothing new, or it fails)."""
    try:
        connection.settimeout(wait)
        # recv's b"" is the other end's close.
        while connection.recv(4096):
            pass
    except OSError:
        # Reset, timed out: nothing more to read either way.
        pass
