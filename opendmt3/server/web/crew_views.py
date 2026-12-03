"""What the crews' pages and calls show (services/crews.py): a crew's emblem as the tables have it, the crews'
rankings (in all and this week's), one crew as its page shows it, a player's crew and invites, a DJ's crew and whether
the viewer's crew can ask them in, and the DJs a leader finds by name. The players' pages (crew_pages.py), the admin's
(crew_admin.py), Home, the DJ page and the API (api_crews.py) read the same answers, so a page and its call never
differ.

Every function runs on a worker thread (the request's connection: Site.connect) and answers plain dicts and lists, as
the API sends them.
"""

import time

from opendmt3.server.services import accounts as acc
from opendmt3.server.services import cards
from opendmt3.server.services import crews as crw
# The week's bounds (its Monday at midnight on the server's clock), as the players' rankings of this week have them,
# the level of each player, kept with the level ranking, and a query's number read as the logs read theirs.
from opendmt3.server.web.common import _digits, _levels, _week_start
from opendmt3.server.web import mode_views

# The crews' kept lists are made of the ledger as well as of what the lists of plays follow: its newest row is their
# "newest" (cache.py), the change count the rest (every crew change counts one: services/crews.py).
NEWEST_POINT = ("SELECT MAX(id) FROM crew_points", ())
# The CREW page's top crews beside the form, and the most DJs a leader's find shows.
TOP_SHOWN = 5
FOUND_MOST = 20
# Why a crew cannot invite a DJ found, by the words that say it (the pages) and the code the API gives.
CANNOT = ("in_crew", "invited", "declined")
# How the change log's line of a disband starts (services/crews.py writes it, the crew's name after it).
DISBANDED = "disbanded the crew "
# A crew's ledger a page at a time, newest first, as the admin site's logs page theirs: the admin's crew page shows ten
# rows a page (one group of a page about the crew), the API as many as it is asked (PER_MOST at most).
LEDGER_PAGE = 10
PER_MOST = 200


def week(now=None):
    """This week's bounds on the server's clock: its first moment and the next week's."""
    now = time.time() if now is None else now
    return _week_start(now), _week_start(now, -1)


def emblem(tables, plate, pattern):
    """A crew's emblem as the pages draw it and the game would show it: the plate and pattern the tables still have
    (cards.emblem_shown: a number they lost goes out as the default), and whether the server has the pictures."""
    shown = cards.emblem_shown(plate, pattern, tables)
    return {"plate": shown[0], "pattern": shown[1], "pictures": bool(tables.get("crew_plate"))}


def badge(tables, crew, name, plate, pattern):
    """A crew as one line of a page names it (a ranking's row, a DJ's crew, an invite): its number, name and emblem."""
    return {"crew": crew, "name": name, "emblem": emblem(tables, plate, pattern)}


def _ranked(site, connection, by, start, end):
    """The kept rows of one ranking (Crews.ranking), made again only when the ledger or the crews change."""
    store = crw.Crews(connection)
    if by == "week":
        return site.lists.get(connection, ("crews", "week", start, end), lambda: store.ranking(start, end),
                              newest=NEWEST_POINT)
    return site.lists.get(connection, ("crews", "total"), store.ranking, newest=NEWEST_POINT)


def ranking(site, by="total", now=None):
    """The crews' ranking by every point (`by` "total": every crew, one without points at 0) or this week's ("week": the
    crews that earned points since its Monday), with places (equal points share one), each row with its emblem as the
    tables show it: {"by", "start" (the week's first moment, None for the total), "rows"}."""
    start, end = week(now)
    connection = site.connect()
    try:
        rows = _ranked(site, connection, by, start, end)
    finally:
        connection.close()
    tables = cards.load(site.data_dir)
    # The emblem is drawn from the tables now (they change with the song list, not with the ledger).
    out = [{"place": r["place"], "crew": r["crew"], "name": r["name"], "points": r["points"], "members": r["members"],
            "members_most": r["members_most"], "created_at": r["created_at"],
            "emblem": emblem(tables, r["plate"], r["pattern"])} for r in rows]
    return {"by": by, "start": start if by == "week" else None, "rows": out}


def _place(rows, crew_id):
    """A crew's place in a ranking's rows and how many crews the ranking has ({"place", "of"}), or None outside it."""
    for row in rows:
        if row["crew"] == crew_id:
            return {"place": row["place"], "of": len(rows)}
    return None


