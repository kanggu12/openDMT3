"""Made-up site data for the web layout check (tests/e2e/web/run.sh): five accounts, a catalog of invented songs, backups of
every kind, a made-up installer, a notice of the longest length, maintenance on, the admin's API tokens with the
longest names, three crews with made-up emblems, their members (nine more made-up players), invites and points, and what
they did in the two crew modes (races, missions) with an admin's own sets.

    python tests/e2e/web/seed.py DATA_DIR      (inside the server image: the package is importable there)

BOSS is the admin; every password is pass1234. The names and titles are the widest the layout must take: a long
Korean DJ name, eight W's, a song title that wraps over lines, one in Korean, one never played. Nothing here comes
from the game.
"""

import io
import json
import os
import random
import sys
import time

import results

from opendmt3.server import crew_messages, db
from opendmt3.server.services import accounts, activity, records


def main(data):
    os.makedirs(data, exist_ok=True)
    connection = db.connect(os.path.join(data, "openDMT3.sqlite"))
    store = accounts.Accounts(connection)
    # Login ID, DJ name, admin.
    people = [("BOSS", "BOSS", True), ("NOVA", "DJ NOVA", False), ("RIO", "RIO", False),
              ("HANA", "가나다라마바사아", False), ("WWWWWWWW", "WWWWWWWW", False)]
    ids = {login: store.create(login, "pass1234", dj, is_admin=admin)["id"] for login, dj, admin in people}
    songs = [{"number": n, "name": "madeup%d" % n, "title": t, "genre": g, "composer": c, "star": [1 + n, 4 + n, 8 + n, 0],
              "pop": [2 + n, 5 + n, 9 + n, 12], "speed": [1, 2, 2, 0]} for n, t, c, g in (
        (1, "Made-up Opening Track", "Composer A", "Trance"),
        (2, "Another Invented Song", "Composer B", "Pop"),
        (3, "가상의 노래 제목", "작곡가 C", "Ballad"),
        (4, "An Extremely Long Made-up Song Title That Wraps Over Lines (Extended Mix)", "Composer D", "Rock"),
        (5, "Unplayed Example", "Composer E", "House"))]
    # CLUB's sets: one with a title that wraps, one never played, one of a single long song.
    sets = [{"number": n, "name": "madeupset%d" % n, "title": t, "stages": s} for n, t, s in (
        (1, "FIRST MADE-UP set", 4), (2, "AN INVENTED SET WITH A TITLE AS LONG AS ONE CAN BE set", 4),
        (3, "가상의 긴 노래 : Extended Mix", 1), (4, "NEVER PLAYED set", 4))]
    with open(os.path.join(data, "catalog.json"), "w", encoding="utf-8") as f:
        json.dump({"songs": songs, "sets": sets}, f, ensure_ascii=False)
    # Made-up disc pictures for four of the five songs: a coloured disc with the song's number.
    from PIL import Image, ImageDraw
    os.makedirs(os.path.join(data, "jackets"), exist_ok=True)
    for number, colour in ((1, (60, 110, 255)), (2, (255, 79, 160)), (3, (180, 240, 42)), (4, (255, 179, 61))):
        disc = Image.new("RGBA", (160, 160), (0, 0, 0, 0))
        draw = ImageDraw.Draw(disc)
        draw.ellipse((4, 4, 156, 156), fill=colour + (255,))
        draw.ellipse((62, 62, 98, 98), fill=(16, 19, 23, 255))
        draw.text((74, 30), str(number), fill=(16, 19, 23, 255))
        disc.save(os.path.join(data, "jackets", "%d.png" % number))
    # Two of the sets' pictures, as wide as the game's screen.
    os.makedirs(os.path.join(data, "sets"), exist_ok=True)
    for number, colour in ((1, (200, 60, 120)), (2, (40, 120, 160))):
        wide = Image.new("RGBA", (320, 180), colour + (255,))
        ImageDraw.Draw(wide).polygon([(0, 180), (150, 0), (320, 0), (320, 60)], fill=tuple(c // 2 for c in colour) + (255,))
        wide.save(os.path.join(data, "sets", "%d.png" % number))
    # Made-up DJ card pictures and tables (cards.py's shape): six icons, five plates, four patterns, and the level
    # steps. BOSS (the signed-in admin) and HANA wear a full card. The pictures carry no words or numbers: a pattern
    # is drawn over its plate and the comment over both, so a number in each would stand one over another (a
    # pattern's 3 over a plate's 32770); each is told from the others by its colour and shape alone.
    from opendmt3.server.services import cards
    choices = {"icon": [1, 2, 3, 4, 5, 6], "plate": [32768, 32769, 32770, 32771, 32772], "pattern": [0, 1, 2, 3]}
    for kind, numbers in choices.items():
        os.makedirs(os.path.join(data, cards.FOLDER, kind), exist_ok=True)
        for i, number in enumerate(numbers):
            size = (104, 64) if kind == "icon" else (204, 64)
            picture = Image.new("RGBA", size, (0, 0, 0, 0))
            draw = ImageDraw.Draw(picture)
            if kind == "icon":
                # An emblem: a disc of its own colour on a darker square.
                colour = (60 + 30 * i, 120 + 15 * i, 230 - 30 * i)
                draw.rectangle((0, 0, size[0] - 1, size[1] - 1), fill=tuple(c // 3 for c in colour) + (255,))
                draw.ellipse((34, 14, 70, 50), fill=colour + (255,))
            elif kind == "plate":
                # A plate: its colour, a lighter band over its top third as a plate's sheen.
                colour = (40 + 40 * i, 90, 200 - 30 * i)
                draw.rectangle((0, 0, size[0] - 1, size[1] - 1), fill=colour + (255,))
                draw.rectangle((0, 0, size[0] - 1, 20), fill=tuple(min(255, c + 40) for c in colour) + (255,))
            elif number:
                # A pattern is seen over a plate: a see-through stripe at its own height (pattern 0 is none: the plate
                # alone, so its picture is empty).
                draw.rectangle((0, 24 + 4 * i, size[0], 36 + 4 * i), fill=(255, 179, 61, 160))
            picture.save(os.path.join(data, cards.FOLDER, kind, "%d.png" % number))
    choices.update(note_skins(data, Image, ImageDraw, cards))
    choices.update(set_pictures(data, Image, ImageDraw, cards))
    # Made-up crew emblems (the crews' kinds, 96 x 96): six plates and six patterns, pattern 0 being none, and the
    # crew points a session earns by mode (win, loss, challenge).
    emblems = crew_emblems(data, Image, ImageDraw, cards)
    choices.update(emblems)
    with open(os.path.join(data, cards.FILE), "w", encoding="utf-8") as f:
        json.dump(dict({k: [{"number": n, "grade": "S" if n % 2 else ""} for n in v] for k, v in choices.items()},
                       points={str(n): [8 + n, 8 + n, 8 + n, 7 + n, 7 + n, 7 + n, 6 + n, 6 + n, 1] for n in range(1, 5)},
                       levels=[12, 42, 92, 162, 252, 362, 492, 642, 812, 1002],
                       crew_points=[[12, 0, 0], [12, 0, 0], [10, 0, 0], [20, 13, 5], [15, 0, 0]]), f)
    for login, card in (("BOSS", (3, 32770, 2, "가나다라마바사아자차카타")), ("HANA", (6, 32772, 3, "WWWWWWWWWWWW"))):
        store.set_card(login, cards.load(data), icon=card[0], plate=card[1], pattern=card[2], comment=card[3], skin=card[0])
    # A song list as the launcher saves it, from this made-up data: the Song list tab's upload takes it (run.sh hands
    # it to the browser).
    from opendmt3.server.services import songlist
    songlist.save(data, os.path.join(data, songlist.NAME),
                  {"songs": len(songs), "jackets": 4, "cards": {k: len(v) for k, v in choices.items()}, "missing": {},
                   "reasons": {}})
    plays = records.Records(connection)
    act = activity.Activity(connection)
    # Two cabinets (documentation addresses), one with a long name.
    act.seen("198.51.100.7", "test", "198.51.100.7:50000", at=1762560000)
    act.seen("198.51.100.8", "test", "198.51.100.8:50000", at=1762560000)
    act.rename_cabinet(act.cabinets()[-1]["id"], "A cabinet with a long name")
    # A fixed seed: the same plays on every run, so two runs' screenshots compare. Each player plays over the last
    # ten weeks up to today, a few minutes' session (a credit) per cleared stage, on one of the two cabinets.
    rng = random.Random(3)
    now = int(time.time())
    for login in ids:
        host = rng.choice(["198.51.100.7", "198.51.100.8"])
        for song in (1, 2, 3, 4):
            for pattern in (1, 2, 3):
                if rng.random() < 0.7:
                    for _ in range(rng.randint(1, 3)):
                        at = now - rng.randint(0, 70 * 86400)
                        session = act.start(host, ids[login], at=at - 240)
                        mode = rng.choice([0, 0, 1])
                        plays.add(ids[login], host + ":50000", mode, played(rng, mode, song, pattern), at=at,
                                  session_id=session)
                        act.end(session, host, at=at + 30)
        # CLUB: some of the sets, the first by everyone.
        for number, songs_of in ((1, (1, 2, 3, 4)), (2, (4, 3, 2, 1)), (3, (3,))):
            if number == 1 or rng.random() < 0.5:
                at = now - rng.randint(0, 70 * 86400)
                session = act.start(host, ids[login], at=at - 600)
                # A set of one long song scores as much as one of four.
                whole = 4 // len(songs_of)
                stages = [(song, 1 + i % 3, sum(rng.randint(230000, 300000) for _ in range(whole)))
                          for i, song in enumerate(songs_of)]
                done = rng.random() < 0.4
                plays.add(ids[login], host + ":50000", 2, results.club_set(number, stages, rng.randint(80, 1400), done),
                          at=at, session_id=session)
                act.end(session, host, at=at + 30)
    # The crews, before RIO's ban (a banned player joins nothing): RIO stays in one, hidden from the players.
    crews(data, connection, ids, now)
    crew_modes(data, connection, ids, now)
    # What an admin controls of a player and what a player decorates (services/players.py): HANA with a picture of
    # their own (drawn here), MAX points and a level an admin set; RIO banned with a long made-up reason in Korean.
    from opendmt3.server.services import players
    control = players.Players(connection)
    face = Image.new("RGB", (320, 240), (40, 90, 200))
    ImageDraw.Draw(face).ellipse((100, 60, 220, 180), fill=(255, 179, 61))
    out = io.BytesIO()
    face.save(out, "JPEG")
    players.save_picture(data, ids["HANA"], players.make_picture(out.getvalue()))
    control.set_picture("HANA", who="HANA")
    control.set_points("HANA", 432098, who="BOSS")
    # The level from the plays' own experience (web/control.py, as the admin's page counts it), so the page says 7.
    from opendmt3.server.web import control as web_control
    control.set_level("HANA", 7, cards.load(data), earned=web_control.earned(connection, data, store.by_login("HANA")),
                      who="BOSS")
    control.ban("RIO", "가상의 사유입니다. 같은 카드로 여러 사람이 번갈아 기록을 올린 것으로 보여 이용을 잠시 멈춥니다.",
                who="BOSS")
    connection.close()
    # The admin's named API tokens: a name of the longest length and a Korean one, one of them used, so the Account
    # page lists them with their revoke questions.
    from opendmt3.server.services import tokens
    connection = db.connect(os.path.join(data, "openDMT3.sqlite"))
    try:
        boss = accounts.Accounts(connection).by_login("BOSS")
        named = tokens.Tokens(connection)
        used, _ = named.make(boss, "Made-up nightly backup script, long name", "write", who="BOSS")
        named.make(boss, "가나다라마바사아자차카타파하 순위 알림 봇", "read", who="BOSS")
        named.touch(dict(used, used_at=None))
    finally:
        connection.close()
    # Backups of every kind but daily, so the Backups tab has rows with their restore and delete questions: one made
    # now, one before a reset, and one uploaded (a copy of the first, checked as an upload is).
    from opendmt3.server.services import backups, maintenance, notice
    made = backups.make(os.path.join(data, "openDMT3.sqlite"), data, "manual")
    backups.make(os.path.join(data, "openDMT3.sqlite"), data, "reset")
    out, part = backups.upload_part(data)
    with out, open(os.path.join(backups.folder(data), made), "rb") as f:
        out.write(f.read())
    backups.keep_upload(data, part)
    # A made-up installer, so the Download page shows its size and date (not a Windows program: no version).
    os.makedirs(os.path.join(data, "downloads"), exist_ok=True)
    with open(os.path.join(data, "downloads", "openDMT3-win-Setup.exe"), "wb") as f:
        f.write(b"MZ" + bytes(3 * 1048576))
    # The notice at its longest (200 characters), Korean and Latin in one line, on every page of the run.
    line = "이번 주 일요일 오전에는 서버를 백업하느라 잠시 멈춥니다. Made-up notice for the layout check, as long as one can be. "
    notice.write(data, (line * 4)[:notice.MOST], who="BOSS")
    # Maintenance on, so every page shows its line beside the notice (the run turns it off and on again once a round).
    maintenance.write(data, True, who="BOSS")
    machine_day(data, rng, now)
    requests_day(data, rng, now)
    print("seeded %d accounts, %d songs" % (len(ids), len(songs)))


def played(rng, mode, song, pattern):
    """A cleared stage of made-up judgements and points: any rank, now and then every note hit or every note a MAX."""
    notes, luck = rng.randint(200, 900), rng.random()
    counts = [0, 0, 0, 0, notes]
    if luck > 0.06:
        counts[3] = rng.randint(1, notes // 4)
        counts[2] = rng.randint(0, notes // 12)
        if luck > 0.2:
            counts[:2] = rng.randint(0, notes // 20), rng.randint(1, notes // 15)
        counts[4] = notes - sum(counts[:4])
    combo = notes if not any(counts[:2]) else rng.randint(notes // 5, notes - 1)
    return results.stage(mode, song, pattern, rng.randint(215000, 290000), counts, combo, rng.randint(0, 3000),
                         rng.randint(0, 7000))


def note_skins(data, Image, ImageDraw, cards):
    """Made-up note skins (cards.py's kind, 320 x 80): seven, each three round notes of its own colours and shape and a
    burst after them. {"skin": the numbers}."""
    os.makedirs(os.path.join(data, cards.FOLDER, cards.SKIN), exist_ok=True)
    for number in range(7):
        # Drawn four times as large, then made smaller: round edges.
        picture = Image.new("RGBA", (1280, 320), (0, 0, 0, 0))
        draw = ImageDraw.Draw(picture)
        for place, colour in enumerate(((240, 70, 110), (120, 220, 70), (170, 100, 240))):
            left = 320 * place
            rim = (225 - 25 * number, 228 - 18 * number, 235 - 8 * number, 255)
            draw.ellipse((left + 20, 20, left + 300, 300), fill=rim)
            draw.ellipse((left + 50, 50, left + 270, 270), fill=tuple(c * (10 - number) // 10 for c in colour) + (255,))
            # A sign with as many sides as its skin's number and three.
            draw.regular_polygon((left + 160, 160, 70), 3 + number, rotation=30 * place, fill=(255, 255, 255, 225))
        for ray in range(6 + 2 * number):
            turn = 360 * ray // (6 + 2 * number)
            draw.arc((1000, 40, 1240, 280), turn, turn + 14, fill=(255, 190, 80, 255), width=26)
        picture.resize((320, 80), Image.LANCZOS).save(os.path.join(data, cards.FOLDER, cards.SKIN, "%d.png" % number))
    return {cards.SKIN: list(range(7))}


def set_pictures(data, Image, ImageDraw, cards):
    """Made-up pictures for the mission sets (cards.py's kind, 320 x 180): ten, each lines and a light of its own colour.
    {"mission": the numbers}."""
    os.makedirs(os.path.join(data, cards.FOLDER, cards.MISSION), exist_ok=True)
    for number in range(1, 11):
        colour = (40 + 21 * number, 230 - 17 * number, 90 + 60 * (number % 3))
        picture = Image.new("RGBA", (320, 180), tuple(c // 5 for c in colour) + (255,))
        draw = ImageDraw.Draw(picture)
        for line in range(number + 3):
            left = 320 * line // (number + 3)
            draw.polygon([(left + 60, 0), (left + 78, 0), (left + 18, 180), (left, 180)], fill=tuple(c // 2 for c in colour) + (255,))
        draw.ellipse((200 - 8 * number, 40, 300 - 8 * number, 140), fill=colour + (255,))
        picture.save(os.path.join(data, cards.FOLDER, cards.MISSION, "%d.png" % number))
    return {cards.MISSION: list(range(1, 11))}


def crew_emblems(data, Image, ImageDraw, cards):
    """Made-up crew emblem pictures (cards.py's crew kinds, 96 x 96, square as the game's): six plates, each a
    plate of its own colour with a darker edge and a lighter top, and six patterns drawn over them, each a light shape
    of its own (pattern 0 is none: its picture is empty). Nothing here is the game's. Returns {kind: numbers}."""
    plates = {1: (110, 120, 132), 2: (42, 95, 240), 3: (196, 40, 72), 4: (38, 150, 90), 5: (120, 70, 200),
              6: (200, 150, 40)}
    made = {"crew_plate": sorted(plates), "crew_pattern": list(range(7))}
    for kind in made:
        os.makedirs(os.path.join(data, cards.FOLDER, kind), exist_ok=True)
    for number, colour in plates.items():
        picture = Image.new("RGBA", (96, 96), (0, 0, 0, 0))
        draw = ImageDraw.Draw(picture)
        # The plate: its colour, a darker edge and a lighter band over its top third.
        draw.rectangle((0, 0, 95, 95), fill=tuple(c // 2 for c in colour) + (255,))
        draw.rectangle((6, 6, 89, 89), fill=colour + (255,))
        draw.rectangle((6, 6, 89, 30), fill=tuple(min(255, c + 36) for c in colour) + (255,))
        picture.save(os.path.join(data, cards.FOLDER, "crew_plate", "%d.png" % number))
    light = (255, 246, 214, 220)
    shapes = {
        # A diamond, a chevron, two bars, a ring, a cross and a star, each in the middle of the plate.
        1: lambda d: d.polygon([(48, 18), (78, 48), (48, 78), (18, 48)], outline=light, width=6),
        2: lambda d: d.line([(20, 34), (48, 62), (76, 34)], fill=light, width=10),
        3: lambda d: (d.rectangle((18, 34, 78, 42), fill=light), d.rectangle((18, 54, 78, 62), fill=light)),
        4: lambda d: d.ellipse((22, 22, 74, 74), outline=light, width=7),
        5: lambda d: (d.rectangle((42, 18, 54, 78), fill=light), d.rectangle((18, 42, 78, 54), fill=light)),
        6: lambda d: d.polygon([(48, 14), (57, 38), (82, 38), (62, 54), (70, 80), (48, 64), (26, 80), (34, 54),
                                (14, 38), (39, 38)], fill=light),
    }
    for number in made["crew_pattern"]:
        picture = Image.new("RGBA", (96, 96), (0, 0, 0, 0))
        if number:
            shapes[number](ImageDraw.Draw(picture))
        picture.save(os.path.join(data, cards.FOLDER, "crew_pattern", "%d.png" % number))
    return made


def crews(data, connection, ids, now):
    """Three made-up crews (services/crews.py): the widest names the layout must take (ten W's, ten Hangul
    syllables) and a short one, each led by a player and with its members (nine more made-up players join the five,
    with a few plays each, so their cards have levels), its emblem, the crew points its members' sessions earned over
    the last five weeks (this week's too) and an admin's prize; RIO a member (banned later: hidden but counted); the
    invites waiting for NOVA from the second and the short one (CREW lists them; the first's leader, BOSS, may still ask
    NOVA in from their page), and the first's for RENA (its leader's invites sent)."""
    from opendmt3.server.services import cards
    from opendmt3.server.services import crews as crw
    store = accounts.Accounts(connection)
    more = [("KAI", "KAI"), ("MIA", "MIA"), ("ZOE", "ZOE"), ("LEO", "LEO"), ("SORA", "소라"), ("YUNA", "유나"),
            ("JUNO", "JUNO"), ("TAE", "TAE"), ("RENA", "RENA")]
    for login, dj in more:
        ids[login] = store.create(login, "pass1234", dj)["id"]
    # A few plays for each, two to five weeks back, so their levels show (their own seed: the five's plays stay).
    rng = random.Random(11)
    plays = records.Records(connection)
    for login, _ in more:
        for song in (1, 2, 3):
            at = now - rng.randint(7, 35) * 86400
            if login == "TAE":
                # One kept before the server read what the result says: its score alone.
                raw = {"song": song, "pattern": 1, "score": rng.randint(200000, 290000), "counts": [0] * 7, "raw": bytes(47)}
                plays.add(ids[login], "198.51.100.8:50000", 0, raw, at=at)
            else:
                plays.add(ids[login], "198.51.100.8:50000", 0, played(rng, 0, song, 1 + rng.randrange(3)), at=at)
    tables = cards.load(data)
    store = crw.Crews(connection)
    made = {}
    # Each crew: its name, its leader, its members, its emblem (plate, pattern).
    for name, leader, members, emblem in (("WWWWWWWWWW", "BOSS", ("HANA", "KAI", "MIA", "ZOE", "RIO"), (3, 2)),
                                          ("가나다라마바사아자차", "WWWWWWWW", ("SORA", "YUNA", "LEO"), (5, 4)),
                                          ("OX", "JUNO", ("TAE",), None)):
        crew = made[name] = store.make(ids[leader], name, leader, now=now - 40 * 86400)
        for n, member in enumerate(members):
            store.invite(crew, ids[member], ids[leader], leader, now=now - (38 - n) * 86400)
            store.join(crew, ids[member], member, now=now - (37 - n) * 86400)
        if emblem:
            store.set_emblem(crew, emblem[0], emblem[1], tables, leader)
        # Each member's sessions over the last five weeks, the mode's win bonus a session (the server's own count).
        for member in (leader,) + members:
            for _ in range(rng.randint(4, 14)):
                store.credit(ids[member], 12, "server", now=now - rng.randint(0, 35 * 86400))
    # This week's points for the first two, so this week's ranking has two crews.
    week = int(now) - 3600
    store.credit(ids["KAI"], 12, "server", now=week)
    store.credit(ids["SORA"], 12, "server", now=week - 60)
    # An admin's prize for the short one.
    store.add_points(made["OX"], 50, "Made-up event prize", "BOSS", now=now - 10 * 86400)
    # NOVA invited by the second and the short one (CREW shows them), RENA by the first (its leader's invites sent).
    store.invite(made["가나다라마바사아자차"], ids["NOVA"], ids["WWWWWWWW"], "WWWWWWWW", now=now - 86400)
    store.invite(made["OX"], ids["NOVA"], ids["JUNO"], "JUNO", now=now - 2 * 86400)
    store.invite(made["WWWWWWWWWW"], ids["RENA"], ids["BOSS"], "BOSS", now=now - 3 * 3600)


def crew_modes(data, connection, ids, now):
    """The two crew modes: courses for the first crew and the second, their races against each other and against a crew of
    the game's own, some of the missions cleared (one of this week's crew missions by enough of the crew), and an admin's
    sets: a special one with the longest words, and a hidden one without a mission."""
    from opendmt3.server.services import catalog, missions, races
    rng = random.Random(23)
    plays, act = records.Records(connection), activity.Activity(connection)
    store, mode = missions.Missions(connection), races.Races(connection)
    songs = catalog.load(data)
    for login in ("BOSS", "KAI", "SORA"):
        at = now - rng.randint(2, 20) * 86400
        session = act.start("198.51.100.7", ids[login], at=at - 600)
        scores = [rng.randint(240000, 290000) for _ in range(3)]
        for i, (song, score) in enumerate(zip((4, 1, 3), scores)):
            notes = 500 + 40 * i
            plays.add(ids[login], "198.51.100.7:50000", 1,
                      results.stage(1, song, 1 + i, score, (4, 9, 20, 60, notes - 93), notes - 120), at=at,
                      session_id=session)
        act.end(session, "198.51.100.7", at=at + 30)
        mode.offer(ids[login], session, sum(scores))
    crew = {row["name"]: row["id"] for row in connection.execute("SELECT id, name FROM crews")}
    for n, (login, opponent, name, won) in enumerate((
            ("KAI", races.CREWS_FROM + crew["가나다라마바사아자차"], "가나다라마바사아자차", True),
            ("BOSS", races.CREWS_FROM + crew["가나다라마바사아자차"], "가나다라마바사아자차", False),
            ("SORA", races.CREWS_FROM + crew["WWWWWWWWWW"], "WWWWWWWWWW", True),
            ("ZOE", 230, "MADE UP", True), ("KAI", races.CREWS_FROM + crew["OX"], "OX", False))):
        mine, theirs = ([rng.randint(255000, 290000) for _ in range(3)], [rng.randint(215000, 254000) for _ in range(3)])
        mode.keep(ids[login], None, crew_messages.race_result(results.race(
            ids[login], opponent, won=won, scores=mine if won else theirs, theirs=theirs if won else mine)), name,
            now - (5 - n) * 86400)
    sets = store.sets(songs, now)
    title = {m["number"]: m["title"] for each in sets for m in each["missions"]}
    for each in sets:
        for m in each["missions"]:
            for login in ("BOSS", "KAI", "HANA"):
                # The first of this week's crew missions by everyone, the rest here and there.
                if rng.random() < (0.35 if m["place"] > 1 else 0.8):
                    store.keep(ids[login], None, crew_messages.mission_result(results.cleared(
                        ids[login], m["number"], each["kind"], rng.randint(600000, 880000), rng.random() < 0.2)),
                        title[m["number"]], now - rng.randint(0, 6 * 86400))
    number = store.make_set({"kind": crew_messages.SPECIAL, "title": "MADE-UP NIGHT OF LIGHTS",
                             "words": "가상의 행사 세트입니다. 사흘 동안만 게임에 나옵니다. Made-up words as wide as two lines take.",
                             "level": 3,
                             "picture": 2, "starts": now - 86400, "ends": now + 2 * 86400}, "BOSS")
    for title, effects, needs in (("Lights out", ("blind",), {"score": 600000}),
                                  ("가상의 미션 제목", ("random", "fade_out", "blink"), {"combo": 200, "break_most": 20})):
        store.add_mission(number, {"title": title, "stages": [{"song": song, "pattern": 2, "effects": effects}
                                                               for song in (4, 2, 3)],
                                   "needs": needs, "first": [1200, 40], "again": [200, 5]}, songs, "BOSS")
    store.show("admin_%d" % number, True, "BOSS")
    store.make_set({"kind": crew_messages.CHALLENGE, "title": "NOT READY"}, "BOSS")


def machine_day(data, rng, now):
    """A made-up last day of the machine, as the server's sampler keeps it (services/machine.py): a point every five
    minutes, the processors busier in the evening when people play, memory a little up with them, the disk filling
    slowly, cabinets online in the evening, and an hour with no point (the server was stopped then), so the Status tab
    shows its charts with a gap."""
    from opendmt3.server.services import machine
    points = []
    for n in range(machine.KEEP):
        at = now - (machine.KEEP - 1 - n) * machine.POINT
        hour = time.localtime(at).tm_hour
        if 140 <= n < 152:
            # The hour the server was stopped: nothing kept.
            continue
        evening = 1.0 if 18 <= hour <= 23 else (0.4 if 12 <= hour < 18 else 0.1)
        cpu = round(4 + 30 * evening + rng.random() * 6, 1)
        points.append({"at": at, "cpu": cpu, "peak": round(min(100, cpu * (1.6 + rng.random())), 1),
                       "memory": round(34 + 8 * evening + rng.random() * 2, 1),
                       "disk": round(61.0 + n * 0.004, 1), "cabinets": int(round(6 * evening))})
    with open(os.path.join(data, machine.FILE), "w", encoding="utf-8") as f:
        json.dump({"points": points}, f)


def requests_day(data, rng, now):
    """A made-up last day of the site's requests log (services/requestlog.py): the players' pages through the day,
    busier in the evening, the launcher's API calls, a few pages that are not there and a few sign-ins held back, from
    documentation addresses."""
    from opendmt3.server.services import requestlog
    pages = ["/", "/rankings", "/rankings?by=month", "/songs", "/songs/1", "/songs/4", "/dj/2", "/download", "/account"]
    who = ["NOVA", "RIO", "HANA", "WWWWWWWW", None]
    lines = []
    for slot in range(requestlog.SLOTS):
        start = now - (requestlog.SLOTS - slot) * requestlog.SLOT
        hour = time.localtime(start).tm_hour
        busy = 40 if 18 <= hour <= 23 else (12 if 9 <= hour < 18 else 2)
        for _ in range(rng.randint(busy // 2, busy)):
            at = start + rng.random() * requestlog.SLOT
            n = rng.random()
            # A page that is not there, a sign-in held back, the launcher's sign-in, or a player's page.
            if n < 0.06:
                method, path, status = "GET", "/old-page-%d" % rng.randint(1, 3), 404
            elif n < 0.09:
                method, path, status = "POST", "/signin", 429
            elif n < 0.3:
                method, path, status = "POST", "/api/v1/session", 200
            else:
                method, path, status = "GET", rng.choice(pages), 200
            lines.append({"at": round(at, 3), "method": method, "path": path, "status": status,
                          "ms": round(3 + rng.random() * 40, 1), "address": "198.51.100.%d" % rng.randint(2, 30),
                          "who": rng.choice(who) if status == 200 else None})
    lines.sort(key=lambda line: line["at"])
    os.makedirs(os.path.join(data, requestlog.FOLDER), exist_ok=True)
    with open(os.path.join(data, requestlog.FOLDER, requestlog.NAME), "w", encoding="utf-8") as f:
        for line in lines:
            f.write(json.dumps(line) + "\n")


if __name__ == "__main__":
    main(sys.argv[1])
