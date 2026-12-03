"""SPLIT-04: the launchers heard kept in the database (step 16: launchers_seen, web/launchers.py Rows), where the
admin service of a split reads what the site heard: a signed launcher's row at its first call, then at most once a
minute with the calls heard between; the same fields as the list kept in memory; a day unheard and its row goes; an
account deleted takes its rows; calls without a sign-in counted in the process alone, never a row. On SQLite here,
and on each server OPENDMT3_TEST_POSTGRESQL, _MYSQL and _MARIADB name (tests/e2e/db/run.sh): a database at step 15
brought up to 16, then the same."""

import os
import shutil
import tempfile
import unittest

from opendmt3.server import db
from opendmt3.server.services import accounts as acc
from opendmt3.server.web import launchers

ENV = {"postgresql": "OPENDMT3_TEST_POSTGRESQL", "mysql": "OPENDMT3_TEST_MYSQL", "mariadb": "OPENDMT3_TEST_MARIADB"}


class Clock:
    """A clock the test moves."""

    def __init__(self, now=1800000000):
        self.now = now

    def __call__(self):
        return self.now


class RowsBase:
    """The cases, on a connection the subclass opens (connection()) to a database at this version, with one player."""

    def rows(self, clock):
        return launchers.Rows(self.connect, clock=clock)

    def test_a_signed_launcher_is_kept_once_a_minute_with_its_calls_and_read_as_in_memory(self):
        clock = Clock()
        seen = self.rows(clock)
        player = self.player
        # One PC on an IPv6 network: its /64 is one sender, whichever of its addresses a call comes from.
        seen.heard("2001:db8:1:2::5", "0.8.0", player)
        clock.now += 10
        seen.heard("2001:db8:1:2::5", "0.8.0", player)
        seen.heard("2001:db8:1:2::5", "0.8.1", player)
        # Within the minute: the first call alone is written.
        [row] = seen.view()
        self.assertEqual((row["version"], row["calls"], row["first_seen"], row["last_seen"]),
                         ("0.8.0", 1, 1800000000, 1800000000))
        # A minute on: written again with the calls heard between, its version and address as heard last.
        clock.now += 60
        seen.heard("2001:db8:1:2::6", "0.8.1", player)
        [row] = seen.view()
        self.assertEqual((row["address"], row["version"], row["calls"], row["last_seen"]),
                         ("2001:db8:1:2::6", "0.8.1", 4, 1800000070))
        self.assertEqual((row["login_id"], row["dj_name"], row["player"], row["now"]),
                         ("NOVA", "DJ NOVA", player["id"], True))
        # The same fields as the list kept in memory.
        memory = launchers.Launchers(clock=clock)
        memory.heard("2001:db8:1:2::6", "0.8.1", player)
        self.assertEqual(sorted(row), sorted(memory.view()[0]))
        # Read by another service (another Rows on the same database): the same row.
        self.assertEqual(self.rows(clock).view(), [row])

    def test_a_day_unheard_takes_the_row_and_a_deleted_account_its_rows(self):
        clock = Clock()
        seen = self.rows(clock)
        seen.heard("198.51.100.7", "0.8.0", self.player)
        clock.now += launchers.KEPT + 1
        # Past a day: not shown, and gone once another launcher is written.
        self.assertEqual(seen.view(), [])
        other = self.make_player("RIO", "RIO")
        seen.heard("203.0.113.9", "0.8.0", other)
        self.assertEqual([r["login_id"] for r in seen.view()], ["RIO"])
        self.assertEqual(self.count(), 1)
        # The account deleted: its rows with it.
        connection = self.connect()
        try:
            db.write(connection, lambda: connection.execute("DELETE FROM accounts WHERE id = ?", (other["id"],)))
        finally:
            connection.close()
        self.assertEqual((seen.view(), self.count()), ([], 0))

    def test_a_row_is_written_once_the_answer_is_sent_and_a_failed_one_with_the_next(self):
        # SPLIT-29: a launcher's call noted while its request is answered: nothing asked of the database until the
        # answer is out (later's job), and a write that fails leaves its calls for the launcher's next row.
        from opendmt3.server.db import errors
        clock, jobs, asked = Clock(), [], []

        def connect():
            asked.append(1)
            if len(asked) == 1:
                raise errors.Gone("the server went away")
            return self.connect()
        seen = launchers.Rows(connect, clock=clock, later=lambda job: jobs.append(job) or True)
        seen.heard("198.51.100.7", "0.8.0", self.player)
        self.assertEqual((len(jobs), asked), (1, []))
        jobs.pop()()
        self.assertEqual((asked, self.count()), ([1], 0))
        clock.now += launchers.WRITE
        seen.heard("198.51.100.7", "0.8.0", self.player)
        jobs.pop()()
        self.assertEqual([row["calls"] for row in seen.view()], [2])

    def test_a_row_goes_by_the_databases_clock(self):
        # SPLIT-37: the site's host 20 minutes behind the database's: the launcher it hears is here now. Before, a row
        # had the site's host's time, and the admin service's page on another host said it was gone.
        import time
        from unittest import mock
        seen = launchers.Rows(self.connect)
        with mock.patch.object(seen, "_clock", lambda: time.time() - 1200):
            seen.heard("198.51.100.7", "0.8.0", self.player)
        [row] = launchers.Rows(self.connect).view()
        self.assertTrue(row["now"])
        self.assertLess(abs(row["last_seen"] - time.time()), 60)

    def test_calls_without_a_sign_in_are_counted_here_and_never_a_row(self):
        clock = Clock()
        seen = self.rows(clock)
        seen.heard("192.0.2.1", "0.8.0")
        seen.heard("2001:db8:1:2::5", "0.8.0")
        seen.heard("2001:db8:1:2::6", "0.8.0")
        # Two senders (one IPv6 /64), no row.
        self.assertEqual((seen.anonymous(), self.count()), ({"count": 2, "now": 2}, 0))
        # The same PC signs in: its sender is a launcher of its own, no anonymous one any more.
        seen.heard("192.0.2.1", "0.8.0", self.player)
        self.assertEqual((seen.anonymous()["count"], self.count()), (1, 1))

    def count(self):
        connection = self.connect()
        try:
            return connection.execute("SELECT COUNT(*) FROM launchers_seen").fetchone()[0]
        finally:
            connection.close()

    def make_player(self, login, dj):
        connection = self.connect()
        try:
            return db.write(connection, lambda: acc.Accounts(connection).create(login, "pass1234", dj))
        finally:
            connection.close()


