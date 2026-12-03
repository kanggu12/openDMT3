"""SERVICES: the services on each server backend answer as on SQLite. One scenario of the
services' calls at fixed moments (accounts and their keys, plays and every list made of them, the first places, the
crews, the cabinets and sessions, MAX points, the spool's replay under its marks, a backup and its restore) runs on a
new SQLite file and on a new database of each server named in the environment, and every answer is compared as plain
values (a row as a dict, a number as a number). A server not named is skipped, with why (tests/e2e/db/run.sh names
pg17, mysql8.4 and mariadb11.8)."""

import os
import shutil
import tempfile
import threading
import unittest
from unittest import mock

from opendmt3.server import db
from opendmt3.server.db import servers
from opendmt3.server.services import accounts, backups, records
from tests.server.test_db_servers import Scratch, on_server

# The moments the scenario's plays and changes are kept at (fixed: two runs give the same answers): a Monday noon in
# the server's zone, then a day apart.
DAY = 86400


def plain(value):
    """An answer as plain values: a row (sqlite3's or a server's) as a dict of its columns, lists and tuples as lists,
    bytes of a memoryview as bytes."""
    if hasattr(value, "keys") and not isinstance(value, dict):
        return {key: plain(value[key]) for key in value.keys()}
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    if isinstance(value, memoryview):
        return bytes(value)
    return value


def only(rows, *keys):
    """Each row (a dict) with these keys alone: what does not change between two runs (no hash, no card number)."""
    return [{key: row[key] for key in keys} for row in plain(rows)]


def stage(song, pattern, score):
    return {"song": song, "pattern": pattern, "score": score, "counts": [1, 2, 3, 4, 5, 6, 7], "raw": bytes(range(47))}


