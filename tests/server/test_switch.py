"""SWITCH: the start that changes the database (switch.py) makes the final copy of the SQLite file before anything is
served: no play lost, even one made after the Server tab's dry run; a final copy that fails leaves the start on the
file, with why kept for the page; a target holding data replaced only when the owner said so; a switch from a server
refused. On SQLite here (another SQLite file stands for the new database); on each server with the next db run."""

import os
import shutil
import sqlite3
import tempfile
import unittest
from unittest import mock

from opendmt3.core import errors
from opendmt3.server import db, settings as st, switch
from opendmt3.server.db import config as dbconfig, copy as dbcopy, errors as db_errors
from opendmt3.server.services import backups
from tests.core.test_language import korean_system
from tests.server.test_copy import seed


def plays(path):
    connection = sqlite3.connect(path)
    try:
        return connection.execute("SELECT COUNT(*) FROM plays").fetchone()[0]
    finally:
        connection.close()


class SwitchTest(unittest.TestCase):

    def setUp(self):
        self.data = tempfile.mkdtemp()
        self.file = switch.sqlite_file(self.data)
        seed(self.file)
        self.target = dbconfig.Config("sqlite", path=os.path.join(self.data, "new", "openDMT3.sqlite"))
        self.settings = st.Settings(self.data, argv=(), environ={})
        # The settings name the new database (an SQLite file of the test's, standing for a server's).
        patch = mock.patch.object(switch.settings_mod, "database_config", lambda settings: self.target)
        patch.start()
        self.addCleanup(patch.stop)

    def tearDown(self):
        shutil.rmtree(self.data)

    def add_play(self, score):
        from opendmt3.server.services import records as rec
        connection = db.connect(self.file)
        try:
            account = connection.execute("SELECT id FROM accounts ORDER BY id LIMIT 1").fetchone()[0]
            rec.Records(connection).add(account, "198.51.100.7", 0, {"song": 9, "pattern": 1, "score": score,
                                                                     "counts": [0] * 7, "raw": bytes(47)}, at=1800000000)
        finally:
            connection.close()

    def test_the_switching_start_copies_every_play_even_one_after_the_dry_run(self):
        # SWITCH-01
        switch.record(self.data, dbconfig.Config("sqlite", path=self.file))
        # The Server tab's dry run: counted, nothing kept.
        name = backups.make(self.file, self.data)
        tried = dbcopy.copy(backups.path_of(self.data, name), self.target, dry_run=True)
        self.assertTrue(tried["dry_run"])
        self.assertEqual(dbcopy.holds(self.target)["rows"], 0)
        # A cabinet plays on after the dry run, before the restart.
        self.add_play(777777)
        opened, said = switch.at_start(self.data, self.settings)
        self.assertEqual(opened.path, self.target.path)
        self.assertIn("Switched to", said)
        self.assertEqual(plays(self.target.path), plays(self.file))
        connection = sqlite3.connect(self.target.path)
        self.assertEqual(connection.execute("SELECT COUNT(*) FROM plays WHERE score = 777777").fetchone()[0], 1)
        connection.close()
        # Recorded: the next start opens it with no copy.
        self.assertEqual(switch.in_use(self.data)["address"], self.target.path)
        again, said = switch.at_start(self.data, self.settings, copy=lambda *a, **k: self.fail("copied twice"))
        self.assertEqual((again.path, said), (self.target.path, None))

    def test_a_final_copy_that_fails_starts_on_the_file_and_keeps_why(self):
        # SWITCH-02
        # The target holds openDMT3's data already, and the owner never ticked Replace.
        name = backups.make(self.file, self.data)
        dbcopy.copy(backups.path_of(self.data, name), self.target)
        self.add_play(123456)
        opened, said = switch.at_start(self.data, self.settings)
        self.assertEqual(opened.path, self.file)
        self.assertIn("Not switched", said)
        missed = switch.failed(self.data)
        self.assertEqual(missed["to"], self.target.path)
        self.assertIn("holds openDMT3's data already", missed["why"])
        # Its code and the rows there kept for the Server tab's words, and the address as a command takes it.
        there = dbcopy.holds(self.target)["rows"]
        self.assertEqual((missed["code"], missed["values"]), ("holds_data", {"rows": there}))
        self.assertEqual(missed["url"], self.target.path)
        self.assertEqual(switch.in_use(self.data)["address"], self.file)
        # Replace ticked for this target (the page's dry run with Replace): the next start switches, the play in.
        switch.allow_replace(self.data, self.target)
        opened, said = switch.at_start(self.data, self.settings)
        self.assertEqual(opened.path, self.target.path)
        self.assertEqual(plays(self.target.path), plays(self.file))
        self.assertIsNone(switch.failed(self.data))

    def test_a_copy_that_breaks_in_the_middle_leaves_the_target_empty_and_the_file_served(self):
        # SWITCH-03
        def broken(backup, config, replace=False):
            raise sqlite3.OperationalError("disk I/O error (made up)")
        opened, said = switch.at_start(self.data, self.settings, copy=broken)
        self.assertEqual(opened.path, self.file)
        self.assertIn("disk I/O error", switch.failed(self.data)["why"])
        # A failure of no refusal's has no code: the page says the log has why.
        self.assertNotIn("code", switch.failed(self.data))

    def test_a_target_that_does_not_answer_or_refuses_keeps_its_code_for_the_page(self):
        # SWITCH-12
        def gone(backup, config, replace=False):
            raise db_errors.Gone("connection refused (made up)", code="08001", dialect="postgresql")
        switch.at_start(self.data, self.settings, copy=gone)
        self.assertEqual((switch.failed(self.data)["code"], switch.failed(self.data)["values"]), ("gone", {}))

        def refused(backup, config, replace=False):
            raise db_errors.Refused("the database n does not exist (made up)", code="not_made", dialect="postgresql",
                                    values={"name": "n", "user": "u", "command": "CREATE DATABASE n;"})
        switch.at_start(self.data, self.settings, copy=refused)
        missed = switch.failed(self.data)
        self.assertEqual((missed["code"], missed["values"]["command"]), ("not_made", "CREATE DATABASE n;"))

    def test_a_file_of_an_older_version_is_moved_at_the_first_start(self):
        # SWITCH-14: a server of an older openDMT3 updated and given a database server in one go: the file is not at
        # this version yet, as nothing of this version has served from it. Moved by that first start (before: refused,
        # "the backup is of version ...", and the server ran on the file), the file itself left as it was.
        self.age()
        opened, said = switch.at_start(self.data, self.settings)
        self.assertEqual(opened.path, self.target.path, said)
        self.assertEqual(plays(self.target.path), 9)
        self.assertEqual(self.version(self.file), db.VERSION - 1)
        self.assertEqual(self.version(self.target.path), db.VERSION)
        # The backup kept is the file as it was, and nothing of the copy brought up to date is left beside it.
        [kept] = os.listdir(backups.folder(self.data))
        self.assertEqual(self.version(os.path.join(backups.folder(self.data), kept)), db.VERSION - 1)

    def test_the_try_takes_a_file_of_an_older_version_too(self):
        # SWITCH-14: --copy-database before the first start of this version.
        self.age()
        tried = switch.try_copy(self.data, self.target)
        self.assertEqual((tried["dry_run"], dbcopy.holds(self.target)["rows"]), (True, 0))

    def test_starts_that_do_not_switch_keep_the_owners_backups(self):
        # SWITCH-15: a server started again and again while its new database refuses the data: each start's own backup
        # goes with its failure (before, the seventh had pushed every backup the owner had made out of the list).
        mine = [backups.make(self.file, self.data, now=1762560000 + n) for n in range(backups.KEEP)]

        def refused(backup, config, replace=False):
            raise db_errors.Refused("permission denied (made up)", dialect="postgresql")
        for _ in range(3):
            switch.at_start(self.data, self.settings, copy=refused)
        self.assertEqual(sorted(os.listdir(backups.folder(self.data))), sorted(mine))
        # The switch made: its backup kept, the list as long as ever.
        switch.at_start(self.data, self.settings)
        self.assertEqual(len(backups.all_backups(self.data)), backups.KEEP)

    def version(self, path):
        connection = sqlite3.connect(path)
        try:
            return connection.execute("PRAGMA user_version").fetchone()[0]
        finally:
            connection.close()

    def age(self):
        """The data folder's file as the openDMT3 before the last step of the schema left it: the same rows, in the
        tables of that version."""
        new = self.file + ".new"
        os.rename(self.file, new)
        with mock.patch.object(db, "STEPS", db.STEPS[:-1]), mock.patch.object(db, "VERSION", db.VERSION - 1):
            db.connect(self.file).close()
        connection = sqlite3.connect(self.file)
        try:
            connection.execute("ATTACH ? AS new", (new,))
            for (table,) in connection.execute("SELECT name FROM main.sqlite_master WHERE type = 'table' AND name NOT LIKE"
                                               " 'sqlite_%'").fetchall():
                # The columns that version has, of the same rows.
                columns = ", ".join(r[1] for r in connection.execute("PRAGMA main.table_info(%s)" % table))
                connection.execute("DELETE FROM main.%s" % table)
                connection.execute("INSERT INTO main.%s (%s) SELECT %s FROM new.%s" % (table, columns, columns, table))
            connection.commit()
        finally:
            connection.close()
        os.remove(new)
        self.assertEqual(self.version(self.file), db.VERSION - 1)

    def test_a_server_database_reached_another_way_is_the_same_one(self):
        # SWITCH-17: the server serves from a database server and its owner changes how it is reached (the encryption,
        # the connections kept, the account, the password given apart): the same data, opened with nothing copied.
        # Before, the start took any of them for another database and refused to run.
        switch.record(self.data, dbconfig.parse("postgresql://dj@db/odt3", password="made-up"))
        for address, password in (("postgresql://dj@db/odt3", "another"), ("postgresql://dj@db/odt3", None),
                                  ("postgresql://dj@db/odt3?tls=verify", "made-up"),
                                  ("postgresql://dj@db/odt3?pool=20", "made-up"),
                                  ("postgresql://admin@DB:5432/odt3", "made-up")):
            with self.subTest(address=address, password=bool(password)):
                self.target = dbconfig.parse(address, password=password)
                opened, said = switch.at_start(self.data, self.settings, copy=lambda *a, **k: self.fail("copied"))
                self.assertEqual((opened, said), (self.target, None))
                # Nothing to wait for before it either, and no switch said by --database-state.
                self.assertIsNone(switch.moves(self.data, self.settings))
                self.assertFalse(switch.state(self.data, self.settings)["switches"])

    def test_a_first_start_on_a_database_named_by_mistake_is_left_for_the_right_one(self):
        # SWITCH-19: the last run served from an empty database (its name mistyped, say) and the settings name another
        # empty one: the server starts anew there, with nothing said. Before, it was refused as if the players were in
        # the first. One that does not answer, or not to the password of now, may hold some: refused.
        from opendmt3.server.db import errors as db_errors
        switch.record(self.data, dbconfig.parse("postgresql://dj@db/odt", password="made-up"))
        self.target = dbconfig.parse("postgresql://dj@db/odt3", password="made-up")
        asked = []
        with mock.patch.object(dbcopy, "holds", lambda config: asked.append((config.name, config.password)) or
                               {"rows": 0}):
            self.assertEqual(switch.at_start(self.data, self.settings), (self.target, None))
        self.assertEqual(asked, [("odt3", "made-up"), ("odt", "made-up")])

        def holds(config):
            if config.name == "odt":
                raise db_errors.Refused("password authentication failed")
            return {"rows": 0}
        with mock.patch.object(dbcopy, "holds", holds), self.assertRaises(switch.SwitchError):
            switch.at_start(self.data, self.settings)

    def test_a_switch_from_a_server_database_is_the_owners_move(self):
        # SWITCH-04: the last run served from a database server, the settings name another: one that holds openDMT3's
        # data is served from (the owner moved it there, or its name changed), an empty one refused, and SQLite's file,
        # each saying the way on in the terminal's language.
        switch.record(self.data, dbconfig.parse("postgresql://dj@db/odt3", password="made-up"))
        self.target = dbconfig.parse("postgresql://dj@db.example/odt3", password="made-up")
        self.assertEqual(switch.moves(self.data, self.settings), self.target)
        with mock.patch.object(dbcopy, "holds", lambda config: {"version": db.VERSION, "rows": 12, "tables": {}}), \
                self.assertLogs("opendmt3.server", "INFO"):
            opened, said = switch.at_start(self.data, self.settings, copy=lambda *a, **k: self.fail("copied"))
        self.assertEqual((opened, said), (self.target, "Serves from postgresql://dj@db.example:5432/odt3 now, which "
                                                       "holds 12 rows (the last run: postgresql://dj@db:5432/odt3)."))
        with mock.patch.object(dbcopy, "holds", lambda config: {"rows": 12 if config.host == "db" else 0}), \
                self.assertRaises(switch.SwitchError) as refused:
            switch.at_start(self.data, self.settings)
        self.assertIn("postgresql://dj@db.example:5432/odt3, which the settings now name, has none",
                      str(refused.exception))
        self.assertIn("remove database.json from the data folder", str(refused.exception))
        self.assertIn("데이터를 먼저 옮기세요", errors.say(refused.exception, "ko"))
        self.target = dbconfig.Config("sqlite", path=self.file)
        self.assertIsNone(switch.moves(self.data, self.settings))
        with self.assertRaises(switch.SwitchError) as refused:
            switch.at_start(self.data, self.settings)
        self.assertIn("set the database back", str(refused.exception))
        self.assertIn("데이터베이스 설정을 되돌리세요", errors.say(refused.exception, "ko"))
        # The English a program reads and the words a person reads are the same sentence.
        self.assertEqual(errors.say(refused.exception, "en").lower().rstrip("."), str(refused.exception).lower())

    def test_a_replace_ticked_holds_for_the_database_however_it_is_reached(self):
        # SWITCH-18: Replace ticked in the Copy, the start's settings reaching the same database with more connections.
        switch.allow_replace(self.data, dbconfig.parse("postgresql://dj@db/odt3", password="made-up"))
        self.assertTrue(switch._replace_allowed(self.data, dbconfig.parse("postgresql://dj@db/odt3?pool=20")))
        self.assertFalse(switch._replace_allowed(self.data, dbconfig.parse("postgresql://dj@db/other")))
        self.assertFalse(switch._replace_allowed(self.data, self.target))

    def test_a_new_data_folder_opens_what_the_settings_name_with_no_copy(self):
        empty = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, empty)
        opened, said = switch.at_start(empty, st.Settings(empty, argv=(), environ={}),
                                       copy=lambda *a, **k: self.fail("nothing to copy"))
        self.assertEqual((opened.path, said), (self.target.path, None))


