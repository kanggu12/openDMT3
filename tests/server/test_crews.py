"""Tests for crews (services/crews.py): making, naming, inviting, joining, leaving, the leader's rights and an admin's,
the crew points the plays earn (the game's count, 0x7B, or the server's own by the game's table at the session's
results, 0x6E) and what becomes of a crew when its players are banned, deleted or reset. Every player, crew and number
here is made up."""

import asyncio
import json
import os
import random
import shutil
import struct
import tempfile
import threading
import time
import unittest

from opendmt3.core import errors
from opendmt3.server import db
from opendmt3.server.server import GameServer
from opendmt3.server.services import accounts, activity, cards, crews, records
# The game server's tests, by their module: a class named here would be found and run again in this file.
from tests.server import test_server as game

# A made-up crew point table (the game's has the same shape: win, loss and challenge bonuses for its first five modes).
CREW_POINTS = [[7, 2, 1], [9, 3, 1], [5, 1, 0], [11, 6, 2], [8, 0, 0]]
# A moment of a made-up week, and the crews' made-up emblem tables.
NOW = 1762560000


class CrewBase(unittest.TestCase):
    """A database of its own with five players: NOVA, RIO, KAI, MIA and ZED."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.path = os.path.join(self.tmp, "server.sqlite")
        self.db = db.connect(self.path)
        self.addCleanup(self.db.close)
        self.accounts = accounts.Accounts(self.db)
        self.crews = crews.Crews(self.db)
        self.ids = {}
        for login in ("NOVA", "RIO", "KAI", "MIA", "ZED"):
            self.ids[login] = self.accounts.create(login, "pass1234", "DJ " + login)["id"]

    def made(self, leader="NOVA", name="MADE UP", members=()):
        """A crew led by `leader` with `members` joined on their invites; returns its number."""
        crew = self.crews.make(self.ids[leader], name, leader)
        for login in members:
            self.crews.invite(crew, self.ids[login], self.ids[leader], leader)
            self.crews.join(crew, self.ids[login], login)
        return crew

    def refused(self, key, call, *args, **kwargs):
        """`call` refused with the words of `key`; returns the error."""
        with self.assertRaises(crews.CrewError) as caught:
            call(*args, **kwargs)
        self.assertEqual(caught.exception.key, key)
        return caught.exception

    def lines(self, crew):
        """The change log's lines made to a crew, oldest first."""
        return [r["what"] for r in reversed(self.crews.history(crew))]


