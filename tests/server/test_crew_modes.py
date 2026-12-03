"""CREWMODE: CREW RACE and CREW CHALLENGE. The courses players leave, whom the game is given to race, the missions the server
makes and an admin does, the messages of both, and the results the game sends.

The results in here are bytes a real game sent at the end of a race and of a mission, their screens read beside them."""

import asyncio
import json
import os
import random
import shutil
import struct
import tempfile
import time
import unittest

from opendmt3.server import crew_messages as cm
from opendmt3.server import crew_modes, db, messages
from opendmt3.server.server import GameServer
from opendmt3.server.services import accounts, activity, cards, catalog, crews, mission_sets, missions, players, races
from opendmt3.server.services import records
from tests.e2e.web import results
from tests.server import test_server as game

# What a real game sent (the player's number and what stood in unused places are written by the tests).
RACE_WON = bytes.fromhex("730000000000000001000000292300005455040095 1c0400b72104007a190000d66b0000a3a2000022590000f30b000001"
                         .replace(" ", ""))
MISSION = bytes.fromhex("820000000000000000000000010000004d0000000900000085030000750200000100000001000000240000000100000000"
                        "00cccc00000000875800000300000075860c007c000000")


def song_list(count=40):
    """A made-up song list: songs 1 to `count`, each with POP charts of a level that rises with its number."""
    songs = {}
    for number in range(1, count + 1):
        low = 1 + number * 7 // count
        songs[number] = {"title": "SONG %02d" % number, "artist": "", "star": [1, 2, 3, 4], "speed": [1, 2, 2, 0],
                         "pop": [low, low + 3, low + 4, 0]}
    return songs


def write_songs(folder, count=40):
    with open(os.path.join(folder, catalog.FILE), "w") as f:
        json.dump({"songs": [dict(song, number=number) for number, song in song_list(count).items()], "sets": []}, f)


def race(user, opponent, kind=cm.CREW_RACE, won=True, scores=(280000, 270000, 260000), theirs=(100, 200, 300), bonus=50):
    """A race's end as the game sends it."""
    msg = bytearray(49)
    msg[0] = 0x73 if kind == cm.CREW_RACE else 0x72
    struct.pack_into("<II3I3III", msg, 8, user, opponent, *scores, *theirs, bonus, 0)
    msg[48] = won
    return bytes(msg)


def cleared(user, number, kind=cm.CHALLENGE, points=800000, all_combo=False):
    """A cleared mission's end as the game sends it."""
    msg = bytearray(72)
    msg[0] = 0x82
    struct.pack_into("<5I", msg, 12, user, 0, kind, number, 600)
    msg[49] = all_combo
    struct.pack_into("<3I", msg, 60, 3, points, 99)
    return bytes(msg)


def ended(mode):
    msg = bytearray(120)
    msg[0] = 0x78
    struct.pack_into("<I", msg, 24, mode)
    return bytes(msg)


def experience(user, total):
    msg = bytearray(16)
    msg[0] = 0x7A
    struct.pack_into("<II", msg, 8, user, total)
    return bytes(msg)


class MadeSetsTest(unittest.TestCase):
    """The sets the server makes from its song list."""

    NOW = 1_800_000_000

    def test_the_starter_sets_are_the_same_every_time_and_fit_their_levels(self):
        # CREWMODE-01
        songs = song_list()
        sets = mission_sets.starter(songs)
        self.assertEqual(sets, mission_sets.starter(dict(reversed(list(songs.items())))))
        self.assertEqual([s["key"] for s in sets], [s[0] for s in mission_sets.SETS])
        numbers = [m["number"] for s in sets for m in s["missions"]]
        self.assertEqual(len(numbers), len(set(numbers)))
        for each, (_key, _title, _words, _level, _picture, specs) in zip(sets, mission_sets.SETS):
            self.assertEqual(len(each["missions"]), len(specs))
            for mission, (_title, pattern, _low, _high, needs, points, crew, effects) in zip(each["missions"], specs):
                self.assertEqual([s["pattern"] for s in mission["stages"]], [pattern] * 3)
                self.assertEqual(len({s["song"] for s in mission["stages"]}), 3)
                for stage in mission["stages"]:
                    self.assertEqual(stage["speed"], songs[stage["song"]]["speed"][pattern - 1])
                    self.assertEqual(stage["effects"], effects)
                self.assertEqual((mission["needs"], mission["first"]), (needs, [points, crew]))
                # What an admin's mission may need and earn holds for these too.
                self.assertLessEqual(points, missions.POINTS_MOST)
                self.assertLessEqual(crew, missions.CREW_POINTS_MOST)
                self.assertTrue(set(needs) <= set(mission_sets.NEEDS))

    def test_a_weeks_sets_hold_for_it_and_the_next_weeks_are_others(self):
        # CREWMODE-02
        songs = song_list()
        first = mission_sets.weekly(songs, self.NOW)
        starts, ends = first[0]["starts"], first[0]["ends"]
        self.assertTrue(starts <= self.NOW < ends)
        self.assertEqual([s["kind"] for s in first], [cm.SPECIAL, cm.CREW_MISSION])
        self.assertEqual(mission_sets.weekly(songs, starts), first)
        self.assertEqual(mission_sets.weekly(songs, ends - 1), first)
        after = mission_sets.weekly(songs, ends)
        self.assertEqual(after[0]["starts"], ends)
        self.assertFalse({m["number"] for s in first for m in s["missions"]} & {m["number"] for s in after
                                                                                for m in s["missions"]})
        self.assertNotEqual([m["stages"] for s in first for m in s["missions"]],
                            [m["stages"] for s in after for m in s["missions"]])
        self.assertTrue(all(m["people"] >= 2 and m["set"] == 0 for m in first[1]["missions"]))

    def test_a_list_with_few_pop_charts_makes_what_it_can(self):
        # CREWMODE-03: a pattern with fewer than three charts has no mission; a level nobody has takes the nearest.
        self.assertEqual(mission_sets.starter({}), [])
        self.assertEqual(mission_sets.starter(song_list(2)), [])
        few = mission_sets.starter(song_list(3))
        self.assertTrue(few and all(len(m["stages"]) == 3 for s in few for m in s["missions"]))
        # A list an older openDMT3 read has no speeds: no mission, never one that cannot be played.
        old = {n: {k: v for k, v in s.items() if k != "speed"} for n, s in song_list().items()}
        self.assertEqual(mission_sets.starter(old) + mission_sets.weekly(old, self.NOW), [])


