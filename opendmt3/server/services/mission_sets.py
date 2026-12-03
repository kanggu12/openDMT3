"""CREW CHALLENGE's missions the server makes by itself from its song list, so the mode has something to play from the first
day with nothing to set up (services/missions.py adds the sets an admin made and keeps the clears).

Nothing of the game has missions in it: its own service sent them.

- The starter sets: from the charts' levels, the same on every server with the same songs, for good.
- This week's: a special set and the crew missions, made the same way from the week's first day, new every Monday.

A mission is {"number", "kind", "set" (its set's number, 0 for a crew mission), "place" (from 1), "title", "stages", "needs",
"first" and "again" (what it earns: [MAX points, crew MAX points]), "people" (how many of the crew clear a crew mission, else
0)}; a set is {"number", "kind", "source", "key", "title", "words", "level", "picture", "starts", "ends", "missions"}. Numbers
name them to the game and in the clears: a set's is its own, a mission's is made of what it is, so one whose charts are others
since the song list changed is another mission, which nobody cleared yet.
"""

import hashlib

from opendmt3.server import crew_messages as cm
from opendmt3.server.services import activity

# Where the numbers of each source start: a week's sets have WEEK_ROOM of them from its days since 1970; the missions made
# here are MADE_ROOM from MADE_FROM (a number of the game's is below 2,147,483,648).
WEEK_FROM, WEEK_ROOM, ADMIN_FROM = 100_000, 20, 10_000_000
MADE_FROM = MADE_ROOM = 1_000_000_000
# Where a set comes from.
STARTER, WEEK, ADMIN = "starter", "week", "admin"
# The key of this week's crew missions (the other sets' are with them below).
CREW_KEY = "crew"
DAY = 86400
# What a mission may need, each with the most it may say: judgements at least or at most this many, a max combo, a score of
# the three stages together, no BREAK and no MISS, MAX alone. (The game's "at least" of the judgements below MAX and its "at
# most" of MAX make no sense to ask.)
NEEDS = {"score": 900_000, "combo": 9999, "max_least": 9999, "cool_most": 9999, "good_most": 9999, "miss_most": 9999,
         "break_most": 9999, "all_combo": 1, "perfect": 1}
# The effects a stage may have on, one of each kind, by the game's numbers: the notes in other places, the notes going or
# coming into sight, the notes flickering or hidden, the way the time line goes.
EFFECTS = {"random": 0, "max_random": 1, "fade_out": 2, "fade_out_2": 3, "fade_in": 4, "fade_in_2": 5, "blink": 6,
           "blink_2": 7, "blind": 8, "right": 9, "outward": 10, "left": 11}
EFFECT_KINDS = ((0, 1), (2, 3, 4, 5), (6, 7, 8), (9, 10, 11))
PLAIN = [cm.NO_EFFECT] * 4