class NamesTest(CrewBase):

    def test_a_name_is_what_the_game_shows_in_ten_places_and_one_crew_has_it_in_any_case(self):
        # Ten Hangul syllables fit; eleven letters, an emoji past the tenth place (it takes two) and a line break do
        # not; nothing but spaces is no name.
        self.assertTrue(self.crews.make(self.ids["NOVA"], "가나다라마바사아자차", "NOVA"))
        for name in ("ABCDEFGHIJK", "ABCDEFGHI\U0001F600", "MADE\nUP", "   "):
            with self.subTest(name=name):
                error = self.refused("error.crew.name", self.crews.make, self.ids["RIO"], name, "RIO")
                self.assertEqual(str(error), "a crew's name is 1 to 10 characters")
        # The name is trimmed and taken in any letter case.
        crew = self.crews.make(self.ids["RIO"], "  Made Up ", "RIO")
        self.assertEqual(self.crews.by_id(crew)["name"], "Made Up")
        self.refused("error.crew.taken", self.crews.make, self.ids["KAI"], "MADE UP", "KAI")
        # Two spellings of one letter (a syllable, and its letters to be joined) are one name.
        self.crews.make(self.ids["KAI"], "가나", "KAI")
        self.refused("error.crew.taken", self.crews.make, self.ids["MIA"], "가나", "MIA")

    def test_a_names_key_lowers_its_ascii_letters_alone_as_sqlites_nocase(self):
        # The name's key (crews.name_key, unique), written beside every name: its ASCII letters lowered and nothing
        # else, as SQLite's NOCASE compared names (a database without NOCASE compares and orders the keys the same).
        self.assertEqual(crews.name_key("Made Up 7"), "made up 7")
        # Hangul has no case: a Korean name is its own key; a letter beyond ASCII keeps its case (É is not é).
        self.assertEqual(crews.name_key("새벽비트"), "새벽비트")
        self.assertEqual(crews.name_key("ÉCLAT"), "Éclat")
        crew = self.crews.make(self.ids["NOVA"], "ÉCLAT", "NOVA")
        self.assertEqual(tuple(self.db.execute("SELECT name, name_key FROM crews WHERE id = ?", (crew,)).fetchone()),
                         ("ÉCLAT", "Éclat"))
        # A name that differs only in the case of its ASCII letters is taken; with é in place of É it is another.
        self.refused("error.crew.taken", self.crews.make, self.ids["RIO"], "Éclat", "RIO")
        self.crews.make(self.ids["RIO"], "éclat", "RIO")
        # Korean names: the same one taken, another one free.
        self.crews.make(self.ids["KAI"], "새벽비트", "KAI")
        self.refused("error.crew.taken", self.crews.make, self.ids["MIA"], "새벽비트", "MIA")
        self.crews.make(self.ids["MIA"], "새벽", "MIA")
        # A rename writes the key beside the new name; another crew's name is taken, the crew's own in another case
        # is its own.
        self.crews.rename(crew, "aurora", "BOSS")
        self.assertEqual(tuple(self.db.execute("SELECT name, name_key FROM crews WHERE id = ?", (crew,)).fetchone()),
                         ("aurora", "aurora"))
        self.refused("error.crew.taken", self.crews.rename, crew, "새벽", "BOSS")
        self.crews.rename(crew, "AURORA", "BOSS")
        # The admin's list by the keys: one order whatever the case.
        self.assertEqual([r["name"] for r in self.crews.every(0, 1)], ["AURORA", "éclat", "새벽", "새벽비트"])

    def test_one_crew_a_player_and_a_banned_player_makes_none(self):
        self.made()
        self.refused("error.crew.you_in_crew", self.crews.make, self.ids["NOVA"], "SECOND", "NOVA")
        self.accounts.set_disabled("RIO", True)
        self.refused("error.crew.no_player", self.crews.make, self.ids["RIO"], "BANNED", "RIO")

    def test_the_leader_or_an_admin_renames_and_the_crews_history_says_so(self):
        crew = self.made(members=("RIO",))
        self.crews.rename(crew, "NEW NAME", "NOVA", leader=self.ids["NOVA"])
        # A member is no leader; an admin needs no role.
        self.refused("error.crew.not_leader", self.crews.rename, crew, "MINE", "RIO", leader=self.ids["RIO"])
        self.crews.rename(crew, "BY ADMIN", "BOSS")
        # Its own name in another case is its own; the same name again changes nothing.
        self.crews.rename(crew, "by admin", "BOSS")
        self.crews.rename(crew, "by admin", "BOSS")
        self.assertEqual(self.lines(crew)[-3:], ["renamed the crew MADE UP to NEW NAME",
                                                 "renamed the crew NEW NAME to BY ADMIN",
                                                 "renamed the crew BY ADMIN to by admin"])
        # Who did each, as the log keeps it.
        self.assertEqual([r["who"] for r in self.crews.history(crew)][:3], ["BOSS", "BOSS", "NOVA"])


