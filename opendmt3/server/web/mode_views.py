"""What the pages and the calls of the game's two crew modes show: CREW CHALLENGE's missions as a player finds them (what
each asks for and earns, what they cleared, how far their crew is with this week's), the same sets as an admin sees and
changes them, a crew's course and races for its page, and a DJ's. The players' pages (mode_pages.py, crew_pages.py, the
DJ page), the admin's (mode_admin.py) and the API (api_modes.py) read the same answers, so a page and its call never
differ.

Every function runs on a worker thread (the request's connection: Site.connect) and answers plain dicts and lists, as
the API sends them.
"""

import os
import time

from opendmt3.server import crew_messages as cm
from opendmt3.server import grades
from opendmt3.server.services import activity, cards, files, mission_sets, missions, races
from opendmt3.server.services import catalog as cat
from opendmt3.server.services import crews as crw
from opendmt3.server.web.common import _levels

# The sets' kinds by the names the pages and the API give them.
KINDS = {"challenge": cm.CHALLENGE, "special": cm.SPECIAL, "crew": cm.CREW_MISSION}
KIND_NAMES = {number: name for name, number in KINDS.items()}
EFFECT_NAMES = {number: name for name, number in mission_sets.EFFECTS.items()}
# What a mission needs, in the order it is read: the score and the combo, then the judgements from the best down.
NEEDS_ORDER = ("score", "combo", "max_least", "cool_most", "good_most", "miss_most", "break_most", "all_combo", "perfect")
# The kept lists made of the missions' clears (cache.py): their newest is the clears' own; a set an admin changes counts
# one among the changes (records.changed).
NEWEST_CLEAR = ("SELECT MAX(id) FROM mission_clears", ())
# A crew's page shows its newest races, a DJ's their newest missions.
RACES_SHOWN, CLEARS_SHOWN = 6, 8


def _stage(songs, stage):
    """One stage of a mission or a course: its song and chart, and the effects on it by their names."""
    return {"song": stage["song"], "title": cat.title(songs, stage["song"]), "pattern": stage["pattern"],
            "level": cat.level(songs, stage["song"], races.POP, stage["pattern"]),
            "effects": [EFFECT_NAMES[effect] for effect in stage["effects"] if effect != cm.NO_EFFECT]}


def _mission(songs, mission, cleared):
    """One mission as everyone sees it: its stages, what it needs, what it earns, and how many players cleared it."""
    return {"number": mission["number"], "title": mission["title"],
            "stages": [_stage(songs, stage) for stage in mission["stages"]],
            # As the calls that make one take it, in the order it is read (ALL COMBO and PERFECT PLAY are asked or not).
            "needs": {name: True if name in ("all_combo", "perfect") else mission["needs"][name]
                      for name in NEEDS_ORDER if name in mission["needs"]},
            "first": {"max_points": mission["first"][0], "crew_points": mission["first"][1]},
            "again": {"max_points": mission["again"][0], "crew_points": mission["again"][1]},
            "people": mission["people"] or None, "cleared": cleared.get(mission["number"], 0)}


def _set(songs, each, cleared):
    return {"key": each["key"], "kind": KIND_NAMES[each["kind"]], "source": each["source"], "title": each["title"],
            "words": each["words"], "level": each["level"], "picture": each["picture"] or None, "starts": each["starts"],
            "ends": each["ends"],
            "missions": [_mission(songs, mission, cleared) for mission in each["missions"]]}


def _sets(site, connection, now):
    """The sets a player finds in the game now, kept until a mission is cleared or a set changes, for this song list and
    this week: (what the pages show, the service's own)."""
    songs, stamp = cat.load(site.data_dir), files.stamp(os.path.join(site.data_dir, cat.FILE))

    def make():
        store = missions.Missions(connection)
        own = store.sets(songs, now)
        cleared = store.cleared_by([m["number"] for each in own for m in each["missions"]])
        return {"shown": [_set(songs, each, cleared) for each in own], "own": own}
    # How many of the moments a special set starts or ends at have gone by: the lists are others from each on.
    gone = sum(moment <= now for row in connection.execute(
        "SELECT starts, ends FROM mission_sets WHERE starts IS NOT NULL AND ends IS NOT NULL") for moment in row)
    return site.lists.get(connection, ("missions", activity.week_start(now), gone, stamp), make, newest=NEWEST_CLEAR)


def _cleared(row):
    """A clear as the pages show it: the score, the rank, the max combo and the trophy of the player's best."""
    counts = [int(count) for count in row["counts"].split(",")]
    return {"score": row["score"], "combo": row["combo"], "rank": grades.name(row["grade"]),
            "trophy": grades.TROPHIES[row["trophy"]], "accuracy": grades.accuracy(counts), "at": row["at"]}


