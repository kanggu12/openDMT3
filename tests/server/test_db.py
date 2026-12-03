"""SERVER-06: a database from an older openDMT3 is brought up to this version on open, with a copy of it kept first
and every account and play still there; a database from a newer openDMT3 is refused, untouched."""

import os
import random
import shutil
import sqlite3
import tempfile
import unittest
from unittest import mock

from opendmt3.server import db, messages
from tests.e2e.web import results


def older(path, version):
    """A database as openDMT3 left it at `version` (its first steps only), with one account and one play."""
    connection = sqlite3.connect(path, isolation_level=None)
    for number in range(version):
        # SQLite's statements of each step (a step after SERVER_FIRST names every backend's: db.statements).
        for statement in db.statements(db.STEPS[number], "sqlite"):
            connection.execute(statement)
    connection.execute("PRAGMA user_version=%d" % version)
    if version >= 14:
        # From step 14 the program writes each name's key beside it (accounts.fold), as it left such a file.
        connection.execute("INSERT INTO accounts (login_id, login_key, password, dj_name, dj_key, card, created_at)"
                           " VALUES ('NOVA', 'nova', 'x', 'DJ NOVA', 'dj nova', '12345678901234567890', 1)")
    else:
        connection.execute("INSERT INTO accounts (login_id, password, dj_name, card, created_at)"
                           " VALUES ('NOVA', 'x', 'DJ NOVA', '12345678901234567890', 1)")
    if version >= 2:
        connection.execute("INSERT INTO plays (account_id, cabinet, mode, song, pattern, score, counts, record,"
                           " played_at) VALUES (1, '198.51.100.7:5000', 0, 56, 1, 4530, '0,0,0,0,0,0,0', x'00', 2)")
    connection.close()


def sessions_before_courses(execute, first, second):
    """Sessions as openDMT3 up to 0.7.1 kept them, of two players: the first's third is their best of three cleared POP
    stages (their fourth ties it, the others are of two stages, of four or of STAR); the second's have none."""
    for number, (player, mode, scores) in enumerate((
            (first, 1, (200000, 200000, 200000)), (first, 1, (290000, 290000)), (first, 1, (250000, 240000, 260000)),
            (first, 1, (250000, 250000, 250000)), (first, 0, (299000, 299000, 299000)),
            (first, 1, (200000, 200000, 200000, 200000)), (second, 1, (299000,)), (second, 0, (1, 2, 3))), 1):
        execute("INSERT INTO sessions (account_id, cabinet, started_at) VALUES (?, 'x', 5)", (player,))
        for song, score in enumerate(scores, 1):
            execute("INSERT INTO plays (account_id, cabinet, mode, song, pattern, score, counts, record, played_at, session_id)"
                    " VALUES (?, 'x', ?, ?, 1, ?, '0,1,2,3,4,290,0', ?, 9, ?)",
                    (player, mode, song, score, results.stage(mode, song, 1, score, (1, 2, 3, 4, 290), 60)["raw"], number))


def plays_before_results(rng, count=400):
    """Plays as openDMT3 up to 0.7.1 kept them (version 17: the score without its bonuses, nothing of the rest but the
    bytes), each with what this version reads from those bytes: [((mode, song, pattern, score, counts, record),
    (score, combo, trophy, grade))]. With them the odd ones: a play without a whole record, one whose score is not its
    record's (changed by hand), and bytes the game does not write."""
    out = []
    for n in range(count):
        mode = n % 2
        counts = tuple(rng.randint(0, most) for most in ((0, 0, 30, 60, 900) if n % 3 else (40, 40, 60, 90, 700)))
        points = rng.randint(150000, 300000) if n % 7 else rng.choice((0, 219999, 220000, 259999, 295000))
        if n % 50 == 0:
            # A perfect play.
            counts = (0, 0, 0, 0, 800)
        stage = results.stage(mode, rng.randint(1, 180), rng.randint(1, 4), points, counts, rng.randint(0, 1500),
                              rng.randint(0, 3000), rng.randint(0, 9000))
        if n % 40 == 5:
            raw = bytearray(stage["raw"])
            raw[5] = 200
            stage = messages.stage_record(mode, bytes(raw))
        out.append(((mode, stage["song"], stage["pattern"], points, ",".join(map(str, stage["counts"])), stage["raw"]),
                    (stage["score"], stage["combo"], stage["trophy"], stage["grade"])))
    stage = results.stage(0, 9, 1, 200000, (0, 0, 0, 0, 300), 300, 100, 200)
    for score, record in ((4530, b"\x00"), (777, stage["raw"]), (5, bytes(47))):
        out.append(((0, 9, 1, score, "0,0,0,0,0,0,0", record), (score, 0, 0, None)))
    # Bytes no game sends, which were kept as they came: every one of its numbers at its end.
    most = messages.NUMBER_MOST
    stage = results.stage(1, 9, 1, most, (0, 0, 0, 0, 300), most, most, most)
    out.append(((1, 9, 1, most, ",".join(map(str, stage["counts"])), stage["raw"]), (3 * most, most, 5, 0)))
    return out


class MigrationTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.path = os.path.join(self.tmp, "openDMT3.sqlite")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_many_connections_opening_an_older_database_at_once_bring_it_up_once(self):
        # The site opens a connection for each request on several threads: right after an older backup is put back,
        # many may find the older version at once. Each step runs once, under the write lock, and every one opens.
        import threading
        older(self.path, db.VERSION - 1)
        failures, barrier = [], threading.Barrier(8)

        def open_it():
            barrier.wait()
            try:
                db.connect(self.path).close()
            except Exception as e:  # noqa: BLE001  (any failure is the test's answer)
                failures.append(repr(e))
        copies_made = []
        real_connect = sqlite3.connect

        def counted(path, *args, **kwargs):
            # Every copy made before an upgrade (a connection to a .bak file).
            if str(path).endswith(".bak"):
                copies_made.append(path)
            return real_connect(path, *args, **kwargs)
        threads = [threading.Thread(target=open_it) for _ in range(8)]
        with mock.patch.object(sqlite3, "connect", counted):
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(failures, [])
        # Copied once, by the connection that upgraded: the others found it done (each copied all of it before).
        self.assertEqual(len(copies_made), 1)
        connection = sqlite3.connect(self.path)
        try:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], db.VERSION)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM plays").fetchone()[0], 1)
        finally:
            connection.close()
        # One copy made before the upgrade, by the one that upgraded, whole and of the older version.
        copies = [n for n in os.listdir(self.tmp) if n.endswith(".bak")]
        self.assertEqual(len(copies), 1)
        copy = sqlite3.connect(os.path.join(self.tmp, copies[0]))
        try:
            self.assertEqual(copy.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(copy.execute("PRAGMA user_version").fetchone()[0], db.VERSION - 1)
        finally:
            copy.close()

    def test_every_older_version_comes_up_with_a_copy_kept_first(self):
        for version in range(1, db.VERSION):
            with self.subTest(version=version):
                for name in os.listdir(self.tmp):
                    os.remove(os.path.join(self.tmp, name))
                older(self.path, version)
                connection = db.connect(self.path)
                try:
                    self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], db.VERSION)
                    self.assertEqual(connection.execute("SELECT dj_name FROM accounts").fetchone()[0], "DJ NOVA")
                    plays = connection.execute("SELECT score, session_id FROM plays").fetchall()
                    self.assertEqual([tuple(p) for p in plays], [(4530, None)] if version >= 2 else [])
                    # The later steps' tables are there, and the account has the DJ card a new one starts with.
                    connection.execute("SELECT COUNT(*) FROM sessions").fetchone()
                    card = connection.execute("SELECT icon, plate, pattern, comment FROM accounts").fetchone()
                    self.assertEqual(tuple(card), (1, 32769, 0, ""))
                    # Step 6: the API's tokens ended before their time, none yet, kept by id until they expire,
                    # and the account's go with it.
                    self.assertEqual(connection.execute("SELECT COUNT(*) FROM revoked_tokens").fetchone()[0], 0)
                    connection.execute("INSERT INTO revoked_tokens (id, account_id, expires) VALUES ('t', 1, 2)")
                    # Step 7: the API's named tokens, none yet, kept by a hash, and the account's go with it.
                    self.assertEqual(connection.execute("SELECT COUNT(*) FROM api_tokens").fetchone()[0], 0)
                    connection.execute("INSERT INTO api_tokens (id, account_id, name, scope, hash, created_at)"
                                       " VALUES ('0123456789ab', 1, 'bot', 'read', 'h', 1)")
                    # Step 12: the account's card dates from when it was made (none said), no retired card yet, and
                    # the account's retired cards go with it.
                    self.assertIsNone(connection.execute("SELECT card_since FROM accounts").fetchone()[0])
                    self.assertEqual(connection.execute("SELECT COUNT(*) FROM cards_retired").fetchone()[0], 0)
                    # Each retired card a number of its own, in the order retired; one row a card's hash.
                    connection.execute("INSERT INTO cards_retired (hash, account_id, card_end, retired_at, why, who)"
                                       " VALUES ('g', 1, '0416', 1, 'moved', 'NOVA')")
                    self.assertEqual(connection.execute("SELECT id FROM cards_retired").fetchone()[0], 1)
                    with self.assertRaises(sqlite3.IntegrityError):
                        connection.execute("INSERT INTO cards_retired (hash, account_id, card_end, retired_at, why,"
                                           " who) VALUES ('g', 1, '0416', 2, 'moved', 'NOVA')")
                    connection.execute("INSERT INTO cards_retired (hash, account_id, card_end, retired_at, why, who)"
                                       " VALUES ('h', 1, '0417', 2, 'moved', 'NOVA')")
                    # Step 13: no crew yet; the account's membership and invites go with it, a crew's with the crew,
                    # its points stay with the crew (no longer naming the player), and one leader a crew.
                    self.assertEqual(connection.execute("SELECT COUNT(*) FROM crews").fetchone()[0], 0)
                    # Step 14: the names' keys folded from the names the file had (ASCII letters lowered), one login
                    # key an account in any letter case, and the server's rows of state, none yet.
                    self.assertEqual(tuple(connection.execute("SELECT login_key, dj_key FROM accounts").fetchone()),
                                     ("nova", "dj nova"))
                    with self.assertRaises(sqlite3.IntegrityError):
                        connection.execute("INSERT INTO accounts (login_id, login_key, password, dj_name, card,"
                                           " created_at) VALUES ('Nova2', 'nova', 'x', 'X', '32345678901234567890', 1)")
                    self.assertEqual(connection.execute("SELECT COUNT(*) FROM server_state").fetchone()[0], 0)
                    # The layer's marks, none yet: one a mark.
                    connection.execute("INSERT INTO opendmt3_marks (mark, at) VALUES ('m', 3)")
                    with self.assertRaises(sqlite3.IntegrityError):
                        connection.execute("INSERT INTO opendmt3_marks (mark, at) VALUES ('m', 4)")
                    connection.execute("INSERT INTO server_state (name, value, at, who) VALUES ('changes', 1, 3, 'x')")
                    connection.execute("INSERT INTO accounts (login_id, login_key, password, dj_name, dj_key, card,"
                                       " created_at) VALUES ('RIO', 'rio', 'x', 'RIO', 'rio', '22345678901234567890', 1)")
                    connection.execute("INSERT INTO crews (id, name, name_key, created_at)"
                                       " VALUES (1, 'MADE UP', 'made up', 3)")
                    connection.execute("INSERT INTO crews (id, name, name_key, created_at)"
                                       " VALUES (2, 'OTHER', 'other', 3)")
                    connection.execute("INSERT INTO crew_members (account_id, crew_id, role, joined_at)"
                                       " VALUES (1, 1, 'leader', 3)")
                    with self.assertRaises(sqlite3.IntegrityError):
                        connection.execute("INSERT INTO crew_members (account_id, crew_id, role, joined_at)"
                                           " VALUES (2, 1, 'leader', 3)")
                    # One name a crew in any letter case, by its key (the program writes it); none without one.
                    with self.assertRaises(sqlite3.IntegrityError):
                        connection.execute("INSERT INTO crews (name, name_key, created_at)"
                                           " VALUES ('Made Up', 'made up', 3)")
                    with self.assertRaises(sqlite3.IntegrityError):
                        connection.execute("INSERT INTO crews (name, created_at) VALUES ('THIRD', 3)")
                    connection.execute("INSERT INTO crew_invites (crew_id, account_id, invited_by, at)"
                                       " VALUES (2, 1, 2, 3)")
                    connection.execute("INSERT INTO crew_points (crew_id, account_id, points, source, at)"
                                       " VALUES (1, 1, 7, 'server', 3)")
                    connection.execute("INSERT INTO changes (at, who, what, crew_id) VALUES (3, 'NOVA', 'x', 1)")
                    connection.execute("DELETE FROM accounts WHERE login_id = 'NOVA'")
                    self.assertEqual(connection.execute("SELECT COUNT(*) FROM revoked_tokens").fetchone()[0], 0)
                    self.assertEqual(connection.execute("SELECT COUNT(*) FROM api_tokens").fetchone()[0], 0)
                    self.assertEqual(connection.execute("SELECT COUNT(*) FROM cards_retired").fetchone()[0], 0)
                    self.assertEqual(connection.execute("SELECT COUNT(*) FROM crew_members").fetchone()[0], 0)
                    self.assertEqual(connection.execute("SELECT COUNT(*) FROM crew_invites").fetchone()[0], 0)
                    self.assertEqual([tuple(r) for r in connection.execute(
                        "SELECT crew_id, account_id, points FROM crew_points")], [(1, None, 7)])
                    connection.execute("DELETE FROM crews WHERE id = 1")
                    self.assertEqual(connection.execute("SELECT COUNT(*) FROM crew_points").fetchone()[0], 0)
                    line = connection.execute("SELECT crew_id FROM changes WHERE what = 'x'").fetchone()
                    self.assertEqual(line[0], 1)
                finally:
                    connection.close()
                kept = [n for n in os.listdir(self.tmp) if n.startswith("openDMT3.sqlite.v%d-" % version)]
                self.assertEqual(len(kept), 1, os.listdir(self.tmp))
                # The copy is the old database as it was.
                copy = sqlite3.connect(os.path.join(self.tmp, kept[0]))
                try:
                    self.assertEqual(copy.execute("PRAGMA user_version").fetchone()[0], version)
                finally:
                    copy.close()

    @unittest.skipIf(os.name == "nt", "file modes are Linux's and macOS's")
    def test_the_copy_kept_before_an_upgrade_is_its_owners_only(self):
        # A umask that would let everyone read new files: the copy holds the card numbers, so it is made 0600.
        saved = os.umask(0o022)
        try:
            older(self.path, db.VERSION - 1)
            db.connect(self.path).close()
        finally:
            os.umask(saved)
        kept = [n for n in os.listdir(self.tmp) if n.endswith(".bak")]
        self.assertEqual(len(kept), 1, os.listdir(self.tmp))
        self.assertEqual(os.stat(os.path.join(self.tmp, kept[0])).st_mode & 0o777, 0o600)

    def test_every_account_starts_in_round_zero_of_its_sign_ins(self):
        # Cookies made before the step carry no round: they count as round 0 and stay signed in. The database is the
        # one from right before step 5, which adds the round.
        older(self.path, 4)
        connection = db.connect(self.path)
        try:
            self.assertEqual(connection.execute("SELECT session_generation FROM accounts").fetchone()[0], 0)
        finally:
            connection.close()

    def test_older_plays_come_up_with_the_whole_result_their_bytes_have(self):
        # RESULT-05: the score the screen showed, the max combo, the trophy and the rank, as this version reads a new one.
        older(self.path, 17)
        known = plays_before_results(random.Random(18))
        connection = sqlite3.connect(self.path)
        connection.executemany("INSERT INTO plays (account_id, cabinet, mode, song, pattern, score, counts, record,"
                               " played_at) VALUES (1, 'x', ?, ?, ?, ?, ?, ?, 9)", [play for play, _ in known])
        connection.commit()
        connection.close()
        connection = db.connect(self.path)
        try:
            found = [tuple(r) for r in connection.execute(
                "SELECT score, combo, trophy, grade FROM plays WHERE played_at = 9 ORDER BY id")]
        finally:
            connection.close()
        self.assertEqual(found, [result for _, result in known])
        # Every rank and trophy there is was among them.
        self.assertEqual({r[3] for r in found}, {0, 1, 2, 3, 4, 5, 6, 7, None})
        self.assertEqual({r[2] for r in found}, {0, 1, 2, 3, 4, 5})

    def test_older_pop_sessions_come_up_as_the_courses_others_race(self):
        # CREWMODE-24
        older(self.path, 17)
        connection = sqlite3.connect(self.path)
        connection.execute("INSERT INTO accounts (login_id, login_key, password, dj_name, dj_key, card, created_at)"
                           " VALUES ('RIO', 'rio', 'x', 'RIO', 'rio', '12345678901234567891', 1)")
        sessions_before_courses(connection.execute, 1, 2)
        connection.commit()
        connection.close()
        connection = db.connect(self.path)
        try:
            self.assertEqual([tuple(r) for r in connection.execute(
                "SELECT account_id, session_id, score FROM race_courses ORDER BY account_id")], [(1, 3, 750000)])
        finally:
            connection.close()

    def test_a_newer_database_is_refused_and_left_alone(self):
        older(self.path, 1)
        connection = sqlite3.connect(self.path)
        connection.execute("PRAGMA user_version=%d" % (db.VERSION + 1))
        connection.close()
        with open(self.path, "rb") as f:
            before = f.read()
        with self.assertRaises(db.DatabaseError):
            db.connect(self.path)
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), before)


