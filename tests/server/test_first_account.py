"""DB-24: the first account made once, in the database the server serves from (--add-player ID --admin
--if-no-accounts: the Helm chart's init container and any script that makes the owner's account): made while the
database has no account, none made once it has one, the password given never printed back (a chart's Secret in a pod's
log) and one made here printed; a database server that does not answer yet waited for as a start waits, and said at
once without the wait. On SQLite here, and on each server OPENDMT3_TEST_POSTGRESQL, _MYSQL and _MARIADB name
(tests/e2e/db/run.sh)."""

import contextlib
import io
import os
import shutil
import tempfile
import unittest
from unittest import mock

from opendmt3.server import __main__ as server_cli, settings as settings_mod
from opendmt3.server.db import errors as db_errors

ENV = {"postgresql": "OPENDMT3_TEST_POSTGRESQL", "mysql": "OPENDMT3_TEST_MYSQL", "mariadb": "OPENDMT3_TEST_MARIADB"}


@contextlib.contextmanager
def environment(values):
    """The server's variables as `values` alone (the database the test names, as a deployment names it), the rest of
    the environment as it is (a Windows runner's own), all of it put back after."""
    with mock.patch.dict(os.environ, values):
        for key in [k for k in os.environ if k.startswith("OPENDMT3_") and k not in values]:
            del os.environ[key]
        yield


class FirstAccountBase:

    def setUp(self):
        self.data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.data, True)

    def run_command(self, *words):
        """The server's command with these words on the test's data folder and database: (exit code, what it printed,
        what it said on standard error)."""
        out, err = io.StringIO(), io.StringIO()
        with environment(self.environ()), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = server_cli.main(["--data", self.data] + list(words))
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def logins(self):
        """The accounts' IDs in the database the server serves from."""
        settings = settings_mod.Settings(self.data, argv=(), environ=self.environ())
        database = server_cli.database_now(self.data, settings)
        try:
            connection = database.connect("site")
            try:
                return sorted(row[0] for row in connection.execute("SELECT login_id FROM accounts").fetchall())
            finally:
                connection.close()
        finally:
            database.close()

    def test_the_first_account_is_made_once_and_a_given_password_is_never_printed(self):
        code, said, _ = self.run_command("--add-player", "boss", "--admin", "--password", "pass1234",
                                         "--if-no-accounts")
        self.assertEqual(code, 0)
        self.assertEqual(said.strip(), "made BOSS, DJ name BOSS, admin pages")
        self.assertNotIn("pass1234", said)
        # Again, as each new pod's init container runs it: one account there, none made, said in the words the kind
        # test looks for.
        code, said, _ = self.run_command("--add-player", "NOVA", "--admin", "--password", "pass5678",
                                         "--if-no-accounts")
        self.assertEqual((code, said.strip()), (0, "1 accounts already; none made"))
        self.assertEqual(self.logins(), ["BOSS"])
        # Without --if-no-accounts the account is made beside it, and a password made here is printed: the only
        # place it is ever said.
        code, said, _ = self.run_command("--add-player", "NOVA")
        self.assertEqual(code, 0)
        self.assertRegex(said.strip(), r"^made NOVA, DJ name NOVA, password [0-9a-f]{8}$")
        self.assertEqual(self.logins(), ["BOSS", "NOVA"])

    def test_if_no_accounts_goes_with_add_player(self):
        code, _, err = self.run_command("--if-no-accounts")
        self.assertEqual(code, 2)
        self.assertIn("--if-no-accounts goes with --add-player ID", err)


