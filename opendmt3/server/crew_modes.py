"""What the running game server does for the game's two crew modes: the lists it sends for them and the results it keeps.

CREW CHALLENGE's sets and missions are sent as a cabinet comes online (they are the same for everyone), CREW RACE's crews and
what is the player's own (the members of their crew, the races raced before, the missions cleared) at each card login. They
are made from the database (services/missions.py, services/races.py) and kept for LISTS_SECONDS.

The game keeps the missions and the crews while its link lasts: what is new is sent at the next login, and what changed or is
gone only a new link can show. So a cabinet whose lists are out of date is let go once nobody plays there (renew): it comes
back by itself a few seconds later, and is sent them anew.

These sessions keep no play: the game sends one result for the whole session (0x73 and 0x72 a race's; 0x82 a mission's whose
three stages were cleared, with what the mission needs or without it), and beside it the MAX points, the experience and the
crew points it counted, as every session does.
"""

import base64
import collections
import logging
import struct
import time

from opendmt3.server import crew_messages as cm
from opendmt3.server import messages
from opendmt3.server.services import activity, crews, missions, races
from opendmt3.server.services import cards as cards_service
from opendmt3.server.services import records as records_service

log = logging.getLogger("opendmt3.server")

# The modes' numbers in the game's account of a session (0x78, a u32 at 24), as messages.MODE_NAMES has them.
RACE, CHALLENGE = 3, 4
MODE_AT = 24
# How long the lists are sent as they were made, whatever changed: a crew's new course or an admin's new mission is in the
# game at the first login after it.
LISTS_SECONDS = 60.0
# How long after a session's end (or its coming online) a cabinet with lists out of date is let go.
QUIET_SECONDS = 600.0
# The experience a card login's crew sessions may earn: the game's table gives at most 20 a stage, three stages a session,
# with its bonuses, doubled.
EXP_MOST = 200
# The results of these modes kept from one card login (a login is one session; as with its stages, room to spare).
RESULTS_MOST = 3

# CREW CHALLENGE's sets as they were last made, their messages, and each mission by its number, with what the game shows of its
# set ("of").
Lists = collections.namedtuple("Lists", "sets messages missions")
# What one login is sent: the crews to race ({number: (name, message)}), the messages of the player's own, the members of
# their crew they may race ({number: name}), and the missions as they are now (Lists).
Login = collections.namedtuple("Login", "crews own members lists")


def _seen(of):
    """What the game shows of a mission's set: a change of it is one a cabinet that has it must come back for. A crew mission
    is in none on the game's screens."""
    if of["kind"] == cm.CREW_MISSION:
        return None
    return tuple(of[name] for name in ("title", "words", "level", "picture", "starts", "ends"))


def counted(result):
    """How many changes a write of these results counted (records.changed): one when it kept something."""
    return int(bool(result[1]))


