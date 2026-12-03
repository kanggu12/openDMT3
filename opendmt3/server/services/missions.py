"""CREW CHALLENGE's missions: three stages of POP's charts with something to reach in them. The game is sent them when it comes
online (crew_messages.py), plays and judges them by itself, and sends a result for a mission that was cleared.

The sets come from three places: the starter sets and this week's, which the server makes from its song list
(mission_sets.py), and the sets an admin made here. An admin may hide any of them, the made ones included.

Every clear is kept with the mission's number and its title at that time, so it stays readable after the mission is gone. A
crew mission asks for a number of the crew to clear it in its week: once they did, every session of the crew's members earns
more MAX points until the week ends (CREW_BONUS a mission).
"""

import json
import time
import unicodedata

from opendmt3.core.errors import Worded
from opendmt3.server import crew_messages as cm
from opendmt3.server import db, grades, messages
from opendmt3.server.services import mission_sets as made
from opendmt3.server.services import cards, players
from opendmt3.server.services.records import changed

# What the game's boxes hold, in letters of English: a title on one line, and a set's words over two, which the game breaks at
# a space (a word longer than a line it leaves out, a third line it does not draw). One of Hangul is as wide as WIDE of them.
TITLE_MOST, LINE_MOST, LINES = 24, 50, 2
WIDE = 1.7
TITLE_WIDE, LINE_WIDE = int(TITLE_MOST / WIDE), int(LINE_MOST / WIDE)
# The crew missions the game's one page of them holds: past those it lists none.
CREW_LISTED = 5
# The game's pictures for a set (cards.MISSION). Every client data has these; an update's has two more, and a client without
# them closes when a mission of a set with such a number starts. Then the sets and the missions in each a server keeps at most.
PICTURES = range(1, cards.MISSION_PICTURES + 1)
SETS_MOST, MISSIONS_MOST = 50, 20
# What a mission may earn the first time and each time after: far enough below what a login may bring (players.EARNED_MOST,
# crews.MAX_EARNED_MOST) that the session's own points always fit beside it.
POINTS_MOST, CREW_POINTS_MOST = 2500, 100
# How many of a crew a crew mission may ask for, and how many needs it may have (the game draws them over three lines).
PEOPLE_MOST, CREW_NEEDS_MOST = 30, 3
# What each crew mission cleared by enough of a crew adds to its members' MAX points for the rest of the week, in per cent.
CREW_BONUS = 10
KINDS = (cm.CHALLENGE, cm.SPECIAL, cm.CREW_MISSION)
# The last moment a special set may end on: past it a date would have five digits for its year.
MOMENT_MOST = 1 << 33
# Where the numbers of the sets and missions an admin makes are counted from (Missions._number): 2026 began then.
NUMBERS_FROM = 1_767_225_600
# The last number this process gave in each table (Missions._number, inside a write transaction: one at a time).
_given = {}


class MissionError(Worded, ValueError):
    """A set or a mission the rules refuse, worded for whoever asked (errors.py)."""


def _width(text):
    """How wide the game draws a text, in letters of English."""
    return sum(WIDE if unicodedata.east_asian_width(letter) in "WF" else 1 for letter in text)


def _title(value):
    """A title as it is kept, its ends trimmed; MissionError for one the game's box does not hold."""
    title = " ".join(value.split()) if isinstance(value, str) else ""
    if not title or not title.isprintable() or _width(title) > TITLE_MOST:
        raise MissionError("a title is one line of at most %d letters, or %d of Hangul" % (TITLE_MOST, TITLE_WIDE),
                           "error.mission.title", max=TITLE_MOST, wide=TITLE_WIDE)
    return title