def mine(site, account_id, now=None):
    """The signed-in player's crew (its badge and their role; None outside one) and how many invites wait for them,
    for Home, the CREW menu and GET /api/v1/me."""
    tables = cards.load(site.data_dir)
    connection = site.connect()
    try:
        store = crw.Crews(connection)
        row = store.of(account_id)
        waiting = len(store.invites_of(account_id, now)) if row is None else 0
    finally:
        connection.close()
    crew = dict(badge(tables, row["id"], row["name"], row["plate"], row["pattern"]), role=row["role"]) if row else None
    return {"crew": crew, "invites": waiting}


def for_accounts(site, now=None):
    """mine() for every account at once ({account number: {"crew", "invites"}}, an account in no crew and with no invite
    left out), for the admin's list of every player: two reads, never two for each account."""
    now = time.time() if now is None else now
    tables = cards.load(site.data_dir)
    connection = site.connect()
    try:
        members = connection.execute("SELECT m.account_id, m.role, c.id, c.name, c.plate, c.pattern FROM crew_members"
                                     " AS m JOIN crews AS c ON c.id = m.crew_id").fetchall()
        # Waiting invites as invites_of counts them: neither declined nor past their days.
        waiting = connection.execute("SELECT account_id, COUNT(*) FROM crew_invites WHERE declined_at IS NULL"
                                     # A whole second (PostgreSQL takes no fraction against an integer column).
                                     " AND at > ? GROUP BY account_id", (int(now - crw.INVITE_SECONDS),)).fetchall()
    finally:
        connection.close()
    out = {}
    for r in members:
        out[r["account_id"]] = {"crew": dict(badge(tables, r["id"], r["name"], r["plate"], r["pattern"]),
                                             role=r["role"]), "invites": 0}
    for account_id, n in waiting:
        # A member's invites went when they joined; a player outside a crew has theirs counted.
        out.setdefault(account_id, {"crew": None, "invites": 0})["invites"] = n
    return out


def invites(site, account_id, now=None):
    """A player's waiting invites, newest first: each crew's badge, its members shown and most, who asked and when."""
    tables = cards.load(site.data_dir)
    connection = site.connect()
    try:
        rows = crw.Crews(connection).invites_of(account_id, now)
    finally:
        connection.close()
    return [dict(badge(tables, r["crew_id"], r["name"], r["plate"], r["pattern"]), members=r["members"],
                 members_most=r["members_most"], by=r["invited_by"], by_name=r["by_name"], at=r["at"]) for r in rows]


def dj_crew(site, player, viewer_id, now=None):
    """A DJ's crew on their page and in their records (its badge and their role; None outside one), and the crew the
    viewer leads when it may ask this DJ in now (the DJ in no crew, not invited by it, not declining it lately, the
    crew not full): {"crew", "invite_to"} (invite_to: the viewer's crew's badge, or None)."""
    tables = cards.load(site.data_dir)
    connection = site.connect()
    try:
        store = crw.Crews(connection)
        row = store.of(player)
        led = store.of(viewer_id) if viewer_id is not None and viewer_id != player else None
        can = False
        if row is None and led is not None and led["role"] == crw.LEADER:
            # Each rule of an invite as the service checks it, so the key is only there when the invite would pass.
            full = len(store.members(led["id"], everyone=True)) >= led["members_most"]
            can = not full and store.invite_of(led["id"], player, now) is None \
                and not store.declined_lately(led["id"], player, now)
    finally:
        connection.close()
    crew = dict(badge(tables, row["id"], row["name"], row["plate"], row["pattern"]), role=row["role"]) if row else None
    invite_to = badge(tables, led["id"], led["name"], led["plate"], led["pattern"]) if can else None
    return {"crew": crew, "invite_to": invite_to}


