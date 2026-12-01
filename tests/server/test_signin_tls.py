"""SIGN-37 to SIGN-42: the sign-in providers on every outgoing connection's TLS (db/tls.py, server/trust.py), with an
internal certificate authority made in the tests (tls_fixtures.py). A provider in verify mode trusts the system's
authorities, the server's trusted ones (the data folder's certs/) and its own file (tls_ca, or the older ca_file);
mode on takes a certificate as it comes; a failure says which as tls.explain()'s code (an unknown authority, another
name, an expired certificate, a client certificate asked for) and stays as the provider's last failure; a client
certificate and its key are checked as a pair before they are kept, and written as the data folder's files, the key
its owner's alone; the providers are made again when the trusted authorities or their own file change; their own
files are listed beside the trusted authorities (the Server tab's); a provider that refuses the handshake over a client
certificate is said to ask for one when none was sent, and to refuse it when one was (SIGN-62)."""

import os
import shutil
import socket
import ssl
import stat
import tempfile
import threading
import time
import unittest

from opendmt3.server import settings as st
from opendmt3.server import trust
from opendmt3.server.services import providers as pv
from opendmt3.server.services import reach
from tests.server import tls_fixtures as fx

try:
    # The clients bring their libraries (PyJWT and cryptography, ldap3) with them.
    import ldap3
    from tests.server.test_oidc import FakeProvider
    CLIENTS = True
except ImportError:
    CLIENTS = False

# The client of this server at the made-up provider.
CLIENT = "opendmt3"


class Base(unittest.TestCase):
    """A data folder, an internal authority with a certificate of the made-up provider's (for localhost), another
    authority for client certificates, and a client certificate it signed."""

    def setUp(self):
        self.data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.data)
        self.where = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.where)
        self.ca = fx.authority(self.where)
        self.leaf = fx.signed(self.where, self.ca, names=("localhost",))
        self.clients_ca = fx.authority(self.where, common="Made-up Arcade Clients CA", name="clients-ca")
        self.client = fx.signed(self.where, self.clients_ca, common="opendmt3-server", client=True, name="client")

    def made(self, key):
        """The provider `key` as load() makes it now."""
        return {p.key: p for p in pv.load(self.data, environ={})}[key]


class AlertServer:
    """A TLS server on this PC that answers every client's hello with one fatal alert (TLS's alert record: content type
    21, the record's version, length 2, level 2 = fatal, the alert's number), as a provider that refuses a connection
    over its client certificate does: Keycloak before 26 answers a connection without one with "bad certificate"
    (42), where 26 says "certificate required" (116)."""

    def __init__(self, alert):
        self.alert = alert
        self.socket = socket.create_server(("127.0.0.1", 0))
        self.port = self.socket.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                raw, _ = self.socket.accept()
            except OSError:
                # Closed: the test is over.
                return
            with raw:
                try:
                    raw.settimeout(5)
                    # The hello's record whole (its header says its length), so nothing unread makes the close a reset.
                    header = self._read(raw, 5)
                    self._read(raw, int.from_bytes(header[3:5], "big"))
                    raw.sendall(bytes([21, 3, 3, 0, 2, 2, self.alert]))
                except OSError:
                    pass

    @staticmethod
    def _read(raw, size):
        """`size` bytes from the connection, however TCP cut them."""
        got = b""
        while len(got) < size:
            part = raw.recv(size - len(got))
            if not part:
                raise OSError("closed")
            got += part
        return got

    def close(self):
        self.socket.close()