class SQLiteRowsTest(RowsBase, unittest.TestCase):

    def setUp(self):
        self.data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.data)
        self.path = os.path.join(self.data, "openDMT3.sqlite")
        db.connect(self.path).close()
        self.player = self.make_player("NOVA", "DJ NOVA")

    def connect(self):
        return db.connect(self.path)


def _server_case(kind):
    @unittest.skipUnless(os.environ.get(ENV[kind]), "%s is not set: no %s server to try (tests/e2e/db/run.sh)"
                         % (ENV[kind], kind))
    class ServerRowsTest(RowsBase, unittest.TestCase):

        @classmethod
        def setUpClass(cls):
            from tests.server.test_db_servers import Scratch
            cls.scratch = Scratch(kind)

        @classmethod
        def tearDownClass(cls):
            cls.scratch.drop_all()

        def setUp(self):
            from opendmt3.server.db import servers, upgrade
            # A database at step 15 brought up to 16 in the server's own words, as an upgrade does.
            config = self.scratch.new()
            database = servers.Database(config, db.dialect_for(kind))
            try:
                upgrade.prepare(database, db.STEPS[:15], 15, db.statements, "test")
            finally:
                database.close()
            self.database = db.open_database(config)
            self.addCleanup(self.database.close)
            self.player = self.make_player("NOVA", "DJ NOVA")

        def connect(self):
            connection = self.database.connect("site")
            # close() gives it back to the pool, as a request's connection is.
            connection.close = connection.release
            return connection

    ServerRowsTest.__name__ = ServerRowsTest.__qualname__ = "%sRowsTest" % {
        "postgresql": "PostgreSQL", "mysql": "MySQL", "mariadb": "MariaDB"}[kind]
    return ServerRowsTest


PostgreSQLRowsTest = _server_case("postgresql")
MySQLRowsTest = _server_case("mysql")
MariaDBRowsTest = _server_case("mariadb")


if __name__ == "__main__":
    unittest.main()
