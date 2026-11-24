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

from opendmt3.server import db, settings as st, switch
from opendmt3.server.db import config as dbconfig, copy as dbcopy
from opendmt3.server.services import backups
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

    def test_a_switch_from_a_server_database_is_refused(self):
        # SWITCH-04
        switch.record(self.data, dbconfig.Config("postgresql", host="db", name="n", user="u"))
        with self.assertRaises(switch.SwitchError):
            switch.at_start(self.data, self.settings)

    def test_a_new_data_folder_opens_what_the_settings_name_with_no_copy(self):
        empty = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, empty)
        opened, said = switch.at_start(empty, st.Settings(empty, argv=(), environ={}),
                                       copy=lambda *a, **k: self.fail("nothing to copy"))
        self.assertEqual((opened.path, said), (self.target.path, None))


class StartTest(unittest.TestCase):
    """The server's start with its database settings."""

    def test_a_server_database_is_not_switched_to_before_this_build_serves_from_one(self):
        from opendmt3.server import __main__ as main
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data)
        settings = st.Settings(data, argv=(), environ={"OPENDMT3_DB_KIND": "postgresql", "OPENDMT3_DB_HOST": "db",
                                                       "OPENDMT3_DB_NAME": "n", "OPENDMT3_DB_USER": "u"})
        with self.assertRaises(switch.SwitchError):
            main.open_database_for(data, settings)
        # The file alone by default, and what the start opened kept for the Server tab.
        settings = st.Settings(data, argv=(), environ={})
        opened, said = main.open_database_for(data, settings)
        self.assertEqual((opened.kind, opened.path, said), ("sqlite", switch.sqlite_file(data), None))
        self.assertIs(settings.opened, opened)


if __name__ == "__main__":
    unittest.main()
