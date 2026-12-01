"""COPY: the data copied to another database through the backup format (db/copy.py): every table's rows, ids kept and
the next id past them, a target holding openDMT3's data refused unless replaced, a backup of another version
refused, a failure in the middle keeping none of it, the steps said; on SQLite here, and on each server
OPENDMT3_TEST_POSTGRESQL, _MYSQL and _MARIADB name (tests/e2e/db/run.sh)."""

import os
import shutil
import sqlite3
import tempfile
import unittest
from unittest import mock

from opendmt3.server import db
from opendmt3.server.db import config as dbconfig, copy as dbcopy
from opendmt3.server.services import accounts as acc, backups, progress, records as rec

ENV = {"postgresql": "OPENDMT3_TEST_POSTGRESQL", "mysql": "OPENDMT3_TEST_MYSQL", "mariadb": "OPENDMT3_TEST_MARIADB"}


def seed(path):
    """A made-up history: three accounts (one admin), plays of each, so the tables that refer to others have rows."""
    connection = db.connect(path)
    try:
        store = acc.Accounts(connection)
        records = rec.Records(connection)
        ids = [store.create(login, "pass1234", dj, is_admin=admin)["id"]
               for login, dj, admin in (("BOSS", "BOSS", True), ("NOVA", "DJ NOVA", False), ("RIO", "RIO", False))]
        at = 1762560000
        for n, account in enumerate(ids):
            for song in (1, 2, 3):
                at += 60
                records.add(account, "198.51.100.7", 0, {"song": song, "pattern": 1, "score": 500000 + n * 1000 + song,
                                                        "counts": [0] * 7, "raw": bytes(47)}, at=at)
    finally:
        connection.close()


def everything(connection):
    """Every table's rows, in key order: what a copy must give the target exactly."""
    out = {}
    for table in dbcopy._tables(db.VERSION):
        order = ", ".join(table.pk) if table.pk else ", ".join(c.name for c in table.columns)
        out[table.name] = [tuple(r) for r in connection.execute("SELECT %s FROM %s ORDER BY %s" % (
            ", ".join(c.name for c in table.columns), table.name, order)).fetchall()]
    return out