class InvitesTest(CrewBase):

    def test_an_invite_brings_the_player_in_and_their_other_invites_go(self):
        crew = self.made()
        other = self.made("KAI", "OTHER")
        self.crews.invite(crew, self.ids["RIO"], self.ids["NOVA"], "NOVA", now=NOW)
        self.crews.invite(other, self.ids["RIO"], self.ids["KAI"], "KAI", now=NOW + 1)
        # The player sees both, newest first, with who asked and the crew's members.
        mine = self.crews.invites_of(self.ids["RIO"], now=NOW + 2)
        self.assertEqual([(i["name"], i["by_name"], i["members"]) for i in mine],
                         [("OTHER", "DJ KAI", 1), ("MADE UP", "DJ NOVA", 1)])
        self.crews.join(crew, self.ids["RIO"], "RIO", now=NOW + 3)
        self.assertEqual((self.crews.of(self.ids["RIO"])["id"], self.crews.of(self.ids["RIO"])["role"]),
                         (crew, crews.MEMBER))
        self.assertEqual(self.crews.invites_of(self.ids["RIO"], now=NOW + 4), [])
        self.refused("error.crew.no_invite", self.crews.join, other, self.ids["RIO"], "RIO", now=NOW + 4)
        # A member is no leader: only the leader invites.
        self.refused("error.crew.not_leader", self.crews.invite, crew, self.ids["MIA"], self.ids["RIO"], "RIO")

    def test_who_cannot_be_invited(self):
        crew = self.made(members=("RIO",))
        self.made("KAI", "OTHER")
        self.refused("error.crew.self", self.crews.invite, crew, self.ids["NOVA"], self.ids["NOVA"], "NOVA")
        # A member of this crew or another is in a crew already, worded with their DJ name.
        error = self.refused("error.crew.in_crew", self.crews.invite, crew, self.ids["KAI"], self.ids["NOVA"], "NOVA")
        self.assertEqual(str(error), "DJ KAI is in a crew already")
        self.refused("error.crew.in_crew", self.crews.invite, crew, self.ids["RIO"], self.ids["NOVA"], "NOVA")
        self.accounts.set_disabled("ZED", True)
        self.refused("error.crew.no_player", self.crews.invite, crew, self.ids["ZED"], self.ids["NOVA"], "NOVA")
        self.crews.invite(crew, self.ids["MIA"], self.ids["NOVA"], "NOVA", now=NOW)
        self.refused("error.crew.invited", self.crews.invite, crew, self.ids["MIA"], self.ids["NOVA"], "NOVA",
                     now=NOW + 60)
        # Past its days the invite is gone: it cannot be taken, and a new one may be sent.
        later = NOW + crews.INVITE_SECONDS
        self.assertIsNone(self.crews.invite_of(crew, self.ids["MIA"], now=later))
        self.refused("error.crew.no_invite", self.crews.join, crew, self.ids["MIA"], "MIA", now=later)
        self.crews.invite(crew, self.ids["MIA"], self.ids["NOVA"], "NOVA", now=later)
        self.assertIsNotNone(self.crews.invite_of(crew, self.ids["MIA"], now=later + 1))

    def test_a_declined_invite_keeps_the_crew_from_asking_again_for_a_week(self):
        crew = self.made()
        self.crews.invite(crew, self.ids["RIO"], self.ids["NOVA"], "NOVA", now=NOW)
        self.crews.decline(crew, self.ids["RIO"], "RIO", now=NOW + 10)
        self.assertTrue(self.crews.declined_lately(crew, self.ids["RIO"], now=NOW + 20))
        self.assertEqual(self.crews.invites_of(self.ids["RIO"], now=NOW + 20), [])
        self.refused("error.crew.no_invite", self.crews.join, crew, self.ids["RIO"], "RIO", now=NOW + 20)
        error = self.refused("error.crew.declined", self.crews.invite, crew, self.ids["RIO"], self.ids["NOVA"],
                             "NOVA", now=NOW + 30)
        self.assertEqual(str(error), "DJ RIO declined this crew's invite less than 7 days ago")
        # A week later the crew may ask again.
        self.crews.invite(crew, self.ids["RIO"], self.ids["NOVA"], "NOVA", now=NOW + 10 + crews.DECLINED_SECONDS)
        self.assertFalse(self.crews.declined_lately(crew, self.ids["RIO"], now=NOW + 10 + crews.DECLINED_SECONDS))

    def test_the_leader_or_an_admin_takes_an_invite_back(self):
        crew = self.made(members=("RIO",))
        self.crews.invite(crew, self.ids["MIA"], self.ids["NOVA"], "NOVA")
        self.refused("error.crew.not_leader", self.crews.cancel, crew, self.ids["MIA"], "RIO", leader=self.ids["RIO"])
        self.crews.cancel(crew, self.ids["MIA"], "NOVA", leader=self.ids["NOVA"])
        self.refused("error.crew.no_invite", self.crews.cancel, crew, self.ids["MIA"], "BOSS")
        self.assertEqual(self.lines(crew)[-2:], ["invited MIA to the crew MADE UP",
                                                 "took back the invite of MIA to the crew MADE UP"])

    def test_a_crew_asks_twenty_players_at_most_at_once(self):
        crew = self.made()
        for n in range(crews.PENDING_MOST):
            account = self.accounts.create("P%d" % n, "pass1234", "P%d" % n)["id"]
            self.crews.invite(crew, account, self.ids["NOVA"], "NOVA", now=NOW)
        error = self.refused("error.crew.pending", self.crews.invite, crew, self.ids["RIO"], self.ids["NOVA"], "NOVA",
                             now=NOW + 1)
        self.assertEqual(str(error), "the crew has 20 invites waiting already")

    def test_a_full_crew_neither_asks_nor_takes_in(self):
        crew = self.made(members=("RIO",))
        self.crews.invite(crew, self.ids["KAI"], self.ids["NOVA"], "NOVA")
        self.crews.set_most(crew, 2, "BOSS")
        error = self.refused("error.crew.full", self.crews.join, crew, self.ids["KAI"], "KAI")
        self.assertEqual(str(error), "the crew is full (2 members)")
        self.refused("error.crew.full", self.crews.invite, crew, self.ids["MIA"], self.ids["NOVA"], "NOVA")
        # The members' most: 1 to 100, never below the members it has.
        for most in (1, 0, 101, "x", True, "2.0"):
            with self.subTest(most=most):
                self.refused("error.crew.most", self.crews.set_most, crew, most, "BOSS")
        self.assertEqual(self.crews.set_most(crew, "3", "BOSS"), 3)
        self.crews.join(crew, self.ids["KAI"], "KAI")

    def test_two_players_taking_the_last_place_at_once_one_gets_it(self):
        crew = self.made()
        for login in ("RIO", "KAI"):
            self.crews.invite(crew, self.ids[login], self.ids["NOVA"], "NOVA")
        self.crews.set_most(crew, 2, "BOSS")
        # Two connections of their own (as two requests on two threads), both asking at the same moment.
        start, outcome = threading.Barrier(2), {}

        def take(login):
            connection = db.connect(self.path)
            try:
                start.wait()
                crews.Crews(connection).join(crew, self.ids[login], login)
                outcome[login] = "joined"
            except crews.CrewError as e:
                outcome[login] = e.key
            finally:
                connection.close()
        threads = [threading.Thread(target=take, args=(login,)) for login in ("RIO", "KAI")]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(outcome.values()), ["error.crew.full", "joined"])
        self.assertEqual(len(self.crews.members(crew)), 2)


