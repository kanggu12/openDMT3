"""TS-DB: the server backends themselves, PostgreSQL, MySQL and MariaDB: a database made with SQLite's tables, opened
by many at once, a newer one or one with tables of its own refused, later steps run in each server's words (and a MySQL
upgrade cut short going on), values and literals as written, answers as SQLite's, one writer at a time, a held lock,
a deadlock and a lost connection each told as its kind and tried again, a write never done twice, the session's
rules, TLS as the settings say, the pool's bound.

Each test class runs on every server named in the environment: OPENDMT3_TEST_POSTGRESQL, OPENDMT3_TEST_MYSQL,
OPENDMT3_TEST_MARIADB, each an address whose user may make and drop databases (tests/e2e/db/run.sh starts the three
in containers and gives them). A server not named is skipped, with why: each test of its class (on_server).
"""

import os
import random
import shutil
import tempfile
import threading
import time
import unittest
import uuid
from unittest import mock

from opendmt3.server import db
from opendmt3.server.db import baseline, config, errors, servers, upgrade
from tests.server.test_db import plays_before_results, sessions_before_courses

ENV = {"postgresql": "OPENDMT3_TEST_POSTGRESQL", "mysql": "OPENDMT3_TEST_MYSQL", "mariadb": "OPENDMT3_TEST_MARIADB"}
SQLITE_STEPS = [db.statements(s) for s in db.STEPS]


def descending(connection):
    """Whether the server behind `connection` keeps an index column's DESC (MariaDB before 10.8 makes it ascending:
    baseline.compare then takes that index as the same)."""
    if connection.dialect.name == "postgresql":
        return True
    from opendmt3.server.db import mysql
    flavor, version, _, _ = connection.dialect.server(connection)
    return mysql.keeps_descending(flavor, version)


class Scratch:
    """Databases of their own for one test class, made on the named server and dropped after."""

    def __init__(self, kind):
        self.kind = kind
        self.admin = config.parse(os.environ[ENV[kind]])
        self.made = []

    def _admin(self):
        if self.kind == "postgresql":
            import pg8000.dbapi
            raw = pg8000.dbapi.connect(user=self.admin.user, password=self.admin.password, host=self.admin.host,
                                       port=self.admin.port, database=self.admin.name or "postgres")
            raw.autocommit = True
            return raw
        import pymysql
        return pymysql.connect(host=self.admin.host, port=self.admin.port, user=self.admin.user,
                               password=self.admin.password or "", autocommit=True)

    def new(self, **options):
        """The Config of a new, empty database (options: Config's fields to set)."""
        name = "odt3_t_%s" % uuid.uuid4().hex[:12]
        raw = self._admin()
        try:
            raw.cursor().execute("CREATE DATABASE %s" % name)
        finally:
            raw.close()
        self.made.append(name)
        fields = dict(host=self.admin.host, port=self.admin.port, name=name, user=self.admin.user,
                      password=self.admin.password, tls=self.admin.tls)
        fields.update(options)
        return config.Config(self.kind, **fields)

    def run(self, sql):
        """One statement as the server's admin (a session's end, a lock's setting)."""
        raw = self._admin()
        try:
            cursor = raw.cursor()
            cursor.execute(sql)
            return cursor.fetchall() if cursor.description else None
        finally:
            raw.close()

    def drop_all(self):
        for name in self.made:
            try:
                self.run("DROP DATABASE %s%s" % (name, " WITH (FORCE)" if self.kind == "postgresql" else ""))
            except Exception:  # noqa: BLE001  (a test's database left behind is gone with the container)
                pass