def state(site, crew_id, viewer=None, everyone=False, now=None):
    """One crew as its page and GET /api/v1/crews/{crew} show it, or None when there is none: its badge, when it was
    made, its members' most, its leader, its points in all and this week with its places in both rankings, its members
    by their points for it (each with their icon and level), its course and races in CREW RACE, and the viewer's part (`viewer`: their row): their role
    and, outside it, a waiting invite. Its leader (and `everyone`: an admin) also gets the invites it sent; an admin
    every member (a banned one too, with their login ID), the crew's change log lines and its ledger's newest page."""
    now = time.time() if now is None else now
    start, end = week(now)
    tables = cards.load(site.data_dir)
    connection = site.connect()
    try:
        store = crw.Crews(connection)
        row = store.by_id(crew_id)
        if row is None:
            return None
        members = store.members(crew_id, everyone=everyone)
        # Every member, for the count an invite and a join check against (a banned one keeps their place): whether the
        # crew is full is the leader's to know; the members' count players see is of the members they see.
        held = len(members) if everyone else len(store.members(crew_id, everyone=True))
        role = store._role(crew_id, viewer["id"]) if viewer is not None else None
        invite = store.invite_of(crew_id, viewer["id"], now) if viewer is not None and role is None else None
        sent = store.invites_to(crew_id, now) if everyone or role == crw.LEADER else None
        history = [dict(r) for r in store.history(crew_id)] if everyone else None
        # The ledger's newest page, as the admin's crew page opens on it (its older pages: ledger(), below).
        ledger = [dict(r) for r in store.ledger(crew_id, LEDGER_PAGE)] if everyone else None
        total, weekly = store.points(crew_id), store.points(crew_id, start, end)
        ranked = {by: _ranked(site, connection, by, start, end) for by in ("total", "week")}
        race = mode_views.crew_race(site, connection, crew_id)
    finally:
        connection.close()
    # Each member's level from the level ranking (kept with it); a member without experience has none to show.
    levels = {r["player"]: r for r in _levels(site)}
    shown = []
    for i, m in enumerate(members):
        level = levels.get(m["id"])
        entry = {"place": i + 1, "player": m["id"], "dj_name": m["dj_name"], "role": m["role"],
                 "joined_at": m["joined_at"], "points": m["crew_points"], "icon": cards.shown(m, tables)[0],
                 "level": level["level"] if level else None}
        if everyone:
            # What only an admin sees: the member's ID (a way to their page) and whether they are banned.
            entry.update(login_id=m["login_id"], disabled=bool(m["disabled"]))
        shown.append(entry)
    leader = next(({"player": m["player"], "dj_name": m["dj_name"]} for m in shown if m["role"] == crw.LEADER), None)
    answer = dict(badge(tables, row["id"], row["name"], row["plate"], row["pattern"]), created_at=row["created_at"],
                  members_most=row["members_most"], members_count=len(shown), full=held >= row["members_most"],
                  leader=leader,
                  points={"total": total, "week": weekly},
                  places={"total": _place(ranked["total"], crew_id), "week": _place(ranked["week"], crew_id)},
                  members=shown, race=race, week_start=start)
    you = None
    if viewer is not None:
        you = {"role": role, "invite": {"by": invite["invited_by"], "by_name": invite["by_name"], "at": invite["at"]}
               if invite is not None else None}
    answer["you"] = you
    if sent is not None:
        # An admin also gets each invited player's ID (a way to their page); IDs are the admins' alone.
        answer["invites"] = [dict({"player": r["account_id"], "dj_name": r["dj_name"], "by_name": r["by_name"],
                                   "at": r["at"], "until": r["at"] + crw.INVITE_SECONDS},
                                  **({"login_id": r["login_id"]} if everyone else {})) for r in sent]
    if everyone:
        answer.update(history=history, ledger=ledger)
    # Each invited DJ's card icon, as each member's (the leader's sheet lists the invites under the members).
    for entry, r in zip(answer.get("invites", []), sent or []):
        entry["icon"] = cards.shown({"icon": r["icon"], "plate": cards.PLATE, "pattern": cards.PATTERN}, tables)[0]
    return answer


def read_page(text):
    """A ledger's page as a query gives it (?page=, 1 the newest), as the logs read theirs: a whole number of a sane
    length from 1, else None (the page goes on with the first, the API refuses it)."""
    return int(text) if text and _digits(text) and len(text) < 7 and int(text) > 0 else None


def read_per(text):
    """The rows a page a program asks for (?per=), 1 to PER_MOST, as the requests log reads it; else None."""
    return int(text) if text and _digits(text) and len(text) <= 3 and 1 <= int(text) <= PER_MOST else None