class CrewModes:
    """The game server's side of the crew modes; its lists are made on whichever thread asks (the server's reading threads
    or its database's) and taken whole by the others."""

    def __init__(self, server):
        self.server = server
        self._lists = None
        self._crews = None

    # ------------------------------------------------------------------------------------------- what is sent

    def lists(self, connection):
        """CREW CHALLENGE's sets now (Lists): the same object while nothing of them changed."""
        now, songs, kept = time.monotonic(), self.server.songs(), self._lists
        week = activity.week_start(time.time())
        if kept is not None and kept[0] == (week, songs) and now - kept[1] <= LISTS_SECONDS:
            return kept[2]
        sets = missions.Missions(connection).sets(songs)
        if kept is None or kept[2].sets != sets:
            found = {m["number"]: dict(m, of=_seen(each)) for each in sets for m in each["missions"]}
            lists = Lists(sets, tuple(missions.list_messages(sets)), found)
        else:
            lists = kept[2]
        self._lists = ((week, songs), now, lists)
        return lists

    def _race_crews(self, connection, tables):
        """The crews to race, most one more than a login is given: the server's, then the game's own while those are few."""
        now, songs, kept = time.monotonic(), self.server.songs(), self._crews
        week = activity.week_start(time.time())
        if kept is not None and kept[0] == (week, songs, tables) and now - kept[1] <= LISTS_SECONDS:
            return kept[2]
        found = races.Races(connection).crews(crews.Crews(connection).places(week), tables, songs)
        # Each with the emblem the game has pictures for, and its message made once for every login.
        for crew in found:
            crew["emblem"] = cards_service.emblem(*cards_service.emblem_shown(crew["plate"], crew["pattern"], tables))
        out = [(crew["id"], crew["number"], crew["name"], cm.race_crew(crew["number"], crew)) for crew in found]
        if len(out) < races.FILLED_TO:
            for crew in races.game_crews(tables, songs)[:races.FILLED_TO - len(out)]:
                out.append((None, crew["number"], crew["name"], cm.race_crew(crew["number"], crew)))
        self._crews = ((week, songs, tables), now, out)
        return out

    def login(self, connection, row):
        """What a card login is sent for the crew modes (Login), read on a reading thread with the rest of its answer."""
        store, tables = races.Races(connection), self.server.tables()
        mine = connection.execute("SELECT crew_id FROM crew_members WHERE account_id = ?", (row["id"],)).fetchone()
        mine = mine and mine[0]
        listed = [(number, (name, message)) for crew, number, name, message in self._race_crews(connection, tables)
                  if crew is None or crew != mine][:races.MOST]
        own, members = [], {}
        if mine is not None:
            for number, (won, lost) in store.crew_records(mine).items():
                own.append(cm.race_crew_record(number, won, lost, won / (won + lost)))
            against = store.member_records(row["id"])
            for member in store.members(row["id"], mine, tables, self.server.songs()):
                own.append(cm.race_member(member["number"], member))
                members[member["number"]] = member["dj"]
                if member["number"] in against:
                    won, lost = against[member["number"]]
                    own.append(cm.race_member_record(member["number"], won, lost, won > lost))
        lists, cleared = self.lists(connection), missions.Missions(connection)
        own.extend(missions.login_messages(cleared, row["id"], mine, lists.sets))
        return Login(dict(listed), own, members, lists)

    def out_of_date(self, connection, conn):
        """Whether the lists a cabinet was sent hold something that changed or is gone (what is only new is no reason)."""
        if conn.missions is not None:
            now = self.lists(connection).missions
            if any(now.get(number) != mission for number, mission in conn.missions.missions.items()):
                return True
        now = {number: message for _, number, _, message in self._race_crews(connection, self.server.tables())}
        return any(now.get(number) != message for number, (_, message) in conn.crews.items())

    def points(self, connection, account_id, points, at=None):
        """What a session's MAX points come to with the bonus of the player's crew (missions.CREW_BONUS): more by so much.
        `at`: when the cabinet sent them, for those that waited in the spool (the crew's week may have ended since)."""
        mine = connection.execute("SELECT crew_id FROM crew_members WHERE account_id = ?", (account_id,)).fetchone()
        if mine is None:
            return points
        store = missions.Missions(connection)
        own_week = at is None or activity.week_start(at) == activity.week_start(time.time())
        sets = self.lists(connection).sets if own_week else store.sets(self.server.songs(), at)
        return points + points * store.bonus(mine[0], sets) // 100

    # ------------------------------------------------------------------------------------------- what is kept

    def keep_experience(self, player, user, exp, kept_before, session):
        """The experience a crew session earned by the game's count (0x7A), on the database thread: the player's, when what
        this card login earned that way stays within what one can. The session ends with it (a mission that failed sends
        nothing after it). (row, whether it was kept), or (SPOOLED, None)."""
        body = {"player": player, "user": user, "exp": exp, "kept_before": kept_before, "session": session}
        return self.server._keep("experience", self.experience_work(**body), lambda: body, counted)

    def experience_work(self, player, user, exp, kept_before, session, at=None):
        """keep_experience's work for one write transaction (or a replay's: `at`, when the cabinet sent it)."""
        server = self.server

        def keep():
            row = self._player(player, user)
            kept = row is not None and 0 < exp and kept_before + exp <= EXP_MOST
            if kept:
                connection = server._db()
                connection.execute("UPDATE accounts SET crew_exp = crew_exp + ? WHERE id = ?", (exp, row["id"]))
                # The lists show the level.
                records_service.changed(connection)
            if server.activity is not None and session is not None:
                server.activity.end(session, at=at)
            return row, kept
        return keep

    def keep_result(self, player, session, message, name):
        """A race's or a mission's result as the game sent it, on the database thread; `name`: the opponent's or the
        mission's title as this login was sent it. (row, whether it was kept), or (SPOOLED, None)."""
        body = {"player": player, "session": session, "message": base64.b64encode(message).decode("ascii"), "name": name}
        return self.server._keep("crew_result", self.result_work(**body), lambda: body, counted)

    def result_work(self, player, session, message, name, at=None):
        """keep_result's work for one write transaction (or a replay's: `at`, when the cabinet sent it)."""
        server, raw = self.server, base64.b64decode(message)
        result = cm.mission_result(raw) if raw[0] == 0x82 else cm.race_result(raw)

        def keep():
            row = self._player(player, result["user"])
            if row is None:
                return None, False
            connection, moment = server._db(), int(time.time() if at is None else at)
            if result["kind"] == cm.CREW_RACE and self._own_crew(connection, row["id"]) == result["opponent"]:
                # Their own crew, which the cabinet was sent for a player of another: no race of one crew with another.
                return row, False
            store = missions.Missions(connection) if raw[0] == 0x82 else races.Races(connection)
            store.keep(row["id"], server._session_kept(session), result, name, moment)
            records_service.changed(connection)
            if server.activity is not None and session is not None:
                server.activity.end(session, at=at)
            return row, True
        return keep

    @staticmethod
    def _own_crew(connection, account_id):
        """The number a player's own crew has in the game's list of crews to race, or None in none."""
        mine = connection.execute("SELECT crew_id FROM crew_members WHERE account_id = ?", (account_id,)).fetchone()
        return races.CREWS_FROM + mine[0] if mine is not None else None

    def _player(self, player, user):
        """The account logged in (its login ID), when it is enabled and the message names it; else None."""
        row = self.server.accounts.by_login(player) if self.server.accounts is not None else None
        return row if row is not None and not row["disabled"] and row["id"] == user else None