class SQLiteFirstAccountTest(FirstAccountBase, unittest.TestCase):

    def environ(self):
        return {}

    def test_a_file_that_waits_for_its_move_is_counted(self):
        # A server that ran on SQLite is given a database server: its next start moves the file there. The first
        # account's command, run right before that start (the chart's init container), counts the file's accounts and
        # makes none; one made in the new database instead would keep the move from being made (it holds data).
        self.run_command("--add-player", "BOSS", "--admin", "--password", "pass1234")
        with mock.patch.object(server_cli.db, "open_database", side_effect=AssertionError("the server was asked")), \
                mock.patch.object(self, "environ", lambda: {"OPENDMT3_DATABASE": "postgresql://dj@db/odt3"}):
            code, said, _ = self.run_command("--add-player", "NOVA", "--admin", "--password", "pass5678",
                                             "--if-no-accounts")
        self.assertEqual((code, said.strip()), (0, "1 accounts already; none made"))

    def test_a_database_server_not_answering_yet_is_waited_for_only_when_asked(self):
        # The chart's database starting beside its first account: asked again every DATABASE_RETRY until it answers
        # (the start's own wait); a command without the wait says at once that it does not answer.
        settings = settings_mod.Settings(self.data, argv=(), environ={"OPENDMT3_DATABASE": "postgresql://dj@db/odt3"})
        tries = []

        def opening(config, made_by=None):
            tries.append(config.kind)
            if len(tries) < 3:
                raise db_errors.Gone("connection refused", dialect="postgresql")
            return "opened"
        with mock.patch.object(server_cli.db, "open_database", opening), \
                mock.patch.object(server_cli, "DATABASE_RETRY", 0), self.assertLogs("opendmt3.server", "INFO"):
            self.assertEqual(server_cli.database_now(self.data, settings, wait=60), "opened")
        self.assertEqual(tries, ["postgresql"] * 3)
        del tries[:]
        with mock.patch.object(server_cli.db, "open_database", opening), self.assertRaises(db_errors.Gone):
            server_cli.database_now(self.data, settings)
        self.assertEqual(tries, ["postgresql"])

    def test_a_database_server_that_never_answers_is_refused_in_one_line(self):
        def never(config, made_by=None):
            raise db_errors.Gone("connection refused", dialect="postgresql")
        with mock.patch.object(server_cli.db, "open_database", never), \
                mock.patch.object(server_cli, "DATABASE_START_WAIT", 0):
            with environment({"OPENDMT3_DATABASE": "postgresql://dj@db/odt3"}):
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = server_cli.main(["--data", self.data, "--add-player", "BOSS", "--admin",
                                            "--if-no-accounts"])
        self.assertEqual(code, 2)
        self.assertEqual(err.getvalue().strip(), "refused: connection refused")

    def test_a_command_naming_another_database_than_the_servers_is_refused(self):
        # DB-26: the server serves from a database server (its last start recorded it) and a command names none (a
        # compose file run without the one that names the database) or another: refused in one line saying how,
        # nothing made in a file the server never reads (before, the account went into a SQLite file).
        from opendmt3.server import switch
        from opendmt3.server.db import config as dbconfig
        switch.record(self.data, dbconfig.parse("postgresql://opendmt3@db:5432/opendmt3"))
        code, said, err = self.run_command("--add-player", "BOSS", "--admin", "--password", "pass1234")
        self.assertEqual((code, said), (2, ""))
        self.assertEqual(err.strip(), "refused: this data folder's server serves from postgresql://opendmt3@db:5432/"
                                      "opendmt3 (its last start), and this command names SQLite: give the command "
                                      "the server's database (the same environment; with Docker Compose, the same -f "
                                      "files as the services)")
        self.assertFalse(os.path.exists(switch.sqlite_file(self.data)))
        # Another server than the one served from, with nothing there: the same. One that holds the data (moved there,
        # or its address changed) is the one the next start serves from, so a chart's first account's command goes on.
        from opendmt3.server.db import copy as dbcopy
        settings = settings_mod.Settings(self.data, argv=(), environ={"OPENDMT3_DATABASE": "mariadb://dj@other/odt3"})
        for rows in (0, 12):
            with mock.patch.object(dbcopy, "holds", lambda config: {"rows": rows}), \
                    mock.patch.object(server_cli.db, "open_database", lambda config, made_by=None: config.host):
                if rows:
                    self.assertEqual(server_cli.database_now(self.data, settings), "other")
                else:
                    with self.assertRaisesRegex(ValueError, r"and this command names mariadb://dj@other:3306/odt3"):
                        server_cli.database_now(self.data, settings)
        code, _, err = self.run_command("--backup")
        self.assertEqual(code, 2)
        self.assertIn("this command names SQLite", err)

    def test_the_accounts_are_counted_where_the_server_serves_from(self):
        # SPLIT-21: ./dmt3's count (setup, doctor) as the server's own: 0 before anything is made (and nothing made by
        # asking), then the accounts there.
        self.assertEqual(self.run_command("--count-accounts")[:2], (0, "0\n"))
        if isinstance(self, SQLiteFirstAccountTest):
            self.assertFalse(os.path.exists(os.path.join(self.data, "openDMT3.sqlite")), "a count made the database")
        self.run_command("--add-player", "BOSS", "--admin", "--password", "pass1234")
        self.run_command("--add-player", "NOVA", "--password", "pass1234")
        self.assertEqual(self.run_command("--count-accounts")[:2], (0, "2\n"))