def level_of(site, player):
    """A player's level as the ranking by level has it; 1 before any experience."""
    return next((row["level"] for row in _levels(site) if row["player"] == player), 1)


def songs_there(site):
    """What the server has read for the missions: the sets' pictures (their numbers), and POP's charts at all."""
    return {"set_pictures": sorted(cards.numbers(cards.load(site.data_dir), cards.MISSION)),
            "charts": any(any(song.get("speed") or ()) for song in cat.load(site.data_dir).values())}


def players_sets(site, viewer, now=None):
    """CREW CHALLENGE as a player finds it: this week's bounds, their level, their crew (its badge, what it earns more
    this week) and every set, each mission with their own best ("mine", None before they cleared it) and, a crew mission,
    who of their crew cleared it ("members")."""
    from opendmt3.server.web import crew_views
    now = time.time() if now is None else now
    connection = site.connect()
    try:
        made = _sets(site, connection, now)
        store = missions.Missions(connection)
        bests = store.bests(viewer["id"])
        row = crw.Crews(connection).of(viewer["id"])
        members, crew = {}, None
        if row is not None:
            members = store.crew_clears(row["id"], [m["number"] for each in made["own"] for m in each["missions"]
                                                    if each["kind"] == cm.CREW_MISSION])
            crew = dict(crew_views.badge(cards.load(site.data_dir), row["id"], row["name"], row["plate"], row["pattern"]),
                        bonus=store.bonus(row["id"], made["own"]))
    finally:
        connection.close()
    level = level_of(site, viewer["id"])
    sets = []
    for each in made["shown"]:
        shown = []
        for mission in each["missions"]:
            best = bests.get(mission["number"])
            mine = dict(_cleared(best), times=best["times"]) if best is not None else None
            entry = dict(mission, mine=mine)
            if each["kind"] == "crew":
                entry["members"] = [{"player": who["player"], "dj_name": who["dj_name"], "at": who["at"]}
                                    for who in members.get(mission["number"], ())]
                entry["done"] = len(entry["members"]) >= mission["people"]
            shown.append(entry)
        sets.append(dict(each, missions=shown, open=level >= each["level"],
                         done=sum(1 for mission in shown if mission["mine"])))
    return {"week": {"starts": activity.week_start(now), "ends": activity.week_start(now, -1)}, "level": level,
            "crew": crew, "crew_bonus": missions.CREW_BONUS, "sets": sets}


# --------------------------------------------------------------------------------------------- an admin's


def admin_sets(site, now=None):
    """Every set for an admin, the hidden, the past and the coming too: as the players' with "shown", "playing" (whether
    the game is sent it now, each mission too: it lists a few crew missions and no more), and for a set made here who made it
    and when."""
    now = time.time() if now is None else now
    songs = cat.load(site.data_dir)
    connection = site.connect()
    try:
        store = missions.Missions(connection)
        every = store.sets(songs, now, everything=True)
        playing = {m["number"] for each in store.sets(songs, now) for m in each["missions"]}
        cleared = store.cleared_by([m["number"] for each in every for m in each["missions"]])
    finally:
        connection.close()
    out = []
    for each in every:
        shown = dict(_set(songs, each, cleared), shown=each["shown"], made_by=each.get("made_by"),
                     made_at=each.get("made_at"), playing=any(m["number"] in playing for m in each["missions"]))
        for entry, mission in zip(shown["missions"], each["missions"]):
            # A mission made here by the number its changes name it by; whether POP still has its charts.
            entry["id"], entry["playing"] = mission.get("id"), mission["number"] in playing
            entry["playable"] = all(
                (songs.get(s["song"], {}).get("speed") or [0] * 4)[s["pattern"] - 1] for s in mission["stages"])
        out.append(shown)
    return out


def figures(site, now=None):
    """What the players (a banned one aside, as everywhere) did with the missions: how many cleared one at least, and this
    week's clears, a DJ's of a mission counted once as a set's own are."""
    connection = site.connect()
    try:
        players = connection.execute(
            "SELECT COUNT(DISTINCT c.account_id) FROM mission_clears AS c JOIN accounts AS a ON a.id = c.account_id"
            " WHERE a.disabled = 0").fetchone()[0]
        week = connection.execute(
            "SELECT COUNT(*) FROM (SELECT DISTINCT c.account_id, c.mission FROM mission_clears AS c JOIN accounts AS a"
            " ON a.id = c.account_id WHERE a.disabled = 0 AND c.at >= ?) AS cleared",
            (activity.week_start(time.time() if now is None else now),)).fetchone()[0]
        return {"players": players, "clears_week": week}
    finally:
        connection.close()


