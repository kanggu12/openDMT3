"""SET: the Server tab's settings part as the page and the API read it: the database as it runs without its password, a
change kept for the next start, and a database server tried with the settings a change would keep (on the servers
OPENDMT3_TEST_POSTGRESQL, OPENDMT3_TEST_MYSQL and OPENDMT3_TEST_MARIADB name; skipped without them)."""

import json
import os
import re
import shutil
import tempfile
import unittest

from opendmt3.server import settings as settings_mod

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
        # The checks as the Server tab's flow shows them: the server not reached, the rest not tried.
        self.assertEqual([(c["key"], c["state"]) for c in r.json()["checks"]],
                         [("reach", "bad"), ("encryption", "quiet"), ("sign_in", "quiet"), ("write", "quiet"),
                          ("holds", "quiet")])

    def test_the_tests_checks_and_the_copys_try_of_a_database_not_kept_yet(self):
        # SET-27: the API's twins of the flow's steps: the Test answers with what the target holds and the checks as
        # the step shows them; the copy's try takes the typed database, refusing what is none.
        from unittest import mock
        from opendmt3.server.db import copy as dbcopy
        tried = {"ok": True, "kind": "postgresql", "address": "db", "ms": 3, "version": "17.6", "tls": True,
                 "tables": True}
        with mock.patch.object(server_tab, "test_database", lambda site, given: dict(tried)), \
                mock.patch.object(dbcopy, "holds", lambda config: {"version": 14, "rows": 12, "tables": {"plays": 12}}):
            r = self.call("POST", "/api/v1/server/settings/test", self.boss,
                          json={"database": {"kind": "postgresql", "host": "db", "name": "n", "user": "u"}})
        self.assertEqual(r.json()["holds"], {"version": 14, "rows": 12, "tables": {"plays": 12}})
        self.assertEqual([(c["key"], c["state"]) for c in r.json()["checks"]],
                         [("reach", "on"), ("encryption", "on"), ("sign_in", "on"), ("write", "on"), ("holds", "wait"),
                          ("version", "on")])
        self.assertIn("openDMT3's data already: 12 rows", [c["words"] for c in r.json()["checks"]])
        # The copy's try: a database that is no object, or none the settings take (SQLite's file is the folder's).
        for given in ("db", {"kind": "sqlite"}):
            r = self.call("POST", "/api/v1/server/settings/copy", self.boss, json={"database": given})
            self.assertEqual((r.status_code, r.json()["error"]["code"]), (400, "bad_request"), given)
        # A typed one: tried there (an SQLite file of the test's in the place of the server).
        from opendmt3.server.db import config as dbconfig
        target = os.path.join(self.tmp, "typed", "openDMT3.sqlite")
        with mock.patch.object(server_tab, "_pending", lambda settings, given: dbconfig.Config("sqlite", path=target)):
            r = self.call("POST", "/api/v1/server/settings/copy", self.boss,
                          json={"database": {"kind": "postgresql", "host": "db", "name": "n", "user": "u"}})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["dry_run"])
        self.assertTrue(os.path.isfile(target))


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

    def flow(self, name, *answers, lang=None):
        """A change's flow walked as a browser walks it: its sheet opened, then each answer posted in turn (a dict of
        its fields; "go": "again" to check again); every page on the way, the first the sheet as it opened."""
        pages = [self.page("/admin/server?flow=%s" % name)]
        for fields in answers:
            pages.append(self.step(pages[-1], fields))
        return pages

    def step(self, page, fields, files=None):
        """The step open on `page` answered with `fields` (its redirect followed): the next page, or the same step
        with what was wrong. As a browser sends it: the sheet's fields as the page fills them (a text's value, the
        checked choice), `fields` over them."""
        sheet = page[page.find('<aside class="wizard-sheet"'):]
        sent = {}
        for tag in re.findall(r"<input [^>]*>", sheet):
            name = re.search(r'name="([^"]+)"', tag)
            value = re.search(r'value="([^"]*)"', tag)
            kind = re.search(r'type="(\w+)"', tag)
            if not name or (kind and kind.group(1) in ("radio", "checkbox") and " checked" not in tag):
                continue
            if kind and kind.group(1) in ("file", "password"):
                continue
            sent[name.group(1)] = value.group(1).replace("&amp;", "&") if value else ""
        sent.update(action="wizard", go="next")
        sent.update(fields)
        r = self.client.post("/admin/server", data=sent, files=files, follow_redirects=False)
        if r.status_code == 303:
            return self.client.get(r.headers["location"]).text
        return r.text

    def at(self, page):
        """The step a page's sheet is at (None: no sheet)."""
        found = re.search(r'<input type="hidden" name="step" value="([^"]*)"', page)
        return found.group(1) if found else None

    def shown(self, page):
        """The fields a page shows at once to type into: those of its sheet's step outside a folded part (a closed
        details), a choice's cards and a tick box none of them."""
        open_parts = re.sub(r"<details(?![^>]* open)[^>]*>.*?</details>", "", page, flags=re.S)
        return re.findall(r'<input (?![^>]*type="(?:hidden|radio|checkbox)")[^>]*name="([^"]+)"', open_parts) + \
            re.findall(r'<textarea [^>]*name="([^"]+)"', open_parts)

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
        # Four areas, a tile each: its lamp, its sentence of what is in use, two facts, the key that changes it.
        self.assertRegex(page, r'<h3 id="tile-data"><i class="dot on" aria-hidden="true"></i><span>Data</span></h3>')
        self.assertIn('<p class="tile-sentence">This PC&#39;s file (SQLite) · ', page)
        self.assertIn("<dt>Last backup</dt><dd>None</dd>", page)
        self.assertIn('<a class="btn tile-key" href="/admin/server?flow=database#sheet">Move the database</a>', page)
        # The layout first (SPLIT-23), then each listener's port.
        self.assertIn('<p class="tile-sentence">One process: Game\u00a04725 · Site\u00a04730 · Admin\u00a04731 · '
                      'Operations\u00a04729</p>', page)
        self.assertIn('href="/admin/server?flow=ports#sheet">Change the ports</a>', page)
        self.assertRegex(page, r'<h3 id="tile-monitoring"><i class="dot quiet" aria-hidden="true"></i>')
        self.assertIn('<p class="tile-sentence">Off</p>', page)
        self.assertIn('href="/admin/server?flow=metrics#sheet">Turn monitoring on</a>', page)
        self.assertIn('<p class="tile-sentence">The system&#39;s authorities only</p>', page)
        self.assertIn('href="/admin/server?flow=trust#sheet">Add an authority</a>', page)
        # Off, and nothing added: what each is for as its two facts (where the metrics would be read and by what;
        # what the trusted authorities are used for), never a token or a last read of nothing, nor two "None".
        self.assertIn("<dt>Read at, once on</dt><dd>/metrics of port 4729</dd>", page)
        self.assertIn("<dt>Read by</dt><dd>Prometheus, Grafana and the like</dd>", page)
        self.assertIn("<dt>Added here</dt><dd>None yet</dd>", page)
        self.assertIn("<dt>Used for</dt><dd>The server&#39;s encrypted connections (a database server, sign-in "
                      "providers)</dd>", page)
        self.assertNotIn("<dt>Token</dt>", page)
        # No TLS on the first screen, and no field at all: only a change asked for opens one.
        first = re.sub(r'<section class="card tile-rows".*?</section>', "", page, flags=re.S)
        self.assertNotIn("TLS", first)
        self.assertEqual(self.fields(page), [])
        # The rows of facts behind each tile's Details, a card under the tile's row (hidden until asked).
        self.assertRegex(page, r'<section class="card tile-rows" id="more-data"[^>]* hidden>')
        rows = self.page("/admin/server?more=data")
        self.assertRegex(rows, r'<section class="card tile-rows" id="more-data"[^>]*">')
        # The file's path breaks only after its separators, as the data folder's (SITE-283): the words the same.
        sqlite_file = os.path.join(os.path.abspath(self.tmp), "openDMT3.sqlite")
        # After each separator, / and \\ alike (a Windows path's are backslashes), as common.breakable_path breaks it.
        breakable = lambda path: "<wbr>".join(part for part in re.split(r"(?<=[/\\])", path) if part)
        self.assertIn("<strong>SQLite</strong> in the file %s" % breakable(sqlite_file), rows)
        self.assertIn('<code class="path">%s</code>' % breakable(os.path.abspath(self.tmp)), rows)
        network = self.page("/admin/server?more=network")
        for words in ("Game", "Site and API", "Admin pages", "Operations"):
            self.assertIn('<p class="row-label">%s</p>' % words, network)
        self.assertIn("<code>127.0.0.1:4725</code> <span class=\"reach\">", network)
        # The metrics on: where they are read, in the tile's sentence.
        self.run_with({"OPENDMT3_METRICS": "1"})
        self.assertIn('<p class="tile-sentence">On at http://127.0.0.1:4729/metrics</p>', self.page())
        self.run_with({"OPENDMT3_METRICS": "1", "OPENDMT3_OPS_HOST": "0.0.0.0"})
        self.assertIn('<p class="tile-sentence">On at /metrics of port 4729</p>', self.page())
        # A change's sheet open: the tiles' keys go (one change at a time), the sheet docked over the page.
        self.run_with({})
        sheet = self.page("/admin/server?flow=database")
        self.assertNotIn('class="btn tile-key"', sheet)
        self.assertIn('<aside class="wizard-sheet" id="sheet" role="dialog" aria-modal="true"', sheet)
        self.assertIn("<h2 class=\"sheet-title\" id=\"sheet-title\">Move the database</h2>", sheet)
        # The older addresses of the changes open their flows.
        r = self.client.get("/admin/server?edit=listeners", follow_redirects=False)
        self.assertEqual((r.status_code, r.headers["location"]), (303, "/admin/server?flow=ports#sheet"))
        # Korean, the same tiles.
        self.client.get("/lang/ko")
        page = self.page()
        self.assertIn("이 PC의 파일(SQLite) · ", page)
        self.assertIn(">데이터베이스 옮기기</a>", page)
        self.assertIn(">인증 기관 추가</a>", page)
        self.assertIn("<dt>켜면 읽는 곳</dt><dd>4729 포트의 /metrics</dd>", page)
        self.assertIn("<dt>쓰이는 곳</dt><dd>서버가 여는 암호화 연결(데이터베이스 서버, 로그인 공급자)</dd>", page)

    def test_each_change_opens_only_its_few_fields_the_rest_folded_with_its_values_said(self):
        # SET-17
        kind, where = self.flow("database", {"kind": "postgresql"})
        # A question a step: the kind as three big cards (the file in use, not chosen again), then the server's five.
        self.assertEqual(re.findall(r'<input type="radio" name="kind" value="(\w+)"', kind),
                         ["sqlite", "postgresql", "mysql"])
        self.assertIn('value="sqlite" disabled', kind)
        self.assertEqual(self.shown(kind), [])
        # Each card in plain words: the file needs nothing; a server, the oldest release taken, and what is asked
        # (a database not there is made when the account may).
        self.assertEqual(re.findall(r'<span class="choice-fact">([^<]*)</span>', kind),
                         ["A file in the data folder (SQLite)", "A PostgreSQL server you run, 13 or newer",
                          "A MySQL (8.0.23 or newer) or MariaDB (10.6 or newer) server you run"])
        self.assertEqual(re.findall(r'<span class="choice-needs">([^<]*)</span>', kind),
                         ["Nothing to install or set up"] + ["Its address and an account; a database not there yet "
                                                            "is made when the account may"] * 2)
        self.assertEqual(self.shown(where), ["database.host", "database.port", "database.name", "database.user",
                                             "database.password"])
        # The port is the kind's, the name and the user given; another way (a whole address) and the encryption
        # folded, their line saying what they hold.
        self.assertIn('name="database.port" value="5432"', where)
        self.assertIn('name="database.name" value="opendmt3"', where)
        self.assertRegex(where, r'<details class="step-other">\s*<summary>A whole address instead</summary>')
        self.assertIn('<span class="more-facts">Encryption: when the server offers it</span>', where)
        self.assertNotIn('name="game.port"', where)
        # The connections and the waits on the last step, folded the same way.
        ports = self.flow("ports")[0]
        self.assertEqual(self.shown(ports), ["game.port", "site.port", "admin.port", "ops.port"])
        self.assertIn('<span class="more-facts">The addresses each listens on</span>', ports)
        turn, token = self.flow("metrics", {"on": "on"})
        self.assertEqual((self.shown(turn), self.at(token)), ([], "token"))
        self.assertEqual(re.findall(r'<input type="radio" name="token_way" value="(\w+)"', token),
                         ["make", "own", "none"])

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
        from unittest import mock
        tried = {"ok": True, "kind": "postgresql", "address": "db.example", "ms": 3, "version": "17.6", "tls": True,
                 "tables": True}
        from starlette.testclient import TestClient
        with mock.patch.object(server_tab, "test_database", lambda site, given: tried), \
                mock.patch("opendmt3.server.db.copy.holds", lambda config: {"version": None, "rows": 0, "tables": {}}), \
                TestClient(self.app, client=("203.0.113.5", 50000)) as client:
            # One loop for every request: the try's job outlives the request that started it.
            self.sign_in(client, "BOSS")
            self.client = client
            pages = self.flow("database", {"kind": "postgresql"},
                              {"database.host": "db.example", "database.name": "opendmt3", "database.user": "opendmt3",
                               "database.password": "Pw-Kept-6", "database.tls": "verify"})
            check = pages[-1]
            self.assertEqual(self.at(check), "check")
            self.assertIn("Signed in", check)
            self.assertNotIn("Pw-Kept-6", "".join(pages))
            # The try's job, as the switching start makes it (its own tests are test_copy.py's): done here at once.
            from opendmt3.server import switch
            with mock.patch.object(switch, "try_copy", lambda data, target, replace=False: {
                    "rows": 8, "tables": [{"name": "accounts", "source": 2, "target": 2}], "backup": "b.sqlite",
                    "dry_run": True}):
                tried_page = self.step(check, {})
                for _ in range(100):
                    if "The copy works" in tried_page:
                        break
                    import time
                    time.sleep(0.05)
                    tried_page = self.page("/admin/server?flow=database&step=try&draft=%s" % re.search(
                        r'name="draft" value="([^"]*)"', check).group(1))
            self.assertIn("The copy works", tried_page)
            review = self.step(tried_page, {})
            self.assertEqual(self.at(review), "review")
            self.assertIn("At the server&#39;s next start:", review)
            self.assertIn("Its 8 rows copied into PostgreSQL db.example:5432/opendmt3", review)
            done = self.step(review, {})
            self.assertEqual(self.at(done), "done")
            self.assertIn("The next start moves the data: PostgreSQL db.example:5432/opendmt3", done)
        # Kept for the next start: the head's one line, the tile's lamp amber and what comes, the file still in use.
        page = self.page()
        self.assertRegex(page, r'<p class="alert look settings-look"><span>Changes to the database take effect when '
                               r'the server starts again.</span>')
        self.assertRegex(page, r'<h3 id="tile-data"><i class="dot wait" aria-hidden="true"></i>')
        self.assertIn("<dt>From the next start</dt><dd>PostgreSQL db.example</dd>", page)
        self.assertIn('<p class="tile-sentence">This PC&#39;s file (SQLite) · ', page)
        self.assertNotIn("Pw-Kept-6", page)
        self.assertNotIn("Pw-Kept-6", " ".join(self.changes()))
        with open(os.path.join(self.tmp, "secrets.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["database.password"], "Pw-Kept-6")
        with open(os.path.join(self.tmp, "settings.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["database.tls"], "verify")
        # The flow again: the kept values in it, the password said to be set, never shown; left empty, it stays.
        where = self.flow("database", {"kind": "postgresql"})[-1]
        self.assertIn('name="database.host" value="db.example"', where)
        self.assertIn('value="verify" checked', where)
        self.assertNotIn("Pw-Kept-6", where)

    def test_the_ports_and_the_token_are_kept_from_their_own_sheets(self):
        # SET-18
        ports, review, done = self.flow("ports", {"game.port": "4825", "ops.port": "4829"}, {})
        self.assertIn("Game port: 4725 → 4825", review)
        self.assertIn("Operations port: 4729 → 4829", review)
        self.assertIn("The next start listens on the new ports.", done)
        self.assertIn("At the next start: port 4825", self.page("/admin/server?more=network"))
        # A port refused: the same step, the field marked, its words in the reader's language.
        refused = self.flow("ports", {"game.port": "99999"})[-1]
        self.assertEqual(self.at(refused), "ports")
        self.assertIn('<p class="field-error" id="w-game-port-said">A whole number from 0 to 65535.</p>', refused)
        self.client.get("/lang/ko")
        refused = self.flow("ports", {"game.port": "abc"})[-1]
        self.assertIn("0~65535 사이의 정수만 받습니다.", refused)
        self.client.get("/lang/en")
        # A token of one's own kept, never shown again; then none.
        pages = self.flow("metrics", {"on": "on"}, {"token_way": "own", "metrics.token": "Tok-Made-Up-4"}, {})
        self.assertIn('credentials: &#34;Tok-Made-Up-4&#34;', pages[-2])
        with open(os.path.join(self.tmp, "secrets.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["metrics.token"], "Tok-Made-Up-4")
        token = self.flow("metrics", {"on": "on"})[-1]
        self.assertNotIn("Tok-Made-Up-4", token)
        self.assertIn('value="keep" checked', token)
        self.flow("metrics", {"on": "on"}, {"token_way": "none"}, {})
        with open(os.path.join(self.tmp, "secrets.json"), encoding="utf-8") as f:
            self.assertNotIn("metrics.token", json.load(f))
        # A token made here: shown in the example before it is kept and on the done step, kept as it was shown.
        pages = self.flow("metrics", {"on": "on"}, {"token_way": "make"}, {})
        made = re.search(r"credentials: &#34;([A-Za-z0-9_-]{20,})&#34;", pages[-2]).group(1)
        self.assertIn(made, pages[-1])
        with open(os.path.join(self.tmp, "secrets.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["metrics.token"], made)
        self.assertNotIn(made, self.page())

    def test_a_failed_test_says_why_on_the_sheet_and_keeps_what_was_typed_but_the_password(self):
        # SET-12
        pages = self.flow("database", {"kind": "mysql"},
                          {"database.host": "127.0.0.1", "database.port": "9", "database.password": "Pw-Typed-7",
                           "database.tls": "off"})
        check = pages[-1]
        self.assertEqual(self.at(check), "check")
        # Its rows: the server not reached (or the driver missing), in words; the rest not tried; Check again the
        # foot's main key (no Next until they pass).
        self.assertRegex(check, r'<li class="check-row bad"><i class="dot bad" aria-hidden="true"></i>'
                                r'<span class="check-name">Server</span><span class="check-words">No answer from '
                                r'127.0.0.1:9: ')
        self.assertIn('<span class="check-words">Not tried</span>', check)
        self.assertIn('<button class="btn primary" name="go" value="again">Check again</button>', check)
        self.assertNotIn('value="next"', check)
        # Back: what was typed is there, but the password.
        back = self.page(re.search(r'<a class="btn quiet" href="([^"]*step=where[^"]*)"', check).group(1)
                         .replace("&amp;", "&"))
        self.assertIn('name="database.host" value="127.0.0.1"', back)
        self.assertIn('name="database.port" value="9"', back)
        self.assertNotIn("Pw-Typed-7", "".join(pages) + back)
        # Nothing kept by a check.
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "settings.json")))

    def test_a_database_not_there_is_made_at_next_when_the_account_may_and_said_with_the_command_when_not(self):
        # SET-32: as a first start does it (servers.Database.make), the flow's checks and Next.
        from unittest import mock
        from opendmt3.server import db
        from opendmt3.server.db import servers
        missing = {"ok": False, "error": "refused", "reason": "database \"opendmt3\" does not exist",
                   "kind": "postgresql", "address": "db", "ms": 3, "tls": False, "sign_in_problem": "no_database",
                   "user": "opendmt3", "name": "opendmt3", "may_make": True,
                   "command": "CREATE DATABASE opendmt3 OWNER opendmt3 ...;"}
        made = []
        answers = {"now": dict(missing)}
        ok = {"ok": True, "kind": "postgresql", "address": "db", "ms": 3, "version": "17.6", "tls": False,
              "tables": True}

        class Server:
            """The database server the flow makes the database on: the next Test answers as one made."""
            def __init__(self, config, dialect):
                pass

            def make(self):
                made.append(1)
                answers["now"] = dict(ok)

            def close(self):
                pass
        # The copy's try the step after Next asks for, told and never run: a job of its own would go on on its thread
        # past the test (its request's loop gone, nothing follows it), past these stand-ins too, with the copy's
        # backup open while it asked a database server named db for real; on Windows the folder could not be removed
        # then (WinError 32). The copy's try itself is SET-14's.
        asked = []

        def start_copy(site, who, replace=False, target=None):
            asked.append(target)
            raise ValueError("not run in this test")
        from opendmt3.server.web import insights
        with mock.patch.object(server_tab, "test_database", lambda site, given: dict(answers["now"])), \
                mock.patch.object(servers, "Database", Server), \
                mock.patch.object(db, "dialect_for", lambda k: object()), \
                mock.patch.object(insights, "start_copy", start_copy), \
                mock.patch("opendmt3.server.db.copy.holds", lambda config: {"version": None, "rows": 0, "tables": {}}):
            pages = self.flow("database", {"kind": "postgresql"}, {"database.host": "db", "database.password": "pw"})
            check = pages[-1]
            self.assertEqual(self.at(check), "check")
            # Not there yet, the account may make it: the sign-in's row amber with what Next does, what it holds a new
            # one, Next on.
            self.assertRegex(check, r'<li class="check-row wait"><i class="dot wait" aria-hidden="true"></i>'
                                    r'<span class="check-name">Sign-in</span><span class="check-words">the database '
                                    r'opendmt3 is not there yet; opendmt3 may make it, and Next makes it</span>')
            self.assertIn('<span class="check-words">A new one: empty</span>', check)
            self.assertIn('<button class="btn primary" name="go" value="next">', check)
            after = self.step(check, {})
        # Next made it, once, and went on with it as with any database: the copy's try asked for, to that database.
        self.assertEqual((len(made), self.at(after)), (1, "try"))
        self.assertEqual([(t.kind, t.host) for t in asked], [("postgresql", "db")])
        # One the account may not make: the row pink with the command its admin runs, Next off.
        answers["now"] = dict(missing, may_make=False)
        with mock.patch.object(server_tab, "test_database", lambda site, given: dict(answers["now"])):
            check = self.flow("database", {"kind": "postgresql"}, {"database.host": "db", "database.name": "other",
                                                                     "database.password": "pw"})[-1]
        self.assertIn('<span class="check-words">the database opendmt3 does not exist, and opendmt3 may not make one; '
                      "as the server&#39;s admin, run the command below</span>", check)
        # The command in the box to copy under the rows, never read out of the sentence: wrapped where the box ends
        # (read whole before it is run), as many rows as it takes on a phone (40 letters a row: two for these 45).
        self.assertIn('<textarea id="sheet-code" class="code wrap" readonly rows="2" spellcheck="false">'
                      "CREATE DATABASE opendmt3 OWNER opendmt3 ...;</textarea>", check)
        self.assertIn('<button class="btn primary" name="go" value="again">Check again</button>', check)

    def test_a_cache_is_set_up_from_its_sheet_and_its_row_says_how_it_answers(self):
        # CACHE-08: the Data tile's Cache row (none; kept for the next start; answering with its server; away with
        # the words that the server reads from the database, the tile amber), its sheet (kind, address and account,
        # the checks, kept for the next start) and GET /api/v1/server/cache saying the same.
        from unittest import mock
        from opendmt3.server.services import cache
        from tests.server.test_cache import FakeClient
        page = self.page("/admin/server?more=data")
        self.assertIn("None: every read from the database", page)
        self.assertIn('href="/admin/server?flow=cache#sheet">Set up a cache</a>', page)
        passed = {"rows": [{"key": k, "ok": True, "code": None, "values": {}, "command": None} for k in cache.CHECKS],
                  "name": "redis", "version": "7.4.2", "ms": 1}
        with mock.patch.object(cache, "check", return_value=passed):
            pages = self.flow("cache", {"kind": "redis"}, {"cache.host": "cache.example.lan", "cache.password": "pw"},
                              {}, {})
        self.assertEqual([self.at(page) for page in pages], ["kind", "where", "check", "review", "done"])
        self.assertIn("Redis 7.4.2", pages[2])
        self.assertIn("From the next start the services use redis://cache.example.lan:6379/0 (password set).",
                      pages[3])
        self.assertIn("Kept for the next start.", pages[-1])
        settings = settings_mod.Settings(self.site.data_dir, argv=(), environ={})
        self.assertEqual((settings.get("cache.kind"), settings.get("cache.host"), settings.get("cache.password")),
                         ("redis", "cache.example.lan", "pw"))
        self.assertIn("At the next start: redis://cache.example.lan:6379/0 (password set)",
                      self.page("/admin/server?more=data"))
        # Running: answering, then away (the tile amber, its words), back again.
        client = FakeClient()
        running = cache.Cache(cache.Config("cache.example.lan", password="pw"), "opendmt3:1:", client=client)
        running.server = "Redis 7.4.2"
        self.site.shared_cache = running
        self.assertIn("Redis 7.4.2 at redis://cache.example.lan:6379/0 (password set), answering",
                      self.page("/admin/server?more=data"))
        client.down = True
        running.get("x")
        page = self.page("/admin/server")
        self.assertIn('<h3 id="tile-data"><i class="dot wait" aria-hidden="true"></i>', page)
        self.assertIn("The cache does not answer, so the server reads straight from the database.", page)
        answer = self.call("GET", "/api/v1/server/cache", self.token("BOSS")).json()
        self.assertEqual((answer["configured"], answer["up"], answer["away"]), (True, False, True))
        # The page itself asks nothing of it (a host that is gone would hold the page); the server's own ask brings it
        # back. Then its memory is full: it answers, and the tile says what it refuses and what to do.
        client.down = False
        self.assertIn("The cache does not answer", self.page("/admin/server"))
        running.ask()
        client.full = True
        running.set("x", b"1", 5)
        page = self.page("/admin/server")
        self.assertIn("Redis 7.4.2 answers, but refuses what the server gives it. Its memory is full", page)
        self.assertIn('<h3 id="tile-data"><i class="dot wait" aria-hidden="true"></i>', page)
        answer = self.call("GET", "/api/v1/server/cache", self.token("BOSS")).json()
        self.assertEqual((answer["up"], answer["away"], "maxmemory" in answer["error"]), (True, True, True))

    def test_the_cache_row_gives_the_command_for_rights_it_lacks_and_waits_for_its_first_answer(self):
        # CACHE-29: a cache whose user may not write what the server keeps there: why, and the command its admin runs
        # in the row's box to copy. Before, the row said "the command below" and had none. A cache not asked yet is
        # said to be asked, not away.
        from opendmt3.server.services import cache
        from tests.server.test_cache import FakeClient, ResponseError
        client = FakeClient()
        running = cache.Cache(cache.Config("cache.example.lan", user="dj", password="pw"), "opendmt3:1:", client=client,
                              asked=False)
        self.site.shared_cache = running
        self.addCleanup(setattr, self.site, "shared_cache", None)
        page = self.page("/admin/server")
        self.assertIn("Asking the cache at redis://dj@cache.example.lan:6379/0 (password set).", page)
        self.assertNotIn("The cache does not answer", page)

        def set_(*args, **kwargs):
            raise ResponseError("NOPERM this user has no permissions to run the 'set' command")
        client.set = set_
        with self.assertLogs("opendmt3.server", "WARNING"):
            self.assertTrue(running.ask())
        command = "ACL SETUSER dj on &gt;PASSWORD resetchannels ~opendmt3:* &amp;opendmt3:* +select"
        page = self.page("/admin/server")
        self.assertIn("answers, but refuses what the server gives it. Its user may not do what openDMT3 needs", page)
        self.assertIn(command, page)
        answer = self.call("GET", "/api/v1/server/cache", self.token("BOSS")).json()
        self.assertTrue(answer["command"].startswith("ACL SETUSER dj on >PASSWORD "))

    def test_the_cache_row_says_what_a_cache_is_worth_with_each_layout(self):
        # CACHE-23: what a cache is worth, as measured (docs/testing.md), on the Cache row and among
        # GET /api/v1/server/cache's notes, with no cache and with one answering, in either language: one process puts
        # none of its lists in it (CACHE-22), so it adds nothing and none is the fastest; with one process a service
        # (a split's service) none is the fastest too, and a cache pays after the site starts again or with several
        # processes of a service.
        from opendmt3.server.services import cache, records
        from tests.server.test_cache import FakeClient
        words = "One process keeps its own lists, so a cache adds nothing here and none is the fastest."
        apart = ("With one process a service, the site keeps its own lists and no cache is the fastest. A cache pays "
                 "after the site starts again, or with several processes of a service.")
        token = self.token("BOSS")
        self.assertIn(words, self.page("/admin/server?more=data"))
        self.site.settings = settings_mod.Settings(self.site.data_dir, argv=(), environ={
            "OPENDMT3_CACHE": "redis://cache.example.lan:6379/0"})
        running = cache.Cache(cache.parse("redis://cache.example.lan:6379/0"), "opendmt3:1:", client=FakeClient())
        running.server = "Valkey 8.1.12"
        self.site.shared_cache = running
        page = self.page("/admin/server?more=data")
        self.assertIn("Valkey 8.1.12 at redis://cache.example.lan:6379/0, answering", page)
        self.assertIn(words, page)
        self.assertIn(words, self.call("GET", "/api/v1/server/cache", token).json()["notes"])
        self.client.cookies.set("opendmt3_lang", "ko")
        korean = self.page("/admin/server?more=data")
        self.client.cookies.set("opendmt3_lang", "en")
        self.assertIn("한 프로세스는 목록을 스스로 두어 캐시가 보탤 것이 없고, 캐시 없음이 가장 빠릅니다.", korean)
        self.assertNotIn(apart, page)
        # The admin service of a split: what it is worth with one process a service, never one process's words.
        self.site.split("admin")
        self.addCleanup(records.share, False)
        page = self.page("/admin/server?more=data")
        self.assertIn(apart, page)
        self.assertNotIn(words, page)
        # Last among the notes, under who set the cache (that note stays next to the cache it is about).
        self.assertEqual(self.call("GET", "/api/v1/server/cache", token).json()["notes"],
                         ["Set by OPENDMT3_CACHE", apart])
        self.client.cookies.set("opendmt3_lang", "ko")
        korean = self.page("/admin/server?more=data")
        self.client.cookies.set("opendmt3_lang", "en")
        self.assertIn("서비스마다 프로세스가 하나면 사이트가 목록을 스스로 두어 캐시 없음이 가장 빠릅니다. 캐시는 사이트를 "
                      "다시 켠 뒤나 한 서비스를 여러 프로세스로 돌릴 때 값을 합니다.", korean)

    def test_under_compose_the_cache_row_gives_the_dmt3_command(self):
        # CACHE-18: under Docker Compose the Data tile's Cache row gives ./dmt3 cache's command in a box to copy: with
        # no cache, ./dmt3 cache on beside the sheet's key (a cache of yours); with the one it set (the deployment's
        # address at cache), fixed, no key, and ./dmt3 cache off; none for another deployment's cache or on a cluster;
        # GET /api/v1/server/cache the same.
        from opendmt3.server.services import cache
        from opendmt3.server.web import runner as runners
        from tests.server.test_cache import FakeClient
        self.site.runner = runners.Runner("docker")
        token = self.token("BOSS")
        page = self.page("/admin/server?more=data")
        self.assertIn('<textarea id="cache-code" class="code wrap" readonly rows="1" spellcheck="false">./dmt3 cache on'
                      '</textarea>', page)
        self.assertIn("Or a Valkey beside the server, its password made and kept in .env, on the server PC:", page)
        self.assertIn('href="/admin/server?flow=cache#sheet">Set up a cache</a>', page)
        # The sheet's key first, then the other way: its words and its command.
        self.assertLess(page.index("Set up a cache</a>"), page.index("Or a Valkey beside the server"))
        self.assertLess(page.index("Or a Valkey beside the server"), page.index('id="cache-code"'))
        answer = self.call("GET", "/api/v1/server/cache", token).json()
        self.assertEqual((answer["command"], answer["note"]), (
            "./dmt3 cache on", "Or a Valkey beside the server, its password made and kept in .env, on the server PC:"))
        # ./dmt3 cache on's: the deployment's address at cache, answering, fixed (no key), and the way back.
        self.site.settings = settings_mod.Settings(self.site.data_dir, argv=(), environ={
            "OPENDMT3_CACHE": "redis://cache:6379/0", "OPENDMT3_CACHE_PASSWORD": "made-up-pw"})
        running = cache.Cache(cache.parse("redis://cache:6379/0", password="made-up-pw"), "opendmt3:1:",
                              client=FakeClient())
        running.server = "Valkey 8.1.12"
        self.site.shared_cache = running
        page = self.page("/admin/server?more=data")
        self.assertIn("Valkey 8.1.12 at redis://cache:6379/0 (password set), answering", page)
        # Its command's words say who set it: no "Set by" beside them.
        self.assertNotIn("Set by OPENDMT3_CACHE", page)
        self.assertNotIn("flow=cache#sheet", page)
        self.assertIn('spellcheck="false">./dmt3 cache off</textarea>', page)
        self.assertIn("A Valkey beside the server, from ./dmt3 cache on. To take it away, on the server PC:", page)
        self.assertNotIn("made-up-pw", page)
        answer = self.call("GET", "/api/v1/server/cache", token).json()
        self.assertEqual(answer["command"], "./dmt3 cache off")
        # In Korean the row says its password note in Korean too (before, "(password set)" in English amid it); the
        # API's address keeps the log's English.
        self.client.cookies.set("opendmt3_lang", "ko")
        korean = self.page("/admin/server?more=data")
        self.client.cookies.set("opendmt3_lang", "en")
        self.assertIn("Valkey 8.1.12, redis://cache:6379/0 (비밀번호 설정됨), 답하는 중", korean)
        self.assertNotIn("(password set)", korean)
        self.assertEqual(answer["address"], "redis://cache:6379/0 (password set)")
        # Another deployment's cache (not the one beside the server), and a cluster: no command.
        self.site.settings = settings_mod.Settings(self.site.data_dir, argv=(), environ={
            "OPENDMT3_CACHE": "redis://cache.example.lan:6379/0"})
        self.site.shared_cache = cache.Cache(cache.parse("redis://cache.example.lan:6379/0"), "opendmt3:1:",
                                             client=FakeClient())
        page = self.page("/admin/server?more=data")
        self.assertNotIn('id="cache-code"', page)
        self.assertIn("Set by OPENDMT3_CACHE", page)
        self.site.runner = runners.Runner("kubernetes")
        self.site.settings = settings_mod.Settings(self.site.data_dir, argv=(), environ={})
        self.site.shared_cache = None
        self.assertNotIn('id="cache-code"', self.page("/admin/server?more=data"))
        self.assertIsNone(self.call("GET", "/api/v1/server/cache", token).json()["command"])

    def test_the_network_tile_says_the_layout_and_the_command_to_the_other(self):
        # SPLIT-23: one process or apart in the tile's sentence and its Details' Layout row; under Docker Compose the
        # ./dmt3 command to the other layout in a box to copy (on SQLite, saying it moves the data to a database
        # server first), the chart's value on a cluster, none for a PC package; GET /api/v1/server/services the same.
        from opendmt3.server.services import records
        from opendmt3.server.web import runner as runners
        from opendmt3.server.web.server_tab import layout_view
        from opendmt3.server.web.strings import words
        w = words("en")
        self.site.runner = runners.Runner("docker")
        view = layout_view(self.site, w, "sqlite")
        self.assertEqual((view["layout"], view["command"]), ("one", "./dmt3 layout split"))
        self.assertIn("starts a PostgreSQL beside them and moves the data into it first", view["note"])
        self.assertEqual(layout_view(self.site, w, "postgresql")["note"], "To run them apart, on the server PC:")
        page = self.client.get("/admin/server?more=network").text
        self.assertIn('<p class="tile-sentence">One process: Game', page)
        self.assertIn('<textarea id="layout-code" class="code" readonly rows="1" spellcheck="false">./dmt3 layout split'
                      '</textarea>', page)
        token = self.token("BOSS")
        answer = self.call("GET", "/api/v1/server/services", token).json()
        self.assertEqual((answer["layout"], answer["command"], answer["services"]), ("one", "./dmt3 layout split", []))
        # Apart (the admin service of a split): the way back, the services each with its lamp.
        self.site.split("admin")
        self.addCleanup(records.share, False)
        view = layout_view(self.site, w, "postgresql")
        self.assertEqual((view["layout"], view["command"], view["note"]),
                         ("split", "./dmt3 layout one", "Back to one process, on the server PC:"))
        answer = self.call("GET", "/api/v1/server/services", token).json()
        self.assertEqual((answer["layout"], [s["key"] for s in answer["services"]]), ("split", ["game", "site", "admin"]))
        self.client.get("/lang/ko")
        self.assertIn('<p class="tile-sentence">따로: 게임', self.client.get("/admin/server").text)
        # A cluster: the chart's value, no command; a PC package: one process, apart elsewhere.
        self.site.runner = runners.Runner("kubernetes", commands={})
        self.assertEqual((layout_view(self.site, w, "postgresql")["command"], layout_view(self.site, w)["note"]),
                         (None, "The chart's layout: all runs them in one pod again."))
        self.site.role = "all"
        self.assertIn("move the data first (Data)", layout_view(self.site, w, "sqlite")["note"])
        self.site.runner = runners.Runner("standalone")
        self.assertEqual(layout_view(self.site, w, "sqlite")["note"],
                         "Running them apart takes Docker Compose or Kubernetes.")

    def test_a_splits_services_each_have_their_lamp_on_the_network_tile(self):
        # SPLIT-10: the admin service of a split shows each service with its lamp from its rows of presence: the game
        # listening, two site processes (one listening), itself; then the game gone quiet, pink, the tile too.
        import time
        from opendmt3.server import db as db_mod
        from opendmt3.server.services import presence, records

        def rows(game_at):
            connection = db_mod.connect(self.site.db_path)
            try:
                now = time.time()
                presence.write(connection, "game", "pod-a:1", now - 100, True, {"links": [], "messages": [],
                                                                                "kept": 0}, now=game_at)
                presence.write(connection, "site", "pod-b:1", now - 100, True, {}, now=now)
                presence.write(connection, "site", "pod-c:1", now - 100, False, {}, now=now)
            finally:
                connection.close()
            # A new reader (one read a READ_SECONDS): the rows as written now.
            self.site.split("admin")
        self.addCleanup(records.share, False)
        rows(time.time())
        page = self.client.get("/admin/server").text
        self.assertIn('<ul class="tile-services" aria-label="Services"><li class="fact"><i class="dot on" '
                      'aria-hidden="true"></i><span>Game</span></li><li class="fact"><i class="dot on" '
                      'aria-hidden="true"></i><span>Site \u00d72</span></li><li class="fact"><i class="dot on" '
                      'aria-hidden="true"></i><span>Admin</span></li></ul>', page)
        self.assertIn('<h3 id="tile-network"><i class="dot on" aria-hidden="true"></i>', page)
        self.client.get("/lang/ko")
        self.assertIn("<span>사이트 2개</span>", self.client.get("/admin/server").text)
        # The game service quiet past FRESH: its lamp pink, and the tile's.
        rows(time.time() - presence.FRESH - 5)
        page = self.client.get("/admin/server").text
        self.assertIn('<li class="fact"><i class="dot bad" aria-hidden="true"></i><span>게임</span></li>', page)
        self.assertIn('<h3 id="tile-network"><i class="dot bad" aria-hidden="true"></i>', page)

    def test_a_new_draft_opens_at_the_first_step_whatever_step_the_address_names(self):
        # SET-34: an address kept from before (its draft left too long, another admin's) or one naming a step alone.
        for address, first in (("/admin/server?flow=database&step=check&draft=gone", "kind"),
                               ("/admin/server?flow=database&step=review", "kind"),
                               ("/admin/server?flow=ports&step=review&draft=gone", "ports"),
                               ("/admin/server?flow=metrics&step=review", "turn"),
                               ("/admin/server?flow=trust&step=review&draft=gone", "file")):
            page = self.page(address)
            self.assertEqual(self.at(page), first, address)
            # Nothing typed in a new draft: no step marked done before it.
            self.assertNotIn('<li class="done">', page, address)

    def test_no_step_shows_more_than_ten_fields_and_no_secret_is_written_back(self):
        # SET-26: every step of each flow, its folded parts all open: ten fields at most; a secret typed (the database's
        # password, a client key, a token of one's own) in no page after it.
        from unittest import mock
        tried = {"ok": True, "kind": "postgresql", "address": "db", "ms": 3, "version": "17.6", "tls": True,
                 "tables": True}
        secret = "Pw-Never-8"
        pages = []
        with mock.patch.object(server_tab, "test_database", lambda site, given: dict(tried)), \
                mock.patch("opendmt3.server.db.copy.holds", lambda config: {"version": None, "rows": 0, "tables": {}}):
            pages += self.flow("database", {"kind": "mysql"},
                               {"database.host": "db", "database.password": secret})
            pages += self.flow("ports", {}, {})
            pages += self.flow("metrics", {"on": "on"}, {"token_way": "own", "metrics.token": "Tok-Never-9"})
            pages += self.flow("trust")
        for page in pages:
            sheet = page[page.find('<aside class="wizard-sheet"'):]
            every = re.findall(r'<input (?![^>]*type="(?:hidden|radio|checkbox)")[^>]*name="([^"]+)"', sheet) + \
                re.findall(r'<textarea [^>]*name="([^"]+)"', sheet)
            self.assertLessEqual(len(every), 10, (self.at(page), every))
            self.assertNotIn(secret, page)
        # The token of one's own is shown in the example of the step that keeps it (to copy), never on the tab.
        self.assertNotIn("Tok-Never-9", self.page())

    def test_a_server_without_its_address_is_refused_on_the_sheet_and_nothing_is_kept(self):
        # SET-13
        where = self.flow("database", {"kind": "postgresql"}, {"database.host": ""})[-1]
        self.assertEqual(self.at(where), "where")
        self.assertIn('<p class="field-error" id="w-database-host-said">Server is empty.</p>', where)
        self.assertIn('name="database.host" value="" ', where.replace('value="">', 'value="" >'))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "settings.json")))
        # A form without the page's token: nothing kept, and the page says why.
        sent = dict(re.findall(r'<input type="hidden" name="(flow|step|draft)" value="([^"]*)"', where))
        r = self.client.post("/admin/server", data=dict(sent, action="wizard", go="next", csrf="x",
                                                        **{"database.host": "h"}))
        self.assertIn(strings.words("en")("form.expired"), r.text)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "settings.json")))