class StartTest(unittest.TestCase):
    """The server's start with its database settings."""

    def test_a_start_opens_what_its_settings_name_and_keeps_it_for_the_server_tab(self):
        from opendmt3.server import __main__ as main
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data)
        # A new data folder: the server's database the settings name, no copy (there is no file to copy).
        settings = st.Settings(data, argv=(), environ={"OPENDMT3_DB_KIND": "postgresql", "OPENDMT3_DB_HOST": "db",
                                                       "OPENDMT3_DB_NAME": "n", "OPENDMT3_DB_USER": "u"})
        opened, said = main.open_database_for(data, settings)
        self.assertEqual((opened.kind, opened.host, said), ("postgresql", "db", None))
        self.assertIs(settings.opened, opened)
        # The file alone by default, and what the start opened kept for the Server tab.
        settings = st.Settings(data, argv=(), environ={})
        opened, said = main.open_database_for(data, settings)
        self.assertEqual((opened.kind, opened.path, said), ("sqlite", switch.sqlite_file(data), None))
        self.assertIs(settings.opened, opened)

    def test_settings_that_make_no_database_refuse_the_start_in_one_line(self):
        # SWITCH-10: a server's kind from the environment without its host, as a deployment can leave it.
        import contextlib
        import io
        from opendmt3.server import __main__ as main
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"OPENDMT3_DB_KIND": "postgresql"}), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = main.main(["--data", data, "--port", "0", "--web-port", "0", "--admin-port", "0",
                              "--ops-port", "0"])
        self.assertEqual(code, 2)
        self.assertEqual(err.getvalue().strip().splitlines()[-1], "refused: a postgresql database needs its host")
        self.assertNotIn("Traceback", err.getvalue())