class MessagesTest(unittest.TestCase):

    def test_a_races_end_as_a_real_game_sent_it(self):
        # CREWMODE-04: the screen said 861,266 to 76,382 and WIN.
        read = cm.race_result(RACE_WON)
        self.assertEqual((read["kind"], read["user"], read["opponent"], read["won"]), (cm.CREW_RACE, 1, 9001, True))
        self.assertEqual((read["scores"], read["bonus"]), ([283988, 269461, 270775], 22818))
        self.assertEqual((read["opponent_scores"], read["opponent_bonus"]), ([6522, 27606, 41635], 3059))
        self.assertEqual(read["raw"], RACE_WON[12:])

    def test_a_missions_end_as_a_real_game_sent_it(self):
        # CREWMODE-04: MAX 629, COOL 1, GOOD 1, MISS 36, BREAK 1, MAX COMBO 124, 843,516.
        read = cm.mission_result(MISSION)
        self.assertEqual((read["user"], read["crew"], read["kind"], read["mission"]), (1, 77, cm.CHALLENGE, 901))
        self.assertEqual(read["counts"], [0, 1, 36, 1, 1, 629, 0])
        self.assertEqual((read["score"], read["combo"], read["perfect"], read["all_combo"]), (843516, 124, False, False))

    def test_every_list_message_has_its_size_and_its_fields(self):
        # CREWMODE-05: the places each was seen at on the game's screen.
        stages = [{"song": 5 + i, "pattern": 1 + i, "speed": 2, "counts": [0, 1, 2, 3, 4, 5, 6], "effects": [0, -1, 6, -1]}
                  for i in range(3)]
        crew = cm.race_crew(1000007, {"id": 7, "name": "MADE UP", "emblem": 0x30002, "points": 9, "place": 2, "before": 1,
                                      "dj": "RIO", "icon": 4, "title": 5, "comment": "twelve chars", "exp": 77, "wins": 3,
                                      "stages": stages})
        self.assertEqual((crew[0], len(crew)), (0x20, messages.TO_CLIENT[0x20]))
        self.assertEqual(struct.unpack_from("<II", crew, 8), (1000007, 7))
        self.assertEqual(crew[16:36].decode("utf-16-le").rstrip("\0"), "MADE UP")
        self.assertEqual(struct.unpack_from("<6I", crew, 36), (0x30002, 9, 2, 1, 77, 3))
        self.assertEqual(crew[86:110].decode("utf-16-le"), "twelve chars")
        self.assertEqual(struct.unpack_from("<3I3B3B7I", crew, 110), (5, 6, 7, 1, 2, 3, 2, 2, 2, 0, 1, 2, 3, 4, 5, 6))
        self.assertEqual(struct.unpack_from("<4b", crew, 110 + 102), (0, -1, 6, -1))
        member = cm.race_member(12, {"dj": "RIO", "icon": 4, "title": 5, "comment": "", "exp": 77, "wins": 3,
                                     "stages": stages})
        self.assertEqual((member[0], len(member)), (0x21, messages.TO_CLIENT[0x21]))
        self.assertEqual(member[70:], crew[110:])
        mission = cm.mission(101, "FIRST", stages, {"score": 700000, "break_most": 3, "all_combo": 1}, [300, 10], [60, 2])
        self.assertEqual((mission[0], len(mission)), (0x7D, messages.TO_CLIENT[0x7D]))
        self.assertEqual(struct.unpack_from("<3I3I3H", mission, 524), (5, 6, 7, 2, 2, 2, 1, 2, 3))
        self.assertEqual(struct.unpack_from("<10I", mission, 580), (0, 0, 0, 0, 0, 0, 0, 0, 0, 3))
        self.assertEqual(struct.unpack_from("<II2B2x4I", mission, 620)[1:], (700000, 1, 0, 300, 10, 60, 2))
        self.assertEqual({header: len(made) for header, made in (
            (0x7E, cm.mission_set(1, "T", 2, 3, 3, "W")), (0x80, cm.mission_row(cm.CREW_MISSION, 5, 2, 0)),
            (0x7F, cm.mission_row(cm.CHALLENGE, 5, 1, 1)), (0x81, cm.mission_row(cm.SPECIAL, 5, 1, 1, start="a", end="b")),
            (0x8E, cm.crew_bonus(cm.BONUS_POINTS, 10)), (0x8D, cm.crew_mission_clear(1, 5, "RIO", "")),
            (0x76, cm.race_crew_record(1, 2, 3, 0.4)), (0x77, cm.race_member_record(1, 2, 3, True)))},
            {header: messages.TO_CLIENT[header] for header in (0x7E, 0x80, 0x7F, 0x81, 0x8E, 0x8D, 0x76, 0x77)})