class KeptThenTest(unittest.TestCase):

    def test_a_change_is_counted_once_it_is_kept(self):
        # DB-28: the count the site's lists are kept by moves once the change's transaction is kept, whoever called it
        # and however deep (an account made inside a sign-in's own transaction), and never for one undone. Before, it
        # moved as it was called: a list made by another thread before the change was kept held the old rows under the
        # new count, until the next change.
        from opendmt3.server.services import records
        path = os.path.join(tempfile.mkdtemp(), "openDMT3.sqlite")
        self.addCleanup(shutil.rmtree, os.path.dirname(path))
        connection = db.connect(path)
        self.addCleanup(connection.close)
        before, seen = records.changes(), []
        with db.immediate(connection):
            with db.immediate(connection):
                records.changed(connection)
                seen.append(records.changes())
            seen.append(records.changes())
        self.assertEqual((seen, records.changes()), ([before] * 2, before + 1))
        with self.assertRaises(ValueError), db.immediate(connection):
            records.changed(connection)
            raise ValueError("undone")
        self.assertEqual(records.changes(), before + 1)
        # Outside a transaction, and with no connection named: at once.
        records.changed(connection)
        records.changed()
        self.assertEqual((records.changes(), db._then), (before + 3, {}))


class FullDiskTest(unittest.TestCase):
    """A write that finds the disk full fails with SQLite's own error ("database or disk is full"), which the log and
    the caller then name: SQLite has already rolled the transaction back by then, so a ROLLBACK of its own raised
    "cannot rollback - no transaction is active" in its place (a server on a full disk logged that, measured with a
    data folder on a full tmpfs)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.path = os.path.join(self.tmp, "openDMT3.sqlite")
        self.connection = db.connect(self.path)
        # A table to fill, then a database held to a few pages more than it has: SQLite's own way to be full.
        self.connection.execute("CREATE TABLE filler (x BLOB)")
        pages = self.connection.execute("PRAGMA page_count").fetchone()[0]
        self.connection.execute("PRAGMA max_page_count = %d" % (pages + 3))

    def tearDown(self):
        self.connection.close()
        shutil.rmtree(self.tmp)

    def fill(self):
        """Rows until the database is full (it raises on the page past max_page_count)."""
        for _ in range(100):
            self.connection.execute("INSERT INTO filler VALUES (?)", (b"x" * 3000,))

    def test_a_write_transaction_fails_with_the_full_disk_and_leaves_the_connection_usable(self):
        with self.assertRaises(sqlite3.OperationalError) as caught:
            with db.immediate(self.connection):
                self.fill()
        self.assertIn("full", str(caught.exception))
        # Nothing of it kept, no transaction left open: the next write (with room again) works.
        self.assertFalse(self.connection.in_transaction)
        self.assertEqual(self.connection.execute("SELECT COUNT(*) FROM filler").fetchone()[0], 0)
        self.connection.execute("PRAGMA max_page_count = 1073741823")
        with db.immediate(self.connection):
            self.connection.execute("INSERT INTO filler VALUES (x'00')")
        self.assertEqual(self.connection.execute("SELECT COUNT(*) FROM filler").fetchone()[0], 1)

    def test_the_game_servers_write_fails_with_the_full_disk(self):
        # The game server's own transaction (server.GameServer.write: a card login's session, a credit's plays), not
        # started: its work runs on this thread.
        from opendmt3.server.server import GameServer
        from opendmt3.server.services import records
        server = GameServer("127.0.0.1", 0, records=records.Records(self.connection))
        with self.assertRaises(sqlite3.OperationalError) as caught:
            server.write(self.fill)
        self.assertIn("full", str(caught.exception))
        self.assertFalse(self.connection.in_transaction)


if __name__ == "__main__":
    unittest.main()