@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class CopySheetTest(PageHelpers, ApiBase):
    """The Copy sheet and its job on the page: what it copies from and to and what the target holds, the job started
    and followed, each table's rows on both sides once done; a target that does not answer, nothing to copy to."""


    def keep_a_server(self):
        server_tab.change(self.site, {"database.kind": "postgresql", "database.host": "127.0.0.1",
                                      "database.port": 9, "database.name": "opendmt3", "database.user": "opendmt3"})

    def test_a_copy_is_started_followed_and_its_rows_said_on_both_sides(self):
        # SET-14
        import time
        from unittest import mock
        from starlette.testclient import TestClient
        from opendmt3.server.db import config as dbconfig
        target = os.path.join(self.tmp, "copy-target", "openDMT3.sqlite")
        tried = {"ok": True, "kind": "postgresql", "address": "db", "ms": 3, "version": "17.6", "tls": False,
                 "tables": True}
        # An SQLite file of the test's in the place of the server (the copy to each server is test_copy.py's); one loop
        # for every request, as the job's task outlives the request that started it.
        with mock.patch.object(server_tab, "test_database", lambda site, given: tried), \
                mock.patch.object(server_tab, "_pending", lambda settings, given: dbconfig.Config("sqlite", path=target)), \
                TestClient(self.app, client=("203.0.113.5", 50000)) as client:
            self.sign_in(client, "BOSS")
            self.client = client
            pages = self.flow("database", {"kind": "postgresql"},
                              {"database.host": "db", "database.name": "opendmt3", "database.user": "opendmt3"})
            check = pages[-1]
            self.assertIn('<span class="check-words">Empty</span>', check)
            self.assertNotIn('name="replace"', check)
            running = self.step(check, {})
            self.assertEqual(self.at(running), "try")
            job_id = re.search(r'data-job="([0-9a-f]+)"', running).group(1)
            for _ in range(200):
                job = client.get("/admin/jobs/" + job_id).json()
                if job["state"] != "running":
                    break
                time.sleep(0.05)
            self.assertEqual(job["state"], "done", job)
            draft = re.search(r'name="draft" value="([^"]*)"', running).group(1)
            page = self.page("/admin/server?flow=database&step=try&draft=%s" % draft)
            # Its line with its lamp lit (no toast that goes), each table's rows folded under it.
            self.assertIn('<i class="dot on" aria-hidden="true"></i><span>The copy works: all %s rows went in, then '
                          'were rolled back.' % "{:,}".format(job["result"]["rows"]), page)
            self.assertIn('<table class="table copy-counts">', page)
            self.assertIn("<code>accounts</code>", page)
            self.assertIn('<td class="num" data-label="Rows it took">', page)
            self.assertNotIn('value="next" disabled', page)
            # The copy's backup is in the Backups list; the change log says where it went.
            self.assertIn(job["result"]["backup"], os.listdir(os.path.join(self.tmp, "backups")))
            for _ in range(100):
                if any("tried the copy to" in line for line in self.changes()):
                    break
                client.get("/admin/jobs/" + job_id)
                time.sleep(0.05)
            self.assertTrue(any("tried the copy to" in line for line in self.changes()))

    def test_a_target_that_does_not_answer_or_none_at_all(self):
        # SET-15
        from unittest import mock
        from opendmt3.server.db import copy as dbcopy
        tried = {"ok": True, "kind": "postgresql", "address": "db", "ms": 3, "version": "17.6", "tls": False,
                 "tables": True}
        given = {"database.host": "db", "database.name": "opendmt3", "database.user": "opendmt3"}
        # A target that holds openDMT3's data: its rows said, and the move goes on only once its replace is ticked.
        with mock.patch.object(server_tab, "test_database", lambda site, given: tried), \
                mock.patch.object(dbcopy, "holds", lambda config: {"version": 14, "rows": 1234, "tables": {}}):
            check = self.flow("database", {"kind": "postgresql"}, given)[-1]
            self.assertIn("openDMT3&#39;s data already: 1,234 rows", check)
            self.assertIn('<input type="checkbox" name="replace" value="on">', check)
            again = self.step(check, {})
            self.assertEqual(self.at(again), "check")
            self.assertIn("That database holds openDMT3&#39;s data already.", again)
        # A target whose holdings cannot be read: said in its row, Check again the main key (no Next).
        with mock.patch.object(server_tab, "test_database", lambda site, given: tried), \
                mock.patch.object(dbcopy, "holds", mock.Mock(side_effect=OSError("it went away"))):
            check = self.flow("database", {"kind": "postgresql"}, given)[-1]
            self.assertIn('<span class="check-words">it went away</span>', check)
            self.assertIn('<button class="btn primary" name="go" value="again">Check again</button>', check)
            self.assertNotIn('value="next"', check)

    def test_a_server_on_a_database_server_goes_to_another_only_once_the_data_is_there(self):
        # SET-42: the connection's change of a server that runs on a database server: the same database another way
        # passes as it is; another one must hold openDMT3's data, as the start that opens it copies none. Before, an
        # empty one passed every check, and the next start refused to run.
        from unittest import mock
        from opendmt3.server import switch
        from opendmt3.server.db import config as dbconfig, copy as dbcopy
        running = dbconfig.parse("postgresql://opendmt3@db/opendmt3", password="made-up")
        switch.record(self.tmp, running)
        self.site.settings = st.Settings(self.tmp, argv=(), environ={})
        server_tab.change(self.site, {"database.kind": "postgresql", "database.host": "db", "database.name": "opendmt3",
                                      "database.user": "opendmt3"})
        self.site.settings.opened = running
        tried = {"ok": True, "kind": "postgresql", "address": "db", "ms": 3, "version": "17.6", "tls": False,
                 "tables": True}
        given = {"database.name": "opendmt3", "database.user": "opendmt3"}
        with mock.patch.object(server_tab, "test_database", lambda site, given: tried):
            for host, rows, passes, words in (
                    ("db", 1234, True, None), ("db.example", 1234, True, "openDMT3&#39;s data: 1,234 rows"),
                    ("db.example", 0, False, "None of openDMT3&#39;s data. The players and plays are in the database in "
                                             "use now: move them there first, with that database&#39;s own tools.")):
                with self.subTest(host=host, rows=rows), \
                        mock.patch.object(dbcopy, "holds", lambda config: {"version": 14, "rows": rows, "tables": {}}):
                    check = self.flow("database", dict(given, **{"database.host": host}))[-1]
                    self.assertEqual(self.at(check), "check")
                    self.assertEqual('name="go" value="next"' in check, passes)
                    if words:
                        self.assertIn('<span class="check-words">%s</span>' % words, check)
                    # Never a Replace: nothing is copied into it.
                    self.assertNotIn('name="replace"', check)
                    self.assertEqual(self.at(self.step(check, {})), "review" if passes else "check")

    def test_a_start_that_did_not_switch_says_why_on_the_database_row(self):
        # SET-16
        from opendmt3.server import switch
        self.keep_a_server()
        url = "postgresql://opendmt3@127.0.0.1:9/opendmt3"
        english = "the target holds openDMT3's data already (12 rows): copy with replace to put this data in its place"
        switch._write(self.tmp, switch.FAILED, {"to": url + " (password set)", "why": english, "at": 1, "url": url,
                                                "user": "opendmt3", "name": "opendmt3", "code": "holds_data",
                                                "values": {"rows": 12}})
        page = self.client.get("/admin/server").text
        # Why in the reader's words, and its one step: the database's flow, which the settings file lets change it.
        # The database as the flow's steps name it (not its address, which breaks inside itself on a phone).
        self.assertIn("The last start did not move the data to PostgreSQL 127.0.0.1:9/opendmt3 and runs on this "
                      "PC&#39;s file: that database holds openDMT3&#39;s data already (12 rows); to put this PC&#39;s "
                      "data in its place, choose to replace it in Move the database</p>", page)
        self.assertIn("<strong>SQLite</strong>", page)
        # In Korean every word of it Korean: the log's English, and its note on the password, never on the page.
        self.client.get("/lang/ko")
        page = self.client.get("/admin/server").text
        self.assertIn("지난 시작에서 데이터를 PostgreSQL 127.0.0.1:9/opendmt3에 옮기지 못해 이 PC의 파일로 돌고 "
                      "있습니다. 그곳에 openDMT3 데이터가 이미 12행 있습니다. 이 PC의 데이터로 바꾸려면 데이터베이스 "
                      "옮기기에서 바꾸기를 고르세요.</p>", page)
        self.assertNotIn("copy with replace", page)
        self.assertNotIn("(password set)", page)
        # Where the environment names the database (no flow to tick it in), the run on the file it served from (as
        # the start leaves it when its switch failed): the command that allows it, by itself.
        from opendmt3.server.db import config as dbconfig
        self.site.settings = st.Settings(self.tmp, argv=(), environ={"OPENDMT3_DATABASE": url,
                                                                     "OPENDMT3_DB_PASSWORD": "made-up"})
        self.site.settings.opened = dbconfig.Config("sqlite", path=switch.sqlite_file(self.tmp))
        page = self.client.get("/admin/server").text
        self.assertIn("이 PC의 데이터로 바꾸려면 서버가 도는 곳에서 아래 명령을 한 번 실행하고 서버를 다시 켜세요.</span>"
                      '<code>python <span class="option">-m</span> opendmt3.server <span class="option">--data</span> %s '
                      '<span class="option">--copy-database</span> %s <span class="option">--replace</span></code></p>'
                      % (os.path.abspath(self.tmp), url), page)
        self.assertIn('<p class="alert bad has-code">', page)
        # A record of an older version (no code, the log's English alone): where the log says why, not its English.
        switch._write(self.tmp, switch.FAILED, {"to": url + " (password set)", "why": english, "at": 1})
        page = self.client.get("/admin/server").text
        self.assertIn("지난 시작에서 데이터를 %s에 옮기지 못해 이 PC의 파일로 돌고 있습니다. 까닭은 로그에 있습니다.</p>"
                      % url, page)
        self.assertNotIn("the target holds", page)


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
        self.assertIn('<p class="tile-sentence">The system&#39;s authorities only</p>', page)
        sheet = self.flow("trust")[0]
        # A drop zone for the file (the browser's own field under it), the paste folded.
        self.assertEqual(self.shown(sheet), ["file"])
        self.assertIn('<textarea id="w-pem" name="pem"', sheet)
        review = self.step(sheet, {"pem": self.ca.cert_pem})
        self.assertEqual(self.at(review), "review")
        self.assertIn('<p class="cert-subject">Made-up Arcade Root CA</p>', review)
        self.assertIn("Self-signed", review)
        self.assertRegex(review, r'<span class="cert-bar" role="img" aria-label="\d+ days left"><i style="width: ')
        done = self.step(review, {})
        self.assertIn("Trusted: Made-up Arcade Root CA.", done)
        self.assertTrue(any("trusted the authority Made-up Arcade Root CA" in line for line in self.changes()))
        page = self.page("/admin/server?more=trust")
        self.assertIn('<p class="tile-sentence">The system&#39;s authorities and 1 added</p>', page)
        self.assertRegex(page, r'<p class="row-label">Made-up Arcade Root CA</p>\s*<div class="row-body">\s*'
                               r'<div class="row-value">\s*'
                               r'<p class="fact"><i class="dot on" aria-hidden="true"></i><span>Valid until ')
        self.assertIn("Self-signed · SHA-256 ", page)
        self.assertIn('value="trust_remove">Remove</button>', page)
        # The same one again, by a file: known already, said on the step.
        again = self.flow("trust")[0]
        again = self.step(self.step(again, {}, files={"file": ("ca.pem", self.ca.cert_pem.encode(),
                                                                "application/x-pem-file")}), {})
        self.assertIn("Made-up Arcade Root CA is trusted already.", again)
        # Removed in its row.
        fingerprint = re.search(r'name="fingerprint" value="([0-9a-f]{64})"', page).group(1)
        page = self.post({"action": "trust_remove", "fingerprint": fingerprint}).text
        self.assertIn("No longer trusted: Made-up Arcade Root CA.", page)
        self.assertIn('<p class="tile-sentence">The system&#39;s authorities only</p>', page)

    def test_an_authority_with_a_serial_outside_rfc_5280_is_taken_and_said_with_the_next_step(self):
        # SET-31: a Samba domain's own authority (its serial number 0).
        domain = self.fx.authority(self.made, "Made-up Domain CA", serial=0, name="dc")
        review = self.step(self.flow("trust")[0], {"pem": domain.cert_pem})
        self.assertEqual(self.at(review), "review")
        said = ("Its serial number (0) is outside the standard (RFC 5280): it works now, but later versions will not "
                "read it. Next: replace it with your organisation&#39;s authority (for a Samba domain, make a new "
                "self-issued one) and add that certificate.")
        self.assertIn('<p class="fact cert-note"><i class="dot wait" aria-hidden="true"></i><span>%s</span></p>' % said,
                      review)
        done = self.step(review, {})
        self.assertIn("Trusted: Made-up Domain CA.", done)
        # Its row: amber while it works, the same words under it; in Korean too.
        page = self.page("/admin/server?more=trust")
        self.assertRegex(page, r'<p class="row-label">Made-up Domain CA</p>\s*<div class="row-body">\s*'
                               r'<div class="row-value">\s*<p class="fact"><i class="dot wait" aria-hidden="true">')
        self.assertIn('<p class="row-note">%s</p>' % said, page)
        self.client.get("/lang/ko")
        page = self.page("/admin/server?more=trust")
        self.assertIn("일련번호(0)가 규격(RFC 5280)에 맞지 않습니다. 지금은 쓸 수 있지만 다음 판부터 읽히지 않게 됩니다. "
                      "다음 한 걸음: 조직의 인증 기관으로 바꾸고(Samba 도메인이면 자체 발급 인증 기관을 새로 만들어) 그 "
                      "인증서를 넣으세요.", page)

    def test_what_is_no_authority_is_refused_on_the_sheet_in_the_readers_words(self):
        # SET-20
        leaf = self.fx.signed(self.made, self.ca)
        page = self.flow("trust", {"pem": leaf.cert_pem})[-1]
        self.assertEqual(self.at(page), "file")
        self.assertIn("localhost is a server&#39;s own certificate, not a certificate authority: add the authority "
                      "that signed it.", page)
        self.client.get("/lang/ko")
        page = self.flow("trust", {"pem": "hello"})[-1]
        self.assertIn("인증서가 없습니다.", page)
        page = self.flow("trust", {})[-1]
        self.assertIn("파일도 텍스트도 없습니다.", page)

    def test_amber_in_its_last_days_the_deployments_fixed_and_the_databases_own_beside(self):
        # SET-21
        soon = self.fx.authority(self.made, "Ending Made-up CA", days=10, name="soon")
        from opendmt3.server import trust
        trust.add(self.tmp, soon.cert_pem)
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

        def refusing(code, message, at="sign_in", refusal=None):
            """A database server that refuses with its own code as it signs in, or at the first table made (at), or
            one the dialect refuses as it is (refusal: an errors.Unsupported)."""
            class Words:
                """The dialect's own, as the real one gives it."""
                server = staticmethod(lambda connection: (150000, "PostgreSQL 15.0", "UTF8"))

                @staticmethod
                def refusal(connection):
                    return refusal

            class Signed:
                """A connection signed in: its first table refused."""
                def __enter__(self):
                    return self

                def __exit__(self, *exc):
                    return False

                def _raw_now(self):
                    return None

                def execute(self, sql, parameters=()):
                    raise errors.Refused(message, code=code, dialect="postgresql")

            class Refusing:
                def __init__(self, config, dialect):
                    self.dialect = Words

                def connect(self, role):
                    if at == "sign_in":
                        raise errors.Refused(message, code=code, dialect="postgresql")
                    return Signed()

                def may_make(self):
                    return False

                # The commands, as the real ones give them (a database not there: one the account may not make; no
                # right on it; no right to make tables).
                def make_command(self):
                    return "CREATE ...;"

                def access_command(self):
                    return "no_access_or_missing" if code == "1044" else "no_access", "GRANT ...;"

                def grant_command(self):
                    return "GRANT CREATE ON SCHEMA public TO dj;", "public_create"

                def close(self):
                    pass
            return Refusing

        said = {}
        for code, problem in (("28P01", "password"), ("3D000", "no_database"), ("1045", "password"),
                              ("1044", "no_access_or_missing"), ("42501", "no_access"), ("1130", "not_allowed"),
                              ("28000", "not_allowed")):
            with mock.patch.object(servers, "Database", refusing(code, "the server's own words")), \
                    mock.patch.object(db, "dialect_for", lambda kind: object()):
                found = server_tab.test_database(self.site, given)
            self.assertEqual((found["ok"], found["sign_in_problem"], found["user"], found["name"], found["reason"]),
                             (False, problem, "dj", "made", "the server's own words"), code)
            said[code] = found
        # Signed in, no right to make tables (42501, PostgreSQL 15's public schema): the right and the command.
        with mock.patch.object(servers, "Database", refusing("42501", "permission denied for schema public",
                                                             at="table")), \
                mock.patch.object(db, "dialect_for", lambda kind: object()):
            denied = server_tab.test_database(self.site, given)
        self.assertNotIn("sign_in_problem", denied)
        self.assertEqual(denied["no_tables"], {"right": "public_create",
                                               "command": "GRANT CREATE ON SCHEMA public TO dj;"})
        # Refused as it is (too old): its code and values, for the reader's words.
        old = errors.Unsupported("PostgreSQL 12.22 is older than 13 ...", code="too_old", dialect="postgresql",
                                 values={"kind": "PostgreSQL", "version": "12.22", "oldest": "13"})
        with mock.patch.object(servers, "Database", refusing(None, "", at="table", refusal=old)), \
                mock.patch.object(db, "dialect_for", lambda kind: object()):
            aged = server_tab.test_database(self.site, given)
        self.assertEqual((aged["error"], aged["refusal"]["code"]), ("unsupported", "too_old"))
        # A code the page has no words of: the server's own words, as before.
        with mock.patch.object(servers, "Database", refusing("42P01", "permission denied for schema public")), \
                mock.patch.object(db, "dialect_for", lambda kind: object()):
            found = server_tab.test_database(self.site, given)
        self.assertNotIn("sign_in_problem", found)
        w = strings.words("en")
        self.assertEqual(server_tab._tested(w, said["28P01"])["text"],
                         "PostgreSQL refused it: the password is not the one dj signs in with, or the server has no "
                         "user dj")
        self.assertIn("permission denied for schema public", server_tab._tested(w, found)["text"])
        self.assertEqual(server_tab._tested(w, aged)["text"].split(": ", 1)[1],
                         "PostgreSQL 12.22 is older than 13, the oldest openDMT3 runs on: upgrade the server, or keep "
                         "the SQLite file")
        k = strings.words("ko")
        # A database not there that the account may not make, no right on it, no right to make tables: the one
        # command the server's admin runs.
        self.assertEqual(server_tab._tested(k, said["3D000"])["text"].split(": ", 1)[1],
                         "made 데이터베이스가 없고 dj 계정은 만들 수 없습니다. 서버 관리자 계정으로 실행하세요: CREATE ...;")
        self.assertEqual(server_tab._tested(k, said["1044"])["text"].split(": ", 1)[1],
                         "dj 계정이 made 데이터베이스를 열 수 없거나 아직 그 데이터베이스가 없습니다. 서버 관리자 계정으로 "
                         "실행하세요: GRANT ...;")
        self.assertEqual(server_tab._tested(k, said["42501"])["text"].split(": ", 1)[1],
                         "dj 계정은 made 데이터베이스에 접속할 수 없습니다. 서버 관리자 계정으로 made에서 실행하세요: "
                         "GRANT ...;")
        self.assertEqual(server_tab._tested(k, denied)["text"].split(": ", 1)[1],
                         "dj 계정은 made에 표를 만들 수 없습니다(public 스키마의 CREATE 권한 필요). 서버 관리자 계정으로 "
                         "made에서 실행하세요: GRANT CREATE ON SCHEMA public TO dj;")
        self.assertEqual(server_tab._tested(k, aged)["text"].split(": ", 1)[1],
                         "PostgreSQL 12.22에서는 돌지 않습니다. 13 이상으로 서버를 올리거나 SQLite 파일을 계속 쓰세요")

    def test_a_tls_failure_is_said_in_words_on_the_tests_line(self):
        # SET-22
        from unittest import mock
        found = {"ok": False, "kind": "postgresql", "error": "refused", "tls_problem": "name_mismatch", "host": "db",
                 "reason": "the server's certificate is for another name than db"}
        server = {"database.host": "db", "database.name": "n", "database.user": "u", "database.tls": "verify"}
        with mock.patch.object(server_tab, "test_database", lambda site, given: found):
            page = self.flow("database", {"kind": "postgresql"}, server)[-1]
            self.assertRegex(page, r'<span class="check-name">Encryption</span><span class="check-words">the '
                                   r'server&#39;s certificate is for another name than db</span>')
            self.client.get("/lang/ko")
            page = self.flow("database", {"kind": "postgresql"}, server)[-1]
            self.assertIn("서버 인증서가 db 이름의 것이 아닙니다", page)

    def test_a_client_certificate_is_kept_with_its_key_checked_and_never_shown(self):
        # SET-23
        client = self.fx.signed(self.made, self.ca, common="opendmt3", client=True, name="client")
        another = self.fx.signed(self.made, self.ca, common="another", client=True, name="another")
        server = {"database.host": "db", "database.name": "n", "database.user": "u", "database.tls": "verify"}
        where = self.flow("database", {"kind": "postgresql"},
                          dict(server, **{"database.tls_cert": client.cert_pem, "database.tls_key": another.key_pem}))[-1]
        self.assertEqual(self.at(where), "where")
        self.assertIn("The client key does not match the client certificate.", where)
        # Advanced opened at those fields, the key never written back.
        self.assertRegex(where, r'<details class="step-advanced" open>')
        self.assertNotIn("PRIVATE KEY", where)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "secrets.json")))
        # Its own key: on to the checks (refused here: no server), then kept through the flow's last step.
        from unittest import mock
        tried = {"ok": True, "kind": "postgresql", "address": "db", "ms": 3, "version": "17.6", "tls": True,
                 "tables": True}
        from opendmt3.server import switch
        from starlette.testclient import TestClient
        with mock.patch.object(server_tab, "test_database", lambda site, given: tried), \
                mock.patch("opendmt3.server.db.copy.holds", lambda config: {"version": None, "rows": 0, "tables": {}}), \
                mock.patch.object(switch, "try_copy", lambda data, target, replace=False: {
                    "rows": 1, "tables": [], "backup": "b.sqlite", "dry_run": True}), \
                TestClient(self.app, client=("203.0.113.5", 50000)) as looping:
            # One loop for every request: the try's job outlives the request that started it.
            self.sign_in(looping, "BOSS")
            self.client = looping
            draft = re.search(r'name="draft" value="([^"]*)"', where).group(1)
            where = self.page("/admin/server?flow=database&step=where&draft=%s" % draft)
            check = self.step(where, {"database.tls_key": client.key_pem})
            self.assertEqual(self.at(check), "check")
            tried_page = self.step(check, {})
            import time
            for _ in range(100):
                if "The copy works" in tried_page:
                    break
                time.sleep(0.05)
                tried_page = self.page(re.sub(r"#.*", "", "/admin/server?flow=database&step=try&draft=" + re.search(
                    r'name="draft" value="([^"]*)"', check).group(1)))
            done = self.step(self.step(tried_page, {}), {})
            self.assertEqual(self.at(done), "done")
        with open(os.path.join(self.tmp, "secrets.json"), encoding="utf-8") as f:
            self.assertIn("PRIVATE KEY", json.load(f)["database.tls_key"])
        where = self.flow("database", {"kind": "postgresql"})[-1]
        self.assertNotIn("PRIVATE KEY", where)
        self.assertNotIn(client.cert_pem.splitlines()[1], where)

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


