"""TS-DB: the database layer's own parts, without a server: the placeholders turned for each driver without touching a
literal, rows read as sqlite3.Row's, the database's address and its password kept out of every word, the pool's
bounds, the steps' form, the servers' tables made from SQLite's, and write()'s tries."""

import os
import random
import sqlite3
import string
import threading
import unittest

from opendmt3.server import db
from opendmt3.server.db import baseline, config, errors, pool as pools, qmark, rows


class PlaceholdersTest(unittest.TestCase):
    def test_question_marks_turn_into_each_drivers_form_and_a_literal_keeps_its_own(self):
        sql = "SELECT 'a?b', \"c?\", x FROM t WHERE y = ? AND z LIKE '%?%' -- a ? here\n AND w = ?"
        pg, n = qmark.convert(sql, "postgresql")
        self.assertEqual(n, 2)
        self.assertEqual(pg, "SELECT 'a?b', \"c?\", x FROM t WHERE y = $1 AND z LIKE '%?%' -- a ? here\n AND w = $2")
        my, n = qmark.convert(sql, "mysql")
        self.assertEqual(n, 2)
        # PyMySQL puts the values in with Python's %: every % doubled, inside the quotes too.
        self.assertEqual(my, "SELECT 'a?b', \"c?\", x FROM t WHERE y = %s AND z LIKE '%%?%%' -- a ? here\n AND w = %s")
        self.assertEqual(my % ("V1", "V2"), sql.replace("y = ?", "y = V1").replace("w = ?", "w = V2"))

    def test_a_statement_without_values_keeps_its_percent_signs_for_pymysql(self):
        self.assertEqual(qmark.convert("SELECT a % 7 FROM t", "mysql", with_values=False), ("SELECT a % 7 FROM t", 0))
        self.assertEqual(qmark.convert("SELECT a % ? FROM t", "mysql")[0], "SELECT a %% %s FROM t")

    def test_doubled_quotes_and_mysqls_backslash_stay_inside_their_string(self):
        sql = "SELECT 'it''s ?' , ? "
        self.assertEqual(qmark.convert(sql, "postgresql"), ("SELECT 'it''s ?' , $1 ", 1))
        # On MySQL a backslash takes the next character into the string, a quote too.
        self.assertEqual(qmark.convert("SELECT 'a\\'?' , ?", "mysql"), ("SELECT 'a\\'?' , %s", 1))

    def test_sqlites_index_hints_go_from_the_servers_text_and_stay_in_a_literal(self):
        sql = "SELECT 'INDEXED BY x' FROM plays AS q INDEXED BY plays_by_chart JOIN a NOT INDEXED WHERE q.id = ?"
        self.assertEqual(qmark.convert(sql, "postgresql")[0],
                         "SELECT 'INDEXED BY x' FROM plays AS q JOIN a WHERE q.id = $1")
        self.assertEqual(qmark.convert(sql, "sqlite")[0], sql)

    def test_a_form_the_reader_cannot_be_sure_of_is_refused(self):
        for sql in ("SELECT 'open", "SELECT E'\\x'", "SELECT $$a$$", "SELECT /* open"):
            with self.subTest(sql=sql), self.assertRaises(qmark.Unreadable):
                qmark.convert(sql, "postgresql")

    def test_random_literals_never_change(self):
        # Statements of random pieces: quotes with ?, % and doubled quotes inside, and placeholders between.
        rng = random.Random(4725)
        alphabet = "ab?%' \\"
        for _ in range(300):
            literals, parts = [], []
            for _ in range(rng.randint(1, 5)):
                body = "".join(rng.choice(alphabet.replace("\\", "")) for _ in range(rng.randint(0, 8)))
                literal = "'%s'" % body.replace("'", "''")
                literals.append(literal)
                parts.append(literal)
                parts.append(rng.choice([" = ? ", " , ", " || ? || "]))
            sql = "SELECT " + "".join(parts)
            for dialect in ("postgresql", "mysql"):
                text, count = qmark.convert(sql, dialect)
                self.assertEqual(count, sql.count("?") - sum(l.count("?") for l in literals))
                if dialect == "postgresql":
                    for literal in literals:
                        self.assertIn(literal, text)
                else:
                    filled = text % tuple("V" for _ in range(count))
                    for literal in literals:
                        self.assertIn(literal, filled)