def scenario(database, data, start):
    """The services' calls on `database` (db.SQLiteDatabase or a server's), at moments from `start`: their answers by
    name, as plain values."""
    from opendmt3.server import server as srv
    from opendmt3.server.services import accounts as acc, activity as act, backups as bak, crews as cr
    from opendmt3.server.services import players as pl, records as rec, spool as sp
    out = {}
    connection = database.connect("game")
    try:
        accounts = acc.Accounts(connection)
        # Three players and an admin, in mixed letter cases (one DJ name beyond ASCII): their keys as folded.
        accounts.create("BoSs", "pass1234", "Boss", is_admin=True)
        for login, dj in (("NoVa", "Été DJ"), ("rio", "Rio"), ("HANA", "hana mk2")):
            accounts.create(login, "pass1234", dj)
        accounts.set_dj_name("rio", "Rio Mk2")
        accounts.set_password("NOVA", "pass5678")
        out["accounts"] = only(accounts.all(), "login_id", "login_key", "dj_name", "dj_key", "is_admin", "disabled")
        out["by_login"] = plain(accounts.by_login("nova")["login_id"])
        out["retired"] = plain(connection.execute("SELECT COUNT(*) FROM cards_retired").fetchone()[0])
        # The last admin's rule: refused for the only one, given then taken for another.
        out["last_admin"] = accounts.leaves_no_admin("BOSS")
        accounts.set_admin("hana", True)
        accounts.set_disabled("boss", True)
        try:
            accounts.set_admin("HANA", False)
            out["took_last"] = True
        except acc.AccountError:
            out["took_last"] = False
        accounts.set_disabled("BOSS", False)
        # Tokens ended twice: one row (insert_new).
        accounts.end_token("tok1", 2, start + DAY)
        accounts.end_token("tok1", 2, start + 2 * DAY)
        out["ended"] = plain([tuple(r) for r in connection.execute("SELECT id, expires FROM revoked_tokens")])
        ids = {row["login_id"]: row["id"] for row in accounts.all()}
        nova, rio, hana = ids["NoVa"], ids["rio"], ids["HANA"]
        # Cabinets and sessions (upsert, insert_id).
        activity = act.Activity(connection)
        activity.seen("198.51.100.7", "1.0", "198.51.100.7:4000", at=start)
        activity.seen("198.51.100.7", "1.1", "198.51.100.7:4001", at=start + 60)
        out["cabinets"] = plain([tuple(r) for r in connection.execute(
            "SELECT machine_key, version, address, first_seen, last_seen FROM cabinets")])
        session = activity.start("198.51.100.7", nova, at=start + 120)
        # Plays: charts played more than once, ties in score, three modes, a month apart.
        records = rec.Records(connection)
        plays = [(nova, 0, stage(56, 1, 4000), 0), (nova, 0, stage(56, 1, 4530), 1), (rio, 0, stage(56, 1, 4530), 2),
                 (hana, 0, stage(56, 2, 9000), 3), (rio, 1, stage(12, 2, 99000), 4), (nova, 1, stage(12, 2, 98000), 5),
                 (hana, 2, stage(7, 3, 5000), 6), (nova, 0, stage(57, 1, 7000), 30), (rio, 0, stage(57, 1, 6999), 31),
                 (hana, 0, stage(56, 1, 4530), 32)]
        for who, mode, record, day in plays:
            records.add(who, "198.51.100.7", mode, record, at=start + day * DAY + 3600, session_id=session)
        activity.end(session, "198.51.100.7", at=start + 200)
        keys = ("id", "account_id", "mode", "song", "pattern", "score", "played_at", "dj_name")
        out["recent"] = only(records.recent(None, 20, before=True), *keys + ("prior_best",))
        out["recent_nova"] = only(records.recent(nova, 3), *keys)
        out["new_records"] = only(records.new_records(5), *keys + ("prior_best",))
        out["records_by_chart"] = only(records.records_by_chart(5), *keys + ("prior_best",))
        out["count"] = [records.count(), records.count(nova)]
        for mode in (0, 1, 2):
            out["total_%d" % mode] = plain(records.rankings(mode))
            out["best30_%d" % mode] = plain(records.rankings(mode, by="best30"))
        out["between"] = plain(records.rankings_between(0, start, start + 10 * DAY))
        out["months"] = plain(records.past_months(0, [(start + 29 * DAY, start + 60 * DAY), (start, start + 29 * DAY)]))
        out["totals"] = plain(records.totals())
        out["places"] = plain(records.places(nova))
        out["songs"] = plain(records.songs())
        out["boards"] = plain(records.boards(56))
        out["podiums"] = plain(records.podiums(0, 1))
        out["firsts"] = plain(records.first_places())
        out["bests"] = plain(records.bests(nova))
        out["summary"] = plain(records.summary(nova))
        out["log"] = only(records.log(None, None, None, 4, 2), *keys)
        out["log_songs"] = only(records.log(None, None, [56], 50, 0), *keys)
        out["log_none"] = only(records.log(None, None, [], 50, 0), *keys)
        out["log_totals"] = plain(records.log_totals(None, start + 20 * DAY, None))
        # The file's rows in their order (its batches are the backend's own: SQLite's cursor's, a server's spans of time),
        # everyone's, one player's since a moment, and none.
        out["log_all"] = [row for batch in records.log_all(None, None, None, batch=4) for row in only(batch, *keys)]
        out["log_all_one"] = [row for batch in records.log_all(nova, start + 20 * DAY, None, batch=2)
                              for row in only(batch, *keys)]
        out["log_all_none"] = [row for batch in records.log_all(None, None, [], batch=4) for row in only(batch, *keys)]
        out["cleared"] = plain(sorted(records.cleared_by_account().items()))
        # A disabled player's first places go to the next enabled one (TOP_ENABLED).
        accounts.set_disabled("rio", True)
        out["firsts_without_rio"] = plain(records.first_places())
        accounts.set_disabled("rio", False)
        # MAX points kept in range (greatest, least).
        players = pl.Players(connection)
        players.add_points(["NoVa"], 1000)
        players.add_points(["NoVa"], -5000)
        players.earned(rio, 300)
        out["points"] = plain([tuple(r) for r in connection.execute(
            "SELECT login_id, max_points FROM accounts ORDER BY id")])
        # Crews: made (insert_id), an invite twice (upsert), a member, points never below 0 (greatest).
        crews = cr.Crews(connection)
        crew = crews.make(nova, "Made Up", "NoVa", now=start)
        crews.invite(crew, rio, nova, "NoVa", now=start + 10)
        # Again once the first is past its days: the new invite in its place (upsert).
        again_at = start + 10 + cr.INVITE_SECONDS + 1
        crews.invite(crew, rio, nova, "NoVa", now=again_at)
        out["invites"] = plain([tuple(r) for r in connection.execute(
            "SELECT crew_id, account_id, invited_by, at FROM crew_invites")])
        crews.join(crew, rio, "rio", now=again_at + 30)
        crews.credit(nova, 40, "server", now=again_at + 40)
        crews.credit(rio, 25, cr.SOURCES[1], now=again_at + 50)
        out["crew_points"] = [crews.points(crew), crews.points(crew, again_at, again_at + 45)]
        out["crew_ranking"] = plain(crews.ranking())
        out["members"] = only(crews.members(crew), "login_id", "role", "crew_points")
    finally:
        connection.close()
    # The site's reads (a Site on the same database): the invite's search by the DJ names' keys, the hours of play.
    from opendmt3.server.web import crew_views, insights
    from opendmt3.server.web.app import Site
    site = Site(data, database=database)
    out["find"] = [row["dj_name"] for row in crew_views.find(site, "mk")]
    out["hours"] = plain(insights.play_hours(site, start + 40 * DAY))
    # The game's results through the spool: written once by the replay under their marks, at the moment sent.
    connection = database.connect("game")
    try:
        held = sp.Spool(sp.path_for(data))
        try:
            game = srv.GameServer(accounts=acc.Accounts(connection), records=rec.Records(connection),
                                  activity=act.Activity(connection), spool=held)
            with mock.patch.object(held, "counts", return_value={"waiting": 1, "refused": 0}):
                # As when results wait already: these go after them.
                answer = game.keep_results("HANA", "198.51.100.8", None, 0, [stage(58, 1, 1234)], 0)
            out["spooled"] = plain(answer)
            entry = held.waiting()[0]
            with mock.patch("time.time", return_value=start + 50 * DAY):
                out["replay"] = held.replay(game._replay_one)
            # The same entry's work again (a crash between the result's commit and the entry's removal): done once.
            again = game._replay_one(entry["kind"], entry["body"], entry["key"], entry["at"])
            out["again"] = again
            out["spool_plays"] = plain([tuple(r) for r in connection.execute(
                "SELECT account_id, song, score FROM plays WHERE song = 58")])
        finally:
            held.close()
    finally:
        connection.close()
    # A backup (a server's rows exported) and its restore: every table's rows the same after.
    counts = lambda: plain([tuple(r) for r in _counts(database)])  # noqa: E731 - read twice
    before = counts()
    name = bak.make(database, data, "manual")
    extra = database.connect("site")
    try:
        extra.execute("DELETE FROM plays WHERE song = 57")
    finally:
        extra.close()
    bak.restore(database, data, name)
    out["restored"] = counts() == before
    out["backup_tables"] = before
    return out