class StartWaitTest(unittest.TestCase):
    """DB-21: a start whose database server does not answer yet (started beside it, still making its files)."""

    def test_a_server_not_answering_yet_is_waited_for_and_anything_else_said_at_once(self):
        import asyncio
        from opendmt3.server import __main__ as server
        given = dbconfig.Config("postgresql", host="db", name="odt3", user="dj")
        now, slept, tries = [0.0], [], []

        async def sleep(seconds):
            # The test's own clock moves: nothing really waits.
            slept.append(seconds)
            now[0] += seconds

        def opening(config, made_by=None):
            tries.append(1)
            if len(tries) < 4:
                raise db_errors.Gone("connection refused", dialect="postgresql")
            return "opened"
        with mock.patch.object(server.db, "open_database", opening), \
                self.assertLogs("opendmt3.server", "INFO") as logged:
            found = asyncio.run(server.open_waiting(given, wait=90, clock=lambda: now[0], sleep=sleep))
        # Asked again every 2 s until it answers, the wait said once (the address, never a password).
        self.assertEqual((found, len(tries), slept), ("opened", 4, [2.0, 2.0, 2.0]))
        said = [line for line in logged.output if "does not answer yet" in line]
        self.assertEqual(len(said), 1)
        self.assertIn("postgresql://dj@db:5432/odt3", said[0])

        def never(config, made_by=None):
            raise db_errors.Gone("connection refused", dialect="postgresql")
        now[0] = 0.0
        with mock.patch.object(server.db, "open_database", never), self.assertLogs("opendmt3.server", "INFO"), \
                self.assertRaises(db_errors.Gone):
            # Past the wait: its own refusal, which main() says in one line.
            asyncio.run(server.open_waiting(given, wait=10, clock=lambda: now[0], sleep=sleep))

        def refused(config, made_by=None):
            raise db_errors.Refused("password authentication failed", code="28P01", dialect="postgresql")
        del slept[:]
        with mock.patch.object(server.db, "open_database", refused), self.assertRaises(db_errors.Refused):
            # A wrong password, a right missing: said at once, never waited for.
            asyncio.run(server.open_waiting(given, wait=90, clock=lambda: now[0], sleep=sleep))
        self.assertEqual(slept, [])

    def test_a_start_that_moves_the_data_waits_for_the_new_server_too(self):
        # SWITCH-16: the data on the SQLite file, the settings naming a database server started beside this start: it is
        # waited for as by a new data folder's first start, asked without changing anything there (before, the start
        # gave the move up at once and served from the file). Never answering, or refusing: the switch says it.
        import asyncio
        from opendmt3.server import __main__ as server
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data)
        now, tries = [0.0], []

        async def sleep(seconds):
            now[0] += seconds

        def holds(config):
            tries.append(config.kind)
            if len(tries) < 4:
                raise db_errors.Gone("connection refused", dialect="postgresql")
            return {"version": None, "rows": 0, "tables": {}}
        named = {"OPENDMT3_DATABASE": "postgresql://dj@db/odt3"}

        def wait(settings):
            return asyncio.run(server.answers_for_the_move(data, settings, clock=lambda: now[0], sleep=sleep))
        with mock.patch.object(dbcopy, "holds", holds):
            # A new data folder has nothing to move: its own start waits (open_waiting), not this.
            self.assertTrue(wait(st.Settings(data, argv=(), environ=named)))
            self.assertEqual(tries, [])
            switch.record(data, dbconfig.Config("sqlite", path=switch.sqlite_file(data)))
            # SQLite as before: nothing asked.
            self.assertTrue(wait(st.Settings(data, argv=(), environ={})))
            self.assertEqual(tries, [])
            with self.assertLogs("opendmt3.server", "INFO") as logged:
                self.assertTrue(wait(st.Settings(data, argv=(), environ=named)))
            self.assertEqual((tries, now[0]), (["postgresql"] * 4, 6.0))
            self.assertEqual(len([line for line in logged.output if "does not answer yet" in line]), 1)

        def never(config):
            raise db_errors.Gone("connection refused", dialect="postgresql")

        def refused(config):
            raise db_errors.Refused("password authentication failed", dialect="postgresql")
        with mock.patch.object(dbcopy, "holds", never), self.assertLogs("opendmt3.server", "INFO"):
            self.assertTrue(wait(st.Settings(data, argv=(), environ=named)))
        self.assertGreaterEqual(now[0], server.DATABASE_START_WAIT)
        now[0] = 0.0
        with mock.patch.object(dbcopy, "holds", refused):
            self.assertTrue(wait(st.Settings(data, argv=(), environ=named)))
        self.assertEqual(now[0], 0.0)

    @unittest.skipIf(os.name == "nt", "Windows sends no SIGTERM: its package stops the server its own way")
    def test_the_systems_stop_ends_the_wait_at_once(self):
        # DB-23: SIGTERM while the start waits for a database server that does not answer yet (a first start beside
        # its database's container, stopped by docker compose down before the database came up): the wait ends at
        # once, exit 0, one line saying what it waited for. Before, nothing took the signal until the site listened:
        # a container's first process ignored it and was killed 10 s (Docker) or 30 s (Kubernetes) later.
        import importlib.util
        import signal
        import subprocess
        import sys
        import time
        from tests.ports import free_port
        # A server backend whose driver this Python has, at a port nothing listens on: refused, so waited for.
        kind = next((name for name, module in (("mysql", "pymysql"), ("postgresql", "pg8000"))
                     if importlib.util.find_spec(module) is not None), None)
        if kind is None:
            self.skipTest("needs PyMySQL or pg8000")
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data, True)
        log = os.path.join(data, "server.log")

        def said():
            # What the server has written so far.
            with open(log, encoding="utf-8", errors="replace") as f:
                return f.read()
        # The repository's top (this file is in tests/server/), for the server's package; a made-up password.
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        env = dict(os.environ, PYTHONPATH=root, OPENDMT3_DB_PASSWORD="made-up1")
        address = "%s://dj@127.0.0.1:%d/odt3" % (kind, free_port())
        with open(log, "wb") as out:
            server = subprocess.Popen([sys.executable, "-m", "opendmt3.server", "--data", data, "--port",
                                       str(free_port()), "--web-port", str(free_port()), "--admin-port", "0",
                                       "--ops-port", "0", "--database", address],
                                      env=env, stdout=out, stderr=subprocess.STDOUT)
        try:
            # Up to 60 s for the wait to begin (a busy runner), said once in the log.
            for _ in range(1200):
                if "does not answer yet" in said() or server.poll() is not None:
                    break
                time.sleep(0.05)
            self.assertIn("does not answer yet", said())
            server.send_signal(signal.SIGTERM)
            # Far less than the wait's 90 s: a server that went on waiting fails here.
            server.wait(timeout=60)
        finally:
            if server.poll() is None:
                # Still running: ended, so the test's run never keeps it.
                server.kill()
                server.wait()
        self.assertEqual(server.returncode, 0, said())
        self.assertEqual(said().count("stopping: asked by the system (SIGTERM) while waiting for the database "
                                      "server at %s" % address), 1, said())
        self.assertNotIn("Traceback", said())