def ledger(site, crew_id, page=1, per=LEDGER_PAGE):
    """A page of a crew's ledger, newest first, `per` rows a page (page 1 the newest), with the ways either side as the
    logs have them: the rows, the page, whether there are newer and older pages, the last page there is and whether
    `page` is past it (a page kept while plays were reset, which takes their rows). None when there is no such crew."""
    connection = site.connect()
    try:
        store = crw.Crews(connection)
        if store.by_id(crew_id) is None:
            return None
        count = store.ledger_count(crew_id)
        rows = [dict(r) for r in store.ledger(crew_id, per, (page - 1) * per)]
    finally:
        connection.close()
    # The last page there is (an empty ledger has its one page, empty).
    last = max(1, -(-count // per))
    return {"ledger": rows, "page": page, "newer": page > 1, "older": page * per < count, "last_page": last,
            "past": page > last}


def find(site, text, crew_id=None, now=None):
    """The enabled DJs whose name has `text` (any letter case), at most FOUND_MOST, by name: each with their icon,
    level and crew (its badge, or None), and for a leader's crew (`crew_id`) why it cannot invite them now (CANNOT:
    in a crew, invited already, declined lately) or None. Nothing for an empty text."""
    text = (text or "").strip()
    if not text:
        return []
    tables = cards.load(site.data_dir)
    # Found by the DJ names' keys (accounts.fold: their ASCII letters lowered, as SQLite's LIKE ignored their case;
    # a server's LIKE does not), LIKE's own marks taken as letters by the escape `!` (a backslash is an escape of
    # MySQL's strings too): a name with % or _ is found as it is written.
    pattern = "%" + acc.fold(text).replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
    connection = site.connect()
    try:
        store = crw.Crews(connection)
        rows = connection.execute(
            "SELECT a.*, c.id AS crew, c.name AS crew_name, c.plate AS crew_plate, c.pattern AS crew_pattern"
            " FROM accounts AS a LEFT JOIN crew_members AS m ON m.account_id = a.id LEFT JOIN crews AS c"
            " ON c.id = m.crew_id WHERE a.disabled = 0 AND a.dj_key LIKE ? ESCAPE '!'"
            " ORDER BY a.dj_key, a.id LIMIT ?", (pattern, FOUND_MOST)).fetchall()
        reasons = {}
        if crew_id is not None:
            for r in rows:
                # The first rule of the invite's that would refuse it, as the service checks them.
                reasons[r["id"]] = ("in_crew" if r["crew"] is not None
                                    else "invited" if store.invite_of(crew_id, r["id"], now) is not None
                                    else "declined" if store.declined_lately(crew_id, r["id"], now) else None)
    finally:
        connection.close()
    levels = {r["player"]: r for r in _levels(site)}
    out = []
    for r in rows:
        level = levels.get(r["id"])
        out.append({"player": r["id"], "dj_name": r["dj_name"], "icon": cards.shown(r, tables)[0],
                    "level": level["level"] if level else None,
                    "crew": badge(tables, r["crew"], r["crew_name"], r["crew_plate"], r["crew_pattern"])
                    if r["crew"] is not None else None,
                    "cannot": reasons.get(r["id"]) if crew_id is not None else None})
    return out


def crew_name(site, crew_id):
    """A crew's name by its number, for the toast that says what a change did to it: its name now, or, once disbanded,
    the one its last line in the change log names it by (the disband's own); None for a number no crew had."""
    connection = site.connect()
    try:
        row = connection.execute("SELECT name FROM crews WHERE id = ?", (crew_id,)).fetchone()
        # A crew gone: its lines stay in the change log under its number (crews.disband logs before it goes).
        line = None if row is not None else connection.execute(
            "SELECT what FROM changes WHERE crew_id = ? ORDER BY id DESC LIMIT 1", (crew_id,)).fetchone()
    finally:
        connection.close()
    if row is not None:
        return row[0]
    # The disband's line names the crew it took ("disbanded the crew NAME"); no other line is read for a name.
    gone = DISBANDED
    return line[0][len(gone):] if line is not None and line[0].startswith(gone) else None


def dj_name(site, player):
    """A DJ's name by their account number (a toast names the DJ a change was about), or None for nobody."""
    connection = site.connect()
    try:
        row = connection.execute("SELECT dj_name FROM accounts WHERE id = ?", (player,)).fetchone()
    finally:
        connection.close()
    return row[0] if row is not None else None


def every(site, now=None):
    """Every crew for the admin's list, by name: its badge, leader (number, DJ name, ID), members (every one) and most,
    points in all and this week, when it was made."""
    start, end = week(now)
    tables = cards.load(site.data_dir)
    connection = site.connect()
    try:
        rows = crw.Crews(connection).every(start, end)
    finally:
        connection.close()
    return [dict(badge(tables, r["crew"], r["name"], r["plate"], r["pattern"]), members=r["members"],
                 members_most=r["members_most"], points=r["points"], week=r["week"], created_at=r["created_at"],
                 leader={"player": r["leader"], "dj_name": r["leader_name"], "login_id": r["leader_login"]}
                 if r["leader"] is not None else None) for r in rows]
