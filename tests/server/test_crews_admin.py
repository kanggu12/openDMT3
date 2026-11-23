"""Tests for the admin's crews: CREWS (every crew, its figures, found by name), a crew's admin page and every change an
admin makes there to any crew, the player's page saying their crew, and the admin pages' crews apart from the players'
site (none to a player, on the admin site's own port).

They need the web libraries (Starlette, Jinja2, httpx for the test client); without them they are skipped. Every
player, crew and picture here is made up.
"""

import os
import re
import unittest

from tests.server.test_crews_site import CrewSiteBase
from tests.server.test_web import WEB


class CrewAdminBase(CrewSiteBase):
    """CrewSiteBase with BOSS, an admin in no crew, signed in on self.client; KAI leads MADE UP with NOVA and RIO (RIO
    disabled since), MIA invited; JUNO leads OTHER with ZOE."""

    def setUp(self):
        super().setUp()
        self.boss = self.admin()
        self.kai, self.nova = self.make("KAI", dj="KAI"), self.make()
        self.rio, self.mia = self.make("RIO", dj="RIO"), self.make("MIA", dj="MIA")
        self.juno, self.zoe = self.make("JUNO", dj="JUNO"), self.make("ZOE", dj="ZOE")
        self.made_up = self.crew(self.kai, "MADE UP", (self.nova, self.rio))
        self.other = self.crew(self.juno, "OTHER", (self.zoe,))
        self.disable("RIO")
        self.service("invite", self.made_up, self.mia["id"], self.kai["id"], "KAI")
        self.service("credit", self.nova["id"], 36, "server")
        self.service("credit", self.zoe["id"], 60, "server")
        self.path = "/admin/crews/%d" % self.made_up

    def admin_post(self, path, **data):
        """An admin page's form, posted with the form token; the page it answers with."""
        return self.client.post(path, data=dict(data, csrf=self.form_token(self.client, "/admin/crews")))


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class CrewsListTest(CrewAdminBase):

    def test_every_crew_by_its_points_with_the_figures_of_all_and_found_by_name(self):
        page = self.client.get("/admin/crews").text
        # The console's menu has CREWS after PLAYERS, lit here.
        menu = page.split('<nav class="menu"', 1)[1].split("</nav>", 1)[0]
        self.assertEqual(re.findall(r'<a href="/admin/(\w+)"', menu)[:3], ["status", "players", "crews"])
        self.assertIn('<a href="/admin/crews" class="on" aria-current="page">Crews</a>', menu)
        # Two crews, five players in them (RIO, disabled, too), this week's points.
        self.assertIn('<span class="value">2</span><span class="label">Crews</span>', page)
        self.assertIn('<span class="value">5</span><span class="label">Players in crews</span>', page)
        self.assertIn('<span class="value">96</span><span class="label">Crew points this week</span>', page)
        table = page.split('class="table crews-list"', 1)[1].split("</table>", 1)[0]
        # By points: OTHER (60) before MADE UP (36); each leader with their ID, a way to their page.
        self.assertEqual(re.findall(r'<a href="/admin/crews/\d+">([^<]+)</a>', table), ["OTHER", "MADE UP"])
        self.assertIn('<a href="/admin/players/KAI">KAI</a> <code>KAI</code>', table)
        self.assertIn(">3 / 30<", table)
        # Find by name, in any letter case; a name nobody has says so.
        page = self.client.get("/admin/crews?q=made").text
        table = page.split('class="table crews-list"', 1)[1].split("</table>", 1)[0]
        self.assertEqual(re.findall(r'<a href="/admin/crews/\d+">([^<]+)</a>', table), ["MADE UP"])
        self.assertIn("No crew by that name.", self.client.get("/admin/crews?q=nobody").text)
        # Korean.
        self.client.cookies.set("opendmt3_lang", "ko")
        page = self.client.get("/admin/crews").text
        self.assertIn('<span class="label">크루에 든 플레이어</span>', page)
        self.assertIn(">크루</a>", page)

    def test_a_player_has_no_admin_crew_pages(self):
        self.as_player("NOVA")
        for path in ("/admin/crews", self.path):
            self.assertEqual(self.client.get(path).status_code, 404, path)
        self.assertEqual(self.client.post(self.path, data={"action": "disband"}).status_code, 404)
        self.assertIsNotNone(self.service("by_id", self.made_up))


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class CrewAdminPageTest(CrewAdminBase):

    def test_the_page_shows_every_member_its_invites_ledger_and_changes(self):
        page = self.client.get(self.path).text
        # The head with the leader's ID, a way to their admin page.
        self.assertIn('<a href="/admin/players/KAI">KAI</a> <code>KAI</code>', page)
        self.assertIn('<span class="value">3 / 30</span>', page)
        # Every member, the disabled one too, with their IDs; the leader's row has no keys, a disabled member's no
        # Make leader.
        table = page.split('class="table admin-members"', 1)[1].split("</table>", 1)[0]
        self.assertEqual(re.findall(r'<code>(\w+)</code>', table), ["NOVA", "KAI", "RIO"])
        self.assertIn('<span class="tag bad">Disabled</span>', table)
        self.assertEqual(table.count('value="leader"'), 1)
        self.assertEqual(table.count('value="remove"'), 2)
        self.assertIn('data-ask="Make DJ NOVA the leader of MADE UP?"', table)
        self.assertIn('data-ask-detail="The leader now, KAI, stays a member."', table)
        # The invite waiting, the ledger's row, the changes.
        invites = page.split('id="invites"', 1)[1].split("</table>", 1)[0]
        self.assertIn('<a href="/admin/players/MIA">MIA</a>', invites)
        ledger = page.split('class="table ledger"', 1)[1].split("</table>", 1)[0]
        self.assertIn(">+36<", ledger)
        self.assertIn("The server&#39;s count", ledger)
        changes = page.split('id="changes"', 1)[1].split("</table>", 1)[0]
        self.assertIn("made the crew MADE UP", changes)
        # The page's one main key saves the emblem.
        self.assertEqual(page.split("</main>", 1)[0].count('class="btn primary"'), 1)

    def test_an_admin_hands_over_removes_and_takes_an_invite_back_in_any_crew(self):
        page = self.admin_post(self.path, action="leader", player=str(self.nova["id"])).text
        self.assertEqual(self.toast(page), "DJ NOVA leads the crew now.")
        self.assertEqual(self.service("of", self.nova["id"])["role"], "leader")
        page = self.admin_post(self.path, action="remove", player=str(self.kai["id"])).text
        self.assertEqual(self.toast(page), "Removed KAI from the crew.")
        page = self.admin_post(self.path, action="cancel", player=str(self.mia["id"])).text
        self.assertEqual(self.toast(page), "Took back the invite of MIA.")
        self.assertNotIn('id="invites"', page)
        # The leader cannot be removed, whoever asks.
        self.assertEqual(self.toast(self.admin_post(self.path, action="remove", player=str(self.nova["id"])).text),
                         "The leader cannot be removed.")
        # The changes name the admin who made them.
        changes = self.client.get(self.path).text.split('id="changes"', 1)[1].split("</table>", 1)[0]
        self.assertIn("<td data-label=\"Who\">BOSS</td>", changes)

    def test_an_admin_renames_sets_the_most_and_saves_the_emblem(self):
        page = self.admin_post(self.path, action="rename", name="other").text
        self.assertIn('<span class="field-error" id="crew-rename-error" role="alert">The name other is taken.</span>',
                      page)
        self.assertIn('value="other"', page)
        self.assertEqual(self.toast(self.admin_post(self.path, action="rename", name="NEW NAME").text),
                         "Renamed the crew NEW NAME.")
        # The most: never below the members it has (three, RIO counted), 1 to 100.
        page = self.admin_post(self.path, action="most", most="2").text
        self.assertIn('<span class="field-error" id="crew-most-error" role="alert">A crew holds 1 to 100 members, and '
                      'not fewer than it has.</span>', page)
        self.assertIn('id="crew-most" name="most" type="number" step="1" min="3" max="100" value="2"', page)
        page = self.admin_post(self.path, action="most", most="40").text
        self.assertEqual(self.toast(page), "The crew holds 40 members at most now.")
        self.assertEqual(self.service("by_id", self.made_up)["members_most"], 40)
        self.assertEqual(self.toast(self.admin_post(self.path, action="emblem", plate="2", pattern="0").text),
                         "Saved the emblem.")
        self.assertEqual(self.service("by_id", self.made_up)["plate"], 2)

    def test_the_settings_stand_beside_the_emblem_and_the_invites_across_the_page(self):
        page = self.client.get(self.path).text
        # The members, the invites waiting (across the page), then the settings beside the emblem, two halves.
        self.assertLess(page.index('id="members"'), page.index('id="invites"'))
        self.assertLess(page.index('id="invites"'), page.index('id="settings"'))
        self.assertIn('<div id="invites" class="card wide k-list">', page)
        self.assertIn('<div id="settings" class="card crew-settings">', page)
        self.assertIn('<div id="emblem" class="card crew-emblem">', page)
        # The emblem's editor laid across: the preview beside the two pickers, its key under them.
        emblem = page.split('id="emblem"', 1)[1].split('id="points"', 1)[0]
        editor = emblem.split('<div class="emblem-editor">', 1)[1]
        self.assertLess(editor.index('class="emblem-preview"'), editor.index('class="emblem-pickers"'))
        self.assertEqual(editor.split('class="emblem-pickers"', 1)[1].count('<details class="picker">'), 2)
        self.assertIn('<button class="btn primary">Save the emblem</button>', emblem)
        # Without the game's pictures: the emblem as the pages draw it then, beside the words that say so.
        from opendmt3.server.services import cards
        os.remove(os.path.join(self.tmp, cards.FILE))
        emblem = self.client.get(self.path).text.split('id="emblem"', 1)[1].split('id="points"', 1)[0]
        self.assertRegex(emblem, r'<div class="emblem-editor">\s*<span class="emblem big" style="--size: 96px" '
                                 r'aria-hidden="true"><span class="emblem-letter">M</span>')
        self.assertIn("This server has no crew emblems yet.", emblem)
        self.assertNotIn("<form", emblem)

    def test_an_admin_changes_the_crew_points_with_a_reason_never_below_zero(self):
        page = self.admin_post(self.path, action="points", add="50", reason="Made-up prize").text
        self.assertEqual(self.toast(page), "Gave the crew 50 crew points; it has 86 now.")
        ledger = page.split('class="table ledger"', 1)[1].split("</table>", 1)[0]
        self.assertIn(">+50<", ledger)
        self.assertIn(">An admin<", ledger)
        self.assertIn(">Made-up prize<", ledger)
        page = self.admin_post(self.path, action="points", add="-6", reason="Made-up correction").text
        self.assertEqual(self.toast(page), "Took 6 crew points from the crew; it has 80 now.")
        # Below 0 in all, no reason, no number: each said under its field, what was typed kept.
        page = self.admin_post(self.path, action="points", add="-81", reason="Too much").text
        self.assertIn('id="points-add-error" role="alert">A change of crew points is a whole number from -1000000 to '
                      '1000000, not 0, and leaves the crew at 0 or more.</span>', page)
        self.assertIn('value="Too much"', page)
        page = self.admin_post(self.path, action="points", add="5", reason=" ").text
        self.assertIn('id="points-reason-error" role="alert">A reason is 1 to 120 characters on one line.</span>', page)
        self.assertEqual(self.service("points", self.made_up), 80)
        # The change log says each, with the reason.
        self.assertIn("gave 50 crew points to the crew MADE UP: Made-up prize",
                      self.client.get(self.path).text.split('id="changes"', 1)[1])

    def test_an_admin_disbands_and_the_list_names_the_crew_that_went(self):
        page = self.client.get(self.path).text
        self.assertIn('data-ask="Disband MADE UP?"', page)
        answer = self.client.post(self.path, data={"csrf": self.form_token(self.client, "/admin/crews"),
                                                   "action": "disband"}, follow_redirects=False)
        self.assertEqual((answer.status_code, answer.headers["location"]),
                         (303, "/admin/crews?done=disbanded&crew=%d" % self.made_up))
        page = self.client.get(answer.headers["location"]).text
        self.assertEqual(self.toast(page), "Disbanded MADE UP.")
        self.assertIsNone(self.service("by_id", self.made_up))
        self.assertEqual(self.client.get(self.path).status_code, 404)

    def test_a_players_page_says_their_crew_and_its_api_twin_gives_it(self):
        page = self.client.get("/admin/players/NOVA").text
        self.assertIn('<dt>Crew</dt><dd><a class="crew-cell" href="/admin/crews/%d">' % self.made_up, page)
        self.assertIn('<span>MADE UP</span></a><span class="since">Member</span>', page)
        self.assertNotIn("<dt>Crew</dt>", self.client.get("/admin/players/MIA").text)
        token = self.client.post("/api/v1/session", json={"login_id": "BOSS", "password": "pass1234"}).json()["token"]
        player = self.client.get("/api/v1/players/NOVA", headers={"Authorization": "Bearer " + token}).json()
        self.assertEqual((player["crew"]["crew"], player["crew"]["name"], player["crew"]["role"]),
                         (self.made_up, "MADE UP", "member"))
        self.assertIsNone(self.client.get("/api/v1/players/MIA", headers={"Authorization": "Bearer " + token}).json()
                          ["crew"])


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class CrewLedgerPagesTest(CrewAdminBase):
    """The ledger a page at a time, as the logs page theirs: ten rows a page on the admin's crew page (Newer, the page,
    Older), and its API twin's pages (?page=, ?per=) with the same ways either side."""

    def setUp(self):
        super().setUp()
        import time
        # 23 rows in all: NOVA's 36 (CrewAdminBase's, now) and 22 more of NOVA's sessions, a minute apart before it.
        for n in range(22):
            self.service("credit", self.nova["id"], 12, "server", now=time.time() - (n + 1) * 60)
        self.admin_token = self.client.post("/api/v1/session",
                                            json={"login_id": "BOSS", "password": "pass1234"}).json()["token"]

    def rows(self, page):
        """The ledger's rows a page shows (each starts with its time)."""
        return page.split('class="table ledger"', 1)[1].split("</table>", 1)[0].count('<td class="muted when">')

    def pages(self, page):
        """The ways to the other pages under the ledger, and the page it says: [(words, address)], and the page."""
        nav = page.split('<nav class="pages">', 1)[1].split("</nav>", 1)[0]
        return re.findall(r'<a class="btn small" href="([^"]+)">([^<]+)</a>', nav), \
            re.search(r'<span class="muted small">([^<]+)</span>', nav).group(1)

    def points(self, query=""):
        """GET /api/v1/crews/{crew}/points with the admin's token."""
        return self.client.get("/api/v1/crews/%d/points%s" % (self.made_up, query),
                               headers={"Authorization": "Bearer " + self.admin_token})

    def test_ten_rows_a_page_newest_first_with_the_logs_ways_either_side(self):
        page = self.client.get(self.path).text
        # The newest ten (NOVA's 36 first), Older to the next page's ledger; no Newer on the first.
        self.assertEqual(self.rows(page), 10)
        self.assertLess(page.index(">+36<"), page.index(">+12<"))
        self.assertEqual(self.pages(page), ([("/admin/crews/%d?page=2#points" % self.made_up, "Older")], "Page 1"))
        # The last page: its three rows, Newer back; past it, the way to the last one.
        page = self.client.get(self.path + "?page=3").text
        self.assertEqual(self.rows(page), 3)
        self.assertEqual(self.pages(page), ([("/admin/crews/%d?page=2#points" % self.made_up, "Newer")], "Page 3"))
        page = self.client.get(self.path + "?page=9").text
        self.assertNotIn('class="table ledger"', page)
        self.assertIn('This page is past the last one. <a href="/admin/crews/%d?page=3#points">Go to page 3, the last'
                      '</a>' % self.made_up, page)
        # A page that cannot be read is the first, as the plays log takes one.
        self.assertEqual(self.rows(self.client.get(self.path + "?page=x").text), 10)
        # In Korean, the logs' own words.
        self.client.cookies.set("opendmt3_lang", "ko")
        page = self.client.get(self.path + "?page=2").text
        self.assertEqual(self.pages(page), ([("/admin/crews/%d?page=1#points" % self.made_up, "최근"),
                                             ("/admin/crews/%d?page=3#points" % self.made_up, "이전")], "2쪽"))

    def test_a_change_shows_the_newest_page(self):
        # The points changed from the last page: the page answers with the first, the change its first row.
        page = self.client.post(self.path + "?page=3", data={"csrf": self.form_token(self.client, "/admin/crews"),
                                                             "action": "points", "add": "50",
                                                             "reason": "Made-up prize"}).text
        self.assertEqual(self.toast(page), "Gave the crew 50 crew points; it has 350 now.")
        self.assertEqual(self.rows(page), 10)
        ledger = page.split('class="table ledger"', 1)[1]
        self.assertLess(ledger.index(">+50<"), ledger.index(">+36<"))
        self.assertEqual(self.pages(page)[1], "Page 1")

    def test_its_api_twin_pages_the_same_way(self):
        answer = self.points()
        self.assertEqual(answer.status_code, 200, answer.text)
        found = answer.json()
        # Ten rows a page as the admin's page shows them, with the ways either side and the last page.
        self.assertEqual((len(found["ledger"]), found["page"], found["newer"], found["older"], found["last_page"],
                          found["past"]), (10, 1, False, True, 3, False))
        self.assertEqual((found["crew"], found["points"]["total"], found["ledger"][0]["points"]),
                         (self.made_up, 300, 36))
        # ?per= rows a page, 1 to 200; ?page=, 1 the newest.
        found = self.points("?per=5&page=2").json()
        self.assertEqual((len(found["ledger"]), found["newer"], found["older"], found["last_page"]),
                         (5, True, True, 5))
        found = self.points("?per=200").json()
        self.assertEqual((len(found["ledger"]), found["older"], found["last_page"]), (23, False, 1))
        # A page past the last one is answered as it is: none of its rows, and where the last one is.
        found = self.points("?page=9").json()
        self.assertEqual((found["ledger"], found["past"], found["last_page"]), ([], True, 3))
        # What cannot be read is refused, as the requests log refuses it.
        for query in ("?per=0", "?per=201", "?per=x", "?page=0", "?page=x", "?page=1234567"):
            answer = self.points(query)
            self.assertEqual((answer.status_code, answer.json()["error"]["code"]), (400, "bad_request"), query)
        # The crew's own answer has the ledger's first page.
        crew = self.client.get("/api/v1/crews/%d" % self.made_up,
                               headers={"Authorization": "Bearer " + self.admin_token}).json()
        self.assertEqual(len(crew["ledger"]), 10)


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class AdminSiteCrewsTest(CrewSiteBase):
    """The admin's crews on the admin site's own port; the players' site of that server sends their addresses on."""

    def test_the_admin_site_has_the_crews_and_the_players_site_sends_their_addresses_on(self):
        from starlette.testclient import TestClient
        from opendmt3.server.web.app import Site, create_admin_app, create_app
        boss = self.make("BOSS", dj="BOSS", admin=True)
        crew = self.crew(boss, "MADE UP")
        site = Site(self.tmp, admin_address="http://127.0.0.1:4731/", admin_on_site_port=False)
        admin = TestClient(create_admin_app(site), base_url="http://127.0.0.1:4731", client=("127.0.0.1", 50002))
        self.sign_in(admin, "BOSS")
        self.assertIn("MADE UP", admin.get("/admin/crews").text)
        self.assertEqual(admin.get("/admin/crews/%d" % crew).status_code, 200)
        # On the players' port of the same server, from this PC: on to the admin site's address.
        players = TestClient(create_app(site), base_url="http://127.0.0.1:4730", client=("127.0.0.1", 50003))
        answer = players.get("/admin/crews/%d" % crew, follow_redirects=False)
        self.assertEqual((answer.status_code, answer.headers["location"]),
                         (308, "http://127.0.0.1:4731/admin/crews/%d" % crew))
