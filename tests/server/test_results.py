"""RESULT and SETS: what a session's end says of a play is kept whole and shown as the game's result screen shows it: the
score with its two bonuses, the max combo, the trophy, the rank, the judgements; and a CLUB set as one play of its own.

The messages are two a real game sent (a POP session's three stages, a CLUB set's four), their screens read beside them."""

import asyncio
import json
import os
import random
import shutil
import struct
import tempfile
import unittest

from opendmt3.server import db, grades, messages
from opendmt3.server.server import GameServer
from opendmt3.server.services import accounts, cards, catalog, records
from tests.e2e.web import results
from tests.server import test_server as game
from tests.server.test_site_features import WEB, SiteBase

# The player's number and what stood in the buffer's unused places are zeros here.
POP = bytes.fromhex(
    "6e00000000000000010000000101"
    "af0000000102024df4030031000000000000001e00000000000000fc000000ffffffffffffffff00000000741b0000"
    "b0000000010301444904005c000000000000000800000000000200f5000000ffffffffffffffff000000005b1e0000"
    "a600000001010259d9030028000000000000002c0000000000000026010000ffffffffffffffff00000000a71a0000")
CLUB = bytes.fromhex(
    "71000000000000000100000018000000" + "00" * 14 + "ffffffffffffffff" "04000000" "0101"
    "88000000820000008b00000095000000" "01020102" "a96b0400776b0400b76b04009a6b0400" + "00" * 16
    + "10270000102700001027000010270000" "9b000000")


class MessagesTest(unittest.TestCase):

    def test_a_sessions_stages_say_what_the_result_screen_showed(self):
        # RESULT-01: the screens said 266177 A silver 49, 288671 S gold 92, 259072 B bronze 40.
        user, mode, cleared, stages = messages.stage_results(POP)
        self.assertEqual((user, mode, cleared), (1, 1, True))
        self.assertEqual([(s["song"], s["pattern"], s["score"], grades.name(s["grade"]), grades.TROPHIES[s["trophy"]],
                           s["combo"]) for s in stages],
                         [(175, 1, 266177, "A", "silver", 49), (176, 1, 288671, "S", "gold", 92),
                          (166, 1, 259072, "B", "bronze", 40)])
        # None, BREAK, MISS, GOOD, COOL, MAX, MAX in a fever.
        self.assertEqual(stages[1]["counts"], [0, 0, 8, 0, 0, 2, 245])
        self.assertEqual(stages[0]["raw"], POP[14:61])

    def test_a_club_set_is_one_result_of_its_stages(self):
        # RESULT-02: the screen said 1198769, S++, PERFECT PLAY and ALL COMBO, 155.
        user, found = messages.set_result(CLUB)
        self.assertEqual((user, found["song"], found["pattern"], found["score"], found["combo"]),
                         (1, messages.SETS_FROM + 24, 0, 1198769, 155))
        self.assertEqual((grades.name(found["grade"]), grades.TROPHIES[found["trophy"]]), ("S++", "perfect_play"))
        self.assertEqual([(s["song"], s["pattern"]) for s in found["stages"]], [(136, 1), (130, 2), (139, 1), (149, 2)])
        self.assertEqual(sum(s["score"] for s in found["stages"]), 1198769)
        # Kept and read again, the same.
        self.assertEqual(messages.record(messages.CLUB, found["raw"]), found)

    def test_a_set_that_was_not_cleared_has_no_result(self):
        # RESULT-02: the game sends it with its first song and no score.
        failed = bytearray(len(CLUB))
        failed[0] = 0x71
        struct.pack_into("<II", failed, 8, 1, 24)
        struct.pack_into("<I", failed, 12 + messages.SET_STAGES_AT, 1)
        struct.pack_into("<I", failed, 12 + 32, 136)
        self.assertEqual(messages.set_result(bytes(failed)), (1, None))

    def test_ranks_and_trophies_are_the_games(self):
        # RESULT-03: STAR by the judgements' whole per cent, the other modes by the score, a set by a quarter of its.
        def counts(good, cool, most):
            return (0, 0, 0, good, cool, most, 0)
        self.assertEqual([grades.accuracy(c) for c in (counts(0, 0, 10), counts(0, 10, 0), counts(10, 0, 0), (0,) * 7,
                                                       (0, 1, 0, 0, 0, 99, 0))], [100, 90, 85, 0, 99])
        self.assertEqual([grades.name(grades.grade(0, 0, (0, n, 0, 0, 0, 100 - n, 0)))
                          for n in (0, 1, 2, 5, 10, 15, 20, 30, 31)],
                         ["S++", "S++", "S+", "S", "A++", "A+", "A", "B", "C"])
        self.assertEqual([grades.name(grades.grade(1, score, (0,) * 7)) for score in (
            300000, 295000, 294999, 290000, 285000, 280000, 270000, 260000, 220000, 219999, 0)],
            ["S++", "S++", "S+", "S+", "S", "A++", "A+", "A", "B", "C", "C"])
        self.assertEqual([grades.name(grades.set_grade(score)) for score in (1180000, 1179999, 880000, 879999)],
                         ["S++", "S+", "B", "C"])
        self.assertEqual([grades.TROPHIES[grades.trophy(n)] for n in range(9)],
                         ["gold"] * 3 + ["silver"] * 3 + ["bronze", None, None])


