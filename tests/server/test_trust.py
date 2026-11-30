"""TRUST: the server's trusted authorities and every outgoing connection's TLS (server/trust.py, db/tls.py), with an
internal CA made here: an authority checked before it is kept (a CA, not a server's own, valid now), its facts, the
deployment's fixed, removed in its row; real handshakes on this PC in verify mode trusting it, refusing an unknown
authority, an expired certificate and another name, in words; a client certificate asked for, given, refused; a key
that is not its certificate's. They need the cryptography package (the server's packages carry it)."""

import os
import shutil
import ssl
import tempfile
import time
import unittest

from opendmt3.server import settings as st, trust
from opendmt3.server.db import tls
from tests.server import tls_fixtures as fx


@unittest.skipUnless(fx.HAVE, "needs the cryptography package")
class StoreTest(unittest.TestCase):

    def setUp(self):
        self.data = tempfile.mkdtemp()
        self.made = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.made)
        self.ca = fx.authority(self.made)

    def tearDown(self):
        shutil.rmtree(self.data)

    def test_an_authority_is_kept_with_its_facts_and_removed_in_its_row(self):
        # TRUST-01
        added = trust.add(self.data, self.ca.cert_pem)
        self.assertEqual(len(added), 1)
        facts = added[0]
        self.assertEqual((facts["subject"], facts["issuer"], facts["ca"], facts["state"]),
                         ("Made-up Arcade Root CA", "Made-up Arcade Root CA", True, "ok"))
        self.assertEqual(len(facts["fingerprint"]), 64)
        self.assertTrue(facts["shown_fingerprint"].endswith("…"))
        path = os.path.join(self.data, "certs", facts["fingerprint"] + ".pem")
        if os.name != "nt":
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
            self.assertEqual(os.stat(os.path.dirname(path)).st_mode & 0o777, 0o700)
        listed = trust.authorities(self.data)
        self.assertEqual([(a["subject"], a["source"]) for a in listed], [("Made-up Arcade Root CA", "page")])
        self.assertIn(self.ca.cert_pem.strip(), trust.bundle(self.data))
        # Removed by the fingerprint the page shows (its first pairs).
        trust.remove(self.data, facts["shown_fingerprint"])
        self.assertEqual(trust.authorities(self.data), [])
        self.assertIsNone(trust.bundle(self.data))

    def test_what_is_no_authority_fit_to_trust_is_refused_in_words(self):
        # TRUST-02
        leaf = fx.signed(self.made, self.ca)
        cases = {
            "not_ca": leaf.cert_pem,
            "expired": fx.authority(self.made, "Old Made-up CA", days=-1, start=-30, name="old").cert_pem,
            "not_yet_valid": fx.authority(self.made, "Future Made-up CA", start=10, days=400, name="new").cert_pem,
            "not_pem": "hello",
        }
        for code, pem in cases.items():
            with self.subTest(code=code):
                with self.assertRaises(trust.TrustError) as refused:
                    trust.add(self.data, pem)
                self.assertEqual(refused.exception.code, code)
        self.assertIn("a server's own certificate", str(self._refusal(leaf.cert_pem)))
        # One refused in a bundle: none of it kept.
        with self.assertRaises(trust.TrustError):
            trust.add(self.data, self.ca.cert_pem + leaf.cert_pem)
        self.assertEqual(trust.authorities(self.data), [])
        trust.add(self.data, self.ca.cert_pem)
        self.assertEqual(self._refusal(self.ca.cert_pem).code, "known")

    def _refusal(self, pem):
        try:
            trust.add(self.data, pem)
        except trust.TrustError as e:
            return e
        self.fail("kept")

    def test_a_serial_number_outside_rfc_5280_is_taken_as_a_fact_and_never_warned_at_each_read(self):
        # TRUST-14: a Samba domain's own authority has a serial number of 0 or below.
        import warnings
        from unittest import mock
        for serial in (0, -12345):
            made = fx.authority(self.made, "Made-up Domain CA %d" % serial, serial=serial, name="dc%d" % abs(serial))
            with warnings.catch_warnings(record=True) as said:
                warnings.simplefilter("always")
                facts = trust.check(made.cert_pem)
                listed = trust.add(self.data, made.cert_pem)
                trust.authorities(self.data)
            self.assertEqual((facts["serial_ok"], facts["serial"], facts["ca"]), (False, str(serial), True))
            self.assertEqual(listed[0]["fingerprint"], facts["fingerprint"])
            # Said once as a fact, never a warning of cryptography's at each read.
            self.assertEqual([str(w.message) for w in said], [])
        self.assertTrue(trust.check(self.ca.cert_pem)["serial_ok"])
        # A later cryptography that no longer reads it: its own code, the next step in the words.
        with mock.patch("cryptography.x509.load_pem_x509_certificate",
                        side_effect=ValueError("error parsing asn1 value: invalid serial number")):
            with self.assertRaises(trust.TrustError) as caught:
                trust.check(made.cert_pem)
            listed = trust.authorities(self.data)
        self.assertEqual(caught.exception.code, "bad_serial")
        self.assertIn("replace it with your organisation's authority", str(caught.exception))
        # The list still has each, said as one that cannot be read, its PEM still handed to the connections.
        self.assertEqual(len(listed), 2)
        self.assertTrue(all("error" in each for each in listed))
        self.assertIn(made.cert_pem.strip(), trust.bundle(self.data))

    def test_its_last_thirty_days_turn_amber_and_the_deployments_are_fixed(self):
        # TRUST-03
        soon = fx.authority(self.made, "Ending Made-up CA", days=10, name="soon")
        self.assertEqual(trust.add(self.data, soon.cert_pem)[0]["state"], "soon")
        bundle_file = os.path.join(self.made, "bundle.pem")
        with open(bundle_file, "w", encoding="ascii") as f:
            f.write(self.ca.cert_pem)
        settings = st.Settings(self.data, argv=(), environ={"OPENDMT3_TRUST_CA_FILE": bundle_file})
        listed = trust.authorities(self.data, settings)
        self.assertEqual([(a["subject"], a["source"], a["by"]) for a in listed],
                         [("Ending Made-up CA", "page", None),
                          ("Made-up Arcade Root CA", "deployment", "OPENDMT3_TRUST_CA_FILE")])
        with self.assertRaises(trust.TrustError) as refused:
            trust.remove(self.data, listed[1]["fingerprint"], settings)
        self.assertEqual(refused.exception.code, "fixed")
        # Both reach the connections.
        bundle = trust.bundle(self.data, settings)
        self.assertIn(soon.cert_pem.strip(), bundle)
        self.assertIn(self.ca.cert_pem.strip(), bundle)

    def test_the_databases_own_authority_is_shown_beside_named_by_its_kind(self):
        # TRUST-13
        settings = st.Settings(self.data, argv=(), environ={"OPENDMT3_DB_KIND": "postgresql",
                                                            "OPENDMT3_DB_TLS_CA": self.ca.cert_file})
        own = trust.own_authorities(settings)
        self.assertEqual([(o["what"], o["label"], o["subject"]) for o in own],
                         [("database", "PostgreSQL", "Made-up Arcade Root CA")])
        # An address names the kind by its scheme.
        settings = st.Settings(self.data, argv=(), environ={"OPENDMT3_DATABASE": "mariadb://u@db/n",
                                                            "OPENDMT3_DB_TLS_CA": self.ca.cert_file})
        self.assertEqual([o["label"] for o in trust.own_authorities(settings)], ["MariaDB"])
        # SQLite opens a file, no connection: an authority left in its settings is no row.
        settings = st.Settings(self.data, argv=(), environ={"OPENDMT3_DB_TLS_CA": self.ca.cert_file})
        self.assertEqual(trust.own_authorities(settings), [])

    def test_a_readers_label_is_kept_and_one_without_a_label_still_reads(self):
        # TRUST-13
        from unittest import mock
        named = lambda settings: [("provider", "Made-up AD", self.ca.cert_file)]  # noqa: E731 - a part's reader
        bare = lambda settings: [("provider", self.ca.cert_file)]  # noqa: E731 - one of before labels
        with mock.patch.object(trust, "OWN", [named, bare]):
            own = trust.own_authorities(st.Settings(self.data, argv=(), environ={}))
        self.assertEqual([(o["what"], o["label"], o["path"], o["subject"]) for o in own],
                         [("provider", "Made-up AD", self.ca.cert_file, "Made-up Arcade Root CA"),
                          ("provider", None, self.ca.cert_file, "Made-up Arcade Root CA")])