class Cases:
    """Every case, for the class's `kind`."""

    kind = None

    @classmethod
    def setUpClass(cls):
        # Only when the class's server is named: without one the class is skipped by its decorator (on_server), which
        # skips each of its tests in turn, so the runner counts them as found, run and skipped.
        cls.scratch = Scratch(cls.kind)
        cls.config = cls.scratch.new()
        cls.database = db.open_database(cls.config, made_by="test")

    @classmethod
    def tearDownClass(cls):
        cls.database.close()
        cls.scratch.drop_all()

    def setUp(self):
        self.connection = self.database.connect()
        for table in ("plays", "sessions", "api_tokens", "revoked_tokens", "changes", "accounts"):
            self.connection.execute("DELETE FROM %s" % table)

    def tearDown(self):
        self.connection.release()

    def account(self, login, connection=None, admin=0, disabled=0):
        return (connection or self.connection).insert_id(
            "INSERT INTO accounts (login_id, password, dj_name, is_admin, disabled, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)", (login, "x", "DJ " + login, admin, disabled, 1))

    # --------------------------------------------------------------------------------------------- the schema

    def test_a_new_database_is_made_with_sqlites_tables(self):
        # DB-02
        found = baseline.read_server(self.connection, self.kind)
        self.assertEqual(baseline.compare(SQLITE_STEPS, db.VERSION, self.kind, found,
                                          descending=descending(self.connection)), [])
        self.assertEqual(upgrade.version_of(self.connection, self.kind), db.VERSION)
        made_by = self.connection.execute("SELECT text FROM opendmt3_meta WHERE name = 'made_by'").fetchone()[0]
        self.assertEqual(made_by, "test")

    def test_many_opening_one_new_database_at_once_make_it_once(self):
        fresh = self.scratch.new()
        failures, barrier = [], threading.Barrier(5)

        def open_it():
            barrier.wait()
            try:
                db.open_database(fresh, made_by="test").close()
            except Exception as e:  # noqa: BLE001  (any failure is the test's answer)
                failures.append(repr(e))
        threads = [threading.Thread(target=open_it) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(120)
        self.assertEqual(failures, [])
        database = db.open_database(fresh)
        try:
            with database.connect() as connection:
                self.assertEqual(upgrade.version_of(connection, self.kind), db.VERSION)
        finally:
            database.close()

    def test_a_newer_database_is_refused_and_left_alone(self):
        # DB-03
        fresh = self.scratch.new()
        db.open_database(fresh).close()
        database = servers.Database(fresh, db.dialect_for(self.kind))
        with database.connect() as connection:
            connection.execute("UPDATE opendmt3_meta SET value = ? WHERE name = 'version'", (db.VERSION + 1,))
        with self.assertRaises(upgrade.Newer):
            db.open_database(fresh)
        with database.connect() as connection:
            self.assertEqual(upgrade.version_of(connection, self.kind), db.VERSION + 1)
        database.close()

    def test_tables_openDMT3_did_not_record_making_are_refused(self):
        fresh = self.scratch.new()
        database = servers.Database(fresh, db.dialect_for(self.kind))
        with database.connect() as connection:
            connection.execute("CREATE TABLE accounts (x BIGINT)")
        with self.assertRaises(errors.Unsupported) as caught:
            db.open_database(fresh)
        self.assertIn("accounts", str(caught.exception))
        database.close()

    def test_a_later_step_runs_in_each_servers_words(self):
        # DB-04: a step after the server's version, in each one's statements; a backup asked for first.
        fresh = self.scratch.new()
        db.open_database(fresh).close()
        later = {"sqlite": ["ALTER TABLE cabinets ADD COLUMN notes TEXT",
                            "CREATE INDEX cabinets_by_name ON cabinets (name, id)"],
                 "postgresql": ['ALTER TABLE cabinets ADD COLUMN notes TEXT COLLATE "C"',
                                "CREATE INDEX cabinets_by_name ON cabinets (name, id)"],
                 "mysql": ["ALTER TABLE cabinets ADD COLUMN notes TEXT",
                           "CREATE INDEX cabinets_by_name ON cabinets (name(64), id)"]}
        steps = db.STEPS + [later]
        if self.kind != "postgresql":
            baseline.LENGTHS[("cabinets", "name")] = 64
            self.addCleanup(baseline.LENGTHS.pop, ("cabinets", "name"))
        backups = []
        database = servers.Database(fresh, db.dialect_for(self.kind))
        try:
            before = upgrade.prepare(database, steps, db.VERSION + 1, db.statements, "test", backup=backups.append)
            self.assertEqual((before, backups), (db.VERSION, [db.VERSION]))
            with database.connect() as connection:
                found = baseline.read_server(connection, self.kind)
                differences = baseline.compare([db.statements(s) for s in steps], db.VERSION + 1, self.kind, found,
                                               descending=descending(connection))
                if self.kind != "postgresql":
                    # MySQL's index on a prefix of a TEXT column reads back as the column alone.
                    differences = [d for d in differences if "cabinets_by_name" not in d]
                self.assertEqual(differences, [])
                self.assertEqual(upgrade.version_of(connection, self.kind), db.VERSION + 1)
        finally:
            database.close()

    def test_older_plays_come_up_with_the_whole_result_their_bytes_have(self):
        # RESULT-05, in each server's own words (bytes read as numbers, whole division).
        known = plays_before_results(random.Random(18))
        fresh = self.scratch.new()
        database = servers.Database(fresh, db.dialect_for(self.kind))
        try:
            upgrade.prepare(database, db.STEPS[:17], 17, db.statements, "test")
            with database.connect() as connection:
                player = self.account("NOVA", connection)
                for play, _ in known:
                    connection.execute("INSERT INTO plays (account_id, cabinet, mode, song, pattern, score, counts, record,"
                                       " played_at) VALUES (?, 'x', ?, ?, ?, ?, ?, ?, 9)", (player,) + play)
        finally:
            database.close()
        database = db.open_database(fresh, made_by="test")
        try:
            with database.connect() as connection:
                self.assertEqual(upgrade.version_of(connection, self.kind), db.VERSION)
                found = [tuple(r) for r in connection.execute(
                    "SELECT score, combo, trophy, grade FROM plays ORDER BY id")]
        finally:
            database.close()
        self.assertEqual(found, [result for _, result in known])

    def test_older_pop_sessions_come_up_as_the_courses_others_race(self):
        # CREWMODE-24
        fresh = self.scratch.new()
        database = servers.Database(fresh, db.dialect_for(self.kind))
        try:
            upgrade.prepare(database, db.STEPS[:17], 17, db.statements, "test")
            with database.connect() as connection:
                first, second = self.account("NOVA", connection), self.account("RIO", connection)
                sessions_before_courses(connection.execute, first, second)
        finally:
            database.close()
        database = db.open_database(fresh, made_by="test")
        try:
            with database.connect() as connection:
                self.assertEqual([tuple(r) for r in connection.execute(
                    "SELECT account_id, session_id, score FROM race_courses ORDER BY account_id")], [(first, 3, 750000)])
        finally:
            database.close()

    # ------------------------------------------------------------------------------------- values and answers

    def test_values_and_literals_go_through_as_written(self):
        # DB-05
        tricky = "it's 100% ? and \\ too"
        identity = self.connection.insert_id(
            "INSERT INTO accounts (login_id, password, dj_name, created_at) VALUES (?, '?%''x', ?, ?)",
            ("LIT", tricky, 1))
        row = self.connection.execute("SELECT password, dj_name, '?' AS q, '50%' AS p FROM accounts WHERE id = ?",
                                      (identity,)).fetchone()
        self.assertEqual(tuple(row), ("?%'x", tricky, "?", "50%"))
        found = self.connection.execute("SELECT COUNT(*) FROM accounts WHERE dj_name LIKE ? ESCAPE '!'",
                                        ("it's 100!% %",)).fetchone()[0]
        self.assertEqual(found, 1)

    def test_answers_read_as_sqlites(self):
        a, b = self.account("A1"), self.account("A2")
        row = self.connection.execute("SELECT SUM(created_at) AS total, COUNT(*), AVG(created_at + 0.5),"
                                      " MAX(id) = ? AS last FROM accounts", (b,)).fetchone()
        self.assertEqual((row["total"], row[1], row[2], row["LAST"]), (2, 2, 1.5, 1))
        self.assertEqual([type(v) for v in row], [int, int, float, int])
        self.assertLess(a, b)
        self.connection.execute("INSERT INTO plays (account_id, mode, song, pattern, score, counts, record, played_at)"
                                " VALUES (?, 1, 2, 3, 4, '', ?, 5)", (a, bytes(range(47))))
        self.assertEqual(self.connection.execute("SELECT record FROM plays").fetchone()[0], bytes(range(47)))

    def test_rowcount_counts_the_rows_found_as_sqlite(self):
        identity = self.account("RC")
        self.assertEqual(self.connection.execute("UPDATE accounts SET icon = icon WHERE id = ?", (identity,))
                         .rowcount, 1)
        self.assertEqual(self.connection.execute("UPDATE accounts SET icon = 2 WHERE id = ?", (-1,)).rowcount, 0)

    def test_a_unique_value_twice_is_a_duplicate(self):
        self.account("DUP")
        with self.assertRaises(errors.Duplicate):
            self.account("DUP")

    def test_a_key_inserted_again_leaves_its_row_and_a_temp_table_is_the_connections(self):
        # DB-14: db.dialect_of(connection)'s words: SQLite's INSERT OR IGNORE for a key (insert_new), and the
        # connection's own temporary table (temp_table), made twice, filled and read, named without a schema.
        dialect = db.dialect_of(self.connection)
        identity = self.account("IGN")
        insert = dialect.insert_new("INSERT INTO revoked_tokens (id, account_id, expires) VALUES (?, ?, ?)", "id")
        self.connection.execute(insert, ("tok", identity, 5))
        self.connection.execute(insert, ("tok", identity, 9))
        self.assertEqual([tuple(r) for r in self.connection.execute("SELECT id, expires FROM revoked_tokens")],
                         [("tok", 5)])
        for _ in range(2):
            self.connection.execute(dialect.temp_table("opendmt3_probe", "k INTEGER, v INTEGER, PRIMARY KEY (k)"))
        self.connection.execute("DELETE FROM opendmt3_probe")
        self.connection.executemany("INSERT INTO opendmt3_probe VALUES (?, ?)", [(1, 10), (2, 20)])
        self.assertEqual(self.connection.execute("SELECT SUM(v) FROM opendmt3_probe").fetchone()[0], 30)

    # --------------------------------------------------------------------------------------- the write lock

    def test_one_writer_at_a_time(self):
        # DB-06: a write transaction waits for the one before it, as SQLite's lock makes it.
        other = self.database.connect()
        order = []
        held = threading.Event()

        def first():
            with db.immediate(other):
                held.set()
                time.sleep(0.5)
                order.append("first ends")
        thread = threading.Thread(target=first)
        thread.start()
        held.wait(10)
        with db.immediate(self.connection):
            order.append("second begins")
        thread.join(10)
        other.release()
        self.assertEqual(order, ["first ends", "second begins"])

    def test_the_last_admin_rule_holds_with_two_at_once(self):
        # Without the lock, two of these at once left no admin on PostgreSQL and MySQL (measured): with it, one waits.
        a, b = self.account("ADM1", admin=1), self.account("ADM2", admin=1)
        guarded = ("UPDATE accounts SET is_admin = 0 WHERE id = ? AND EXISTS (SELECT 1 FROM (SELECT id FROM accounts"
                   " WHERE is_admin = 1 AND disabled = 0) AS other WHERE other.id != accounts.id)")
        barrier = threading.Barrier(2)

        def take_away(identity):
            connection = self.database.connect()
            try:
                barrier.wait()
                with db.immediate(connection):
                    connection.execute(guarded, (identity,))
                    time.sleep(0.2)
            finally:
                connection.release()
        threads = [threading.Thread(target=take_away, args=(i,)) for i in (a, b)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        left = self.connection.execute("SELECT COUNT(*) FROM accounts WHERE is_admin = 1").fetchone()[0]
        self.assertEqual(left, 1)

    def test_a_lock_held_past_the_wait_is_busy(self):
        other = self.database.connect()
        try:
            short = ("SET lock_timeout = '300ms'" if self.kind == "postgresql"
                     else "SET SESSION innodb_lock_wait_timeout = 1")
            self.connection.execute(short)
            with db.immediate(other):
                started = time.monotonic()
                with self.assertRaises(errors.Busy):
                    with db.immediate(self.connection):
                        pass
                self.assertLess(time.monotonic() - started, 10)
        finally:
            other.release()
        self.assertFalse(self.connection.in_transaction)

    def test_a_deadlock_is_told_and_write_tries_it_again(self):
        a, b = self.account("DL1"), self.account("DL2")
        other = self.database.connect()
        tries = []
        go = threading.Barrier(2)

        def cross(connection, first, second):
            # Rows taken in opposite orders by two transactions: one of them is ended by the server.
            connection.begin()
            try:
                connection.execute("UPDATE accounts SET icon = icon + 1 WHERE id = ?", (first,))
                go.wait(10)
                time.sleep(0.2)
                connection.execute("UPDATE accounts SET icon = icon + 1 WHERE id = ?", (second,))
                connection.commit()
                return "ok"
            except errors.Deadlock:
                connection.rollback()
                return "deadlock"
        results = []
        thread = threading.Thread(target=lambda: results.append(cross(other, b, a)))
        thread.start()
        results.append(cross(self.connection, a, b))
        thread.join(30)
        other.release()
        self.assertEqual(sorted(results), ["deadlock", "ok"])

        def work():
            tries.append(1)
            if len(tries) == 1:
                raise errors.Deadlock("forced", dialect=self.kind)
            return self.connection.execute("UPDATE accounts SET icon = 9 WHERE id = ?", (a,)).rowcount
        self.assertEqual(db.write(self.connection, work, pause=0.01), 1)
        self.assertEqual(len(tries), 2)

    def test_a_lost_connection_heals_and_write_tries_the_work_again(self):
        # DB-07: the server ends the session under a held connection (a restart, a failover): the next statement
        # borrows a new one, and a write cut in the middle is tried again whole, done once.
        identity = self.account("LOST")
        self._end_session(self.connection)
        with self.assertRaises(errors.Gone):
            self.connection.execute("SELECT 1")
        self.assertEqual(self.connection.execute("SELECT 1").fetchone()[0], 1)
        tries = []

        def work():
            tries.append(1)
            self.connection.execute("UPDATE accounts SET icon = icon + 1 WHERE id = ?", (identity,))
            if len(tries) == 1:
                self._end_session(self.connection)
                self.connection.execute("SELECT 1")
            return "kept"
        self.assertEqual(db.write(self.connection, work, pause=0.05), "kept")
        self.assertEqual(len(tries), 2)
        icon = self.connection.execute("SELECT icon FROM accounts WHERE id = ?", (identity,)).fetchone()[0]
        self.assertEqual(icon, 2)

    def _end_session(self, connection):
        if self.kind == "postgresql":
            pid = connection.execute("SELECT pg_backend_pid()").fetchone()[0]
            self.scratch.run("SELECT pg_terminate_backend(%d)" % pid)
        else:
            pid = connection.execute("SELECT CONNECTION_ID()").fetchone()[0]
            self.scratch.run("KILL CONNECTION %d" % pid)
        time.sleep(0.2)

    def test_a_marked_write_is_never_done_twice(self):
        identity = self.account("MARK")
        mark = uuid.uuid4().hex

        def work():
            return self.connection.execute("UPDATE accounts SET icon = icon + 1 WHERE id = ?", (identity,)).rowcount
        self.assertEqual(db.write(self.connection, work, mark=mark), 1)
        self.assertIs(db.write(self.connection, work, mark=mark), errors.DONE)
        icon = self.connection.execute("SELECT icon FROM accounts WHERE id = ?", (identity,)).fetchone()[0]
        self.assertEqual(icon, 2)

    def test_a_result_whose_commits_answer_was_lost_is_kept_once(self):
        # DB-30: the network goes between the server's commit and its answer: the try after it, or the spool's replay, finds
        # the result there.
        from opendmt3.server.server import GameServer
        from opendmt3.server.services import accounts, activity, players, records, spool
        from tests.e2e.web import results
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        # (Another test's marks on this database.)
        db.forget_marks(self.connection, time.time() + 60)
        row = accounts.Accounts(self.connection).create("ONCE", "pass1234", "ONCE")
        held = spool.Spool(os.path.join(folder, "spool.sqlite"))
        self.addCleanup(held.close)
        commit, lost = servers.Connection.commit, []

        def cut(connection):
            commit(connection)
            if lost:
                raise errors.Gone("the connection was lost", dialect=lost.pop())
        stage = results.stage(1, 5, 1, 250000, (0, 0, 0, 0, 300), 300)
        for kept_in in (None, held):
            game = GameServer("127.0.0.1", 0, accounts=accounts.Accounts(self.connection), data=folder, spool=kept_in,
                              records=records.Records(self.connection), activity=activity.Activity(self.connection))
            with mock.patch.object(servers.Connection, "commit", cut):
                for work in (lambda: game.keep_points("ONCE", row["id"], 700, 0),
                             lambda: game.crew_modes.keep_experience("ONCE", row["id"], 20, 0, None),
                             lambda: game.crew_modes.keep_result("ONCE", None, results.cleared(row["id"], 101), "FIRST"),
                             lambda: game.keep_results("ONCE", "x", None, 1, [stage], 0)):
                    lost.append(self.kind)
                    answer = work()
                    self.assertEqual((answer[0]["login_id"], bool(answer[1]), lost), ("ONCE", True, []))
        # And past the time a result is tried for: it waits in the spool under the same mark.
        with mock.patch.object(servers.Connection, "commit", cut), mock.patch("opendmt3.server.server.SPOOL_PATIENCE", -1):
            lost.append(self.kind)
            self.assertEqual(game.keep_points("ONCE", row["id"], 700, 0)[1], None)
        self.assertEqual(held.counts()["waiting"], 1)
        self.assertEqual(held.replay(game._replay_one), {"done": 1, "refused": 0, "left": 0})
        kept = accounts.Accounts(self.connection).by_login("ONCE")
        count = [self.connection.execute("SELECT COUNT(*) FROM %s" % table).fetchone()[0] for table in (
            "mission_clears", "plays", baseline.MARKS)]
        self.assertEqual((players.points_shown(kept), kept["crew_exp"], count), (3 * 700, 2 * 20, [2, 2, 9]))
        # The marks go a month later.
        db.forget_marks(self.connection, time.time() - 60)
        self.assertEqual(self.connection.execute("SELECT COUNT(*) FROM %s" % baseline.MARKS).fetchone()[0], 9)
        db.forget_marks(self.connection, time.time() + 60)
        self.assertEqual(self.connection.execute("SELECT COUNT(*) FROM %s" % baseline.MARKS).fetchone()[0], 0)

    # --------------------------------------------------------------------------------------- the session

    def test_a_number_that_is_gone_is_not_given_again_after_a_copy(self):
        # DB-31: the change log and the races go on naming it.
        from opendmt3.server.db import copy
        from opendmt3.server.services import accounts, crews
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        path = os.path.join(folder, "openDMT3.sqlite")
        own = db.connect(path)
        rows = [accounts.Accounts(own).create(name, "pass1234", name) for name in ("NOVA", "RIO", "KAI")]
        made = [crews.Crews(own).make(row["id"], "OF " + row["login_id"], row["login_id"]) for row in rows]
        crews.Crews(own).disband(made[2], "KAI")
        accounts.Accounts(own).delete("KAI")
        own.close()
        there = self.scratch.new()
        copy.copy(path, there)
        database = db.open_database(there, made_by="test")
        try:
            connection = database.connect()
            try:
                for n in (1, 2):
                    new = accounts.Accounts(connection).create("MIA%d" % n, "pass1234", "MIA%d" % n)
                    self.assertEqual(new["id"], rows[2]["id"] + n)
                    self.assertEqual(crews.Crews(connection).make(new["id"], "NEW %d" % n, new["login_id"]), made[2] + n)
                    said = connection.execute("SELECT what FROM changes WHERE crew_id = ?", (made[2] + n,)).fetchall()
                    self.assertEqual([r[0] for r in said], ["made the crew NEW %d" % n])
            finally:
                connection.release()
        finally:
            database.close()

    def test_the_session_is_set_as_the_layer_says(self):
        game = self.database.connect("game")
        try:
            if self.kind == "postgresql":
                site = [r[0] for r in (self.connection.execute("SHOW lock_timeout").fetchone(),
                                       self.connection.execute("SHOW statement_timeout").fetchone())]
                self.assertEqual(site, ["15s", "30s"])
                self.assertEqual(game.execute("SHOW statement_timeout").fetchone()[0], "0")
            else:
                mode = self.connection.execute("SELECT @@SESSION.sql_mode").fetchone()[0]
                self.assertIn("ONLY_FULL_GROUP_BY", mode)
                self.assertIn("STRICT_TRANS_TABLES", mode)
                variable = "tx_isolation" if self.database.dialect.flavor == "mariadb" else "transaction_isolation"
                isolation = self.connection.execute("SELECT @@SESSION.%s" % variable).fetchone()[0]
                self.assertEqual(isolation, "READ-COMMITTED")
                # A walk of 5,000 rounds: MySQL's own limit stops it at 1,000, MariaDB's cuts it there silently.
                count = self.connection.execute(
                    "WITH RECURSIVE c(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM c WHERE n < 5000)"
                    " SELECT COUNT(*) FROM c").fetchone()[0]
                self.assertEqual(count, 5000)
                with self.assertRaises(errors.Error):
                    # Strict: a value too long is refused, never cut to fit.
                    self.account("X" * 80)
        finally:
            game.release()

    def test_tls_as_the_settings_say(self):
        # DB-08: off signs in without it (MySQL 8's own sign-in too: cryptography's RSA exchange); prefer takes
        # it where the server has it; on refuses a server without it.
        for tls in ("off", "prefer"):
            with self.subTest(tls=tls):
                database = servers.Database(self._with(tls=tls), db.dialect_for(self.kind))
                try:
                    with database.connect() as connection:
                        self.assertEqual(connection.execute("SELECT 1").fetchone()[0], 1)
                finally:
                    database.close()
        # Whether the server has TLS as installed: MySQL 8 always (its own certificates); MariaDB from 11.4, before
        # that as its admin sets it up (have_ssl); the PostgreSQL image here none.
        has_tls = self.kind == "mysql"
        if self.kind == "mariadb":
            plain = servers.Database(self._with(tls="off"), db.dialect_for(self.kind))
            try:
                with plain.connect() as connection:
                    has_tls = connection.execute("SELECT @@have_ssl").fetchone()[0] == "YES"
            finally:
                plain.close()
        database = servers.Database(self._with(tls="on"), db.dialect_for(self.kind))
        try:
            if has_tls:
                with database.connect() as connection:
                    self.assertEqual(connection.execute("SELECT 1").fetchone()[0], 1)
            else:
                with self.assertRaises((errors.Refused, errors.Gone)):
                    database.connect()
        finally:
            database.close()

    def _with(self, **fields):
        values = dict(host=self.config.host, port=self.config.port, name=self.config.name, user=self.config.user,
                      password=self.config.password)
        values.update(fields)
        return config.Config(self.kind, **values)

    def test_a_snapshot_reads_one_moment_while_another_writes(self):
        # DB-15: a backup's snapshot (begin_snapshot) reads every table as of its start while another connection keeps
        # rows (MySQL's and MariaDB's sessions are READ COMMITTED, which ignores WITH CONSISTENT SNAPSHOT: the
        # snapshot's own transaction is set to REPEATABLE READ), and the reader's next statements read the moment again.
        self.account("SNAP1")
        reader = self.database.connect()
        try:
            reader.begin_snapshot(["accounts", "plays"])
            before = reader.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
            self.account("SNAP2")
            self.assertEqual(reader.execute("SELECT COUNT(*) FROM accounts").fetchone()[0], before)
            reader.rollback()
            self.assertEqual(reader.execute("SELECT COUNT(*) FROM accounts").fetchone()[0], before + 1)
            # The session's own level again after the snapshot (READ COMMITTED on MySQL and MariaDB: a write
            # transaction there takes no gap locks, connect's choice).
            if self.kind != "postgresql":
                level = reader.execute("SELECT @@transaction_isolation" if self.kind == "mysql"
                                       else "SELECT @@tx_isolation").fetchone()[0]
                self.assertEqual(level, "READ-COMMITTED")
        finally:
            reader.release()

    def test_an_export_in_small_batches_keeps_every_row_in_order(self):
        # DB-16: a backup's export reads each table a batch a statement past the last row's key, inside its snapshot
        # (copy._batches): batches of two give the file every row a single batch gives, key for key.
        import sqlite3
        import tempfile
        from opendmt3.server.db import copy as dbcopy
        players = [self.account("EXP%d" % n) for n in range(5)]
        for n, player in enumerate(players * 3):
            self.connection.execute(
                "INSERT INTO plays (account_id, mode, song, pattern, score, counts, record, played_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (player, n % 2, n, 1, 1000 + n, "[0,0,0,0,0,0,0]", bytes(47),
                                                     1700000000 + n))
        folder = tempfile.mkdtemp()
        whole, small = os.path.join(folder, "whole.sqlite"), os.path.join(folder, "small.sqlite")
        made = dbcopy.export(self.database, whole)
        self.assertEqual(dbcopy.export(self.database, small, batch=2)["tables"], made["tables"])

        def rows(path):
            connection = sqlite3.connect(path)
            try:
                return {t.name: connection.execute("SELECT * FROM %s ORDER BY 1, 2" % t.name).fetchall()
                        for t in dbcopy._tables(db.VERSION)}
            finally:
                connection.close()
        found = rows(small)
        self.assertEqual(found, rows(whole))
        self.assertEqual((len(found["accounts"]), len(found["plays"])), (5, 15))

    def test_a_full_pool_answers_busy_within_its_wait(self):
        database = servers.Database(self._with(pool=1, pool_wait=0.3), db.dialect_for(self.kind))
        try:
            held = database.connect()
            started = time.monotonic()
            with self.assertRaises(errors.Busy):
                database.connect()
            self.assertLess(time.monotonic() - started, 5)
            held.release()
            with database.connect() as connection:
                self.assertEqual(connection.execute("SELECT 1").fetchone()[0], 1)
        finally:
            database.close()


def on_server(kind):
    """A class's skip while no server of `kind` is named in the environment: each of its tests skipped with why (a
    skip inside setUpClass would leave them unrun, and tests/parallel.py counts every test found as run)."""
    return unittest.skipUnless(os.environ.get(ENV[kind]), "%s is not set: no %s server to test on (tests/e2e/db/run.sh)"
                               % (ENV[kind], kind))


@on_server("postgresql")
class PostgreSQLTest(Cases, unittest.TestCase):
    kind = "postgresql"


@on_server("mysql")
class MySQLTest(Cases, unittest.TestCase):
    kind = "mysql"

    def test_an_upgrade_cut_short_goes_on_from_the_next_statement(self):
        _cut_short(self)

    def test_an_upgrade_of_two_steps_finishes_wherever_it_was_cut(self):
        _two_steps_cut_short(self)

    def test_a_first_start_cut_short_where_it_keeps_its_record_finishes_as_one_made_at_once(self):
        _first_start_cut_short(self)


@on_server("mariadb")
class MariaDBTest(Cases, unittest.TestCase):
    kind = "mariadb"

    def test_an_upgrade_cut_short_goes_on_from_the_next_statement(self):
        _cut_short(self)

    def test_an_upgrade_of_two_steps_finishes_wherever_it_was_cut(self):
        _two_steps_cut_short(self)

    def test_a_first_start_cut_short_where_it_keeps_its_record_finishes_as_one_made_at_once(self):
        _first_start_cut_short(self)


def _cut_short(case):
    """MySQL's DDL commits statement by statement: a step's first statement ran and its record was kept (or the cut
    came between the two), and the next open goes on from there."""
    fresh = case.scratch.new()
    db.open_database(fresh).close()
    later = {"sqlite": ["ALTER TABLE cabinets ADD COLUMN a INTEGER", "ALTER TABLE cabinets ADD COLUMN b INTEGER"],
             "postgresql": ["ALTER TABLE cabinets ADD COLUMN a BIGINT", "ALTER TABLE cabinets ADD COLUMN b BIGINT"],
             "mysql": ["ALTER TABLE cabinets ADD COLUMN a BIGINT", "ALTER TABLE cabinets ADD COLUMN b BIGINT"]}
    steps = db.STEPS + [later]
    database = servers.Database(fresh, db.dialect_for(case.kind))
    try:
        with database.connect() as connection:
            # The first statement done, the cut before its record: the record still says none of the step ran.
            connection.execute("ALTER TABLE cabinets ADD COLUMN a BIGINT")
        upgrade.prepare(database, steps, db.VERSION + 1, db.statements, "test")
        with database.connect() as connection:
            columns = baseline.read_server(connection, case.kind)["cabinets"]["columns"]
            case.assertEqual(columns[-2:], ("a", "b"))
            case.assertEqual(upgrade.version_of(connection, case.kind), db.VERSION + 1)
    finally:
        database.close()


def _two_steps_cut_short(case):
    """DB-29: a v0.7.1 database brought up by two steps, cut at each of the records the upgrade writes; and one the old
    release left with its last step's count (its version written, the cut before the count's own record): the next open runs
    every statement that was not done, with a backup asked for first where none was."""
    later = [{kind: ["ALTER TABLE cabinets ADD COLUMN %s BIGINT" % name for name in names]
              for kind in ("sqlite", "postgresql", "mysql")} for names in (("a", "b", "c"), ("d", "e"))]
    steps = db.STEPS[:17] + later

    class Cut(Exception):
        pass

    def opened(database, at=None):
        """One upgrade, cut before the `at`th record it would write; the backups it asked for."""
        backups, written, real = [], [], upgrade._set

        def record(connection, name, value, text=None):
            if len(written) == at:
                raise Cut
            written.append(name)
            real(connection, name, value, text)
        with mock.patch.object(upgrade, "_set", record):
            try:
                upgrade.prepare(database, steps, 19, db.statements, "test", backup=backups.append)
            except Cut:
                return backups, True
        return backups, False

    def made():
        database = servers.Database(case.scratch.new(), db.dialect_for(case.kind))
        upgrade.prepare(database, db.STEPS[:17], 17, db.statements, "test")
        return database

    def finished(database, what):
        with database.connect() as connection:
            columns = baseline.read_server(connection, case.kind)["cabinets"]["columns"]
            meta = upgrade._meta(connection)
        case.assertEqual((columns[-5:], meta["version"][0], meta["statement"][0]), (("a", "b", "c", "d", "e"), 19, 0), what)

    at, cut = 0, True
    while cut:
        database = made()
        try:
            _, cut = opened(database, at)
            opened(database)
            finished(database, "cut before record %d" % at)
        finally:
            database.close()
        at += 1
    case.assertEqual(at - 1, 5 + 2 * 2)
    database = made()
    try:
        with database.connect() as connection:
            upgrade._set(connection, "statement", 2)
        case.assertEqual(opened(database), ([17], False))
        finished(database, "an old count left")
    finally:
        database.close()


def _first_start_cut_short(case):
    """DB-17: MySQL's DDL commits statement by statement, so a first start cut short leaves what it reached: the
    layer's tables and no row of its record yet; version 0 alone; every table made, the version kept and the mark of
    making still there (the cut before its removal). The next open finishes each as one made at once, the last without
    running a table's statement again."""
    def layer_alone(connection):
        for statement in baseline.layer_ddl(case.kind):
            connection.execute(statement)

    def version_zero(connection):
        layer_alone(connection)
        upgrade._set(connection, "version", 0)

    def mark_left(connection):
        # A first start run whole, then the mark of making put back: as a cut just before its removal leaves it.
        upgrade.prepare(database, db.STEPS, db.VERSION, db.statements, "test")
        upgrade._set(connection, "making", db.VERSION)

    for name, cut in (("the layer's tables alone", layer_alone), ("version 0 alone", version_zero),
                      ("the mark of making left", mark_left)):
        database = servers.Database(case.scratch.new(), db.dialect_for(case.kind))
        try:
            with database.connect() as connection:
                cut(connection)
            with mock.patch.object(upgrade, "_run_once", wraps=upgrade._run_once) as ran:
                upgrade.prepare(database, db.STEPS, db.VERSION, db.statements, "test")
            with database.connect() as connection:
                found = baseline.read_server(connection, case.kind)
                case.assertEqual(baseline.compare(SQLITE_STEPS, db.VERSION, case.kind, found,
                                                  descending=descending(connection)), [], name)
                meta = upgrade._meta(connection)
            case.assertEqual((meta["version"][0], meta["statement"][0], "making" in meta, "writer" in meta,
                              meta["made_by"][1]), (db.VERSION, 0, False, True, "test"), name)
            if cut is mark_left:
                # Every statement was done: none run again.
                case.assertEqual(ran.call_count, 0, name)
        finally:
            database.close()


if __name__ == "__main__":
    unittest.main()