@unittest.skipUnless(fx.HAVE, "needs the cryptography package")
class PairTest(Base):
    """A client certificate and its key: both or neither, the key the certificate's, kept as the settings model keeps
    a PEM (shown as its facts) and a secret (never read back)."""

    def test_a_certificate_without_its_key_or_with_another_key_is_never_kept(self):
        # SIGN-37
        pv.add(self.data, "keycloak", "oidc", {"issuer": "https://localhost:1/realms/odt3", "client_id": CLIENT},
               environ={})
        with self.assertRaises(st.SettingsError):
            pv.change(self.data, "keycloak", {"tls_cert": self.client.cert_pem}, environ={})
        other = fx.signed(self.where, self.clients_ca, common="another", client=True, name="another")
        with self.assertRaises(st.SettingsError) as caught:
            pv.change(self.data, "keycloak", {"tls_cert": self.client.cert_pem, "tls_key": other.key_pem},
                      environ={})
        self.assertIn("does not match", str(caught.exception))
        pv.change(self.data, "keycloak", {"tls_cert": self.client.cert_pem, "tls_key": self.client.key_pem},
                  environ={})
        fields = {f["key"].rsplit(".", 1)[1]: f for f in pv.view(self.data, environ={})["providers"][0]["fields"]}
        # The certificate as its facts, the key as whether it is set: neither as its text.
        self.assertIn("opendmt3-server, valid until", fields["tls_cert"]["value"])
        self.assertNotIn("BEGIN", fields["tls_cert"]["value"])
        self.assertEqual((fields["tls_key"]["set"], "value" in fields["tls_key"]), (True, False))
        # Taking one away alone is refused; both together go.
        with self.assertRaises(st.SettingsError):
            pv.change(self.data, "keycloak", {"tls_key": None}, environ={})
        pv.change(self.data, "keycloak", {"tls_cert": None, "tls_key": None}, environ={})

    def test_the_authority_file_under_its_older_name_is_read_and_kept_under_the_new_one(self):
        # SIGN-38
        pv.add(self.data, "corp-ad", "ldap", {"urls": "ldaps://localhost:1", "base": "DC=example,DC=test",
                                              "ca_file": self.ca.cert_file}, environ={})
        fields = {f["key"].rsplit(".", 1)[1]: f for f in pv.view(self.data, environ={})["providers"][0]["fields"]}
        self.assertEqual(fields["tls_ca"]["value"], self.ca.cert_file)
        self.assertNotIn("ca_file", fields)
        # A file the environment names under the older name is the deployment's, shown under the new one.
        environ = {"OPENDMT3_SIGNIN_PROVIDERS": "corp-ad", "OPENDMT3_SIGNIN_CORP_AD_KIND": "ldap",
                   "OPENDMT3_SIGNIN_CORP_AD_CA_FILE": "/etc/opendmt3/corp-ca.pem"}
        fields = {f["key"].rsplit(".", 1)[1]: f for f in pv.view(self.data, environ=environ)["providers"][0]["fields"]}
        self.assertEqual((fields["tls_ca"]["value"], fields["tls_ca"]["fixed_by"]),
                         ("/etc/opendmt3/corp-ca.pem", "OPENDMT3_SIGNIN_CORP_AD_CA_FILE"))
        # Kept again by the new name: the older one leaves the files.
        pv.change(self.data, "corp-ad", {"tls_ca": self.leaf.cert_file}, environ={})
        model, _ = pv._model(self.data, {})
        self.assertEqual((model.get("signin.corp-ad.tls_ca"), model.get("signin.corp-ad.ca_file")),
                         (self.leaf.cert_file, None))

    @unittest.skipUnless(CLIENTS, "needs PyJWT, cryptography and ldap3")
    def test_tls_that_cannot_be_made_says_why_with_its_code(self):
        # SIGN-39
        pv.add(self.data, "corp-ad", "ldap", {"urls": "ldaps://localhost:1", "base": "DC=example,DC=test",
                                              "tls_ca": os.path.join(self.data, "no-such-ca.pem")}, environ={})
        pv.add(self.data, "plain", "ldap", {"urls": "ldaps://localhost:1", "base": "DC=example,DC=test",
                                            "tls": "off"}, environ={})
        pv.add(self.data, "keycloak", "oidc", {"issuer": "https://localhost:1/realms/odt3", "client_id": CLIENT,
                                               "tls": "off"}, environ={})
        made = {p.key: p for p in pv.load(self.data, environ={})}
        self.assertEqual((made["corp-ad"].client, made["corp-ad"].tls_code), (None, "unreadable"))
        self.assertIn("no-such-ca.pem", made["corp-ad"].problem)
        # TLS off cannot reach an ldaps:// or an https:// address.
        self.assertIn("always TLS", made["plain"].problem)
        self.assertIn("always TLS", made["keycloak"].problem)


