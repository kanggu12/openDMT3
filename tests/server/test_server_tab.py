"""SET: the Server tab's settings part as the page and the API read it: the database as it runs without its password, a
change kept for the next start, and a database server tried with the settings a change would keep (on the servers
OPENDMT3_TEST_POSTGRESQL, OPENDMT3_TEST_MYSQL and OPENDMT3_TEST_MARIADB name; skipped without them)."""

import json
import os
import re
import shutil
import tempfile
import unittest

from opendmt3.server import settings as st
from opendmt3.server.db import config as dbconfig
from opendmt3.server.web import server_tab, strings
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
        self.assertEqual(server_tab.change(site, {"database.kind": "postgresql", "database.host": "db.example",
                                                  "database.name": "n", "database.user": "u",
                                                  "database.password": "Pw-1"}),
                         ["database.host", "database.kind", "database.name", "database.password", "database.user"])
        found = server_tab.model(site)
        self.assertTrue(found["restart"])
        self.assertNotIn("Pw-1", json.dumps(found))
        # The next start runs with them.
        server = FakeSite(self.data)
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


class PageHelpers:
    """The Server tab's page as a browser asks it: the run's settings, a page, a form posted with its token, the
    fields a page shows, the database sheet's form; an admin signed in on a run with nothing set."""

    def setUp(self):
        super().setUp()
        self.admin()
        self.run_with({})

    def run_with(self, environ, argv=()):
        """The run's settings as the server's start reads them (its command line and environment)."""
        self.site.settings = st.Settings(self.tmp, argv=argv, environ=environ)

    def page(self, path="/admin/server"):
        return self.client.get(path).text

    def post(self, data):
        return self.client.post("/admin/server", data=dict(data, csrf=self.form_token(self.client, "/admin/server")))

    def fields(self, page):
        """The fields a page shows (a hidden one is none: the form's token, a key's own value)."""
        return re.findall(r'<input (?![^>]*type="hidden")[^>]*name="([^"]+)"', page)

    def database(self, **given):
        """The database sheet's form as a browser sends it, every field by its setting's key."""
        sent = {"database.kind": "sqlite", "database.host": "", "database.port": "", "database.name": "",
                "database.user": "", "database.password": "", "database.tls": "prefer", "database.tls_ca": "",
                "database.tls_cert": "", "database.tls_key": "", "database.pool": "10", "database.pool_wait": "5",
                "database.connect_timeout": "10"}
        sent.update({"database." + key: value for key, value in given.items()})
        return sent


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class ServerTabPageTest(PageHelpers, ApiBase):
    """The Server tab's settings part as an admin sees it, in each state the pictures show: SQLite by default, a
    server database the environment sets (its variables, no Change), a change kept for the next start (the line that
    says so, the row's next start, Copy), a Test that failed (its line on the sheet, what was typed kept but the
    password); and the forms' rules (the token, a refusal on the sheet, a fixed value never changed)."""

    def test_sqlite_by_default_reads_as_facts_with_lamps_and_no_field(self):
        # SET-09
        page = self.page()
        self.assertIn("<strong>SQLite</strong> in the file %s" % os.path.join(os.path.abspath(self.tmp),
                                                                              "openDMT3.sqlite"), page)
        # The file answers: its lamp lit; no backup yet, said as a fact.
        self.assertRegex(page, r'<i class="dot on" aria-hidden="true"></i><span><strong>SQLite</strong>')
        self.assertIn("No backup yet", page)
        self.assertIn('href="/admin/server?edit=database#sheet">Change</a>', page)
        # No Test for a file, no Copy while the next start opens the same database, no line of what waits.
        self.assertNotIn('value="settings_test_kept"', page)
        self.assertNotIn("Copy the data", page)
        self.assertNotIn("settings-look", page)
        for words in ("Game", "Site and API", "Admin pages", "Operations"):
            self.assertIn('<p class="row-label">%s</p>' % words, page)
        self.assertIn("<code>127.0.0.1:4725</code> <span class=\"reach\">", page)
        self.assertIn("<code>127.0.0.1:4729</code>", page)
        self.assertIn("<strong>Metrics</strong> Off", page)
        self.assertIn('value="settings_metrics">Turn on</button>', page)
        self.assertIn('href="/admin/server?edit=listeners#sheet">Change the ports</a>', page)
        # At first sight, no field at all: only what the admin asks to change opens one.
        self.assertEqual(self.fields(page), [])
        # The metrics on: their address on one listener's; on every address (a container's 0.0.0.0) the port and the
        # path, no address to visit that is none.
        self.run_with({"OPENDMT3_METRICS": "1"})
        self.assertIn("<strong>Metrics</strong> On at http://127.0.0.1:4729/metrics", self.page())
        self.run_with({"OPENDMT3_METRICS": "1", "OPENDMT3_OPS_HOST": "0.0.0.0"})
        self.assertIn("<strong>Metrics</strong> On at /metrics of port 4729", self.page())
        # A sheet open, no other key on the page: the database's sheet hides the ports' and the metrics' keys.
        self.run_with({})
        sheet = self.page("/admin/server?edit=database")
        for key in ('value="settings_metrics"', "edit=listeners", "edit=trust", "edit=copy"):
            self.assertNotIn(key, sheet)
        # The sheet is a card of its own under the pair (after both groups), titled by what opened it, the row that
        # opened it marked; on one column it follows that row's card (of-where).
        self.assertRegex(sheet, r'<div class="row acts open" id="database">')
        self.assertLess(sheet.index('id="serves"'), sheet.index('<div class="setting-slot of-where" id="sheet">'))
        self.assertIn("<h3>Change the database</h3>", sheet)
        self.assertIn('<form method="post" action="/admin/server#sheet" class="form setting-form database-sheet">',
                      sheet)
        ports = self.page("/admin/server?edit=listeners")
        self.assertIn('<div class="setting-slot of-serves" id="sheet">', ports)
        self.assertIn("<h3>Change the ports</h3>", ports)
        self.assertEqual(ports.count('<div class="row open">'), 3)
        # Korean, the same rows.
        self.client.get("/lang/ko")
        page = self.page()
        self.assertIn("데이터가 있는 곳", page)
        self.assertIn("<strong>SQLite</strong> 파일 ", page)

    def test_each_change_opens_only_its_few_fields_the_rest_folded_with_its_values_said(self):
        # SET-17
        sheet = self.page("/admin/server?edit=database")
        # The kind, then the server's five; More folded, its line saying TLS, the connections and the waits.
        self.assertEqual(self.fields(sheet)[:6], ["database.kind"] * 4 + ["database.host", "database.port"])
        self.assertEqual(self.fields(sheet)[6:9], ["database.name", "database.user", "database.password"])
        self.assertRegex(sheet, r'<details class="sheet-more server-only">\s*<summary>')
        self.assertIn("TLS when the server offers it, the system&#39;s authorities, no client certificate, 10 "
                      "connections, 5 s to wait for one, 10 s for the server", sheet)
        # The other groups' fields stay closed.
        self.assertNotIn('name="game.port"', sheet)
        self.assertNotIn('name="metrics.token"', sheet)
        ports = self.page("/admin/server?edit=listeners")
        self.assertEqual(self.fields(ports)[:4], ["game.port", "site.port", "admin.port", "ops.port"])
        self.assertIn("Addresses: Game 127.0.0.1", ports)
        self.assertNotIn('name="database.host"', ports)
        token = self.page("/admin/server?edit=metrics")
        self.assertEqual(self.fields(token), ["metrics.token"])
        self.assertIn("None: read without one", token)

    def test_a_database_the_environment_sets_shows_its_variables_and_no_change(self):
        # SET-10
        self.run_with({"OPENDMT3_DB_KIND": "postgresql", "OPENDMT3_DB_HOST": "db", "OPENDMT3_DB_NAME": "opendmt3",
                       "OPENDMT3_DB_USER": "opendmt3", "OPENDMT3_DB_PASSWORD": "Pw-Env-5"})
        page = self.page()
        self.assertIn("<strong>PostgreSQL</strong> at db:5432, database opendmt3, user opendmt3, TLS when the server"
                      " offers it", page)
        self.assertIn("Set by OPENDMT3_DB_KIND, OPENDMT3_DB_HOST, OPENDMT3_DB_NAME, OPENDMT3_DB_USER and"
                      " OPENDMT3_DB_PASSWORD", page)
        self.assertIn('value="settings_test_kept"', page)
        self.assertNotIn("?edit=database", page)
        self.assertNotIn("Pw-Env-5", page)
        # The sheet asked for anyway: none, and a post of its fields changes nothing.
        self.assertNotIn("database-sheet", self.page("/admin/server?edit=database"))
        page = self.post(self.database(kind="mysql", host="other")).text if False else self.post(
            dict(self.database(kind="mysql", host="other"), action="settings_keep")).text
        self.assertIn("OPENDMT3_DB_KIND", page)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "settings.json")))

    def test_a_kept_change_waits_for_the_next_start_in_one_line_with_copy(self):
        # SET-11
        sheet = self.page("/admin/server?edit=database")
        self.assertIn('name="database.kind" value="postgresql"', sheet)
        r = self.post(dict(self.database(kind="postgresql", host="db.example", name="opendmt3", user="opendmt3",
                                         password="Pw-Kept-6", tls="verify"), action="settings_keep"))
        self.assertEqual(r.status_code, 200)
        page = r.text
        self.assertIn("Kept for the next start.", page)
        self.assertRegex(page, r'<p class="alert look settings-look"><span>Changes to the database take effect when '
                               r'the server starts again.</span>')
        self.assertIn("At the next start: PostgreSQL at db.example:5432, database opendmt3, user opendmt3, TLS on,"
                      " its certificate checked", page)
        # It still runs on its file until then; Test tries the kept server, Copy tries the move to it.
        self.assertIn("<strong>SQLite</strong> in the file", page)
        self.assertIn('value="settings_test_kept"', page)
        self.assertIn('href="/admin/server?edit=copy#sheet">Copy the data</a>', page)
        self.assertNotIn("Pw-Kept-6", page)
        self.assertNotIn("Pw-Kept-6", " ".join(self.changes()))
        # The sheet again: the kept values in it, the password said to be set, never shown.
        sheet = self.page("/admin/server?edit=database")
        self.assertIn('name="database.host" value="db.example"', sheet)
        self.assertIn('value="verify" checked', sheet)
        self.assertIn("Set: left empty, it stays", sheet)
        self.assertNotIn("Pw-Kept-6", sheet)
        # Kept with the password left empty: it stays.
        self.post(dict(self.database(kind="postgresql", host="db.example", port="5433", name="opendmt3",
                                     user="opendmt3", tls="on"), action="settings_keep"))
        with open(os.path.join(self.tmp, "secrets.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["database.password"], "Pw-Kept-6")
        # The metrics turned on wait the same way, and the line names both.
        page = self.post({"action": "settings_metrics", "metrics": "on"}).text
        self.assertIn("Changes to the database and the metrics take effect when the server starts again.", page)
        self.assertIn("At the next start: on", page)
        self.assertIn('value="settings_metrics">Turn off</button>', page)

    def test_the_ports_and_the_token_are_kept_from_their_own_sheets(self):
        # SET-18
        page = self.post({"action": "settings_listeners", "game.port": "4825", "site.port": "4730",
                          "admin.port": "4731", "ops.port": "4829", "game.host": "127.0.0.1", "site.host": "",
                          "admin.host": "127.0.0.1", "ops.host": "127.0.0.1"}).text
        self.assertIn("Kept for the next start.", page)
        self.assertIn("At the next start: port 4825", page)
        refused = self.post({"action": "settings_listeners", "game.port": "99999"}).text
        self.assertIn('class="form-error" role="alert">', refused)
        self.assertIn("listeners-sheet", refused)
        self.post({"action": "settings_token", "metrics.token": "Tok-Made-Up-4"})
        with open(os.path.join(self.tmp, "secrets.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["metrics.token"], "Tok-Made-Up-4")
        token = self.page("/admin/server?edit=metrics")
        self.assertNotIn("Tok-Made-Up-4", token)
        self.assertIn('name="metrics.token.remove"', token)
        self.post({"action": "settings_token", "metrics.token": "", "metrics.token.remove": "on"})
        with open(os.path.join(self.tmp, "secrets.json"), encoding="utf-8") as f:
            self.assertNotIn("metrics.token", json.load(f))

    def test_a_failed_test_says_why_on_the_sheet_and_keeps_what_was_typed_but_the_password(self):
        # SET-12
        page = self.post(dict(self.database(kind="mysql", host="127.0.0.1", port="9", name="opendmt3",
                                            user="opendmt3", password="Pw-Typed-7", tls="off"),
                              action="settings_test")).text
        self.assertIn("database-sheet", page)
        self.assertRegex(page, r'class="setting-test bad" role="status">(MySQL did not answer: |Not usable here: )')
        self.assertIn('name="database.host" value="127.0.0.1"', page)
        self.assertIn('name="database.port" value="9"', page)
        self.assertIn('value="mysql" checked', page)
        self.assertNotIn("Pw-Typed-7", page)
        # Nothing kept by a Test.
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "settings.json")))

    def test_a_server_without_its_address_is_refused_on_the_sheet_and_nothing_is_kept(self):
        # SET-13
        page = self.post(dict(self.database(kind="postgresql", name="n", user="u"), action="settings_keep")).text
        self.assertIn('class="form-error" role="alert">a postgresql database needs its host', page)
        self.assertIn("database-sheet", page)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "settings.json")))
        # A form without the page's token: nothing kept, and the page says why.
        r = self.client.post("/admin/server", data=dict(self.database(kind="postgresql", host="h", name="n", user="u"),
                                                        action="settings_keep", csrf="x"))
        self.assertIn(strings.words("en")("form.expired"), r.text)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "settings.json")))


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class CopySheetTest(ApiBase):
    """The Copy sheet and its job on the page: what it copies from and to and what the target holds, the job started
    and followed, each table's rows on both sides once done; a target that does not answer, nothing to copy to."""

    def setUp(self):
        super().setUp()
        self.admin()
        self.site.settings = st.Settings(self.tmp, argv=(), environ={})

    def post(self, data):
        token = self.client.get("/admin/server").text.split('name="csrf" value="', 1)[1].split('"', 1)[0]
        return self.client.post("/admin/server", data=dict(data, csrf=token), follow_redirects=False)

    def keep_a_server(self):
        server_tab.change(self.site, {"database.kind": "postgresql", "database.host": "127.0.0.1",
                                      "database.port": 9, "database.name": "opendmt3", "database.user": "opendmt3"})

    def test_a_copy_is_started_followed_and_its_rows_said_on_both_sides(self):
        # SET-14
        import time
        from unittest import mock
        from starlette.testclient import TestClient
        from opendmt3.server.db import config as dbconfig
        self.keep_a_server()
        target = os.path.join(self.tmp, "copy-target", "openDMT3.sqlite")
        # An SQLite file of the test's in the place of the server (the copy to each server is test_copy.py's); one loop
        # for every request, as the job's task outlives the request that started it.
        with mock.patch.object(server_tab, "next_config", lambda site: dbconfig.Config("sqlite", path=target)), \
                TestClient(self.app, client=("203.0.113.5", 50000)) as client:
            self.sign_in(client, "BOSS")
            sheet = client.get("/admin/server?edit=copy").text
            self.assertIn("It holds no openDMT3 data yet: the copy makes its tables.", sheet)
            self.assertIn('value="settings_copy">Try the copy</button>', sheet)
            self.assertNotIn('name="replace"', sheet)
            token = sheet.split('name="csrf" value="', 1)[1].split('"', 1)[0]
            r = client.post("/admin/server", data={"csrf": token, "action": "settings_copy"}, follow_redirects=False)
            self.assertEqual(r.status_code, 303)
            self.assertIn("/admin/server?job=", r.headers["location"])
            job_id = r.headers["location"].split("job=", 1)[1].split("#", 1)[0]
            for _ in range(200):
                job = client.get("/admin/jobs/" + job_id).json()
                if job["state"] != "running":
                    break
                time.sleep(0.05)
            self.assertEqual(job["state"], "done", job)
            page = client.get(r.headers["location"]).text
            # Its line kept in its sheet, with its lamp lit (no toast that goes): what the try found.
            self.assertIn('<i class="dot on" aria-hidden="true"></i><span>The copy works: all %s rows went in, then '
                          'were rolled back.' % "{:,}".format(job["result"]["rows"]), page)
            self.assertIn('<table class="table copy-counts">', page)
            self.assertIn("<code>accounts</code>", page)
            # On a phone a row is a block: each count says its column's name.
            self.assertIn('<td class="num" data-label="Rows it took">', page)
            # The copy's backup is in the Backups list; the change log says where it went.
            self.assertIn(job["result"]["backup"], os.listdir(os.path.join(self.tmp, "backups")))
            # The change log's line is the job's last step, after its state says done: asked for a while.
            for _ in range(100):
                if any("tried the copy to" in line for line in self.changes()):
                    break
                client.get("/admin/jobs/" + job_id)
                time.sleep(0.05)
            self.assertTrue(any("tried the copy to" in line for line in self.changes()))
            # A dry run: the target took no row of it (an empty one keeps the tables it was given), and the sheet says
            # so: its tables alone, no Replace.
            sheet = client.get("/admin/server?edit=copy").text
            self.assertIn("It holds openDMT3&#39;s tables of version", sheet)
            self.assertIn("no rows yet: the copy fills them.", sheet)
            self.assertNotIn('name="replace"', sheet)

    def test_a_target_that_does_not_answer_or_none_at_all(self):
        # SET-15
        page = self.post({"action": "settings_copy"})
        self.assertEqual(page.status_code, 200)
        self.assertIn("the next start opens the database running now", page.text)
        self.keep_a_server()
        sheet = self.client.get("/admin/server?edit=copy").text
        self.assertIn("It does not answer:", sheet)
        self.assertIn('value="settings_copy" disabled', sheet)

    def test_a_start_that_did_not_switch_says_why_on_the_database_row(self):
        # SET-16
        from opendmt3.server import switch
        self.keep_a_server()
        switch._write(self.tmp, switch.FAILED, {"to": "postgresql://opendmt3@127.0.0.1:9/opendmt3",
                                                "why": "the target holds openDMT3's data already (12 rows)", "at": 1})
        page = self.client.get("/admin/server").text
        self.assertIn("The last start did not switch to postgresql://opendmt3@127.0.0.1:9/opendmt3: the target holds "
                      "openDMT3&#39;s data already (12 rows)", page)
        self.assertIn("<strong>SQLite</strong>", page)


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class TrustGroupTest(PageHelpers, ApiBase):
    """The Server tab's trusted authorities, the database's client certificate and the TLS failures' words (an internal
    CA made here: they need the cryptography package)."""

    def setUp(self):
        from tests.server import tls_fixtures as fx
        if not fx.HAVE:
            self.skipTest("needs the cryptography package")
        super().setUp()
        self.fx = fx
        self.made = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.made)
        self.ca = fx.authority(self.made)

    def test_an_authority_added_by_paste_or_file_reads_as_facts_and_goes_in_its_row(self):
        # SET-19
        page = self.page()
        self.assertIn("Connections trust the system&#39;s authorities alone.", page)
        self.assertIn('href="/admin/server?edit=trust#trust">Add</a>', page)
        sheet = self.page("/admin/server?edit=trust")
        self.assertEqual(self.fields(sheet), ["file"])
        self.assertIn('<textarea id="trust-pem" name="pem"', sheet)
        page = self.post({"action": "trust_add", "pem": self.ca.cert_pem}).text
        self.assertIn("Trusted: Made-up Arcade Root CA.", page)
        self.assertRegex(page, r'<p class="row-label">Made-up Arcade Root CA</p>\s*<div class="row-body">\s*'
                               r'<div class="row-value">\s*'
                               r'<p class="fact"><i class="dot on" aria-hidden="true"></i><span>Valid until ')
        self.assertIn("Self-signed · SHA-256 ", page)
        self.assertIn('value="trust_remove">Remove</button>', page)
        self.assertTrue(any("trusted the authority Made-up Arcade Root CA" in line for line in self.changes()))
        # The same one again, by a file: known already, said on the sheet.
        token = self.form_token(self.client, "/admin/server")
        again = self.client.post("/admin/server", data={"csrf": token, "action": "trust_add"},
                                 files={"file": ("ca.pem", self.ca.cert_pem.encode(), "application/x-pem-file")}).text
        self.assertIn("Made-up Arcade Root CA is trusted already.", again)
        self.assertIn("trust-sheet", again)
        # Removed in its row.
        fingerprint = re.search(r'name="fingerprint" value="([0-9a-f]{64})"', page).group(1)
        page = self.post({"action": "trust_remove", "fingerprint": fingerprint}).text
        self.assertIn("No longer trusted: Made-up Arcade Root CA.", page)
        self.assertIn("Connections trust the system&#39;s authorities alone.", page)

    def test_what_is_no_authority_is_refused_on_the_sheet_in_the_readers_words(self):
        # SET-20
        leaf = self.fx.signed(self.made, self.ca)
        page = self.post({"action": "trust_add", "pem": leaf.cert_pem}).text
        self.assertIn("localhost is a server&#39;s own certificate, not a certificate authority: add the authority "
                      "that signed it.", page)
        self.assertIn("trust-sheet", page)
        self.client.get("/lang/ko")
        page = self.post({"action": "trust_add", "pem": "hello"}).text
        self.assertIn("인증서가 없습니다.", page)

    def test_amber_in_its_last_days_the_deployments_fixed_and_the_databases_own_beside(self):
        # SET-21
        soon = self.fx.authority(self.made, "Ending Made-up CA", days=10, name="soon")
        self.post({"action": "trust_add", "pem": soon.cert_pem})
        given = os.path.join(self.made, "given.pem")
        with open(given, "w", encoding="ascii") as f:
            f.write(self.ca.cert_pem)
        self.run_with({"OPENDMT3_TRUST_CA_FILE": given, "OPENDMT3_DB_KIND": "postgresql", "OPENDMT3_DB_HOST": "db",
                       "OPENDMT3_DB_NAME": "n", "OPENDMT3_DB_USER": "u", "OPENDMT3_DB_TLS_CA": self.ca.cert_file})
        page = self.page()
        self.assertRegex(page, r'<i class="dot wait" aria-hidden="true"></i><span>Valid until \d{4}-\d\d-\d\d: '
                               r'(9|10) days left</span>')
        self.assertIn("Set by OPENDMT3_TRUST_CA_FILE", page)
        # The deployment's has no Remove: one Remove, the page's.
        self.assertEqual(page.count('value="trust_remove"'), 1)
        # The database's own, named by its kind (TRUST-13), and a provider's as its reader names it, or without.
        self.assertIn("The PostgreSQL database&#39;s authority · %s" % self.ca.cert_file, page)
        from unittest import mock
        from opendmt3.server import trust
        readers = trust.OWN + [lambda settings: [("provider", "Made-up AD", self.ca.cert_file)],
                               lambda settings: [("provider", self.ca.cert_file)]]
        with mock.patch.object(trust, "OWN", readers):
            self.client.get("/lang/ko")
            page = self.page()
        self.assertIn("PostgreSQL 데이터베이스의 인증 기관 · %s" % self.ca.cert_file, page)
        self.assertIn("Made-up AD 공급자의 인증 기관 · %s" % self.ca.cert_file, page)
        self.assertIn("<p class=\"row-note\">공급자의 인증 기관 · %s</p>" % self.ca.cert_file, page)

    def test_a_password_a_database_or_an_address_refused_is_said_in_words(self):
        # SET-24: the server's own codes (PostgreSQL's SQLSTATE, MySQL's numbers) read; its English kept in reason.
        from unittest import mock
        from opendmt3.server import db
        from opendmt3.server.db import errors, servers
        given = {"kind": "postgresql", "host": "db", "name": "made", "user": "dj", "password": "not-the-one"}

        def refusing(code, message):
            class Refusing:
                """A database server that refuses the sign-in with its own code."""
                def __init__(self, config, dialect):
                    pass

                def connect(self, role):
                    raise errors.Refused(message, code=code, dialect="postgresql")

                def close(self):
                    pass
            return Refusing

        said = {}
        for code, problem in (("28P01", "password"), ("3D000", "no_database"), ("1045", "password"),
                              ("1044", "no_access"), ("1130", "not_allowed"), ("28000", "not_allowed")):
            with mock.patch.object(servers, "Database", refusing(code, "the server's own words")), \
                    mock.patch.object(db, "dialect_for", lambda kind: object()):
                found = server_tab.test_database(self.site, given)
            self.assertEqual((found["ok"], found["sign_in_problem"], found["user"], found["name"], found["reason"]),
                             (False, problem, "dj", "made", "the server's own words"), code)
            said[code] = found
        # Another code: the server's own words, as before.
        with mock.patch.object(servers, "Database", refusing("42501", "permission denied for schema public")), \
                mock.patch.object(db, "dialect_for", lambda kind: object()):
            found = server_tab.test_database(self.site, given)
        self.assertNotIn("sign_in_problem", found)
        w = strings.words("en")
        self.assertEqual(server_tab._tested(w, said["28P01"])["text"],
                         "PostgreSQL refused it: the password is not the one dj signs in with, or the server has no "
                         "user dj")
        self.assertIn("permission denied for schema public", server_tab._tested(w, found)["text"])
        k = strings.words("ko")
        self.assertEqual(server_tab._tested(k, said["3D000"])["text"].split(": ", 1)[1], "made 데이터베이스가 없습니다")
        self.assertEqual(server_tab._tested(k, said["1044"])["text"].split(": ", 1)[1],
                         "dj에게 made 데이터베이스를 열 권한이 없습니다")

    def test_a_tls_failure_is_said_in_words_on_the_tests_line(self):
        # SET-22
        from unittest import mock
        found = {"ok": False, "kind": "postgresql", "error": "refused", "tls_problem": "name_mismatch", "host": "db",
                 "reason": "the server's certificate is for another name than db"}
        with mock.patch.object(server_tab, "test_database", lambda site, given: found):
            page = self.post(dict(self.database(kind="postgresql", host="db", name="n", user="u", tls="verify"),
                                  action="settings_test")).text
            self.assertIn("PostgreSQL refused it: the server&#39;s certificate is for another name than db", page)
            self.client.get("/lang/ko")
            page = self.post(dict(self.database(kind="postgresql", host="db", name="n", user="u", tls="verify"),
                                  action="settings_test")).text
            self.assertIn("서버 인증서가 db 이름의 것이 아닙니다", page)

    def test_a_client_certificate_is_kept_with_its_key_checked_and_never_shown(self):
        # SET-23
        client = self.fx.signed(self.made, self.ca, common="opendmt3", client=True, name="client")
        another = self.fx.signed(self.made, self.ca, common="another", client=True, name="another")
        server = dict(kind="postgresql", host="db", name="n", user="u", tls="verify")
        page = self.post(dict(self.database(tls_cert=client.cert_pem, tls_key=another.key_pem, **server),
                              action="settings_keep")).text
        self.assertIn("The client key does not match the client certificate.", page)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "secrets.json")))
        page = self.post(dict(self.database(tls_cert=client.cert_pem, tls_key=client.key_pem, **server),
                              action="settings_keep")).text
        self.assertIn("Kept for the next start.", page)
        sheet = self.page("/admin/server?edit=database")
        self.assertIn("client certificate opendmt3, valid until ", sheet)
        self.assertIn("Kept: opendmt3, valid until ", sheet)
        self.assertNotIn("PRIVATE KEY", sheet)
        self.assertNotIn(client.cert_pem.splitlines()[1], sheet)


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