class CommandTest(unittest.TestCase):
    """The command-line twin: --copy-database URL [--replace] as the page's dry run (its counts and words), and
    --database-state."""

    def setUp(self):
        self.data = tempfile.mkdtemp()
        seed(switch.sqlite_file(self.data))
        self.target = os.path.join(self.data, "elsewhere", "openDMT3.sqlite")

    def tearDown(self):
        shutil.rmtree(self.data)

    def run_main(self, *words):
        import contextlib
        import io
        from opendmt3.server import __main__ as main
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = main.main(["--data", self.data] + list(words))
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def test_copy_database_is_the_pages_dry_run_with_its_counts_and_words(self):
        # SWITCH-05
        from opendmt3.server.web import strings
        code, out, err = self.run_main("--copy-database", "sqlite:///" + self.target)
        self.assertEqual(code, 0, err)
        rows = dbcopy.holds(dbconfig.Config("sqlite", path=self.target))
        self.assertEqual(rows["rows"], 0)
        first = out.splitlines()[0]
        self.assertTrue(first.startswith("The copy works: "), out)
        # The page's own line, word for word.
        total = int(first.split(": ", 1)[1].split(" rows", 1)[0].replace(",", ""))
        self.assertEqual(first, strings.words("en")("job.done.copy_database", rows=total,
                                                    target=dbconfig.Config("sqlite", path=self.target).shown()))
        self.assertIn("accounts", out)
        self.assertIn("backed up as", out)

    def test_a_target_holding_data_is_refused_with_its_rows_until_replace(self):
        # SWITCH-06
        target = dbconfig.Config("sqlite", path=self.target)
        name = backups.make(switch.sqlite_file(self.data), self.data)
        dbcopy.copy(backups.path_of(self.data, name), target)
        code, out, err = self.run_main("--copy-database", "sqlite:///" + self.target)
        self.assertEqual(code, 2)
        self.assertIn("refused: the target holds openDMT3's data already", err)
        self.assertIn("rows there", err)
        code, out, err = self.run_main("--copy-database", "sqlite:///" + self.target, "--replace")
        self.assertEqual(code, 0, err)
        self.assertIn("the switch may replace what", out)
        code, out, err = self.run_main("--database-state")
        self.assertEqual(code, 0, err)
        self.assertIn("replace allowed for: %s" % self.target, out)

    def test_database_state_says_where_it_serves_from_and_what_the_next_start_does(self):
        # SWITCH-07
        code, out, err = self.run_main("--database-state")
        self.assertEqual(code, 0, err)
        self.assertIn("serves from: sqlite %s" % switch.sqlite_file(self.data), out)
        self.assertIn("switches:    no", out)
        switch._write(self.data, switch.FAILED, {"to": "postgresql://u@db:5432/n", "why": "it did not answer",
                                                 "at": 1})
        with mock.patch.object(switch.settings_mod, "database_config",
                               lambda settings: dbconfig.Config("postgresql", host="db", name="n", user="u")):
            code, out, err = self.run_main("--database-state")
        self.assertIn("next start:  postgresql postgresql://u@db:5432/n", out)
        self.assertIn("switches:    yes, copying the data first", out)
        self.assertIn("The last start did not switch to postgresql://u@db:5432/n: it did not answer", out)

    def test_the_database_commands_speak_the_terminals_language(self):
        # SWITCH-13: on a system shown in Korean, --database-state and --copy-database say their lines in Korean, as
        # every other command of the server does (terminal_words.py), and the site's words they borrow too.
        # Shown in Korean as this system says it (Windows' display language there, the locale elsewhere).
        with korean_system():
            code, out, err = self.run_main("--database-state")
            self.assertEqual(code, 0, err)
            self.assertIn("지금 쓰는 데이터베이스: sqlite %s" % switch.sqlite_file(self.data), out)
            self.assertIn("전환:  아니요", out)
            code, out, err = self.run_main("--copy-database", "sqlite:///" + self.target)
        self.assertEqual(code, 0, err)
        # The page's own words for the try of the copy (job.done.copy_database), then its backup's line.
        self.assertIn("복사가 됩니다: ", out)
        self.assertIn("백업했습니다: ", out)
        self.assertNotIn("backed up as", out)

    def test_replace_alone_and_an_address_that_cannot_be_read_are_refused(self):
        code, out, err = self.run_main("--replace")
        self.assertEqual(code, 2)
        self.assertIn("--replace goes with --copy-database", err)
        code, out, err = self.run_main("--copy-database", "ftp://nowhere")
        self.assertEqual(code, 2)
        self.assertTrue(err.startswith("refused: "), err)


if __name__ == "__main__":
    unittest.main()