def _words(value):
    """A set's words as they are kept, on one line (a line's end is no letter to the game); MissionError for words it does not
    show whole."""
    words = value.split() if isinstance(value, str) else [] if value is None else None
    lines, room = 1, LINE_MOST
    for word in words or ():
        width = _width(word)
        if width > room and room < LINE_MOST:
            lines, room = lines + 1, LINE_MOST
        # A word wider than a line is never drawn.
        lines, room = lines if width <= LINE_MOST else LINES + 1, room - width - 1
    if words is None or lines > LINES or not " ".join(words).isprintable():
        raise MissionError("the game shows %d lines of words, each at most %d letters or %d of Hangul, broken at a space"
                           % (LINES, LINE_MOST, LINE_WIDE), "error.mission.words", lines=LINES, max=LINE_MOST,
                           wide=LINE_WIDE)
    return " ".join(words)


def pictures(tables):
    """The numbers of the pictures a set may have, of those the server has read (cards.load); all of them when it has none."""
    return [number for number in PICTURES if number in cards.numbers(tables, cards.MISSION)] or list(PICTURES)


def check_set(values, tables=None):
    """A set's values as they are kept: {"kind", "title", "words", "level", "picture", "starts", "ends"}; MissionError for
    one the game cannot show. `tables`: as pictures() takes them."""
    kind = players._whole(values.get("kind"), 0, 99)
    if kind not in KINDS:
        raise MissionError("a set is of challenges, of special missions or of crew missions", "error.mission.kind")
    title, words = _title(values.get("title")), _words(values.get("words"))
    level = players._whole(values.get("level", 1), 1, players.LEVEL_MOST)
    if level is None:
        raise MissionError("a level is 1 to %d" % players.LEVEL_MOST, "error.mission.level", top=players.LEVEL_MOST)
    there = pictures(tables or {})
    picture = players._whole(values.get("picture", 1), there[0], there[-1])
    if picture not in there:
        raise MissionError("a picture is 1 to %d" % there[-1], "error.mission.picture", top=there[-1])
    starts, ends = values.get("starts"), values.get("ends")
    if kind != cm.SPECIAL:
        starts = ends = None
    elif not all(type(moment) is int and 0 <= moment < MOMENT_MOST for moment in (starts, ends)) or starts >= ends:
        raise MissionError("a special set has a first and a last day, the last not before the first", "error.mission.dates")
    return {"kind": kind, "title": title, "words": words, "level": level, "picture": picture, "starts": starts, "ends": ends}


def check_mission(values, kind, songs):
    """A mission's values as they are kept: {"title", "stages", "needs", "first", "again", "people"}, its stages' speeds from
    the song list; MissionError for one the game cannot play or show."""
    title = _title(values.get("title"))
    stages = values.get("stages")
    if not isinstance(stages, (list, tuple)) or len(stages) != cm.STAGES or not all(isinstance(s, dict) for s in stages):
        raise MissionError("a mission has three stages", "error.mission.stages")
    return {"title": title, "stages": [_stage(stage, songs) for stage in stages], "needs": _needs(values.get("needs"), kind),
            "first": _earns(values.get("first")), "again": _earns(values.get("again")),
            "people": _people(values.get("people"), kind)}


def _stage(values, songs):
    """One stage: a song with a POP chart on that pattern, at most one effect of each kind."""
    song = players._whole(values.get("song"), 1, messages.SETS_FROM)
    pattern = players._whole(values.get("pattern"), messages.PATTERNS[0], messages.PATTERNS[-1])
    speeds = (songs.get(song) or {}).get("speed") if song is not None and pattern is not None else None
    if not speeds or not speeds[pattern - 1]:
        raise MissionError("every stage is a song of the list with a chart in POP on its pattern", "error.mission.song")
    given, effects = values.get("effects") or [], list(made.PLAIN)
    if not isinstance(given, (list, tuple)):
        given = [given]
    for name in given:
        # By its name, or by the game's number; NO_EFFECT leaves its kind off.
        number = made.EFFECTS.get(name) if isinstance(name, str) else name
        if number == cm.NO_EFFECT:
            continue
        kind = next((i for i, numbers in enumerate(made.EFFECT_KINDS) if number in numbers), None)
        # A whole number alone: 1.0 equals 1, and the message to the game takes no fraction.
        if kind is None or type(number) is not int or effects[kind] != cm.NO_EFFECT:
            raise MissionError("a stage takes one effect of each kind", "error.mission.effect")
        effects[kind] = number
    return {"song": song, "pattern": pattern, "speed": speeds[pattern - 1], "effects": effects}