class MembersTest(CrewBase):

    def test_a_member_leaves_and_the_leader_hands_over_first(self):
        crew = self.made(members=("RIO", "KAI"))
        self.refused("error.crew.leader_leaves", self.crews.leave, self.ids["NOVA"], "NOVA")
        self.assertEqual(self.crews.leave(self.ids["KAI"], "KAI"), crew)
        self.refused("error.crew.no_crew", self.crews.leave, self.ids["KAI"], "KAI")
        self.crews.hand_over(crew, self.ids["RIO"], "NOVA", leader=self.ids["NOVA"])
        # One leader: the one before is a member now, and has no leader's right left.
        self.assertEqual([(m["login_id"], m["role"]) for m in self.crews.members(crew)],
                         [("RIO", crews.LEADER), ("NOVA", crews.MEMBER)])
        self.refused("error.crew.not_leader", self.crews.hand_over, crew, self.ids["NOVA"], "NOVA",
                     leader=self.ids["NOVA"])
        self.crews.leave(self.ids["NOVA"], "NOVA")
        self.assertEqual(self.lines(crew)[-3:], ["KAI left the crew MADE UP", "made RIO the leader of the crew MADE UP",
                                                 "NOVA left the crew MADE UP"])

    def test_leaving_a_crew_a_page_names_never_takes_the_player_out_of_another(self):
        first = self.made(members=("KAI",))
        second = self.made("RIO", "OTHER")
        # KAI left the first and joined the second since a page of the first was made: that page's Leave is refused.
        self.crews.leave(self.ids["KAI"], "KAI", crew_id=first)
        self.crews.invite(second, self.ids["KAI"], self.ids["RIO"], "RIO")
        self.crews.join(second, self.ids["KAI"], "KAI")
        self.refused("error.crew.not_in", self.crews.leave, self.ids["KAI"], "KAI", crew_id=first)
        self.assertEqual(self.crews.of(self.ids["KAI"])["id"], second)
        # The crew they are in is left; without a crew named (the API's call), whichever it is.
        self.assertEqual(self.crews.leave(self.ids["KAI"], "KAI", crew_id=second), second)
        self.refused("error.crew.no_crew", self.crews.leave, self.ids["KAI"], "KAI", crew_id=second)

    def test_the_leader_or_an_admin_removes_a_member_but_never_the_leader(self):
        crew = self.made(members=("RIO", "KAI"))
        self.refused("error.crew.not_leader", self.crews.remove, crew, self.ids["KAI"], "RIO", leader=self.ids["RIO"])
        self.refused("error.crew.leader_removed", self.crews.remove, crew, self.ids["NOVA"], "BOSS")
        self.refused("error.crew.not_member", self.crews.remove, crew, self.ids["MIA"], "BOSS")
        self.crews.remove(crew, self.ids["KAI"], "NOVA", leader=self.ids["NOVA"])
        self.crews.remove(crew, self.ids["RIO"], "BOSS")
        self.assertEqual([m["login_id"] for m in self.crews.members(crew)], ["NOVA"])
        # The player's own page of the admin's lists the lines about them too.
        about = self.db.execute("SELECT what FROM changes WHERE account_id = ? ORDER BY id", (self.ids["KAI"],))
        self.assertEqual([r[0] for r in about][-3:], ["invited KAI to the crew MADE UP", "KAI joined the crew MADE UP",
                                                      "took KAI out of the crew MADE UP"])

    def test_disbanding_takes_the_members_invites_and_points_and_the_history_stays(self):
        crew = self.made(members=("RIO",))
        self.crews.invite(crew, self.ids["KAI"], self.ids["NOVA"], "NOVA")
        self.crews.add_points(crew, 50, "a made-up race", "BOSS")
        self.refused("error.crew.not_leader", self.crews.disband, crew, "RIO", leader=self.ids["RIO"])
        self.assertEqual(self.crews.disband(crew, "NOVA", leader=self.ids["NOVA"]), "MADE UP")
        self.assertIsNone(self.crews.by_id(crew))
        for table in ("crew_members", "crew_invites", "crew_points"):
            self.assertEqual(self.db.execute("SELECT COUNT(*) FROM %s" % table).fetchone()[0], 0, table)
        self.assertEqual(self.lines(crew)[-1], "disbanded the crew MADE UP")
        # Its members are free to make or join another, which has none of its lines or its races: a number of its own.
        again = self.made("RIO", "AGAIN")
        self.assertGreater(again, crew)
        self.assertEqual(self.lines(again)[0], "made the crew AGAIN")

    def test_a_banned_member_keeps_their_place_out_of_sight(self):
        crew = self.made(members=("RIO",))
        self.accounts.set_disabled("RIO", True)
        self.assertEqual([m["login_id"] for m in self.crews.members(crew)], ["NOVA"])
        self.assertEqual([m["login_id"] for m in self.crews.members(crew, everyone=True)], ["NOVA", "RIO"])
        self.assertEqual(self.crews.ranking()[0]["members"], 1)
        # Their place is still taken.
        self.crews.invite(crew, self.ids["KAI"], self.ids["NOVA"], "NOVA")
        self.crews.set_most(crew, 2, "BOSS")
        self.refused("error.crew.full", self.crews.join, crew, self.ids["KAI"], "KAI")

    def test_a_deleted_leaders_crew_passes_to_its_longest_member_and_the_last_ones_goes(self):
        crew = self.made(members=("RIO", "KAI"))
        self.accounts.set_disabled("RIO", True)
        self.accounts.delete("NOVA", who="BOSS")
        # RIO joined first but is banned: the longest enabled member leads.
        self.assertEqual(self.crews.of(self.ids["KAI"])["role"], crews.LEADER)
        self.assertEqual(self.lines(crew)[-1], "made KAI the leader of the crew MADE UP")
        self.accounts.delete("RIO", who="BOSS")
        self.assertEqual(self.crews.of(self.ids["KAI"])["role"], crews.LEADER)
        self.accounts.delete("KAI", who="BOSS")
        self.assertIsNone(self.crews.by_id(crew))
        self.assertEqual(self.lines(crew)[-1], "disbanded the crew MADE UP")


