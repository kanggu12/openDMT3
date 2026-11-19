"""Tests for what the Platinum Crew service gave its members' club, on the site: the level's gauge, the week's and the
level's rankings, the songs' podiums, the member card's number and its move to a new card, and the crews' pages.

They need the web libraries (Starlette, Jinja2, httpx for the test client); without them they are skipped. Every
player, crew and song here is made up.
"""

import re
import unittest

from tests.server.test_players import write_tables
from tests.server.test_site_features import SiteBase
from tests.server.test_web import WEB


class ClubBase(SiteBase):
    """SiteBase with the made-up DJ card tables (three levels: 0 to 12, 13 to 42, 43 and on) where the site reads
    them."""

    def setUp(self):
        super().setUp()
        write_tables(self.tmp)

    def give_experience(self, login_id, amount):
        """The account's experience set to `amount` by the admin's change alone (no plays needed)."""
        from opendmt3.server import db
        connection = db.connect(self.site.db_path)
        try:
            connection.execute("UPDATE accounts SET exp_extra = ? WHERE login_id = ?", (amount, login_id))
        finally:
            connection.close()
        # The lists made before the change are made again, as every change of a player's level makes them.
        from opendmt3.server.services import records
        records.changed()


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class GaugeTest(ClubBase):

    @staticmethod
    def gauge(page):
        """The member card's gauge on a page: (its share, its words for screen readers, the share said beside it)."""
        found = re.search(r'<span class="dj-gauge" role="meter"[^>]*aria-valuenow="(\d+)" aria-label="([^"]*)">'
                          r'<i style="--share: (\d+)%"></i></span>(<span class="dj-share"[^>]*>(\d+)%</span>)?', page)
        return (int(found.group(1)), found.group(2), found.group(5)) if found else None

    def test_the_card_shows_the_way_to_the_next_level_on_home_the_dj_page_and_my_account(self):
        nova = self.make()
        self.give_experience("NOVA", 20)
        self.sign_in(self.client)
        # Level 2 runs from 13 to 42: 20 is 23 % of the way to level 3, on Home and on the DJ page alike.
        for path in ("/", "/dj/%d" % nova["id"]):
            self.assertEqual(self.gauge(self.client.get(path).text), (23, "23% of the way to Lv 3", "23"), path)
        # My account: the same share under the level's facts, and the experience left (43 - 20).
        page = self.client.get("/account").text
        line = re.search(r'<p class="level-line"><span class="meter level" data-tier="0" role="meter"[^>]*'
                         r'aria-valuenow="23"[^>]*><i style="--share: 23%"></i></span>'
                         r'<span class="level-left">([^<]*)</span></p>', page)
        self.assertIsNotNone(line, page)
        self.assertEqual(line.group(1), "23 EXP to Lv 3")
        # In Korean, the same figures in its words.
        self.client.get("/lang/ko", follow_redirects=False)
        self.assertEqual(self.gauge(self.client.get("/").text), (23, "Lv 3까지 23%", "23"))
        self.assertIn('<span class="level-left">Lv 3까지 23 EXP</span>', self.client.get("/account").text)

    def test_the_last_level_is_a_full_gauge_without_a_figure_and_no_table_no_gauge(self):
        self.make()
        self.give_experience("NOVA", 5000)
        self.sign_in(self.client)
        # The last level: full, and said so for screen readers and on My account; no share beside it.
        self.assertEqual(self.gauge(self.client.get("/").text), (100, "Lv 3, the last level", None))
        self.assertIn('<span class="level-left">The last level</span>', self.client.get("/account").text)
        # Without the game's tables the card has no level, so no gauge (and no line on My account).
        import os
        from opendmt3.server.services import cards
        os.remove(os.path.join(self.tmp, cards.FILE))
        self.assertIsNone(self.gauge(self.client.get("/").text))
        self.assertNotIn("level-line", self.client.get("/account").text)

    def test_the_api_gives_both_bounds_with_the_card(self):
        nova = self.make()
        self.give_experience("NOVA", 20)
        token = self.client.post("/api/v1/session", json={"login_id": "NOVA", "password": "pass1234"}).json()["token"]
        headers = {"Authorization": "Bearer " + token}
        for path in ("/api/v1/me", "/api/v1/djs/%d" % nova["id"]):
            card = self.client.get(path, headers=headers).json()["dj_card"]
            self.assertEqual((card["exp"], card["level"], card["level_start"], card["next_level"]), (20, 2, 13, 43),
                             path)