def _needs(values, kind):
    """What a mission needs, at least one thing of made.NEEDS: counted from 1 (the game reads a 0 as nothing asked), or asked
    for or not (ALL COMBO, PERFECT PLAY: False asks nothing)."""
    out = {}
    for name, value in (values.items() if isinstance(values, dict) else ()):
        number = int(value) if isinstance(value, bool) else players._whole(value, 1, made.NEEDS.get(name, 0))
        if name not in made.NEEDS or number is None:
            raise MissionError("what a mission needs is a score, a combo or judgements the game counts, each from 1",
                               "error.mission.needs")
        if number:
            out[name] = number
    if not out or (kind == cm.CREW_MISSION and len(out) > CREW_NEEDS_MOST):
        raise MissionError("a mission needs at least one thing, a crew mission at most %d" % CREW_NEEDS_MOST,
                           "error.mission.needs_count", most=CREW_NEEDS_MOST)
    return out


def _earns(values):
    """What a clear earns: [MAX points, crew MAX points]."""
    values = values if isinstance(values, (list, tuple)) and len(values) == 2 else (None, None)
    points, crew = players._whole(values[0], 0, POINTS_MOST), players._whole(values[1], 0, CREW_POINTS_MOST)
    if points is None or crew is None:
        raise MissionError("a mission earns 0 to %d MAX points and 0 to %d crew MAX points" % (POINTS_MOST, CREW_POINTS_MOST),
                           "error.mission.earns", most=POINTS_MOST, crew=CREW_POINTS_MOST)
    return [points, crew]


def _people(value, kind):
    """How many of the crew clear a crew mission; 0 for any other."""
    if kind != cm.CREW_MISSION:
        return 0
    people = players._whole(value, 1, PEOPLE_MOST)
    if people is None:
        raise MissionError("a crew mission is for 1 to %d members" % PEOPLE_MOST, "error.mission.people", most=PEOPLE_MOST)
    return people


def missions_most(kind):
    """How many missions a set of this kind holds."""
    return CREW_LISTED if kind == cm.CREW_MISSION else MISSIONS_MOST


def _listed(sets):
    """The sets with the crew missions the game has room for (CREW_LISTED): an admin's first, then this week's."""
    room, kept = CREW_LISTED, {}
    for each in sorted((s for s in sets if s["kind"] == cm.CREW_MISSION), key=lambda s: s["source"] == made.WEEK):
        kept[each["number"]] = each["missions"][:room]
        room -= len(kept[each["number"]])
    out = [dict(s, missions=kept[s["number"]]) if s["kind"] == cm.CREW_MISSION else s for s in sets]
    return [s for s in out if s["missions"]]