# ------------------------------------------------------------------------------------------------ the messages


def session_mode(msg):
    """The mode of the session that ended (0x78, the first message of its end)."""
    return struct.unpack_from("<I", msg, MODE_AT)[0]


def session_experience(msg):
    """0x7A: (user number, the player's experience after the session)."""
    return struct.unpack_from("<II", msg, 8)


async def online(server, conn):
    """A cabinet came online: CREW CHALLENGE's sets and missions."""
    if server.accounts is None:
        return
    lists = await server.read(lambda accounts, records: server.crew_modes.lists(accounts.db))
    await conn.send_all(lists.messages)
    conn.missions = lists


async def logged_in(server, conn, answer):
    """A card login's part of the crew modes (`answer`: a Login): the crews and the missions this link has not been sent yet,
    then the player's own."""
    new = {number: crew for number, crew in answer.crews.items() if number not in conn.crews}
    known = conn.missions.missions if conn.missions is not None else {}
    out = [message for _, message in new.values()]
    if conn.missions is not answer.lists:
        out += missions.list_messages(answer.lists.sets, known)
        # What the game has now: the new ones beside the old.
        conn.missions = Lists(answer.lists.sets, answer.lists.messages, {**answer.lists.missions, **known})
    conn.crews.update(new)
    conn.members = answer.members
    await conn.send_all(out + answer.own)


def _playing(conn):
    """Whether a card's session goes on there. One that ended keeps its number for the result that may come after its end; a
    race or a mission that failed sends none."""
    return conn.session is not None and conn.ending is None


