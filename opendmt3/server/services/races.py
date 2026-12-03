"""CREW RACE: the courses players race, whom the game offers a player to race, and the races that were raced.

A course is three stages of POP cleared in one session: the game is given how each stage's notes were judged and plays them
beside the racer's own (crew_messages.py). Every player's course is their own session with the highest total, taken from
their plays as they come: nobody sets anything up, and a better session replaces it.

- CREW MATCH: the other crews of the server, each raced by the course of its best member, by their places. While there are
  few of them, the crews the game itself brought for this mode (read with the song list: cards.py) fill the list up.
- MEMBER MATCH: the other members of the player's own crew who have a course.

The numbers an opponent goes by in the game's lists and its results: a crew of the game's its own, a crew of the server's
CREWS_FROM past its number, a member their account's.
"""

import struct

from opendmt3.server import crew_messages as cm
from opendmt3.server import db, messages
from opendmt3.server.services import cards, mission_sets, players

POP, STAGES = 1, cm.STAGES
# The opponents of each kind a login is given at most: more than anyone scrolls through, and a bound on what a login sends.
MOST = 99
# The crews of the game's own fill a list of fewer crews than this.
FILLED_TO = 20
# How many numbers one statement names.
AT_ONCE = 400
# The game's own crews have numbers below 1,000.
CREWS_FROM = 1_000_000
# A stage's speed and effects in the bytes the game sent for it (0x6E's record).
SPEED_AT, EFFECTS_AT = 6, 31
# More than a chart's speed (1 or 2 in the game's own list) and its notes come to.
SPEED_MOST, NOTES_MOST = 9, 9999


def stage(play):
    """One play of a course as a race's stage: its song, pattern and speed, its judgements, its effects (each of its own kind:
    a cabinet's word for it goes to every other cabinet)."""
    raw = bytes(play["record"])
    effects = [effect if effect in kind else cm.NO_EFFECT
               for effect, kind in zip(struct.unpack_from("<4h", raw, EFFECTS_AT), mission_sets.EFFECT_KINDS)]
    return {"song": play["song"], "pattern": play["pattern"], "speed": raw[SPEED_AT],
            "counts": [int(count) for count in play["counts"].split(",")], "effects": effects, "score": play["score"]}


def playable(stages, songs):
    """Whether the game can race a course's stages: three of them, each a POP chart the song list has (every one, without a
    song list) at the speed the chart has there, with as many notes judged as a chart may have."""
    def there(s):
        if not songs:
            return True
        # A list without speeds is one an older openDMT3 read.
        return s["song"] in songs and (songs[s["song"]].get("speed") or [s["speed"]] * 4)[s["pattern"] - 1] == s["speed"]
    return len(stages) == cm.STAGES and all(
        s["pattern"] in messages.PATTERNS and 0 < s["speed"] <= SPEED_MOST and 0 < sum(s["counts"]) <= NOTES_MOST and there(s)
        for s in stages)


def game_crews(tables, songs):
    """The crews the game itself brought for this mode, as Races.crews() gives the server's, those whose stages the song
    list has: what a server with few crews has to race from its first day."""
    return [{"id": crew["number"], "number": crew["number"], "name": crew["crew"],
             "emblem": cards.emblem(*cards.emblem_shown(crew["plate"], crew["pattern"], tables)), "points": crew["points"],
             "place": crew["place"], "before": crew["before"], "dj": crew["dj"], "icon": crew["icon"], "title": crew["title"],
             "comment": crew["comment"], "exp": 0, "wins": 0, "stages": crew["stages"]}
            for crew in tables.get("races") or () if playable(crew["stages"], songs)]


