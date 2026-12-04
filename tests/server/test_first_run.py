"""A server's first run as a first-time person meets it: the owner's first-run page and every first visit in the
browser's own language, the empty server's pages saying their state, and the first steps on the Status tab."""

import re
import unittest

from tests.server.test_web import WEB, WebBase

# What a Korean browser sends (Chrome and Edge on a Korean Windows), and an English one.
KOREAN = "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7"
ENGLISH = "en-US,en;q=0.9"


class BrowserLanguageTest(unittest.TestCase):
    """The site's language read from a browser's Accept-Language (common.browser_language), with no site to run."""

    def test_the_language_the_browser_puts_first_by_its_weights(self):
        from opendmt3.server.web.common import browser_language
        for header, language in (
                (KOREAN, "ko"), (ENGLISH, "en"),
                # English first, Korean after it: English.
                ("en-US,en;q=0.9,ko;q=0.8", "en"),
                # Korean weighed above an English listed first.
                ("en;q=0.5,ko", "ko"),
                # Equal weights: the first listed.
                ("ko;q=0.5,en;q=0.5", "ko"), ("en;q=0.5,ko;q=0.5", "en"),
                # A language the site does not have before Korean: Korean is the one it has.
                ("ja-JP,ja;q=0.9,ko;q=0.5", "ko"),
                # Neither, nothing, any language, both refused, a weight that is not a number: the site's own.
                ("ja", "en"), ("", "en"), (None, "en"), ("*", "en"), ("ko;q=0,en;q=0", "en"), ("ko;q=x", "en"),
                # A tag's case and its region are not the language.
                ("KO", "ko"), ("ko-kr", "ko"), (" ko ; q = 0.8 ", "ko")):
            self.assertEqual(browser_language(header), language, header)


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class FirstVisitLanguageTest(WebBase):
    """Every page in the browser's language until the visitor chooses one with the switch."""

    def test_the_owners_first_run_page_opens_in_the_browsers_language(self):
        # A server with no account, its first-run page opened on the server PC by a Korean browser.
        page = self.local.get("/owner", headers={"Accept-Language": KOREAN})
        self.assertEqual(page.status_code, 200)
        self.assertIn('<html lang="ko">', page.text)
        self.assertIn("운영자 계정 만들기", page.text)
        page = self.local.get("/owner", headers={"Accept-Language": ENGLISH})
        self.assertIn('<html lang="en">', page.text)
        self.assertIn("Make the owner&#39;s account", page.text)

    def test_a_first_visit_opens_in_the_browsers_language_and_says_it_varies_by_it(self):
        self.make()
        page = self.client.get("/signin", headers={"Accept-Language": KOREAN})
        self.assertIn('<html lang="ko">', page.text)
        # The switch shows Korean as the one on.
        self.assertIn('lang="ko" class="on">KOR</a>', page.text)
        # A cache between must keep the two languages' pages apart.
        self.assertIn("Accept-Language", page.headers["vary"])
        self.assertIn("Cookie", page.headers["vary"])
        # A browser in a language the site does not have: English.
        page = self.client.get("/signin", headers={"Accept-Language": "fr-FR,fr;q=0.9"})
        self.assertIn('<html lang="en">', page.text)

    def test_the_language_chosen_with_the_switch_wins_over_the_browsers(self):
        self.make()
        self.client.get("/lang/en", follow_redirects=False)
        page = self.client.get("/signin", headers={"Accept-Language": KOREAN})
        self.assertIn('<html lang="en">', page.text)
        self.client.get("/lang/ko", follow_redirects=False)
        page = self.client.get("/signin", headers={"Accept-Language": ENGLISH})
        self.assertIn('<html lang="ko">', page.text)