@unittest.skipUnless(fx.HAVE, "needs the cryptography package")
class HandshakeTest(unittest.TestCase):
    """Real TLS on this PC: a server with a certificate the internal CA signed, connections in each mode."""

    def setUp(self):
        self.made = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.made)
        self.ca = fx.authority(self.made)
        self.servers = []

    def tearDown(self):
        for server in self.servers:
            server.close()

    def serve(self, leaf, clients=None):
        server = fx.Server(leaf, clients)
        self.servers.append(server)
        return server

    def refusal(self, server, made, host="localhost"):
        try:
            server.ask(made, host)
        except (ssl.SSLError, OSError) as e:
            return tls.explain(e, host)
        return None

    def test_verify_trusts_the_internal_ca_and_refuses_what_it_must_in_words(self):
        # TRUST-04
        server = self.serve(fx.signed(self.made, self.ca))
        trusted = tls.context("verify", cadata=self.ca.cert_pem)
        self.assertEqual(server.ask(trusted), b"ok")
        # Its own file instead of the server's trusted ones: the same.
        self.assertEqual(server.ask(tls.context("verify", cafile=self.ca.cert_file)), b"ok")
        # The system's authorities alone: an unknown authority.
        self.assertEqual(self.refusal(server, tls.context("verify"))[0], "unknown_authority")
        # Another name than the certificate's.
        code, words = self.refusal(server, trusted, host="db.example")
        self.assertEqual(code, "name_mismatch")
        self.assertIn("db.example", words)
        # An expired certificate.
        old = self.serve(fx.signed(self.made, self.ca, days=-1, start=-30, name="old"))
        self.assertEqual(self.refusal(old, trusted)[0], "expired")
        # on and prefer take the certificate as it comes.
        self.assertEqual(server.ask(tls.context("on")), b"ok")
        self.assertEqual(server.ask(tls.context("prefer"), host="db.example"), b"ok")
        self.assertIsNone(tls.context("off"))

    def test_an_authority_with_a_serial_outside_rfc_5280_still_verifies_even_strictly(self):
        # TRUST-14: a server whose certificate a Samba domain's own authority (serial 0) signed, in verify mode.
        domain = fx.authority(self.made, "Made-up Domain CA", serial=0, name="dc")
        server = self.serve(fx.signed(self.made, domain, name="dcleaf"))
        trusted = tls.context("verify", cadata=domain.cert_pem)
        self.assertEqual(server.ask(trusted), b"ok")
        # With the strict checks Python 3.13 turns on by default (its RFC 5280 profile): the same.
        strict = tls.context("verify", cadata=domain.cert_pem)
        strict.verify_flags |= ssl.VERIFY_X509_STRICT
        self.assertEqual(server.ask(strict), b"ok")

    def test_a_client_certificate_asked_for_given_and_refused(self):
        # TRUST-05
        server = self.serve(fx.signed(self.made, self.ca), clients=self.ca)
        client = fx.signed(self.made, self.ca, common="opendmt3", client=True, name="client")
        with_cert = tls.context("verify", cadata=self.ca.cert_pem, certfile=client.cert_file, keyfile=client.key_file)
        self.assertEqual(server.ask(with_cert), b"ok")
        self.assertEqual(self.refusal(server, tls.context("verify", cadata=self.ca.cert_pem))[0],
                         "client_cert_required")
        other = fx.authority(self.made, "Other Made-up CA", name="other")
        stranger = fx.signed(self.made, other, common="opendmt3", client=True, name="stranger")
        refused = self.refusal(server, tls.context("verify", cadata=self.ca.cert_pem, certfile=stranger.cert_file,
                                                   keyfile=stranger.key_file))
        self.assertEqual(refused[0], "client_cert_refused")

    def test_a_key_that_is_not_its_certificates_is_refused_before_anything_connects(self):
        # TRUST-06
        client = fx.signed(self.made, self.ca, common="opendmt3", client=True, name="client")
        another = fx.signed(self.made, self.ca, common="another", client=True, name="another")
        with self.assertRaises(tls.TLSError) as refused:
            tls.context("verify", certfile=client.cert_file, keyfile=another.key_file)
        self.assertEqual(refused.exception.code, "key_mismatch")
        with self.assertRaises(trust.TrustError) as refused:
            trust.check_pair(client.cert_pem, another.key_pem)
        self.assertEqual(refused.exception.code, "key_mismatch")
        trust.check_pair(client.cert_pem, client.key_pem)