# The starter sets: (key, title, words, level needed, picture, missions), and each mission: (title, pattern, the
# lowest and highest level of its charts, needs, MAX points, crew MAX points, effects). A chart's levels run 1 to 8 on
# NORMAL, 3 to 11 on HARD and 5 to 12 on MAXIMUM.
SETS = (
    ("warm_up", "WARM UP", "Three easy stages at a time. Get through them and the next one waits.", 1, 1, (
        ("First touch", 1, 1, 2, {"score": 450_000}, 300, 10, PLAIN),
        ("Find the beat", 1, 2, 3, {"score": 600_000}, 300, 10, PLAIN),
        ("Hold on", 1, 2, 3, {"break_most": 30}, 350, 10, PLAIN),
        ("Clean hands", 1, 3, 4, {"score": 700_000}, 400, 15, PLAIN),
        ("Ready", 1, 3, 4, {"score": 750_000, "break_most": 10}, 500, 20, PLAIN))),
    ("steady", "STEADY", "The middle of NORMAL: longer phrases, fewer slips.", 2, 4, (
        ("Even pace", 1, 4, 5, {"score": 700_000}, 450, 15, PLAIN),
        ("No rush", 1, 4, 5, {"miss_most": 25}, 450, 15, PLAIN),
        ("Deep breath", 1, 5, 6, {"score": 720_000, "break_most": 20}, 500, 20, PLAIN),
        ("On the line", 1, 5, 6, {"score": 780_000}, 600, 20, PLAIN),
        ("Steady as it goes", 1, 6, 8, {"score": 780_000, "break_most": 10}, 700, 25, PLAIN))),
    ("step_up", "STEP UP", "HARD begins here.", 4, 6, (
        ("New ground", 2, 3, 5, {"score": 650_000}, 500, 20, PLAIN),
        ("Two hands", 2, 4, 5, {"score": 720_000}, 550, 20, PLAIN),
        ("Between the lines", 2, 5, 6, {"break_most": 25}, 600, 25, PLAIN),
        ("Higher", 2, 5, 6, {"score": 760_000}, 700, 25, PLAIN),
        ("Top of the stairs", 2, 6, 7, {"score": 780_000, "break_most": 15}, 900, 30, PLAIN))),
    ("sleight", "SLEIGHT OF HAND", "The notes fade, flicker and move. Trust your ears.", 5, 5, (
        ("Now you see it", 1, 3, 5, {"score": 600_000}, 500, 20, [cm.NO_EFFECT, 2, cm.NO_EFFECT, cm.NO_EFFECT]),
        ("Out of nowhere", 1, 3, 5, {"score": 600_000}, 500, 20, [cm.NO_EFFECT, 4, cm.NO_EFFECT, cm.NO_EFFECT]),
        ("Flicker", 1, 4, 6, {"score": 620_000}, 600, 25, [cm.NO_EFFECT, cm.NO_EFFECT, 6, cm.NO_EFFECT]),
        ("Shuffled", 1, 4, 6, {"score": 620_000}, 600, 25, [0, cm.NO_EFFECT, cm.NO_EFFECT, cm.NO_EFFECT]),
        ("All at once", 2, 4, 6, {"score": 600_000}, 900, 35, [0, 2, 6, cm.NO_EFFECT]))),
    ("hard_line", "HARD LINE", "The upper half of HARD.", 8, 7, (
        ("Dense", 2, 7, 8, {"score": 680_000}, 800, 30, PLAIN),
        ("Grip", 2, 7, 8, {"miss_most": 40}, 800, 30, PLAIN),
        ("Pressure", 2, 8, 9, {"score": 720_000}, 900, 35, PLAIN),
        ("Nerve", 2, 8, 9, {"score": 760_000, "break_most": 20}, 1100, 40, PLAIN),
        ("The hard line", 2, 9, 11, {"score": 760_000}, 1300, 45, PLAIN))),
    ("maximum", "MAXIMUM", "Every note the song has.", 12, 10, (
        ("Wide open", 3, 5, 7, {"score": 680_000}, 1000, 35, PLAIN),
        ("Full voice", 3, 7, 8, {"score": 700_000}, 1100, 40, PLAIN),
        ("Overdrive", 3, 8, 9, {"score": 720_000}, 1300, 45, PLAIN),
        ("Red line", 3, 9, 10, {"score": 740_000}, 1500, 50, PLAIN),
        ("The summit", 3, 10, 12, {"score": 760_000}, 2000, 60, PLAIN))),
    ("flawless", "FLAWLESS", "Nothing missed. Then nothing but MAX.", 6, 9, (
        ("Not one lost", 1, 1, 3, {"all_combo": 1}, 800, 30, PLAIN),
        ("Unbroken", 1, 3, 5, {"all_combo": 1}, 1000, 40, PLAIN),
        ("Unbroken, again", 2, 3, 6, {"all_combo": 1}, 1400, 50, PLAIN),
        ("Nothing but MAX", 1, 1, 2, {"perfect": 1}, 2000, 60, PLAIN),
        ("Flawless", 2, 3, 5, {"perfect": 1}, 2500, 80, PLAIN))),
)
# This week's special set, and the crew missions with how many of the crew clear each, in the same form.
WEEKLY = ("weekly", "THIS WEEK", "Three missions for this week alone. New ones every Monday.", 1, 2, (
    ("For everyone", 1, 2, 4, {"score": 650_000}, 700, 25, PLAIN),
    ("For the steady", 2, 5, 6, {"score": 720_000}, 1000, 35, PLAIN),
    ("For the brave", 3, 7, 9, {"score": 720_000}, 1500, 50, PLAIN)))
CREW_WEEKLY = (
    (("Side by side", 1, 2, 4, {"score": 600_000}, 400, 30, PLAIN), 2),
    (("All hands", 1, 4, 6, {"score": 700_000}, 600, 50, PLAIN), 3),
    (("As one", 2, 5, 7, {"score": 720_000}, 900, 80, PLAIN), 4))


