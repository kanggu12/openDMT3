"""The DJ card: what the game shows for a player beside their name, and the choices a player has for it.

The game draws the card from the player's details (0x65): a level, an icon, a title plate with a pattern drawn over
it, and a one-line comment over the plate; and it draws the notes in the skin the details name. The pictures, and the
tables that number them, are in the player's own game files. Whoever runs the server reads them from there with the song
list (catalog.py): the tables go in cards.json and the pictures, small as they are, in cards/<kind>/<number>.png, so the
site can offer them. Nothing of it ships with openDMT3; without it, every card keeps the defaults below.

The level comes from experience, which the game turns into a level with its own table (expTitle). The server adds
experience up from the stages a player cleared, as the game does at a session's end: by its table of points per pattern
and rank (ResultExpPoint).
"""

import contextlib
import json
import logging
import os

from opendmt3.core import game as g
from opendmt3.core.errors import Worded
from opendmt3.core.formats import pak as P
from opendmt3.server import grades
from opendmt3.server.services import files, pictures

log = logging.getLogger("opendmt3.cards")

FILE = "cards.json"
FOLDER = "cards"
KINDS = ("icon", "plate", "pattern")
# The note skins: how the game draws a player's notes and their judgements. No table numbers them: each is a folder of
# the game's files, with the notes' own sprites. Offered when the game's files have them.
SKIN = "skin"
# What a player chooses for their card.
CHOICES = KINDS + (SKIN,)
# A crew's emblem (services/crews.py): a plate with a pattern drawn over it, as the DJ card's title, from tables and
# pictures of their own in the same files. Kept beside the DJ cards' (cards.json, cards/<kind>/), offered only when the
# game's files have them.
CREW_KINDS = ("crew_plate", "crew_pattern")
# The pictures the game has for a set of CREW CHALLENGE's missions (services/missions.py), each numbered for both the small
# one of the list and the large one beside it: the large one is kept. Offered when the game's files have them.
MISSION = "mission"
# How many of them every client data has, from 1 on: the ones openDMT3 reads (services/missions.py: PICTURES).
MISSION_PICTURES = 10
# Every kind of picture the server keeps and serves.
PICTURE_KINDS = CHOICES + CREW_KINDS + (MISSION,)
# A new crew's emblem: the basic plate and the basic pattern of the game's tables. Plate 0 is the game's "no crew"
# picture, never a crew's choice; pattern 0 is none (the plate alone).
CREW_PLATE, CREW_PATTERN = 1, 1

# A new card (each value seen on the game's screen): the basic DJ icon, the Platinum Crew plate, no pattern.
ICON, PLATE, PATTERN = 1, 0x8001, 0
NOTES = 0                   # the first note skin, the game's own for a guest
COMMENT_MAX = 12            # the game sizes the comment's letters for 1 to 12 characters (UserTitleCommentSize)
RANK = grades.NAMES.index("A")  # the rank a play counts as when its own is not known (a play its bytes do not tell)

# The tables, in the game's script files (the newest of the base and its patches that has each one).
TABLES = {
    "icon": "Resource\\Script\\Uidata\\icon.csv",
    "plate": "Resource\\Script\\Uidata\\UserTitlePlate.csv",
    "pattern": "Resource\\Script\\Uidata\\UserTitlePattern.csv",
    "points": "Resource\\Script\\Item\\ResultExpPoint.csv",
    "levels": "Resource\\Script\\Uidata\\expTitle.csv",
    # The crews' (optional: a client without them still has its DJ cards): the emblems' plates and patterns, and the
    # crew points a session earns by its mode.
    "crew_plate": "Resource\\Script\\Uidata\\crewEmblemPlate.csv",
    "crew_pattern": "Resource\\Script\\Uidata\\crewEmblemPattern.csv",
    "crew_points": "Resource\\Script\\Item\\ResultCrewPoint.csv",
    # And the crews the game itself brings for CREW RACE (services/races.py).
    "races": "Resource\\Script\\DefaultMission\\DefaultMission.csv",
    # And the pictures of the mission sets.
    MISSION: "Resource\\Script\\Uidata\\MissionPackEyeCatch.csv",
}
# The tables a reading may go without (the crews' and the missions'); the others it needs.
OPTIONAL_TABLES = ("crew_plate", "crew_pattern", "crew_points", "races", MISSION)
# The family of the game's files each kind's pictures are in.
PICTURES = {"icon": "Icon", "plate": "emblem", "pattern": "emblem", "crew_plate": "emblem", "crew_pattern": "emblem"}
# The note skins' family and their folders: the notes of STAR and of POP, and the judgements' effects, by the skin's
# number; and what a skin's picture is made of (pictures.skin): the first frame of its note, its long note and its repeat
# note, and one frame of its MAX.
SKINS = "MainGame"
SKIN_FOLDERS = ("resource\\maingame\\note\\star\\%d\\", "resource\\maingame\\note\\pop\\%d\\",
                "resource\\maingame\\coolbomb\\%d\\")