@unittest.skipUnless(CLIENTS and fx.HAVE, "needs PyJWT, cryptography and ldap3")
class OidcTlsTest(Base):
    """An OpenID Connect provider over https with the internal authority's certificate."""

    def serve(self, leaf=None, clients=None):
        leaf = leaf or self.leaf
        fake = FakeProvider(tls=(leaf.cert_file, leaf.key_file), clients=clients)
        self.addCleanup(fake.close)
        return fake

    def provider(self, fake, **fields):
        pv.add(self.data, "keycloak", "oidc", dict({"issuer": fake.issuer, "client_id": CLIENT}, **fields), environ={})
        return self.made("keycloak")

    def test_verify_trusts_its_own_file_or_the_trusted_authorities(self):
        # SIGN-40
        fake = self.serve()
        made = self.provider(fake)
        with self.assertRaises(reach.Unreachable) as caught:
            made.client.discovery()
        # Its words in a failure's line: what this system raised, read where the run is.
        self.assertEqual((caught.exception.reason, caught.exception.code), ("tls", "unknown_authority"),
                         str(caught.exception))
        # The failure stays as the provider's last, for its Connection row.
        self.assertEqual(made.client.failure[1].code, "unknown_authority")
        # Its own file: the provider is made again, and trusted.
        pv.change(self.data, "keycloak", {"tls_ca": self.ca.cert_file}, environ={})
        mended = self.made("keycloak")
        self.assertIsNot(mended.client, made.client)
        self.assertEqual(mended.client.discovery()["issuer"], fake.issuer)
        self.assertIsNone(mended.client.failure)
        # The server's trusted authorities instead (the Server tab's): made again when they change, and trusted.
        pv.change(self.data, "keycloak", {"tls_ca": None}, environ={})
        before = self.made("keycloak")
        trust.add(self.data, self.ca.cert_pem)
        after = self.made("keycloak")
        self.assertIsNot(after.client, before.client)
        self.assertEqual(after.client.discovery()["issuer"], fake.issuer)

    def test_mode_on_takes_another_name_as_it_comes_verify_says_which(self):
        # SIGN-41
        other = fx.signed(self.where, self.ca, names=("other.example.test",), name="other")
        expired = fx.signed(self.where, self.ca, names=("localhost",), days=-1, start=-30, name="expired")
        for leaf, code in ((other, "name_mismatch"), (expired, "expired")):
            with self.subTest(code=code):
                fake = self.serve(leaf)
                made = self.provider(fake, tls_ca=self.ca.cert_file)
                with self.assertRaises(reach.Unreachable) as caught:
                    made.client.discovery()
                self.assertEqual((caught.exception.code, caught.exception.host), (code, "localhost"),
                                 str(caught.exception))
                pv.change(self.data, "keycloak", {"tls": "on"}, environ={})
                self.assertEqual(self.made("keycloak").client.discovery()["issuer"], fake.issuer)
                pv.remove(self.data, "keycloak", environ={})

    def test_a_client_certificate_the_provider_asks_for(self):
        # SIGN-42
        fake = self.serve(clients=self.clients_ca.cert_file)
        made = self.provider(fake, tls_ca=self.ca.cert_file)
        with self.assertRaises(reach.Unreachable) as caught:
            made.client.discovery()
        # Its words in a failure's line (GitHub's Windows runner once said "other" here: the made-up provider closed
        # the refused connection with the request unread, and the reset dropped the alert; it reads until the client
        # closes now, tls_fixtures.handshake).
        self.assertEqual((caught.exception.reason, caught.exception.code), ("tls", "client_cert_required"),
                         str(caught.exception))
        pv.change(self.data, "keycloak", {"tls_cert": self.client.cert_pem, "tls_key": self.client.key_pem},
                  environ={})
        self.assertEqual(self.made("keycloak").client.discovery()["issuer"], fake.issuer)
        # Written as the data folder's files, the key its owner's alone.
        folder = os.path.join(trust.folder(self.data), trust.CLIENT)
        self.assertEqual(sorted(os.listdir(folder)), ["signin-keycloak.crt", "signin-keycloak.key"])
        if os.name != "nt":
            # File modes are POSIX's (Windows keeps none to check).
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(folder, "signin-keycloak.key")).st_mode), 0o600)