class Races:
    """The courses and the races of the server's database."""

    def __init__(self, connection):
        self.db = connection

    # ------------------------------------------------------------------------------------------- courses

    def offer(self, account_id, session_id, total):
        """A POP session of three cleared stages, inside the transaction that keeps them: the player's course from now on
        when its total is above their last one's. Returns whether it is."""
        row = self.db.execute("SELECT score FROM race_courses WHERE account_id = ?", (account_id,)).fetchone()
        if row is not None and row[0] >= total:
            return False
        if row is None:
            self.db.execute("INSERT INTO race_courses (account_id, session_id, score) VALUES (?, ?, ?)",
                            (account_id, session_id, total))
        else:
            self.db.execute("UPDATE race_courses SET session_id = ?, score = ? WHERE account_id = ?",
                            (session_id, total, account_id))
        return True

    def _of(self, sql, numbers):
        """The rows of a statement about these numbers (`%s`: their list), read a few hundred at a time."""
        numbers = list(numbers)
        return [row for at in range(0, len(numbers), AT_ONCE) for row in self.db.execute(
            sql % ", ".join("?" * len(numbers[at:at + AT_ONCE])), numbers[at:at + AT_ONCE])]

    def _stages(self, rows):
        """{account: their course's stages, in the order they were played} for rows of (account_id, session_id)."""
        whose = {row["session_id"]: row["account_id"] for row in rows}
        out = {row["account_id"]: [] for row in rows}
        # By their sessions alone, the mode looked at here: SQLite would read every play of the mode instead (it takes the
        # index that begins with it for the better one once two sessions are asked for).
        for play in self._of("SELECT session_id, account_id, mode, song, pattern, score, counts, record FROM plays"
                             " WHERE session_id IN (%s) ORDER BY id", whose):
            # A record of another length is one the game did not send (an old test's): no stage to race.
            if play["mode"] == POP and whose[play["session_id"]] == play["account_id"] \
                    and len(play["record"] or b"") == messages.RECORD_SIZE:
                out[play["account_id"]].append(stage(play))
        return out

    def course(self, account_id, songs):
        """A player's own course as others race it: {"score", "stages", "playable"}, or None before they have one."""
        row = self.db.execute("SELECT account_id, session_id, score FROM race_courses WHERE account_id = ?",
                              (account_id,)).fetchone()
        if row is None:
            return None
        stages = self._stages([row])[account_id]
        return {"score": row["score"], "stages": stages, "playable": playable(stages, songs)}

    def crew_course(self, crew_id, songs):
        """The course a crew is raced by, its best member's that the song list can play: {"player", "dj_name", "score",
        "stages", "at" (when it was played)}, or None before any of them has one."""
        for row in self.db.execute(
                "SELECT r.account_id, r.session_id, r.score, a.dj_name FROM race_courses AS r"
                " JOIN crew_members AS m ON m.account_id = r.account_id JOIN accounts AS a ON a.id = r.account_id"
                " WHERE m.crew_id = ? AND a.disabled = 0 ORDER BY r.score DESC, r.account_id", (crew_id,)).fetchall():
            stages = self._stages([row])[row["account_id"]]
            if playable(stages, songs):
                at = self.db.execute("SELECT MAX(played_at) FROM plays WHERE account_id = ? AND session_id = ?",
                                     (row["account_id"], row["session_id"])).fetchone()[0]
                return {"player": row["account_id"], "dj_name": row["dj_name"], "score": row["score"], "stages": stages,
                        "at": at}
        return None

    # ------------------------------------------------------------------------------------------- whom to race

    def _djs(self, numbers, tables):
        """{account: the DJ of a course as the game's list of opponents shows them}, of these accounts, in a few statements
        however many they are: a database on another machine takes its time for each."""
        from opendmt3.server.services import records
        wins = {row[0]: row[1] for row in self._of(
            "SELECT account_id, COUNT(*) FROM race_results WHERE account_id IN (%%s) AND kind = %d AND won = 1"
            " GROUP BY account_id" % cm.CREW_RACE, numbers)}
        cleared = records.Records(self.db).cleared_by(numbers)
        out = {}
        for account in self._of("SELECT * FROM accounts WHERE id IN (%s)", numbers):
            icon, plate, pattern = cards.shown(account, tables)
            earned = cards.experience(tables, cleared.get(account["id"], ()))
            out[account["id"]] = {"dj": account["dj_name"], "icon": icon, "title": cards.title(plate, pattern),
                                  "comment": account["comment"], "exp": players.experience(account, earned),
                                  "wins": wins.get(account["id"], 0)}
        return out

    def won(self, account_id):
        """How many crew races a player won."""
        return self.db.execute("SELECT COUNT(*) FROM race_results WHERE account_id = ? AND kind = ? AND won = 1",
                               (account_id, cm.CREW_RACE)).fetchone()[0]

    def crews(self, places, tables, songs):
        """Every crew another can race, the best place first, at most MOST + 1 (a login leaves the player's own out): its
        number, name, emblem, points and places (`places`: crews.Crews.places), and the DJ and stages of its best course."""
        best = {}
        for row in self.db.execute(
                "SELECT m.crew_id, r.account_id, r.session_id, r.score FROM race_courses AS r"
                " JOIN crew_members AS m ON m.account_id = r.account_id JOIN accounts AS a ON a.id = r.account_id"
                " WHERE a.disabled = 0 ORDER BY r.score DESC, r.account_id"):
            best.setdefault(row["crew_id"], []).append(row)
        # By their places; a crew without points (place 0) after those that have, the older first.
        order = sorted(best, key=lambda crew: (places.get(crew, (0, 0))[0] or 1 << 60, crew))
        # Each crew's best course the song list can play ({crew: (its row, its stages)}): the first one of as many crews as the
        # list has room for, then the next of those whose could not be played, until the list is full or none is left.
        raced, tried = {}, dict.fromkeys(order, 0)
        while True:
            asked = [crew for crew in order if crew not in raced and tried[crew] < len(best[crew])][:MOST + 1 - len(raced)]
            if not asked:
                break
            rows = [best[crew][tried[crew]] for crew in asked]
            stages = self._stages(rows)
            for crew, row in zip(asked, rows):
                tried[crew] += 1
                if playable(stages[row["account_id"]], songs):
                    raced[crew] = row, stages[row["account_id"]]
        djs = self._djs([row["account_id"] for row, _ in raced.values()], tables)
        named = {crew["id"]: crew for crew in self._of("SELECT * FROM crews WHERE id IN (%s)", raced)}
        points = {row[0]: int(row[1]) for row in self._of(
            "SELECT crew_id, SUM(points) FROM crew_points WHERE crew_id IN (%s) GROUP BY crew_id", raced)}
        out = []
        # (One disbanded, or whose DJ's account went, between two of the statements is not there.)
        for crew_id in (crew for crew in order if crew in named and raced[crew][0]["account_id"] in djs):
            (row, stages), crew, (place, before) = raced[crew_id], named[crew_id], places.get(crew_id, (0, 0))
            out.append(dict(djs[row["account_id"]], id=crew_id, number=CREWS_FROM + crew_id, name=crew["name"],
                            plate=crew["plate"], pattern=crew["pattern"], points=max(0, points.get(crew_id, 0)), place=place,
                            before=before, stages=stages, score=row["score"]))
        return out

    def members(self, account_id, crew_id, tables, songs):
        """The other members of a player's crew who have a course they can race, the highest first, at most MOST."""
        rows = self.db.execute(
            "SELECT r.account_id, r.session_id, r.score FROM race_courses AS r"
            " JOIN crew_members AS m ON m.account_id = r.account_id JOIN accounts AS a ON a.id = r.account_id"
            " WHERE m.crew_id = ? AND r.account_id != ? AND a.disabled = 0 ORDER BY r.score DESC, r.account_id LIMIT ?",
            (crew_id, account_id, MOST)).fetchall()
        stages = self._stages(rows)
        rows = [row for row in rows if playable(stages[row["account_id"]], songs)]
        djs = self._djs([row["account_id"] for row in rows], tables)
        return [dict(djs[row["account_id"]], number=row["account_id"], stages=stages[row["account_id"]], score=row["score"])
                for row in rows if row["account_id"] in djs]

    def crew_records(self, crew_id):
        """{opponent's number: (won, lost)} of every crew race a crew's members raced for it."""
        return self._against("crew_id = ? AND kind = ?", (crew_id, cm.CREW_RACE))

    def member_records(self, account_id):
        """{member's number: (won, lost)} of a player's races against members."""
        return self._against("account_id = ? AND kind = ?", (account_id, cm.MEMBER_RACE))

    def _against(self, where, args):
        return {row[0]: (int(row[1]), row[2] - int(row[1])) for row in self.db.execute(
            "SELECT opponent, SUM(won), COUNT(*) FROM race_results WHERE %s GROUP BY opponent" % where, args)}

    # ------------------------------------------------------------------------------------------- results

    def keep(self, account_id, session_id, result, opponent_name, now):
        """One race as the game sent it (crew_messages.race_result), inside the caller's transaction: for the crew the
        player is in now, with the opponent's name as it was in the list."""
        crew = self.db.execute("SELECT crew_id FROM crew_members WHERE account_id = ?", (account_id,)).fetchone()
        return db.insert_id(
            self.db,
            "INSERT INTO race_results (account_id, crew_id, session_id, kind, opponent, opponent_name, won, score,"
            " opponent_score, record, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (account_id, crew and crew[0], session_id, result["kind"], result["opponent"], opponent_name,
             int(result["won"]), sum(result["scores"]) + result["bonus"],
             sum(result["opponent_scores"]) + result["opponent_bonus"], result["raw"], int(now)))

    def recent(self, crew_id=None, account_id=None, limit=10, offset=0):
        """The newest races of a crew (its members' against other crews) or of a player (both kinds), newest first, each
        with its player's DJ name."""
        where, args = ("r.crew_id = ? AND r.kind = ?", [crew_id, cm.CREW_RACE]) if crew_id is not None \
            else ("r.account_id = ?", [account_id])
        return self.db.execute(
            "SELECT r.id, r.at, r.kind, r.account_id, a.dj_name, a.disabled, r.opponent, r.opponent_name, r.won, r.score,"
            " r.opponent_score FROM race_results AS r JOIN accounts AS a ON a.id = r.account_id WHERE %s"
            " ORDER BY r.id DESC LIMIT ? OFFSET ?" % where, args + [int(limit), int(offset)]).fetchall()

    def totals(self, crew_id=None, account_id=None):
        """How many crew races a crew's members, or a player, won and lost."""
        where, value = ("crew_id = ?", crew_id) if crew_id is not None else ("account_id = ?", account_id)
        won, raced = self.db.execute("SELECT COALESCE(SUM(won), 0), COUNT(*) FROM race_results WHERE %s AND kind = ?"
                                     % where, (value, cm.CREW_RACE)).fetchone()
        return int(won), raced - int(won)


def forget(connection, account_id=None):
    """The courses, the races, the missions cleared and the experience they earned, of one player or of everyone, taken with
    the plays inside the caller's transaction (records.reset)."""
    one = "" if account_id is None else " WHERE id = ?"
    connection.execute("UPDATE accounts SET crew_exp = 0" + one, () if account_id is None else (account_id,))
    for table in ("race_courses", "race_results", "mission_clears"):
        if account_id is None:
            connection.execute("DELETE FROM %s" % table)
        else:
            connection.execute("DELETE FROM %s WHERE account_id = ?" % table, (account_id,))
