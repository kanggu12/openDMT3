"""SPOOL: the game's spool on SQLite: what it holds survives a restart, in its owner's file alone; it holds
a bounded number; a replay writes each result once and in order, through the layer's mark even after a crash between
the result's commit and the entry's removal; the checks' refusals kept aside; results put while a replay runs."""

import asyncio
import os
import shutil
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest import mock

from opendmt3.server import db
from opendmt3.server import server as srv
from opendmt3.server.db import baseline, errors
from opendmt3.server.services import accounts as acc, activity as act, crews, records as rec
from opendmt3.server.services import spool as sp
from tests.e2e.web import results


class SpoolTest(unittest.TestCase):

    def setUp(self):
        self.data = tempfile.mkdtemp()
        self.path = sp.path_for(self.data)
        # The database the replay writes to: a table of results, and the layer's marks (the step that brings them to
        # SQLite comes with 0.6.0's step 14: made here by hand).
        self.main = sqlite3.connect(os.path.join(self.data, "main.sqlite"), isolation_level=None,
                                    check_same_thread=False)
        self.main.execute("CREATE TABLE results (id INTEGER PRIMARY KEY, player INTEGER, score INTEGER)")
        self.main.execute("CREATE TABLE %s (mark TEXT NOT NULL PRIMARY KEY, at INTEGER NOT NULL)" % baseline.MARKS)
        self.main_lock = threading.Lock()

    def tearDown(self):
        self.main.close()
        shutil.rmtree(self.data)

    def write(self, kind, body, key, at):
        """The work a result written at once does: one row, under the entry's key as its write's mark."""
        with self.main_lock:
            return db.write(self.main, lambda: self.main.execute(
                "INSERT INTO results (player, score) VALUES (?, ?)", (body["player"], body["score"])), mark=key)

    def rows(self):
        return self.main.execute("SELECT player, score FROM results ORDER BY id").fetchall()

    def test_what_it_holds_survives_a_restart_in_its_owners_file(self):
        # SPOOL-01
        spool = sp.Spool(self.path)
        for score in (100, 200, 300):
            spool.put("result", {"player": 1, "score": score})
        spool.close()
        if os.name != "nt":
            self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)
            self.assertEqual(os.stat(os.path.dirname(self.path)).st_mode & 0o777, 0o700)
        again = sp.Spool(self.path)
        self.assertEqual([e["body"]["score"] for e in again.waiting()], [100, 200, 300])
        self.assertEqual(again.counts(), {"waiting": 3, "refused": 0})
        self.assertEqual(again.replay(self.write), {"done": 3, "refused": 0, "left": 0})
        self.assertEqual(self.rows(), [(1, 100), (1, 200), (1, 300)])
        again.close()

    def test_it_holds_a_bounded_number(self):
        # SPOOL-02
        spool = sp.Spool(self.path, most=2)
        full = sp.FULL.value()
        spool.put("result", {"player": 1, "score": 1})
        spool.put("result", {"player": 1, "score": 2})
        with self.assertRaises(sp.Full):
            spool.put("result", {"player": 1, "score": 3})
        self.assertEqual(sp.FULL.value(), full + 1)
        with self.assertRaises(ValueError):
            spool.put("result", {"player": 1, "words": "x" * sp.BODY_BYTES})
        spool.replay(self.write)
        # Room again once replayed.
        spool.put("result", {"player": 1, "score": 3})
        spool.close()

    def test_a_crash_after_the_commit_writes_the_result_once(self):
        # SPOOL-03
        spool = sp.Spool(self.path)
        spool.put("result", {"player": 7, "score": 900})

        def committed_then_lost(kind, body, key, at):
            # The result's commit made, then the answer lost on its way back (a crash before the entry goes).
            self.write(kind, body, key, at)
            raise errors.Gone("the connection was lost")
        self.assertEqual(spool.replay(committed_then_lost), {"done": 0, "refused": 0, "left": 1})
        self.assertEqual(spool.waiting()[0]["tries"], 1)
        # The next replay's try finds the mark: nothing written twice, the entry goes.
        self.assertEqual(spool.replay(self.write), {"done": 1, "refused": 0, "left": 0})
        self.assertEqual(self.rows(), [(7, 900)])
        spool.close()

    def test_a_replay_stops_where_the_database_is_away_and_keeps_the_order(self):
        # SPOOL-04
        spool = sp.Spool(self.path)
        for score in (1, 2, 3):
            spool.put("result", {"player": 1, "score": score})
        tries = []

        def away_at_two(kind, body, key, at):
            tries.append(body["score"])
            if body["score"] == 2:
                raise sqlite3.OperationalError("database is locked")
            return self.write(kind, body, key, at)
        self.assertEqual(spool.replay(away_at_two), {"done": 1, "refused": 0, "left": 2})
        # The third never tried before the second.
        self.assertEqual(tries, [1, 2])
        self.assertEqual(spool.replay(self.write), {"done": 2, "refused": 0, "left": 0})
        self.assertEqual([r[1] for r in self.rows()], [1, 2, 3])
        spool.close()

    def test_a_result_the_checks_refuse_is_kept_aside_and_never_tried_again(self):
        # SPOOL-05
        spool = sp.Spool(self.path)
        for score in (1, -5, 3):
            spool.put("result", {"player": 1, "score": score})

        def checked(kind, body, key, at):
            if body["score"] < 0:
                raise ValueError("a score is never below 0")
            return self.write(kind, body, key, at)
        self.assertEqual(spool.replay(checked), {"done": 2, "refused": 1, "left": 0})
        refused = spool.refused()
        self.assertEqual([(e["body"]["score"], e["why"]) for e in refused], [(-5, "ValueError: a score is never below 0")])
        self.assertEqual(spool.replay(checked), {"done": 0, "refused": 0, "left": 0})
        self.assertEqual(spool.counts(), {"waiting": 0, "refused": 1})
        spool.close()

    def test_results_put_while_a_replay_runs_are_each_written_once(self):
        # SPOOL-06
        spool = sp.Spool(self.path)
        for score in range(50):
            spool.put("result", {"player": 0, "score": score})
        stop = threading.Event()

        def replaying():
            while not stop.is_set():
                spool.replay(self.write)

        def putting(player):
            for score in range(100):
                spool.put("result", {"player": player, "score": score})
        replayer = threading.Thread(target=replaying)
        replayer.start()
        putters = [threading.Thread(target=putting, args=(p,)) for p in (1, 2, 3, 4)]
        for t in putters:
            t.start()
        for t in putters:
            t.join()
        stop.set()
        replayer.join()
        spool.replay(self.write)
        rows = self.rows()
        self.assertEqual(len(rows), 450)
        self.assertEqual(len(set(rows)), 450)
        # Each player's results in the order they were put.
        for player in (1, 2, 3, 4):
            self.assertEqual([s for p, s in rows if p == player], list(range(100)))
        spool.close()

    def test_a_file_of_another_format_is_refused(self):
        os.makedirs(os.path.dirname(self.path))
        other = sqlite3.connect(self.path)
        other.execute("PRAGMA user_version=9")
        other.close()
        with self.assertRaises(sp.SpoolError):
            sp.Spool(self.path)

    def test_a_mark_on_an_sqlite_file_without_the_table_is_no_guard(self):
        # The layer's mark on SQLite rests on the table: a file before the step that brings it takes none (a commit's
        # answer is never lost there; only the spool's replay needs one).
        bare = sqlite3.connect(os.path.join(self.data, "bare.sqlite"), isolation_level=None)
        bare.execute("CREATE TABLE t (n INTEGER)")
        for _ in range(2):
            db.write(bare, lambda: bare.execute("INSERT INTO t VALUES (1)"), mark="same-key")
        self.assertEqual(bare.execute("SELECT COUNT(*) FROM t").fetchone()[0], 2)
        bare.close()