async def renew(server):
    """Let go of the cabinets where nobody has played for QUIET_SECONDS and whose lists are out of date."""
    now = time.monotonic()
    with server.lock:
        quiet = [c for c in server.connections if c.online and not _playing(c) and now - c.quiet > QUIET_SECONDS
                 and (c.crews or c.missions is not None)]
    for conn in quiet:
        stale = await server.read(lambda accounts, records, conn=conn: server.crew_modes.out_of_date(accounts.db, conn))
        if not stale:
            # Looked at again once more of that time has gone by.
            conn.quiet = now
        elif not _playing(conn) and conn.online:
            log.info("%s: its crews and missions are out of date: let go, to come back for the new ones", conn.address)
            conn.writer.close()


async def experience(server, conn, msg, not_kept):
    """0x7A: the player's experience after the session. STAR's, POP's and CLUB's is counted from their plays; a crew mode's
    is what it is above the last (the login's, or the session's before)."""
    user, total = session_experience(msg)
    earned, conn.experience = total - conn.experience, total
    if conn.ending not in (RACE, CHALLENGE) or server.accounts is None or not conn.player:
        return
    row, kept = await server.database(server.crew_modes.keep_experience, conn.player, user, earned, conn.crew_exp_kept,
                                      conn.session)
    if earned <= 0:
        return
    if not kept and row is not None and not isinstance(row, str):
        not_kept(conn, "%d experience for player %d" % (earned, user))
        return
    conn.crew_exp_kept += earned


async def result(server, conn, msg, not_kept):
    """A race's result (0x73, 0x72) or a mission's (0x82): kept for the player logged in on this cabinet when it names an
    opponent or a mission this link was sent, a mission's when it has all the mission needs."""
    if msg[0] == 0x82:
        read = cm.mission_result(msg)
        of = conn.missions.missions.get(read["mission"]) if conn.missions is not None else None
        # The kind the mission was sent as: the game names both.
        name = of["title"] if of is not None and of["kind"] == read["kind"] else None
        what = "mission %d" % read["mission"]
    else:
        read = cm.race_result(msg)
        name = (conn.members.get(read["opponent"]) if read["kind"] == cm.MEMBER_RACE
                else conn.crews.get(read["opponent"], (None,))[0])
        what = "race against %d" % read["opponent"]
    if server.accounts is None or not conn.player:
        not_kept(conn, "a %s of a guest" % what)
        return
    if name is None or conn.crew_results >= RESULTS_MOST:
        not_kept(conn, "a %s this login was not sent" % what if name is None else "more than %d crew results on one card"
                 " login" % RESULTS_MOST)
        return
    scores = [read["score"]] if msg[0] == 0x82 else [*read["scores"], read["bonus"], *read["opponent_scores"],
                                                     read["opponent_bonus"]]
    if max(scores) > messages.STAGE_MOST:
        not_kept(conn, "a %s with a score of %d" % (what, max(scores)))
        return
    if msg[0] == 0x82 and not missions.met(of["needs"], read):
        log.info("%s %s: %s played, not cleared (%s), score %d", conn.address, conn.player, what, name, read["score"])
        conn.session = None
        return
    row, kept = await server.database(server.crew_modes.keep_result, conn.player, conn.session, bytes(msg), name)
    conn.crew_results += 1
    if isinstance(row, str):
        log.info("%s %s: a %s kept in the spool until the database answers", conn.address, conn.player, what)
    elif not kept:
        not_kept(conn, "a %s for player %d" % (what, read["user"]))
    elif msg[0] == 0x82:
        log.info("%s %s: %s cleared (%s), score %d", conn.address, row["login_id"], what, name, read["score"])
    else:
        log.info("%s %s: %s (%s) %s, %d to %d", conn.address, row["login_id"], what, name,
                 "won" if read["won"] else "lost", sum(read["scores"]) + read["bonus"],
                 sum(read["opponent_scores"]) + read["opponent_bonus"])
    # The session ended with it; the next card starts the next one.
    conn.session = None