SKIN_NOTES = ("note_basic.png", "longnote.png", "noterepeat.png")
SKIN_EFFECT, SKIN_EFFECT_FRAME = "max\\", 8
SKIN_UNUSED = "repeat_num"  # files in those folders the client never opens (two skins have other ones)
SKINS_MOST = 100            # far past the game's thirteen: where the look for the next one stops
# The family of the mission sets' pictures (1280 x 720, as JPEG).
MISSIONS = "eyecatch"
# The game's modes in the order the client reads the crew points' rows (STAR first): a row each, its bonus for a win,
# a loss and a challenge.
CREW_POINT_MODES = 5
# The crews the game itself brings for CREW RACE: 11 columns of the crew and its DJ, then 12 for each of three stages.
RACE_STAGES, RACE_COLUMNS = 3, 11 + 12 * 3
# The grades a crew emblem's picture is named with (its table has no grade column), as the DJ cards' tables name them.
CREW_GRADES = {"s": "S", "a": "A", "b": "B", "c": "C", "d": "D"}


class CardError(Worded, ValueError):
    """A choice the game's tables do not have, worded for the player who made it (errors.py)."""


# ------------------------------------------------------------------------------------------- reading

def _text(raw):
    """A table's text: UTF-16 when it starts with a byte-order mark, the game's Korean code page otherwise."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    return raw.decode("cp949", "replace")


def _rows(raw):
    """The table's rows as lists of cells (tabs or commas, whichever the header uses), header first."""
    lines = [line for line in _text(raw).splitlines() if line.strip()]
    separator = "\t" if lines and "\t" in lines[0] else ","
    return [[cell.strip() for cell in line.split(separator)] for line in lines]


def _pictures_table(raw):
    """{number: (archive path, grade)} from icon.csv or UserTitlePlate/Pattern.csv (Index, path, file, grade)."""
    found = {}
    for row in _rows(raw)[1:]:
        if len(row) < 3 or not row[0].isdigit():
            continue
        # The folder and the name join into the archive's path; the tables mix both slashes.
        folder = row[1].replace("/", "\\").rstrip("\\")
        found[int(row[0])] = (folder + "\\" + row[2], row[3] if len(row) > 3 else "")
    return found


def _crew_pictures_table(raw):
    """{number: (archive path, grade)} from a crew emblem table (Index, the picture's path): its grade is the one its
    picture's name gives (the part before the first underscore: S, A, B, C or D; the basic ones and the game's own
    have none)."""
    found = {}
    for row in _rows(raw)[1:]:
        if len(row) < 2 or not row[0].isdigit() or not row[1]:
            continue
        # The tables write the path with forward slashes; the archive's are the other way.
        path = row[1].replace("/", "\\")
        name = path.rsplit("\\", 1)[-1]
        found[int(row[0])] = (path, CREW_GRADES.get(name.split("_", 1)[0].lower(), "") if "_" in name else "")
    return found


def _mission_table(raw):
    """{number: the picture's path} from the mission sets' table (Index, name, path), of the pictures every client has."""
    return {int(row[0]): row[2].replace("/", "\\") for row in _rows(raw)[1:]
            if len(row) > 2 and row[0].isdigit() and 0 < int(row[0]) <= MISSION_PICTURES and row[2]}


def _crew_points(raw):
    """The crew points a session earns by mode, from the game's table (MODE, WINBONUS, LOSEBONUS, CHALLENGEBONUS): its
    first CREW_POINT_MODES rows in order, as the client reads them (mode 0 first), each [win, loss, challenge]."""
    rows = [row for row in _rows(raw)[1:] if len(row) >= 4]
    out = []
    for row in rows[:CREW_POINT_MODES]:
        out.append([int(row[1]), int(row[2]), int(row[3])])
    return out


