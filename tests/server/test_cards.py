"""Tests for the DJ card's tables and pictures (services/cards.py), on a made-up game folder: archives written here
with tables shaped like the game's and pictures drawn here (Pillow), kept in the server's one form."""

import os
import unittest

from opendmt3.core import game as g
from opendmt3.server.services import cards, pictures
from tests.core.made_up_game import png, unreadable
from tests.core.test_setup import FolderCase
from tests.e2e.web import results


def picture(number):
    """A DJ card picture of its kind's size, its colour from its number (so each is its own)."""
    return png(104 if number < 100 else 204, 64, (number % 256, number // 256 % 256, 99, 255))


def table(*lines):
    """A table as the game writes most of them: plain text, commas, Windows line ends."""
    return "".join(line + "\r\n" for line in lines).encode("ascii")


@unittest.skipUnless(pictures.available(), "needs Pillow")
class CardsImportTest(FolderCase):
    def setUp(self):
        super().setUp()
        pack = os.path.join(self.game.root, "pack")
        levels = "이름\t표시숫자\t경험치\tBackImage\tNumberImage\r\nDJ Lv.2\t2\t42\t0.png\tn.png\r\nDJ Lv.1\t1\t12\t0.png\tn.png\r\n"
        # The script archive's tables (kept: a test writes them again with more icons).
        self.tables = {
            # The icons: 0 the no-card one, 1 the basic one, 6 an S-grade one whose picture is missing.
            "Resource\\Script\\Uidata\\icon.csv": table("Index,path,file,grade", "0,resource/icon/,nocard_djicon.png,-",
                                                        "1,resource/icon/,dj_icon_basic.png,", "6,resource/icon/,s001.png,S"),
            # Plates with both slashes in their folders, as the game's table has them.
            "Resource\\Script\\Uidata\\UserTitlePlate.csv": table(
                "Index,filePath,fileName,grade", "32768,Resource/emblem/usertitleplate\\,basic_tbg.png,",
                "32769,Resource\\emblem\\usertitleplate\\reward\\,1.png,"),
            "Resource\\Script\\Uidata\\UserTitlePattern.csv": table(
                "Index,filePath,fileName,grade", "7,resource/Emblem/usertitlepattern/,a_dp_01.png,A"),
            "Resource\\Script\\Item\\ResultExpPoint.csv": table("Level,S++,S+,S,A++,A+,A,B,C,F", "0,0,0,0,0,0,0,0,0,0",
                                                                "1,7,7,7,6,6,6,5,5,1"),
            # The levels in UTF-16 with tabs, as the game keeps this one (and out of order: they are sorted).
            "Resource\\Script\\Uidata\\expTitle.csv": b"\xff\xfe" + levels.encode("utf-16-le"),
        }
        self._pak(os.path.join(pack, "Script.pak"), self.tables)
        # A later script archive replaces one table: the experience points.
        self._pak(os.path.join(pack, "Script00.pak"), {
            "Resource\\Script\\Item\\ResultExpPoint.csv": table("Level,S++,S+,S,A++,A+,A,B,C,F", "1,10,10,10,9,9,9,8,8,1",
                                                                "2,11,10,10,10,9,9,9,8,1")})
        # A numbered patch this reader cannot open (another build's: written with another table) is left out, never
        # called damaged.
        unreadable(os.path.join(pack, "Script01.pak"),
                   {"Resource\\Script\\Item\\ResultExpPoint.csv": table("Level,A", "1,99")}, self.rng)
        self._pak(os.path.join(pack, "Icon.pak"), {"Resource\\Icon\\nocard_djicon.png": picture(0),
                                                   "Resource\\Icon\\dj_icon_basic.png": picture(1)})
        self._pak(os.path.join(pack, "emblem.pak"), {
            "Resource\\emblem\\usertitleplate\\basic_tbg.png": picture(32768),
            "Resource\\emblem\\usertitleplate\\reward\\1.png": picture(32769),
            "Resource\\emblem\\usertitlepattern\\a_dp_01.png": picture(7)})
        # Found again: the folder's file list changed after FolderCase found it.
        self.game = g.Game.find(self.tmp)
        self.data = os.path.join(self.tmp, "data")

    def test_a_note_skin_the_tables_lack_is_refused_and_never_sent(self):
        offered = {"skin": [{"number": 0, "grade": ""}, {"number": 1, "grade": ""}]}
        cards.check(offered, skin=1)
        for tables, number in ((offered, 2), (offered, "1"), (offered, True), ({}, 1)):
            with self.subTest(tables=tables, number=number), self.assertRaises(cards.CardError) as caught:
                cards.check(tables, skin=number)
            self.assertEqual(caught.exception.key, "error.card.skin")
        # One chosen with other client data: the game's first, which every build has (a number without a folder stops it).
        self.assertEqual([cards.skin_shown({"skin": n}, t) for n, t in ((1, offered), (2, offered), (1, {}))], [1, 0, 0])

    def test_the_survey_counts_what_the_reading_offers_without_saving(self):
        counts = cards.survey(self.game)
        self.assertFalse(os.path.exists(self.data))
        cards.import_from(self.game, self.data)
        tables = cards.load(self.data)
        self.assertEqual(counts, {kind: len(tables[kind]) for kind in cards.KINDS})

    def test_pictures_converted_side_by_side_are_the_same_files_and_tables_as_one_after_another(self):
        import shutil
        import tempfile
        from unittest import mock
        pack = os.path.join(self.game.root, "pack")
        # Sixty icons in the table (the third of them in a picture that is not one), each its own colours.
        rows = ["Index,path,file,grade"] + ["%d,resource/icon/,i%02d.png,%s" % (n, n, "SA"[n % 2]) for n in range(60)]
        icons = {"Resource\\Icon\\i%02d.png" % n: (picture(n) if n % 20 != 3 else b"not a picture")
                 for n in range(60)}
        tables = dict(self.tables, **{"Resource\\Script\\Uidata\\icon.csv": table(*rows)})
        self._pak(os.path.join(pack, "Script.pak"), tables)
        self._pak(os.path.join(pack, "Icon.pak"), icons)
        game = g.Game.find(self.tmp)

        def read(workers):
            # Every file the reading wrote and the lines it said, the pictures converted on `workers` threads.
            data = tempfile.mkdtemp(dir=self.tmp)
            with mock.patch.object(pictures, "threads", lambda: workers), \
                    self.assertLogs("opendmt3.cards", "INFO") as lines:
                saved = cards.import_from(game, data)
            files = {}
            for folder, _, names in os.walk(data):
                for name in names:
                    path = os.path.join(folder, name)
                    with open(path, "rb") as f:
                        files[os.path.relpath(path, data)] = f.read()
            shutil.rmtree(data)
            return saved, files, lines.output
        one, side = read(1), read(8)
        self.assertEqual(one[0], 60 - 3 + 3)
        self.assertEqual(one, side)
        self.assertEqual([line.split("icon ")[1].split(":")[0] for line in side[2]], ["3", "23", "43"])

    def test_the_tables_and_pictures_come_from_the_players_game_files(self):
        self.assertEqual(cards.import_from(self.game, self.data), 5)
        tables = cards.load(self.data)
        # Only what has a picture is offered; pattern 0 (none) always is.
        self.assertEqual(tables["icon"], [{"number": 0, "grade": ""}, {"number": 1, "grade": ""}])
        self.assertEqual([p["number"] for p in tables["plate"]], [32768, 32769])
        self.assertEqual(tables["pattern"], [{"number": 0, "grade": ""}, {"number": 7, "grade": "A"}])
        # The later archive's points, every rank's, the levels in order.
        self.assertEqual(tables["points"], {"1": [10, 10, 10, 9, 9, 9, 8, 8, 1], "2": [11, 10, 10, 10, 9, 9, 9, 8, 1]})
        self.assertEqual(tables["levels"], [12, 42])
        # Kept while the file stays the same, and shared read-only (services/files.py).
        self.assertIs(cards.load(self.data), tables)
        with self.assertRaises(TypeError):
            tables["icon"].append({"number": 6, "grade": ""})
        with open(cards.picture(self.data, "plate", 32769), "rb") as f:
            # The game's picture in the server's one form: its pixels, nothing else.
            self.assertEqual(f.read(), pictures.canonical(picture(32769), "plate"))
        self.assertIsNone(cards.picture(self.data, "icon", 6))
        self.assertIsNone(cards.picture(self.data, "../secret", 1))

    def test_a_damaged_patch_says_the_dj_cards_file_is_damaged(self):
        # A patch that is not as the game wrote it may hold newer tables: none are read from the family then.
        with open(os.path.join(self.game.root, "pack", "Script01.pak"), "wb") as f:
            f.write(b"not an archive")
        game = g.Game.find(self.tmp)
        with self.assertRaises(g.GameError) as caught:
            cards.import_from(game, self.data)
        self.assertEqual(caught.exception.key, "error.game.damaged.cards")

    def test_a_folder_without_the_tables_says_so(self):
        os.remove(os.path.join(self.game.root, "pack", "Script.pak"))
        with self.assertRaises(cards.CardError) as caught:
            cards.import_from(self.game, self.data)
        self.assertEqual(caught.exception.key, "error.card.tables")


class CardTest(unittest.TestCase):
    TABLES = {"icon": [{"number": 1}, {"number": 6}], "plate": [{"number": 32769}], "pattern": [{"number": 0}],
              "points": {"1": [10, 10, 10, 9, 9, 9, 8, 8, 1], "2": [11, 10, 10, 10, 9, 9, 9, 8, 1]},
              "levels": [12, 42, 92]}

    def test_the_level_is_the_first_that_holds_the_experience(self):
        self.assertEqual([cards.level(self.TABLES, e) for e in (0, 12, 13, 42, 92, 93, 10 ** 9)], [1, 1, 2, 2, 3, 3, 3])
        self.assertIsNone(cards.level({}, 100))

    def test_a_levels_bounds_and_the_share_of_the_way_to_the_next(self):
        # Level 1 holds 0 to 12, level 2 13 to 42, level 3 (the last) 43 and on.
        self.assertEqual([cards.bounds(self.TABLES, n) for n in (1, 2, 3)], [(0, 13), (13, 43), (43, None)])
        # Without the table or a level, nothing; a level past the table (read again with fewer rows) is its last.
        self.assertEqual(cards.bounds({}, 2), (None, None))
        self.assertEqual(cards.bounds(self.TABLES, None), (None, None))
        self.assertEqual(cards.bounds(self.TABLES, 7), (43, None))

        def card(exp):
            # A card's level fields as view() gives them for this much experience.
            number = cards.level(self.TABLES, exp)
            start, next_level = cards.bounds(self.TABLES, number)
            return {"exp": exp, "level": number, "level_start": start, "next_level": next_level}
        # Nothing at a level's start, rounded down on the way (never 100 before the next level), full at the last.
        self.assertEqual([cards.share(card(e)) for e in (0, 6, 12, 13, 42, 43, 10 ** 6)], [0, 46, 92, 0, 96, 100, 100])
        self.assertIsNone(cards.share({"exp": 5, "level": None, "level_start": None, "next_level": None}))
        # The card the pages and the API show carries both bounds (an admin's change of 20 on no plays: level 2).
        row = {"icon": 1, "plate": 32769, "pattern": 0, "comment": "", "skin": 0, "exp_extra": 20, "max_points": 0,
               "unlimited_points": 0}
        shown = cards.view(row, self.TABLES, [])
        self.assertEqual((shown["exp"], shown["level"], shown["level_start"], shown["next_level"]), (20, 2, 13, 43))
        self.assertEqual(cards.share(shown), 23)
        # Before the server read the game's tables: no level, no bounds.
        bare = cards.view(row, {}, [])
        self.assertEqual((bare["level"], bare["level_start"], bare["next_level"]), (None, None, None))

    def test_experience_adds_each_cleared_stage_by_its_pattern_and_its_rank(self):
        # Two S++ on pattern 2, an F on pattern 1, a pattern the table has no row for.
        self.assertEqual(cards.experience(self.TABLES, [(2, 0, 2), (1, 8, 1), (4, 0, 3)]), 11 * 2 + 1)
        # A play whose rank is not known counts as an A (the sixth of the nine).
        self.assertEqual(cards.experience(self.TABLES, [(2, None, 1)]), 9)
        self.assertEqual(cards.experience({}, [(1, 0, 1)]), 0)
        # A table an older openDMT3 read has one number a pattern: every rank counts it.
        older = dict(self.TABLES, points={"1": 9, "2": 10})
        self.assertEqual(cards.experience(older, [(1, 0, 1), (2, 8, 2)]), 9 + 20)
        self.assertEqual([cards.by_rank(t) for t in (self.TABLES, older, {})], [True, False, True])

    def test_choices_must_be_in_the_tables_and_the_comment_fit(self):
        cards.check(self.TABLES, icon=6, plate=32769, pattern=0, comment="한글ABCDEFGHIJ")
        for bad in ({"icon": 7}, {"icon": "6"}, {"icon": True}, {"plate": 32768}, {"pattern": 7},
                    {"comment": "ABCDEFGHIJKLM"}, {"comment": "line\nbreak"}):
            with self.assertRaises(cards.CardError, msg=bad):
                cards.check(self.TABLES, **bad)
        # Before the tables are read, only the defaults.
        cards.check({}, icon=cards.ICON, plate=cards.PLATE, pattern=cards.PATTERN)
        with self.assertRaises(cards.CardError):
            cards.check({}, icon=6)


class ExperienceByAccountTest(unittest.TestCase):
    """cards.experience_by_account: every account's experience counted in the database, the same as experience()."""

    def test_every_accounts_experience_in_one_query_is_each_cards_own(self):
        import random
        import shutil
        import tempfile
        from opendmt3.server import db
        from opendmt3.server.services import accounts, records
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        connection = db.connect(os.path.join(folder, "server.sqlite"))
        self.addCleanup(connection.close)
        store = accounts.Accounts(connection)
        ids = [store.create("P%d" % n, "pass1234", "DJ%d" % n)["id"] for n in range(4)]
        tables = {"points": {"1": [10, 10, 10, 9, 9, 9, 8, 8, 1], "2": [11, 10, 10, 10, 9, 9, 9, 8, 1],
                             "4": [12, 12, 12, 11, 11, 10, 10, 9, 1]}, "levels": [12, 42, 92]}
        plays = records.Records(connection)
        rng = random.Random(5)
        for n in range(300):
            # STAR's and POP's stages at every rank, and CLUB's sets of one song and of four.
            if n % 5 == 4:
                stages = [(1 + k, rng.randint(1, 4), rng.randint(200000, 300000)) for k in range(rng.choice((1, 4)))]
                mode, record = 2, results.club_set(rng.randint(1, 9), stages, 100)
            else:
                mode = n % 2
                record = results.stage(mode, rng.randint(1, 5), rng.randint(1, 4), rng.randint(200000, 300000),
                                       (rng.randint(0, 60), 5, 20, 40, rng.randint(50, 900)), 90)
            plays.add(rng.choice(ids[:3]), "198.51.100.7", mode, record, at=1000 + n)
        counted = cards.experience_by_account(connection, tables)
        each = {a: cards.experience(tables, plays.cleared(a)) for a in ids[:3]}
        self.assertEqual(counted, each)
        self.assertTrue(all(counted[a] > 300 for a in ids[:3]), counted)
        # The fourth account has no play: no entry. Without the points table: nothing for anyone.
        self.assertNotIn(ids[3], counted)
        self.assertEqual(cards.experience_by_account(connection, {}), {})

    def test_a_club_set_counts_each_stages_pattern_with_the_sets_rank(self):
        # As the game counts it: the stages' patterns by the whole set's rank, a set of one long song as four stages.
        import shutil
        import tempfile
        from opendmt3.server import db
        from opendmt3.server.services import accounts, records
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        connection = db.connect(os.path.join(folder, "server.sqlite"))
        self.addCleanup(connection.close)
        player = accounts.Accounts(connection).create("NOVA", "pass1234", "NOVA")["id"]
        tables = {"points": {"1": [10] + [1] * 8, "2": [11] + [1] * 8}, "levels": [42]}
        plays = records.Records(connection)
        plays.add(player, "x", 2, results.club_set(8, [(1, 1, 299000), (2, 2, 299000), (3, 1, 299000), (4, 2, 299000)],
                                                   90))
        self.assertEqual(cards.experience(tables, plays.cleared(player)), 10 + 11 + 10 + 11)
        # Such a song's score is four stages' too.
        plays.add(player, "x", 2, results.club_set(9, [(5, 2, 1196000)], 90))
        self.assertEqual(cards.experience(tables, plays.cleared(player)), 42 + 4 * 11)


if __name__ == "__main__":
    unittest.main()
