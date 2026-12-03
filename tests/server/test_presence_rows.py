"""SPLIT-07: each service's row of presence (step 17, services/presence.py), which the site and admin services of a split
read the game server by: the game's links, start and messages, whether it listens; rows not written for FRESH seconds
not counted and those past FORGOTTEN taken away; a stopped service's row gone; the site services' unsigned launchers
summed; a reader asking the database at most once a READ_SECONDS; the keeper writing at once and leaving at its stop,
and writing again within a second while its service does not listen yet (SPLIT-27); a Site of a split reading the game
through the rows. On SQLite here, and on each server OPENDMT3_TEST_POSTGRESQL, _MYSQL and _MARIADB name
(tests/e2e/db/run.sh): a database at step 16 brought up to 17, then the same."""

import asyncio
import os
import shutil
import tempfile
import unittest

from opendmt3.server import db
from opendmt3.server.services import presence, records as rec

ENV = {"postgresql": "OPENDMT3_TEST_POSTGRESQL", "mysql": "OPENDMT3_TEST_MYSQL", "mariadb": "OPENDMT3_TEST_MARIADB"}
LINKS = [{"address": "192.0.2.7", "online": True, "player": "NOVA", "version": 3},
         {"address": "192.0.2.8", "online": False, "player": None, "version": 3}]


class Clock:
    def __init__(self, now=1800000000.0):
        self.now = now

    def __call__(self):
        return self.now


class RowsBase:

    def write(self, service, instance, facts, now, started=1799999000, listening=True):
        connection = self.connect()
        try:
            presence.write(connection, service, instance, started, listening, facts, now=now)
        finally:
            connection.close()

    def test_the_game_is_read_from_its_rows_and_a_quiet_row_ages_out(self):
        clock = Clock()
        messages = [{"at": 1799999990.5, "name": "LOGIN"}, {"at": 1799999995.0, "name": "PLAY"}]
        self.write("game", "pod-a:1", {"links": LINKS, "messages": messages, "kept": 2}, clock.now)
        self.write("site", "pod-b:1", {"anonymous": {"count": 2, "now": 1}}, clock.now)
        self.write("site", "pod-c:1", {"anonymous": {"count": 1, "now": 0}}, clock.now)
        seen = presence.Rows(self.connect, clock=clock)
        self.assertTrue(seen.present)
        self.assertEqual((seen.online(), len(seen.links()), seen.started(), seen.message_count()), (1, 2, 1799999000, 2))
        self.assertEqual([m["name"] for m in seen.received()], ["LOGIN", "PLAY"])
        self.assertIs(seen.listening(), True)
        self.assertEqual(seen.anonymous(), {"count": 3, "now": 1})
        self.assertEqual(sorted(r["service"] for r in seen.rows()), ["game", "site", "site"])
        # Nothing of this process to hold.
        with seen.held():
            pass
        # Past FRESH without a write: no game here (the lamp off), its links none.
        clock.now += presence.FRESH + 1
        self.assertFalse(seen.present)
        self.assertEqual((seen.links(), seen.online(), seen.started(), seen.listening()), ([], 0, None, False))

    def test_a_reader_asks_at_most_once_a_while_and_a_stopped_service_leaves(self):
        clock = Clock()
        self.write("game", "pod-a:1", {"links": LINKS[:1], "messages": [], "kept": 0}, clock.now)
        seen = presence.Rows(self.connect, clock=clock)
        self.assertEqual(seen.online(), 1)
        # Within READ_SECONDS the rows read last are kept: a change shows at the next read after it.
        self.write("game", "pod-a:1", {"links": [], "messages": [], "kept": 0}, clock.now)
        self.assertEqual(seen.online(), 1)
        clock.now += presence.READ_SECONDS
        self.assertEqual(seen.online(), 0)
        # Stopped: its row gone.
        connection = self.connect()
        try:
            presence.leave(connection, "game", "pod-a:1")
        finally:
            connection.close()
        clock.now += presence.READ_SECONDS
        self.assertFalse(seen.present)

    def test_a_row_is_judged_by_the_databases_clock_and_says_the_newest_start(self):
        # SPLIT-30: the services' hosts with clocks an hour apart: each row's time and its age are the database's, so
        # the game is here. And a container started again has its name and number back: its row says the new start.
        from unittest import mock
        real = presence.time.time
        with mock.patch.object(presence.time, "time", lambda: real() - 3600):
            self.write("game", "pod-a:1", {"links": LINKS}, None, started=1799999000)
        with mock.patch.object(presence.time, "time", lambda: real() + 3600):
            self.assertEqual(presence.Rows(self.connect).online(), 1)
        self.write("game", "pod-a:1", {"links": []}, None, started=1800000500)
        self.assertEqual(presence.Rows(self.connect).started(), 1800000500)
        self.assertEqual(self.count(), 1)

    def test_rows_past_forgotten_are_taken_away_at_the_next_write(self):
        self.write("game", "gone:1", {}, 1800000000)
        self.write("site", "here:1", {}, 1800000000 + presence.FORGOTTEN + 1)
        connection = self.connect()
        try:
            left = [r[0] for r in connection.execute("SELECT instance FROM service_presence").fetchall()]
        finally:
            connection.close()
        self.assertEqual(left, ["here:1"])

    def test_the_keeper_writes_at_once_and_leaves_at_its_stop(self):
        database = self.database()
        seen = []

        async def run():
            stop = asyncio.Event()
            keeper = asyncio.ensure_future(presence.keep(database, "site", lambda: {"anonymous": {"count": 0, "now": 0}},
                                                         lambda: True, stop))
            for _ in range(200):
                await asyncio.sleep(0.02)
                seen.append(self.count())
                if seen[-1]:
                    break
            stop.set()
            await keeper
        asyncio.run(run())
        self.assertEqual((seen[-1], self.count()), (1, 0))

    def test_a_service_not_listening_yet_is_written_again_within_a_second(self):
        # SPLIT-27: the first row comes at the service's start, before its listener is up (listening false): written
        # again every STARTING seconds until it listens, then every EVERY seconds, so its lamp lights as soon as it
        # does. Before, that first row said "not listening" for EVERY seconds after the service was up (on kind the
        # Network tile showed the site and the admin pink ten seconds after their start).
        database = self.database()
        heard, waits, rows = iter([False, False, True, True]), [], []

        def listening():
            return next(heard)

        async def wait(seconds):
            # The keeper's pause between writes, kept; the stop after the fourth write.
            waits.append(seconds)
            rows.append(self.listening_now())
            return len(waits) == 4

        async def run():
            await presence.keep(database, "site", lambda: {}, listening, asyncio.Event(), wait=wait)
        asyncio.run(run())
        self.assertEqual(waits, [presence.STARTING, presence.STARTING, presence.EVERY, presence.EVERY])
        self.assertEqual(rows, [False, False, True, True])

    def listening_now(self):
        """The one row's listening, as written (0 or 1 on every backend)."""
        connection = self.connect()
        try:
            return bool(connection.execute("SELECT listening FROM service_presence").fetchone()[0])
        finally:
            connection.close()

    def count(self):
        connection = self.connect()
        try:
            return connection.execute("SELECT COUNT(*) FROM service_presence").fetchone()[0]
        finally:
            connection.close()


