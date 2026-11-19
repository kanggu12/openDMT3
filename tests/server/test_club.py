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
    """SiteBase with the made-up DJ card tables (three levels: 0 to 12, 13 to 42, 43 and on) where the site reads them."""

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


if __name__ == "__main__":
    unittest.main()
