"""A made-up history for the load test: a song list, players, cabinets, play sessions and plays, crews and their crew
points, written through the server's own schema into a data folder before the server starts. No game files: the songs
are numbers with made-up titles and levels, and the DJ cards' tables (the experience a chart's level earns, the levels,
the crew points a mode earns) are made up too, so the cards have levels and the crews earn points.

As a server's history grows: players' activity and the songs' popularity fall off like a power law (a few play most),
the modes as players choose them (STAR 45 %, POP 40 %, CLUB 15 %), patterns 1 to 4, scores that rise with a player's
skill, each with the rank, the trophy and the max combo that go with it, three stages a session (a CLUB session's one set),
spread over half a year. CREWS crews hold CREW_SHARE of the
players, five each, made in the history's first month; each session of a member earns their crew the mode's bonus by
the made-up table, as the server counts it, so the ledger holds a row a member's session. The same seed makes the same
history.

  python tests/e2e/load/history.py DATA_DIR [--plays 300000] [--players 1000] [--crews 120]
"""

import argparse
import json
import os
import random
import sys
import time

# Run from the repository root (python tests/e2e/load/history.py).
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from opendmt3.server import db, grades, messages  # noqa: E402
from tests.e2e.web.results import SPEEDS  # noqa: E402

SONGS = 180                 # about as many as the game's song list
CABINETS = 60               # cabinets the history was played on
DAYS = 180                  # how far back the history goes
MODES, MODE_WEIGHTS = (0, 1, messages.CLUB), (45, 40, 15)
SETS = 39                   # about as many as the game's CLUB sets
CREWS = 120                 # crews, made in the history's first month
CREW_SHARE = 0.6            # the players in a crew
CREW_SIZE = 5               # a crew's members from the history (a crew holds 30)
# What a play's result says, the same of each: its judgements, and its record with the speed of its pattern (a POP one can be
# raced; a CLUB set has none).
COUNTS = "0,5,9,20,60,400,0"
RECORDS = {pattern: bytes(6) + bytes([speed]) + bytes(messages.RECORD_SIZE - 7)
           for pattern, speed in {messages.SET_PATTERN: 0, **SPEEDS}.items()}
