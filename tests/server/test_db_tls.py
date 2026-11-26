"""TS-DB TLS: the database servers with certificates an internal CA signed (tests/e2e/db/run.sh's TLS run): in verify
mode each connects trusting that CA from the server's trusted authorities, refuses without it and by another name, in
words; PostgreSQL asks one user for a client certificate, and takes one only with it; the Server tab's Test says why
in its words. Skipped without OPENDMT3_TEST_TLS_POSTGRESQL, _MYSQL, _MARIADB and OPENDMT3_TEST_TLS_CERTS."""

import os
import shutil
import socket
import ssl
import tempfile
import unittest

from opendmt3.server import trust
from opendmt3.server.db import config as dbconfig, errors

ENV = {"postgresql": "OPENDMT3_TEST_TLS_POSTGRESQL", "mysql": "OPENDMT3_TEST_TLS_MYSQL",
       "mariadb": "OPENDMT3_TEST_TLS_MARIADB"}
CERTS = os.environ.get("OPENDMT3_TEST_TLS_CERTS")


def answer(config):
    """SELECT 1 on a connection of `config`, and whether its link is TLS: (1, True)."""
    from opendmt3.server import db
    from opendmt3.server.db import servers
    database = servers.Database(config, db.dialect_for(config.kind))
    try:
        with database.connect("game") as connection:
            value = connection.execute("SELECT 1").fetchone()[0]
            raw = connection._raw_now()
            encrypted = any(isinstance(getattr(raw, name, None), ssl.SSLSocket) for name in ("_sock", "_usock"))
            return value, encrypted
    finally:
        database.close()


def refusal(config):
    try:
        answer(config)
    except errors.Refused as e:
        return e.code
    return None


def case(kind):
    @unittest.skipUnless(os.environ.get(ENV[kind]) and CERTS, "%s and OPENDMT3_TEST_TLS_CERTS are not set: no %s "
                         "server with TLS to try (tests/e2e/db/run.sh)" % (ENV[kind], kind))
    class TLSServerTest(unittest.TestCase):

        def setUp(self):
            self.data = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, self.data)
            with open(os.path.join(CERTS, "ca.crt"), encoding="ascii") as f:
                self.ca = f.read()

        def config(self, **over):
            config = dbconfig.parse(os.environ[ENV[kind]])
            config.tls = "verify"
            for name, value in over.items():
                setattr(config, name, value)
            return config

        def test_verify_trusts_the_internal_ca_from_the_trusted_authorities(self):
            # DB-TLS-01
            trust.add(self.data, self.ca)
            self.assertEqual(answer(self.config(tls_cadata=trust.bundle(self.data))), (1, True))
            # The connection's own file instead: the same.
            self.assertEqual(answer(self.config(tls_ca=os.path.join(CERTS, "ca.crt"))), (1, True))

        def test_verify_refuses_an_unknown_authority_and_another_name_in_words(self):
            # DB-TLS-02
            self.assertEqual(refusal(self.config()), "tls_unknown_authority")
            # The same server by its address: its certificate names its host name alone.
            config = self.config(tls_cadata=self.ca)
            config.host = socket.gethostbyname(config.host)
            self.assertEqual(refusal(config), "tls_name_mismatch")
            # on takes the certificate as it comes.
            self.assertEqual(answer(self.config(tls="on")), (1, True))

        def test_the_server_tabs_test_says_why_in_words(self):
            # DB-TLS-03
            from opendmt3.server import settings as st
            from opendmt3.server.web import server_tab, strings

            class Site:
                data_dir = self.data
                settings = st.Settings(self.data, argv=(), environ={})
            given = self.config()
            found = server_tab.test_database(Site, {"kind": kind, "host": given.host, "port": given.port,
                                                    "name": given.name, "user": given.user,
                                                    "password": given.password, "tls": "verify"})
            self.assertEqual((found["ok"], found["tls_problem"]), (False, "unknown_authority"))
            line = server_tab._tested(strings.words("ko"), found)["text"]
            self.assertIn("신뢰하는 인증 기관에 추가하세요", line)

    TLSServerTest.__name__ = TLSServerTest.__qualname__ = {
        "postgresql": "PostgreSQLTLSTest", "mysql": "MySQLTLSTest", "mariadb": "MariaDBTLSTest"}[kind]
    return TLSServerTest


PostgreSQLTLSTest = case("postgresql")
MySQLTLSTest = case("mysql")
MariaDBTLSTest = case("mariadb")


@unittest.skipUnless(os.environ.get(ENV["postgresql"]) and CERTS, "OPENDMT3_TEST_TLS_POSTGRESQL and "
                     "OPENDMT3_TEST_TLS_CERTS are not set (tests/e2e/db/run.sh)")
class ClientCertificateTest(unittest.TestCase):
    """PostgreSQL asks its user odt3cert for a client certificate the internal CA signed (pg_hba.conf: cert)."""

    def config(self, **over):
        config = dbconfig.parse(os.environ[ENV["postgresql"]])
        config.tls, config.user, config.password = "verify", "odt3cert", None
        config.tls_ca = os.path.join(CERTS, "ca.crt")
        for name, value in over.items():
            setattr(config, name, value)
        return config

    def test_a_client_certificate_signs_in_and_none_is_refused_in_words(self):
        # DB-TLS-04
        self.assertEqual(answer(self.config(tls_cert=os.path.join(CERTS, "client.crt"),
                                            tls_key=os.path.join(CERTS, "client.key"))), (1, True))
        self.assertEqual(refusal(self.config()), "tls_client_cert_required")


if __name__ == "__main__":
    unittest.main()
