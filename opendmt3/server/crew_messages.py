"""The messages of the game's two crew modes, CREW RACE and CREW CHALLENGE: what the server sends for them to have anything
in them (the crews to race, the missions), and the results they end with.

Both modes play three stages of POP's charts. A race is against three stages someone played before: the game is given how
many notes of each were judged how, and plays them beside the player's own, note by note. A mission is three stages with
something to reach in them.

Each field here was seen on the game's screen with numbers told apart from each other, and each result was read beside the
result screen it came with.
"""

import struct

from opendmt3.server import grades
from opendmt3.server.messages import NUMBER_MOST, _put_wide, blank

STAGES = 3
NO_EFFECT = -1
# The kinds a race and a mission have in the game's own lists and results.
CREW_RACE, MEMBER_RACE = 1, 2
CREW_MISSION, CHALLENGE, SPECIAL = 7, 9, 10
# What a crew's bonus is on (crew_bonus).
BONUS_EXPERIENCE, BONUS_POINTS, BONUS_GAUGE = 1, 2, 3
ROW_HEADERS = {CREW_MISSION: 0x80, CHALLENGE: 0x7F, SPECIAL: 0x81}
# The judgements a mission's conditions name, in the order they are in its message, each with its place in a play's seven
# counts (none, BREAK, MISS, GOOD, COOL, MAX, MAX during a fever).
JUDGED = ("max", "cool", "good", "miss", "break")


# ------------------------------------------------------------------------------------------------ races


def _course(msg, at, stages):
    """A race's three stages: the songs, the patterns, the speeds, the seven judgement counts of each, its four effects."""
    for i, stage in enumerate(stages):
        struct.pack_into("<I", msg, at + 4 * i, stage["song"])
        msg[at + 12 + i], msg[at + 15 + i] = stage["pattern"], stage["speed"]
        struct.pack_into("<7I", msg, at + 18 + 28 * i, *stage["counts"])
        struct.pack_into("<4b", msg, at + 102 + 4 * i, *stage["effects"])


def race_crew(number, crew):
    """0x20: a crew to race (CREW MATCH), known by `number` in the result. crew: {"id", "name", "emblem", "points", "place",
    "before" (its place the week before), "dj", "icon", "title", "comment", "exp", "wins", "stages"}: the crew, and the DJ
    whose three stages are raced."""
    msg = blank(0x20)
    struct.pack_into("<II", msg, 8, number, crew["id"])
    # All ten places may hold letters: the game reads the field by its size.
    _put_wide(msg, 16, 10, crew["name"], closed=False)
    struct.pack_into("<IIII", msg, 36, crew["emblem"], min(crew["points"], 0x7FFFFFFF), crew["place"], crew["before"])
    struct.pack_into("<II", msg, 52, crew["exp"], crew["wins"])
    _put_wide(msg, 60, 9, crew["dj"])
    struct.pack_into("<II", msg, 78, crew["icon"], crew["title"])
    _put_wide(msg, 86, 12, crew["comment"], closed=False)
    _course(msg, 110, crew["stages"])
    return bytes(msg)


def race_member(number, member):
    """0x21: a member of the player's own crew to race (MEMBER MATCH): {"dj", "icon", "title", "comment", "exp", "wins",
    "stages"}."""
    msg = blank(0x21)
    struct.pack_into("<I", msg, 8, number)
    _put_wide(msg, 12, 9, member["dj"])
    struct.pack_into("<II", msg, 30, member["icon"], member["title"])
    _put_wide(msg, 38, 12, member["comment"], closed=False)
    struct.pack_into("<II", msg, 62, member["exp"], member["wins"])
    _course(msg, 70, member["stages"])
    return bytes(msg)


def race_crew_record(number, won, lost, rate):
    """0x76: how the player's crew did against a crew before: races won and lost, and the share of them won (0 to 1)."""
    msg = blank(0x76)
    struct.pack_into("<IIIf", msg, 8, number, won, lost, rate)
    return bytes(msg)


def race_member_record(number, won, lost, rate):
    """0x77: how the player did against a member of their crew: races won and lost, and whether they win most of them."""
    msg = blank(0x77)
    struct.pack_into("<IIIi", msg, 8, number, won, lost, int(rate))
    return bytes(msg)


def race_result(msg):
    """0x73 (CREW MATCH) and 0x72 (MEMBER MATCH) at a race's end: {"kind", "user", "opponent" (the number it was sent
    with), "scores" and "opponent_scores" (a stage each, without the bonus), "bonus", "opponent_bonus", "won", "raw"}."""
    user, opponent = struct.unpack_from("<II", msg, 8)
    mine, theirs = struct.unpack_from("<3I", msg, 16), struct.unpack_from("<3I", msg, 28)
    bonus, their_bonus = struct.unpack_from("<II", msg, 40)
    return {"kind": CREW_RACE if msg[0] == 0x73 else MEMBER_RACE, "user": user, "opponent": opponent,
            "scores": list(mine), "opponent_scores": list(theirs), "bonus": bonus, "opponent_bonus": their_bonus,
            "won": bool(msg[48]), "raw": bytes(msg[12:])}


# --------------------------------------------------------------------------------------------- missions


