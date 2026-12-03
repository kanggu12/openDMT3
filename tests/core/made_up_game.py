"""A made-up game folder with every family of the game's files a server reads, in layers as the game keeps them, for
the tests of the layers (test_layers.py) and of the song list (tests/server/test_songlist.py, test_sources.py):
archives written with a random table (FolderCase), tables shaped like the game's, PNG pictures drawn here. Nothing in
it is the game's.

The song list is in the base and in two patches, the newest of which (patch 01) has one song more; the base's stage
list offers all three songs; one song's jacket is only in a patch; a newer experience table is in a patch of the
script family; a patch of the script family is another build's (written with another table, so this reader cannot
open it). No file of a whole game folder is one: that patch is for the reader's refusal, never called damaged.
"""

import io
import os
import random

from opendmt3.core import game as g
from opendmt3.core.formats import discsets, discstock, pak
from tests.core.test_setup import FolderCase

HEADER = "no\tname\tFullName\tGenre\tComposer\tStar_1\tStar_2\tStar_3\tStar_4\tPop_1\tPop_2\tPop_3\tPop_4\r\n"
# The songs each layer's list has: (number, internal name, title). The newest has a third song.
BASE_SONGS = ((1, "alpha", "Made-up Alpha"), (2, "beta", "Made-up Beta"))
OLDER_SONGS = ((1, "alpha", "Made-up Alpha (older)"),)
NEWEST_SONGS = BASE_SONGS + ((3, "gamma", "Made-up Gamma"),)
# The base's stage list (POP's first stage): it offers all three songs, gamma first (a song only the newest list has,
# as a stage list of the game may name one), none of their patterns hidden. A row of the song list that no table of
# the game's modes names is never offered, so the card would not count it.
STAGE_LIST = b"stage1,songname,SP,PT,Hid\r\n3,gamma,2,1,0\r\n1,alpha,2,1,0\r\n2,beta,1,1,0\r\n"


def song_list(rows):
    """A song list as the game keeps it (UTF-16, tab-separated, the columns the reader takes)."""
    lines = "".join("%d\t%s\t%s\tPop\tComposer %d\t2\t5\t9\t0\t3\t6\t10\t12\r\n" % (n, name, title, n)
                    for n, name, title in rows)
    return (HEADER + lines).encode("utf-16")


def png(width, height, colour=(200, 40, 120, 255)):
    """A real PNG of this size in one colour (Pillow), with a gamma chunk and some text that the server's one form
    drops; None without Pillow."""
    try:
        from PIL import Image
        from PIL.PngImagePlugin import PngInfo
    except ImportError:
        return None
    info = PngInfo()
    # Something that is not pixels: kept by the game's file, gone from the server's one form.
    info.add_text("made", "by a test")
    out = io.BytesIO()
    Image.new("RGBA", (width, height), colour).save(out, "PNG", pnginfo=info)
    return out.getvalue()


def strip(shade):
    """A note's sprite as the game keeps it, made up: two square frames side by side, the first of one shade, the second
    white; None without Pillow."""
    try:
        from PIL import Image
    except ImportError:
        return None
    picture = Image.new("RGBA", (32, 16), (255, 255, 255, 255))
    picture.paste((shade, 1, 2, 255), (0, 0, 16, 16))
    out = io.BytesIO()
    picture.save(out, "PNG")
    return out.getvalue()


def table(*lines):
    """A table as the game writes most of them: plain text, commas, Windows line ends."""
    return "".join(line + "\r\n" for line in lines).encode("ascii")


def unreadable(path, files, rng):
    """An archive written with another table than the folder's client holds, as another build of the game would write
    it: this reader cannot open it with the folder's table (pak.PakUnreadable)."""
    other = bytes(random.Random(99).randrange(256) for _ in range(256))
    template = pak.Header(0x01020304, 0, 2, 0, 0, 0x36, 1, 0)
    key_field = (0x2222).to_bytes(4, "little") + bytes(4)
    pak.write_pak(path, files, other, 0x3C, key_field, template, bytes(32),
                  seed_source=lambda n: rng.randrange(1 << 32).to_bytes(n, "little"))