class PointsTest(CrewBase):

    def test_an_admins_change_has_a_reason_and_never_takes_a_crew_below_zero(self):
        crew = self.made()
        self.assertEqual(self.crews.add_points(crew, 50, "a made-up race", "BOSS"), 50)
        self.assertEqual(self.crews.add_points(crew, "-20", " a mistake ", "BOSS"), 30)
        for amount in (0, -31, crews.ADJUST_MOST + 1, 1.5, "1e3", True):
            with self.subTest(amount=amount):
                self.refused("error.crew.points", self.crews.add_points, crew, amount, "why", "BOSS")
        for reason in ("", "   ", "two\nlines", "x" * (crews.REASON_MAX + 1)):
            with self.subTest(reason=reason):
                self.refused("error.crew.reason", self.crews.add_points, crew, 5, reason, "BOSS")
        ledger = self.crews.ledger(crew)
        self.assertEqual([(r["points"], r["source"], r["note"], r["account_id"]) for r in ledger],
                         [(-20, "admin", "a mistake", None), (50, "admin", "a made-up race", None)])
        self.assertEqual(self.lines(crew)[-2:], ["gave 50 crew points to the crew MADE UP: a made-up race",
                                                 "took 20 crew points from the crew MADE UP: a mistake"])

    def test_the_rankings_by_points_in_all_and_this_week(self):
        first = self.made("NOVA", "FIRST", members=("RIO",))
        second = self.made("KAI", "SECOND")
        third = self.made("MIA", "THIRD")
        self.crews.credit(self.ids["NOVA"], 7, "server", now=NOW - 86400 * 10)
        self.crews.credit(self.ids["RIO"], 9, "server", now=NOW + 60)
        self.crews.credit(self.ids["KAI"], 16, "game", max_points=30, now=NOW - 86400 * 10)
        # In all: equal points share the place, the older crew first; a crew without points is there at 0.
        ranking = self.crews.ranking()
        self.assertEqual([(r["name"], r["points"], r["place"], r["members"]) for r in ranking],
                         [("FIRST", 16, 1, 2), ("SECOND", 16, 1, 1), ("THIRD", 0, 3, 1)])
        # This week: only what was earned since its first moment, crews without any left out.
        week = self.crews.ranking(NOW, NOW + 7 * 86400)
        self.assertEqual([(r["crew"], r["points"], r["place"]) for r in week], [(first, 9, 1)])
        self.assertEqual((self.crews.points(second), self.crews.points(first, NOW, NOW + 7 * 86400)), (16, 9))
        # Each member's share of their crew's points.
        self.assertEqual([(m["login_id"], m["crew_points"]) for m in self.crews.members(first)],
                         [("RIO", 9), ("NOVA", 7)])
        self.assertEqual([(c["name"], c["points"], c["week"], c["leader_login"]) for c in
                          self.crews.every(NOW, NOW + 7 * 86400)],
                         [("FIRST", 16, 9, "NOVA"), ("SECOND", 16, 0, "KAI"), ("THIRD", 0, 0, "MIA")])
        self.assertIsNone(self.crews.credit(self.ids["ZED"], 5, "server"))
        self.assertEqual(third, self.crews.of(self.ids["MIA"])["id"])

    def test_a_members_points_stay_with_the_crew_and_a_reset_takes_what_the_plays_earned(self):
        crew = self.made(members=("RIO",))
        self.crews.credit(self.ids["RIO"], 9, "server")
        self.crews.credit(self.ids["NOVA"], 7, "game")
        self.crews.add_points(crew, 5, "a made-up race", "BOSS")
        self.crews.leave(self.ids["RIO"], "RIO")
        self.assertEqual(self.crews.points(crew), 21)
        # One player's reset takes their earned points, wherever they are now; an admin's change stays.
        rec = records.Records(self.db)
        rec.reset(self.ids["RIO"])
        self.assertEqual(self.crews.points(crew), 12)
        rec.reset()
        self.assertEqual(self.crews.points(crew), 5)
        # An admin's taking stays in the ledger too: the crew's points are never shown below 0.
        self.crews.credit(self.ids["NOVA"], 7, "game")
        self.crews.add_points(crew, -12, "a mistake", "BOSS")
        rec.reset()
        self.assertEqual(self.crews.points(crew), 0)
        self.assertEqual(self.crews.ranking()[0]["points"], 0)
        self.assertEqual(self.crews.every(NOW, NOW + 1)[0]["points"], 0)
        # A deleted member's points stay with the crew, no longer naming them.
        self.made("KAI", "OTHER", members=("MIA",))
        self.crews.credit(self.ids["MIA"], 4, "server")
        self.accounts.delete("MIA", who="BOSS")
        other = self.crews.of(self.ids["KAI"])["id"]
        self.assertEqual(self.crews.points(other), 4)
        self.assertEqual([(r["account_id"], r["source"]) for r in self.crews.ledger(other)], [(None, "server")])
        with self.assertRaises(ValueError):
            self.crews.credit(self.ids["NOVA"], 5, "admin")


