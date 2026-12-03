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

from opendmt3.core.errors import Worded
from opendmt3.server import crew_messages as cm
from opendmt3.server import db, grades, messages
from opendmt3.server.services import mission_sets as made
from opendmt3.server.services import players
from opendmt3.server.services.records import changed

# What an admin's set may be: its title and words (the game draws the words over a few lines), the level it asks for, one of
# the game's pictures, the sets and the missions a server keeps at most.
TITLE_MOST, WORDS_MOST, LINES_MOST = 24, 160, 4
PICTURES = range(1, 9)
SETS_MOST, MISSIONS_MOST = 50, 20
# What a mission may earn the first time and each time after: far enough below what a login may bring (players.EARNED_MOST,
# crews.MAX_EARNED_MOST) that the session's own points always fit beside it.
POINTS_MOST, CREW_POINTS_MOST = 2500, 100
# How many of a crew a crew mission may ask for, and how many needs it may have (the game draws them over three lines).
PEOPLE_MOST, CREW_NEEDS_MOST = 30, 3
# What each crew mission cleared by enough of a crew adds to its members' MAX points for the rest of the week, in per cent.
CREW_BONUS = 10
KINDS = (cm.CHALLENGE, cm.SPECIAL, cm.CREW_MISSION)
# Where the numbers of the sets and missions an admin makes are counted from (Missions._number): 2026 began then.
NUMBERS_FROM = 1_767_225_600


class MissionError(Worded, ValueError):
    """A set or a mission the rules refuse, worded for whoever asked (errors.py)."""


def _text(value, most, lines=1):
    """A text as it is kept: its ends trimmed, at most `most` characters over at most `lines` lines; None when it is not."""
    if not isinstance(value, str):
        return None
    rows = [row.strip() for row in value.replace("\r\n", "\n").strip().split("\n")]
    text = "\n".join(rows)
    if len(rows) > lines or not all(row.isprintable() for row in rows) or len(text.encode("utf-16-le")) // 2 > most:
        return None
    return text


def check_set(values):
    """A set's values as they are kept: {"kind", "title", "words", "level", "picture", "starts", "ends"}; MissionError for
    one the game cannot show."""
    kind = players._whole(values.get("kind"), 0, 99)
    if kind not in KINDS:
        raise MissionError("a set is of challenges, of special missions or of crew missions", "error.mission.kind")
    title, words = _text(values.get("title"), TITLE_MOST), _text(values.get("words") or "", WORDS_MOST, LINES_MOST)
    if not title:
        raise MissionError("a title is 1 to %d characters on one line" % TITLE_MOST, "error.mission.title", max=TITLE_MOST)
    if words is None:
        raise MissionError("the words are at most %d characters over %d lines" % (WORDS_MOST, LINES_MOST),
                           "error.mission.words", max=WORDS_MOST, lines=LINES_MOST)
    level = players._whole(values.get("level", 1), 1, players.LEVEL_MOST)
    if level is None:
        raise MissionError("a level is 1 to %d" % players.LEVEL_MOST, "error.mission.level", top=players.LEVEL_MOST)
    picture = players._whole(values.get("picture", 1), PICTURES[0], PICTURES[-1])
    if picture is None:
        raise MissionError("a picture is %d to %d" % (PICTURES[0], PICTURES[-1]), "error.mission.picture",
                           top=PICTURES[-1])
    starts, ends = values.get("starts"), values.get("ends")
    for moment in (starts, ends):
        if moment is not None and (isinstance(moment, bool) or not isinstance(moment, int) or not 0 <= moment < 1 << 40):
            raise MissionError("a moment is a number of seconds, or none", "error.mission.dates")
    if kind == cm.SPECIAL and (starts is None or ends is None):
        raise MissionError("a special set has a first and a last day", "error.mission.dates")
    if kind != cm.SPECIAL:
        starts = ends = None
    if starts is not None and starts >= ends:
        raise MissionError("a set ends after it starts", "error.mission.dates")
    return {"kind": kind, "title": title, "words": words, "level": level, "picture": picture, "starts": starts, "ends": ends}


def check_mission(values, kind, songs):
    """A mission's values as they are kept: {"title", "stages", "needs", "first", "again", "people"}, its stages' speeds from
    the song list; MissionError for one the game cannot play or show."""
    title = _text(values.get("title"), TITLE_MOST)
    if not title:
        raise MissionError("a title is 1 to %d characters on one line" % TITLE_MOST, "error.mission.title", max=TITLE_MOST)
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
        raise MissionError("every stage is a song of the list with a chart in POP", "error.mission.song")
    given, effects = values.get("effects") or [], list(made.PLAIN)
    if not isinstance(given, (list, tuple)):
        given = [given]
    for name in given:
        # By its name, or by the game's number; NO_EFFECT leaves its kind off.
        number = made.EFFECTS.get(name) if isinstance(name, str) else name
        if number == cm.NO_EFFECT:
            continue
        kind = next((i for i, numbers in enumerate(made.EFFECT_KINDS) if number in numbers), None)
        if kind is None or isinstance(number, bool) or effects[kind] != cm.NO_EFFECT:
            raise MissionError("an effect is one of the game's, one of each kind", "error.mission.effect")
        effects[kind] = number
    return {"song": song, "pattern": pattern, "speed": speeds[pattern - 1], "effects": effects}