class DatabaseTest(unittest.TestCase):
    """The courses, the races and the missions on a database of their own."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.db = db.connect(os.path.join(self.tmp, "server.sqlite"))
        self.addCleanup(self.db.close)
        self.accounts, self.records = accounts.Accounts(self.db), records.Records(self.db)
        self.crews, self.races, self.missions = crews.Crews(self.db), races.Races(self.db), missions.Missions(self.db)
        self.songs = song_list()
        self.nova, self.rio, self.mika = (self.accounts.create(login, "pass1234", login) for login in ("NOVA", "RIO",
                                                                                                       "MIKA"))

    def session(self, row, points, songs=(5, 6, 7), pattern=1):
        """A POP session of three stages cleared by `row`, offered as the game server offers it; whether it is the course."""
        number = activity.Activity(self.db).start("10.0.0.9", row["id"])
        for song in songs:
            self.records.add(row["id"], "x", 1, results.stage(1, song, pattern, points, (1, 2, 3, 4, 290), 60),
                             session_id=number)
        return self.races.offer(row["id"], number, 3 * points)

    def test_a_players_course_is_their_best_session(self):
        # CREWMODE-06
        self.assertIsNone(self.races.course(self.nova["id"], self.songs))
        self.assertTrue(self.session(self.nova, 250000, (5, 6, 7)))
        self.assertFalse(self.session(self.nova, 240000, (8, 9, 10)))
        self.assertFalse(self.session(self.nova, 250000, (8, 9, 10)))
        self.assertTrue(self.session(self.nova, 260000, (11, 12, 13)))
        course = self.races.course(self.nova["id"], self.songs)
        self.assertEqual((course["score"], course["playable"]), (780000, True))
        self.assertEqual([(s["song"], s["pattern"], s["speed"], s["effects"], s["counts"]) for s in course["stages"]],
                         [(song, 1, 1, [-1] * 4, [0, 1, 2, 3, 4, 194, 96]) for song in (11, 12, 13)])
        # A song list without one of its songs: known, and nobody is given it to race.
        less = {n: s for n, s in self.songs.items() if n != 12}
        self.assertFalse(self.races.course(self.nova["id"], less)["playable"])

    def test_the_crews_to_race_by_place_each_by_its_best_member(self):
        # CREWMODE-07
        first, second, third = (self.crews.make(row["id"], name, row["login_id"])
                                for row, name in ((self.nova, "ONE"), (self.rio, "TWO"), (self.mika, "THREE")))
        zed = self.accounts.create("ZED", "pass1234", "ZED")
        self.db.execute("INSERT INTO crew_members (crew_id, account_id, role, joined_at) VALUES (?, ?, 'member', 0)",
                        (first, zed["id"]))
        self.session(self.nova, 200000)
        self.session(zed, 280000, (8, 9, 10))
        self.session(self.rio, 250000)
        self.crews.credit(self.rio["id"], 40, "game")
        self.crews.credit(self.nova["id"], 30, "game")
        found = self.races.crews(self.crews.places(activity.week_start(time.time())), {}, self.songs)
        # THREE has no course; TWO is first of the points.
        self.assertEqual([(c["name"], c["number"], c["place"], c["points"], c["dj"], c["score"]) for c in found],
                         [("TWO", races.CREWS_FROM + second, 1, 40, "RIO", 750000),
                          ("ONE", races.CREWS_FROM + first, 2, 30, "ZED", 840000)])
        # A banned member's course is nobody's: the next member's is the crew's.
        self.accounts.set_disabled("ZED", True, "BOSS")
        found = self.races.crews({}, {}, self.songs)
        self.assertEqual([(c["name"], c["dj"]) for c in found], [("ONE", "NOVA"), ("TWO", "RIO")])
        self.assertIsNotNone(third)

    def test_the_games_own_crews_whose_songs_the_list_has(self):
        # CREWMODE-07
        def stage(song):
            return {"song": song, "pattern": 1, "speed": 1, "counts": [0, 0, 0, 1, 2, 300, 0], "effects": [-1] * 4}
        crew = {"number": 230, "crew": "OLD ONE", "plate": 1, "pattern": 0, "points": 5, "place": 3, "before": 4, "dj": "DJ",
                "icon": 1, "title": 1, "comment": "", "stages": [stage(1), stage(2), stage(3)]}
        gone = dict(crew, number=231, stages=[stage(1), stage(2), stage(999)])
        self.assertEqual([(c["number"], c["name"]) for c in races.game_crews({"races": [crew, gone]}, self.songs)],
                         [(230, "OLD ONE")])

    def test_races_are_counted_for_the_crew_and_the_player(self):
        # CREWMODE-08
        crew = self.crews.make(self.nova["id"], "ONE", "NOVA")
        now = int(time.time())
        for won, kind, opponent in ((True, cm.CREW_RACE, 230), (False, cm.CREW_RACE, 230), (True, cm.CREW_RACE, 231),
                                    (True, cm.MEMBER_RACE, self.rio["id"])):
            read = cm.race_result(race(self.nova["id"], opponent, kind, won))
            self.races.keep(self.nova["id"], None, read, "NAME %d" % opponent, now)
        self.assertEqual(self.races.crew_records(crew), {230: (1, 1), 231: (1, 0)})
        self.assertEqual(self.races.member_records(self.nova["id"]), {self.rio["id"]: (1, 0)})
        self.assertEqual((self.races.totals(crew_id=crew), self.races.won(self.nova["id"])), ((2, 1), 2))
        # Newest first, the totals with the bonus; a race against a member is the player's, not the crew's.
        self.assertEqual([(r["opponent_name"], r["won"], r["score"], r["opponent_score"]) for r in
                          self.races.recent(crew_id=crew)],
                         [("NAME 231", 1, 810050, 600), ("NAME 230", 0, 810050, 600), ("NAME 230", 1, 810050, 600)])
        self.assertEqual(len(self.races.recent(account_id=self.nova["id"])), 4)

    def test_an_admins_set_is_checked_and_shown_when_they_say(self):
        # CREWMODE-09
        made = {"kind": cm.CHALLENGE, "title": " OURS ", "words": "Two lines\r\n of words", "level": 3, "picture": 2}
        number = self.missions.make_set(made, "BOSS")
        stages = [{"song": 1, "pattern": 1}, {"song": 2, "pattern": 2, "effects": ["fade_in", "blind"]},
                  {"song": 3, "pattern": 3, "effects": []}]
        values = {"title": "ONE", "stages": stages, "needs": {"score": 500000, "combo": 0}, "first": [500, 20],
                  "again": [50, 0]}
        self.missions.add_mission(number, values, self.songs, "BOSS")
        second = self.missions.add_mission(number, dict(values, title="TWO"), self.songs, "BOSS")
        keys = [s["key"] for s in self.missions.sets(self.songs)]
        self.assertNotIn("admin_%d" % number, keys)
        self.missions.show("admin_%d" % number, True, "BOSS")
        ours = [s for s in self.missions.sets(self.songs) if s["source"] == "admin"][0]
        self.assertEqual((ours["title"], ours["words"], [m["title"] for m in ours["missions"]]),
                         ("OURS", "Two lines\nof words", ["ONE", "TWO"]))
        self.assertEqual([(s["speed"], s["effects"]) for s in ours["missions"][0]["stages"]],
                         [(1, [-1, -1, -1, -1]), (2, [-1, 4, 8, -1]), (2, [-1, -1, -1, -1])])
        self.assertEqual(ours["missions"][0]["needs"], {"score": 500000})
        # A new title is the same mission; another need is another one, in the same place.
        self.assertEqual(self.missions.change_mission(second, dict(values, title="2"), self.songs, "BOSS"), second)
        other = self.missions.change_mission(second, dict(values, title="2", needs={"all_combo": True}), self.songs, "BOSS")
        self.assertNotEqual(other, second)
        ours = [s for s in self.missions.sets(self.songs) if s["source"] == "admin"][0]
        self.assertEqual([(m["title"], m["place"]) for m in ours["missions"]], [("ONE", 1), ("2", 2)])
        self.missions.remove_mission(other, "BOSS")
        self.missions.remove_set(number, "BOSS")
        self.assertEqual(self.missions.own_sets(everything=True), [])
        log = [r[0] for r in self.db.execute("SELECT what FROM changes WHERE who = 'BOSS' ORDER BY id")]
        self.assertEqual(log[0], "made the mission set OURS")
        self.assertEqual(log[-1], "removed the mission set OURS")

    def test_what_a_set_or_a_mission_cannot_be(self):
        # CREWMODE-10
        good_set = {"kind": cm.SPECIAL, "title": "T", "starts": 100, "ends": 200}
        self.assertEqual(missions.check_set(good_set)["starts"], 100)
        for wrong in ({"kind": 3}, {"title": ""}, {"title": "x" * 25}, {"title": "a\nb"}, {"words": "x" * 161},
                      {"words": "\n".join("abcde")}, {"level": 0}, {"level": 100}, {"picture": 9}, {"starts": None},
                      {"ends": 100}, {"ends": "200"}, {"title": 5}):
            with self.assertRaises(missions.MissionError, msg=wrong):
                missions.check_set(dict(good_set, **wrong))
        stage = {"song": 1, "pattern": 1}
        good = {"title": "T", "stages": [stage] * 3, "needs": {"score": 1}, "first": [0, 0], "again": [0, 0], "people": 2}
        self.assertEqual(missions.check_mission(good, cm.CREW_MISSION, self.songs)["people"], 2)
        for wrong in ({"stages": [stage] * 2}, {"stages": [stage, stage, {"song": 1, "pattern": 4}]},
                      {"stages": [stage, stage, {"song": 999, "pattern": 1}]}, {"stages": [stage, stage, 5]},
                      {"stages": [stage, stage, dict(stage, effects=["fade_in", "fade_out"])]},
                      {"stages": [stage, stage, dict(stage, effects=["no such"])]}, {"needs": {}}, {"needs": {"score": 0}},
                      {"needs": {"score": 900001}}, {"needs": {"luck": 1}}, {"first": [2501, 0]}, {"again": [0, 101]},
                      {"first": [1]}, {"people": 0}, {"people": 31},
                      {"needs": {"score": 1, "combo": 1, "break_most": 1, "miss_most": 1}}):
            with self.assertRaises(missions.MissionError, msg=wrong):
                missions.check_mission(dict(good, **wrong), cm.CREW_MISSION, self.songs)

    def test_the_servers_own_sets_can_be_hidden_and_shown_again(self):
        # CREWMODE-11
        before = [s["key"] for s in self.missions.sets(self.songs)]
        self.assertEqual(before[:2], ["weekly", "crew"])
        self.missions.show("warm_up", False, "BOSS")
        self.missions.show("crew", False, "BOSS")
        self.missions.show("crew", False, "BOSS")
        self.assertEqual([s["key"] for s in self.missions.sets(self.songs)], [k for k in before if k not in ("warm_up",
                                                                                                             "crew")])
        self.assertEqual([s["key"] for s in self.missions.sets(self.songs, everything=True) if not s["shown"]],
                         ["crew", "warm_up"])
        self.missions.show("warm_up", True, "BOSS")
        self.missions.show("crew", True, "BOSS")
        self.assertEqual([s["key"] for s in self.missions.sets(self.songs)], before)
        with self.assertRaises(missions.MissionError):
            self.missions.show("no_such", True, "BOSS")

    def test_a_special_set_is_there_from_its_first_moment_to_its_last(self):
        # CREWMODE-11
        number = self.missions.make_set({"kind": cm.SPECIAL, "title": "T", "starts": 1000, "ends": 2000}, "BOSS")
        self.missions.add_mission(number, {"title": "M", "stages": [{"song": 1, "pattern": 1}] * 3, "needs": {"score": 1},
                                           "first": [0, 0], "again": [0, 0]}, self.songs, "BOSS")
        self.missions.show("admin_%d" % number, True, "BOSS")
        self.assertEqual([any(s["source"] == "admin" for s in self.missions.sets(self.songs, now=now))
                          for now in (999, 1000, 1999, 2000)], [False, True, True, False])

    def test_a_crew_mission_enough_of_the_crew_cleared_is_a_bonus_for_all_of_it(self):
        # CREWMODE-12
        crew = self.crews.make(self.nova["id"], "ONE", "NOVA")
        self.db.execute("INSERT INTO crew_members (crew_id, account_id, role, joined_at) VALUES (?, ?, 'member', 0)",
                        (crew, self.rio["id"]))
        sets = self.missions.sets(self.songs)
        side = [m for s in sets if s["key"] == "crew" for m in s["missions"]][0]
        self.assertEqual(side["people"], 2)
        for row, times in ((self.nova, 2), (self.rio, 1)):
            self.assertEqual(self.missions.bonus(crew, sets), 0)
            for _ in range(times):
                self.missions.keep(row["id"], None, cm.mission_result(
                    cleared(row["id"], side["number"], cm.CREW_MISSION)), side["title"], time.time())
        self.assertEqual(self.missions.bonus(crew, sets), missions.CREW_BONUS)
        self.assertEqual([c["dj_name"] for c in self.missions.crew_clears(crew, [side["number"]])[side["number"]]],
                         ["NOVA", "RIO"])
        best = self.missions.bests(self.nova["id"])[side["number"]]
        self.assertEqual((best["times"], best["title"], best["score"]), (2, "Side by side", 800000))

    def test_a_reset_takes_the_courses_the_races_the_clears_and_their_experience(self):
        # CREWMODE-13
        for row in (self.nova, self.rio):
            self.session(row, 250000)
            self.races.keep(row["id"], None, cm.race_result(race(row["id"], 230)), "X", 5)
            self.missions.keep(row["id"], None, cm.mission_result(cleared(row["id"], 101)), "X", 5)
            self.db.execute("UPDATE accounts SET crew_exp = 30 WHERE id = ?", (row["id"],))
        tables = ("race_courses", "race_results", "mission_clears")
        self.records.reset(self.nova["id"])
        self.assertEqual([[r[0] for r in self.db.execute("SELECT account_id FROM %s" % t)] for t in tables],
                         [[self.rio["id"]]] * 3)
        self.assertEqual([r[0] for r in self.db.execute("SELECT crew_exp FROM accounts ORDER BY id")], [0, 30, 0])
        self.records.reset()
        self.assertEqual([self.db.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0] for t in tables], [0, 0, 0])


class GameTest(game.LoopTest):
    """Both modes at the game server: what a cabinet is sent as it comes online and at a login, what is kept of a session."""

    asyncTearDown = game.CardLoginTest.asyncTearDown
    card = game.CardLoginTest.card

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.tmp = tempfile.mkdtemp()
        write_songs(self.tmp)
        with open(os.path.join(self.tmp, cards.FILE), "w") as f:
            json.dump({"points": {"1": [10] * 9}, "levels": [12, 42, 92, 162]}, f)
        self.db = db.connect(os.path.join(self.tmp, "server.sqlite"))
        self.accounts, self.records = accounts.Accounts(self.db), records.Records(self.db)
        self.crews, self.races = crews.Crews(self.db), races.Races(self.db)
        self.row, self.rio, self.mika = (self.accounts.create(login, "pass1234", login) for login in ("NOVA", "RIO", "MIKA"))
        self.activity = activity.Activity(self.db)
        self.server = await GameServer("127.0.0.1", 0, rng=random.Random(5), accounts=self.accounts, records=self.records,
                                       activity=self.activity, data=self.tmp).start()
        await self.connect()

    async def connect(self):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.server.port)
        self.client = game.StandInClient(reader, writer)
        await self.client.handshake()
        # CREW CHALLENGE's lists, in full before anything else.
        self.listed = await self.until(lambda m: False, count=self.list_size())

    def list_size(self):
        return len(missions.list_messages(missions.Missions(self.db).sets(catalog.load(self.tmp))))

    async def until(self, last, count=None):
        """The messages the server sends, each read by its header's size, up to the one `last` says is (or `count`)."""
        out = []
        while count is None or len(out) < count:
            head = await asyncio.wait_for(self.client.reader.readexactly(8), 5)
            from opendmt3.server import crypto
            first = crypto.decrypt(head, self.client.to_client)
            rest = await asyncio.wait_for(self.client.reader.readexactly(messages.TO_CLIENT[first[0]] - 8), 5)
            out.append(crypto.decrypt(head + rest, self.client.to_client))
            self.client.to_client = crypto.next_server_state(self.client.to_client)
            if last(out[-1]):
                break
        return out

    async def login(self, row=None):
        """A card login; every message of its answer, by header."""
        await self.card((row or self.row)["card"])
        found = {}
        for message in await self.until(lambda m: m[0] == 0x66):
            found.setdefault(message[0], []).append(message)
        return found

    def course(self, row, points, songs=(5, 6, 7)):
        number = self.activity.start("10.0.0.9", row["id"])
        for song in songs:
            self.records.add(row["id"], "x", 1, results.stage(1, song, 1, points, (1, 2, 3, 4, 290), 60), session_id=number)
        self.races.offer(row["id"], number, 3 * points)

    async def settled(self):
        """What the client sent so far is handled."""
        await self.client.writer.drain()
        conn = next(iter(self.server.connections))
        self.client.write(bytes([0x0A]) + bytes(7))
        await self.until(lambda m: m[0] == 0x0B)
        await conn.finish()

    async def test_a_cabinet_is_sent_the_missions_as_it_comes_online(self):
        # CREWMODE-14
        kinds = [m[0] for m in self.listed]
        self.assertEqual({k: kinds.count(k) for k in set(kinds)}, {0x7E: 8, 0x7D: 41, 0x7F: 35, 0x81: 3, 0x80: 3})
        # Each row names a mission that was sent before it.
        sent = {struct.unpack_from("<I", m, 8)[0] for m in self.listed if m[0] == 0x7D}
        self.assertEqual({struct.unpack_from("<I", m, 9)[0] for m in self.listed if m[0] in (0x7F, 0x80, 0x81)}, sent)

    async def test_a_login_is_given_the_other_crews_and_its_own_members(self):
        # CREWMODE-15
        mine = self.crews.make(self.row["id"], "MINE", "NOVA")
        self.db.execute("INSERT INTO crew_members (crew_id, account_id, role, joined_at) VALUES (?, ?, 'member', 0)",
                        (mine, self.mika["id"]))
        other = self.crews.make(self.rio["id"], "OTHER", "RIO")
        for row, points in ((self.row, 270000), (self.rio, 260000), (self.mika, 250000)):
            self.course(row, points)
        self.races.keep(self.row["id"], None, cm.race_result(race(self.row["id"], races.CREWS_FROM + other, won=False)),
                        "OTHER", 5)
        self.races.keep(self.row["id"], None, cm.race_result(race(self.row["id"], self.mika["id"], cm.MEMBER_RACE)), "MIKA", 5)
        answer = await self.login()
        self.assertEqual([struct.unpack_from("<II", m, 8) for m in answer[0x20]], [(races.CREWS_FROM + other, other)])
        self.assertEqual([struct.unpack_from("<I", m, 8)[0] for m in answer[0x21]], [self.mika["id"]])
        self.assertEqual([struct.unpack_from("<IIIf", m, 8) for m in answer[0x76]], [(races.CREWS_FROM + other, 0, 1, 0.0)])
        self.assertEqual([struct.unpack_from("<IIIi", m, 8) for m in answer[0x77]], [(self.mika["id"], 1, 0, 1)])
        # RIO is given the other way round; a player in no crew, both crews.
        answer = await self.login(self.rio)
        self.assertEqual([struct.unpack_from("<II", m, 8) for m in answer[0x20]], [(races.CREWS_FROM + mine, mine)])
        self.assertNotIn(0x21, answer)

    async def test_a_link_is_sent_each_crew_and_mission_once_and_renewed_when_they_are_out_of_date(self):
        # CREWMODE-19: the game keeps every row it was sent while its link lasts.
        other = self.crews.make(self.rio["id"], "OTHER", "RIO")
        self.course(self.rio, 250000)
        self.assertEqual(len((await self.login())[0x20]), 1)
        crew = self.crews.make(self.mika["id"], "LATER", "MIKA")
        self.course(self.mika, 240000)
        store = missions.Missions(self.db)
        number = store.make_set({"kind": cm.CHALLENGE, "title": "OURS"}, "BOSS")
        mission = store.add_mission(number, {"title": "ONE", "stages": [{"song": 1, "pattern": 1}] * 3, "needs": {"score": 1},
                                             "first": [0, 0], "again": [0, 0]}, catalog.load(self.tmp), "BOSS")
        store.show("admin_%d" % number, True, "BOSS")
        self.server.crew_modes._lists = self.server.crew_modes._crews = None
        answer = await self.login()
        self.assertEqual([struct.unpack_from("<II", m, 8)[1] for m in answer[0x20]], [crew])
        self.assertEqual([struct.unpack_from("<I", m, 8)[0] - mission_sets.ADMIN_FROM for m in answer[0x7D]], [mission])
        self.assertEqual({h: len(answer.get(h, ())) for h in (0x7E, 0x7F, 0x80, 0x81)}, {0x7E: 1, 0x7F: 1, 0x80: 0, 0x81: 0})
        conn = next(iter(self.server.connections))
        # Only something new since: nobody is let go for it. The session is over, and long ago.
        self.client.write(ended(crew_modes.RACE))
        self.client.write(race(self.row["id"], races.CREWS_FROM + other))
        await self.settled()
        self.assertIsNone(conn.session)
        conn.quiet -= crew_modes.QUIET_SECONDS + 1
        self.crews.make(self.row["id"], "MINE", "NOVA")
        self.course(self.row, 230000)
        self.server.crew_modes._lists = self.server.crew_modes._crews = None
        await crew_modes.renew(self.server)
        self.assertFalse(conn.writer.is_closing())
        # A crew with a better course: not while somebody may play, then at once.
        self.course(self.rio, 290000)
        self.server.crew_modes._crews = None
        await crew_modes.renew(self.server)
        self.assertFalse(conn.writer.is_closing())
        conn.quiet -= crew_modes.QUIET_SECONDS + 1
        await crew_modes.renew(self.server)
        self.assertTrue(conn.writer.is_closing())
        await self.connect()
        self.assertEqual(len((await self.login())[0x20]), 2)

    async def test_a_race_is_kept_with_its_experience_and_ends_the_session(self):
        # CREWMODE-16
        mine, other = self.crews.make(self.row["id"], "MINE", "NOVA"), self.crews.make(self.rio["id"], "OTHER", "RIO")
        self.course(self.rio, 260000)
        await self.login()
        user, number = self.row["id"], races.CREWS_FROM + other
        for message in (ended(crew_modes.RACE), experience(user, 28), race(user, number)):
            self.client.write(message)
        await self.settled()
        self.assertEqual(self.races.crew_records(mine), {number: (1, 0)})
        kept = self.races.recent(crew_id=mine)[0]
        self.assertEqual((kept["opponent_name"], kept["score"]), ("OTHER", 810050))
        self.assertEqual(self.db.execute("SELECT crew_exp FROM accounts WHERE id = ?", (user,)).fetchone()[0], 28)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM sessions WHERE account_id = ? AND ended_at IS NULL",
                                         (user,)).fetchone()[0], 0)
        # The next login starts from it, and shows the race won.
        answer = await self.login()
        self.assertEqual(struct.unpack_from("<I", answer[0x65][0], messages.EXP_AT)[0], 28)
        self.assertEqual(struct.unpack_from("<I", answer[0x65][0], messages.CREW_WON_AT)[0], 1)
        self.assertEqual(struct.unpack_from("<III", answer[0x76][0], 8), (number, 1, 0))
        # A second session of the same length: what it earned alone.
        for message in (ended(crew_modes.RACE), experience(user, 56), race(user, number, won=False)):
            self.client.write(message)
        await self.settled()
        self.assertEqual(self.db.execute("SELECT crew_exp FROM accounts WHERE id = ?", (user,)).fetchone()[0], 56)
        self.assertEqual(self.races.crew_records(mine), {number: (1, 1)})

    async def test_a_cleared_mission_is_kept_and_shown_at_the_next_login(self):
        # CREWMODE-17
        await self.login()
        user = self.row["id"]
        for message in (ended(crew_modes.CHALLENGE), experience(user, 20), cleared(user, 101)):
            self.client.write(message)
        await self.settled()
        row = self.db.execute("SELECT * FROM mission_clears").fetchone()
        self.assertEqual((row["mission"], row["title"], row["score"], row["counts"]),
                         (101, "First touch", 800000, "0,0,0,0,0,600,0"))
        answer = await self.login()
        self.assertEqual([struct.unpack_from("<IBI", m, 12) for m in answer[0x8C]], [(user, cm.CHALLENGE, 101)])

    async def test_what_this_login_was_not_sent_is_not_kept(self):
        # CREWMODE-18: an opponent or a mission not on its lists, a mission as another kind, another player's number, more
        # experience than a session has, and all of it from a guest.
        self.client.write(cleared(self.row["id"], 101))
        await self.login()
        user = self.row["id"]
        conn = next(iter(self.server.connections))
        # Their own crew, on the lists of this cabinet for a player of another.
        mine = races.CREWS_FROM + self.crews.make(user, "MINE", "NOVA")
        conn.crews[mine] = ("MINE", b"")
        for message in (race(user, mine), race(user, 5), cleared(user, 999), cleared(user, 101, cm.SPECIAL), cleared(user + 1, 101),
                        ended(crew_modes.RACE), experience(user, crew_modes.EXP_MOST + 1), experience(user, 5),
                        ended(1), experience(user, 35)):
            self.client.write(message)
        await self.settled()
        self.assertEqual([self.db.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0] for t in (
            "race_results", "mission_clears")], [0, 0])
        self.assertEqual(self.db.execute("SELECT crew_exp FROM accounts WHERE id = ?", (user,)).fetchone()[0], 0)

    async def test_a_pop_session_of_three_stages_becomes_the_course_and_fewer_do_not(self):
        # CREWMODE-06
        def session(songs, mode=1):
            msg = bytearray(155)
            msg[0] = 0x6E
            struct.pack_into("<IBB", msg, 8, self.row["id"], mode, 1)
            for i, song in enumerate(songs):
                msg[14 + 47 * i:14 + 47 * (i + 1)] = results.stage(mode, song, 1, 250000, (0, 0, 0, 0, 300), 300)["raw"]
            return bytes(msg)
        for songs, mode in (((1, 2), 1), ((1, 2, 3), 0)):
            await self.login()
            self.client.write(session(songs, mode))
            await self.settled()
            self.assertIsNone(self.races.course(self.row["id"], {}))
        await self.login()
        self.client.write(session((4, 5, 6)))
        await self.settled()
        self.assertEqual([s["song"] for s in self.races.course(self.row["id"], {})["stages"]], [4, 5, 6])

    async def test_max_points_come_with_the_crews_bonus(self):
        # CREWMODE-12
        crew = self.crews.make(self.row["id"], "ONE", "NOVA")
        side = [m for s in missions.Missions(self.db).sets(catalog.load(self.tmp)) if s["key"] == "crew"
                for m in s["missions"]][0]
        self.db.execute("INSERT INTO crew_members (crew_id, account_id, role, joined_at) VALUES (?, ?, 'member', 0)",
                        (crew, self.rio["id"]))
        for row in (self.row, self.rio):
            missions.Missions(self.db).keep(row["id"], None, cm.mission_result(
                cleared(row["id"], side["number"], cm.CREW_MISSION)), side["title"], time.time())
        answer = await self.login()
        self.assertEqual([struct.unpack_from("<II", m, 8) for m in answer[0x8E]], [(cm.BONUS_POINTS, missions.CREW_BONUS)])
        self.assertEqual(sorted(struct.unpack_from("<I", m, 12)[0] for m in answer[0x8D]), [side["number"]] * 2)
        points = bytearray(16)
        points[0] = 0x79
        struct.pack_into("<II", points, 8, self.row["id"], 705)
        self.client.write(bytes(points))
        await self.settled()
        self.assertEqual(players.points_shown(self.accounts.by_login("NOVA")), 775)