class GameCase(FolderCase):
    """FolderCase with the song list's, the jackets' and the DJ cards' families, each in layers."""

    def setUp(self):
        super().setUp()
        self.pack = os.path.join(self.game.root, "pack")
        self.write_game()
        # Found again: the folder's file list changed after FolderCase found it.
        self.game = g.Game.find(self.tmp)
        self.data = os.path.join(self.tmp, "data")

    def write_game(self):
        pack = self.pack
        # The song list: the base, an older patch, and the newest patch the reader must take.
        self._pak(os.path.join(pack, "DiscInfo.pak"), {discstock.PATH: song_list(BASE_SONGS),
                                                      "Resource\\DiscInfo\\pop_stage_1.csv": STAGE_LIST})
        self._pak(os.path.join(pack, "DiscInfo00.pak"), {discstock.PATH: song_list(OLDER_SONGS)})
        self._pak(os.path.join(pack, "DiscInfo01.pak"), {discstock.PATH: song_list(NEWEST_SONGS)})
        # Jackets: the first two songs' in the base (at the game's size), the third's only in a patch.
        self._pak(os.path.join(pack, "DiscImg.pak"), {
            "Resource\\DiscImg\\alpha_0.png": png(256, 256), "Resource\\DiscImg\\beta_0.png": png(256, 256, (9, 9, 200, 255))})
        self._pak(os.path.join(pack, "DiscImg00.pak"), {"Resource\\DiscImg\\gamma_0.png": png(256, 256, (9, 200, 9, 255))})
        levels = "이름\t표시숫자\t경험치\tBackImage\tNumberImage\r\nDJ Lv.2\t2\t42\t0.png\tn.png\r\nDJ Lv.1\t1\t12\t0.png\tn.png\r\n"
        self._pak(os.path.join(pack, "Script.pak"), {
            "Resource\\Script\\Uidata\\icon.csv": table("Index,path,file,grade", "0,resource/icon/,nocard.png,-",
                                                        "1,resource/icon/,basic.png,", "6,resource/icon/,s001.png,S"),
            "Resource\\Script\\Uidata\\UserTitlePlate.csv": table(
                "Index,filePath,fileName,grade", "32768,Resource/emblem/plate\\,basic.png,",
                "32769,Resource\\emblem\\plate\\reward\\,1.png,"),
            "Resource\\Script\\Uidata\\UserTitlePattern.csv": table(
                "Index,filePath,fileName,grade", "7,resource/Emblem/pattern/,a01.png,A"),
            "Resource\\Script\\Item\\ResultExpPoint.csv": table("Level,S++,S+,S,A++,A+,A,B,C,F", "1,7,7,7,6,6,6,5,5,1"),
            "Resource\\Script\\Uidata\\expTitle.csv": b"\xff\xfe" + levels.encode("utf-16-le"),
        })
        # A newer experience table in a patch: the reader takes this one.
        self._pak(os.path.join(pack, "Script00.pak"), {
            "Resource\\Script\\Item\\ResultExpPoint.csv": table("Level,S++,S+,S,A++,A+,A,B,C,F", "1,10,10,10,9,9,9,8,8,1",
                                                                "2,11,10,10,10,9,9,9,8,1")})
        # A patch of another build (written with another table): this reader cannot open it with the folder's table.
        self.unreadable(os.path.join(pack, "Script01.pak"),
                        {"Resource\\Script\\Item\\ResultExpPoint.csv": table("Level,A", "1,99")})
        self._pak(os.path.join(pack, "Icon.pak"), {"Resource\\Icon\\nocard.png": png(104, 64, (1, 1, 1, 255)),
                                                   "Resource\\Icon\\basic.png": png(104, 64, (2, 2, 2, 255))})
        # (Kept: add_crews writes the archive again with the crews' pictures in it too.)
        self.emblem_files = {
            "Resource\\emblem\\plate\\basic.png": png(204, 64, (3, 3, 3, 255)),
            "Resource\\emblem\\plate\\reward\\1.png": png(204, 64, (4, 4, 4, 255)),
            "Resource\\emblem\\pattern\\a01.png": png(204, 64, (5, 5, 5, 255))}
        self._pak(os.path.join(pack, "emblem.pak"), self.emblem_files)

    def add_sets(self):
        """CLUB's DJ sets (their table in a later script patch, by its Korean header and its places) and their pictures,
        made up: three sets out of the select screen's order, the last of one song and without a picture. Found again
        after."""
        self._pak(os.path.join(self.pack, "Script02.pak"), {discsets.PATH: "".join(line + "\r\n" for line in (
            "번호,이름,숨김,순서,스테이지,제목,무작위", "7,setseven,0,2,4,SEVENTH set,0", "3,setthree,0,1,4,THIRD set,0",
            "9,setnine,1,3,1,,0")).encode("cp949")})
        self._pak(os.path.join(self.pack, "%s.pak" % discsets.PICTURE_FAMILY), {
            discsets.PICTURE_PATH % "setseven": png(566, 318, (7, 7, 7, 255)),
            discsets.PICTURE_PATH % "setthree": png(566, 318, (3, 3, 3, 255))})
        self.game = g.Game.find(self.tmp)

    def race_table(self):
        """The crews a client brings for CREW RACE, as its table has them (tabs, UTF-16), two made up."""
        head = ("GSN\tCREWID\tCREWNAME\tEMBLEM\tCREWPOINT\tLASTRANK\tBEFORELASTRANK\tUSERNICK\tUSERICON\tUSERTITLE\t"
                "USERTITLECOMMENT") + "".join("\t%s%d" % (name, i) for i in (1, 2, 3) for name in (
                    "MUSICNUM", "PATTERNNUM", "SPEED", "JUDG_MAX", "JUDG_COOL", "JUDG_GOOD", "JUDG_MISS", "JUDG_BREAK",
                    "RANDOMEFF", "FADEEFF", "BLINKEFF", "DIRECTEFF"))
        rows = [[41, 1, "Made Crew", 3 | 1 << 16, 12, 2, 5, "MADE DJ", 6, 0x8001 | 7 << 16, "HELLO"],
                [42, 2, "Other Crew", 1, 1, 1, 1, "OTHER", 1, 0x8001, ""]]
        stages = [7, 1, 1, 100, 20, 10, 5, 3, -1, -1, -1, -1, 8, 2, 2, 90, 8, 7, 6, 5, 1, -1, -1, 10,
                  9, 3, 1, 50, 4, 3, 2, 1, -1, -1, -1, -1]
        lines = [head] + ["\t".join(str(cell) for cell in row + stages) for row in rows]
        return "".join(line + "\r\n" for line in lines).encode("utf-16")

    def add_crews(self):
        """The crews' tables (in a later script patch) and pictures (in the emblems' archive, written again with them),
        all made up: emblem plates (0 the game's "no crew", 1 a basic one, an S and an A one) and patterns (0 none,
        1 a basic one, a B one whose picture is missing), and a crew point table of five modes. Found again after."""
        # The tables at the places the reader looks for them (cards.TABLES: their names are the reader's own).
        from opendmt3.server.services import cards
        self._pak(os.path.join(self.pack, "Script02.pak"), {
            cards.TABLES["crew_plate"]: table(
                "Index,FileName", "0,Made/Crew/none.png", "1,Made/Crew/Plate/basic_made.png",
                "2,Made/Crew/Plate/s_shield.png", "3,Made/Crew/Plate/a_ring.png"),
            cards.TABLES["crew_pattern"]: table(
                "Index,FileName,", "0,Made/Crew/empty.png", "1,Made/Crew/Pattern/basic_star.png",
                "5,Made/Crew/Pattern/b_wing.png"),
            cards.TABLES["crew_points"]: table(
                "MODE,WINBONUS,LOSEBONUS,CHALLENGEBONUS", "STAR,7,0,0", "POP,8,0,0", "CLUB,6,0,0", "CREW,11,9,3",
                "CREWCHALLENGE,10,0,0", "LATER,99,0,0"),
            cards.TABLES["races"]: self.race_table()})
        # The pictures beside the DJ cards' in their family's archive (a numbered patch of it is not one this made-up
        # client's table opens).
        self._pak(os.path.join(self.pack, "emblem.pak"), dict(self.emblem_files, **{
            "Made\\Crew\\none.png": png(80, 80, (1, 1, 1, 255)),
            "Made\\Crew\\Plate\\basic_made.png": png(96, 96, (10, 10, 10, 255)),
            "Made\\Crew\\Plate\\s_shield.png": png(96, 96, (20, 20, 20, 255)),
            "Made\\Crew\\Plate\\a_ring.png": png(96, 96, (30, 30, 30, 255)),
            "Made\\Crew\\empty.png": png(4, 4, (0, 0, 0, 0)),
            "Made\\Crew\\Pattern\\basic_star.png": png(96, 96, (40, 40, 40, 255))}))
        self.game = g.Game.find(self.tmp)

    def add_missions(self):
        """The mission sets' pictures, all made up: their table (in a later script patch) names five, the third not there, the
        fourth no picture and the last an update's, which not every client has. Found again after."""
        from PIL import Image

        from opendmt3.server.services import cards

        def jpeg(colour):
            out = io.BytesIO()
            Image.new("RGB", (1280, 720), colour).save(out, "JPEG", quality=95)
            return out.getvalue()
        self._pak(os.path.join(self.pack, "Script02.pak"), {cards.TABLES[cards.MISSION]: table(
            "Index,name,path", "1,one,Resource/Mission/one.jpg", "2,two,Resource/Mission/two.jpg",
            "3,three,Resource/Mission/three.jpg", "4,four,Resource/Mission/four.jpg", "11,late,Resource/Mission/one.jpg")})
        self._pak(os.path.join(self.pack, "%s.pak" % cards.MISSIONS), {
            "Resource\\Mission\\one.jpg": jpeg((200, 40, 40)), "Resource\\Mission\\two.jpg": jpeg((40, 200, 40)),
            "Resource\\Mission\\four.jpg": b"no picture"})
        self.game = g.Game.find(self.tmp)

    def skins(self):
        """The files of four note skins, all made up, each folder with the same sprites (a strip of two square frames
        each, the second white) and one more the client never opens, named by its mode in the first skin alone; the
        third skin has a sprite fewer for POP, so the list ends before it."""
        from opendmt3.server.services import cards
        star, pop, bomb = cards.SKIN_FOLDERS
        files = {}
        for number in range(4):
            for mode, folder in (("star", star), ("pop", pop)):
                for at, name in enumerate(cards.SKIN_NOTES + ("line.png",)):
                    if (number, mode, name) != (2, "pop", "line.png"):
                        files[(folder % number) + name] = strip(40 * number + at)
                files[(folder % number) + "%s_%s.png" % (cards.SKIN_UNUSED, "a" if number else mode)] = png(8, 8)
            for frame in range(3):
                files[bomb % number + cards.SKIN_EFFECT + "max_%02d.png" % frame] = png(32, 32, (9, frame, number, 255))
        # The paths start as the game writes them (the reader looks for that start; the rest in any letter case).
        return {"R" + name[1:]: data for name, data in files.items()}

    def add_skins(self, files=None):
        """The note skins (or `files`) in their family's archive. Found again after."""
        from opendmt3.server.services import cards
        self._pak(os.path.join(self.pack, "%s.pak" % cards.SKINS), self.skins() if files is None else files)
        self.game = g.Game.find(self.tmp)

    def unreadable(self, path, files):
        unreadable(path, files, self.rng)

    def cut(self, name, keep):
        """Cut one of the game's files short, keeping its first `keep` bytes (a half-copied file)."""
        path = os.path.join(self.pack, name)
        with open(path, "rb") as f:
            data = f.read()
        with open(path, "wb") as f:
            f.write(data[:keep] if keep >= 0 else data[:len(data) + keep])
