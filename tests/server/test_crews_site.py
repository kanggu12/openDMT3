"""Tests for the crews on the players' site: CREW (a player's invites, making a crew, the first crews), a crew's page as
a visitor, an invited player, a member and its leader see it and every change they make there, Home's crew and invites,
a DJ's crew and a leader's invite from the DJ's page, Rankings' CREWS, the API's twin of the DJ's crew, and the two
sites apart (the crews' pages are the players' site's alone).

They need the web libraries (Starlette, Jinja2, httpx for the test client); without them they are skipped. Every
player, crew and picture here is made up.
"""

import json
import os
import re
import unittest

from tests.server.test_club import ClubBase
from tests.server.test_players import TABLES
from tests.server.test_web import WEB

# The made-up crew emblems beside the DJ cards' tables: two plates, pattern 0 (none) and one pattern, and a crew point
# table of the game's shape (its first five modes' win, loss and challenge bonuses).
CREW_TABLES = {"crew_plate": [{"number": 1, "grade": ""}, {"number": 2, "grade": "S"}],
               "crew_pattern": [{"number": 0, "grade": ""}, {"number": 1, "grade": "A"}],
               "crew_points": [[12, 0, 0], [12, 0, 0], [10, 0, 0], [20, 13, 5], [15, 0, 0]]}