def admin_set(site, key, now=None):
    """One set of admin_sets(), or None."""
    return next((each for each in admin_sets(site, now) if each["key"] == key), None)


def charts(site):
    """The songs a mission's stages are picked from, by title: each with POP's level on each pattern (0: no such chart)."""
    songs = cat.load(site.data_dir)
    out = []
    for number, song in songs.items():
        speed = song.get("speed") or [0] * 4
        if any(speed):
            out.append({"song": number, "title": cat.title(songs, number), "composer": song.get("composer", ""),
                        "levels": [level if at else 0 for level, at in zip(song["pop"], speed)],
                        "jacket": cat.jacket_path(site.data_dir, number) is not None})
    out.sort(key=lambda song: (song["title"].lower(), song["song"]))
    return out


# ------------------------------------------------------------------------------------------------ races


def _race(row, crews):
    """One race: whose ("listed": a DJ with a page, as a banned one is not), against whom (a crew of this server by its number
    while it is here), and how it ended."""
    crew = row["opponent"] - races.CREWS_FROM if row["kind"] == cm.CREW_RACE and row["opponent"] >= races.CREWS_FROM else None
    return {"at": row["at"], "player": row["account_id"], "dj_name": row["dj_name"],
            "listed": not row["disabled"], "kind": "crew" if row["kind"] == cm.CREW_RACE else "member",
            "opponent": {"name": row["opponent_name"], "crew": crew if crew in crews else None,
                         "player": row["opponent"] if row["kind"] == cm.MEMBER_RACE else None},
            "won": bool(row["won"]), "score": row["score"], "opponent_score": row["opponent_score"]}


def _crews_here(connection, rows):
    """The numbers of the crews raced that are still on this server."""
    asked = sorted({row["opponent"] - races.CREWS_FROM for row in rows
                    if row["kind"] == cm.CREW_RACE and row["opponent"] >= races.CREWS_FROM})
    if not asked:
        return set()
    return {row[0] for row in connection.execute("SELECT id FROM crews WHERE id IN (%s)" % ", ".join("?" * len(asked)),
                                                 asked)}


def crew_race(site, connection, crew_id):
    """A crew in CREW RACE, for its page: the course others race (its best member's; None before any), how many races its
    members won and lost, and the newest."""
    songs, store = cat.load(site.data_dir), races.Races(connection)
    course = store.crew_course(crew_id, songs)
    if course is not None:
        course = {"player": course["player"], "dj_name": course["dj_name"], "score": course["score"], "at": course["at"],
                  "stages": [dict(_stage(songs, stage), score=stage["score"]) for stage in course["stages"]]}
    won, lost = store.totals(crew_id=crew_id)
    rows = store.recent(crew_id=crew_id, limit=RACES_SHOWN)
    crews = _crews_here(connection, rows)
    return {"course": course, "won": won, "lost": lost, "recent": [_race(row, crews) for row in rows]}


def crew_races(site, crew_id, page, per):
    """A page of a crew's races, newest first, with the ways either side as a crew's ledger has them (crew_views.ledger);
    None when there is no such crew."""
    connection = site.connect()
    try:
        if crw.Crews(connection).by_id(crew_id) is None:
            return None
        store = races.Races(connection)
        rows = store.recent(crew_id=crew_id, limit=per, offset=(page - 1) * per)
        crews = _crews_here(connection, rows)
        won, lost = store.totals(crew_id=crew_id)
        last = max(1, -(-(won + lost) // per))
        return {"crew": crew_id, "won": won, "lost": lost, "races": [_race(row, crews) for row in rows], "page": page,
                "newer": page > 1, "older": page < last, "last_page": last, "past": page > last}
    finally:
        connection.close()


def dj_modes(site, player):
    """A DJ in the two modes: the crew races they won and lost, the missions they cleared and the newest clears of them;
    for their page and GET /api/v1/djs/{player}."""
    connection = site.connect()
    try:
        won, lost = races.Races(connection).totals(account_id=player)
        store = missions.Missions(connection)
        rows = store.recent(player, CLEARS_SHOWN)
        count, every = connection.execute("SELECT COUNT(DISTINCT mission), COUNT(*) FROM mission_clears WHERE account_id = ?",
                                          (player,)).fetchone()
    finally:
        connection.close()
    return {"races": {"won": won, "lost": lost}, "missions": count, "clears_all": every,
            "clears": [dict(_cleared(row), mission=row["mission"], title=row["title"],
                            kind=KIND_NAMES.get(row["kind"], "challenge")) for row in rows]}