class KeptResultsTest(game.LoopTest):
    """The game server's two ends of a session, and the records it gives back at the next card."""

    # The card login's own steps (test_server.py), without its tests.
    asyncTearDown = game.CardLoginTest.asyncTearDown
    card = game.CardLoginTest.card
    login_answer = game.CardLoginTest.login_answer
    settle = game.CardLoginTest.settle

    async def asyncSetUp(self):
        # As CardLoginTest sets up: a player on a database of its own, the game server, a client online.
        await super().asyncSetUp()
        self.tmp = tempfile.mkdtemp()
        self.db = db.connect(os.path.join(self.tmp, "server.sqlite"))
        self.accounts = accounts.Accounts(self.db)
        self.row = self.accounts.create("NOVA", "pass1234", "DJ NOVA")
        self.records = records.Records(self.db)
        self.server = await GameServer("127.0.0.1", 0, rng=random.Random(5), accounts=self.accounts,
                                       records=self.records).start()
        reader, writer = await asyncio.open_connection("127.0.0.1", self.server.port)
        self.client = game.StandInClient(reader, writer)
        await self.client.handshake()

    def kept(self):
        return [tuple(r) for r in self.db.execute("SELECT mode, song, pattern, score, combo, trophy, grade FROM plays"
                                                  " ORDER BY id")]

    async def test_results_are_kept_whole_and_come_back_with_the_card(self):
        # RESULT-04
        await self.card(self.row["card"])
        await self.login_answer()
        self.client.write(POP)
        self.client.write(CLUB)
        await self.settle()
        self.assertEqual(self.kept(), [(1, 175, 1, 266177, 49, 2, 5), (1, 176, 1, 288671, 92, 3, 2),
                                       (1, 166, 1, 259072, 40, 1, 6), (2, 100024, 0, 1198769, 155, 5, 0)])
        # The song select's records: score, max combo and trophy of each chart; a CLUB set has none there.
        await self.card(self.row["card"])
        answer = await self.login_answer(mine=3, firsts=3)
        mine = {struct.unpack_from("<BIB", m, 8)[:3]: struct.unpack_from("<BII", m, 14) for m in answer["mine"]}
        self.assertEqual(mine, {(1, 175, 1): (2, 266177, 49), (1, 176, 1): (3, 288671, 92), (1, 166, 1): (1, 259072, 40)})

    async def test_a_chart_keeps_its_best_of_each_and_a_perfect_play_is_an_all_combo_in_the_game(self):
        # RESULT-04: the score, the max combo and the trophy may be of different plays, as the game's own list keeps them.
        for counts, score, combo in (((0, 0, 0, 0, 300), 250000, 300), ((40, 0, 10, 10, 400), 290000, 120)):
            self.records.add(self.row["id"], "x", 0, results.stage(0, 56, 1, score, counts, combo))
        await self.card(self.row["card"])
        answer = await self.login_answer(mine=1, firsts=1)
        self.assertEqual(struct.unpack_from("<BIBBII", answer["mine"][0], 8), (0, 56, 1, grades.ALL_COMBO, 290000, 300))

    async def test_a_login_keeps_two_sets_as_it_keeps_eight_stages(self):
        # RESULT-13: a set earns the experience of each of its stages.
        await self.card(self.row["card"])
        await self.login_answer()
        for _ in range(5):
            self.client.write(CLUB)
        await self.settle()
        self.assertEqual(len(self.kept()), 2)
        # The next card's login has its own.
        await self.card(self.row["card"])
        await self.login_answer()
        self.client.write(CLUB)
        await self.settle()
        self.assertEqual(len(self.kept()), 3)
        # One of a single long song stands for four, in its experience and here.
        await self.card(self.row["card"])
        await self.login_answer()
        one = bytearray(CLUB)
        struct.pack_into("<I", one, 12 + messages.SET_STAGES_AT, 1)
        for _ in range(5):
            self.client.write(bytes(one))
        await self.settle()
        self.assertEqual(len(self.kept()), 5)

    async def test_a_set_the_game_cannot_have_sent_is_not_kept(self):
        # RESULT-06
        await self.card(self.row["card"])
        await self.login_answer()
        for at, value in ((12, 10000), (12 + messages.SET_PATTERNS_AT, 5), (12 + 52, messages.STAGE_MOST + 1)):
            wrong = bytearray(CLUB)
            struct.pack_into("<B" if at == 12 + messages.SET_PATTERNS_AT else "<I", wrong, at, value)
            self.client.write(bytes(wrong))
        await self.settle()
        self.assertEqual(self.kept(), [])


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class ShownResultsTest(SiteBase):
    """The site and its API: a play's rank, trophy, combo and judgements; CLUB's sets beside the songs."""

    def setUp(self):
        super().setUp()
        self.nova = self.admin("BOSS")
        songs = [{"number": n, "name": "made%d" % n, "title": "Made-up Song %d" % n, "genre": "Pop", "composer": "Made Up",
                  "star": [1, 2, 3, 0], "pop": [1, 4, 0, 0]} for n in (1, 2)]
        sets = [{"number": 24, "name": "madeset", "title": "MADE-UP set", "stages": 4},
                {"number": 5, "name": "other", "title": "NEVER PLAYED set", "stages": 1}]
        with open(os.path.join(self.tmp, catalog.FILE), "w", encoding="utf-8") as f:
            json.dump({"songs": songs, "sets": sets}, f)
        connection = self.site.connect()
        try:
            plays = records.Records(connection)
            plays.add(self.nova["id"], "x", 0, results.stage(0, 1, 2, 281000, (1, 2, 4, 31, 402), 214, 1000, 2000), at=10)
            plays.add(self.nova["id"], "x", 2, results.club_set(24, [(1, 1, 281000), (2, 2, 290000)], 300, True), at=20)
        finally:
            connection.close()
        token = self.client.post("/api/v1/session", json={"login_id": "BOSS", "password": "pass1234"}).json()["token"]
        self.headers = {"Authorization": "Bearer " + token}

    def get(self, path, status=200):
        answer = self.client.get(path, headers=self.headers)
        self.assertEqual(answer.status_code, status, answer.text)
        return answer.json()

    def test_a_play_has_what_the_result_screen_has(self):
        # RESULT-07
        stage_set, stage = self.get("/api/v1/plays")["plays"]
        self.assertEqual({k: stage[k] for k in ("score", "rank", "combo", "trophy", "judged", "accuracy", "stages")},
                         {"score": 284000, "rank": "S+", "combo": 214, "trophy": "gold", "accuracy": 98, "stages": [],
                          "judged": {"max": 402, "cool": 31, "good": 4, "miss": 2, "break": 1}})
        self.assertEqual((stage_set["title"], stage_set["mode_name"], stage_set["pattern"], stage_set["level"]),
                         ("MADE-UP set", "CLUB", 0, None))
        self.assertEqual((stage_set["score"], stage_set["trophy"], stage_set["judged"]), (571000, "all_combo", None))
        self.assertEqual([(s["title"], s["pattern"], s["score"]) for s in stage_set["stages"]],
                         [("Made-up Song 1", 1, 281000), ("Made-up Song 2", 2, 290000)])
        # A DJ's bests and a chart's board the same.
        self.assertEqual({b["title"]: b["rank"] for b in self.get("/api/v1/djs/%d" % self.nova["id"])["bests"]},
                         {"Made-up Song 1": "S+", "MADE-UP set": "C"})
        row = self.get("/api/v1/songs/1")["charts"][0]["rows"][0]
        self.assertEqual((row["rank"], row["combo"], row["trophy"]), ("S+", 214, "gold"))

    def test_a_play_kept_with_its_score_alone_shows_no_more(self):
        # RESULT-08
        self.play(self.nova, 2, 1, 5000)
        old = self.get("/api/v1/plays")["plays"][0]
        self.assertEqual((old["score"], old["rank"], old["combo"], old["trophy"], old["judged"], old["accuracy"]),
                         (5000, None, 0, None, None, None))
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_clubs_sets_have_a_list_and_boards_of_their_own(self):
        # SETS-05
        found = self.get("/api/v1/songs?kind=sets")
        self.assertEqual([(s["number"], s["title"], s["plays"], s["stages"]) for s in found["songs"]],
                         [(100024, "MADE-UP set", 1, 4), (100005, "NEVER PLAYED set", 0, 1)])
        # The songs' list has no set in it, and Find finds a set by its title.
        self.assertEqual([s["number"] for s in self.get("/api/v1/songs")["songs"]], [1, 2])
        self.assertEqual([s["number"] for s in self.get("/api/v1/songs?kind=sets&q=never")["songs"]], [100005])
        self.get("/api/v1/songs?kind=other", 400)
        entry = self.get("/api/v1/songs/100024")
        self.assertEqual((entry["set"], entry["stages"], entry["charts"][0]["mode_name"]), (24, 4, "CLUB"))
        self.assertEqual(self.get("/api/v1/songs/100005")["charts"], [])
        self.get("/api/v1/songs/100006", 404)
        podiums = self.get("/api/v1/rankings/songs?mode=2")
        self.assertEqual((podiums["pattern"], [s["number"] for s in podiums["songs"]]), (0, [100024]))
        # Their pages, in both languages.
        for path, words in (("/songs?kind=sets", "MADE-UP set"), ("/songs/100024", "MADE-UP set"),
                            ("/songs/100005", "NEVER PLAYED set"), ("/rankings/songs?mode=2", "MADE-UP set")):
            page = self.client.get(path)
            self.assertEqual(page.status_code, 200, path)
            self.assertIn(words, page.text)

    def test_the_plays_log_and_its_file_have_them(self):
        # RESULT-09
        rows = self.get("/api/v1/log/plays?q=made-up%20set")["plays"]
        self.assertEqual([(r["title"], r["rank"], r["combo"], r["trophy"]) for r in rows],
                         [("MADE-UP set", "C", 300, "all_combo")])
        lines = self.client.get("/api/v1/log/plays.csv", headers=self.headers).text.lstrip("﻿").splitlines()
        self.assertEqual(lines[0].split(",")[-4:], ["score", "rank", "max_combo", "trophy"])
        self.assertEqual(lines[1].split(",")[-4:], ["571000", "C", "300", "all_combo"])

    def test_a_list_an_older_version_read_is_said_where_an_admin_reads_it(self):
        # SETS-06
        self.assertFalse(self.get("/api/v1/server")["song_list"]["older"])
        # As the versions before wrote it: the songs, and no sets beside them.
        with open(os.path.join(self.tmp, catalog.FILE), "w", encoding="utf-8") as f:
            json.dump({"songs": [{"number": 1, "name": "made1", "title": "Made-up Song 1", "genre": "", "composer": "",
                                  "star": [1, 2, 3, 0], "pop": [1, 4, 0, 0]}]}, f)
        self.assertTrue(self.get("/api/v1/server")["song_list"]["older"])
        for path in ("/admin/status", "/admin/song_list"):
            self.assertIn("An older version read the song list", self.client.get(path + "?lang=en").text, path)
        # The set's play is still there, by its number.
        self.assertEqual(self.get("/api/v1/plays")["plays"][0]["title"], "SET 24")


class OlderListTest(unittest.TestCase):

    def test_older_is_a_list_without_its_sets_or_with_an_a_s_points_alone(self):
        # SETS-03
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data)

        def write(listed, points):
            for name, value in ((catalog.FILE, listed), (cards.FILE, {"points": points, "levels": [12]})):
                with open(os.path.join(data, name), "w", encoding="utf-8") as f:
                    json.dump(value, f)
        self.assertFalse(catalog.older(data))
        song = {"number": 1, "name": "a", "title": "A", "genre": "", "composer": "", "star": [1] * 4, "pop": [1] * 4}
        for listed, points, older in (({"songs": [song], "sets": []}, {"1": [1] * 9}, False),
                                      ({"songs": [song]}, {"1": [1] * 9}, True),
                                      ({"songs": [song], "sets": []}, {"1": 9, "2": 10}, True),
                                      ({"songs": [song], "sets": []}, {}, False)):
            write(listed, points)
            with self.subTest(listed=listed, points=points):
                self.assertEqual(catalog.older(data), older)


if __name__ == "__main__":
    unittest.main()