def _races(raw):
    """The crews the game itself brings for CREW RACE, from its table (GSN, CREWID, CREWNAME, EMBLEM, CREWPOINT, LASTRANK,
    BEFORELASTRANK, then the DJ's name, icon, title and comment, then 12 columns a stage: the song, the pattern, the speed,
    how many notes were MAX, COOL, GOOD, MISS and BREAK, and the four effects), as messages.crew_race takes them."""
    out = []
    for row in _rows(raw)[1:]:
        if len(row) < RACE_COLUMNS:
            continue
        stages = []
        for i in range(RACE_STAGES):
            song, pattern, speed, *rest = (int(cell) for cell in row[11 + 12 * i:23 + 12 * i])
            judged, effects = rest[:5], rest[5:]
            # In the game's own order (none, BREAK, MISS, GOOD, COOL, MAX, MAX during a fever), as a play's are kept.
            stages.append({"song": song, "pattern": pattern, "speed": speed, "counts": [0] + judged[::-1] + [0],
                           "effects": effects})
        emblem_number, card_title = int(row[3]), int(row[9])
        out.append({"number": int(row[0]), "crew": row[2], "plate": emblem_number & 0xFFFF, "pattern": emblem_number >> 16,
                    "points": int(row[4]), "place": int(row[5]), "before": int(row[6]), "dj": row[7], "icon": int(row[8]),
                    "title": card_title, "comment": row[10], "stages": stages})
    return out


def _points(raw):
    """{pattern number: the experience of a stage cleared on it, rank by rank (grades.NAMES' order)} from
    ResultExpPoint.csv (Level, S++, ..., F): the game's own column "Level" is looked up with the pattern's number."""
    rows = _rows(raw)
    columns = [rows[0].index(name) for name in grades.NAMES]
    return {int(row[0]): [int(row[at]) for at in columns] for row in rows[1:]
            if row and row[0].isdigit() and len(row) > max(columns)}


def _levels(raw):
    """The experience each level holds up to, in level order, from expTitle.csv (name, number, experience, ...)."""
    rows = _rows(raw)[1:]
    return [int(row[2]) for row in sorted((r for r in rows if len(r) > 2 and r[1].isdigit()), key=lambda r: int(r[1]))]


def _damaged():
    """The DJ cards' files damaged or cut short (one of the family's files, or a table or picture in one), as one
    plain line with the thing to do."""
    return g.GameError("The file with the DJ cards is damaged. Copy the client data again, or unpack the archive again.",
                       "error.game.damaged.cards")


def _layers(game, family):
    """A family of the game's files (game.Layers); CardError when the folder has none of it."""
    try:
        return game.layers(family)
    except FileNotFoundError:
        raise CardError("the game's files have no DJ cards", "error.card.tables") from None


def _read_tables(game):
    """Each table's bytes from the newest of the script files that has it (a patch replaces the base's), as the client
    reads them; a patch this reader cannot open (another build's) is left out. GameError (damaged) when one of
    them is damaged or cut short: a newer table in it would be read as an older one."""
    with _layers(game, "Script") as layers:
        if layers.damaged:
            raise _damaged()
        found = {}
        for key, name in TABLES.items():
            try:
                data = layers.read(name)
            except P.PakError:
                # The table's own bytes are cut short or not the game's.
                raise _damaged() from None
            if data is not None:
                found[key] = data
    return found


def _tables(game):
    """The tables parsed: ({kind: the pictures' table}, the experience points, the levels, what is kept of the crews'
    tables as it is: {"crew_points", "races"}, the mission sets' pictures). The crew emblems' kinds, the crews' and the
    missions' are there only when the game's files have their tables. CardError when one of the DJ cards' tables is not
    there, GameError (damaged) when one is not shaped as the game's (a column missing, a number that is none)."""
    raw = _read_tables(game)
    if not all(key in raw for key in TABLES if key not in OPTIONAL_TABLES):
        raise CardError("the game's files have no DJ cards", "error.card.tables")
    try:
        found = {kind: _pictures_table(raw[kind]) for kind in KINDS}
        for kind in CREW_KINDS:
            if kind in raw:
                found[kind] = _crew_pictures_table(raw[kind])
        crews = {key: read(raw[key]) for key, read in (("crew_points", _crew_points), ("races", _races)) if key in raw}
        return found, _points(raw["points"]), _levels(raw["levels"]), crews, _mission_table(raw.get(MISSION, b""))
    except (ValueError, IndexError, UnicodeError):
        # The table is there but not as the game writes it: half-written, or not the game's.
        raise _damaged() from None


