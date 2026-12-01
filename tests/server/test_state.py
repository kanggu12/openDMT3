"""SPLIT-02: the running server's rows of state (services/state.py), the counts the services of a split share: a count
made at its first bump and added to after, read as 0 before; a bump inside a transaction kept or dropped with it; a
change to what the lists are made of (records.changed) counted on a server database in the change's own transaction,
and on SQLite (which a split never runs on) in this process alone, as before. On SQLite here, and on each server
OPENDMT3_TEST_POSTGRESQL, _MYSQL and _MARIADB name (tests/e2e/db/run.sh)."""

import os
import shutil
import tempfile
import unittest

from opendmt3.server import db
from opendmt3.server.services import records as rec, state

ENV = {"postgresql": "OPENDMT3_TEST_POSTGRESQL", "mysql": "OPENDMT3_TEST_MYSQL", "mariadb": "OPENDMT3_TEST_MARIADB"}


class StateBase:
    """The cases, on a connection the subclass opens (connection()) to a database at this version."""

    def test_a_count_is_made_at_its_first_bump_and_added_to_after(self):
        connection = self.connection()
        self.assertEqual(state.read(connection, "made-up"), 0)
        state.bump(connection, "made-up", now=1800000000)
        state.bump(connection, "made-up", now=1800000060)
        self.assertEqual(state.read(connection, "made-up"), 2)
        row = connection.execute("SELECT value, at FROM server_state WHERE name = 'made-up'").fetchone()
        self.assertEqual((row[0], row[1]), (2, 1800000060))

    def test_a_bump_inside_a_transaction_is_kept_or_dropped_with_it(self):
        connection = self.connection()
        state.bump(connection, "made-up")
        # Dropped with the transaction it was part of.
        with self.assertRaises(RuntimeError):
            with db.immediate(connection):
                state.bump(connection, "made-up")
                raise RuntimeError("the change failed (made up)")
        self.assertEqual(state.read(connection, "made-up"), 1)
        # Kept with it.
        with db.immediate(connection):
            state.bump(connection, "made-up")
        self.assertEqual(state.read(connection, "made-up"), 2)


class SQLiteStateTest(StateBase, unittest.TestCase):

    def setUp(self):
        self.data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.data)
        self._connection = db.connect(os.path.join(self.data, "openDMT3.sqlite"))
        self.addCleanup(self._connection.close)

    def connection(self):
        return self._connection

    def test_a_change_on_sqlite_is_counted_in_this_process_alone(self):
        # SQLite, which a split never runs on, keeps the count as before: no row of state written.
        before = rec.changes()
        rec.changed(self._connection)
        self.assertEqual(rec.changes(), before + 1)
        self.assertEqual(state.read(self._connection, state.CHANGES), 0)
        # SPLIT-08: shared or not, SQLite's is the process's count (it has no row to read).
        rec.share()
        self.addCleanup(rec.share, False)
        self.assertEqual(rec.changes(self._connection), before + 1)


def _server_case(kind):
    @unittest.skipUnless(os.environ.get(ENV[kind]), "%s is not set: no %s server to try (tests/e2e/db/run.sh)"
                         % (ENV[kind], kind))
    class ServerStateTest(StateBase, unittest.TestCase):

        @classmethod
        def setUpClass(cls):
            from tests.server.test_db_servers import Scratch
            cls.scratch = Scratch(kind)

        @classmethod
        def tearDownClass(cls):
            cls.scratch.drop_all()

        def setUp(self):
            from opendmt3.server.db import servers
            # A database of its own, made at this version by the server's first start.
            self.database = db.open_database(self.scratch.new())
            self.addCleanup(self.database.close)
            self._connection = self.database.connect("site")
            self.addCleanup(self._connection.release)
            self.assertIsInstance(self._connection, servers.Connection)

        def connection(self):
            return self._connection

        def test_a_change_on_a_server_database_moves_the_shared_count_in_its_transaction(self):
            # The other services of a split read it: the change and its count together, or neither.
            before = rec.changes()
            rec.changed(self._connection)
            self.assertEqual((rec.changes(), state.read(self._connection, state.CHANGES)), (before + 1, 1))
            with self.assertRaises(RuntimeError):
                with db.immediate(self._connection):
                    rec.changed(self._connection)
                    raise RuntimeError("the change failed (made up)")
            self.assertEqual(state.read(self._connection, state.CHANGES), 1)

        def test_a_split_service_reads_the_count_every_service_moves(self):
            # SPLIT-08: a change another service made (its own connection, its own process) moves the count this one
            # keeps its lists and logins by.
            rec.share()
            self.addCleanup(rec.share, False)
            before = rec.changes(self._connection)
            other = self.database.connect("site")
            try:
                rec.changed(other)
            finally:
                other.release()
            self.assertEqual(rec.changes(self._connection), before + 1)

    ServerStateTest.__name__ = ServerStateTest.__qualname__ = "%sStateTest" % {
        "postgresql": "PostgreSQL", "mysql": "MySQL", "mariadb": "MariaDB"}[kind]
    return ServerStateTest


PostgreSQLStateTest = _server_case("postgresql")
MySQLStateTest = _server_case("mysql")
MariaDBStateTest = _server_case("mariadb")


if __name__ == "__main__":
    unittest.main()