class RowsTest(unittest.TestCase):
    def test_a_row_reads_as_sqlite3_row_does(self):
        kind = rows.kind(("id", "dj_name", "score"))
        row = kind((7, "DJ", 900000))
        self.assertEqual((row[0], row["dj_name"], row["SCORE"], row[1:]), (7, "DJ", 900000, ("DJ", 900000)))
        self.assertEqual(row.keys(), ["id", "dj_name", "score"])
        self.assertEqual(dict(row), {"id": 7, "dj_name": "DJ", "score": 900000})
        identity, name, score = row
        self.assertEqual((identity, name, score, len(row)), (7, "DJ", 900000, 3))
        with self.assertRaises(IndexError):
            row["nothing"]
        # The same names, the same class: one made for each answer's shape, never one a row.
        self.assertIs(type(kind((1, "x", 2))), rows.kind(("id", "dj_name", "score")))

    def test_the_first_column_of_a_name_wins_as_in_sqlite3(self):
        row = rows.kind(("id", "id"))((1, 2))
        self.assertEqual((row["id"], row[1]), (1, 2))
        sqlite_row = self._sqlite_row()
        self.assertEqual(sqlite_row["id"], 1)

    @staticmethod
    def _sqlite_row():
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        return connection.execute("SELECT 1 AS id, 2 AS id").fetchone()


class AddressTest(unittest.TestCase):
    def test_every_form_of_address_reads(self):
        self.assertEqual(config.parse("sqlite:///data/openDMT3.sqlite").path, "data/openDMT3.sqlite")
        self.assertEqual(config.parse("sqlite:////srv/x.sqlite").path, "/srv/x.sqlite")
        found = config.parse("postgresql://user%40x:p%3Aw@db.example:6432/name?tls=verify&tls_ca=/ca.pem&pool=4")
        self.assertEqual((found.kind, found.user, found.password, found.host, found.port, found.name, found.tls,
                          found.tls_ca, found.pool), ("postgresql", "user@x", "p:w", "db.example", 6432, "name",
                                                      "verify", "/ca.pem", 4))
        self.assertEqual(config.parse("postgres://u@h/n?sslmode=require").tls, "on")
        self.assertEqual((config.parse("mysql://u@h/n").port, config.parse("mariadb://u@[::1]/n").host), (3306, "::1"))

    def test_an_address_this_program_cannot_read_is_refused_in_words(self):
        for url in ("redis://h/n", "postgresql://u@h/n?color=blue", "mysql://u@h", "postgresql://@h/n",
                    "sqlite:data.sqlite", "postgresql://u@h/n?tls=always", "mysql://u@h/n?pool=0"):
            with self.subTest(url=url), self.assertRaises(config.ConfigError):
                config.parse(url)

    def test_the_password_is_never_in_any_of_its_words(self):
        rng = random.Random(4730)
        for _ in range(200):
            secret = "".join(rng.choice(string.ascii_letters + string.digits + "@:/?#%") for _ in range(12))
            found = config.parse("postgresql://opendmt3:%s@db.example/opendmt3" % _quoted(secret))
            self.assertEqual(found.password, secret)
            for words in (found.shown(), repr(found), str(found)):
                self.assertNotIn(secret, words)
            self.assertIn("(password set)", found.shown())
        # A refusal of a broken address never repeats its password either.
        with self.assertRaises(config.ConfigError) as caught:
            config.parse("postgres2://user:VerySecret@h/n")
        self.assertNotIn("VerySecret", str(caught.exception))

    def test_the_password_given_apart_wins_over_the_addresss(self):
        self.assertEqual(config.parse("mysql://u:in-url@h/n", password="from-a-file").password, "from-a-file")

    def test_one_database_is_known_as_itself_whatever_its_address_says(self):
        a = config.parse("mysql://u@DB.example/n")
        self.assertTrue(a.same_place(config.parse("mariadb://other@db.example:3306/n")))
        self.assertFalse(a.same_place(config.parse("postgresql://u@db.example:3306/n")))


def _quoted(text):
    import urllib.parse
    return urllib.parse.quote(text, safe="")