class CopyBase:
    """The cases, for any target the subclass makes (target(): an empty database's Config; open(config): a
    connection to read it with)."""

    def setUp(self):
        self.data = tempfile.mkdtemp()
        self.live = os.path.join(self.data, "openDMT3.sqlite")
        seed(self.live)
        # Through the backup format: a backup of the live database, as the Server tab's Copy makes it.
        self.backup = backups.path_of(self.data, backups.make(self.live, self.data))

    def tearDown(self):
        shutil.rmtree(self.data)

    def test_every_tables_rows_are_copied_with_their_ids(self):
        # COPY-01
        config = self.target()
        said = []
        token = progress.REPORT.set(lambda step, done, total: said.append((step, done, total)))
        try:
            result = dbcopy.copy(self.backup, config, batch=2)
        finally:
            progress.REPORT.reset(token)
        source = sqlite3.connect(self.backup)
        try:
            expected = everything(source)
        finally:
            source.close()
        self.assertEqual(result["rows"], sum(len(rows) for rows in expected.values()))
        self.assertTrue(all(t["source"] == t["target"] for t in result["tables"]))
        connection, close = self.open(config)
        try:
            self.assertEqual(everything(connection), expected)
            # A new account takes an id past the largest copied.
            made = db.write(connection, lambda: acc.Accounts(connection).create("HANA", "pass1234", "HANA"))
            self.assertGreater(made["id"], max(r[0] for r in expected["accounts"]))
        finally:
            close()
        self.assertEqual([s[0] for s in said][:2], ["prepare", "rows"])
        self.assertEqual(said[-1][0], "check")
        self.assertEqual(said[-2][1:], (result["rows"], result["rows"]))
        self.assertEqual(dbcopy.holds(config)["version"], db.VERSION)

    def test_a_dry_run_counts_everything_and_keeps_none_of_it(self):
        # COPY-05
        config = self.target()
        tried = dbcopy.copy(self.backup, config, dry_run=True)
        self.assertTrue(tried["dry_run"])
        self.assertGreater(tried["rows"], 0)
        self.assertTrue(all(t["source"] == t["target"] for t in tried["tables"]))
        self.assertEqual(dbcopy.holds(config)["rows"], 0)
        # The real copy after it finds an empty target: no replace needed.
        self.assertEqual(dbcopy.copy(self.backup, config)["rows"], tried["rows"])

    def test_a_target_holding_data_is_refused_unless_replaced(self):
        # COPY-02
        config = self.target()
        dbcopy.copy(self.backup, config)
        rows = dbcopy.holds(config)["rows"]
        with self.assertRaises(dbcopy.CopyError) as refused:
            dbcopy.copy(self.backup, config)
        self.assertEqual(sum(refused.exception.held.values()), rows)
        self.assertIn("replace", str(refused.exception))
        # Replaced: the same rows once, not twice.
        dbcopy.copy(self.backup, config, replace=True)
        self.assertEqual(dbcopy.holds(config)["rows"], rows)

    def test_a_failure_in_the_middle_keeps_none_of_it(self):
        # COPY-03
        config = self.target()
        reports = []

        def failing(step, done=None, total=None):
            # The third batch in: the target's connection lost, say (any failure inside the transaction).
            reports.append(step)
            if reports.count("rows") == 4:
                raise OSError("the connection was cut (made up)")
        with mock.patch.object(dbcopy.progress, "step", failing):
            with self.assertRaises(OSError):
                dbcopy.copy(self.backup, config, batch=1)
        self.assertEqual(dbcopy.holds(config)["rows"], 0)


    def test_the_servers_own_rows_of_state_stay_out_of_a_copy(self):
        # SPLIT-03: server_state is the running server's (the counts a split's services share): a copy neither
        # brings the backup's rows nor empties the target's, and none of it makes a database one that holds data.
        from opendmt3.server.services import state
        source = sqlite3.connect(self.backup)
        try:
            source.execute("INSERT INTO server_state (name, value, at) VALUES ('changes', 7, 1)")
            # A launcher heard on the backup's day (step 16): what that run heard, not data.
            source.execute("INSERT INTO launchers_seen (sender, account_id, address, version, first_seen, last_seen,"
                           " calls) SELECT '192.0.2.1', id, '192.0.2.1', '0.8.0', 1, 1, 1 FROM accounts LIMIT 1")
            source.commit()
        finally:
            source.close()
        config = self.target()
        dbcopy.copy(self.backup, config)
        connection, close = self.open(config)
        try:
            self.assertEqual(state.read(connection, state.CHANGES), 0)
            # The target's own count and a launcher it heard, then a copy that replaces everything: the count stays
            # where it was, the launcher (whose account the copy replaces) goes with the data.
            state.bump(connection, state.CHANGES)
            state.bump(connection, state.CHANGES)
            db.write(connection, lambda: connection.execute(
                "INSERT INTO launchers_seen (sender, account_id, address, version, first_seen, last_seen, calls)"
                " SELECT '192.0.2.2', id, '192.0.2.2', '0.8.0', 1, 1, 1 FROM accounts WHERE login_key = 'nova'"))
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM launchers_seen").fetchone()[0], 1)
        finally:
            close()
        dbcopy.copy(self.backup, config, replace=True)
        connection, close = self.open(config)
        try:
            self.assertEqual(state.read(connection, state.CHANGES), 2)
        finally:
            close()
        self.assertNotIn("server_state", dbcopy.holds(config)["tables"])
        connection, close = self.open(config)
        try:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM launchers_seen").fetchone()[0], 0)
        finally:
            close()

class SQLiteCopyTest(CopyBase, unittest.TestCase):

    def target(self):
        return dbconfig.Config("sqlite", path=os.path.join(self.data, "target", "openDMT3.sqlite"))

    def open(self, config):
        connection = db.connect(config.path)
        return connection, connection.close

    def test_a_backup_of_another_version_is_refused(self):
        # COPY-04
        other = sqlite3.connect(self.backup)
        other.execute("PRAGMA user_version=%d" % (db.VERSION - 1))
        other.close()
        with self.assertRaises(dbcopy.CopyError) as refused:
            dbcopy.copy(self.backup, self.target())
        self.assertIn("version %d" % (db.VERSION - 1), str(refused.exception))

    def test_an_empty_target_holds_nothing(self):
        self.assertEqual(dbcopy.holds(self.target()), {"version": None, "rows": 0, "tables": {}})


def _server_case(kind):
    @unittest.skipUnless(os.environ.get(ENV[kind]), "%s is not set: no %s server to copy to (tests/e2e/db/run.sh)"
                         % (ENV[kind], kind))
    class ServerCopyTest(CopyBase, unittest.TestCase):

        @classmethod
        def setUpClass(cls):
            from tests.server.test_db_servers import Scratch
            cls.scratch = Scratch(kind)

        @classmethod
        def tearDownClass(cls):
            cls.scratch.drop_all()

        def target(self):
            return self.scratch.new()

        def open(self, config):
            from opendmt3.server.db import servers
            database = servers.Database(config, db.dialect_for(config.kind))
            connection = database.connect("game")

            def close():
                connection.release()
                database.close()
            return connection, close

    ServerCopyTest.__name__ = ServerCopyTest.__qualname__ = "%sCopyTest" % {
        "postgresql": "PostgreSQL", "mysql": "MySQL", "mariadb": "MariaDB"}[kind]
    return ServerCopyTest


PostgreSQLCopyTest = _server_case("postgresql")
MySQLCopyTest = _server_case("mysql")
MariaDBCopyTest = _server_case("mariadb")


if __name__ == "__main__":
    unittest.main()