def _each_picture(game, tables):
    """(kind, number, grade, picture bytes) for each number the tables name and the game's files have a picture for,
    kind by kind in KINDS' order, numbers in order. Each picture from the newest file that has it."""
    for kind in KINDS + CREW_KINDS:
        if kind not in tables:
            # A crew emblem kind the game's files have no table for.
            continue
        with _layers(game, PICTURES[kind]) as layers:
            if layers.damaged:
                # A damaged file may hold newer pictures: none is offered from a family that has one.
                raise _damaged()
            for number, (path, grade) in sorted(tables[kind].items()):
                found = layers.find(path)
                if found is None:
                    # A number without a picture (some plates have none) is not offered: the game shows nothing.
                    continue
                archive, entry = found
                try:
                    data = archive.read(entry)
                except P.PakError:
                    raise _damaged() from None
                yield kind, number, grade, data


def _each_skin(game):
    """(number, the pictures its own is made of) for each note skin of the game's files, from 0 on. A skin is there when
    its folders have every file the first one's notes have, for STAR and for POP, and its judgements' effects: the game
    stops when it loads one that has not. None when the game's files have none of this (another build's), or when they
    cannot be read: the DJ cards are offered all the same."""
    try:
        layers = game.layers(SKINS)
    except FileNotFoundError:
        return
    except (OSError, g.GameError) as e:
        log.warning("the note skins are left out: %s", e)
        return
    with layers:
        if layers.damaged:
            log.warning("the note skins are left out: %s", "; ".join(sorted(layers.damaged.values())))
            return
        files_of = {}
        for name in layers.names():
            folder, _, file_name = name.lower().rpartition("\\")
            files_of.setdefault(folder + "\\", set()).add(file_name)
        star, pop, bomb = SKIN_FOLDERS
        # What the client opens for a skin, by the first one's folders.
        wanted = {folder: {n for n in files_of.get(folder % 0, ()) if not n.startswith(SKIN_UNUSED)}
                  for folder in (star, pop)}
        if not wanted[star] or not wanted[pop]:
            return
        for number in range(SKINS_MOST):
            effects = sorted(n for n in files_of.get(bomb % number + SKIN_EFFECT, ()) if n.endswith(".png"))
            if not effects or any(not wanted[folder] <= files_of.get(folder % number, set()) for folder in (star, pop)):
                # The folders are numbered one after another: the first that is not whole ends them.
                return
            names = [star % number + name for name in SKIN_NOTES]
            names.append(bomb % number + SKIN_EFFECT + effects[min(SKIN_EFFECT_FRAME, len(effects) - 1)])
            try:
                parts = [layers.read(name) for name in names]
            except P.PakError as e:
                log.warning("the note skins from %d on are left out: %s", number, e)
                return
            yield number, parts


def _each_mission(game, table):
    """(number, picture bytes) for each picture of the mission sets the game's files have. None when they cannot be read:
    the DJ cards are offered all the same."""
    try:
        layers = game.layers(MISSIONS)
    except FileNotFoundError:
        return
    except (OSError, g.GameError) as e:
        log.warning("the mission sets' pictures are left out: %s", e)
        return
    with layers:
        if layers.damaged:
            log.warning("the mission sets' pictures are left out: %s", "; ".join(sorted(layers.damaged.values())))
            return
        for number, path in sorted(table.items()):
            try:
                data = layers.read(path)
            except P.PakError as e:
                log.warning("the mission sets' picture %d is left out: %s", number, e)
                continue
            if data is not None:
                yield number, data


def survey(game):
    """{kind: how many pictures import_from would offer} without saving anything (./dmt3 setup's live check);
    CardError when the tables are missing, OSError when the game's files cannot be opened, GameError when one that
    holds them is damaged."""
    tables = _tables(game)[0]
    names = {}
    # Each family opened once (the plates and the patterns share one): opening walks every entry, slow on a network
    # or a Windows drive.
    for family in sorted(set(PICTURES.values())):
        with _layers(game, family) as layers:
            if layers.damaged:
                raise _damaged()
            names[family] = layers.names()
    counts = {kind: sum(path.lower() in names[PICTURES[kind]] for path, _ in tables[kind].values()) for kind in KINDS}
    # A pattern of 0 is "none", offered even without a picture, as import_from offers it.
    if 0 not in tables["pattern"]:
        counts["pattern"] += 1
    return counts