def _counts(database):
    """Each of openDMT3's tables and its rows on `database`, by name."""
    from opendmt3.server.db import copy as dbcopy
    connection = database.connect("site")
    try:
        return [(table.name, connection.execute("SELECT COUNT(*) FROM %s" % table.name).fetchone()[0])
                for table in dbcopy._tables(db.VERSION)]
    finally:
        connection.close()


class Cases:
    """The scenario on SQLite and on the class's server: the same answers."""

    kind = None

    @classmethod
    def setUpClass(cls):
        cls.scratch = Scratch(cls.kind)

    @classmethod
    def tearDownClass(cls):
        cls.scratch.drop_all()

    def run_on(self, make):
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data)
        database = make(data)
        self.addCleanup(database.close)
        import time
        start = int(time.mktime((2026, 11, 2, 12, 0, 0, 0, 0, -1)))
        return scenario(database, data, start)

    def test_every_service_answers_as_on_sqlite(self):
        # SERVICES-01
        expected = self.run_on(lambda data: db.SQLiteDatabase(os.path.join(data, "openDMT3.sqlite")))
        found = self.run_on(lambda data: db.open_database(self.scratch.new(), made_by="test"))
        for key in expected:
            with self.subTest(answer=key):
                self.assertEqual(found[key], expected[key])
        # The scenario did what it says, on both.
        self.assertTrue(found["restored"])
        self.assertEqual(found["spooled"], ["spooled", None])
        self.assertEqual(found["replay"], {"done": 1, "refused": 0, "left": 0})


    # ---------------------------------------------------------------- a restore and a reset beside another service

    def two_services(self):
        """The admin service's site, and a play kept as the game service keeps one: play(score), by a database of its
        own (another process's, its own pools), as db.write keeps every play."""
        from opendmt3.server.web.app import Site
        config = self.scratch.new()
        database, others = db.open_database(config, made_by="test"), db.open_database(config, made_by="test")
        self.addCleanup(database.close)
        self.addCleanup(others.close)
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data)
        site = Site(data, database=database)
        site.split("admin")
        connection = others.connect("game")
        self.addCleanup(connection.release)
        player = accounts.Accounts(connection).create("P1", "pw123456", "P1")

        def play(score):
            result = {"song": 9, "pattern": 1, "score": score, "counts": [0] * 7, "raw": bytes(47)}
            db.write(connection, lambda: records.Records(connection).add(player["id"], "198.51.100.7", 0, result,
                                                                         at=1800000000))

        def scores():
            read = database.connect()
            try:
                return sorted(row[0] for row in read.execute("SELECT score FROM plays").fetchall())
            finally:
                read.close()
        return site, play, scores

    def services_rows(self, site):
        """The game service's row of presence written, and a launcher's call noted, as their services do."""
        from opendmt3.server.services import presence
        connection = site.database.connect("site")
        try:
            presence.write(connection, "game", "pod-a:1", 1, True, {"links": []})
            player = accounts.Accounts(connection).by_login("P1")
        finally:
            connection.close()
        site.launchers.heard("198.51.100.%d" % (len(site.launchers.view()) + 1), "0.8.0", player)
        site.presence._read = (None, [])

    def test_a_play_saved_while_a_reset_or_a_restore_runs_is_kept(self):
        # SERVICES-07: the game service keeps a play right after the backup a reset or a restore makes first. It waits
        # for the change to end and comes after it; before, the play went with it and was in no backup either.
        from opendmt3.server.web import common
        site, play, scores = self.two_services()
        play(1)
        real, late = backups.make, []

        def make(*args, **kwargs):
            name = real(*args, **kwargs)
            thread = threading.Thread(target=play, args=(777777,))
            thread.start()
            late.append(thread)
            # Long enough for a play nothing holds to be in the database by now.
            thread.join(1.0)
            self.assertTrue(thread.is_alive())
            # The services' own rows go on meanwhile, whoever holds the writes off: before, each waited for the whole
            # change and every service looked gone, and a launcher's call had no answer until it ended.
            noted = threading.Thread(target=self.services_rows, args=(site,))
            noted.start()
            noted.join(10)
            self.assertFalse(noted.is_alive())
            self.assertTrue(site.presence.present)
            # And no limit on an idle transaction ends the hold while a long backup is made.
            held = servers._held.connections[0]
            limits = held.execute("SHOW idle_in_transaction_session_timeout" if self.kind == "postgresql"
                                  else "SELECT @@SESSION.wait_timeout").fetchone()[0]
            self.assertEqual(str(limits), "0" if self.kind == "postgresql" else "86400")
            return name
        with mock.patch.object(backups, "make", make):
            gone, kept = common._reset_plays(site, "BOSS")
            late.pop().join(30)
            self.assertEqual((gone, scores()), (1, [777777]))
            # A restore to the reset's backup: the play kept meanwhile comes after it, beside the one it brought back.
            safety = common._restore(site, kept)
            late.pop().join(30)
        self.assertEqual(scores(), [1, 777777])
        self.assertIn(safety, [b["name"] for b in backups.all_backups(site.data_dir)])
        self.assertEqual(servers._held.connections, [])
        play(2)
        self.assertEqual(scores(), [1, 2, 777777])

    def test_a_hold_the_server_ended_changes_nothing(self):
        # SERVICES-08: the server ends the connection that holds the writes (an admin, a proxy) between the backup and
        # the change: refused in words at once, the plays as they were, and the next reset works.
        from opendmt3.server.db import errors
        from opendmt3.server.web import common
        site, play, scores = self.two_services()
        play(1)
        real = backups.make

        def make(*args, **kwargs):
            name = real(*args, **kwargs)
            number = servers._held.connections[0].execute(
                "SELECT pg_backend_pid()" if self.kind == "postgresql" else "SELECT CONNECTION_ID()").fetchone()[0]
            self.scratch.run(("SELECT pg_terminate_backend(%d)" if self.kind == "postgresql" else "KILL %d") % number)
            return name
        with mock.patch.object(backups, "make", make), self.assertRaisesRegex(
                errors.Refused, "the hold on the database's writes was lost .*: nothing was changed"):
            common._reset_plays(site, "BOSS")
        self.assertEqual(scores(), [1])
        self.assertEqual(common._reset_plays(site, "BOSS")[0], 1)


@on_server("postgresql")
class PostgreSQLTest(Cases, unittest.TestCase):
    kind = "postgresql"


@on_server("mysql")
class MySQLTest(Cases, unittest.TestCase):
    kind = "mysql"


@on_server("mariadb")
class MariaDBTest(Cases, unittest.TestCase):
    kind = "mariadb"
