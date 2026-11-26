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
        from opendmt3.server.services import sources
        self.make("BOSS", admin=True)
        self.sign_in(self.client, "BOSS")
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
        self.assertIn('<p class="muted">No crew yet: the first one made heads this list.</p>', grid)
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
        self.assertEqual(self.tabs(page, "modes"), [("mode-0 on", "STAR"), ("mode-1", "POP"), ("", "Crews")])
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
                           ("/rankings/crews", '<p class="page-note muted small">No crew yet.</p>')):
            answer = self.client.get(path)
            self.assertEqual(answer.status_code, 200, path)
            self.assertIn(line, answer.text, path)
            # The modes' tabs on every one of them, Crews' page included.
            self.assertEqual([label for _, label in self.tabs(answer.text, "modes")], ["STAR", "POP", "Crews"], path)
        self.client.cookies.set("opendmt3_lang", "ko")
        page = self.client.get("/rankings").text
        self.assertEqual(self.tabs(page, "modes"), [("mode-0 on", "STAR"), ("mode-1", "POP"), ("", "크루")])
        self.assertIn('<p class="page-note muted small">아직 클리어한 스테이지가 없습니다.</p>', page)
        self.client.cookies.set("opendmt3_lang", "en")
        # A server whose first clear is POP's opens on POP (the first mode played, as the API's ranking), STAR beside.
        self.clear(nova, 1)
        self.assertEqual(self.tabs(self.client.get("/rankings").text, "modes"),
                         [("mode-0", "STAR"), ("mode-1 on", "POP"), ("", "Crews")])
        # With STAR's first clear it opens on STAR again; no tab comes or goes with a clear.
        self.clear(nova, 0)
        page = self.client.get("/rankings").text
        self.assertEqual(self.tabs(page, "modes"), [("mode-0 on", "STAR"), ("mode-1", "POP"), ("", "Crews")])
        self.assertIn('<span class="numeral">1</span>', page)