def import_from(game, data_dir):
    """Read the card tables and pictures from a game folder into data_dir; returns how many pictures were saved.

    Each picture is kept in the server's one form (pictures.canonical) when Pillow is there, so a song list taken in
    later gives the same bytes; one that does not decode, or is larger than a DJ card's picture may be, is not
    offered. Without Pillow the game's own bytes are kept."""
    tables, points, levels, crews, missions = _tables(game)
    keep = pictures.available()
    # The kinds this reading offers: the DJ cards' always, the others when the game's files have them.
    kinds = [kind for kind in PICTURE_KINDS if kind in tables or kind in (SKIN, MISSION)]
    saved, offered = 0, {kind: [] for kind in kinds}
    for kind in kinds:
        os.makedirs(os.path.join(data_dir, FOLDER, kind), exist_ok=True)
    # Each picture tagged with what it is, its kind riding along with its bytes to its thread.
    def read_all():
        for kind, number, grade, data in _each_picture(game, tables):
            yield (kind, number, grade), (kind, data)
        # A skin's picture is drawn from its sprites, a mission set's made smaller: only with Pillow.
        for number, parts in _each_skin(game) if keep else ():
            yield (SKIN, number, ""), (SKIN, parts)
        for number, data in _each_mission(game, missions) if keep else ():
            yield (MISSION, number, ""), (MISSION, data)

    def kept(item):
        # In the one form on a picture thread (pictures.in_order); the game's own bytes without Pillow.
        kind, data = item
        if kind == SKIN:
            data = pictures.skin(data)
        if kind == MISSION:
            return pictures.canonical(data, kind, shrink=True, formats=("JPEG", "PNG"))
        return pictures.canonical(data, kind) if keep else data
    # Converted side by side, each handed back in the tables' order: the same files and the same tables as one after
    # another (closing: no picture thread outlives the reading, whatever stops it).
    with contextlib.closing(pictures.in_order(read_all(), kept, None if keep else 1)) as converted:
        for (kind, number, grade), data in converted:
            if isinstance(data, pictures.PictureError):
                # Not offered, as a number without a picture is not: the game would show nothing for it either.
                log.info("left out %s %d: its picture cannot be kept", kind, number)
                continue
            if kind == "crew_plate" and number == 0:
                # The game's "no crew" plate: never a crew's emblem.
                continue
            target = os.path.join(data_dir, FOLDER, kind, "%d.png" % number)
            # Never through a link left at the name (files.open_new).
            with files.open_new(target + ".new") as f:
                f.write(data)
            files.swap(target + ".new", target)
            offered[kind].append({"number": number, "grade": grade if grade not in ("-",) else ""})
            saved += 1
    # A pattern of 0 is "none", always there (its picture is an empty one); a crew emblem's pattern 0 the same.
    for kind in ("pattern", "crew_pattern"):
        if kind in offered and not any(p["number"] == 0 for p in offered[kind]):
            offered[kind].insert(0, {"number": 0, "grade": ""})
    # The DJ cards' tables in their order, then the note skins, the crews' and the missions' after them when there are any
    # (songlist.py rebuilds them in this order, so a song list taken gives the same file).
    data = dict({kind: offered[kind] for kind in KINDS}, points={str(k): v for k, v in points.items()},
                levels=levels)
    if offered[SKIN]:
        data[SKIN] = offered[SKIN]
    for kind in CREW_KINDS:
        if kind in offered:
            data[kind] = offered[kind]
    data.update(crews)
    if offered[MISSION]:
        data[MISSION] = offered[MISSION]
    tmp = os.path.join(data_dir, FILE + ".new")
    with files.open_new(tmp, text=True) as f:
        json.dump(data, f)
    files.swap(tmp, os.path.join(data_dir, FILE))
    return saved


def load(data_dir):
    """The saved tables, or {} before any were read. Read once and kept while the file stays the same (files.py):
    the answer is shared, so it cannot be changed (dict() of it can)."""
    return files.load(os.path.join(data_dir, FILE), missing=files.FrozenDict())


def by_rank(tables):
    """Whether the tables have each rank's experience (an older reading has one number a pattern)."""
    return all(not isinstance(row, (int, float)) for row in (tables.get("points") or {}).values())