class WeekBoundsTest(unittest.TestCase):
    """The week's bounds on the server's clock (common._week_start), from moments made on that clock."""

    @staticmethod
    def at(year, month, day, hour=0, minute=0, second=0):
        """A moment on the server's clock."""
        import time
        return int(time.mktime((year, month, day, hour, minute, second, 0, 0, -1)))

    def test_a_week_starts_on_its_monday_at_midnight(self):
        from opendmt3.server.web import common
        # 2026-11-16 is a Monday: its midnight, the Wednesday after, the Sunday night after and the next Monday.
        monday = self.at(2026, 11, 16)
        self.assertEqual(common._week_start(monday), monday)
        self.assertEqual(common._week_start(self.at(2026, 11, 18, 15, 30)), monday)
        self.assertEqual(common._week_start(self.at(2026, 11, 22, 23, 59, 59)), monday)
        self.assertEqual(common._week_start(self.at(2026, 11, 23)), self.at(2026, 11, 23))
        # The next week's start, and the one before, across a month's end and a year's.
        self.assertEqual(common._week_start(self.at(2026, 11, 18), -1), self.at(2026, 11, 23))
        self.assertEqual(common._week_start(self.at(2026, 12, 2), 1), self.at(2026, 11, 23))
        self.assertEqual(common._week_start(self.at(2027, 1, 1)), self.at(2026, 12, 28))
        self.assertEqual(common._week_start(self.at(2027, 1, 1), -1), self.at(2027, 1, 4))


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class WeekTest(ClubBase):

    def test_this_week_counts_this_weeks_plays_only_and_says_its_first_day(self):
        import time
        from opendmt3.server.web import common, strings
        start = common._week_start(time.time())
        nova = self.make()
        rio = self.make("RIO", dj="RIO")
        # NOVA scored high last week (a second before this week began); this week only a little.
        self.play(nova, 1, 1, 5000, at=start - 1)
        self.play(nova, 1, 1, 100, at=start)
        self.play(rio, 1, 1, 300, at=start + 5)
        self.play(rio, 2, 1, 50, at=start + 6)
        self.sign_in(self.client)
        page = self.client.get("/rankings?by=week").text
        board = page.split('<table class="table board">', 1)[1].split("</table>", 1)[0]
        self.assertEqual(re.findall(r'class="num score">([\d,]+)<', board), ["350", "100"])
        # A DJ of one chart this week: "1 chart" on the plate, two of them "2 charts".
        self.assertIn("Total score · 1 chart</span>", page)
        self.assertIn("Total score · 2 charts</span>", page)
        # Its date line is the week's first day alone, and the tab sits between best 30 and this month.
        day = time.localtime(start)
        first = common._week_name(strings.words("en"), start)
        self.assertEqual(first, "From Monday, %s %d" % (time.strftime("%B", day), day.tm_mday))
        self.assertIn('<p class="page-note muted small">%s</p>' % first, page)
        tabs = re.findall(r'by=(\w+)" class="[^"]*">([^<]+)</a>', page)
        self.assertEqual([t[0] for t in tabs[-4:]], ["total", "best30", "week", "month"])
        self.assertIn("This week", [t[1] for t in tabs])
        # In Korean, the same day in its words.
        self.client.cookies.set("opendmt3_lang", "ko")
        page = self.client.get("/rankings?by=week").text
        self.assertIn(">이번 주</a>", page)
        self.assertIn("%d월 %d일 월요일부터" % (day.tm_mon, day.tm_mday), page)
        # The API's twin: the same rows, the week's first moment.
        token = self.client.post("/api/v1/session", json={"login_id": "NOVA", "password": "pass1234"}).json()["token"]
        answer = self.client.get("/api/v1/rankings?by=week", headers={"Authorization": "Bearer " + token}).json()
        self.assertEqual((answer["by"], answer["start"]), ("week", start))
        self.assertEqual([(r["dj_name"], r["total"], r["place"]) for r in answer["rows"]],
                         [("RIO", 350, 1), ("DJ NOVA", 100, 2)])
        self.assertEqual(self.client.get("/api/v1/rankings?by=year", headers={"Authorization": "Bearer " + token})
                         .status_code, 400)

    def test_a_week_nobody_played_says_so_on_its_date_line(self):
        import time
        from opendmt3.server.web import common
        nova = self.make()
        # Only last week's play.
        self.play(nova, 1, 1, 5000, at=common._week_start(time.time()) - 60)
        self.sign_in(self.client)
        page = self.client.get("/rankings?by=week").text
        self.assertNotIn('<table class="table board">', page)
        self.assertIn('<span class="note-more">No cleared stage in this mode this week yet.</span>', page)


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class LevelsTest(ClubBase):

    def test_the_ranking_by_level_orders_by_experience_and_shares_places(self):
        nova = self.make()
        rio = self.make("RIO", dj="RIO")
        kai = self.make("KAI", dj="KAI")
        self.make("GHOST", dj="GHOST")
        self.make("NEW", dj="NEW")
        # RIO and KAI hold the same experience (a shared place); NOVA less; a disabled player above all is left out,
        # and a player with no experience is no row.
        for login, amount in (("NOVA", 20), ("RIO", 50), ("KAI", 50), ("GHOST", 900)):
            self.give_experience(login, amount)
        self.disable("GHOST")
        self.sign_in(self.client)
        page = self.client.get("/rankings/levels").text
        board = page.split('<table class="table board levels">', 1)[1].split("</table>", 1)[0]
        rows = re.findall(r'<td class="num place">(\d+)</td>.*?<a href="/dj/(\d+)">([^<]+)</a>.*?'
                          r'<span class="level-n"><span class="gem"[^>]*></span>Lv (\d+)</span>.*?'
                          r'<td class="num score wide-only">([\d,]+)</td>',
                          board, re.S)
        self.assertEqual(rows, [("1", str(rio["id"]), "RIO", "3", "50"), ("1", str(kai["id"]), "KAI", "3", "50"),
                                ("3", str(nova["id"]), "DJ NOVA", "2", "20")])
        # The last level's row: a full meter and no share; NOVA's row (one's own) tinted, with its share.
        self.assertIn('aria-valuenow="100" aria-label="Lv 3, the last level"', board)
        self.assertRegex(board, re.compile(r'<tr class="me p3">.*?aria-valuenow="23".*?'
                                           r'<span class="level-share"[^>]*>23%</span>', re.S))
        # The first three on the podium's plates: the level's gem and number, the experience under it.
        podium = page.split('<div class="podium">', 1)[1].split('<div class="card k-list">', 1)[0]
        self.assertEqual(re.findall(r'<span class="total level"><span class="gem" data-tier="0" aria-hidden="true">'
                                    r'</span>Lv (\d+)</span><span class="label">([^<]+)</span>', podium),
                         [("3", "50 EXP"), ("3", "50 EXP"), ("2", "20 EXP")])
        # The tab beside the modes, lit; the icons from the card tables' pictures.
        self.assertIn('<a href="/rankings/levels" class="on">Level</a>', page)
        self.assertIn('<img class="row-icon" src="/cards/icon/1.png"', board)
        # The API's twin: the same rows.
        token = self.client.post("/api/v1/session", json={"login_id": "NOVA", "password": "pass1234"}).json()["token"]
        answer = self.client.get("/api/v1/rankings/levels", headers={"Authorization": "Bearer " + token}).json()
        self.assertEqual([(r["place"], r["dj_name"], r["level"], r["exp"], r["level_start"], r["next_level"])
                          for r in answer["rows"]],
                         [(1, "RIO", 3, 50, 43, None), (1, "KAI", 3, 50, 43, None), (3, "DJ NOVA", 2, 20, 13, 43)])

    def test_without_the_games_levels_there_is_no_ranking_by_level(self):
        import os
        from opendmt3.server.services import cards
        self.make()
        self.give_experience("NOVA", 20)
        self.sign_in(self.client)
        os.remove(os.path.join(self.tmp, cards.FILE))
        # No tab beside the modes, and the page itself says there is nobody (no level without the table).
        self.assertNotIn('href="/rankings/levels"', self.client.get("/rankings").text)
        self.assertIn("No DJ has experience yet.", self.client.get("/rankings/levels").text)


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class PodiumsTest(ClubBase):

    def test_each_songs_podium_is_its_first_three_players_the_earlier_first_on_equal_scores(self):
        self.catalog([{"number": 1, "title": "Made-up First", "composer": "Nobody", "star": [3, 5, 7, 9]},
                      {"number": 2, "title": "Made-up Second", "composer": "Somebody", "star": [2, 4, 6, 8]},
                      {"number": 3, "title": "Made-up Third", "composer": "Nobody", "star": [1, 1, 1, 1]}])
        people = {name: self.make(name, dj="DJ " + name) for name in ("NOVA", "RIO", "KAI", "SUN", "GHOST")}
        # Song 1, pattern 1: RIO's two plays (their lower one is passed over), KAI and SUN equal (the earlier first),
        # NOVA fourth (off the podium), GHOST above them all but disabled.
        for name, score, at in (("RIO", 900, 10), ("RIO", 800, 11), ("KAI", 700, 30), ("SUN", 700, 20),
                                ("NOVA", 600, 40), ("GHOST", 999, 50)):
            self.play(people[name], 1, 1, score, at=at)
        # Song 2 has one player on pattern 1, and others on pattern 2 only; song 3 nobody on pattern 1.
        self.play(people["NOVA"], 2, 1, 500, at=60)
        self.play(people["RIO"], 2, 2, 400, at=61)
        self.play(people["KAI"], 3, 2, 300, at=62)
        self.disable("GHOST")
        self.sign_in(self.client, "SUN")
        page = self.client.get("/rankings/songs?mode=0&pattern=1").text
        rows = page.split('<table class="table podiums">', 1)[1].split("</table>", 1)[0].split("<tr data-find")[1:]
        found = [(re.search(r'href="/songs/(\d+)">', row).group(1),
                  re.findall(r'<a href="/dj/\d+">([^<]+)</a>.*?<span class="score">([\d,]+)</span>', row, re.S))
                 for row in rows]
        # The most played song first (as Songs), each with its places; song 3 has no podium on pattern 1.
        self.assertEqual(found, [("1", [("DJ RIO", "900"), ("DJ SUN", "700"), ("DJ KAI", "700")]),
                                 ("2", [("DJ NOVA", "500")])])
        # The chart's level under the title, one's own place tinted with its tag, the empty places a dash.
        self.assertIn('<span class="by">Lv 3</span>', rows[0])
        self.assertRegex(rows[0], r'<td class="podium-place place-2 me" data-label="2nd">.*?DJ SUN</a> '
                                  r'<span class="tag you">You</span>')
        self.assertEqual(rows[1].count('<span class="muted">-</span>'), 2)
        # The pattern's tabs, this one lit; By song lit among the views; Find narrows by the title or the composer.
        self.assertIn('<a href="/rankings/songs?mode=0&amp;pattern=1" class="on">Pattern 1</a>', page)
        self.assertIn('<a href="/rankings/songs?mode=0&amp;pattern=1" class="on">By song</a>', page)
        found = self.client.get("/rankings/songs?mode=0&pattern=1&q=somebody").text
        self.assertIn("1 of 2 songs", found)
        self.assertNotIn('href="/songs/1"', found.split('<table class="table podiums">', 1)[1])
        # Pattern 2: RIO's song 2 and KAI's song 3.
        page = self.client.get("/rankings/songs?mode=0&pattern=2").text
        self.assertEqual(re.findall(r'<a class="song" href="/songs/(\d+)">', page), ["2", "3"])

    def test_the_api_gives_the_same_podiums_and_refuses_a_pattern_the_game_has_not(self):
        self.catalog([{"number": 1, "title": "Made-up First", "composer": "Nobody", "star": [3, 5, 7, 9]}])
        nova = self.make()
        self.play(nova, 1, 1, 600, at=40)
        token = self.client.post("/api/v1/session", json={"login_id": "NOVA", "password": "pass1234"}).json()["token"]
        headers = {"Authorization": "Bearer " + token}
        answer = self.client.get("/api/v1/rankings/songs?mode=0&pattern=1", headers=headers).json()
        self.assertEqual((answer["mode"], answer["pattern"], answer["total"]), (0, 1, 1))
        song = answer["songs"][0]
        self.assertEqual((song["number"], song["title"], song["level"]), (1, "Made-up First", 3))
        self.assertEqual([(p["place"], p["dj_name"], p["score"], p["player"]) for p in song["places"]],
                         [(1, "DJ NOVA", 600, nova["id"])])
        for bad in ("5", "0", "x", "\u0663"):
            self.assertEqual(self.client.get("/api/v1/rankings/songs?pattern=" + bad, headers=headers).status_code,
                             400, bad)
        # The page takes a pattern it cannot read as the first one.
        self.sign_in(self.client)
        self.assertIn('class="on">Pattern 1</a>', self.client.get("/rankings/songs?pattern=9").text)


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class CardMoveTest(ClubBase):
    """The member card's number on My account and the move to a new card, there, on the admin's page of a player and
    in the API."""

    def card_of(self, login_id):
        store = self.site.accounts()
        try:
            return store.by_login(login_id)["card"]
        finally:
            store.db.close()

    def test_my_account_shows_the_number_four_by_five_hidden_but_its_end_and_moves_it_with_the_password(self):
        self.make()
        old = self.card_of("NOVA")
        self.sign_in(self.client)
        page = self.client.get("/account").text
        groups = " ".join(old[i:i + 4] for i in range(0, 20, 4))
        hidden = " ".join(["\u2022" * 4] * 4 + [old[-4:]])
        # The read-only slot shows the hidden form, its groups apart by thin dashes; Show puts the whole of it there
        # (site.js), the page holding both.
        self.assertIn('<span class="number" id="card-number" role="text" data-full="%s" data-hidden="%s"'
                      % (groups, hidden), page)
        self.assertIn(">%s</span>" % "<i>\u2013</i>".join(["\u2022" * 4] * 4 + [old[-4:]]), page)
        self.assertIn('data-reveal-card="card-number"', page)
        # Home's card shows the end alone, never the whole number.
        self.assertNotIn(old, self.client.get("/").text)
        token = self.form_token(self.client, "/account")
        # A wrong password: said under its own field, the card the same, the section that has it open.
        page = self.client.post("/account", data={"csrf": token, "action": "card_move", "current": "wrongpass"}).text
        self.assertIn('<span class="field-error" id="move-current-error" role="alert">The current password is not '
                      'right.</span>', page)
        self.assertIn('data-open="security"', page)
        self.assertEqual(self.card_of("NOVA"), old)
        # The right one: a new card, the old one never logs in again, and the page says the new end.
        answer = self.client.post("/account", data={"csrf": token, "action": "card_move", "current": "pass1234"},
                                  follow_redirects=False)
        self.assertEqual((answer.status_code, answer.headers["location"]), (303, "/account?done=card_move#member-card"))
        new = self.card_of("NOVA")
        self.assertNotEqual(new, old)
        page = self.client.get(answer.headers["location"]).text
        self.assertIn("Moved to the card ending %s." % new[-4:], page)
        # Still signed in (a move keeps the sign-ins), the new number in the slot's whole form.
        self.assertIn('data-full="%s"' % " ".join(new[i:i + 4] for i in range(0, 20, 4)), page)

    def test_wrong_passwords_on_the_move_are_counted_as_a_sign_ins(self):
        self.make()
        self.sign_in(self.client)
        token = self.form_token(self.client, "/account")
        for _ in range(5):
            self.client.post("/account", data={"csrf": token, "action": "card_move", "current": "wrongpass"})
        page = self.client.post("/account", data={"csrf": token, "action": "card_move", "current": "pass1234"}).text
        # Held back as a sign-in would be: the card stays, and the field says to wait.
        said = re.search(r'<span class="field-error" id="move-current-error" role="alert">([^<]*)</span>', page)
        self.assertIn("wait", said.group(1).lower())

    def test_an_admin_moves_a_player_and_sees_their_old_cards_and_a_cabinets_tries(self):
        self.admin()
        self.make()
        old = self.card_of("NOVA")
        token = self.form_token(self.client, "/admin/players/NOVA")
        page = self.client.post("/admin/players/NOVA", data={"csrf": token, "action": "card_move"}).text
        new = self.card_of("NOVA")
        self.assertNotEqual(new, old)
        self.assertIn("Moved NOVA to the card ending %s." % new[-4:], page)
        # A cabinet tries the old one: counted on its row.
        store = self.site.accounts()
        try:
            store.retired_try(old, "198.51.100.7:50000")
        finally:
            store.db.close()
        page = self.client.get("/admin/players/NOVA").text
        self.assertIn('<span class="card-end">%s</span>' % "<i>\u2013</i>".join(["\u2022" * 4] * 4 + [new[-4:]]), page)
        old_cards = page.split('<div id="old-cards"', 1)[1].split("</table>", 1)[0]
        self.assertIn('<td class="card-end">\u2026%s</td>' % old[-4:], old_cards)
        self.assertIn("Moved by an admin", old_cards)
        self.assertIn('<span class="tried">Once, ', old_cards)
        self.assertIn("from 198.51.100.7:50000", old_cards)
        # The admin never sees more than the ends.
        self.assertNotIn(old, page)
        self.assertNotIn(new, page)

    def test_the_api_moves_a_card_with_the_password_and_an_admin_moves_a_players(self):
        self.make("BOSS", dj="BOSS", admin=True)
        self.make()
        old = self.card_of("NOVA")
        signed = self.client.post("/api/v1/session", json={"login_id": "NOVA", "password": "pass1234"}).json()
        headers = {"Authorization": "Bearer " + signed["token"]}
        self.assertEqual(self.client.post("/api/v1/me/card", json={"password": "wrongpass"}, headers=headers)
                         .status_code, 403)
        self.assertEqual(self.client.post("/api/v1/me/card", json={}, headers=headers).status_code, 403)
        moved = self.client.post("/api/v1/me/card", json={"password": "pass1234"}, headers=headers)
        self.assertEqual(moved.status_code, 200)
        self.assertNotEqual(moved.json()["card"], old)
        self.assertIsNotNone(moved.json()["card_since"])
        # The token goes on: the launcher asks for the card again at its next PLAY and gets the new one.
        self.assertEqual(self.client.get("/api/v1/me", headers=headers).json()["card"], moved.json()["card"])
        # An admin's move, by the player's ID: the player's state with the old card in old_cards.
        boss = self.client.post("/api/v1/session", json={"login_id": "BOSS", "password": "pass1234"}).json()["token"]
        answer = self.client.post("/api/v1/players/NOVA/card", headers={"Authorization": "Bearer " + boss}).json()
        self.assertEqual([c["why"] for c in answer["old_cards"]], ["admin", "moved"])
        self.assertEqual(answer["card_end"], self.card_of("NOVA")[-4:])
        # A player's token cannot move another's card.
        self.assertEqual(self.client.post("/api/v1/players/BOSS/card", headers=headers).status_code, 403)


if __name__ == "__main__":
    unittest.main()