class DriverWordsTest(unittest.TestCase):
    """A driver's own error that wraps a certificate's failure is said as that failure, never as a lost connection
    (which the layer would try again for ever): PyMySQL's OperationalError 2003 over an ssl error, as MySQL and MariaDB
    in verify mode gave it (tests/e2e/db/run.sh)."""

    def test_pymysqls_wrapped_certificate_failure_is_refused_in_words(self):
        # TRUST-12
        try:
            import pymysql
        except ImportError:
            self.skipTest("needs PyMySQL")
        from opendmt3.server.db import errors, mysql
        dialect = mysql.Dialect("mysql")
        dialect._host = "db"
        cause = ssl.SSLCertVerificationError(1, "certificate verify failed: self-signed certificate in certificate "
                                                "chain (_ssl.c:1010)")
        cause.verify_code, cause.verify_message = 19, "self-signed certificate in certificate chain"
        try:
            try:
                raise cause
            except ssl.SSLError as e:
                raise pymysql.err.OperationalError(2003, "Can't connect to MySQL server on 'db' (%s)" % e)
        except pymysql.err.OperationalError as wrapped:
            said = dialect.error(wrapped)
        self.assertIsInstance(said, errors.Refused)
        self.assertEqual(said.code, "tls_unknown_authority")
        # A plain 2003 (nobody listening) stays a lost connection, tried again.
        self.assertIsInstance(dialect.error(pymysql.err.OperationalError(2003, "Can't connect to MySQL server on "
                                                                               "'db' ([Errno 111] refused)")),
                              errors.Gone)