def mission(number, title, stages, needs, first, again):
    """0x7D: a mission: its three stages ({"song", "pattern", "speed", "effects"}), what it needs (missions.NEEDS) and what
    it earns, the first time and again: (MAX points, crew MAX points)."""
    msg = blank(0x7D)
    struct.pack_into("<I", msg, 8, number)
    _put_wide(msg, 12, 255, title)
    for i, stage in enumerate(stages):
        struct.pack_into("<I", msg, 524 + 4 * i, stage["song"])
        struct.pack_into("<I", msg, 536 + 4 * i, stage["speed"])
        struct.pack_into("<H", msg, 548 + 2 * i, stage["pattern"])
        struct.pack_into("<4h", msg, 554 + 8 * i, *stage["effects"])
    for i, judged in enumerate(JUDGED):
        # At least this many, at most this many; 0 asks nothing.
        struct.pack_into("<II", msg, 580 + 8 * i, needs.get(judged + "_least", 0), needs.get(judged + "_most", 0))
    struct.pack_into("<II", msg, 620, needs.get("combo", 0), needs.get("score", 0))
    msg[628], msg[629] = bool(needs.get("all_combo")), bool(needs.get("perfect"))
    struct.pack_into("<4I", msg, 632, first[0], first[1], again[0], again[1])
    # No gift (its kind and number): a 0 is the game's first icon.
    struct.pack_into("<2i", msg, 648, -1, -1)
    return bytes(msg)


def mission_set(number, title, level, icon, picture, words):
    """0x7E: a set of missions: its title, the level a player needs for it, its pictures and its words."""
    msg = blank(0x7E)
    struct.pack_into("<I", msg, 8, number)
    _put_wide(msg, 12, 255, title)
    struct.pack_into("<III", msg, 524, level, icon, picture)
    _put_wide(msg, 536, 1000, words)
    return bytes(msg)


def mission_row(kind, number, first, second, new=False, start="", end=""):
    """A mission's place in the game's lists, by its number: 0x80 a crew mission (`first`: how many of the crew clear it;
    `second` 0), 0x7F a challenge and 0x81 a special one (`first`: its set, `second`: its place in it, from 1; a special
    one's first and last moment as text, always both: the game closes on an empty one as it opens the special missions)."""
    if kind == SPECIAL and not (start and end):
        raise ValueError("a special mission has a first and a last moment")
    msg = blank(ROW_HEADERS[kind])
    msg[8] = bool(new)
    struct.pack_into("<IIII", msg, 9, number, number, first, second)
    for at, text in ((25, start), (285, end)):
        msg[at:at + len(text)] = text.encode("ascii")
    return bytes(msg)


def crew_bonus(kind, percent):
    """0x8E: what all of the crew missions together bring, in per cent, as the game says over their list: 1 experience, 2 MAX
    points, 3 the gauge. Words alone (the server adds the points), and the first one a link is sent stays."""
    msg = blank(0x8E)
    struct.pack_into("<II", msg, 8, kind, percent)
    return bytes(msg)


def mission_cleared(number, user, kind, mission_number, clear):
    """0x8C: a mission the player cleared before (its CLEAR mark), with that result: {"counts" (a play's seven), "all_combo",
    "perfect", "fever", "bonus", "grade", "score", "combo"}."""
    msg = blank(0x8C)
    struct.pack_into("<II", msg, 8, number, user)
    msg[16] = kind
    none, missed, miss, good, cool, judged_max, fever_max = clear["counts"]
    struct.pack_into("<6I", msg, 17, mission_number, judged_max + fever_max, cool, good, miss, missed)
    msg[41], msg[42] = bool(clear["perfect"]), bool(clear["all_combo"])
    struct.pack_into("<5I", msg, 43, clear["fever"], clear["bonus"], clear["grade"], min(clear["score"], NUMBER_MOST),
                     clear["combo"])
    return bytes(msg)


def crew_mission_clear(number, mission_number, dj, comment):
    """0x8D: one of the crew who cleared a crew mission: the DJ's name and their card's comment."""
    msg = blank(0x8D)
    struct.pack_into("<III", msg, 8, number, mission_number, number)
    _put_wide(msg, 20, 18, dj)
    _put_wide(msg, 56, 40, comment)
    return bytes(msg)


def mission_result(msg):
    """0x82 at a mission's end: {"user", "crew", "kind", "mission", "counts" (a play's seven: the fever's MAX are in MAX),
    "all_combo", "perfect", "fever", "bonus", "grade", "score" (with its bonuses), "combo", "raw"}."""
    user, crew, kind, number = struct.unpack_from("<4I", msg, 12)
    # GOOD before COOL here, as in a stage's own count; the needs (0x7D) and an earlier clear (0x8C) have COOL first.
    judged_max, good, cool, miss, missed = struct.unpack_from("<5I", msg, 28)
    fever, bonus, grade, points, combo = struct.unpack_from("<5I", msg, 52)
    return {"user": user, "crew": crew, "kind": kind, "mission": number,
            "counts": [0, missed, miss, good, cool, judged_max, 0], "perfect": bool(msg[48]), "all_combo": bool(msg[49]),
            "fever": fever, "bonus": bonus, "grade": min(grade, len(grades.NAMES) - 1), "score": points + fever + bonus,
            "combo": combo, "raw": bytes(msg[12:])}