def picture(data_dir, kind, number):
    """A saved picture's path (a DJ card's, a crew emblem's or a mission set's), or None."""
    if kind not in PICTURE_KINDS:
        return None
    path = os.path.join(data_dir, FOLDER, kind, "%d.png" % int(number))
    return path if os.path.isfile(path) else None


# ------------------------------------------------------------------------------------------- the card

def title(plate, pattern):
    """The game's one number for the plate and the pattern over it: the pattern high, the plate low."""
    return (int(pattern) << 16) | int(plate)


def level(tables, exp):
    """The level the game shows for this much experience (the first level that holds it), or None without tables."""
    for number, top in enumerate(tables.get("levels") or [], start=1):
        if exp <= top:
            return number
    return len(tables["levels"]) if tables.get("levels") else None


def bounds(tables, number):
    """Where level `number` starts and where the next one starts, in experience, by the game's table of levels: (start,
    next), next None at the last level; (None, None) without the table or a level. A level holds up to its row's
    experience (level()), so the next one starts just past it."""
    tops = tables.get("levels") or []
    if not tops or not number:
        return None, None
    # A level past the table (a table read again with fewer rows) is its last one, as level() would give it.
    number = min(int(number), len(tops))
    # Level 1 starts at nothing; every other one just past the top of the one before it (players.level_start).
    start = 0 if number == 1 else tops[number - 2] + 1
    # The last level has no next one: the gauge stays full there.
    return start, (tops[number - 1] + 1 if number < len(tops) else None)