class SwitchOnlyTest(unittest.TestCase):
    """SPLIT-22: --switch-only, ./dmt3 layout split's move: the start's switch made now and said, a database server
    still starting waited for, a refusal said in one line with the data left where it was."""

    def setUp(self):
        self.data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.data, True)
        self.server = settings_mod.Settings(self.data, argv=(), environ={"OPENDMT3_DATABASE": "postgresql://dj@db/odt3"})

    def said(self, settings, **kw):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = server_cli.switch_command(self.data, settings, **kw)
        return code, out.getvalue().strip(), err.getvalue().strip()

    def test_the_data_is_moved_waited_for_or_refused(self):
        from opendmt3.server import db, switch
        from opendmt3.server.db import config as dbconfig, copy as dbcopy
        # No database server named: nothing to move into.
        code, _, err = self.said(settings_mod.Settings(self.data, argv=(), environ={}))
        self.assertEqual(code, 2)
        self.assertIn("the settings name no database server", err)
        # A data folder no start has served from: nothing to move, once the database took the account; before, one it
        # refused was said to be fine, and what started on it next failed.
        with mock.patch.object(dbcopy, "holds", lambda config: {"rows": 0}):
            self.assertEqual(self.said(self.server)[:2], (0, "no data here yet: nothing to move into postgresql://dj@db"
                                                             ":5432/odt3"))
        wrong = mock.Mock(side_effect=db_errors.Error("the database refused the account or its password"))
        with mock.patch.object(dbcopy, "holds", wrong):
            self.assertEqual(self.said(self.server), (2, "", "refused: the database refused the account or its "
                                                             "password"))
        # An account the server refused the database: with the one command that lets it in, as a start says it.
        denied = mock.Mock(side_effect=db_errors.Refused("permission denied for database odt3", code="42501"))
        with mock.patch.object(dbcopy, "holds", denied):
            code, out, err = self.said(self.server)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("as the server's admin, in the database odt3: GRANT CONNECT ON DATABASE odt3 ", err)
        # Its SQLite file served from: moved, once the server answers (the start's wait, said once), in one try.
        path = switch.sqlite_file(self.data)
        serving = db.connect(path)
        tries, slept, asked = [], [], []
        wanted = settings_mod.database_config(self.server)

        async def sleep(seconds):
            slept.append(seconds)

        def holds(config):
            asked.append(config.host)
            if len(asked) < 3:
                raise db_errors.Gone("connection refused")
            return {"version": None, "rows": 0, "tables": {}}

        def at_start(data, settings):
            tries.append(1)
            return wanted, "Switched to postgresql://dj@db:5432/odt3: 12 rows copied in 0.1 s (backup b)."
        with mock.patch.object(server_cli.switch, "at_start", at_start), mock.patch.object(dbcopy, "holds", holds):
            # A server still serves from the file (here its connection): refused, as what it keeps after the copy would
            # be in neither place; nothing tried.
            with self.assertLogs("opendmt3.server", "INFO") as logged:
                code, out, err = self.said(self.server, sleep=sleep)
            self.assertEqual((code, out, err), (2, "", "refused: a server still serves from %s: stop it, then move the "
                                                       "data" % path))
            self.assertEqual((slept, tries), ([2.0, 2.0], []))
            self.assertEqual(len([line for line in logged.output if "does not answer yet" in line]), 1)
            serving.close()
            code, out, _ = self.said(self.server, sleep=sleep)
        self.assertEqual((code, out, len(tries)), (0, "Switched to postgresql://dj@db:5432/odt3: 12 rows copied in "
                                                      "0.1 s (backup b).", 1))
        os.remove(os.path.join(self.data, switch.IN_USE))

        # A refusal of the layer's (a target that holds other data): one line with its why, the data where it was.
        def refused(data, settings):
            switch._write(data, switch.FAILED, {"code": "holds_data", "why": "that database holds data"})
            return dbconfig.Config("sqlite", path=path), "Not switched"
        with mock.patch.object(server_cli.switch, "at_start", refused), \
                mock.patch.object(dbcopy, "holds", lambda config: {"rows": 3}):
            code, out, err = self.said(self.server)
        self.assertEqual((code, out, err), (2, "", "refused: not moved to postgresql://dj@db:5432/odt3: that "
                                                    "database holds data"))
        # The last run on another database server, neither with any data: a first start on one named by mistake. Before,
        # a traceback.
        switch.record(self.data, dbconfig.parse("postgresql://dj@other/odt3"))
        with mock.patch.object(dbcopy, "holds", lambda config: {"rows": 0}):
            self.assertEqual(self.said(self.server), (0, "no data here yet: nothing to move into postgresql://dj@db:5432"
                                                         "/odt3", ""))
        self.assertEqual(switch.in_use(self.data)["address"], "postgresql://dj@db:5432/odt3 (no password)")
        # The data there already: nothing to move, the account tried all the same.
        with mock.patch.object(dbcopy, "holds", lambda config: {"rows": 12}):
            self.assertEqual(self.said(self.server)[:2], (0, "the data is in postgresql://dj@db:5432/odt3 already: "
                                                             "nothing to move"))
        with mock.patch.object(dbcopy, "holds", wrong):
            self.assertEqual(self.said(self.server)[0], 2)

    def test_a_server_that_never_answers_costs_no_backup(self):
        # SPLIT-28: the address reaches nothing for the whole wait: plain words with the next step, not the driver's,
        # and the owner's backups as they were. Before, every try in the wait made one and pushed an older one out, and
        # 90 s of them replaced all seven the owner had.
        from opendmt3.server import db, switch
        from opendmt3.server.db import copy as dbcopy
        from opendmt3.server.services import backups
        path = switch.sqlite_file(self.data)
        db.connect(path).close()
        kept = [backups.make(path, self.data, now=1800000000 + n) for n in range(backups.KEEP)]
        moments = iter(range(0, 1000, 10))

        async def sleep(seconds):
            pass
        with mock.patch.object(dbcopy, "holds", mock.Mock(side_effect=db_errors.Gone("connection refused"))), \
                self.assertLogs("opendmt3.server", "INFO"):
            code, out, err = self.said(self.server, sleep=sleep, clock=lambda: next(moments))
        self.assertEqual((code, out, err), (2, "", "refused: the database server at postgresql://dj@db:5432/odt3 did "
                                                    "not answer within 90 s: check that it runs and that this server "
                                                    "reaches its address"))
        self.assertEqual(sorted(b["name"] for b in backups.all_backups(self.data)), sorted(kept))


