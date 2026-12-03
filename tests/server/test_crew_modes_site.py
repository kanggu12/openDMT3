"""Tests for CREW RACE and CREW CHALLENGE on the sites (CREWSITE): the players' missions with what they and their crew
cleared, a crew's course and races, a DJ's own, the admin's Missions pages with every change made there, what each form
refuses and where it says so, the pages before there is a song list, and the API's calls of the same.

They need the web libraries (Starlette, Jinja2, httpx for the test client); without them they are skipped. Every player,
crew, song and picture here is made up.
"""

import datetime
import html
import json
import os
import re
import time
import unittest

from opendmt3.server import crew_messages as cm
from opendmt3.server.services import accounts, activity, cards, catalog, mission_sets, missions, races, records
from tests.e2e.web import results
from tests.server.test_crew_modes import write_songs
from tests.server.test_crews_admin import CrewAdminBase
from tests.server.test_web import WEB

LIST = "/admin/crews/missions"


def words(page):
    """A page's text, each run of it between two tags, unescaped."""
    return [html.unescape(text.strip()) for text in re.findall(r">([^<>]+)<", page) if text.strip()]


class ModesBase(CrewAdminBase):
    """CrewAdminBase with a made-up song list, so the server has sets of its own."""

    def setUp(self):
        super().setUp()
        write_songs(self.tmp)
        self.songs = catalog.load(self.tmp)

    def on(self, kind, call, *args, **kwargs):
        """One call of a service (missions.Missions, races.Races) on a connection of its own."""
        from opendmt3.server import db
        connection = db.connect(self.site.db_path)
        try:
            return getattr(kind(connection), call)(*args, **kwargs)
        finally:
            connection.close()

    def mission_of(self, key, place=1):
        """A mission of a set the game has now."""
        each = next(s for s in self.on(missions.Missions, "sets", self.songs) if s["key"] == key)
        return each["missions"][place - 1]

    def clear(self, row, mission, kind=cm.CHALLENGE, points=800000):
        self.on(missions.Missions, "keep", row["id"], None,
                cm.mission_result(results.cleared(row["id"], mission["number"], kind, points)), mission["title"], time.time())

    def race(self, row, opponent, name, **kwargs):
        self.on(races.Races, "keep", row["id"], None, cm.race_result(results.race(row["id"], opponent, **kwargs)), name,
                time.time())

    def course(self, row, points, songs=(5, 6, 7)):
        from opendmt3.server import db
        connection = db.connect(self.site.db_path)
        try:
            number = activity.Activity(connection).start("198.51.100.9", row["id"])
            for song in songs:
                records.Records(connection).add(row["id"], "x", 1, results.stage(1, song, 1, points, (1, 2, 3, 4, 290), 60),
                                                session_id=number)
            races.Races(connection).offer(row["id"], number, 3 * points)
        finally:
            connection.close()

    def set_part(self, page, key):
        """The card of one set on the players' page."""
        return re.split(r'mission-set(?: locked)?" id="%s"' % key, page)[1].split('<div class="card k-list mission-set', 1)[0]


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class MissionsPageTest(ModesBase):
    """/crews/missions on the players' site."""

    def test_every_set_with_what_the_player_and_their_crew_cleared(self):
        # CREWSITE-01
        first, side = self.mission_of("warm_up"), self.mission_of("crew")
        self.clear(self.kai, first, points=700000)
        self.clear(self.kai, first, points=690000)
        self.clear(self.kai, side, cm.CREW_MISSION)
        self.clear(self.nova, side, cm.CREW_MISSION)
        self.as_player("KAI")
        page = self.client.get("/crews/missions").text
        # Every set of the game, this week's and the crew's first.
        keys = re.findall(r'mission-set[^"]*" id="(\w+)"', page)
        self.assertEqual(sorted(keys), sorted(["weekly", "crew"] + [s[0] for s in mission_sets.SETS]))
        # The head: one of the sets' missions cleared, and one of the crew's three by two of them, worth 10 per cent.
        head = words(page.split("missions-head", 1)[1].split('class="mission-sets"', 1)[0])
        total = sum(len(s["missions"]) for s in self.on(missions.Missions, "sets", self.songs) if s["kind"] != cm.CREW_MISSION)
        self.assertEqual(head[:8:2], ["1 / %d" % total, "0 / 3", "1 / 3", "+10%"])
        # The mission cleared: its best score, and how often; the next has what its first clear earns.
        warm = self.set_part(page, "warm_up")
        said = words(warm)
        self.assertIn("1 / 5", said)
        self.assertIn("700,000", said)
        self.assertIn("2 clears", said)
        self.assertEqual(warm.count("<details class=\"mission cleared\""), 1)
        # The crew's: who cleared it, each a way to their page.
        crew = self.set_part(page, "crew")
        self.assertIn('<a href="/dj/%d">DJ NOVA</a>' % self.nova["id"], crew)
        self.assertIn("2 of 2", " ".join(words(crew)))
        # In Korean.
        self.client.cookies.set("opendmt3_lang", "ko")
        page = self.client.get("/crews/missions").text
        self.assertIn("함께 클리어하세요.", page)

    def test_a_player_in_no_crew_and_under_a_sets_level(self):
        # CREWSITE-02
        self.as_player("MIA")
        page = self.client.get("/crews/missions").text
        self.assertIn('<a href="/crews">', self.set_part(page, "crew"))
        hard = next(s for s in self.on(missions.Missions, "sets", self.songs) if s["level"] > 1)
        self.assertIn('class="card k-list mission-set locked" id="%s"' % hard["key"], page)
        self.assertIn("Level %d" % hard["level"], " ".join(words(self.set_part(page, hard["key"]))).replace("Lv ", "Level "))

    def test_before_a_song_list_and_with_every_set_hidden_the_page_says_so(self):
        # CREWSITE-03
        for key in ["weekly", "crew"] + [s[0] for s in mission_sets.SETS]:
            self.on(missions.Missions, "show", key, False, "BOSS")
        self.as_player("KAI")
        hidden = self.client.get("/crews/missions")
        os.remove(os.path.join(self.tmp, catalog.FILE))
        none = self.client.get("/crews/missions")
        self.assertEqual((hidden.status_code, none.status_code), (200, 200))
        notes = [re.search(r'page-note muted">([^<]+)<', r.text).group(1) for r in (hidden, none)]
        self.assertNotEqual(*notes)
        for r in (hidden, none):
            self.assertNotIn("mission-set ", r.text)

    def test_the_sets_have_their_pictures_where_the_server_read_them(self):
        # CREWSITE-04
        self.as_player("KAI")
        self.assertNotIn("/cards/mission/", self.client.get("/crews/missions").text)
        with open(os.path.join(self.tmp, cards.FILE)) as f:
            tables = json.load(f)
        with open(os.path.join(self.tmp, cards.FILE), "w") as f:
            json.dump(dict(tables, mission=[{"number": 1, "grade": ""}]), f)
        os.makedirs(os.path.join(self.tmp, cards.FOLDER, "mission"))
        with open(os.path.join(self.tmp, cards.FOLDER, "mission", "1.png"), "wb") as f:
            f.write(b"\x89PNG made-up")
        page = self.client.get("/crews/missions").text
        # The one it has, on the set that has it; the others as before.
        self.assertIn('src="/cards/mission/1.png"', self.set_part(page, "warm_up"))
        self.assertEqual(page.count("/cards/mission/"), 1)
        self.assertEqual(self.client.get("/cards/mission/1.png").content, b"\x89PNG made-up")
        self.assertEqual(self.client.get("/cards/mission/2.png").status_code, 404)

    def test_signed_out_it_is_the_sign_in_and_the_admin_site_has_none(self):
        # CREWSITE-05
        self.client.cookies.clear()
        r = self.client.get("/crews/missions", follow_redirects=False)
        self.assertEqual((r.status_code, r.headers["location"].split("?")[0]), (303, "/signin"))


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class RacesPageTest(ModesBase):
    """CREW RACE on a crew's page and a DJ's."""

    def test_a_crews_course_and_its_races(self):
        # CREWSITE-06
        self.course(self.kai, 250000)
        self.course(self.nova, 270000, (8, 9, 10))
        self.race(self.kai, races.CREWS_FROM + self.other, "OTHER")
        self.race(self.nova, 41, "MADE CREW", won=False)
        self.as_player("KAI")
        page = self.client.get("/crews/%d" % self.made_up).text
        course = page.split('id="course"', 1)[1].split('id="races"', 1)[0]
        said = words(course)
        # Its best member's: their name, the total, the three songs with their scores.
        self.assertIn("NOVA", " ".join(said))
        self.assertIn("810,000", said)
        self.assertEqual([t for t in said if t.startswith("SONG")], ["SONG 08", "SONG 09", "SONG 10"])
        raced = page.split('id="races"', 1)[1].split("</ul>", 1)[0]
        # The newest first; a crew of this server is a way to its page, one of the game's own a name.
        self.assertEqual([t for t in words(raced) if t in ("WIN", "LOSE", "OTHER", "MADE CREW")],
                         ["LOSE", "MADE CREW", "WIN", "OTHER"])
        self.assertIn('<a href="/crews/%d">OTHER</a>' % self.other, raced)
        # The admin's page of the crew has the same two cards, its ways the admin site's.
        self.client.cookies.clear()
        self.sign_in(self.client, "BOSS")
        page = self.client.get(self.path).text
        self.assertIn('<a href="/admin/crews/%d">OTHER</a>' % self.other, page)
        # A crew gone since is a name.
        self.service("disband", self.other, "BOSS")
        self.assertNotIn('/admin/crews/%d">' % self.other, self.client.get(self.path).text)

    def test_a_crew_before_any_says_so(self):
        # CREWSITE-06
        self.as_player("KAI")
        page = self.client.get("/crews/%d" % self.made_up).text
        for part in ("course", "races"):
            self.assertIn('<p class="muted">', page.split('id="%s"' % part, 1)[1][:900], part)

    def test_a_djs_page_has_their_races_and_missions(self):
        # CREWSITE-07
        self.race(self.kai, 41, "MADE CREW")
        self.race(self.kai, 41, "MADE CREW", won=False)
        self.clear(self.kai, self.mission_of("warm_up"))
        self.as_player("NOVA")
        page = self.client.get("/dj/%d" % self.kai["id"]).text
        self.assertIn("First touch", page)
        r = self.client.get("/api/v1/djs/%d" % self.kai["id"], headers={"Authorization": "Bearer " + self.token("NOVA")})
        modes = r.json()["modes"]
        self.assertEqual((modes["races"], modes["missions"], [c["title"] for c in modes["clears"]]),
                         ({"won": 1, "lost": 1}, 1, ["First touch"]))
        # Before any of them, the page is without those cards.
        self.assertNotIn("First touch", self.client.get("/dj/%d" % self.mia["id"]).text)
        # More clears than the page lists: how many there are.
        self.assertNotIn("The latest 8 of", page)
        for _ in range(9):
            self.clear(self.kai, self.mission_of("warm_up"))
        self.assertIn("The latest 8 of 10", self.client.get("/dj/%d" % self.kai["id"]).text)

    def test_a_song_without_its_picture_has_its_ring(self):
        # CREWSITE-20
        os.makedirs(os.path.join(self.tmp, catalog.JACKETS))
        used = {s["song"] for each in self.on(missions.Missions, "sets", self.songs) for m in each["missions"] for s in m["stages"]}
        there = min(used)
        with open(os.path.join(self.tmp, catalog.JACKETS, "%d.png" % there), "wb") as f:
            f.write(b"made up")
        self.as_player("KAI")
        page = self.client.get("/crews/missions").text
        self.assertEqual(set(re.findall(r'src="/jackets/(\d+)\.png"', page)), {str(there)})
        self.assertIn('class="disc none"', page)

    def test_a_special_set_is_gone_from_the_page_the_moment_it_ends(self):
        # CREWSITE-21: the lists a page is made of are kept, whatever the day's hour it ends at.
        from opendmt3.server.web import mode_views
        now = int(time.time())
        store = lambda call, *args: self.on(missions.Missions, call, *args)  # noqa: E731
        number = store("make_set", {"kind": cm.SPECIAL, "title": "NOW", "starts": now + 100, "ends": now + 200}, "BOSS")
        store("add_mission", number, {"title": "ONE", "stages": [{"song": 1, "pattern": 1}] * 3, "needs": {"score": 1},
                                      "first": [0, 0], "again": [0, 0]}, self.songs, "BOSS")
        store("show", "admin_%d" % number, True, "BOSS")
        there = ["NOW" in [s["title"] for s in mode_views.players_sets(self.site, self.kai, at)["sets"]]
                 for at in (now, now + 100, now + 199, now + 200)]
        self.assertEqual(there, [False, True, True, False])

    def token(self, login_id):
        return self.client.post("/api/v1/session", json={"login_id": login_id, "password": "pass1234"}).json()["token"]


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class MissionsAdminTest(ModesBase):
    """The admin's Missions: every set, a set, a mission."""

    def form(self, path, page=LIST, **data):
        """A form of the admin's missions, its answer not followed."""
        return self.client.post(path, data=dict(data, csrf=self.form_token(self.client, page)), follow_redirects=False)

    def made(self, **data):
        """A set made by its form; its address."""
        r = self.form(LIST + "/new", **dict({"kind": "challenge", "title": "OURS", "words": "", "level": "1", "picture": "1"},
                                            **data))
        self.assertEqual(r.status_code, 303, words(r.text)[-40:] if r.status_code == 200 else r)
        return r.headers["location"].split("?")[0]

    def mission(self, **data):
        """A mission's form as a browser sends it."""
        fields = {"title": "ONE", "first_max": "500", "first_crew": "20", "again_max": "50", "again_crew": "0",
                  "need_score": "1", "least_score": "600000", "least_combo": "100"}
        for n, song in ((1, 5), (2, 6), (3, 7)):
            fields.update({"song_%d" % n: str(song), "pattern_%d" % n: "1"})
        fields.update(data)
        return {name: value for name, value in fields.items() if value is not None}

    def own(self, address):
        """The set at an address, as the service has it."""
        key = address.rsplit("/", 1)[1]
        return next(s for s in self.on(missions.Missions, "sets", self.songs, everything=True) if s["key"] == key)

    def test_the_figures_are_of_the_players_everyone_sees(self):
        # CREWSITE-22: a DJ's clears of one mission count once, a banned one's not.
        def head():
            return words(self.client.get(LIST).text.split('class="headline"', 1)[1].split("</div>\n    </div>", 1)[0])
        for row, count in ((self.kai, 2), (self.mia, 1)):
            for _ in range(count):
                self.clear(row, self.mission_of("warm_up"))
        self.assertEqual(head()[4:8:2], ["2", "2"])
        self.on(accounts.Accounts, "set_disabled", "MIA", True)
        self.assertEqual(head()[4:8:2], ["1", "1"])

    def test_a_set_the_song_list_has_no_charts_for_is_switched_and_says_why(self):
        # CREWSITE-23: from a page still open, the song list gone since.
        token = self.form_token(self.client, LIST)
        self.client.post(LIST, data={"action": "hide", "key": "warm_up", "csrf": token})
        os.remove(os.path.join(self.tmp, catalog.FILE))
        answer = self.client.post(LIST, data={"action": "show", "key": "warm_up", "csrf": token})
        self.assertEqual(answer.status_code, 200)
        self.assertIn("is switched on, but not in the game yet (Songs missing from the song list)", self.toast(answer.text))

    def test_the_list_shows_and_hides_each_set(self):
        # CREWSITE-08
        page = self.client.get(LIST).text
        rows = re.findall(r'<a class="set-name" href="/admin/crews/missions/(\w+)">', page)
        self.assertEqual(rows, ["weekly", "crew"] + [s[0] for s in mission_sets.SETS])
        head = words(page.split("k-screen", 1)[1].split("</div>\n    </div>", 1)[0])
        self.assertEqual(head[0], str(len(rows)))
        page = self.form(LIST, action="hide", key="warm_up").text
        self.assertEqual(self.toast(page), "WARM UP is hidden.")
        self.assertNotIn("warm_up", [s["key"] for s in self.on(missions.Missions, "sets", self.songs)])
        page = self.form(LIST, action="show", key="warm_up").text
        self.assertEqual(self.toast(page), "WARM UP is in the game.")
        self.assertIn("warm_up", [s["key"] for s in self.on(missions.Missions, "sets", self.songs)])
        # No set by that key, and a form of another session: nothing changes.
        self.assertNotIn("is in the game", self.form(LIST, action="show", key="no_such").text)
        before = self.client.get(LIST).text.count("checked")
        r = self.client.post(LIST, data={"action": "hide", "key": "warm_up", "csrf": "another"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.client.get(LIST).text.count("checked"), before)
        # In the change log, in the reader's language.
        self.client.cookies.set("opendmt3_lang", "ko")
        self.assertIn("미션 세트를 숨겼습니다: WARM UP", self.client.get("/admin/log").text)

    def test_a_set_and_its_missions_are_made_changed_and_taken_away(self):
        # CREWSITE-09
        address = self.made(title="  OURS ", words="Two lines\r\nof words", level="3", picture="2")
        page = self.client.get(address + "?done=made&name=OURS").text
        self.assertEqual(self.toast(page), "Made OURS.")
        found = self.own(address)
        self.assertEqual((found["title"], found["words"], found["level"], found["picture"], found["shown"]),
                         ("OURS", "Two lines of words", 3, 2, False))
        # A mission of it.
        r = self.form(address + "/new", **self.mission(need_combo="1", effect_2="blind"))
        self.assertEqual(r.headers["location"], address + "?done=mission&name=ONE")
        self.assertEqual(self.toast(self.client.get(r.headers["location"]).text), "Saved the mission ONE.")
        one = self.own(address)["missions"][0]
        self.assertEqual((one["title"], one["needs"], one["first"], one["again"]),
                         ("ONE", {"score": 600000, "combo": 100}, [500, 20], [50, 0]))
        self.assertEqual([s["song"] for s in one["stages"]], [5, 6, 7])
        self.assertEqual([s["effects"] for s in one["stages"]], [[-1] * 4, [-1, -1, 8, -1], [-1] * 4])
        # Its form has it as it is; saved with another title, it is the same mission.
        path = "%s/%d" % (address, one["id"])
        page = self.client.get(path).text
        self.assertIn('value="ONE"', page)
        self.assertEqual(len(re.findall(r'<option value="\d+" selected', page)), 3)
        self.assertEqual(self.form(path, **self.mission(title="TWO", need_combo="1", effect_2="blind")).status_code, 303)
        self.assertEqual([(m["id"], m["title"]) for m in self.own(address)["missions"]], [(one["id"], "TWO")])
        # Another page of it open since before a change: a mission changed in what it asks is one of another number, the one
        # that is gone is neither changed nor removed, and what was typed goes on to a new one.
        self.assertEqual(self.form(path, **self.mission(title="TWO", need_combo="1", least_combo="90")).status_code, 303)
        now = self.own(address)["missions"][0]["id"]
        r = self.form(path, **self.mission(title="LATE"))
        self.assertEqual((r.status_code, 'value="LATE"' in r.text, 'action="%s/new"' % address in r.text), (200, True, True))
        self.assertIn("changed or removed meanwhile", self.toast(r.text))
        self.assertIn("Nothing was removed", self.toast(self.form(address, action="remove_mission", mission=str(one["id"])).text))
        self.assertEqual([(m["id"], m["title"]) for m in self.own(address)["missions"]], [(now, "TWO")])
        self.assertEqual(self.client.get(path).status_code, 404)
        one = self.own(address)["missions"][0]
        # The set saved, shown, copied.
        page = self.form(address, action="save", title="NEW", words="", level="4", picture="1").text
        self.assertEqual(self.toast(page), "Saved NEW.")
        self.assertEqual(self.toast(self.form(address, action="show").text), "NEW is in the game.")
        self.assertIn(address.rsplit("/", 1)[1], [s["key"] for s in self.on(missions.Missions, "sets", self.songs)])
        copy = self.form(address, action="copy").headers["location"]
        self.assertEqual(self.toast(self.client.get(copy).text), "Copied as a set of your own: NEW.")
        self.assertEqual([m["title"] for m in self.own(copy.split("?")[0])["missions"]], ["TWO"])
        # A mission of another set is not this one's to take away.
        other = self.own(copy.split("?")[0])["missions"][0]["id"]
        self.form(address, action="remove_mission", mission=str(other))
        self.assertEqual(len(self.own(copy.split("?")[0])["missions"]), 1)
        page = self.form(address, action="remove_mission", mission=str(one["id"])).text
        self.assertEqual(self.toast(page), "Removed the mission.")
        self.assertEqual(self.own(address)["missions"], [])
        r = self.form(address, action="remove")
        self.assertEqual(r.headers["location"], LIST + "?done=removed&name=NEW")
        self.assertEqual(self.client.get(address).status_code, 404)

    def test_a_special_sets_days_are_whole_days_of_the_servers_clock(self):
        # CREWSITE-10
        first, last = datetime.date.today(), datetime.date.today() + datetime.timedelta(days=2)
        address = self.made(kind="special", first_day=first.isoformat(), last_day=last.isoformat())
        found = self.own(address)
        self.assertEqual([datetime.datetime.fromtimestamp(found[name]) for name in ("starts", "ends")],
                         [datetime.datetime.combine(first, datetime.time()),
                          datetime.datetime.combine(last + datetime.timedelta(days=1), datetime.time())])
        page = self.client.get(address).text
        self.assertEqual(re.findall(r'name="(?:first|last)_day" value="([^"]+)"', page), [first.isoformat(), last.isoformat()])
        # Crew missions have neither days nor a level nor a picture on their form: saved, they are as they were.
        crew = self.made(kind="crew", level="")
        self.assertEqual(self.toast(self.form(crew, action="save", title="OTHER", words="W").text), "Saved OTHER.")
        self.assertEqual([self.own(crew)[name] for name in ("title", "words", "level", "picture")], ["OTHER", "W", 1, 1])
        # Saved as it is, nothing of it moves.
        self.form(address, action="save", title="OURS", words="", level="1", picture="1", first_day=first.isoformat(),
                  last_day=last.isoformat())
        again = self.own(address)
        self.assertEqual((again["starts"], again["ends"]), (found["starts"], found["ends"]))

    def test_a_refused_set_is_shown_again_with_what_was_typed(self):
        # CREWSITE-11
        for field, wrong in (("title", {"title": ""}), ("title", {"title": "x" * 25}), ("level", {"level": "0"}),
                             ("level", {"level": "many"}), ("words", {"words": "x" * 60}),
                             ("dates", {"kind": "special"}),
                             ("dates", {"kind": "special", "first_day": "2026-12-05", "last_day": "2026-12-01"}),
                             ("dates", {"kind": "special", "first_day": "never", "last_day": "2026-12-01"})):
            typed = dict({"kind": "challenge", "title": "OURS", "words": "KEPT", "level": "1", "picture": "1"}, **wrong)
            r = self.form(LIST + "/new", **typed)
            with self.subTest(wrong=wrong):
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.text.count('class="field-error"'), 1)
                said = re.search(r'class="field-error"[^>]*>([^<]+)<', r.text).group(1)
                self.assertTrue(said)
                # What was typed stays.
                self.assertIn(typed["words"], r.text)
                if field != "dates":
                    part = r.text.split('id="set-%s"' % field, 1)[1][:400]
                    self.assertIn('aria-invalid="true"', part)
        # A file in a field's place is no text of it.
        r = self.client.post(LIST + "/new", data={"kind": "special", "title": "OURS", "level": "1", "last_day": "2026-12-01",
                                                  "csrf": self.form_token(self.client, LIST)},
                             files={"first_day": ("a", b"b")})
        self.assertEqual((r.status_code, r.text.count('class="field-error"')), (200, 1))
        # A kind there is none of, and a form sent too late.
        self.assertEqual(self.form(LIST + "/new", kind="party", title="T", words="", level="1", picture="1").status_code, 200)
        r = self.client.post(LIST + "/new", data={"kind": "challenge", "title": "OURS", "level": "1", "csrf": "another"})
        self.assertIn('value="OURS"', r.text)
        self.assertEqual(self.on(missions.Missions, "own_sets", everything=True), [])

    def test_a_refused_mission_is_shown_again_with_what_was_typed(self):
        # CREWSITE-12
        address = self.made()
        for wrong in ({"title": ""}, {"song_2": ""}, {"song_2": "999"}, {"song_2": None}, {"pattern_1": "4"},
                      {"need_score": None}, {"least_score": ""}, {"least_score": "many"}, {"least_score": "900001"},
                      {"first_max": "2501"}, {"again_crew": "x"}, {"effect_1": "no such"}):
            fields = self.mission(**dict({"title": "KEPT"}, **wrong))
            r = self.form(address + "/new", **fields)
            with self.subTest(wrong=wrong):
                self.assertEqual(r.status_code, 200)
                self.assertRegex(r.text, r'class="(field-error|form-error)"[^>]*role="alert">[^<]+<')
                self.assertIn('value="%s"' % fields["title"], r.text)
                self.assertEqual(self.own(address)["missions"], [])
        # Two effects of one kind on a stage.
        r = self.client.post(address + "/new", data=dict(self.mission(), effect_1=["fade_in", "fade_out"],
                                                         csrf=self.form_token(self.client, LIST)), follow_redirects=False)
        self.assertEqual(r.status_code, 200)
        # A crew mission says how many of a crew clear it, and needs three things at most.
        crew = self.made(kind="crew")
        self.assertIn('name="people"', self.client.get(crew + "/new").text)
        self.assertNotIn('name="people"', self.client.get(address + "/new").text)
        self.assertEqual(self.form(crew + "/new", **self.mission(people="0")).status_code, 200)
        four = {"need_" + name: "1" for name in ("combo", "miss_most", "break_most")}
        values = {"least_miss_most": "5", "least_break_most": "5"}
        self.assertEqual(self.form(crew + "/new", **self.mission(people="2", **four, **values)).status_code, 200)
        self.assertEqual(self.own(crew)["missions"], [])
        self.assertEqual(self.form(crew + "/new", **self.mission(people="2")).status_code, 303)
        self.assertEqual(self.own(crew)["missions"][0]["people"], 2)
        # At most none of a judgement is a thing the game cannot ask for.
        r = self.form(address + "/new", **self.mission(need_miss_most="1", least_miss_most="0"))
        self.assertIn("each from 1", html.unescape(r.text))
        self.assertEqual(self.own(address)["missions"], [])

    def test_the_servers_own_sets_are_looked_at_and_copied_alone(self):
        # CREWSITE-13
        for key in ("warm_up", "weekly", "crew"):
            page = self.client.get("%s/%s" % (LIST, key))
            self.assertEqual(page.status_code, 200, key)
            for part in ('id="about"', 'id="remove-set"', "remove_mission", "/new\""):
                self.assertNotIn(part, page.text.split("<main", 1)[1], key)
        for action in ("save", "remove", "remove_mission"):
            self.form(LIST + "/warm_up", action=action, title="OURS", mission="1")
        self.assertEqual(self.own(LIST + "/warm_up")["title"], "WARM UP")
        for path in ("/warm_up/new", "/warm_up/101", "/no_such", "/admin_999", "/admin_x", "/no_such/new"):
            self.assertEqual(self.client.get(LIST + path).status_code, 404, path)
        copy = self.form(LIST + "/warm_up", action="copy").headers["location"].split("?")[0]
        self.assertEqual(len(self.own(copy)["missions"]), 5)

    def test_a_set_the_game_does_not_have_says_why(self):
        # CREWSITE-14
        today = datetime.date.today()
        day = datetime.timedelta(days=1)

        def tag(address):
            row = self.client.get(LIST).text.split('href="%s"' % address, 1)[1].split("</tr>", 1)[0]
            found = re.search(r'class="tag[^"]*">([^<]+)<', row)
            return found and found.group(1)
        empty = self.made()
        self.assertEqual(tag(empty), "No mission yet")
        coming = self.made(kind="special", first_day=(today + 2 * day).isoformat(), last_day=(today + 3 * day).isoformat())
        over = self.made(kind="special", first_day=(today - 3 * day).isoformat(), last_day=(today - 2 * day).isoformat())
        # Switched on before it can be in the game, it says why it is not.
        self.assertEqual(self.toast(self.form(empty, action="show").text),
                         "OURS is switched on, but not in the game yet (No mission yet).")
        for address in (empty, coming, over):
            self.form(address + "/new", **self.mission())
            said = self.toast(self.form(address, action="show").text)
            self.assertEqual(said == "OURS is in the game.", address == empty, said)
        said = [tag(address) for address in (empty, coming, over)]
        self.assertIsNone(said[0])
        self.assertTrue(said[1] and said[2] and said[1] != said[2], said)
        # A song it needs is gone from the song list.
        write_songs(self.tmp, count=6)
        self.assertTrue(tag(empty))
        # Five crew missions in the game and the list full: the last of them waits.
        write_songs(self.tmp)
        crew = self.made(kind="crew")
        for _ in range(5):
            self.form(crew + "/new", **self.mission(people="2"))
        self.form(crew, action="show")
        self.assertIsNone(tag(crew))
        self.assertTrue(tag(LIST + "/crew"))
        # Its set is full: no more is offered, and one sent all the same is refused.
        self.assertNotIn(crew + "/new", self.client.get(crew).text)
        self.assertEqual(self.form(crew + "/new", **self.mission(people="2")).status_code, 200)

    def test_before_a_song_list_the_pages_say_where_to_get_one(self):
        # CREWSITE-15
        os.remove(os.path.join(self.tmp, catalog.FILE))
        page = self.client.get(LIST).text
        self.assertIn('<a href="/admin/server#song-list">', page)
        self.assertNotIn('class="set-name"', page)
        self.assertNotIn(LIST + "/new", page)
        # A set made anyway (its address typed) is there, its missions' form sends on to the song list.
        address = self.made()
        self.assertEqual(self.client.get(address).status_code, 200)
        page = self.client.get(address + "/new").text
        self.assertIn('<a href="/admin/server#song-list">', page)
        self.assertNotIn("data-mission", page)
        self.assertEqual(self.form(address + "/new", **self.mission()).status_code, 200)

    def test_a_player_has_none_of_it(self):
        # CREWSITE-16
        address = self.made()
        self.as_player("KAI")
        for path in (LIST, LIST + "/new", address, address + "/new", LIST + "/warm_up"):
            self.assertEqual(self.client.get(path).status_code, 404, path)
            self.assertEqual(self.client.post(path, data={"action": "remove"}).status_code, 404, path)
        self.assertEqual(self.own(address)["title"], "OURS")


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class MissionsApiTest(ModesBase):
    """The calls of the same (test_api.py makes each once)."""

    def call(self, method, path, login="BOSS", **kwargs):
        if login not in self.tokens:
            self.tokens[login] = self.client.post("/api/v1/session",
                                                  json={"login_id": login, "password": "pass1234"}).json()["token"]
        return self.client.request(method, "/api/v1" + path, headers={"Authorization": "Bearer " + self.tokens[login]}, **kwargs)

    def setUp(self):
        super().setUp()
        self.tokens = {}

    BODY = {"title": "ONE", "stages": [{"song": n, "pattern": 1} for n in (5, 6, 7)], "needs": {"score": 600000},
            "first": {"max_points": 500, "crew_points": 20}, "again": {"max_points": 50, "crew_points": 0}}

    def test_a_player_reads_what_their_page_shows(self):
        # CREWSITE-17
        self.clear(self.kai, self.mission_of("warm_up"))
        r = self.call("GET", "/missions", "KAI").json()
        warm = next(s for s in r["sets"] if s["key"] == "warm_up")
        self.assertEqual((warm["done"], warm["open"], warm["missions"][0]["mine"]["score"]), (1, True, 800000))
        self.assertEqual((r["crew"]["name"], r["crew"]["bonus"]), ("MADE UP", 0))
        self.assertIsNone(self.call("GET", "/missions", "MIA").json()["crew"])
        for method, path in (("GET", "/mission_sets"), ("GET", "/mission_sets/warm_up"), ("POST", "/mission_sets"),
                             ("GET", "/mission_songs"), ("DELETE", "/mission_sets/warm_up")):
            self.assertEqual(self.call(method, path, "KAI", **({"json": {}} if method == "POST" else {})).status_code, 403, path)

    def test_a_mission_read_is_the_body_that_changes_it(self):
        # CREWSITE-18
        made = self.call("POST", "/mission_sets", json={"kind": "challenge", "title": "OURS", "words": "A B"})
        self.assertEqual((made.status_code, made.json()["shown"]), (201, False))
        path = "/mission_sets/" + made.json()["key"]
        one = self.call("POST", path + "/missions", json=self.BODY)
        self.assertEqual(one.status_code, 201)
        read = one.json()["missions"][0]
        again = self.call("POST", "%s/missions/%d" % (path, read["id"]), json=dict(read, title="TWO"))
        self.assertEqual(again.status_code, 200, again.text)
        self.assertEqual(again.json()["missions"], [dict(read, title="TWO")])
        # A change of one field of the set leaves the others.
        changed = self.call("POST", path, json={"level": 7}).json()
        self.assertEqual((changed["level"], changed["title"], changed["words"]), (7, "OURS", "A B"))

    def test_what_is_refused_and_what_is_not_there(self):
        # CREWSITE-19
        path = "/mission_sets/" + self.call("POST", "/mission_sets", json={"kind": "challenge", "title": "OURS"}).json()["key"]

        def code(*args, **kwargs):
            r = self.call(*args, **kwargs)
            return r.status_code, r.json()["error"]["code"]
        for body in ({"kind": "party", "title": "T"}, {"kind": [], "title": "T"}, {"kind": {}, "title": "T"}, {"kind": "challenge"}, {"kind": "challenge", "title": 5},
                     {"kind": "special", "title": "T"}, {"kind": "challenge", "title": "T", "picture": 99}):
            self.assertEqual(code("POST", "/mission_sets", json=body), (400, "refused"), body)
        for change in ({"stages": []}, {"stages": "x"}, {"stages": [1, 2, 3]}, {"needs": {}}, {"needs": [1]},
                       {"needs": {"miss_most": 0}}, {"needs": {"score": 1.0}},
                       # A fraction is no effect's number, though 1.0 equals 1: the game's message takes whole ones.
                       {"stages": [{"song": 5, "pattern": 1, "effects": [1.0]}] * 3},
                       {"first": 5}, {"first": {"max_points": -1}}, {"title": None}):
            self.assertEqual(code("POST", path + "/missions", json=dict(self.BODY, **change)), (400, "refused"), change)
        for method, at, kwargs in (("GET", "/mission_sets/no_such", {}), ("DELETE", "/mission_sets/admin_999", {}),
                                   ("DELETE", path + "/missions/999", {}), ("POST", path + "/missions/999", {"json": self.BODY}),
                                   ("POST", "/mission_sets/no_such/copy", {}),
                                   ("POST", "/mission_sets/no_such/shown", {"json": {"shown": True}})):
            self.assertEqual(code(method, at, **kwargs), (404, "unknown_mission"), at)
        # The server's own are not changed.
        self.assertEqual(code("POST", "/mission_sets/warm_up", json={"level": 2})[0], 400)
        self.assertEqual(code("DELETE", "/mission_sets/warm_up")[0], 400)
        self.assertEqual(code("POST", path + "/shown", json={"shown": "yes"}), (400, "bad_request"))


if __name__ == "__main__":
    unittest.main()