@unittest.skipUnless(CLIENTS and fx.HAVE, "needs PyJWT, cryptography and ldap3")
class DirectoryTlsTest(Base):
    """A directory's LDAPS on a made-up TLS server (tls_fixtures.Server, which answers each handshake): the handshake
    with the server's own context, its name checked, a client certificate it asks for."""

    def provider(self, url, **fields):
        pv.add(self.data, "corp-ad", "ldap", dict({"urls": url, "base": "DC=example,DC=test", "connect_timeout": 2,
                                                   "answer_timeout": 2}, **fields), environ={})
        made = self.made("corp-ad")
        self.addCleanup(made.client.close)
        return made

    def look(self, made):
        """A search on the service's connection (the handshake, then a read)."""
        client = made.client
        return client._with(client._service, lambda c: client._search(c, "", "(objectClass=*)", ["1.1"],
                                                                     scope=ldap3.BASE))

    def test_ldaps_with_the_servers_context_its_name_checked(self):
        # SIGN-43
        server = fx.Server(self.leaf)
        self.addCleanup(server.close)
        good = self.provider("ldaps://localhost:%d" % server.port, tls_ca=self.ca.cert_file)
        good.client._open(None, None).unbind()
        pv.remove(self.data, "corp-ad", environ={})
        for url, fields, code in (("ldaps://localhost:%d" % server.port, {}, "unknown_authority"),
                                  ("ldaps://127.0.0.1:%d" % server.port, {"tls_ca": self.ca.cert_file},
                                   "name_mismatch")):
            with self.subTest(code=code):
                made = self.provider(url, **fields)
                try:
                    with self.assertRaises(reach.Unreachable) as caught:
                        self.look(made)
                    # Its words in a failure's line: what this system raised, read where the run is.
                    self.assertEqual((caught.exception.reason, caught.exception.code), ("tls", code),
                                     str(caught.exception))
                    self.assertEqual(made.client.failure[1].code, code)
                finally:
                    # Gone whatever the subtest found: the next one adds it again (else it fails as already there).
                    pv.remove(self.data, "corp-ad", environ={})
        # Mode on: the same name taken as it comes.
        self.provider("ldaps://127.0.0.1:%d" % server.port, tls="on").client._open(None, None).unbind()

    def test_a_client_certificate_the_directory_asks_for(self):
        # SIGN-44
        server = fx.Server(self.leaf, clients=self.clients_ca)
        self.addCleanup(server.close)
        made = self.provider("ldaps://localhost:%d" % server.port, tls_ca=self.ca.cert_file)
        with self.assertRaises(reach.Unreachable) as caught:
            self.look(made)
        self.assertEqual((caught.exception.reason, caught.exception.code), ("tls", "client_cert_required"),
                         str(caught.exception))
        pv.change(self.data, "corp-ad", {"tls_cert": self.client.cert_pem, "tls_key": self.client.key_pem},
                  environ={})
        # The handshake passes: what fails then is the made-up server's answer, which is no LDAP.
        with self.assertRaises(reach.Unreachable) as caught:
            self.look(self.made("corp-ad"))
        self.assertIsNone(caught.exception.code, caught.exception)

    def test_the_handshakes_failure_is_said_though_another_address_timed_out(self):
        # SIGN-73: a name with two addresses (localhost on Windows: ::1, then 127.0.0.1, where a connect to ::1 that
        # nothing listens on outlasts a two-second connect timeout) fails on each, and ldap3 says both in one error:
        # the handshake's failure on the address that answered is said, not the other's "timed out".
        from ldap3.core import exceptions as ldap_errors
        from opendmt3.server.services import directory
        met = ssl.SSLCertVerificationError(1, "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: unable to "
                                              "get local issuer certificate")
        met.verify_code, met.verify_message = 20, "unable to get local issuer certificate"
        # ldap3's own words for the two (its base strategy's open: each address's error and the address).
        both = ldap_errors.LDAPSocketOpenError("unable to open socket", [
            (ldap_errors.LDAPSocketOpenError("socket connection error while opening: timed out"), ("::1", 636, 0, 0)),
            (ldap_errors.LDAPSocketOpenError("socket ssl wrapping error: %s" % met), ("127.0.0.1", 636))])
        said = directory._unreachable("localhost", both, met, None)
        self.assertEqual((said.reason, said.code, said.host), ("tls", "unknown_authority", "localhost"))
        # No handshake met (every address timed out): the directory did not answer.
        alone = ldap_errors.LDAPSocketOpenError("socket connection error while opening: timed out")
        self.assertEqual((directory._unreachable("localhost", alone).reason, directory._unreachable(
            "localhost", alone).code), ("network", None))