def _server_case(kind):
    @unittest.skipUnless(os.environ.get(ENV[kind]), "%s is not set: no %s server to try (tests/e2e/db/run.sh)"
                         % (ENV[kind], kind))
    class ServerFirstAccountTest(FirstAccountBase, unittest.TestCase):

        @classmethod
        def setUpClass(cls):
            from tests.server.test_db_servers import Scratch
            cls.scratch = Scratch(kind)

        @classmethod
        def tearDownClass(cls):
            cls.scratch.drop_all()

        def setUp(self):
            super().setUp()
            # A new, empty database a test: the first account's command makes its tables, as a chart's first pod.
            made = self.scratch.new()
            self.config = made
            # Its address as a deployment gives it (the password apart), with the run's TLS mode.
            self.address = "%s://%s@%s:%d/%s?tls=%s" % (kind, made.user, made.host, made.port, made.name, made.tls)

        def environ(self):
            return {"OPENDMT3_DATABASE": self.address, "OPENDMT3_DB_PASSWORD": self.config.password or ""}

        def test_a_new_data_folder_on_a_database_with_accounts_makes_none(self):
            # The chart installed again with a new volume on the database it served from (or a volume that was lost):
            # the accounts are in the database, so none is made, and no SQLite file either, whose presence would have
            # the server's start refuse the database as one that holds data, and serve from the new file.
            from opendmt3.server import switch
            self.run_command("--add-player", "BOSS", "--admin", "--password", "pass1234", "--if-no-accounts")
            self.data = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, self.data, True)
            code, said, _ = self.run_command("--add-player", "NOVA", "--admin", "--password", "pass5678",
                                             "--if-no-accounts")
            self.assertEqual((code, said.strip()), (0, "1 accounts already; none made"))
            self.assertEqual(self.logins(), ["BOSS"])
            self.assertFalse(os.path.exists(switch.sqlite_file(self.data)))
            settings = settings_mod.Settings(self.data, argv=(), environ=self.environ())
            wanted, words = switch.at_start(self.data, settings)
            self.assertEqual((wanted.kind, words), (kind, None))

        def test_the_data_folders_sqlite_data_moves_into_the_server(self):
            # SPLIT-22 on a real server: two accounts made on SQLite, --switch-only moves them, the count is there.
            sqlite = {"OPENDMT3_DATABASE": "", "OPENDMT3_DB_PASSWORD": ""}
            with mock.patch.object(self, "environ", lambda: sqlite):
                self.run_command("--add-player", "BOSS", "--admin", "--password", "pass1234")
                self.run_command("--add-player", "NOVA", "--password", "pass1234")
            code, said, err = self.run_command("--switch-only")
            self.assertEqual(code, 0, err)
            self.assertRegex(said.strip(), r"^Switched to %s://.*: \d+ rows copied in" % kind)
            self.assertEqual(self.run_command("--count-accounts")[:2], (0, "2\n"))
            self.assertEqual(self.logins(), ["BOSS", "NOVA"])
            # Again: there already.
            self.assertIn("already: nothing to move", self.run_command("--switch-only")[1])
            # With a wrong password: refused, the same on a data folder no start has served from.
            wrong = dict(self.environ(), OPENDMT3_DB_PASSWORD="wrong-one")
            for data in (self.data, tempfile.mkdtemp()):
                self.addCleanup(shutil.rmtree, data, True)
                with mock.patch.object(self, "environ", lambda: wrong), mock.patch.object(self, "data", data):
                    code, said, err = self.run_command("--switch-only")
                self.assertEqual((code, said), (2, ""), err)
                self.assertIn("refused: ", err)
            # One the server does not have yet, for a new data folder: the first start makes it.
            self.data = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, self.data, True)
            self.address = self.address.replace("/" + self.config.name, "/%s_none" % self.config.name)
            self.assertEqual(self.run_command("--switch-only")[::2], (0, ""))

    ServerFirstAccountTest.__name__ = ServerFirstAccountTest.__qualname__ = "%sFirstAccountTest" % {
        "postgresql": "PostgreSQL", "mysql": "MySQL", "mariadb": "MariaDB"}[kind]
    return ServerFirstAccountTest


PostgreSQLFirstAccountTest = _server_case("postgresql")
MySQLFirstAccountTest = _server_case("mysql")
MariaDBFirstAccountTest = _server_case("mariadb")


if __name__ == "__main__":
    unittest.main()