class ErrorsTest(unittest.TestCase):
    def test_sqlites_own_errors_read_as_the_kinds(self):
        self.assertIs(errors.kind_of(sqlite3.OperationalError("database is locked")), errors.Busy)
        self.assertIs(errors.kind_of(sqlite3.IntegrityError("UNIQUE constraint failed: a.b")), errors.Duplicate)
        self.assertTrue(errors.retryable(sqlite3.OperationalError("database is locked")))
        self.assertFalse(errors.retryable(sqlite3.OperationalError("no such table: x")))
        self.assertIsNone(errors.kind_of(ValueError("x")))


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class PoolTest(unittest.TestCase):
    def make(self, size=2, wait=0.05, **kwargs):
        self.opened, self.closed, self.pinged = [], [], []
        self.ping_fails = set()

        def opener():
            conn = object()
            self.opened.append(conn)
            return conn

        def pinger(conn):
            self.pinged.append(conn)
            if conn in self.ping_fails:
                raise OSError("gone")
        return pools.Pool(opener, pinger, self.closed.append, size=size, wait=wait, **kwargs)

    def test_at_most_size_are_open_and_a_borrower_past_them_is_told_busy(self):
        pool = self.make(size=2)
        a, b = pool.get(), pool.get()
        with self.assertRaises(errors.Busy):
            pool.get()
        pool.put(a)
        # The one given back is lent again, no new one opened.
        self.assertIs(pool.get(), a)
        self.assertEqual(len(self.opened), 2)
        self.assertEqual(pool.counts(), (2, 0))
        pool.put(b, broken=True)
        self.assertEqual(self.closed, [b])

    def test_a_waiting_borrower_gets_the_one_given_back(self):
        pool = self.make(size=1, wait=5.0)
        first = pool.get()
        got = []
        waiter = threading.Thread(target=lambda: got.append(pool.get()))
        waiter.start()
        pool.put(first)
        waiter.join(5)
        self.assertEqual(got, [first])

    def test_a_connection_idle_long_is_checked_and_an_old_one_replaced(self):
        clock = FakeClock()
        pool = self.make(size=2, idle_check=30, lifetime=100, clock=clock)
        a = pool.get()
        pool.put(a)
        clock.now = 10
        self.assertIs(pool.get(), a)
        self.assertEqual(self.pinged, [])
        pool.put(a)
        clock.now = 50
        self.ping_fails.add(a)
        b = pool.get()
        self.assertIsNot(b, a)
        self.assertEqual((self.pinged, self.closed), ([a], [a]))
        pool.put(b)
        clock.now = 200
        c = pool.get()
        self.assertIsNot(c, b)
        self.assertIn(b, self.closed)

    def test_close_closes_the_waiting_ones_and_each_lent_one_as_it_comes_back(self):
        pool = self.make(size=2)
        a, b = pool.get(), pool.get()
        pool.put(a)
        pool.close()
        self.assertEqual(self.closed, [a])
        pool.put(b)
        self.assertEqual(self.closed, [a, b])
        with self.assertRaises(errors.Gone):
            pool.get()


class SQLiteWordsTest(unittest.TestCase):
    """SQLite's words where the servers' differ (db.dialect_of: SQLITE for a plain connection), as the services put
    them in their statements; the servers' own in test_db_servers.py."""

    def test_a_key_inserted_again_leaves_its_row_and_a_temp_table_is_the_connections(self):
        # DB-14
        import shutil
        import tempfile
        made = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, made)
        connection = db.connect(os.path.join(made, "openDMT3.sqlite"))
        self.addCleanup(connection.close)
        dialect = db.dialect_of(connection)
        self.assertIs(dialect, db.SQLITE)
        connection.execute("INSERT INTO accounts (login_id, password, dj_name, created_at) VALUES ('A', 'x', 'A', 1)")
        insert = dialect.insert_new("INSERT INTO revoked_tokens (id, account_id, expires) VALUES (?, ?, ?)", "id")
        connection.execute(insert, ("tok", 1, 5))
        self.assertEqual(connection.execute(insert, ("tok", 1, 9)).rowcount, 0)
        self.assertEqual([tuple(r) for r in connection.execute("SELECT id, expires FROM revoked_tokens")], [("tok", 5)])
        for _ in range(2):
            connection.execute(dialect.temp_table("opendmt3_probe", "k INTEGER, v INTEGER, PRIMARY KEY (k)"))
        connection.executemany("INSERT INTO opendmt3_probe VALUES (?, ?)", [(1, 10), (2, 20)])
        self.assertEqual(connection.execute("SELECT SUM(v) FROM opendmt3_probe").fetchone()[0], 30)
        # The temporary table is the connection's: the file has none.
        self.assertIsNone(connection.execute("SELECT name FROM sqlite_master WHERE name = 'opendmt3_probe'").fetchone())