@unittest.skipUnless(fx.HAVE, "needs the cryptography package")
class SettingsTest(unittest.TestCase):
    """The PEM settings and the database's configuration made from them."""

    def setUp(self):
        self.data = tempfile.mkdtemp()
        self.made = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.made)
        self.ca = fx.authority(self.made)

    def tearDown(self):
        shutil.rmtree(self.data)

    def test_the_database_gets_the_trusted_authorities_and_its_client_pair_as_files(self):
        # TRUST-07
        client = fx.signed(self.made, self.ca, common="opendmt3", client=True, name="client")
        trust.add(self.data, self.ca.cert_pem)
        settings = st.Settings(self.data, argv=(), environ={
            "OPENDMT3_DB_KIND": "postgresql", "OPENDMT3_DB_HOST": "db", "OPENDMT3_DB_NAME": "n",
            "OPENDMT3_DB_USER": "u", "OPENDMT3_DB_TLS": "verify", "OPENDMT3_DB_TLS_CERT": client.cert_pem,
            "OPENDMT3_DB_TLS_KEY_FILE": client.key_file})
        config = st.database_config(settings)
        self.assertIn(self.ca.cert_pem.strip(), config.tls_cadata)
        with open(config.tls_cert, encoding="ascii") as f:
            self.assertEqual(f.read().strip(), client.cert_pem.strip())
        if os.name != "nt":
            self.assertEqual(os.stat(config.tls_key).st_mode & 0o777, 0o600)
        # The key never in the configuration's words; the certificate shown as its facts.
        self.assertNotIn("PRIVATE KEY", config.shown())
        view = [v for v in settings.view()["groups"]["database"] if v["key"] == "database.tls_cert"][0]
        self.assertTrue(view["value"].startswith("opendmt3, valid until "), view)
        key_view = [v for v in settings.view()["groups"]["database"] if v["key"] == "database.tls_key"][0]
        self.assertEqual(key_view.get("set"), True)
        self.assertNotIn("value", key_view)

    def test_a_pem_setting_takes_a_certificate_and_nothing_else(self):
        setting = st.REGISTRY["database.tls_cert"]
        self.assertTrue(setting.read(self.ca.cert_pem).startswith("-----BEGIN CERTIFICATE-----"))
        with self.assertRaises(st.SettingsError):
            setting.read("not a certificate")

    def test_soon_is_the_last_thirty_days(self):
        self.assertEqual(trust.SOON_DAYS, 30)
        facts = trust.describe(fx.authority(self.made, "Made-up 29", days=29, name="c29").cert_pem)
        self.assertEqual(facts["state"], "soon")
        facts = trust.describe(fx.authority(self.made, "Made-up 60", days=60, name="c60").cert_pem,
                               now=time.time())
        self.assertEqual(facts["state"], "ok")