def share(card):
    """How far a card's experience has come through its level (a card as view() gives it), in whole per cent: 0 to 99
    on the way (never 100 before the next level is reached), 100 at the last level; None without a level (the server
    has not read the game's table)."""
    if not card.get("level") or card.get("level_start") is None:
        return None
    if card.get("next_level") is None:
        # The last level: the gauge is full.
        return 100
    span = card["next_level"] - card["level_start"]
    if span <= 0:
        # A table that repeats a top (not the game's): nothing to show of the way.
        return 0
    # Rounded down, so 99.9 % says 99 and the gauge fills only when the level is reached.
    return max(0, min(99, (card["exp"] - card["level_start"]) * 100 // span))


def experience(tables, cleared):
    """The experience the stages cleared earned, by the game's table: rows of (pattern, rank, how many times), as
    records.cleared gives them. The game looks a stage up by its pattern's number (1 to 4), never by its level, and by
    the rank the session showed; a play whose rank is not known (None) counts as an A, and so does every rank with a
    table read by an older openDMT3, which kept the A's column alone."""
    points = {int(k): v for k, v in (tables.get("points") or {}).items()}
    total = 0
    for pattern, rank, times in cleared:
        row = points.get(pattern, 0)
        if isinstance(row, list):
            place = RANK if rank is None else rank
            row = row[place] if place < len(row) else 0
        total += row * times
    return total


def experience_by_account(connection, tables):
    """experience() of every account's plays at once: {account id: experience}, an account without a play left out."""
    from opendmt3.server.services import records
    if not tables.get("points"):
        return {}
    return {account: experience(tables, rows)
            for account, rows in records.Records(connection).cleared_by_account().items()}


def numbers(tables, kind):
    """The numbers of one kind the game has pictures for (as read); empty before any tables were read."""
    return {item["number"] for item in tables.get(kind, [])}


def check(tables, icon=None, plate=None, pattern=None, comment=None, skin=None):
    """Refuse a choice the game has no picture for, or a comment it cannot show; values left as None are not checked.

    Before the tables are read only the defaults are taken: a number the game does not have may crash it."""
    def missing(kind, value, default):
        # A whole number the tables have a picture for (before any were read, only the default).
        return value is not None and (type(value) is not int or value not in (numbers(tables, kind) or {default}))
    if missing("icon", icon, ICON):
        raise CardError("there is no icon %s" % icon, "error.card.icon", number=icon)
    if missing("plate", plate, PLATE):
        raise CardError("there is no plate %s" % plate, "error.card.plate", number=plate)
    if missing("pattern", pattern, PATTERN):
        raise CardError("there is no plate pattern %s" % pattern, "error.card.pattern", number=pattern)
    if missing(SKIN, skin, NOTES):
        raise CardError("there is no note skin %s" % skin, "error.card.skin", number=skin)
    # Counted as the game stores it (UTF-16 places); only printable letters (no line breaks).
    if comment is not None and (len(comment.encode("utf-16-le")) // 2 > COMMENT_MAX or not comment.isprintable()):
        raise CardError("a comment is up to %d characters" % COMMENT_MAX, "error.card.comment", max=COMMENT_MAX)


def _kept(tables, kind, value, default):
    """The account's choice when the tables still have it, else the default (tables read again from other game
    files may lack a number chosen before; the game must never get a number it has no picture for)."""
    return value if value in (numbers(tables, kind) or {default}) else default


def counts(tables):
    """How many choices of each kind the saved tables offer, as a reading reports them: the DJ cards' kinds always,
    the others when the tables have them."""
    return {kind: len(tables.get(kind, [])) for kind in PICTURE_KINDS if kind in KINDS or kind in tables}


def check_emblem(tables, plate=None, pattern=None):
    """Refuse a crew emblem the game has no picture for; values left as None are not checked. Before the tables are
    read only the defaults are taken (the game is sent these numbers once crews show at the cabinet)."""
    def missing(kind, value, default):
        # A whole number the tables have a picture for (before any were read, only the default).
        return value is not None and (type(value) is not int or value not in (numbers(tables, kind) or {default}))
    if missing("crew_plate", plate, CREW_PLATE):
        raise CardError("there is no crew emblem plate %s" % plate, "error.crew.plate", number=plate)
    if missing("crew_pattern", pattern, CREW_PATTERN):
        raise CardError("there is no crew emblem pattern %s" % pattern, "error.crew.pattern", number=pattern)


def emblem_shown(plate, pattern, tables):
    """The plate and pattern a crew's emblem shows: its choices the tables still have, else the defaults."""
    return (_kept(tables, "crew_plate", plate, CREW_PLATE), _kept(tables, "crew_pattern", pattern, CREW_PATTERN))


def emblem(plate, pattern):
    """The game's one number for a crew emblem (0x65 at 114): the pattern high, the plate low, as the title's."""
    return title(plate, pattern)


def shown(row, tables):
    """The icon, plate and pattern an account's card shows: its choices the tables still have, else the defaults."""
    return (_kept(tables, "icon", row["icon"], ICON), _kept(tables, "plate", row["plate"], PLATE),
            _kept(tables, "pattern", row["pattern"], PATTERN))


def skin_shown(row, tables):
    """The note skin an account plays with: its choice while the tables have it (the game stops at a number it has no
    folder for), else the game's first."""
    return _kept(tables, SKIN, row["skin"], NOTES)


def of(row, tables, records, crew=None):
    """What the game's 0x65 needs for an account row: experience (the stages cleared's and the crew modes', with an admin's
    change: players.py), icon, title, comment, note skin, the MAX points the song select shows, the crew races won and the
    player's crew (as crews.Crews.shown gives it, None: in none), its emblem as the tables have it."""
    from opendmt3.server.services import players, races
    cleared = records.cleared(row["id"]) if records is not None else []
    icon, plate, pattern = shown(row, tables)
    return {"exp": players.experience(row, experience(tables, cleared)), "icon": icon,
            "title": title(plate, pattern), "comment": row["comment"], "points": players.points_shown(row),
            "skin": skin_shown(row, tables), "won": races.Races(records.db).won(row["id"]) if records is not None else 0,
            "crew": crew and {"id": crew["id"], "name": crew["name"], "points": crew["points"], "place": crew["place"],
                              "before": crew["before"],
                              "emblem": emblem(*emblem_shown(crew["plate"], crew["pattern"], tables))}}


def view(row, tables, cleared):
    """An account's card as the site, the API and the launcher show it: the choices shown, the comment, the
    experience and the level the game gives it, and whether the server has the pictures."""
    from opendmt3.server.services import players
    icon, plate, pattern = shown(row, tables)
    # What the game is sent: the stages cleared's experience with the admin's change on top (players.py).
    exp = players.experience(row, experience(tables, cleared))
    shown_level = level(tables, exp)
    # Where that level starts and where the next one does: the gauge of the way to the next level (share()).
    start, next_level = bounds(tables, shown_level)
    return {"icon": icon, "plate": plate, "pattern": pattern, "comment": row["comment"],
            "skin": skin_shown(row, tables), "exp": exp,
            "level": shown_level, "level_start": start, "next_level": next_level, "pictures": bool(tables.get("icon")),
            "max_points": players.points_shown(row)}