class RefusalRowTest(unittest.TestCase):
    """SET-33: a refusal that carries a command, on the checks' row: its sentence the start of the Test's one line (in
    Korean and English), where the command is said, and the command's statements a line each in the box."""

    def test_the_rows_sentence_is_the_lines_own_and_the_command_goes_in_the_box(self):
        values = {"name": "odt3", "user": "dj", "command": "GRANT ...;", "right": "CREATE", "encoding": "LATIN1"}
        for lang in ("en", "ko"):
            w = strings.words(lang)
            for code in server_tab.BELOW:
                full, row = w("db.refusal." + code, **values), w("db.refusal.%s.row" % code, **values)
                self.assertTrue(full.startswith(row.rstrip(".")), (lang, code))
        found = {"sign_in_problem": "no_access_or_missing", "user": "dj", "name": "odt3",
                 "command": "CREATE DATABASE IF NOT EXISTS `odt3` CHARACTER SET utf8mb4; GRANT ALL PRIVILEGES ON "
                            "`odt3`.* TO 'dj'@'%';"}
        words, command = server_tab.refusal_row(strings.words("en"), found)
        self.assertEqual(words, "dj may not open the database odt3, or it is not there yet; as the server's admin, run "
                                "the command below")
        self.assertEqual(server_tab.command_lines(command), "CREATE DATABASE IF NOT EXISTS `odt3` CHARACTER SET "
                                                            "utf8mb4;\nGRANT ALL PRIVILEGES ON `odt3`.* TO 'dj'@'%';")
        # A refusal with no command of its own (a password), or a database the account may make: no box.
        self.assertIsNone(server_tab.refusal_row(strings.words("en"), {"sign_in_problem": "password"}))
        self.assertIsNone(server_tab.refusal_row(strings.words("en"), {"sign_in_problem": "no_database",
                                                                       "may_make": True, "command": "CREATE ..."}))


