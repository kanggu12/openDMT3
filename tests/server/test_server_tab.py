"""SET: the Server tab's settings part as the page and the API read it: the database as it runs without its password, a
change kept for the next start, and a database server tried with the settings a change would keep (on the servers
OPENDMT3_TEST_POSTGRESQL, OPENDMT3_TEST_MYSQL and OPENDMT3_TEST_MARIADB name; skipped without them)."""

import json
import os
import shutil
import tempfile
import unittest

from opendmt3.server import settings as st
from opendmt3.server.db import config as dbconfig
from opendmt3.server.web import server_tab


class FakeSite:
    def __init__(self, data, environ=None):
        self.data_dir = data
        self.settings = st.Settings(data, argv=(), environ=environ or {})


class ServerTabTest(unittest.TestCase):
    def setUp(self):
        self.data = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.data)

    def test_the_database_shows_as_it_runs_and_a_change_waits_for_the_next_start(self):
        site = FakeSite(self.data)
        found = server_tab.model(site)
        self.assertEqual(found["database"]["kind"], "sqlite")
        self.assertEqual(found["database"]["path"], os.path.join(os.path.abspath(self.data), "openDMT3.sqlite"))
        self.assertEqual(server_tab.change(site, {"database.kind": "postgresql", "database.password": "Pw-1"}),
                         ["database.kind", "database.password"])
        found = server_tab.model(site)
        self.assertTrue(found["restart"])
        self.assertNotIn("Pw-1", json.dumps(found))
        # The next start runs with them.
        server = FakeSite(self.data, environ={"OPENDMT3_DB_HOST": "db.example", "OPENDMT3_DB_NAME": "n",
                                              "OPENDMT3_DB_USER": "u"})
        database = server_tab.model(server)["database"]
        self.assertEqual((database["kind"], database["password"]), ("postgresql", {"set": True}))
        self.assertNotIn("Pw-1", json.dumps(database))

    def test_a_test_of_sqlite_or_of_an_unknown_field_is_refused_in_words(self):
        site = FakeSite(self.data)
        self.assertEqual(server_tab.test_database(site, {})["error"], "refused")
        self.assertEqual(server_tab.test_database(site, {"kind": "mysql", "colour": "blue"})["error"], "refused")


class ServerTestOnServersTest(unittest.TestCase):
    """The Test of each server named in the environment: it signs in, answers, takes a table; a wrong password is
    refused in the server's words and none of it is the password."""

    def test_each_named_server_answers_and_a_wrong_password_is_refused(self):
        named = {kind: os.environ.get(var) for kind, var in (("postgresql", "OPENDMT3_TEST_POSTGRESQL"),
                                                             ("mysql", "OPENDMT3_TEST_MYSQL"),
                                                             ("mariadb", "OPENDMT3_TEST_MARIADB"))}
        if not any(named.values()):
            self.skipTest("no OPENDMT3_TEST_POSTGRESQL, _MYSQL or _MARIADB: no server to try (tests/e2e/db/run.sh)")
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data)
        site = FakeSite(data)
        for kind, url in named.items():
            if not url:
                continue
            with self.subTest(kind=kind):
                config = dbconfig.parse(url)
                fields = {"kind": kind, "host": config.host, "port": config.port, "name": config.name or "odt3",
                          "user": config.user, "password": config.password}
                found = server_tab.test_database(site, fields)
                self.assertTrue(found["ok"], found)
                self.assertTrue(found["tables"])
                wrong = server_tab.test_database(site, dict(fields, password="Not-The-One-77"))
                self.assertEqual(wrong["ok"], False)
                self.assertEqual(wrong["error"], "refused")
                self.assertNotIn("Not-The-One-77", json.dumps(wrong))
                self.assertNotIn(config.password or "\x00", json.dumps(found))


if __name__ == "__main__":
    unittest.main()