class CrewSiteBase(ClubBase):
    """ClubBase with the made-up crew emblems where the site reads them, and the crews' service at hand."""

    def setUp(self):
        super().setUp()
        from opendmt3.server.services import cards
        with open(os.path.join(self.tmp, cards.FILE), "w") as f:
            json.dump(dict(TABLES, **CREW_TABLES), f)
        for kind in cards.CREW_KINDS:
            os.makedirs(os.path.join(self.tmp, cards.FOLDER, kind), exist_ok=True)
            for item in CREW_TABLES[kind]:
                with open(os.path.join(self.tmp, cards.FOLDER, kind, "%d.png" % item["number"]), "wb") as f:
                    f.write(b"\x89PNG\r\n\x1a\n" + kind.encode())

    def service(self, call, *args, **kwargs):
        """One call of the crews' service on a connection of its own (the test's own changes, as a player's would be)."""
        from opendmt3.server import db
        from opendmt3.server.services import crews
        connection = db.connect(self.site.db_path)
        try:
            return getattr(crews.Crews(connection), call)(*args, **kwargs)
        finally:
            connection.close()

    def crew(self, leader, name, members=()):
        """A crew led by `leader` (an account row) with `members` (rows) joined on their invites; its number."""
        crew = self.service("make", leader["id"], name, leader["login_id"])
        for member in members:
            self.service("invite", crew, member["id"], leader["id"], leader["login_id"])
            self.service("join", crew, member["id"], member["login_id"])
        return crew

    def post(self, path, **data):
        """A form of a signed-in page as a browser sends it (with the sign-in's form token), not followed."""
        return self.client.post(path, data=dict(data, csrf=self.form_token(self.client, "/")), follow_redirects=False)

    def as_player(self, login_id):
        """self.client signed in as `login_id` from now on (its cookie replaced), in English."""
        self.client.cookies.clear()
        self.sign_in(self.client, login_id)

    def toast(self, page):
        """The words of the page's toast, or None."""
        # The toast of what was done (data-toast), never the empty one a script fills in later.
        found = re.search(r'data-toast>\s*<p class="toast-words">([^<]*)</p>', page)
        return found.group(1) if found else None


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class CrewsPageTest(CrewSiteBase):
    """CREW (/crews): a player's way into a crew while they are in none."""

    def test_the_invite_search_finds_a_name_in_any_ascii_case_and_takes_likes_marks_as_letters(self):
        # SITE-287: by the DJ names' keys (a server's LIKE minds case, SQLite's did not), the escape `!`.
        from opendmt3.server.web import crew_views
        for login_id, dj in (("A1", "Mix%Ab"), ("A2", "MixXAb"), ("A3", "Hi_Lo"), ("A4", "HiXLo"), ("A5", "Wow!")):
            self.make(login_id, dj=dj)
        self.assertEqual([r["dj_name"] for r in crew_views.find(self.site, "mix%a")], ["Mix%Ab"])
        self.assertEqual([r["dj_name"] for r in crew_views.find(self.site, "I_l")], ["Hi_Lo"])
        self.assertEqual([r["dj_name"] for r in crew_views.find(self.site, "w!")], ["Wow!"])
        self.assertEqual([r["dj_name"] for r in crew_views.find(self.site, "AB")], ["Mix%Ab", "MixXAb"])

    def test_a_player_in_no_crew_sees_their_invites_the_form_and_the_first_crews_in_both_languages(self):
        nova, kai, zoe = self.make(), self.make("KAI", dj="KAI"), self.make("ZOE", dj="ZOE")
        first = self.crew(kai, "FIRST")
        self.service("invite", first, nova["id"], kai["id"], "KAI")
        self.crew(zoe, "가나다라마바사아자차")
        self.as_player("NOVA")
        page = self.client.get("/crews").text
        # The menu's CREW is lit, the invite is a row with the crew's members, who asked, and its two answers.
        self.assertIn('<a href="/crews" class="on" aria-current="page">CREW</a>', page)
        invites = page.split('id="invites"', 1)[1].split("</ul>", 1)[0]
        self.assertIn('<a class="crew-row-name" href="/crews/%d">FIRST</a>' % first, invites)
        self.assertIn("1 / 30 members · Invited by KAI", invites)
        self.assertEqual(re.findall(r'name="action" value="(\w+)"', invites), ["join", "decline"])
        # The form that makes a crew holds the page's one main key; the first crews beside it, by their points.
        self.assertEqual(page.count('class="btn primary"'), 1)
        self.assertIn('maxlength="10"', page)
        self.assertIn("Up to 10 characters.", page)
        top = page.split('class="past-top top-crews"', 1)[1].split("</ol>", 1)[0]
        self.assertEqual(re.findall(r'<span>([^<]+)</span></a>', top), ["FIRST", "가나다라마바사아자차"])
        # In Korean, the same page in its words.
        self.client.cookies.set("opendmt3_lang", "ko")
        page = self.client.get("/crews").text
        self.assertIn("크루원 1 / 30명 · KAI의 초대", page)
        self.assertIn("최대 10자", page)
        self.assertIn(">크루 만들기</button>", page)

    def test_making_a_crew_opens_its_page_and_a_refused_name_is_said_under_its_field(self):
        nova, kai = self.make(), self.make("KAI", dj="KAI")
        self.crew(kai, "TAKEN")
        self.as_player("NOVA")
        # A name taken in another letter case: said under the field, the name as typed kept in it, no crew made.
        page = self.post("/crews", action="make", name="Taken").text
        self.assertIn('<span class="field-error" id="crew-name-error" role="alert">The name Taken is taken.</span>',
                      page)
        self.assertIn('value="Taken"', page)
        self.assertIsNone(self.service("of", nova["id"]))
        # A name the game cannot show whole (eleven places): refused the same way.
        self.assertIn("A crew&#39;s name is 1 to 10 characters.", self.post("/crews", action="make", name="W" * 11).text)
        # A good name: the crew's own page, which says it was made, with its maker leading it.
        answer = self.post("/crews", action="make", name="  NEW ONE ")
        crew = self.service("of", nova["id"])
        self.assertEqual((crew["name"], crew["role"]), ("NEW ONE", "leader"))
        self.assertEqual((answer.status_code, answer.headers["location"]), (303, "/crews/%d?done=made" % crew["id"]))
        self.assertEqual(self.toast(self.client.get(answer.headers["location"]).text), "Made NEW ONE.")
        # In a crew, CREW is that crew's page.
        answer = self.client.get("/crews", follow_redirects=False)
        self.assertEqual((answer.status_code, answer.headers["location"]), (303, "/crews/%d" % crew["id"]))

    def test_accepting_joins_and_declining_says_whose_invite_went(self):
        nova, kai, zoe = self.make(), self.make("KAI", dj="KAI"), self.make("ZOE", dj="ZOE")
        first, second = self.crew(kai, "FIRST"), self.crew(zoe, "SECOND")
        for crew, leader in ((first, kai), (second, zoe)):
            self.service("invite", crew, nova["id"], leader["id"], leader["login_id"])
        self.as_player("NOVA")
        # Decline: CREW again, saying which crew's invite went; that crew cannot ask again for a while.
        answer = self.post("/crews", action="decline", crew=str(second))
        self.assertEqual(answer.headers["location"], "/crews?done=declined&crew=%d" % second)
        page = self.client.get(answer.headers["location"]).text
        self.assertEqual(self.toast(page), "Declined the invite of SECOND.")
        self.assertNotIn('href="/crews/%d">SECOND' % second, page.split('id="make"', 1)[0])
        self.assertTrue(self.service("declined_lately", second, nova["id"]))
        # Accept: the crew's page, NOVA a member of it.
        answer = self.post("/crews", action="join", crew=str(first))
        self.assertEqual(answer.headers["location"], "/crews/%d?done=joined" % first)
        self.assertEqual(self.toast(self.client.get(answer.headers["location"]).text), "Joined FIRST.")
        self.assertEqual(self.service("of", nova["id"])["role"], "member")
        # An invite that is not there (a number edited by hand, or answered already): said in the toast.
        self.service("leave", nova["id"], "NOVA")
        page = self.post("/crews", action="join", crew=str(first)).text
        self.assertEqual(self.toast(page), "No invite from this crew.")
        # (A sentence ending with the value it names has no full stop after it: errors.closed.)
        self.assertEqual(self.toast(self.post("/crews", action="join", crew="x").text), "No crew x")

    def test_a_form_from_an_old_page_changes_nothing(self):
        self.make()
        self.as_player("NOVA")
        page = self.client.post("/crews", data={"csrf": "old", "action": "make", "name": "LATE"}).text
        self.assertEqual(self.toast(page), "The form expired; try again.")
        self.assertIsNone(self.service("of", 1))


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class CrewPageTest(CrewSiteBase):
    """A crew's page (/crews/{crew}) as each reader sees it, and every change made there."""

    def setUp(self):
        super().setUp()
        # KAI leads MADE UP with NOVA and ZOE; RIO, a member too, is banned; MIA is invited; ZED is in no crew.
        self.kai, self.nova = self.make("KAI", dj="KAI"), self.make()
        self.zoe, self.rio = self.make("ZOE", dj="ZOE"), self.make("RIO", dj="RIO")
        self.mia, self.zed = self.make("MIA", dj="MIA"), self.make("ZED", dj="DJ ZED")
        self.made_up = self.crew(self.kai, "MADE UP", (self.nova, self.zoe, self.rio))
        self.disable("RIO")
        self.service("invite", self.made_up, self.mia["id"], self.kai["id"], "KAI")
        # A few points: NOVA's sessions, ZOE's.
        self.service("credit", self.nova["id"], 36, "server")
        self.service("credit", self.zoe["id"], 12, "server")
        self.path = "/crews/%d" % self.made_up

    def members(self, page):
        """The members' names in the order the page lists them."""
        table = page.split('id="members"', 1)[1].split("</table>", 1)[0]
        return re.findall(r'<a href="/dj/\d+">([^<]+)</a>', table)

    def test_everyone_sees_the_head_and_the_members_a_banned_member_hidden_but_counted(self):
        self.as_player("ZED")
        page = self.client.get(self.path).text
        # The head: the emblem's tile at the crew head's size, the figures, the leader; no keys for a visitor.
        self.assertIn('<span class="emblem big" style="--size: 96px" aria-hidden="true">', page)
        self.assertIn('<span class="value">48</span><span class="label">Crew points</span>', page)
        # Three members shown, four counted toward the most (RIO, banned, keeps the place).
        self.assertIn('<span class="value">3 / 30</span><span class="label">Members</span>', page)
        self.assertEqual(self.members(page), ["DJ NOVA", "ZOE", "KAI"])
        self.assertNotIn("RIO", page)
        self.assertIn('<span class="tag role">Leader</span>', page)
        self.assertNotIn('name="action"', page.split("</main>", 1)[0].split('id="members"', 1)[1])
        self.assertNotIn("crew-you", page)
        # The members across the page, a board; the leader's cards are the leader's alone.
        self.assertIn('class="table members board"', page)
        self.assertNotIn('class="band-head"', page.split('id="members"', 1)[1].split("</table>", 1)[0])
        for card in ('role="search"', 'class="invited"', 'id="settings"', 'id="emblem"',
                     'id="disband"'):
            self.assertNotIn(card, page)
        # Korean.
        self.client.cookies.set("opendmt3_lang", "ko")
        page = self.client.get(self.path).text
        self.assertIn('<span class="label">크루 포인트</span>', page)
        self.assertIn('<span class="tag role">리더</span>', page)

    def test_an_invited_player_answers_at_the_heads_foot(self):
        self.as_player("MIA")
        page = self.client.get(self.path).text
        foot = page.split('<div class="crew-you">', 1)[1].split("</div>", 1)[0]
        self.assertIn("KAI invited you · ", foot)
        # Accept is the page's main key, Decline beside it.
        self.assertIn('value="join"><button class="btn primary">Accept</button>', foot)
        self.assertIn('value="decline"><button class="btn">Decline</button>', foot)
        answer = self.post(self.path, action="join")
        self.assertEqual(answer.headers["location"], self.path + "?done=joined")
        page = self.client.get(answer.headers["location"]).text
        self.assertEqual(self.toast(page), "Joined MADE UP.")
        self.assertIn("MIA", self.members(page))
        # A member now: the head's foot says since when, with the way out.
        self.assertIn("Member since ", page)

    def test_a_member_leaves_after_the_question_and_crew_says_so(self):
        self.as_player("ZOE")
        page = self.client.get(self.path).text
        # The way out at the head's foot, asked first in the warn tone, saying the points stay.
        foot = page.split('<div class="crew-you">', 1)[1].split("</div>", 1)[0]
        self.assertIn("Your points 12", foot)
        self.assertIn('data-ask="Leave MADE UP?"', foot)
        self.assertIn('data-ask-detail="Your points stay with the crew. Joining again takes a new invite."', foot)
        self.assertIn('data-ask-tone="warn"', foot)
        # ZOE's own row in the members' list is tinted and tagged.
        self.assertIn('<tr class="me">', page)
        self.assertIn('<span class="tag you">You</span>', page)
        answer = self.post(self.path, action="leave")
        self.assertEqual(answer.headers["location"], "/crews?done=left&crew=%d" % self.made_up)
        self.assertEqual(self.toast(self.client.get(answer.headers["location"]).text), "Left MADE UP.")
        self.assertIsNone(self.service("of", self.zoe["id"]))
        # The points ZOE earned stay with the crew.
        self.assertEqual(self.service("points", self.made_up), 48)

    def test_a_member_has_none_of_the_leaders_changes(self):
        self.as_player("NOVA")
        for action, extra in (("rename", {"name": "MINE"}), ("remove", {"player": str(self.zoe["id"])}),
                              ("leader", {"player": str(self.nova["id"])}), ("disband", {}),
                              ("invite", {"player": str(self.zed["id"])}), ("cancel", {"player": str(self.mia["id"])}),
                              ("emblem", {"plate": "2", "pattern": "1"})):
            page = self.post(self.path, action=action, **extra).text
            self.assertEqual(self.toast(page), "Only the crew&#39;s leader may do this.", action)
        self.assertEqual(self.service("by_id", self.made_up)["name"], "MADE UP")
        self.assertEqual(len(self.members(self.client.get(self.path).text)), 3)

    def test_the_leader_finds_a_dj_and_invites_them_and_takes_an_invite_back(self):
        self.as_player("KAI")
        page = self.client.get(self.path).text
        # Inviting is the members' sheet's: the search at its band's right end (the site's search, a short key)...
        band = page.split('<div class="band-head">', 1)[1].split("</form>", 1)[0]
        self.assertIn("<h3>Members</h3>", band)
        self.assertIn('placeholder="DJ name" aria-label="Find a DJ to invite"', band)
        self.assertIn('<button class="btn small">Find</button>', band)
        self.assertNotIn('class="card wide crew-invite"', page)
        # ...and the invites waiting as its last rows, after the members: MIA's, until when it waits, with Cancel.
        table = page.split('id="members"', 1)[1].split("</table>", 1)[0]
        invited = table.split('<tr class="invited">', 1)[1]
        self.assertLess(table.index('href="/dj/%d">ZOE</a>' % self.zoe["id"]), table.index('<tr class="invited">'))
        self.assertIn('<a class="invited-name" href="/dj/%d">MIA</a>' % self.mia["id"], invited)
        self.assertIn('<span class="invite-state">Invited · until <span class="when">', invited)
        self.assertIn('name="action" value="cancel"><input type="hidden" name="player" value="%d"><button '
                      'class="btn small">Cancel</button>' % self.mia["id"], invited)
        # Find: a strip under the band, each DJ whose name has the words with Invite or why not.
        page = self.client.get(self.path + "?find=dj").text
        strip = page.split('<div class="find-strip">', 1)[1].split("</ul>", 1)[0]
        self.assertLess(page.index('<div class="find-strip">'), page.index('<table class="table members managed">'))
        self.assertIn('href="/dj/%d">DJ NOVA</a>' % self.nova["id"], strip)
        self.assertIn('<span class="crew-row-why">In a crew</span>', strip)
        self.assertIn('name="player" value="%d"><button class="btn small">Invite</button>' % self.zed["id"], strip)
        self.assertIn('value="dj"', page.split('<div class="band-head">', 1)[1].split("</form>", 1)[0])
        self.assertIn("No DJ found by that name.", self.client.get(self.path + "?find=nobody").text)
        # Invite: back at the members' sheet, saying whom; ZED's invite waits, a row of the sheet.
        answer = self.post(self.path, action="invite", player=str(self.zed["id"]))
        self.assertEqual(answer.headers["location"], self.path + "?done=invited&player=%d#members" % self.zed["id"])
        self.assertEqual(self.toast(self.client.get(answer.headers["location"]).text), "Invited DJ ZED.")
        self.assertIsNotNone(self.service("invite_of", self.made_up, self.zed["id"]))
        # Again: refused, in the toast.
        self.assertEqual(self.toast(self.post(self.path, action="invite", player=str(self.zed["id"])).text),
                         "DJ ZED is invited already.")
        # Cancel: the invite gone.
        answer = self.post(self.path, action="cancel", player=str(self.zed["id"]))
        self.assertEqual(self.toast(self.client.get(answer.headers["location"]).text), "Took back the invite of DJ ZED.")
        self.assertIsNone(self.service("invite_of", self.made_up, self.zed["id"]))
        # A form naming no DJ's number: no such DJ.
        self.assertEqual(self.toast(self.post(self.path, action="invite", player="x").text), "No DJ x")

    def test_a_full_crew_asks_nobody(self):
        self.service("set_most", self.made_up, 4, "BOSS")
        self.as_player("KAI")
        # The band says so where the search would be; no DJs found under it, whatever the address asks.
        page = self.client.get(self.path + "?find=dj").text
        band = page.split('<div class="band-head">', 1)[1].split("</div>", 1)[0]
        self.assertIn('<p class="band-note">The crew is full: 4 members.</p>', band)
        self.assertNotIn('role="search"', page)
        self.assertNotIn('class="find-strip"', page)
        # The invite already waiting stays a row of the sheet, to take back.
        self.assertIn('<tr class="invited">', page)

    def test_the_leader_hands_over_and_removes_each_asked_first(self):
        self.as_player("KAI")
        page = self.client.get(self.path).text
        # Each other member's row has both keys, asked first; the leader's own row has none.
        table = page.split('id="members"', 1)[1].split("</table>", 1)[0]
        self.assertIn('class="table members managed"', page)
        self.assertEqual(table.count('value="leader"'), 2)
        self.assertIn('data-ask="Make DJ NOVA the leader?"', table)
        self.assertIn('data-ask="Remove ZOE from MADE UP?"', table)
        self.assertIn('data-ask-detail="Their points stay with the crew."', table)
        self.assertIn('<button class="btn small danger">Remove</button>', table)
        answer = self.post(self.path, action="remove", player=str(self.zoe["id"]))
        self.assertEqual(self.toast(self.client.get(answer.headers["location"]).text), "Removed ZOE from the crew.")
        answer = self.post(self.path, action="leader", player=str(self.nova["id"]))
        page = self.client.get(answer.headers["location"]).text
        self.assertEqual(self.toast(page), "DJ NOVA leads the crew now.")
        # KAI is a member now: none of the leader's cards, and the way out.
        self.assertNotIn('id="settings"', page)
        self.assertIn('value="leave"', page)
        self.assertEqual(self.service("of", self.nova["id"])["role"], "leader")

    def test_the_leader_renames_and_a_refused_name_is_said_under_its_field(self):
        other = self.make("JUNO", dj="JUNO")
        self.crew(other, "OTHER")
        self.as_player("KAI")
        page = self.post(self.path, action="rename", name="other").text
        self.assertIn('<span class="field-error" id="crew-rename-error" role="alert">The name other is taken.</span>',
                      page)
        self.assertIn('value="other"', page)
        answer = self.post(self.path, action="rename", name="RENAMED")
        self.assertEqual(answer.headers["location"], self.path + "?done=renamed")
        page = self.client.get(answer.headers["location"]).text
        self.assertEqual(self.toast(page), "Renamed the crew RENAMED.")
        self.assertIn('<h1 class="word crew-word">RENAMED</h1>', page)

    def test_the_leader_saves_the_emblem_from_the_pictures_the_server_has(self):
        self.as_player("KAI")
        page = self.client.get(self.path).text
        # Under the members' sheet: the name, the emblem beside it (its card spans the name's and the tray's rows) and
        # the danger tray under the name, in that order (a phone's column ends on the tray).
        order = [page.index(mark) for mark in ('id="members"', '<div class="card crew-settings" id="settings">',
                                               '<div class="card crew-emblem" id="emblem">',
                                               '<div class="card k-danger crew-disband" id="disband">')]
        self.assertEqual(order, sorted(order))
        # The editor laid across: the preview at the head's size beside the pictures to choose from, the plates open
        # at first, the chosen ones ticked, its key under them.
        editor = page.split('data-card-editor="crew"', 1)[1].split("</form>", 1)[0]
        self.assertLess(editor.index('class="emblem-preview"'), editor.index('class="emblem-pickers"'))
        self.assertEqual(re.findall(r'<details class="picker"( open)?>', editor), [" open", ""])
        self.assertIn('src="/cards/crew_plate/1.png"', editor)
        self.assertIn('name="plate" value="1" checked', editor)
        self.assertIn('name="pattern" value="1" checked', editor)
        self.assertIn("2 emblem plates", editor)
        self.assertIn('<button class="btn primary">Save the emblem</button>', editor)
        answer = self.post(self.path, action="emblem", plate="2", pattern="0")
        self.assertEqual(answer.headers["location"], self.path + "?done=emblem#emblem")
        page = self.client.get(answer.headers["location"]).text
        self.assertEqual(self.toast(page), "Saved the emblem.")
        crew = self.service("by_id", self.made_up)
        self.assertEqual((crew["plate"], crew["pattern"]), (2, 0))
        # Pattern 0 is none: the head's tile shows the plate alone.
        head = page.split('class="crew-top"', 1)[1].split('class="stats', 1)[0]
        self.assertIn("/cards/crew_plate/2.png", head)
        self.assertNotIn("crew_pattern", head)
        # A number without a picture: refused, nothing changed.
        self.assertEqual(self.toast(self.post(self.path, action="emblem", plate="9", pattern="0").text),
                         "There is no crew emblem plate 9")
        self.assertEqual(self.service("by_id", self.made_up)["plate"], 2)

    def test_without_the_pictures_the_emblem_is_the_names_first_letter(self):
        from opendmt3.server.services import cards
        os.remove(os.path.join(self.tmp, cards.FILE))
        self.as_player("KAI")
        page = self.client.get(self.path).text
        self.assertIn('<span class="emblem big" style="--size: 96px" aria-hidden="true"><span class="emblem-letter">M</span>',
                      page)
        # Nothing to pick: no emblem card, a row of the settings that says so, beside the danger tray.
        self.assertNotIn('class="card crew-emblem"', page)
        settings = page.split('id="settings"', 1)[1].split('id="disband"', 1)[0]
        self.assertIn('<p class="row-label">Emblem</p>', settings)
        self.assertIn("This server has no crew emblems yet.", settings)

    def test_the_leader_disbands_and_crew_names_what_went(self):
        self.as_player("KAI")
        page = self.client.get(self.path).text
        tray = page.split('id="disband"', 1)[1].split("</form>", 1)[0]
        self.assertIn('data-ask="Disband MADE UP?"', tray)
        self.assertIn('data-ask-detail="Its members leave, its invites and crew points go."', tray)
        self.assertIn('<button class="btn danger">Disband MADE UP</button>', tray)
        answer = self.post(self.path, action="disband")
        self.assertEqual(answer.headers["location"], "/crews?done=disbanded&crew=%d" % self.made_up)
        # The crew's name from its last line in the change log: the crew itself is gone.
        self.assertEqual(self.toast(self.client.get(answer.headers["location"]).text), "Disbanded MADE UP.")
        self.assertIsNone(self.service("by_id", self.made_up))
        self.assertEqual(self.client.get(self.path).status_code, 404)

    def test_a_page_of_no_crew_is_not_there(self):
        self.as_player("ZED")
        for path in ("/crews/999", "/crews/%d" % 2 ** 63):
            self.assertEqual(self.client.get(path).status_code, 404, path)
        # A done word for a number no crew ever had says nothing.
        self.assertIsNone(self.toast(self.client.get("/crews?done=disbanded&crew=999").text))
        self.assertIsNone(self.toast(self.client.get("/crews?done=left&crew=x").text))

    def test_a_crews_page_leaves_only_that_crew(self):
        other = self.make("JUNO", dj="JUNO")
        second = self.crew(other, "OTHER")
        # NOVA leaves, joins OTHER, then sends MADE UP's old page's Leave: refused, NOVA stays in OTHER.
        self.service("leave", self.nova["id"], "NOVA")
        self.service("invite", second, self.nova["id"], other["id"], "JUNO")
        self.service("join", second, self.nova["id"], "NOVA")
        self.as_player("NOVA")
        self.assertEqual(self.toast(self.post(self.path, action="leave").text), "You are not in this crew.")
        self.assertEqual(self.service("of", self.nova["id"])["id"], second)


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class CrewElsewhereTest(CrewSiteBase):
    """The crews beyond their own pages: Home, a DJ's page (and the API's twin), Rankings' CREWS, the menu."""

    def setUp(self):
        super().setUp()
        self.kai, self.nova, self.zoe = self.make("KAI", dj="KAI"), self.make(), self.make("ZOE", dj="ZOE")
        self.mia = self.make("MIA", dj="MIA")
        self.made_up = self.crew(self.kai, "MADE UP", (self.zoe,))
        self.other = self.crew(self.mia, "OTHER")
        self.service("credit", self.zoe["id"], 24, "server")
        self.service("credit", self.mia["id"], 12, "server")

    def test_home_says_ones_crew_or_the_invites_waiting(self):
        self.as_player("ZOE")
        facts = self.client.get("/").text.split('<dl class="facts">', 1)[1].split("</dl>", 1)[0]
        self.assertIn('<dt>Crew</dt><dd><a class="crew-cell" href="/crews/%d">' % self.made_up, facts)
        self.assertIn("<span>MADE UP</span></a>", facts)
        self.assertNotIn("Invites", facts)
        self.service("invite", self.made_up, self.nova["id"], self.kai["id"], "KAI")
        self.service("invite", self.other, self.nova["id"], self.mia["id"], "MIA")
        self.as_player("NOVA")
        facts = self.client.get("/").text.split('<dl class="facts">', 1)[1].split("</dl>", 1)[0]
        self.assertIn('<dt>Invites</dt><dd><a href="/crews">2</a></dd>', facts)
        self.assertNotIn("<dt>Crew</dt>", facts)

    def test_a_djs_page_shows_their_crew_and_a_leader_asks_them_in_from_it(self):
        self.as_player("KAI")
        # ZOE's crew: its emblem over its name, a way to its page, and ZOE's role.
        page = self.client.get("/dj/%d" % self.zoe["id"]).text
        self.assertIn('<a class="dj-crew" href="/crews/%d">' % self.made_up, page)
        self.assertIn('<span class="dj-crew-name">MADE UP</span><span class="dj-crew-role">Member</span>', page)
        # NOVA in no crew: KAI, a leader, may ask them in from here.
        page = self.client.get("/dj/%d" % self.nova["id"]).text
        self.assertIn('<input type="hidden" name="crew" value="%d"><button class="btn small">Invite to MADE UP</button>'
                      % self.made_up, page)
        answer = self.post("/dj/%d" % self.nova["id"], action="invite", crew=str(self.made_up))
        self.assertEqual(answer.headers["location"], "/dj/%d?done=invited" % self.nova["id"])
        page = self.client.get(answer.headers["location"]).text
        self.assertEqual(self.toast(page), "Invited DJ NOVA.")
        # Invited now: the key is gone (the invite waits), and a second one is refused in the toast.
        self.assertNotIn("Invite to MADE UP", page)
        self.assertEqual(self.toast(self.post("/dj/%d" % self.nova["id"], action="invite",
                                              crew=str(self.made_up)).text), "DJ NOVA is invited already.")
        # A member who does not lead sees no key; nor does a reader on their own page.
        self.as_player("ZOE")
        self.assertNotIn("Invite to", self.client.get("/dj/%d" % self.mia["id"]).text)
        # The API's twin gives the DJ's crew and the caller's own crew when it may ask them in.
        token = self.client.post("/api/v1/session", json={"login_id": "MIA", "password": "pass1234"}).json()["token"]
        dj = self.client.get("/api/v1/djs/%d" % self.zoe["id"], headers={"Authorization": "Bearer " + token}).json()
        self.assertEqual((dj["crew"]["crew"], dj["crew"]["name"], dj["crew"]["role"], dj["invite_to"]),
                         (self.made_up, "MADE UP", "member", None))
        self.service("cancel", self.made_up, self.nova["id"], "KAI")
        dj = self.client.get("/api/v1/djs/%d" % self.nova["id"], headers={"Authorization": "Bearer " + token}).json()
        self.assertEqual((dj["crew"], dj["invite_to"]["crew"], dj["invite_to"]["name"]), (None, self.other, "OTHER"))

    def test_rankings_crews_by_all_their_points_and_this_weeks(self):
        import time
        from opendmt3.server.web import common, strings
        self.as_player("ZOE")
        page = self.client.get("/rankings/crews").text
        # CREWS lit in the first row of tabs, TOTAL in the second; the plates and the table by points.
        self.assertIn('<a href="/rankings/crews" class="on">Crews</a>', page)
        self.assertIn('<a href="/rankings/crews" class="on">Total</a>', page)
        board = page.split('class="table board crews"', 1)[1].split("</table>", 1)[0]
        self.assertEqual(re.findall(r'<a href="/crews/\d+">([^<]+)</a>', board), ["MADE UP", "OTHER"])
        self.assertEqual(re.findall(r'class="num score">([\d,]+)<', board), ["24", "12"])
        # One's own crew: its row tinted and tagged, its plate too.
        self.assertIn('<tr class="me p1">', board)
        self.assertIn('<span class="tag you">Your crew</span>', board)
        self.assertIn('class="plate place-1 me"', page)
        # This week: its date line, the crews that earned points since its Monday (none before this week's credit).
        self.service("credit", self.mia["id"], 50, "server", now=common._week_start(time.time()) - 5)
        page = self.client.get("/rankings/crews?by=week").text
        first = common._week_name(strings.words("en"), common._week_start(time.time()))
        self.assertIn('<p class="page-note muted small">%s</p>' % first, page)
        board = page.split('class="table board crews"', 1)[1].split("</table>", 1)[0]
        self.assertEqual(re.findall(r'class="num score">([\d,]+)<', board), ["24", "12"])
        # Korean.
        self.client.cookies.set("opendmt3_lang", "ko")
        page = self.client.get("/rankings/crews").text
        self.assertIn(">크루</a>", page)
        self.assertIn('<span class="tag you">내 크루</span>', page)

    def test_an_empty_ranking_says_so_on_its_line(self):
        from opendmt3.server import db
        connection = db.connect(self.site.db_path)
        try:
            connection.execute("DELETE FROM crews")
        finally:
            connection.close()
        from opendmt3.server.services import records
        records.changed()
        self.as_player("ZOE")
        self.assertIn('<p class="page-note muted small">No crew yet.</p>', self.client.get("/rankings/crews").text)
        self.assertIn("No crew earned points this week yet.", self.client.get("/rankings/crews?by=week").text)

    def test_the_menu_has_crew_between_songs_and_download(self):
        self.as_player("NOVA")
        menu = self.client.get("/").text.split('<nav class="menu"', 1)[1].split("</nav>", 1)[0]
        self.assertEqual(re.findall(r'<a href="([^"]+)"', menu), ["/", "/rankings", "/songs", "/crews", "/download"])


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class SitesApartTest(CrewSiteBase):
    """The crews' pages are the players' site's: the admin site (its own port) has none of them."""

    def test_the_admin_site_has_no_players_crew_pages(self):
        from starlette.testclient import TestClient
        from opendmt3.server.web.app import Site, create_admin_app
        admin = self.make("BOSS", dj="BOSS", admin=True)
        crew = self.crew(admin, "MADE UP")
        site = Site(self.tmp, admin_address="http://127.0.0.1:4731/", admin_on_site_port=False)
        client = TestClient(create_admin_app(site), base_url="http://127.0.0.1:4731", client=("127.0.0.1", 50002))
        self.sign_in(client, "BOSS")
        for path in ("/crews", "/crews/%d" % crew, "/rankings/crews"):
            self.assertEqual(client.get(path).status_code, 404, path)
        # The players' site has them.
        self.as_player("BOSS")
        self.assertEqual(self.client.get("/crews/%d" % crew).status_code, 200)