class Missions:
    """The missions and their clears in the server's database."""

    def __init__(self, connection):
        self.db = connection

    # ------------------------------------------------------------------------------------------- the sets

    def hidden(self):
        """The keys of the server's own sets an admin hid."""
        return {row[0] for row in self.db.execute("SELECT built_in FROM mission_sets WHERE built_in IS NOT NULL"
                                                  " AND shown = 0")}

    def own_sets(self, everything=False):
        """The sets an admin made, oldest first, each with its missions in their order (`everything`: the hidden too)."""
        rows = self.db.execute("SELECT * FROM mission_sets WHERE built_in IS NULL%s ORDER BY id"
                               % ("" if everything else " AND shown = 1")).fetchall()
        found = {row["id"]: {
            "number": made.ADMIN_FROM + row["id"], "id": row["id"], "kind": row["kind"], "source": made.ADMIN,
            "key": "admin_%d" % row["id"], "title": row["title"], "words": row["words"], "level": row["level"],
            "picture": row["picture"], "starts": row["starts"], "ends": row["ends"], "shown": bool(row["shown"]),
            "made_by": row["made_by"], "made_at": row["made_at"], "missions": []} for row in rows}
        for row in self.db.execute("SELECT * FROM missions ORDER BY set_id, place, id"):
            if row["set_id"] not in found:
                continue
            of = found[row["set_id"]]
            first, again = json.loads(row["earns"])
            of["missions"].append({
                "number": made.ADMIN_FROM + row["id"], "id": row["id"], "kind": of["kind"],
                "set": 0 if of["kind"] == cm.CREW_MISSION else of["number"], "place": len(of["missions"]) + 1,
                "title": row["title"], "stages": json.loads(row["stages"]), "needs": json.loads(row["needs"]),
                "first": first, "again": again, "people": row["people"]})
        return list(found.values())

    def sets(self, songs, now=None, everything=False):
        """Every set players can play now, in the order the game lists them: this week's, the admin's, the starter sets;
        one whose songs the song list no longer has is left out, as is a special one before its first day or past its last.
        `everything` is the admin's own list: the hidden, the past and the ones to come too, each with "shown"."""
        now = int(time.time() if now is None else now)
        hidden = self.hidden()
        built = [dict(s, shown=s["key"] not in hidden) for s in made.weekly(songs, now) + made.starter(songs)]
        week = [s for s in built if s["source"] == made.WEEK]
        sets = week + self.own_sets(everything) + [s for s in built if s["source"] == made.STARTER]
        if everything:
            return sets
        out = []
        for each in sets:
            playable = [m for m in each["missions"] if all(
                s["song"] in songs and (songs[s["song"]].get("speed") or [0] * 4)[s["pattern"] - 1] for s in m["stages"])]
            if not each["shown"] or not playable:
                continue
            if each["kind"] == cm.SPECIAL and not each["starts"] <= now < each["ends"]:
                continue
            out.append(dict(each, missions=[dict(m, place=i + 1) for i, m in enumerate(playable)]))
        return _listed(out)

    def show(self, key, shown, who):
        """A set shown to players or hidden, by its key (the server's own: their name; an admin's: admin_ and its number);
        its title."""
        with db.immediate(self.db):
            if key.startswith("admin_"):
                row = self._set(key[6:])
                self.db.execute("UPDATE mission_sets SET shown = ? WHERE id = ?", (int(bool(shown)), row["id"]))
                title = row["title"]
            else:
                title = {s[0]: s[1] for s in made.SETS + (made.WEEKLY,)}.get(key)
                title = "CREW MISSION" if key == made.CREW_KEY else title
                if title is None:
                    raise MissionError("no such set or mission", "error.mission.unknown")
                self.db.execute("DELETE FROM mission_sets WHERE built_in = ?", (key,))
                if not shown:
                    self.db.execute("INSERT INTO mission_sets (kind, title, words, built_in, shown, made_by, made_at)"
                                    " VALUES (0, ?, '', ?, 0, ?, ?)", (title, key, who, int(time.time())))
            self._log(who, "%s the mission set %s" % ("showed" if shown else "hid", title))
            changed(self.db)
        return title

    def _log(self, who, what):
        self.db.execute("INSERT INTO changes (at, who, what) VALUES (?, ?, ?)", (int(time.time()), who, what))

    def _number(self, table):
        """A number no set or mission ever had, nor one that is gone: a removed one's clears keep it, and a game that is
        online goes on showing it. The seconds since NUMBERS_FROM, or past the last one's of them made faster than one a
        second (the last this process made, when that one is gone again)."""
        last = self.db.execute("SELECT COALESCE(MAX(id), 0) FROM %s" % table).fetchone()[0]
        _given[table] = max(last + 1, _given.get(table, 0) + 1, int(time.time()) - NUMBERS_FROM)
        return _given[table]

    def _set(self, number):
        number = players._whole(number, 1, 1 << 40)
        row = number and self.db.execute("SELECT * FROM mission_sets WHERE id = ? AND built_in IS NULL",
                                         (number,)).fetchone()
        if not row:
            raise MissionError("no such set or mission", "error.mission.unknown")
        return row

    def make_set(self, values, who, tables=None):
        """A new set of an admin's (check_set's values), hidden until it has a mission and is shown; its number."""
        values = check_set(values, tables)
        with db.immediate(self.db):
            number = self._make(values, who)
            changed(self.db)
        return number

    def _make(self, values, who):
        if self.db.execute("SELECT COUNT(*) FROM mission_sets WHERE built_in IS NULL").fetchone()[0] >= SETS_MOST:
            raise MissionError("a server has at most %d sets of its own" % SETS_MOST, "error.mission.sets_most",
                               most=SETS_MOST)
        number = self._number("mission_sets")
        self.db.execute("INSERT INTO mission_sets (id, %s, shown, made_by, made_at) VALUES (?, %s, 0, ?, ?)"
                        % (", ".join(values), ", ".join("?" * len(values))),
                        (number,) + tuple(values.values()) + (who, int(time.time())))
        self._log(who, "made the mission set %s" % values["title"])
        return number

    def copy_set(self, key, songs, who, now=None, tables=None):
        """A set of an admin's with all another has, hidden at first: the server's own are changed by their copy. Its
        number."""
        of = next((each for each in self.sets(songs, now, everything=True) if each["key"] == key), None)
        if of is None:
            raise MissionError("no such set or mission", "error.mission.unknown")
        # A week's crew missions have the week's days; an admin's crew missions have none.
        values = check_set(dict({name: of[name] for name in ("kind", "title", "words", "level", "starts", "ends")},
                                picture=of["picture"] or 1), tables)
        with db.immediate(self.db):
            number = self._make(values, who)
            for place, mission in enumerate(of["missions"], 1):
                self._add(number, place, self._kept(mission))
            changed(self.db)
        return number

    def change_set(self, number, values, who, tables=None):
        """A set's values changed, all of them; its kind stays (its missions were made for it)."""
        with db.immediate(self.db):
            row = self._set(number)
            values = check_set(dict(values, kind=row["kind"]), tables)
            self.db.execute("UPDATE mission_sets SET %s WHERE id = ?" % ", ".join("%s = ?" % name for name in values),
                            tuple(values.values()) + (row["id"],))
            self._log(who, "changed the mission set %s" % values["title"])
            changed(self.db)

    def remove_set(self, number, who):
        """A set and its missions gone; the clears of them stay, with the titles they had."""
        with db.immediate(self.db):
            row = self._set(number)
            self.db.execute("DELETE FROM mission_sets WHERE id = ?", (row["id"],))
            self._log(who, "removed the mission set %s" % row["title"])
            changed(self.db)

    def _mission(self, number):
        number = players._whole(number, 1, 1 << 40)
        row = number and self.db.execute(
            "SELECT m.*, s.kind, s.title AS set_title FROM missions AS m JOIN mission_sets AS s ON s.id = m.set_id"
            " WHERE m.id = ?", (number,)).fetchone()
        if not row:
            raise MissionError("no such set or mission", "error.mission.unknown")
        return row

    def add_mission(self, set_number, values, songs, who):
        """A new mission at the end of an admin's set; its number."""
        with db.immediate(self.db):
            of = self._set(set_number)
            values = check_mission(values, of["kind"], songs)
            count, last = self.db.execute("SELECT COUNT(*), COALESCE(MAX(place), 0) FROM missions WHERE set_id = ?",
                                          (of["id"],)).fetchone()
            most = missions_most(of["kind"])
            if count >= most:
                raise MissionError("a set has at most %d missions" % most, "error.mission.missions_most", most=most)
            number = self._add(of["id"], last + 1, self._kept(values))
            self._log(who, "added the mission %s to the set %s" % (values["title"], of["title"]))
            changed(self.db)
        return number

    def _add(self, set_id, place, kept):
        number = self._number("missions")
        self.db.execute("INSERT INTO missions (id, set_id, place, title, stages, needs, earns, people)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (number, set_id, place) + kept)
        return number

    @staticmethod
    def _kept(values):
        return (values["title"], json.dumps(values["stages"]), json.dumps(values["needs"]),
                json.dumps([values["first"], values["again"]]), values["people"])

    def change_mission(self, number, values, songs, who):
        """A mission made anew under a number of its own in the same place: the clears of the one before stay that one's."""
        with db.immediate(self.db):
            row = self._mission(number)
            values = check_mission(values, row["kind"], songs)
            kept = self._kept(values)
            if kept == (row["title"], row["stages"], row["needs"], row["earns"], row["people"]):
                return row["id"]
            if kept[1:] == (row["stages"], row["needs"], row["earns"], row["people"]):
                # Its title alone: the same mission.
                self.db.execute("UPDATE missions SET title = ? WHERE id = ?", (kept[0], row["id"]))
                number = row["id"]
            else:
                number = self._add(row["set_id"], row["place"], kept)
                self.db.execute("DELETE FROM missions WHERE id = ?", (row["id"],))
            self._log(who, "changed the mission %s of the set %s" % (values["title"], row["set_title"]))
            changed(self.db)
        return number

    def remove_mission(self, number, who):
        """A mission gone from its set; its clears stay."""
        with db.immediate(self.db):
            row = self._mission(number)
            self.db.execute("DELETE FROM missions WHERE id = ?", (row["id"],))
            self._log(who, "removed the mission %s from the set %s" % (row["title"], row["set_title"]))
            changed(self.db)

    # ------------------------------------------------------------------------------------------- the clears

    def keep(self, account_id, session_id, result, title, now):
        """One mission's clear as the game sent it (crew_messages.mission_result), inside the caller's transaction: for the
        crew the player is in now."""
        crew = self.db.execute("SELECT crew_id FROM crew_members WHERE account_id = ?", (account_id,)).fetchone()
        trophy = grades.PERFECT if result["perfect"] else grades.ALL_COMBO if result["all_combo"] else 0
        return db.insert_id(
            self.db, "INSERT INTO mission_clears (account_id, crew_id, session_id, mission, kind, title, score, combo, trophy,"
            " grade, counts, record, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (account_id, crew and crew[0], session_id, result["mission"], result["kind"], title, result["score"],
             result["combo"], trophy, result["grade"], ",".join(str(count) for count in result["counts"]), result["raw"],
             int(now)))

    def bests(self, account_id):
        """A player's best clear of each mission (the highest score, then the first): {mission: its row}, each with
        "times", how often they cleared it."""
        out = {}
        for row in self.db.execute("SELECT * FROM mission_clears WHERE account_id = ? ORDER BY score DESC, id", (account_id,)):
            found = out.get(row["mission"])
            if found is None:
                out[row["mission"]] = dict(row, times=1)
            else:
                found["times"] += 1
        return out

    def crew_clears(self, crew_id, numbers):
        """Who of a crew cleared the missions `numbers` for it, the first to first, each once: {mission: [{"player",
        "dj_name", "comment", "at"}]}."""
        out = {number: [] for number in numbers}
        if not numbers:
            return out
        for row in self.db.execute(
                "SELECT c.mission, c.account_id, a.dj_name, a.comment, MIN(c.at) AS at FROM mission_clears AS c"
                " JOIN accounts AS a ON a.id = c.account_id WHERE c.crew_id = ? AND a.disabled = 0 AND c.mission IN (%s)"
                " GROUP BY c.mission, c.account_id, a.dj_name, a.comment ORDER BY MIN(c.id)"
                % ", ".join("?" * len(numbers)), [crew_id] + list(numbers)):
            out[row["mission"]].append({"player": row["account_id"], "dj_name": row["dj_name"], "comment": row["comment"],
                                        "at": row["at"]})
        return out

    def cleared_by(self, numbers):
        """How many enabled players cleared each of the missions `numbers`: {mission: players}."""
        if not numbers:
            return {}
        return dict(self.db.execute(
            "SELECT c.mission, COUNT(DISTINCT c.account_id) FROM mission_clears AS c JOIN accounts AS a"
            " ON a.id = c.account_id WHERE a.disabled = 0 AND c.mission IN (%s) GROUP BY c.mission"
            % ", ".join("?" * len(numbers)), list(numbers)).fetchall())

    def bonus(self, crew_id, sets):
        """What a crew's members earn more in MAX points now, in per cent: CREW_BONUS for each crew mission of this week
        (among `sets`) that enough of them cleared."""
        week = [m for s in sets if s["kind"] == cm.CREW_MISSION and s["source"] == made.WEEK for m in s["missions"]]
        clears = self.crew_clears(crew_id, [m["number"] for m in week])
        return CREW_BONUS * sum(1 for m in week if len(clears[m["number"]]) >= m["people"])

    def recent(self, account_id, limit=10):
        """A player's newest clears."""
        return self.db.execute("SELECT * FROM mission_clears WHERE account_id = ? ORDER BY at DESC, id DESC LIMIT ?",
                               (account_id, int(limit))).fetchall()