def _needs(values, kind):
    """What a mission needs, at least one thing of made.NEEDS; those of 0 ask nothing and are left out."""
    out = {}
    for name, value in (values.items() if isinstance(values, dict) else ()):
        number = int(value) if isinstance(value, bool) else players._whole(value, 0, made.NEEDS.get(name, 0))
        if name not in made.NEEDS or number is None:
            raise MissionError("what a mission needs is a score, a combo or judgements the game counts",
                               "error.mission.needs")
        if number:
            out[name] = number
    if not out or (kind == cm.CREW_MISSION and len(out) > CREW_NEEDS_MOST):
        raise MissionError("a mission needs one thing at least, a crew mission %d at most" % CREW_NEEDS_MOST,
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
        return out

    def show(self, key, shown, who):
        """A set shown to players or hidden, by its key (the server's own: their name; an admin's: admin_ and its number)."""
        with db.immediate(self.db):
            if key.startswith("admin_"):
                row = self._set(key[6:])
                self.db.execute("UPDATE mission_sets SET shown = ? WHERE id = ?", (int(bool(shown)), row["id"]))
                title = row["title"]
            else:
                title = {s[0]: s[1] for s in made.SETS + (made.WEEKLY,)}.get(key)
                title = "CREW MISSION" if key == made.CREW_KEY else title
                if title is None:
                    raise MissionError("no set %s" % key, "error.mission.unknown")
                self.db.execute("DELETE FROM mission_sets WHERE built_in = ?", (key,))
                if not shown:
                    self.db.execute("INSERT INTO mission_sets (kind, title, words, built_in, shown, made_by, made_at)"
                                    " VALUES (0, ?, '', ?, 0, ?, ?)", (title, key, who, int(time.time())))
            self._log(who, "%s the mission set %s" % ("showed" if shown else "hid", title))
            changed(self.db)

    def _log(self, who, what):
        self.db.execute("INSERT INTO changes (at, who, what) VALUES (?, ?, ?)", (int(time.time()), who, what))

    def _number(self, table):
        """A number no set or mission ever had, nor one that is gone: a removed one's clears keep it, and a game that is
        online goes on showing it. The seconds since NUMBERS_FROM, or past the last one's within the same second."""
        last = self.db.execute("SELECT COALESCE(MAX(id), 0) FROM %s" % table).fetchone()[0]
        return max(last + 1, int(time.time()) - NUMBERS_FROM)

    def _set(self, number):
        number = players._whole(number, 1, 1 << 40)
        row = number and self.db.execute("SELECT * FROM mission_sets WHERE id = ? AND built_in IS NULL",
                                         (number,)).fetchone()
        if not row:
            raise MissionError("no set %s" % number, "error.mission.unknown")
        return row

    def make_set(self, values, who):
        """A new set of an admin's (check_set's values), hidden until it has a mission and is shown; its number."""
        values = check_set(values)
        with db.immediate(self.db):
            if self.db.execute("SELECT COUNT(*) FROM mission_sets WHERE built_in IS NULL").fetchone()[0] >= SETS_MOST:
                raise MissionError("a server has at most %d sets of its own" % SETS_MOST, "error.mission.sets_most",
                                   most=SETS_MOST)
            number = self._number("mission_sets")
            self.db.execute("INSERT INTO mission_sets (id, %s, shown, made_by, made_at) VALUES (?, %s, 0, ?, ?)"
                            % (", ".join(values), ", ".join("?" * len(values))),
                            (number,) + tuple(values.values()) + (who, int(time.time())))
            self._log(who, "made the mission set %s" % values["title"])
            changed(self.db)
        return number

    def change_set(self, number, values, who):
        """A set's values changed, all of them; its kind stays (its missions were made for it)."""
        row = self._set(number)
        values = check_set(dict(values, kind=row["kind"]))
        with db.immediate(self.db):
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
            raise MissionError("no mission %s" % number, "error.mission.unknown")
        return row

    def add_mission(self, set_number, values, songs, who):
        """A new mission at the end of an admin's set; its number."""
        of = self._set(set_number)
        values = check_mission(values, of["kind"], songs)
        with db.immediate(self.db):
            count, last = self.db.execute("SELECT COUNT(*), COALESCE(MAX(place), 0) FROM missions WHERE set_id = ?",
                                          (of["id"],)).fetchone()
            if count >= MISSIONS_MOST:
                raise MissionError("a set has at most %d missions" % MISSIONS_MOST, "error.mission.missions_most",
                                   most=MISSIONS_MOST)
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
        return self.db.execute("SELECT * FROM mission_clears WHERE account_id = ? ORDER BY id DESC LIMIT ?",
                               (account_id, int(limit))).fetchall()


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
