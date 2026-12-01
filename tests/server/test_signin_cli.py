"""Tests for the sign-in command line (python -m opendmt3.server sign-in ..., server/signin_cli.py): the Sign-in tab's
twin on the data folder, with the same model and refusals as the admin site and the API.
"""

import contextlib
import io
import json
import os
import shutil
import sqlite3
import tempfile
import unittest
from unittest import mock

from tests.core.test_language import korean_system
from tests.server import tls_fixtures as fx
from tests.server.test_web import WEB

try:
    from tests.server.test_signin import FakeDirectory, FakeStanding, configured
    LIBS = True
except ImportError:
    LIBS = False


def still_open(connection):
    """Whether a sqlite3 connection is still open: a closed one refuses every use."""
    try:
        connection.total_changes
    except sqlite3.ProgrammingError:
        return False
    return True


@unittest.skipUnless(WEB, "needs the web libraries (the command uses the site's model)")
class SignInCommandTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def run_command(self, *argv, stdin=""):
        """The command's exit status, what it printed and what it said was refused; every database connection it
        opened closed by then, whatever it did (SIGN-75): one left to the collector keeps the database's file open
        until the collector runs, and Windows refuses to remove the data folder meanwhile (WinError 32)."""
        from opendmt3.server import __main__ as server_main
        from opendmt3.server import db
        # Every connection the command opens on the database (SQLite's connect, the one way to the file), kept here.
        opened, real = [], db.connect

        def connect(path, factory=None):
            opened.append(real(path, factory=factory))
            return opened[-1]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch("sys.stdin", io.StringIO(stdin)), mock.patch.object(db, "connect", connect):
            code = server_main.main(["sign-in", "--data", self.tmp] + list(argv))
        self.assertEqual(sum(still_open(c) for c in opened), 0, "left open by: sign-in %s" % " ".join(argv))
        return code, out.getvalue(), err.getvalue()

    def test_providers_kept_shown_and_exported_without_a_secrets_value(self):
        # SIGN-31
        code, out, _ = self.run_command("add", "corp-ad", "ldap", "urls=ldaps://dc1.odt3.test", "base=dc=odt3,dc=test",
                                        "enabled=true", "bind_password=Made-Up-Secret-2")
        self.assertEqual((code, out.strip()), (0, "added corp-ad"))
        code, out, _ = self.run_command("providers")
        self.assertIn("corp-ad", out)
        code, out, _ = self.run_command("show", "corp-ad")
        self.assertIn("signin.corp-ad.bind_password", out)
        code, out, _ = self.run_command("export")
        self.assertIn("OPENDMT3_SIGNIN_PROVIDERS=corp-ad", out)
        self.assertIn("OPENDMT3_SIGNIN_CORP_AD_URLS=ldaps://dc1.odt3.test", out)
        self.assertIn("# OPENDMT3_SIGNIN_CORP_AD_BIND_PASSWORD (or OPENDMT3_SIGNIN_CORP_AD_BIND_PASSWORD_FILE)", out)
        for command in (("providers",), ("show", "corp-ad"), ("export",), ("--json", "show", "corp-ad")):
            self.assertNotIn("Made-Up-Secret-2", self.run_command(*command)[1])
        # FIELD= takes a field back to its default; what the rules refuse is said, exit status 2.
        self.assertEqual(self.run_command("set", "corp-ad", "name=Corp AD")[0], 0)
        self.assertEqual(self.run_command("set", "corp-ad", "name=")[0], 0)
        code, _, err = self.run_command("set", "corp-ad", "issuer=https://sso.example.test")
        self.assertEqual((code, err.strip()), (2, "refused: issuer is a field of oidc providers"))
        self.assertEqual(self.run_command("add", "corp-ad", "oidc")[0], 2)
        self.assertEqual(self.run_command("order", "nobody")[0], 2)
        self.assertEqual(self.run_command("remove", "corp-ad"), (0, "removed corp-ad\n", ""))

    @unittest.skipUnless(fx.HAVE, "needs the cryptography package")
    def test_the_command_speaks_the_terminals_language(self):
        # SIGN-71: on a system shown in Korean the command's lines and refusals are Korean (terminal_words.py), as
        # every other command of the server's; elsewhere English, as before.
        # Shown in Korean as this system says it (Windows' display language there, the locale elsewhere).
        with korean_system():
            code, out, _ = self.run_command("providers")
            self.assertEqual((code, out.strip()), (0, "로그인 공급자가 없습니다"))
            code, out, _ = self.run_command("add", "corp-ad", "ldap", "urls=ldaps://dc1.odt3.test")
            self.assertEqual((code, out.strip()), (0, "추가했습니다: corp-ad"))
            code, _, err = self.run_command("identities", "NOBODY")
            self.assertEqual((code, err.strip()), (2, "할 수 없습니다. 이 서버에 없는 플레이어입니다: NOBODY"))
        code, out, _ = self.run_command("remove", "corp-ad")
        self.assertEqual((code, out.strip()), (0, "removed corp-ad"))

    def test_a_client_certificate_from_files_exported_by_its_variable(self):
        # SIGN-50
        where = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, where)
        client = fx.signed(where, fx.authority(where), common="odt3-client", client=True, name="client")
        self.run_command("add", "corp-ad", "ldap", "urls=ldaps://dc1.odt3.test", "base=dc=odt3,dc=test")
        code, _, err = self.run_command("set", "corp-ad", "tls_cert=@" + client.cert_file,
                                        "tls_key=@" + client.key_file, "tls=verify")
        self.assertEqual((code, err), (0, ""))
        code, out, _ = self.run_command("export")
        # The certificate's variable and its file twin named with its facts; neither PEM printed.
        self.assertIn("# OPENDMT3_SIGNIN_CORP_AD_TLS_CERT_FILE (or OPENDMT3_SIGNIN_CORP_AD_TLS_CERT)", out)
        self.assertIn("odt3-client, valid until", out)
        self.assertIn("# OPENDMT3_SIGNIN_CORP_AD_TLS_KEY (or OPENDMT3_SIGNIN_CORP_AD_TLS_KEY_FILE)", out)
        self.assertNotIn("BEGIN", out)
        self.assertEqual(self.run_command("set", "corp-ad", "tls_key=@/nowhere/client.key")[0], 2)

    def test_every_door_reaches_the_command_and_a_pair_comes_through_standard_input(self):
        # SIGN-56
        from opendmt3.server import __main__ as server_main
        from opendmt3.server import standalone
        self.assertEqual(self.run_command("add", "corp-ad", "ldap", "urls=ldaps://dc1.odt3.test",
                                          "base=dc=odt3,dc=test")[0], 0)
        out = io.StringIO()
        # The image's entry point and ./dmt3 put the server's own options first: the command still runs, on their
        # data folder.
        with contextlib.redirect_stdout(out):
            self.assertEqual(server_main.main(["--data", self.tmp, "--host", "0.0.0.0", "sign-in", "providers"]), 0)
        self.assertIn("corp-ad", out.getvalue())
        # The server package's program (opendmt3-server sign-in ...), its words handed on with their options.
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(standalone.main(["--data", self.tmp, "sign-in", "--json", "show", "corp-ad"]), 0)
        self.assertEqual(json.loads(out.getvalue())["key"], "corp-ad")
        with mock.patch.dict(os.environ, {"OPENDMT3_DATA": self.tmp}), contextlib.redirect_stdout(io.StringIO()) as said:
            self.assertEqual(standalone.main(["sign-in", "providers"]), 0)
        self.assertIn("corp-ad", said.getvalue())
        # A client certificate and its key in one stream on standard input (@-: ./dmt3 hands this PC's files in so).
        where = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, where)
        client = fx.signed(where, fx.authority(where), common="odt3-client", client=True, name="client")
        code, _, err = self.run_command("set", "corp-ad", "tls_cert=@-", "tls_key=@-",
                                        stdin=client.cert_pem + client.key_pem)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("odt3-client, valid until", self.run_command("export")[1])
        code, _, err = self.run_command("set", "corp-ad", "tls_key=@-", stdin=client.cert_pem)
        self.assertEqual((code, err.strip()), (2, "refused: standard input holds no private key"))

    def test_invitations_and_a_players_ways_in(self):
        code, out, _ = self.run_command("invite", "--note", "for alice", "--address", "http://192.0.2.10:4730")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("http://192.0.2.10:4730/invite/"), out)
        code, out, _ = self.run_command("invitations")
        invitation = out.split()[0]
        self.assertEqual(self.run_command("revoke", invitation)[0], 0)
        self.assertEqual(self.run_command("revoke", invitation)[0], 2)
        from opendmt3.server import db
        from opendmt3.server.services import accounts
        connection = db.connect(os.path.join(self.tmp, "openDMT3.sqlite"))
        try:
            accounts.Accounts(connection).create_outside("ALICE", "Alice", "corp-ad", held=True)
        finally:
            connection.close()
        self.assertEqual(self.run_command("let-in", "alice")[0], 0)
        self.assertEqual(self.run_command("let-in", "alice")[0], 2)
        self.assertEqual(self.run_command("home", "ALICE", "corp-ad")[0], 2)
        code, out, _ = self.run_command("home", "ALICE", "none")
        self.assertEqual((code, out.splitlines()[0]), (0, "ALICE: password none, home provider none"))
        self.assertEqual(self.run_command("identities", "NOBODY")[0], 2)

    def test_the_ways_in_are_changed_in_the_database_the_server_serves_from(self):
        # SIGN-53
        from opendmt3.server import __main__ as server_main
        from opendmt3.server import db
        from opendmt3.server.services import accounts
        # Another database than the data folder's file stands for the server's (a PostgreSQL the start served from):
        # ALICE is there alone.
        served = os.path.join(self.tmp, "served.sqlite")
        connection = db.connect(served)
        try:
            accounts.Accounts(connection).create_outside("ALICE", "Alice", "corp-ad", held=True)
        finally:
            connection.close()
        asked = []

        def database_now(data, settings):
            asked.append(data)
            return db.SQLiteDatabase(served)

        with mock.patch.object(server_main, "database_now", database_now):
            self.assertEqual(self.run_command("let-in", "alice")[0], 0)
        self.assertEqual(asked, [self.tmp])
        connection = db.connect(served)
        try:
            self.assertEqual(connection.execute("SELECT held FROM accounts WHERE login_key = 'alice'").fetchone()[0], 0)
        finally:
            connection.close()
        # The data folder's own file never had her.
        self.assertEqual(self.run_command("let-in", "alice")[0], 2)

    @unittest.skipUnless(LIBS, "needs ldap3, PyJWT and cryptography")
    def test_a_directory_person_tried_with_the_password_from_stdin(self):
        fake = FakeDirectory({"alice": ("Dir-Pass-1", "a1" * 16, False)})
        with mock.patch("opendmt3.server.web.outside.configured",
                        lambda site: [configured("corp-ad", "ldap", fake, id_from=None, dj_from=None)]):
            code, out, _ = self.run_command("test-person", "corp-ad", "alice", stdin="Dir-Pass-1\n")
            self.assertEqual(code, 0, out)
            self.assertIn("would be ALICE", out)
            code, out, _ = self.run_command("test-person", "corp-ad", "alice", stdin="Wrong-1\n")
            self.assertEqual((code, out.strip()), (1, "alice: wrong (52e wrong password)"))

    @unittest.skipUnless(LIBS, "needs ldap3, PyJWT and cryptography")
    def test_a_directory_person_linked_by_their_stable_id(self):
        # SIGN-75: the link's own reading of the account closes its connection too (run_command checks it).
        from opendmt3.server import db
        from opendmt3.server.services import accounts
        connection = db.connect(os.path.join(self.tmp, "openDMT3.sqlite"))
        try:
            accounts.Accounts(connection).create("NOVA", "pass1234", "DJ NOVA")
        finally:
            connection.close()
        # The directory says the person of that stable ID is there.
        fake = FakeStanding()
        fake.states["a1" * 16] = ("ok", False, "CN=Alice,CN=Users,DC=odt3,DC=test", "alice")
        with mock.patch("opendmt3.server.web.outside.configured", lambda site: [configured("corp-ad", "ldap", fake)]):
            code, out, err = self.run_command("link", "NOVA", "corp-ad", "a1" * 16)
            self.assertEqual(code, 0, err)
            self.assertEqual(out.splitlines()[0], "NOVA: password set, home provider none")
            self.assertIn("corp-ad", out.splitlines()[1])
            # Nobody of that ID there: refused in words, still nothing left open.
            code, _, err = self.run_command("link", "NOVA", "corp-ad", "b2" * 16)
            self.assertEqual((code, err.strip()), (2, "refused: Corp-Ad has nobody of that ID"))


if __name__ == "__main__":
    unittest.main()