@unittest.skipUnless(fx.HAVE, "needs the cryptography package")
class CommandTest(unittest.TestCase):
    """--trust, --trust-add FILE (or - from standard input) and --trust-remove FINGERPRINT, in the page's words."""

    def setUp(self):
        self.data = tempfile.mkdtemp()
        self.made = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.made)
        self.ca = fx.authority(self.made)

    def tearDown(self):
        shutil.rmtree(self.data)

    def run_main(self, *words, stdin=None):
        import contextlib
        import io
        from unittest import mock
        from opendmt3.server import __main__ as main
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch("sys.stdin", io.StringIO(stdin or "")):
            code = main.main(["--data", self.data] + list(words))
        return code, out.getvalue(), err.getvalue()

    def test_list_add_and_remove_on_the_command_line(self):
        # TRUST-08
        code, out, _ = self.run_main("--trust")
        self.assertEqual((code, out.strip()), (0, "Connections trust the system's authorities alone."))
        code, out, err = self.run_main("--trust-add", self.ca.cert_file)
        self.assertEqual(code, 0, err)
        self.assertIn("Trusted: Made-up Arcade Root CA.", out)
        digest = trust.authorities(self.data)[0]["fingerprint"]
        code, out, _ = self.run_main("--trust")
        self.assertIn("%s  Made-up Arcade Root CA, Valid until " % digest, out)
        self.assertIn("added here", out)
        code, out, err = self.run_main("--trust-add", "-", stdin=self.ca.cert_pem)
        self.assertEqual(code, 2)
        self.assertIn("refused: Made-up Arcade Root CA is trusted already", err)
        code, out, _ = self.run_main("--trust-remove", digest[:20])
        self.assertEqual((code, out.strip()), (0, "No longer trusted: Made-up Arcade Root CA."))
        leaf = fx.signed(self.made, self.ca)
        code, out, err = self.run_main("--trust-add", "-", stdin=leaf.cert_pem)
        self.assertEqual(code, 2)
        self.assertIn("a server's own certificate", err)


if __name__ == "__main__":
    unittest.main()