def broken_at_separators(path):
    """A path as the pages give it: escaped, with a place to break after each / or \\ and nowhere else."""
    from markupsafe import escape
    return "<wbr>".join(str(escape(part)) for part in re.split(r"(?<=[/\\])", path) if part)


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class PathLinesTest(WebBase):
    """A folder on the admin pages breaks after its separators (on a phone a long one took the page wider than the
    screen, or broke inside a name); the API's twin keeps its plain line."""

    def test_the_status_tabs_installer_line_breaks_its_folder_after_each_separator(self):
        from unittest import mock
        from opendmt3.server.services import first_steps, sources
        self.make("BOSS", admin=True)
        self.sign_in(self.client, "BOSS")
        # The first steps hidden: their installer's row says it while they show (FirstStepsTest), the list after.
        first_steps.hide(self.site.data_dir, "BOSS")
        # A server run as a program (in a container the line names a command instead): no installer to hand out.
        with mock.patch.object(sources, "in_container", lambda: False):
            page = self.client.get("/admin/status").text
            token = self.client.post("/api/v1/session", json={"login_id": "BOSS", "password": "pass1234"}).json()["token"]
            server = self.client.get("/api/v1/server", headers={"Authorization": "Bearer " + token}).json()
        line = page.split('<p class="alert look">No installer', 1)[1].split("</p>", 1)[0]
        self.assertIn(broken_at_separators(self.site.downloads), line)
        # Nowhere else: the file's name whole (escaped), the folder's names whole.
        self.assertIn("opendmt3-launcher-&lt;version&gt;-windows-x64-installer.exe in ", line)
        self.assertEqual(line.count("<wbr>"), len(re.findall(r"[/\\](?=.)", self.site.downloads)))
        # The API's line as plain words, the folder as it is.
        [installer] = [item for item in server["look"] if item["key"] == "installer"]
        self.assertIn(" in " + self.site.downloads + ".", installer["text"])
        self.assertNotIn("<wbr>", installer["text"])

    def test_the_server_tabs_data_folder_breaks_after_each_separator(self):
        self.make("BOSS", admin=True)
        self.sign_in(self.client, "BOSS")
        page = self.client.get("/admin/server").text
        self.assertIn('<code class="path">%s</code>' % broken_at_separators(self.site.data_dir), page)


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class EmptyStatesTest(WebBase):
    """A new server's pages say their state: nothing there yet, and where it comes from."""

    def make_crew(self, leader, name):
        """A crew led by `leader` (an account row), made through the crews' service as CREW makes it."""
        from opendmt3.server import db
        from opendmt3.server.services import crews
        connection = db.connect(self.site.db_path)
        try:
            return crews.Crews(connection).make(leader["id"], name, leader["login_id"])
        finally:
            connection.close()

    def test_the_admins_crews_tab_says_there_is_no_crew_yet_and_where_crews_come_from(self):
        self.make("BOSS", admin=True)
        self.sign_in(self.client, "BOSS")
        page = self.client.get("/admin/crews").text
        self.assertIn('<p class="muted small head-note">No crew yet: players make them under CREW on the players&#39; '
                      "site.</p>", page)
        self.client.cookies.set("opendmt3_lang", "ko")
        self.assertIn("아직 크루가 없습니다. 플레이어가 플레이어 사이트의 CREW에서 만듭니다.",
                      self.client.get("/admin/crews").text)
        # Once there is one, the head's figures and the list say it: no such line.
        self.make_crew(self.make(), "FIRST")
        page = self.client.get("/admin/crews").text
        self.assertNotIn("head-note", page)
        self.assertIn(">FIRST</a>", page)

    def test_crew_on_a_server_with_no_crew_pairs_the_form_with_the_top_crews_saying_there_is_none(self):
        self.make()
        self.sign_in(self.client)
        page = self.client.get("/crews").text
        grid = page.split('<section class="grid crews-page">', 1)[1].split("</section>", 1)[0]
        # Two cards side by side, as with crews: making one, and the top crews saying their state.
        self.assertEqual(re.findall(r'<div class="card ([^"]+)"', grid), ["make-crew", "k-list top-crews-none"])
        self.assertIn("<h3>Top crews</h3>", grid)
        # Its list drawn with its three places empty, never a card holding one line, and its state under it.
        self.assertEqual(re.findall(r'<span class="past-place place-(\d)">', grid), ["1", "2", "3"])
        self.assertIn('<p class="muted small cut">No crew yet: the first one made heads this list.</p>', grid)
        # No way to a ranking that has nothing in it yet.
        self.assertNotIn("/rankings/crews", grid)
        self.client.cookies.set("opendmt3_lang", "ko")
        self.assertIn("아직 크루가 없습니다. 처음 만드는 크루가 이 목록의 1위입니다.", self.client.get("/crews").text)
        # With the first crew, the list in its place.
        self.make_crew(self.make("KAI", dj="KAI"), "FIRST")
        page = self.client.get("/crews").text
        self.assertNotIn("top-crews-none", page)
        self.assertIn('class="past-top top-crews"', page)

    @staticmethod
    def tabs(page, row):
        """A Rankings page's row of tabs ("modes": what is ranked, "quiet": its views) as (class, label) pairs."""
        part = page.split('<nav class="tabs %s">' % row, 1)[1].split("</nav>", 1)[0]
        return re.findall(r'class="([^"]*)">([^<]+)</a>', part)

    def clear(self, player, mode):
        """One cleared stage of `player` (an account row) in `mode`, kept as the game server keeps it."""
        from opendmt3.server import db
        from opendmt3.server.services import records
        connection = db.connect(self.site.db_path)
        try:
            records.Records(connection).add(player["id"], "198.51.100.7:50000", mode, {
                "song": 4, "pattern": 1, "score": 812345, "counts": [0] * 7, "raw": bytes(47)})
        finally:
            connection.close()

    def test_rankings_on_a_new_server_open_on_stars_empty_board_with_pop_beside_it(self):
        nova = self.make()
        self.sign_in(self.client)
        page = self.client.get("/rankings").text
        # STAR chosen, POP beside it, then the crews': no lone tab standing unchosen over the board's line.
        self.assertEqual(self.tabs(page, "modes"), [("mode-0 on", "STAR"), ("mode-1", "POP"), ("mode-2", "CLUB"), ("", "Crews")])
        # STAR's views, Total chosen, and its empty board said on the ranking's own line.
        self.assertEqual(self.tabs(page, "quiet"), [("on", "Total"), ("", "Best 30 average"), ("", "This week"),
                                                    ("", "This month"), ("", "By song")])
        self.assertIn('<p class="page-note muted small">No cleared stage yet.</p>', page)
        # Every view of either mode opens, saying its own empty state.
        for path, line in (("/rankings?mode=1&by=total", '<p class="page-note muted small">No cleared stage yet.</p>'),
                           ("/rankings?mode=0&by=best30", '<span class="note-more">No cleared stage yet.</span>'),
                           ("/rankings?mode=0&by=week",
                            '<span class="note-more">No cleared stage in this mode this week yet.</span>'),
                           ("/rankings?mode=1&by=month",
                            '<span class="note-more">No cleared stage in this mode this month yet.</span>'),
                           ("/rankings/songs?mode=0&pattern=1",
                            '<p class="page-note muted small">No song cleared on this pattern yet.</p>'),
                           ("/rankings/songs?mode=2",
                            '<p class="page-note muted small">No set cleared yet.</p>'),
                           ("/rankings/crews", '<p class="page-note muted small">No crew yet.</p>')):
            answer = self.client.get(path)
            self.assertEqual(answer.status_code, 200, path)
            self.assertIn(line, answer.text, path)
            # The modes' tabs on every one of them, Crews' page included.
            self.assertEqual([label for _, label in self.tabs(answer.text, "modes")], ["STAR", "POP", "CLUB", "Crews"], path)
        self.client.cookies.set("opendmt3_lang", "ko")
        page = self.client.get("/rankings").text
        self.assertEqual(self.tabs(page, "modes"), [("mode-0 on", "STAR"), ("mode-1", "POP"), ("mode-2", "CLUB"), ("", "크루")])
        self.assertIn('<p class="page-note muted small">아직 클리어한 스테이지가 없습니다.</p>', page)
        self.client.cookies.set("opendmt3_lang", "en")
        # A server whose first clear is POP's opens on POP (the first mode played, as the API's ranking), STAR beside.
        self.clear(nova, 1)
        self.assertEqual(self.tabs(self.client.get("/rankings").text, "modes"),
                         [("mode-0", "STAR"), ("mode-1 on", "POP"), ("mode-2", "CLUB"), ("", "Crews")])
        # With STAR's first clear it opens on STAR again; no tab comes or goes with a clear.
        self.clear(nova, 0)
        page = self.client.get("/rankings").text
        self.assertEqual(self.tabs(page, "modes"), [("mode-0 on", "STAR"), ("mode-1", "POP"), ("mode-2", "CLUB"), ("", "Crews")])
        self.assertIn('<span class="numeral">1</span>', page)


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class FirstStepsTest(WebBase):
    """A new server's first steps on the Status tab's head: one row a step (the song list, a player, the installer, a
    launcher), each with its lamp, its state and its one key, done once the server shows it is so; the group goes when
    every step is done, or for good with Hide (kept beside the database), and the API says the same."""

    def setUp(self):
        super().setUp()
        from unittest import mock
        from opendmt3.server.services import sources
        # A server run as a program (in a container the installer's row names a command instead): the test's choice.
        outside = mock.patch.object(sources, "in_container", lambda: False)
        outside.start()
        self.addCleanup(outside.stop)
        self.boss = self.make("BOSS", admin=True)
        self.sign_in(self.client, "BOSS")

    def steps(self, page=None):
        """The first steps' rows on the Status page as {key: (state, the row's HTML)}, or None when the group is gone."""
        page = page if page is not None else self.client.get("/admin/status").text
        if 'id="first-steps"' not in page:
            return None
        group = page.split('id="first-steps"', 1)[1].split('<p class="alert look', 1)[0]
        rows = re.findall(r'<div class="row first-step (done|left)[^"]*" id="first-(\w+)">(.*?)</div>\s*(?=<div class="row|'
                          r'</div>)', group, re.S)
        return {key: (state, html) for state, key, html in rows}

    def form_token(self):
        """The Status page's form token, as its Hide sends it."""
        return self.client.get("/admin/status").text.split('name="csrf" value="', 1)[1].split('"', 1)[0]

    def token(self):
        """An API token of the owner's."""
        return self.client.post("/api/v1/session", json={"login_id": "BOSS", "password": "pass1234"}).json()["token"]

    def test_a_new_servers_status_head_has_four_steps_left_each_with_its_one_key(self):
        page = self.client.get("/admin/status").text
        steps = self.steps(page)
        self.assertEqual(list(steps), ["songs", "players", "installer", "launcher"])
        self.assertTrue(all(state == "left" for state, _ in steps.values()))
        # The song list and a player: a key to the page that does it.
        self.assertIn('<a class="btn small" href="/admin/song_list">Read the song list</a>', steps["songs"][1])
        self.assertIn('<a class="btn small" href="/admin/players#make">Add a player</a>', steps["players"][1])
        # The installer: where it goes, in a chip its key copies, the file's name under it; the launcher: the address
        # it asks for, the same way. Each key in the keys' column, saying what it copies.
        self.assertIn('id="first-installer-value" class="first-value" rows="1" cols="%d" readonly aria-label="Installer">%s'
                      % (len(self.site.downloads), self.site.downloads),
                      steps["installer"][1])
        self.assertIn("The launcher&#39;s installer: opendmt3-launcher-&lt;version&gt;-windows-x64-installer.exe",
                      steps["installer"][1])
        self.assertIn('data-copy="first-installer-value" data-word="Copy the folder"', steps["installer"][1])
        self.assertIn('aria-label="Launcher">testserver:80</textarea>', steps["launcher"][1])
        self.assertIn('data-copy="first-launcher-value" data-word="Copy the address"', steps["launcher"][1])
        # Hide, the group's own key at its end.
        self.assertIn('<input type="hidden" name="action" value="first_hide"><button class="btn small">Hide</button>',
                      page.split('<div class="rows">', 2)[1])
        # What the steps say is not said again in the list to look at (the backup's line stays).
        self.assertNotIn("No song list", page)
        self.assertNotIn("No installer", page)
        self.assertIn('<p class="alert look">No backup', page)
        # Korean.
        self.client.cookies.set("opendmt3_lang", "ko")
        page = self.client.get("/admin/status").text
        for words in ("<h4>처음 할 일</h4>", ">곡 목록 읽기</a>", ">플레이어 추가</a>", ">폴더 복사</button>", ">주소 복사</button>",
                      "아직 이 서버에 접속한 런처가 없습니다."):
            self.assertIn(words, page)

    def test_in_a_container_the_installers_row_copies_the_command_that_puts_it_there(self):
        from unittest import mock
        from opendmt3.server.services import sources
        with mock.patch.object(sources, "in_container", lambda: True):
            steps = self.steps()
        self.assertIn('aria-label="Installer">./dmt3 setup --installer FILE</textarea>', steps["installer"][1])
        self.assertIn('data-word="Copy the command"', steps["installer"][1])
        self.assertNotIn(self.site.downloads, steps["installer"][1])

    def test_on_a_cluster_the_steps_and_the_players_page_name_the_clusters_own_commands(self):
        # REPO-111
        from unittest import mock
        from opendmt3.server.services import sources
        from opendmt3.server.web import runner
        # As the Helm chart runs it, opened on the address the admin's own port-forward gives (the pod's own).
        self.site.runner = runner.default(True, {"OPENDMT3_RUNNER": "kubernetes",
                                                 "KUBERNETES_SERVICE_HOST": "10.96.0.1",
                                                 "OPENDMT3_KUBE_NAMESPACE": "games", "OPENDMT3_KUBE_RELEASE": "dmt3",
                                                 "OPENDMT3_KUBE_DEPLOYMENT": "dmt3-opendmt3",
                                                 "OPENDMT3_KUBE_CLAIM": "dmt3-data"})
        self.sign_in(self.local, "BOSS")
        with mock.patch.object(sources, "in_container", lambda: True):
            page = self.local.get("/admin/status").text
            steps = self.steps(page)
            # The installer: kubectl's command with the release's names, from a PC that reaches the cluster.
            self.assertIn("kubectl -n games exec -i deployment/dmt3-opendmt3 -c server -- sh -c &#39;cat &gt; "
                          "/data/downloads/openDMT3-win-Setup.exe&#39; &lt; FILE</textarea>", steps["installer"][1])
            self.assertIn("this command puts it there, from a PC kubectl reaches the cluster from",
                          steps["installer"][1])
            # The launcher's address is the pod's own: the chart's siteAddress keeps the one players reach.
            self.assertIn("This address is the pod&#39;s own: other PCs do not reach it. The chart&#39;s siteAddress "
                          "keeps the one they do: helm -n games upgrade dmt3 &lt;chart&gt; --reuse-values --set "
                          "siteAddress=URL", steps["launcher"][1])
            # Nowhere ./dmt3 (a cluster has none), nor a server PC.
            self.assertNotIn("./dmt3", page)
            self.assertNotIn("server PC", page)
            # A new player's message carries the pod's address: the Players page says the chart's way too.
            token = self.local.get("/admin/players").text.split('name="csrf" value="', 1)[1].split('"', 1)[0]
            made = self.local.post("/admin/players", data={"csrf": token, "action": "make", "login_id": "NOVA"}).text
            self.assertIn("This message carries an address only the pod reaches (http://127.0.0.1:4730/).", made)
            self.assertIn("--set siteAddress=URL", made)
            self.assertNotIn("./dmt3", made)
            # With the steps hidden, the list to look at says the installer's line with kubectl's command.
            page = self.local.post("/admin/status", data={"csrf": token, "action": "first_hide"}).text
            self.assertIn("No installer to hand out on the Download page. From a PC kubectl reaches the cluster from: "
                          "kubectl -n games exec -i deployment/dmt3-opendmt3 -c server", page)
            self.assertNotIn("./dmt3", page)
        # Docker Compose's server is told ./dmt3's command still.
        self.site.runner = runner.default(True, {"OPENDMT3_RUNNER": "docker"})
        with mock.patch.object(sources, "in_container", lambda: True):
            self.assertIn("./dmt3 setup --installer FILE", self.local.get("/admin/status").text)

    def test_in_a_container_started_by_hand_the_address_is_kept_by_its_own_start(self):
        # REPO-114
        from unittest import mock
        from opendmt3.server.services import sources
        from opendmt3.server.web import runner
        # As docker run starts it, opened on the address the container sees (its own).
        self.site.runner = runner.default(True, {"HOSTNAME": "dmt3"})
        self.sign_in(self.local, "BOSS")
        with mock.patch.object(sources, "in_container", lambda: True):
            steps = self.steps(self.local.get("/admin/status").text)
            # The launcher's address is the container's own: the option its start gives keeps the one players reach.
            # The option on one line on the page (a word joiner after its hyphen, its space a
            # no-break space), the sentence's other words as written.
            self.assertIn("This address is the container&#39;s own: other PCs do not reach it. Start the container "
                          "again with -\u2060e\u00a0OPENDMT3_SITE_ADDRESS=URL to keep the one they do.", steps["launcher"][1])
            self.assertNotIn("setup --address", steps["launcher"][1])
            # A new player's message on the Players page says the same, never ./dmt3's setup.
            token = self.local.get("/admin/players").text.split('name="csrf" value="', 1)[1].split('"', 1)[0]
            made = self.local.post("/admin/players", data={"csrf": token, "action": "make", "login_id": "NOVA"}).text
            self.assertIn("This message carries an address only the container reaches (http://127.0.0.1:4730/).", made)
            self.assertIn("-\u2060e\u00a0OPENDMT3_SITE_ADDRESS=URL keeps it for the next messages", made)
            # The invite under the QR code says it too, the option on one line.
            self.assertIn("-\u2060e\u00a0OPENDMT3_SITE_ADDRESS=URL", made.split('class="invite"', 1)[1])
            self.assertNotIn("setup --address", made)
        # The API's runner names it among its commands, a plain space in it (a command to type or copy).
        self.assertEqual(self.site.runner.commands["address"], "-e OPENDMT3_SITE_ADDRESS=URL")

    def test_each_step_is_done_once_the_server_shows_it_and_the_group_goes_when_all_are(self):
        import json
        import os
        from opendmt3.server import db
        from opendmt3.server.services import activity
        # A song list read: done, its count said.
        with open(os.path.join(self.tmp, "catalog.json"), "w", encoding="utf-8") as f:
            json.dump({"songs": [{"number": 1, "title": "Made-up Song"}]}, f)
        state, html = self.steps()["songs"]
        self.assertEqual(state, "done")
        self.assertIn('<p class="first-state">1 song</p>', html)
        self.assertNotIn("btn", html)
        # A player besides the owner.
        self.make("NOVA")
        self.assertEqual(self.steps()["players"][0], "done")
        self.assertIn("2 accounts", self.steps()["players"][1])
        # The installer in the downloads folder: the Download page hands it out.
        os.makedirs(self.site.downloads)
        with open(os.path.join(self.site.downloads, "openDMT3-win-Setup.exe"), "wb") as f:
            f.write(b"MZ")
        state, html = self.steps()["installer"]
        self.assertEqual(state, "done")
        self.assertNotIn("readonly", html)
        # A launcher that only asked (its connection test) counts: then every step is done and the group goes.
        self.site.launchers.heard("198.51.100.9", "0.5.0")
        self.assertIsNone(self.steps())
        # Known while the server runs only, a launcher is forgotten at a restart; a cabinet that ever connected is kept.
        from opendmt3.server.web.launchers import Launchers
        self.site.launchers = Launchers()
        self.assertEqual(self.steps()["launcher"][0], "left")
        connection = db.connect(self.site.db_path)
        try:
            activity.Activity(connection).seen("198.51.100.9", "1.0", "198.51.100.9:50000")
            connection.commit()
        finally:
            connection.close()
        self.assertIsNone(self.steps())

    def test_hide_takes_the_group_away_for_good_and_the_api_says_the_same(self):
        page = self.client.post("/admin/status", data={"csrf": self.form_token(), "action": "first_hide"})
        self.assertIn("The first steps are hidden.", page.text)
        self.assertIsNone(self.steps(page.text))
        # What is left of them is back in the list to look at.
        self.assertIn("No song list", page.text)
        self.assertIn("No installer", page.text)
        # Kept beside the database, said in the change log once, and the API's twin says so with who hid them.
        self.client.post("/admin/status", data={"csrf": self.form_token(), "action": "first_hide"})
        auth = {"Authorization": "Bearer " + self.token()}
        log = self.client.get("/api/v1/log", headers=auth).json()["changes"]
        self.assertEqual([c["what"] for c in log].count("hid the first steps"), 1)
        first = self.client.get("/api/v1/server", headers=auth).json()["first_steps"]
        self.assertFalse(first["shown"])
        self.assertEqual(first["hidden"]["by"], "BOSS")
        self.assertEqual([step["key"] for step in first["steps"]], ["songs", "players", "installer", "launcher"])

    def test_the_apis_twin_gives_the_steps_in_the_callers_words_and_hides_them(self):
        auth = {"Authorization": "Bearer " + self.token()}
        first = self.client.get("/api/v1/server/first_steps?lang=ko", headers=auth).json()
        self.assertTrue(first["shown"])
        self.assertIsNone(first["hidden"])
        songs = first["steps"][0]
        self.assertEqual((songs["key"], songs["done"], songs["href"]), ("songs", False, "/admin/song_list"))
        self.assertEqual(songs["text"], "아직 읽지 않았습니다. 곡이 번호로 나옵니다.")
        launcher = first["steps"][3]
        self.assertEqual(launcher["values"], {"address": "testserver:80", "reached": True})
        # The same as GET /api/v1/server's, whose list to look at stays whole.
        server = self.client.get("/api/v1/server?lang=ko", headers=auth).json()
        self.assertEqual(server["first_steps"], first)
        self.assertEqual([item["key"] for item in server["look"]], ["backup", "songs", "installer"])
        # A player's token may not; the owner's DELETE hides them, as the page's Hide does.
        self.make("NOVA")
        player = self.client.post("/api/v1/session", json={"login_id": "NOVA", "password": "pass1234"}).json()["token"]
        self.assertEqual(self.client.delete("/api/v1/server/first_steps",
                                            headers={"Authorization": "Bearer " + player}).status_code, 403)
        hidden = self.client.delete("/api/v1/server/first_steps", headers=auth).json()
        self.assertFalse(hidden["shown"])
        self.assertEqual(hidden["hidden"]["by"], "BOSS")
        self.assertIsNone(self.steps())


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class DownloadPairTest(WebBase):
    """The Download page as two groups side by side at one height: the installer (its key and facts, or where the
    launcher comes from), and this server as a launcher and a phone need it (the address to copy, the game port, the
    players' site as a QR code), with no prose; the API's twin gives the same facts."""

    def cards(self, page):
        """The page's pair: the class of each of its cards, in order (one under the pair, none anywhere else)."""
        pair = page.split('<div class="pair downloads">', 1)[1].split("</section>", 1)[0]
        return re.findall(r'<div class="card ([^"]+)">', pair)

    def test_the_installer_stands_beside_this_servers_address_game_port_and_qr_code(self):
        import os
        from starlette.testclient import TestClient
        self.make()
        browser = TestClient(self.app, base_url="http://192.168.0.5:4730", client=("192.168.0.9", 50000))
        self.sign_in(browser)
        page = browser.get("/download").text
        self.assertEqual(self.cards(page), ["download k-info", "server-facts k-info"])
        # Where the launcher comes from, the way there: the project's newest release.
        self.assertIn('<p class="row-value"><a href="https://github.com/kanggu12/openDMT3/releases/latest">The launcher '
                      'comes from the project&#39;s releases on GitHub (openDMT3, Releases).</a></p>', page)
        facts = page.split('<div class="card server-facts k-info">', 1)[1]
        # The address the launcher asks for, to copy; the game port; the players' site as a QR code with its address.
        self.assertIn('<input id="download-address" class="code" value="192.168.0.5:4730" readonly', facts)
        self.assertIn('data-copy="download-address"', facts)
        self.assertIn('Game port</p><p class="row-value">TCP 4725</p>', facts)
        self.assertIn('<div class="invite-code"><svg', facts)
        self.assertIn('<code>http://192.168.0.5:4730/</code>', facts)
        # Facts only: no line of the guides' prose in this group.
        self.assertNotIn("<p class=\"alert", facts.split("</section>", 1)[0])
        browser.cookies.set("opendmt3_lang", "ko")
        page = browser.get("/download").text
        for words in ("<h3>설치 파일</h3>", "<h3>이 서버</h3>", "런처에 넣을 주소", "게임 포트", "휴대폰에서 열기"):
            self.assertIn(words, page)
        # With an installer to hand out: its key in the first group, the pair the same.
        os.makedirs(self.site.downloads)
        with open(os.path.join(self.site.downloads, "openDMT3-win-Setup.exe"), "wb") as f:
            f.write(b"MZ")
        page = browser.get("/download").text
        self.assertEqual(self.cards(page), ["download k-info", "server-facts k-info"])
        self.assertIn('href="/download/windows"', page.split('<div class="card server-facts', 1)[0])
        # The API's twin: the game port and the players' site beside the address.
        token = browser.post("/api/v1/session", json={"login_id": "NOVA", "password": "pass1234"}).json()["token"]
        answer = browser.get("/api/v1/download", headers={"Authorization": "Bearer " + token}).json()
        self.assertEqual((answer["address"], answer["game_port"], answer["site"], answer["releases"]),
                         ("192.168.0.5:4730", 4725, "http://192.168.0.5:4730/",
                          "https://github.com/kanggu12/openDMT3/releases/latest"))