class WordsTest(unittest.TestCase):

    def test_every_refusal_reads_in_korean_with_its_values(self):
        error = crews.CrewError("the crew is full (30 members)", "error.crew.full", most=30)
        english, korean = errors.TEXT[error.key]
        self.assertEqual(english.format(**error.params), str(error))
        self.assertEqual(korean.format(**error.params), "크루가 꽉 찼습니다(정원 30명).")


def crew_points(user, points, max_points):
    """A 0x7B like the game's: the player, the session's crew points and crew MAX points."""
    msg = bytearray(20)
    msg[0] = 0x7B
    struct.pack_into("<III", msg, 8, user, points, max_points)
    return bytes(msg)


class CrewPointsGameTest(game.LoopTest):
    """A player's crew at the game server: the login names it, and the crew points a session earns: the game's own count
    (0x7B) for a player it named a crew, else the server's by the game's table with the session's results (0x6E), once a
    login, for a player who joined one since."""

    # The card login's own steps (test_server.py), without its tests.
    card = game.CardLoginTest.card
    login_answer = game.CardLoginTest.login_answer
    asyncTearDown = game.CardLoginTest.asyncTearDown

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.tmp = tempfile.mkdtemp()
        self.db = db.connect(os.path.join(self.tmp, "server.sqlite"))
        self.accounts = accounts.Accounts(self.db)
        self.records = records.Records(self.db)
        self.crews = crews.Crews(self.db)
        self.row = self.accounts.create("NOVA", "pass1234", "DJ NOVA")
        self.crew = self.crews.make(self.row["id"], "MADE UP", "NOVA")
        # The game's crew point table, as reading the client data saves it.
        with open(os.path.join(self.tmp, cards.FILE), "w") as f:
            json.dump({"crew_points": CREW_POINTS}, f)
        self.server = await GameServer("127.0.0.1", 0, rng=random.Random(5), accounts=self.accounts,
                                       records=self.records, data=self.tmp).start()
        reader, writer = await asyncio.open_connection("127.0.0.1", self.server.port)
        self.client = game.StandInClient(reader, writer)
        await self.client.handshake()

    def results(self, mode=0, user=None, songs=((56, 1, 4530),)):
        """A 0x6E like the game's: the player, the mode, cleared, then a record per cleared stage."""
        msg = bytearray(155)
        msg[0] = 0x6E
        struct.pack_into("<IBB", msg, 8, self.row["id"] if user is None else user, mode, 1)
        for i, (song, pattern, score) in enumerate(songs):
            at = 14 + 47 * i
            struct.pack_into("<IB", msg, at, song, pattern)
            struct.pack_into("<I", msg, at + 7, score)
        return bytes(msg)

    async def logged_in(self):
        await self.card(self.row["card"])
        await self.login_answer()

    async def send(self, *msgs, plays):
        """Send the messages, then wait until the server has kept `plays` plays in all: the link's messages are
        handled in the order they came, so everything before the last results is handled then too."""
        for msg in msgs:
            self.client.write(msg)
        await self.client.writer.drain()
        for _ in range(250):
            if len(self.records.recent()) >= plays:
                break
            await asyncio.sleep(0.02)
        self.assertEqual(len(self.records.recent()), plays)

    def ledger(self):
        return [(r["points"], r["max_points"], r["source"]) for r in self.crews.ledger(self.crew)]

    async def joined_since(self, name):
        """A login in no crew, and a crew made after it: the game counts nothing for it."""
        if self.crews.of(self.row["id"]) is not None:
            self.crews.disband(self.crew, "BOSS")
        await self.logged_in()
        self.crew = self.crews.make(self.row["id"], name, "NOVA")

    async def test_the_login_names_the_players_crew(self):
        # RIO's crew is first of all the points, NOVA's was first of those from before this week.
        rio = self.accounts.create("RIO", "pass1234", "RIO")
        self.crews.make(rio["id"], "FIRST", "RIO")
        week = activity.week_start(time.time())
        self.crews.credit(self.row["id"], 40, "game", now=week - 60)
        self.crews.credit(rio["id"], 30, "game", now=week - 60)
        self.crews.credit(rio["id"], 900, "game", now=week)
        await self.card(self.row["card"])
        info = (await self.login_answer())["info"]
        self.assertEqual(struct.unpack_from("<I", info, 86)[0], self.crew)
        self.assertEqual(info[90:110].decode("utf-16-le").rstrip("\0"), "MADE UP")
        # The basic plate and pattern, 40 points, second of all the points, first before this week.
        self.assertEqual(struct.unpack_from("<III", info, 114), (0x00010001, 40, 0))
        self.assertEqual(struct.unpack_from("<II", info, 126), (2, 1))
        # What follows is no one's yet: the crew races won, a gift, the boosts.
        self.assertEqual(info[134:], bytes(32))

    async def test_a_player_in_no_crew_gets_none(self):
        self.crews.disband(self.crew, "BOSS")
        await self.card(self.row["card"])
        info = (await self.login_answer())["info"]
        self.assertEqual(info[86:], bytes(80))

    async def test_the_crews_places_are_counted_once_a_minute_and_the_points_at_every_login(self):
        await self.logged_in()
        self.crews.credit(self.row["id"], 25, "game")
        await self.card(self.row["card"])
        info = (await self.login_answer())["info"]
        self.assertEqual(struct.unpack_from("<III", info, 118), (25, 0, 0))
        # A minute on: the place these points took.
        made = self.server._crew_places
        self.server._crew_places = (made[0] - 61,) + made[1:]
        await self.card(self.row["card"])
        info = (await self.login_answer())["info"]
        self.assertEqual(struct.unpack_from("<III", info, 118), (25, 0, 1))

    async def test_who_joined_a_crew_since_the_login_earns_the_modes_bonus_once(self):
        await self.joined_since("FIRST")
        await self.send(crew_points(self.row["id"], 0, 0), self.results(mode=1), plays=1)
        # The login named no crew, so the game counted nothing: the server's own count, POP's win bonus.
        self.assertEqual(self.ledger(), [(9, 0, "server")])
        # A second results message in the same login earns nothing more (the game counts once a session).
        await self.send(self.results(mode=0, songs=((12, 2, 99000),)), plays=2)
        self.assertEqual(self.ledger(), [(9, 0, "server")])
        # The next one's session earns STAR's bonus.
        await self.joined_since("SECOND")
        await self.send(self.results(mode=0, songs=((12, 3, 99000),)), plays=3)
        self.assertEqual(self.ledger(), [(7, 0, "server")])

    async def test_a_session_the_game_counted_nothing_for_earns_nothing(self):
        # The login named the crew: the game's nothing is its count (a session without a total result).
        await self.logged_in()
        await self.send(crew_points(self.row["id"], 0, 0), self.results(), plays=1)
        self.assertEqual(self.ledger(), [])

    async def test_the_games_own_count_is_kept_and_the_server_adds_none_of_its_own(self):
        await self.logged_in()
        await self.send(crew_points(self.row["id"], 15, 30), self.results(), plays=1)
        self.assertEqual(self.ledger(), [(15, 30, "game")])
        # Past what a login can bring, or for another player's number: not kept, and still no count of the server's.
        await self.logged_in()
        await self.send(crew_points(self.row["id"], crews.EARNED_MOST + 1, 0),
                        self.results(songs=((12, 2, 99000),)), plays=2)
        await self.logged_in()
        await self.send(crew_points(self.row["id"] + 1, 5, 0), self.results(songs=((12, 3, 99000),)), plays=3)
        self.assertEqual(self.ledger(), [(15, 30, "game")])

    async def test_no_crew_no_table_a_guest_or_a_stage_not_kept_earn_nothing(self):
        # A stage the game cannot have sent (a mode it does not have) is not kept, and earns nothing.
        await self.joined_since("MADE UP")
        await self.send(self.results(mode=9), self.results(songs=((12, 2, 99000),)), plays=1)
        self.assertEqual(self.ledger(), [(7, 0, "server")])
        # A crew disbanded between the login and the results: the plays are kept, nothing else happens.
        await self.logged_in()
        self.crews.disband(self.crew, "BOSS")
        await self.send(self.results(songs=((12, 3, 99000),)), plays=2)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM crew_points").fetchone()[0], 0)
        # A guest's results are not kept at all.
        guest_reader, guest_writer = await asyncio.open_connection("127.0.0.1", self.server.port)
        guest = game.StandInClient(guest_reader, guest_writer)
        await guest.handshake()
        guest.write(crew_points(self.row["id"], 5, 0))
        guest.write(self.results(songs=((12, 4, 99000),)))
        await guest.writer.drain()
        # The server keeps nothing of a guest and answers nothing: a moment for it to read them.
        await asyncio.sleep(0.2)
        guest_writer.close()
        # No table: a crew member's session earns nothing (no value is made up).
        os.remove(os.path.join(self.tmp, cards.FILE))
        await self.joined_since("AGAIN")
        await self.send(self.results(songs=((12, 1, 99000),)), plays=3)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM crew_points").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