class StepsTest(unittest.TestCase):
    def test_each_step_after_the_first_server_version_names_every_backend(self):
        # DB-01: a step a server database will run is written for every backend.
        self.assertLessEqual(db.SERVER_FIRST, db.VERSION)
        for number, step in enumerate(db.STEPS, 1):
            with self.subTest(step=number):
                if number <= db.SERVER_FIRST:
                    self.assertIsInstance(step, list)
                else:
                    self.assertIsInstance(step, dict)
                    self.assertEqual(sorted(set(db.DIALECTS) - set(step)), [])
                    self.assertEqual(sorted(set(step) - set(db.DIALECTS) - {"mariadb"}), [])

    def test_a_step_reads_in_each_backends_words(self):
        step = {"sqlite": ["A"], "postgresql": ["B"], "mysql": ["C"]}
        self.assertEqual([db.statements(step, d) for d in ("sqlite", "postgresql", "mysql", "mariadb")],
                         [["A"], ["B"], ["C"], ["C"]])
        with self.assertRaises(ValueError):
            db.statements(["A"], "postgresql")


class BaselineTest(unittest.TestCase):
    def test_every_servers_tables_can_be_written_from_sqlites(self):
        steps = [db.statements(s) for s in db.STEPS]
        for dialect in ("postgresql", "mysql", "mariadb"):
            with self.subTest(dialect=dialect):
                made = baseline.ddl(dialect, steps, db.VERSION)
                # The layer's tables first, then one CREATE TABLE for each of SQLite's.
                self.assertTrue(made[0].startswith("CREATE TABLE opendmt3_meta"))
                tables = [s for s in made if s.startswith("CREATE TABLE")]
                self.assertEqual(len(tables), len(baseline.sqlite_names(steps, db.VERSION)) + 2)
                self.assertEqual(made, baseline.ddl(dialect, steps, db.VERSION))
                if dialect != "postgresql":
                    self.assertTrue(all("ENGINE=InnoDB" in t for t in tables))

    def test_an_index_kept_ascending_where_the_server_ignores_desc_is_the_same_index(self):
        # DB-20: MariaDB before 10.8 takes DESC in an index and makes the column ascending.
        from opendmt3.server.db import mysql
        steps = [["CREATE TABLE p (id INTEGER PRIMARY KEY, chart TEXT NOT NULL, score INTEGER NOT NULL)",
                  "CREATE INDEX p_by_chart ON p (chart, score DESC, id)"]]
        server = {"p": {"columns": ("id", "chart", "score"), "pk": ("id",), "foreign": set(),
                        "indexes": [("p_by_chart", False, (("chart", False), ("score", False), ("id", False)), None)]}}
        self.assertEqual(baseline.compare(steps, 1, "mariadb", server, descending=False), [])
        # A server that keeps DESC and made it ascending: a difference.
        self.assertEqual(len(baseline.compare(steps, 1, "mariadb", server)), 1)
        self.assertEqual([mysql.keeps_descending(*found) for found in (("mariadb", (10, 6, 28)),
                                                                      ("mariadb", (10, 8, 0)), ("mysql", (8, 0, 23)))],
                         [False, True, True])

    def test_a_partial_unique_index_and_a_text_key_without_a_length(self):
        steps = [["CREATE TABLE crews (id INTEGER PRIMARY KEY, name TEXT)",
                  "CREATE TABLE crew_members (account_id INTEGER PRIMARY KEY, crew_id INTEGER NOT NULL"
                  " REFERENCES crews(id) ON DELETE CASCADE, role TEXT NOT NULL DEFAULT 'member')",
                  "CREATE UNIQUE INDEX crew_one_leader ON crew_members (crew_id) WHERE role = 'leader'"]]
        pg = baseline.ddl("postgresql", steps, 1)
        self.assertIn("CREATE UNIQUE INDEX crew_one_leader ON crew_members (crew_id) WHERE role = 'leader'", pg)
        my = "\n".join(baseline.ddl("mysql", steps, 1))
        self.assertIn("crew_one_leader_value BIGINT AS (CASE WHEN role = 'leader' THEN crew_id END) VIRTUAL INVISIBLE",
                      my)
        self.assertIn("CREATE UNIQUE INDEX crew_one_leader ON crew_members (crew_one_leader_value)", my)
        with self.assertRaises(baseline.BaselineError):
            baseline.ddl("mysql", [["CREATE TABLE odd (id INTEGER PRIMARY KEY, label TEXT UNIQUE)"]], 1)