class GameServerSpoolTest(unittest.TestCase):
    """The game server's results through the spool (server.keep_results): the database held past SPOOL_PATIENCE (here
    by another connection on the same file, as another program would), the results kept in the spool and the next ones
    after them, never before; once the database takes writes again, each written once by the replay, through the same
    checks, at the moment the cabinet sent it; a second replay finds nothing to do."""

    def test_results_wait_in_the_spool_and_are_written_once_in_order_at_their_time(self):
        # SPOOL-07
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data)
        path = os.path.join(data, "openDMT3.sqlite")
        # A short wait for another connection's write lock (the layer's BUSY_SECONDS), so the test does not wait.
        with mock.patch.object(db, "BUSY_SECONDS", 0.05):
            shared, holder = db.connect(path), db.connect(path)
        self.addCleanup(holder.close)
        self.addCleanup(shared.close)
        accounts = acc.Accounts(shared)
        accounts.create("NOVA", "pass1234", "NOVA")
        spool = sp.Spool(sp.path_for(data))
        self.addCleanup(spool.close)
        game = srv.GameServer(accounts=accounts, records=rec.Records(shared), activity=act.Activity(shared),
                              spool=spool)

        def stage(song, score):
            return results.stage(0, song, 1, score, (1, 2, 3, 4, 5), 6)
        holder.execute("BEGIN IMMEDIATE")
        with mock.patch.object(srv, "SPOOL_PATIENCE", 0.3):
            first = game.keep_results("NOVA", "198.51.100.7", None, 0, [stage(56, 1000)], 0)
        sent = int(time.time())
        holder.execute("ROLLBACK")
        # The database takes writes again, but a result waits: the next goes after it, never before.
        second = game.keep_results("NOVA", "198.51.100.7", None, 0, [stage(57, 2000)], 1)
        self.assertEqual((first, second), ((srv.SPOOLED, None), (srv.SPOOLED, None)))
        self.assertEqual(shared.execute("SELECT COUNT(*) FROM plays").fetchone()[0], 0)
        self.assertEqual(spool.counts()["waiting"], 2)
        later = sent + 30
        with mock.patch("time.time", return_value=later):
            done = spool.replay(game._replay_one)
        self.assertEqual(done, {"done": 2, "refused": 0, "left": 0})
        plays = [tuple(r) for r in shared.execute("SELECT song, score, record FROM plays ORDER BY id")]
        self.assertEqual([p[:2] for p in plays], [(56, 1000), (57, 2000)])
        # The stage's bytes as the cabinet sent them, and each play at the moment it was sent, not the replay's.
        self.assertEqual(plays[0][2], stage(56, 1000)["raw"])
        self.assertTrue(all(sent - 2 <= at <= sent + 1 for (at,) in shared.execute("SELECT played_at FROM plays")))
        self.assertEqual(spool.replay(game._replay_one), {"done": 0, "refused": 0, "left": 0})

    def test_the_old_marks_wait_for_the_spool_on_the_databases_thread(self):
        # SPOOL-09: a replay holds the spool for as long as it writes; the game answers its cabinets meanwhile.
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data)
        spool = sp.Spool(sp.path_for(data))
        self.addCleanup(spool.close)

        async def run():
            game = srv.GameServer("127.0.0.1", 0, spool=spool)
            await game.start()
            try:
                spool.lock.acquire()
                looked = asyncio.ensure_future(game._forget_marks())
                try:
                    # (Asked on the loop, the spool's lock would never come free here: let go of after a while.)
                    freed = threading.Timer(5, spool.lock.release)
                    freed.start()
                    started = time.monotonic()
                    await asyncio.sleep(0.05)
                    waited = time.monotonic() - started
                    self.assertFalse(looked.done())
                finally:
                    freed.cancel()
                    if spool.lock.locked():
                        spool.lock.release()
                await looked
                return waited
            finally:
                await game.close()
        self.assertLess(asyncio.run(run()), 3)

    def test_crew_points_the_server_counts_are_of_the_moment_of_the_play(self):
        # SPOOL-10: sent on a Sunday night, written on the Monday after: the week before's.
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data)
        shared = db.connect(os.path.join(data, "openDMT3.sqlite"))
        self.addCleanup(shared.close)
        nova = acc.Accounts(shared).create("NOVA", "pass1234", "NOVA")
        crews.Crews(shared).make(nova["id"], "ONE", "NOVA")
        spool = sp.Spool(sp.path_for(data))
        self.addCleanup(spool.close)
        game = srv.GameServer(accounts=acc.Accounts(shared), records=rec.Records(shared), spool=spool)
        monday = act.week_start(time.time())
        stage = results.stage(0, 56, 1, 1000, (1, 2, 3, 4, 5), 6)
        with mock.patch.object(game, "tables", return_value={"crew_points": [[12]]}):
            with mock.patch("time.time", return_value=monday - 60), mock.patch.object(
                    spool, "counts", return_value={"waiting": 1, "refused": 0}):
                game.keep_results("NOVA", "198.51.100.7", None, 0, [stage], 0, count_crew=True)
            with mock.patch("time.time", return_value=monday + 60):
                self.assertEqual(spool.replay(game._replay_one)["done"], 1)
        self.assertEqual([tuple(r) for r in shared.execute("SELECT points, source, at FROM crew_points")],
                         [(12, "server", monday - 60)])

    def test_the_points_a_session_earned_wait_with_its_results(self):
        # A session's MAX points and crew points come just before its results: none is lost while the database is held.
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data)
        path = os.path.join(data, "openDMT3.sqlite")
        with mock.patch.object(db, "BUSY_SECONDS", 0.05):
            shared, holder = db.connect(path), db.connect(path)
        self.addCleanup(holder.close)
        self.addCleanup(shared.close)
        nova = acc.Accounts(shared).create("NOVA", "pass1234", "NOVA")
        crew = crews.Crews(shared).make(nova["id"], "FIRST", "NOVA")
        spool = sp.Spool(sp.path_for(data))
        self.addCleanup(spool.close)
        game = srv.GameServer(accounts=acc.Accounts(shared), records=rec.Records(shared),
                              activity=act.Activity(shared), spool=spool)
        holder.execute("BEGIN IMMEDIATE")
        with mock.patch.object(srv, "SPOOL_PATIENCE", 0.3):
            self.assertEqual(game.keep_points("NOVA", nova["id"], 120, 0), (srv.SPOOLED, None))
        holder.execute("ROLLBACK")
        self.assertEqual(game.keep_crew_points("NOVA", nova["id"], 15, 30, (0, 0), None), (srv.SPOOLED, None))
        # Another player's number is refused at the replay as it would have been at once.
        self.assertEqual(game.keep_points("NOVA", nova["id"] + 1, 500, 120), (srv.SPOOLED, None))
        sent = int(time.time())
        with mock.patch("time.time", return_value=sent + 30):
            self.assertEqual(spool.replay(game._replay_one), {"done": 3, "refused": 0, "left": 0})
        self.assertEqual(shared.execute("SELECT max_points FROM accounts").fetchone()[0], 120)
        kept = [tuple(r) for r in shared.execute("SELECT crew_id, points, max_points, source, at FROM crew_points")]
        self.assertEqual([r[:4] for r in kept], [(crew, 15, 30, "game")])
        self.assertTrue(sent - 2 <= kept[0][4] <= sent + 1)

    def test_points_that_waited_have_the_bonus_of_their_own_week(self):
        # CREWMODE-30: sent on a Sunday night with the week's crew missions cleared, written on the Monday after.
        from opendmt3.server import crew_messages as cm
        from opendmt3.server.services import activity, catalog, missions, players
        from tests.server import test_crew_modes as made
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data)
        made.write_songs(data)
        shared = db.connect(os.path.join(data, "openDMT3.sqlite"))
        self.addCleanup(shared.close)
        nova, rio = (acc.Accounts(shared).create(login, "pass1234", login) for login in ("NOVA", "RIO"))
        crew = crews.Crews(shared).make(nova["id"], "ONE", "NOVA")
        shared.execute("INSERT INTO crew_members (crew_id, account_id, role, joined_at) VALUES (?, ?, 'member', 0)",
                       (crew, rio["id"]))
        spool = sp.Spool(sp.path_for(data))
        self.addCleanup(spool.close)
        game = srv.GameServer(accounts=acc.Accounts(shared), records=rec.Records(shared), spool=spool, data=data)
        monday = activity.week_start(time.time(), -1)
        store, songs = missions.Missions(shared), catalog.load(data)
        side = next(s for s in store.sets(songs, monday - 600) if s["kind"] == cm.CREW_MISSION)["missions"][0]
        self.assertEqual(side["people"], 2)
        for row in (nova, rio):
            store.keep(row["id"], None, cm.mission_result(made.cleared(row["id"], side["number"], cm.CREW_MISSION)),
                       side["title"], monday - 600)
        with mock.patch("time.time", return_value=monday - 60), mock.patch.object(
                spool, "counts", return_value={"waiting": 1, "refused": 0}):
            self.assertEqual(game.keep_points("NOVA", nova["id"], 700, 0), (srv.SPOOLED, None))
        with mock.patch("time.time", return_value=monday + 60):
            self.assertEqual(spool.replay(game._replay_one)["done"], 1)
            # The new week's own have no bonus yet.
            game.keep_points("RIO", rio["id"], 700, 0)
        of = acc.Accounts(shared)
        self.assertEqual([players.points_shown(of.by_login(login)) for login in ("NOVA", "RIO")], [770, 700])

    def test_a_races_result_waits_in_the_spool_with_its_experience(self):
        # CREWMODE-20
        from opendmt3.server.services import races
        from tests.server import test_crew_modes as made
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data)
        path = os.path.join(data, "openDMT3.sqlite")
        with mock.patch.object(db, "BUSY_SECONDS", 0.05):
            shared, holder = db.connect(path), db.connect(path)
        self.addCleanup(holder.close)
        self.addCleanup(shared.close)
        nova = acc.Accounts(shared).create("NOVA", "pass1234", "NOVA")
        crew = crews.Crews(shared).make(nova["id"], "ONE", "NOVA")
        spool = sp.Spool(sp.path_for(data))
        self.addCleanup(spool.close)
        game = srv.GameServer(accounts=acc.Accounts(shared), records=rec.Records(shared), spool=spool)
        holder.execute("BEGIN IMMEDIATE")
        with mock.patch.object(srv, "SPOOL_PATIENCE", 0.3):
            self.assertEqual(game.crew_modes.keep_experience("NOVA", nova["id"], 28, 0, None), (srv.SPOOLED, None))
        holder.execute("ROLLBACK")
        self.assertEqual(game.crew_modes.keep_result("NOVA", None, made.race(nova["id"], 230), "OTHER"), (srv.SPOOLED, None))
        sent = int(time.time())
        with mock.patch("time.time", return_value=sent + 30):
            self.assertEqual(spool.replay(game._replay_one), {"done": 2, "refused": 0, "left": 0})
        self.assertEqual(shared.execute("SELECT crew_exp FROM accounts").fetchone()[0], 28)
        kept = races.Races(shared).recent(crew_id=crew)[0]
        self.assertEqual((kept["opponent_name"], kept["won"]), ("OTHER", 1))
        self.assertTrue(sent - 2 <= kept["at"] <= sent + 1)


if __name__ == "__main__":
    unittest.main()