def _order(seed, song):
    """Where a song comes in an order drawn from `seed`: the same on every server and every Python."""
    return hashlib.sha256(("%s:%d" % (seed, song)).encode("ascii")).digest()


def _charts(songs, seed, pattern, low, high, used):
    """Three songs whose POP chart on `pattern` is of a level from `low` to `high`, drawn by `seed`, songs not `used` yet
    first; the levels are widened one by one while there are fewer. None when POP has not three such charts at all."""
    level = {number: song["pop"][pattern - 1] for number, song in songs.items()
             if song.get("speed") and song["speed"][pattern - 1] and song["pop"][pattern - 1]}
    if len(level) < cm.STAGES:
        return None
    while True:
        found = [number for number, each in level.items() if low <= each <= high]
        if len(found) >= cm.STAGES:
            break
        low, high = low - 1, high + 1
    drawn = sorted(found, key=lambda number: (number in used, _order(seed, number)))[:cm.STAGES]
    used.update(drawn)
    # The easiest first, as a session goes.
    return sorted(drawn, key=lambda number: (level[number], _order(seed, number)))


def _stages(songs, numbers, pattern, effects):
    return [{"song": number, "pattern": pattern, "speed": songs[number]["speed"][pattern - 1], "effects": list(effects)}
            for number in numbers]


def _number(seed, stages, needs):
    """The number of a mission made from `seed`, of the charts it has and what it needs: the same for the same on every
    server and every Python, another as soon as one of them is."""
    what = "%s %s %s" % (seed, [(s["song"], s["pattern"], s["effects"]) for s in stages], sorted(needs.items()))
    return MADE_FROM + int.from_bytes(hashlib.sha256(what.encode("ascii")).digest()[:8], "big") % MADE_ROOM


def _made(songs, seed, kind, set_number, specs, people=None):
    """The missions of one set's specs, their charts drawn from the song list (the same for the same seed and songs); those
    the song list has no charts for are left out."""
    out, used = [], set()
    for i, (title, pattern, low, high, needs, points, crew_points, effects) in enumerate(specs):
        own = "%s:%d" % (seed, i)
        numbers = _charts(songs, own, pattern, low, high, used)
        if numbers is None:
            continue
        stages = _stages(songs, numbers, pattern, effects)
        out.append({"number": _number(own, stages, needs), "kind": kind, "set": set_number, "place": len(out) + 1,
                    "title": title, "stages": stages, "needs": dict(needs),
                    # Again earns a fifth of the first time's.
                    "first": [points, crew_points], "again": [points // 5, crew_points // 5],
                    "people": people[i] if people else 0})
    return out


def starter(songs):
    """The starter sets this song list makes."""
    out = []
    for i, (key, title, words, level, picture, specs) in enumerate(SETS):
        number = (i + 1) * 100
        made = _made(songs, "openDMT3 " + key, cm.CHALLENGE, number, specs)
        if made:
            out.append({"number": number, "kind": cm.CHALLENGE, "source": STARTER, "key": key, "title": title, "words": words,
                        "level": level, "picture": picture, "starts": None, "ends": None, "missions": made})
    return out


def weekly(songs, now):
    """This week's sets (the special one, then the crew missions'), from the week's first day to the next one's."""
    starts, ends = activity.week_start(now), activity.week_start(now, -1)
    day = starts // DAY
    number = WEEK_FROM + day * WEEK_ROOM
    key, title, words, level, picture, specs = WEEKLY
    week = {"source": WEEK, "starts": starts, "ends": ends}
    out = []
    special = _made(songs, "openDMT3 %s %d" % (key, day), cm.SPECIAL, number, specs)
    if special:
        out.append(dict(week, number=number, kind=cm.SPECIAL, key=key, title=title, words=words, level=level,
                        picture=picture, missions=special))
    crew = _made(songs, "openDMT3 crew %d" % day, cm.CREW_MISSION, 0, [spec for spec, _ in CREW_WEEKLY],
                 [people for _, people in CREW_WEEKLY])
    if crew:
        out.append(dict(week, number=number + 10, kind=cm.CREW_MISSION, key=CREW_KEY, title="CREW MISSION",
                        words="Clear them together.", level=1, picture=0, missions=crew))
    return out