class _Answers:
    """A connection (or a driver's connection and its cursor) that answers each statement with the rows the test
    gives for the first words found in it."""

    def __init__(self, answers, database=None):
        self.answers = answers
        self.database = database
        self.rows = []

    def cursor(self):
        return self

    def execute(self, sql, parameters=()):
        self.rows = next(rows for words, rows in self.answers.items() if words in sql)
        return self

    def fetchone(self):
        return self.rows[0] if self.rows else None


class FirstStartWordsTest(unittest.TestCase):
    """DB-18: a first start's refusals said alike in the log's English and on the pages, each with the one command
    the server's admin runs: the account the server took ('user'@'host') on MySQL and MariaDB, a role and a database
    quoted where their names need it on PostgreSQL; MariaDB's version read through its handshake's 5.5.5- prefix."""

    @staticmethod
    def dialect(module, kind):
        # The dialect's words without its driver (the unit tests' Python has none; its commands need none).
        found = module.Dialect.__new__(module.Dialect)
        found.name = found.flavor = kind
        return found

    def test_each_command_names_the_account_the_server_took_and_quotes_what_needs_it(self):
        from opendmt3.server.db import mysql, postgresql, servers
        my = self.dialect(mysql, "mysql")
        named = config.Config("mysql", host="db", name="odt3", user="dj")
        # CURRENT_USER()'s answer, a host pattern of the admin's: the account the commands name.
        self.assertEqual(my.grantee(_Answers({"CURRENT_USER": [("dj@10.0.0.%",)]})), "'dj'@'10.0.0.%'")
        self.assertEqual(my.make_command(named, grantee="'dj'@'10.0.0.%'"),
                         "CREATE DATABASE IF NOT EXISTS `odt3` CHARACTER SET utf8mb4; GRANT ALL PRIVILEGES ON `odt3`.*"
                         " TO 'dj'@'10.0.0.%';")
        # Without the server's word: the settings' user from any host.
        self.assertEqual(my.grant_command(named), ("GRANT ALL PRIVILEGES ON `odt3`.* TO 'dj'@'%';", "create"))
        self.assertEqual(my.access_command(named, grantee="'dj'@'%'"),
                         ("no_access_or_missing", my.make_command(named)))
        pg = self.dialect(postgresql, "postgresql")
        odd = config.Config("postgresql", host="db", name="DMT3-Test", user="dj")
        # The database's CONNECT and the schema's CREATE in one breath, the odd name in quotes.
        self.assertEqual(pg.access_command(odd), ("no_access", 'GRANT CONNECT ON DATABASE "DMT3-Test" TO dj; GRANT'
                                                               ' CREATE ON SCHEMA public TO dj;'))
        self.assertEqual(pg.make_command(odd), 'CREATE DATABASE "DMT3-Test" OWNER dj ENCODING \'UTF8\' LC_COLLATE'
                                               ' \'C\' LC_CTYPE \'C\' TEMPLATE template0;')
        # PostgreSQL names a role by its name: no server asked for it.
        database = servers.Database.__new__(servers.Database)
        database.dialect = pg
        self.assertIsNone(database._grantee())
        # MariaDB before 11 says 5.5.5- before its version in the handshake.
        self.assertEqual(mysql.version_of("5.5.5-10.6.21-MariaDB-ubu2004"), ("mariadb", (10, 6, 21)))
        self.assertEqual(mysql.version_of("8.0.23"), ("mysql", (8, 0, 23)))

    def test_the_logs_english_and_the_pages_words_say_each_refusal_alike(self):
        from opendmt3.server.db import mysql, postgresql, servers
        from opendmt3.server.web import strings
        en, ko = strings.words("en"), strings.words("ko")
        values = {"name": "odt3", "user": "dj", "command": "GRANT ...;"}
        for code in servers.FIRST_START:
            for right in ("public_create", "create"):
                logged = str(servers.refused(code, "postgresql", right=right, **values))
                self.assertEqual(logged, en("db.refusal." + code, right=en("db.right." + right), **values), code)
                # In Korean with the same command.
                self.assertIn("GRANT ...;", ko("db.refusal." + code, right=ko("db.right." + right), **values))
        # The dialects' own: a server too old, a database in another encoding, no InnoDB.
        aged = self.dialect(mysql, "mysql")._too_old("mysql", (5, 7, 44))
        latin = self.dialect(postgresql, "postgresql").refusal(_Answers(
            {"server_version_num": [("170002", "PostgreSQL 17.2", "LATIN1")]},
            database=type("Database", (), {"config": config.Config("postgresql", host="db", name="odt3",
                                                                   user="dj")})))
        none = self.dialect(mysql, "mysql").refusal(_Answers({"VERSION()": [("8.4.13", "utf8mb4")],
                                                              "ENGINES": [("NO",)]}))
        for refusal in (aged, latin, none):
            self.assertEqual(str(refusal), en("db.refusal." + refusal.code, **refusal.values), refusal.code)
            self.assertTrue(ko("db.refusal." + refusal.code, **refusal.values), refusal.code)
        self.assertEqual(aged.values, {"kind": "MySQL", "version": "5.7.44", "oldest": "8.0.23"})