class SQLitePresenceRowsTest(RowsBase, unittest.TestCase):

    def setUp(self):
        self.data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.data, True)
        self.path = os.path.join(self.data, "openDMT3.sqlite")
        db.connect(self.path).close()

    def connect(self):
        return db.connect(self.path)

    def database(self):
        return db.SQLiteDatabase(self.path)

    def test_a_site_of_a_split_reads_the_game_through_the_rows(self):
        try:
            from opendmt3.server.web.app import Site
        except ImportError:
            self.skipTest("needs the web libraries")
        self.write("game", "pod-a:1", {"links": LINKS, "messages": [], "kept": 0}, presence.time.time())
        site = Site(self.data)
        self.addCleanup(rec.share, False)
        site.split("admin")
        self.assertEqual((site.role, site.presence.online(), site.presence.present), ("admin", 1, True))
        # The launchers heard kept in the database.
        from opendmt3.server.web import launchers
        self.assertIsInstance(site.launchers, launchers.Rows)


def _server_case(kind):
    @unittest.skipUnless(os.environ.get(ENV[kind]), "%s is not set: no %s server to try (tests/e2e/db/run.sh)"
                         % (ENV[kind], kind))
    class ServerPresenceRowsTest(RowsBase, unittest.TestCase):

        @classmethod
        def setUpClass(cls):
            from tests.server.test_db_servers import Scratch
            cls.scratch = Scratch(kind)

        @classmethod
        def tearDownClass(cls):
            cls.scratch.drop_all()

        def setUp(self):
            from opendmt3.server.db import servers, upgrade
            # A database at step 16 brought up to 17 in the server's own words, as an upgrade does.
            config = self.scratch.new()
            before = servers.Database(config, db.dialect_for(kind))
            try:
                upgrade.prepare(before, db.STEPS[:16], 16, db.statements, "test")
            finally:
                before.close()
            self._database = db.open_database(config)
            self.addCleanup(self._database.close)

        def connect(self):
            return self._database.connect("site")

        def database(self):
            return self._database

    ServerPresenceRowsTest.__name__ = ServerPresenceRowsTest.__qualname__ = "%sPresenceRowsTest" % {
        "postgresql": "PostgreSQL", "mysql": "MySQL", "mariadb": "MariaDB"}[kind]
    return ServerPresenceRowsTest


PostgreSQLPresenceRowsTest = _server_case("postgresql")
MySQLPresenceRowsTest = _server_case("mysql")
MariaDBPresenceRowsTest = _server_case("mariadb")


if __name__ == "__main__":
    unittest.main()