def met(needs, result):
    """Whether a mission's end as the game sent it (crew_messages.mission_result) has all the mission needs: the game sends
    one for every mission whose three stages were cleared, and judges what it needs itself."""
    none, missed, miss, good, cool, judged_max, fever_max = result["counts"]
    judged = {"max": judged_max + fever_max, "cool": cool, "good": good, "miss": miss, "break": missed}
    has = {"score": result["score"], "combo": result["combo"], "all_combo": result["all_combo"] or result["perfect"],
           "perfect": result["perfect"]}
    for name, number in needs.items():
        what, _, side = name.rpartition("_")
        if side == "most" and judged[what] > number or side == "least" and judged[what] < number:
            return False
        if name in has and has[name] < number:
            return False
    return True


# ------------------------------------------------------------------------------------------------ the messages


def _day(moment):
    """A moment as the game shows a special set's first and last."""
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(moment))


def list_messages(sets, known=()):
    """What the game is sent of the sets: each set, each mission, each mission's place in its kind's list; but the missions
    whose numbers it has (`known`)."""
    out, rows = [], []
    for each in sets:
        crew = each["kind"] == cm.CREW_MISSION
        new = [m for m in each["missions"] if m["number"] not in known]
        if not new:
            continue
        if not crew:
            # A crew mission is in no set on the game's screens.
            out.append(cm.mission_set(each["number"], each["title"], each["level"], each["picture"], each["picture"],
                                      each["words"]))
        for m in new:
            out.append(cm.mission(m["number"], m["title"], m["stages"], m["needs"], m["first"], m["again"]))
            special = each["kind"] == cm.SPECIAL
            rows.append(cm.mission_row(
                m["kind"], m["number"], m["people"] if crew else each["number"], len(rows) if crew else m["place"],
                new=each["source"] == made.WEEK, start=_day(each["starts"]) if special else "",
                # The last second of it: the moment it ends is the next one's first.
                end=_day(each["ends"] - 1) if special else ""))
    # What all of the week's crew missions together bring, which the game says over their list (the first it is sent).
    week = [m for each in sets if each["kind"] == cm.CREW_MISSION and each["source"] == made.WEEK for m in each["missions"]]
    if week and not known:
        rows.append(cm.crew_bonus(cm.BONUS_POINTS, CREW_BONUS * len(week)))
    return out + rows


def login_messages(store, account_id, crew_id, sets):
    """What a login is sent of the missions: the player's earlier clears, and who of their crew cleared the crew missions."""
    out = []
    known = {m["number"]: m for s in sets for m in s["missions"]}
    for number, row in store.bests(account_id).items():
        if number in known:
            out.append(cm.mission_cleared(row["id"], account_id, known[number]["kind"], number, {
                "counts": [int(count) for count in row["counts"].split(",")], "perfect": row["trophy"] == grades.PERFECT,
                "all_combo": row["trophy"] >= grades.ALL_COMBO, "fever": 0, "bonus": 0, "grade": row["grade"],
                "score": row["score"], "combo": row["combo"]}))
    if crew_id is not None:
        numbers = [m["number"] for m in known.values() if m["kind"] == cm.CREW_MISSION]
        for number, people in store.crew_clears(crew_id, numbers).items():
            for who in people:
                # A number of its own for each of the rows: the mission and the member.
                out.append(cm.crew_mission_clear(len(out) + 1, number, who["dj_name"], who["comment"]))
    return out