CREW_RACES = 20000          # crew races
CLEARS = 40000              # missions cleared
# The made-up DJ card tables (cards.py's form, no pictures): the experience a clear earns by its pattern and rank, 98
# levels' bounds (as the game's 99), and the crew points a session earns by mode, its first five rows' win, loss and
# challenge bonuses (the server counts the win's).
POINTS = {str(pattern): [max(1, 9 + pattern - rank // 3) for rank in range(len(grades.NAMES))]
          for pattern in messages.PATTERNS}
CREW_POINTS = [[12, 0, 0], [12, 0, 0], [10, 0, 0], [20, 13, 5], [15, 0, 0]]


def levels():
    """98 made-up level bounds, each step 20 more than the one before (12, 42, 92, ...), as the seed's first ones."""
    out, total, step = [12], 12, 30
    for _ in range(97):
        # Each level's experience past the one before is 20 more than that one's.
        total += step
        out.append(total)
        step += 20
    return out


def card_tables(data):
    """The made-up DJ card tables where the server reads them (cards.json): no pictures, so the cards have levels and
    the crews earn points, and every emblem is the basic one."""
    from opendmt3.server.services import cards
    with open(os.path.join(data, cards.FILE), "w") as f:
        json.dump({"icon": [], "plate": [], "pattern": [], "points": POINTS, "levels": levels(),
                   "crew_points": CREW_POINTS}, f)


def song_list(data):
    """A song list of SONGS made-up songs (the server's catalog.json form), so the server checks results and sends
    first places as it does with a real one; each chart with a made-up level (STAR's and POP's four patterns, rising
    with the pattern) and speed, so the cards' experience and By song's levels are counted as with a real one, and the
    server makes its missions."""
    with open(os.path.join(data, "catalog.json"), "w") as f:
        json.dump({"songs": [{"number": n, "title": "Song %d" % n, "composer": "Nobody",
                              "star": [1 + n % 5, 4 + n % 5, 7 + n % 6, 10 + n % 6],
                              "pop": [2 + n % 5, 5 + n % 5, 8 + n % 6, 11 + n % 5], "speed": list(SPEEDS.values())}
                             for n in range(1, SONGS + 1)],
                   "sets": [{"number": n, "name": "set%d" % n, "title": "Set %d" % n, "stages": 4}
                            for n in range(1, SETS + 1)]}, f)


def make(data, plays=300000, players=1000, secret=None, seed=42, crews=CREWS, members=()):
    """Write the history into the database in `data` (made or upgraded by the server's own code): `players` accounts
    named H0000 and on (all with the one stored `secret`, a hash made by the caller: they never sign in), `plays`
    plays, and `crews` crews of CREW_SHARE of the players with the crew points of their sessions; `members`, accounts
    of the caller's (the load test's cabinets' players), join the crews too, one after another. Returns how many plays
    the database has."""
    song_list(data)
    card_tables(data)
    rng = random.Random(seed)
    connection = db.connect(os.path.join(data, "openDMT3.sqlite"))
    try:
        now = int(time.time())
        start = now - DAYS * 86400
        connection.execute("BEGIN")
        first = connection.execute("SELECT COALESCE(MAX(id), 0) FROM accounts").fetchone()[0] + 1
        connection.executemany(
            "INSERT INTO accounts (login_id, login_key, password, dj_name, dj_key, card, created_at, last_login)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [("H%04d" % i, "h%04d" % i, secret, "DJ H%04d" % i, "dj h%04d" % i, "9%019d" % i, start,
              now - rng.randrange(7 * 86400))
             for i in range(players)])
        hosts = ["10.1.%d.%d" % (c // 200, c % 200 + 10) for c in range(CABINETS)]
        connection.executemany(
            "INSERT OR IGNORE INTO cabinets (machine_key, name, version, address, first_seen, last_seen)"
            " VALUES (?, ?, ?, ?, ?, ?)", [(h, None, "1.0", h, start, now - rng.randrange(3600)) for h in hosts])
        ids = list(range(first, first + players))
        # A few play most: the k-th most active player plays about 1/k^0.9 as much as the first.
        activity = [1.0 / (k + 1) ** 0.9 for k in range(players)]
        popularity = [1.0 / (k + 1) ** 0.8 for k in range(SONGS)]
        skill = {a: rng.uniform(0.3, 1.0) for a in ids}
        session = connection.execute("SELECT COALESCE(MAX(id), 0) FROM sessions").fetchone()[0]
        sessions, rows = [], []
        for n in range(0, plays, 3):
            player = rng.choices(ids, activity)[0]
            at = start + rng.randrange(DAYS * 86400)
            session += 1
            sessions.append((session, rng.choice(hosts), player, at, at + 600))
            mode = rng.choices(MODES, MODE_WEIGHTS)[0]
            for k in range(min(1 if mode == messages.CLUB else 3, plays - n)):
                score = int(min(300000, max(1000, rng.gauss(skill[player] * 260000, 25000))))
                if mode == messages.CLUB:
                    # A set's four stages added up.
                    song, pattern, score = messages.SETS_FROM + rng.randint(1, SETS), messages.SET_PATTERN, score * 4
                    grade = grades.set_grade(score)
                else:
                    song, pattern = rng.choices(range(1, SONGS + 1), popularity)[0], rng.randint(1, 4)
                    grade = grades.grade(1, score, (0,) * 7)
                rows.append((player, hosts[0], mode, song, pattern, score, COUNTS, RECORDS[pattern],
                             at + 120 * k, session, score // 1000, grades.trophy(grade), grade))
        connection.executemany("INSERT INTO sessions (id, cabinet, account_id, started_at, ended_at)"
                               " VALUES (?, ?, ?, ?, ?)", sessions)
        connection.executemany("INSERT INTO plays (account_id, cabinet, mode, song, pattern, score, counts, record,"
                               " played_at, session_id, combo, trophy, grade)"
                               " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        if crews:
            crew_rows(connection, rng, ids, sessions, start, crews, list(members))
            mode_rows(connection, rng, data, ids, now)
        connection.execute("COMMIT")
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        return connection.execute("SELECT COUNT(*) FROM plays").fetchone()[0]
    finally:
        connection.close()


def crew_rows(connection, rng, ids, sessions, start, crews, members):
    """`crews` crews (named Crew 001 and on) of CREW_SIZE players each, CREW_SHARE of the history's players picked at
    random, the first of each its leader, made in the history's first month; `members` (accounts of the caller's) after
    them, one a crew in turn; then a ledger row for each session of a member after they joined: its mode's win bonus
    (CREW_POINTS), from the server's count, at the session's end. Inside the caller's transaction."""
    chosen = rng.sample(ids, min(len(ids), int(len(ids) * CREW_SHARE), crews * CREW_SIZE))
    joined = {}
    for n in range(crews):
        made = start + rng.randrange(30 * 86400)
        # Its name and the name's key beside it, as the program writes them (ASCII letters lowered: crews.name_key).
        name = "Crew %03d" % (n + 1)
        crew = connection.execute("INSERT INTO crews (name, name_key, plate, pattern, members_most, created_at)"
                                  " VALUES (?, ?, 1, 1, 30, ?)", (name, name.lower(), made)).lastrowid
        for k, account in enumerate(chosen[n * CREW_SIZE:(n + 1) * CREW_SIZE]):
            connection.execute("INSERT INTO crew_members (account_id, crew_id, role, joined_at) VALUES (?, ?, ?, ?)",
                               (account, crew, "leader" if k == 0 else "member", made))
            joined[account] = (crew, made)
        # The caller's accounts, one a crew in turn, joined at once (their sessions come during the run).
        for account in members[n::crews]:
            connection.execute("INSERT INTO crew_members (account_id, crew_id, role, joined_at) VALUES (?, ?, ?, ?)",
                               (account, crew, "member", made))
    # A row each session of a member earned their crew, from the day they joined (the session's mode is its plays').
    modes = dict(connection.execute("SELECT session_id, MIN(mode) FROM plays GROUP BY session_id").fetchall())
    rows = []
    for session, _, player, at, ended in sessions:
        crew = joined.get(player)
        mode = modes.get(session)
        if crew is None or at < crew[1] or mode is None or mode >= len(CREW_POINTS):
            continue
        rows.append((crew[0], player, session, CREW_POINTS[mode][0], ended))
    connection.executemany("INSERT INTO crew_points (crew_id, account_id, session_id, points, max_points, source, at)"
                           " VALUES (?, ?, ?, ?, 0, 'server', ?)", rows)


def mode_rows(connection, rng, data, ids, now):
    """The crew modes' part, inside the caller's transaction: each player's best POP session their race course, as the server
    has them, CREW_RACES races of crews' members against other crews, and CLEARS cleared missions of the server's own sets."""
    from opendmt3.server.services import catalog, mission_sets, races
    connection.execute(db._COURSES_FILLED)
    crew_of = dict(connection.execute("SELECT account_id, crew_id FROM crew_members").fetchall())
    crews = sorted(set(crew_of.values()))
    racers = sorted(crew_of)
    rows = []
    for _ in range(CREW_RACES):
        player, other = rng.choice(racers), rng.choice(crews)
        rows.append((player, crew_of[player], 1, races.CREWS_FROM + other, "Crew %03d" % other, rng.randrange(2),
                     rng.randint(500000, 880000), rng.randint(500000, 880000), now - rng.randrange(60 * 86400)))
    connection.executemany("INSERT INTO race_results (account_id, crew_id, kind, opponent, opponent_name, won, score,"
                           " opponent_score, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    songs = catalog.load(data)
    made = [(m, each["kind"]) for each in mission_sets.starter(songs) + mission_sets.weekly(songs, now)
            for m in each["missions"]]
    rows = []
    for _ in range(CLEARS):
        (mission, kind), player = rng.choice(made), rng.choice(ids)
        rows.append((player, crew_of.get(player), mission["number"], kind, mission["title"], rng.randint(600000, 880000),
                     rng.randint(50, 900), 0, rng.randint(0, 6), "0,5,9,20,60,600,0", now - rng.randrange(60 * 86400)))
    connection.executemany("INSERT INTO mission_clears (account_id, crew_id, mission, kind, title, score, combo, trophy,"
                           " grade, counts, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("data")
    parser.add_argument("--plays", type=int, default=300000)
    parser.add_argument("--players", type=int, default=1000)
    parser.add_argument("--crews", type=int, default=CREWS)
    args = parser.parse_args()
    from opendmt3.server.services import accounts
    os.makedirs(args.data, exist_ok=True)
    started = time.monotonic()
    secret = accounts._hash(accounts.game_digest("never signs in"))
    total = make(args.data, args.plays, args.players, secret, crews=args.crews)
    print("%d plays in %s (%.1f s)" % (total, args.data, time.monotonic() - started))


if __name__ == "__main__":
    main()