class NoTLSTest(unittest.TestCase):
    """DB-19: a MySQL or MariaDB server without TLS (MariaDB before 11.4 as installed): the connection that asks for
    TLS refused by the driver with its 2026."""

    def driver(self):
        """A stand-in for PyMySQL: connect() refuses a connection given a TLS context as PyMySQL does for a server
        without TLS, and takes one without; the calls kept."""
        import types

        class MySQLError(Exception):
            pass

        class OperationalError(MySQLError):
            pass
        calls = []

        def connect(**given):
            calls.append(given)
            if given.get("ssl") is not None:
                raise OperationalError(2026, "SSL is required but the server doesn't support it")
            raw = types.SimpleNamespace(get_server_info=lambda: "10.11.9-MariaDB", close=lambda: None,
                                        cursor=lambda: types.SimpleNamespace(execute=lambda sql: None))
            return raw
        found = types.SimpleNamespace(connect=connect, constants=types.SimpleNamespace(
            CLIENT=types.SimpleNamespace(FOUND_ROWS=2)), err=types.SimpleNamespace(
            MySQLError=MySQLError, OperationalError=OperationalError, InterfaceError=type("InterfaceError",
                                                                                          (MySQLError,), {})))
        return found, calls

    def test_prefer_goes_on_without_tls_and_on_or_verify_refuse_in_words(self):
        from opendmt3.server.db import mysql
        dialect = mysql.Dialect.__new__(mysql.Dialect)
        dialect.name = dialect.flavor = "mariadb"
        dialect._conversions = {}
        dialect._driver, calls = self.driver()
        prefer = config.Config("mariadb", host="db.example.lan", name="odt3", user="dj", password="pw")
        dialect.open(prefer, "game")
        # Asked with TLS first, then once more without it.
        self.assertEqual([c["ssl"] is not None for c in calls], [True, False])
        self.assertIs(calls[1]["ssl_disabled"], True)
        for mode in ("on", "verify"):
            calls.clear()
            asked = config.Config("mariadb", host="db.example.lan", name="odt3", user="dj", password="pw", tls=mode,
                                  tls_cadata=None)
            with self.assertRaises(errors.Refused) as caught:
                dialect.open(asked, "game")
            self.assertEqual(str(caught.exception), "the server at db.example.lan gave no TLS, and tls=%s asks for "
                                                    "it" % mode)
            # Never tried without it.
            self.assertEqual(len(calls), 1)


class WriteTest(unittest.TestCase):
    def test_a_held_database_is_tried_again_and_any_other_error_raised_at_once(self):
        connection = sqlite3.connect(":memory:", isolation_level=None)
        tries = []

        def work():
            tries.append(1)
            if len(tries) < 3:
                raise sqlite3.OperationalError("database is locked")
            return "done"
        clock = FakeClock()

        def sleep(seconds):
            clock.now += seconds
        self.assertEqual(db.write(connection, work, patience=10, clock=clock, sleep=sleep), "done")
        self.assertEqual(len(tries), 3)
        with self.assertRaises(sqlite3.OperationalError):
            db.write(connection, lambda: (_ for _ in ()).throw(sqlite3.OperationalError("no such table")),
                     clock=clock, sleep=sleep)
        # Past its patience the failure itself goes on (a clock of its own: tries at 0, 0.25 ... 1.0 seconds).
        clock.now = 0.0
        always = []

        def held():
            always.append(1)
            raise sqlite3.OperationalError("database is locked")
        with self.assertRaises(sqlite3.OperationalError):
            db.write(connection, held, patience=1.0, pause=0.25, clock=clock, sleep=sleep)
        self.assertEqual(len(always), 5)
        self.assertFalse(connection.in_transaction)


if __name__ == "__main__":
    unittest.main()