class HeadingSizesTest(unittest.TestCase):
    """SET-38: a Korean page's step question and a tile's name as large as an English page's: Korean's own h3 rule
    (body.lang-ko h3, 15 px) is more particular than a class alone, and drew both at 15 px over words of 17."""

    def test_a_korean_pages_step_question_and_tile_names_are_as_large_as_an_english_ones(self):
        from tests.server.test_shared_parts import CSS, css_rules, rule_of
        with open(CSS, encoding="utf-8") as f:
            css = f.read()
        rules, phone = css_rules(css), css_rules(css, "(max-width: 760px)")

        def size(declarations):
            # The size in px of a rule's font shorthand, or of its font-size.
            return int(re.search(r"(\d+)px", declarations.get("font") or declarations["font-size"]).group(1))
        # The step's question: its headline at 24 px (20 on a phone), in Korean as in English.
        self.assertEqual(size(rule_of(rules, "body.lang-ko .step-question")), 24)
        self.assertEqual(rule_of(rules, "body.lang-ko .step-question"), rule_of(rules, ".step-question"))
        self.assertEqual(rule_of(phone, "body.lang-ko .step-question"), {"font-size": "20px"})
        # A tile's name: never smaller than its sentence under it, in Korean as in English.
        self.assertEqual(rule_of(rules, "body.lang-ko .tile-head h3"), rule_of(rules, ".tile-head h3"))
        self.assertGreaterEqual(size(rule_of(rules, "body.lang-ko .tile-head h3")),
                                size(rule_of(rules, ".tile-sentence")))