@unittest.skipUnless(CLIENTS and fx.HAVE, "needs PyJWT, cryptography and ldap3")
class RefusedOverClientCertificateTest(Base):
    """A provider that refuses the handshake over a client certificate with TLS's "bad certificate" alert (Keycloak 24
    and 25 answer a connection without one so): asked for one when this side sent none, the one sent refused when it
    sent one, for an OpenID Connect provider and a directory alike (SIGN-62)."""

    def refusal(self, kind, address, **fields):
        """The (reason, code) of the provider's first call, made as load() makes it with `fields`."""
        values = ({"issuer": address, "client_id": CLIENT} if kind == "oidc" else
                  {"urls": address, "base": "DC=example,DC=test", "connect_timeout": 2, "answer_timeout": 2})
        pv.add(self.data, "p", kind, dict(values, tls_ca=self.ca.cert_file, **fields), environ={})
        client = self.made("p").client
        with self.assertRaises(reach.Unreachable) as caught:
            if kind == "oidc":
                client.discovery()
            else:
                self.addCleanup(client.close)
                # The service's first connection: the handshake meets the alert.
                client._with(client._service, lambda c: None)
        pv.remove(self.data, "p", environ={})
        # Its words for a failure's line (what this system raised).
        self.words = str(caught.exception)
        return caught.exception.reason, caught.exception.code

    def test_a_refusal_over_a_client_certificate_says_whether_one_was_sent(self):
        # SIGN-62
        server = AlertServer(42)
        self.addCleanup(server.close)
        pair = {"tls_cert": self.client.cert_pem, "tls_key": self.client.key_pem}
        for kind, address in (("oidc", "https://localhost:%d/realms/odt3" % server.port),
                              ("ldap", "ldaps://localhost:%d" % server.port)):
            with self.subTest(kind=kind):
                # None sent: the provider is asking for one (the admin's next step is to add one).
                self.assertEqual(self.refusal(kind, address), ("tls", "client_cert_required"), self.words)
                # One sent: that one is refused (its authority is not one the provider trusts).
                self.assertEqual(self.refusal(kind, address, **pair), ("tls", "client_cert_refused"), self.words)
        # A client made outside the settings model makes its own context, with no client certificate in it.
        from opendmt3.server.services import oidc
        with self.assertRaises(reach.Unreachable) as caught:
            oidc.Provider(oidc.Settings("https://localhost:%d/realms/odt3" % server.port, CLIENT,
                                        ca=self.ca.cert_pem)).discovery()
        self.assertEqual(caught.exception.code, "client_cert_required")
        # "Certificate required" (Keycloak 26's answer) says that whatever was sent.
        asked = AlertServer(116)
        self.addCleanup(asked.close)
        self.assertEqual(self.refusal("oidc", "https://localhost:%d/realms/odt3" % asked.port),
                         ("tls", "client_cert_required"))

    def test_a_context_nothing_is_known_of_keeps_the_words_as_they_are(self):
        # SIGN-62: only a context marked as sending none turns a refusal into a request for one.
        refused = ssl.SSLError(1, "[SSL: SSLV3_ALERT_BAD_CERTIFICATE] sslv3 alert bad certificate")
        unmarked = ssl.create_default_context()
        self.assertEqual(reach.explain(refused, "localhost", unmarked)[0], "client_cert_refused")
        self.assertEqual(reach.explain(refused, "localhost", None)[0], "client_cert_refused")
        self.assertEqual(reach.explain(refused, "localhost", reach.mark_client(unmarked, False))[0],
                         "client_cert_required")
        self.assertEqual(reach.explain(refused, "localhost", reach.mark_client(unmarked, True))[0],
                         "client_cert_refused")
        # Marking no context (TLS off) is nothing.
        self.assertIsNone(reach.mark_client(None, False))


@unittest.skipUnless(fx.HAVE, "needs the cryptography package")
class ReloadAndOwnFilesTest(Base):
    """The providers made again when their own authority file changes; each own file on the Server tab's list."""

    @unittest.skipUnless(CLIENTS, "needs PyJWT, cryptography and ldap3")
    def test_a_changed_authority_file_makes_the_provider_again(self):
        # SIGN-45
        own = os.path.join(self.data, "corp-ca.pem")
        shutil.copy(self.ca.cert_file, own)
        pv.add(self.data, "corp-ad", "ldap", {"urls": "ldaps://localhost:1", "base": "DC=example,DC=test",
                                              "tls_ca": own}, environ={})
        first = self.made("corp-ad")
        self.assertIs(self.made("corp-ad").client, first.client)
        # A renewed authority in the same file: its time and size change.
        time.sleep(0.01)
        with open(own, "a", encoding="ascii") as f:
            f.write(self.clients_ca.cert_pem)
        self.assertIsNot(self.made("corp-ad").client, first.client)

    def test_the_providers_own_files_are_listed_beside_the_trusted_authorities(self):
        # SIGN-46
        pv.add(self.data, "corp-ad", "ldap", {"urls": "ldaps://localhost:1", "base": "DC=example,DC=test",
                                              "tls_ca": self.ca.cert_file}, environ={})
        pv.add(self.data, "campus", "oidc", {"issuer": "https://localhost:1/realms/odt3", "client_id": CLIENT,
                                             "ca_file": self.ca.cert_file}, environ={})
        own = [e for e in trust.own_authorities(st.Settings(self.data, environ={})) if e["what"] == "provider"]
        # Each provider's file by its name on the sign-in page (its key without one), in the list's order, with its
        # facts: one file the two read, a row each.
        self.assertEqual([(e["label"], e["path"], e["subject"]) for e in own],
                         [("corp-ad", self.ca.cert_file, "Made-up Arcade Root CA"),
                          ("campus", self.ca.cert_file, "Made-up Arcade Root CA")])


if __name__ == "__main__":
    unittest.main()
