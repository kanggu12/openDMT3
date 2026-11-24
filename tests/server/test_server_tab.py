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
from tests.server.test_api import ApiBase
from tests.server.test_web import WEB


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


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class SettingsCallsTest(ApiBase):
    """GET, PATCH /api/v1/server/settings and POST .../test as the page's twin: kept, refused or fixed as the model
    says, a secret never in an answer or in the change log."""

    def setUp(self):
        super().setUp()
        self.admin()
        self.boss = self.token("BOSS")
        # The run's settings: none given on the command line, one in the environment (the deployment's).
        self.site.settings = st.Settings(self.tmp, argv=(), environ={"OPENDMT3_WEB_PORT": "4800"})

    def test_a_change_is_kept_refused_or_fixed_and_a_secret_never_said(self):
        # SET-08
        r = self.call("PATCH", "/api/v1/server/settings", self.boss,
                      json={"changes": {"database.pool": 12, "metrics.token": "Tok-Secret-9"}})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["waiting"], ["database.pool", "metrics.token"])
        self.assertTrue(r.json()["restart"])
        found = self.call("GET", "/api/v1/server/settings", self.boss)
        self.assertNotIn("Tok-Secret-9", found.text)
        token = [v for v in found.json()["groups"]["metrics"] if v["key"] == "metrics.token"][0]
        self.assertEqual(token["next_start"], {"set": True})
        fixed = self.call("PATCH", "/api/v1/server/settings", self.boss, json={"changes": {"site.port": 4900}})
        self.assertEqual((fixed.status_code, fixed.json()["error"]["code"]), (409, "fixed"))
        self.assertIn("OPENDMT3_WEB_PORT", fixed.json()["error"]["message"])
        refused = self.call("PATCH", "/api/v1/server/settings", self.boss, json={"changes": {"game.port": 99999}})
        self.assertEqual((refused.status_code, refused.json()["error"]["code"]), (400, "refused"))
        self.assertEqual(self.call("PATCH", "/api/v1/server/settings", self.boss, json={}).status_code, 400)
        # The change log names the keys, never a value.
        logged = " ".join(self.changes())
        self.assertIn("changed the settings database.pool, metrics.token", logged)
        self.assertNotIn("Tok-Secret-9", logged)
        # Without an admin's token, nothing.
        self.assertEqual(self.call("GET", "/api/v1/server/settings").status_code, 401)

    def test_a_test_says_a_server_that_does_not_answer_in_words(self):
        r = self.call("POST", "/api/v1/server/settings/test", self.boss,
                      json={"database": {"kind": "mysql", "host": "127.0.0.1", "port": 9, "name": "n", "user": "u",
                                         "password": "Pw-Secret-8"}})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertFalse(r.json()["ok"])
        self.assertIn(r.json()["error"], ("gone", "unsupported"))
        self.assertNotIn("Pw-Secret-8", r.text)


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