class SwitchFailedWordsTest(unittest.TestCase):
    """SET-39: the last start's failed switch in the reader's words by its refusal's code (a target that holds data,
    no answer, a first start's refusal, a dialect's, a sign-in's), never the log's English nor its note on the
    password; a target that holds data with its one step (the flow's tick, or the command by who runs the server);
    a record with no code, or values that do not fill its line, where the log says why."""

    BASE = {"to": "postgresql://dj@db:5432/odt3 (password set)", "url": "postgresql://dj@db:5432/odt3", "user": "dj",
            "name": "odt3", "why": "made-up English of the log", "at": 1}
    CODES = {"holds_data": {"rows": 1234}, "gone": {},
             "not_made": {"name": "odt3", "user": "dj", "command": "CREATE DATABASE odt3;"},
             "no_tables": {"name": "odt3", "user": "dj", "right": "public_create",
                           "command": "GRANT CREATE ON SCHEMA public TO dj;"},
             "too_old": {"kind": "PostgreSQL", "version": "12.22", "oldest": "13"}, "28P01": {}}

    def test_each_code_in_the_readers_words_with_its_one_step(self):
        for lang in ("en", "ko"):
            w = strings.words(lang)
            for code, values in self.CODES.items():
                text, command = server_tab.switch_failed_words(w, dict(self.BASE, code=code, values=values), False,
                                                               "data")
                # The address as written, never the log's English or its note on the password; no command.
                self.assertIn("PostgreSQL db:5432/odt3", text, (lang, code))
                self.assertNotIn("made-up English", text, (lang, code))
                self.assertNotIn("(password set)", text, (lang, code))
                self.assertIsNone(command, (lang, code))
                if lang == "ko":
                    # Korean words throughout: no English sentence's words (a command's are in capitals).
                    self.assertIsNone(re.search(r"\b(the|and|to|of|may|not|it|holds)\b", text), (code, text))
        w = strings.words("en")
        self.assertIn("1,234 rows); to put this PC's data in its place, choose to replace it in Move the database",
                      server_tab.switch_failed_words(w, dict(self.BASE, code="holds_data", values={"rows": 1234}),
                                                     False, "data")[0])

    def test_a_target_that_holds_data_where_the_environment_names_it_gives_the_command_by_who_runs_the_server(self):
        w = strings.words("en")
        held = dict(self.BASE, code="holds_data", values={"rows": 3})
        url = self.BASE["url"]
        for kind, command in (("docker", "./dmt3 copy-database %s --replace" % url),
                              ("standalone", "opendmt3-server copy-database %s --replace" % url),
                              ("python", "python -m opendmt3.server --data %s --copy-database %s --replace"
                               % (os.path.abspath("data"), url)),
                              (None, "python -m opendmt3.server --data %s --copy-database %s --replace"
                               % (os.path.abspath("data"), url))):
            text, given = server_tab.switch_failed_words(w, held, True, "data", kind)
            self.assertEqual(given, command, kind)
            self.assertTrue(text.endswith("run the command below once where the server runs, then restart it"), text)

    def test_a_record_with_no_code_or_values_that_do_not_fill_its_line_says_where_the_log_is(self):
        for missed in (dict(self.BASE), dict(self.BASE, code="too_old", values={}),
                       dict(self.BASE, code="made-up", values={})):
            text, command = server_tab.switch_failed_words(strings.words("en"), missed, False, "data")
            self.assertEqual((text, command), ("The last start did not move the data to PostgreSQL db:5432/odt3 "
                                               "and runs on this PC's file: the log says why", None))


if __name__ == "__main__":
    unittest.main()
