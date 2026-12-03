"""What the site and the admin site know of the game server: its links (who is connected, who is logged in), when it
started, the messages it kept for the log page, whether it listens, and its hold while a restore or a reset rewrites
the database.

The pages read the game server through this alone (tests/test_architecture.py refuses any other way from web/), so
that the services can run apart: in one process (`--role all`, the default) it is the game server of this process,
read in memory (Local); a site or an admin service of the split reads the game service's presence rows instead (the
roles' own reader, beside this one), and the pages stay as they are.
"""

import asyncio
import contextlib
import json
import logging
import os
import socket
import threading
import time

from opendmt3.server import db

# How often each service of a split writes its row of presence, how long a row counts as here, and how long a row
# not written is kept at all (a service that stopped without taking it away: killed, its host gone).
EVERY = 10
FRESH = 30
FORGOTTEN = 300
# Seconds between a service's writes while it does not listen yet (its first write comes at its start, before its
# listener is up): its lamp lights within this once it listens, rather than EVERY seconds after.
STARTING = 1.0
# A reader asks the database at most once in this many seconds (the rail on every admin page reads it).
READ_SECONDS = 2.0
# The newest messages the game service puts in its row (the log page's list; a row stays small).
MESSAGES = 100

log = logging.getLogger("opendmt3.server")


def of(site):
    """The presence the pages read for `site`: its own (Site.presence), or one of its game server for a stand-in that
    has none (a test's site)."""
    found = getattr(site, "presence", None)
    return found if found is not None else Local(getattr(site, "game_server", None))


class Local:
    """The game server of this process, read in memory; `game` None for a site alone (no game server: no links, no
    start, nothing held). Each answer is a copy taken under the game server's own lock (GameServer.live, received):
    its loop goes on opening and closing links meanwhile."""

    def __init__(self, game):
        # The GameServer (or a test's stand-in with the same calls), or None.
        self._game = game

    @property
    def present(self):
        """Whether there is a game server to read (the site alone has none)."""
        return self._game is not None

    def links(self):
        """Every link now (GameServer.live: address, version, online, player, ...), a copy; none without a game
        server (or with a stand-in that keeps no links)."""
        if self._game is None or not hasattr(self._game, "live"):
            return []
        return list(self._game.live())

    def online(self):
        """How many links have said who they are (the cabinets connected, as the Status page counts them)."""
        return sum(1 for link in self.links() if link.get("online"))

    def started(self):
        """When the game server started (seconds since the epoch), or None without one."""
        return self._game.started if self._game is not None else None

    def received(self):
        """The messages the game server kept for the log page, oldest first (GameServer.received), a copy."""
        return list(self._game.received()) if self._game is not None else []

    def message_count(self):
        """How many messages the game server keeps now (the log page's count)."""
        return len(self._game.messages) if self._game is not None else 0

    def listening(self):
        """Whether the game server listens on its port now; None when that is not known (no game server, or one that
        cannot say)."""
        if self._game is None or not hasattr(self._game, "listening"):
            return None
        return bool(self._game.listening())

    def held(self):
        """The game server's reads and writes held for a `with` block (GameServer.paused: a restore or a reset rewrites
        the database under it), or nothing held without a game server."""
        return self._game.paused() if self._game is not None else contextlib.nullcontext()


def instance_name():
    """This process's own name among a service's (its host's name, a container's or a pod's, and its number)."""
    return "%s:%d" % (socket.gethostname()[:100], os.getpid())


def facts_of(role, game=None, launchers=None):
    """What the others show of this service now, as its row keeps it: the game's links and the newest messages it kept
    (with how many it keeps), the site's count of launchers heard unsigned."""
    facts = {}
    if game is not None:
        facts["links"] = list(game.live())
        kept = list(game.received())
        facts["messages"] = [dict(m, at=float(m["at"])) for m in kept[-MESSAGES:]]
        facts["kept"] = len(game.messages)
    if launchers is not None:
        facts["anonymous"] = launchers.anonymous()
    return facts


def database_now(connection):
    """The database's own clock, whole seconds since the epoch."""
    return int(connection.execute("SELECT %s" % db.dialect_of(connection).NOW).fetchone()[0])


def write(connection, service, instance, started, listening, facts, now=None):
    """This service's row of presence as it is now (made at its first write), and the rows of any service not written
    for FORGOTTEN gone. Each a statement of its own, outside the database-wide write lock: only this process writes its
    row, and a restore, which holds every write transaction off for as long as it runs, would make every service look
    gone meanwhile. Its time is the database's (NOW): the hosts of a split's services may have clocks apart, and a row
    judged by another host's would look old, or never."""
    at = int(now if now is not None else database_now(connection))
    text = json.dumps(facts, ensure_ascii=False, sort_keys=True)
    # Its start too: a container started again has its name and number back, and its old row may still be there.
    updated = connection.execute(
        "UPDATE service_presence SET started = ?, at = ?, listening = ?, facts = ? WHERE service = ? AND instance = ?",
        (int(started), at, int(bool(listening)), text, service, instance))
    if updated.rowcount == 0:
        connection.execute(db.dialect_of(connection).insert_new(
            "INSERT INTO service_presence (service, instance, started, at, listening, facts)"
            " VALUES (?, ?, ?, ?, ?, ?)", "service"),
            (service, instance, int(started), at, int(bool(listening)), text))
    connection.execute("DELETE FROM service_presence WHERE at < ?", (at - FORGOTTEN,))


def leave(connection, service, instance):
    """This service's row taken away (it stops)."""
    connection.execute("DELETE FROM service_presence WHERE service = ? AND instance = ?", (service, instance))


async def keep(database, role, collect, listening, stop, wait=None):
    """A split service's presence while it runs: its row written now and every EVERY seconds (collect(): its facts,
    listening(): whether its listener listens), every STARTING seconds while it does not listen yet, on a worker thread
    with a connection of its own, until `stop` (an asyncio.Event) is set; then its row taken away. A write that fails
    is said once and tried at the next. wait(seconds): the tests' (True once `stop` is set within them)."""
    instance, started, said = instance_name(), time.time(), False
    loop = asyncio.get_running_loop()

    async def waited(seconds):
        try:
            await asyncio.wait_for(stop.wait(), timeout=seconds)
            return True
        except asyncio.TimeoutError:
            return False
    wait = wait or waited

    def once():
        connection = database.connect("site")
        try:
            # Whether it listens, written and given back: the next write comes sooner while it does not yet.
            heard = listening()
            write(connection, role, instance, started, heard, collect())
            return heard
        finally:
            connection.close()
    while True:
        heard = False
        try:
            heard = await loop.run_in_executor(None, once)
            said = False
        except Exception as e:  # noqa: BLE001 (the database away: the service runs on, its row ages)
            if not said:
                log.warning("the %s service's presence was not written (%s): tried again every %d s", role, e, EVERY)
                said = True
        # Not listening yet (its start): written again within STARTING seconds, so its lamp lights as soon as it
        # listens; before, the first row said "not listening" for EVERY seconds after the service was up.
        if await wait(EVERY if heard else STARTING):
            break

    def gone():
        connection = database.connect("site")
        try:
            leave(connection, role, instance)
        finally:
            connection.close()
    try:
        await loop.run_in_executor(None, gone)
    except Exception:  # noqa: BLE001 (its row ages out on its own)
        pass


class Rows:
    """The game server as the site and admin services of a split read it: the game service's rows of presence (fresh
    within FRESH seconds), read at most once a READ_SECONDS. A restore or a reset holds the game service off by the
    database's write lock (Database.writes_held), so there is nothing of this process to hold. connect(): a connection,
    closed after. A row's age is told by the database's clock, as it was written; clock: the tests'."""

    def __init__(self, connect, clock=None):
        self._connect = connect
        self._clock = clock
        self._lock = threading.Lock()
        self._read = (None, [])

    def rows(self):
        """Every service's fresh row: {"service", "instance", "started", "at", "listening", "facts"}, newest first."""
        now = time.monotonic() if self._clock is None else self._clock()
        with self._lock:
            at, kept = self._read
            if at is not None and now - at < READ_SECONDS:
                return kept
        connection = self._connect()
        try:
            here = database_now(connection) if self._clock is None else int(now)
            found = connection.execute(
                "SELECT service, instance, started, at, listening, facts FROM service_presence WHERE at >= ?"
                " ORDER BY at DESC", (here - FRESH,)).fetchall()
        finally:
            connection.close()
        kept = [{"service": r[0], "instance": r[1], "started": int(r[2]), "at": int(r[3]), "listening": bool(r[4]),
                 "facts": json.loads(r[5]) if r[5] else {}} for r in found]
        with self._lock:
            self._read = (now, kept)
        return kept

    def _game(self):
        return [row for row in self.rows() if row["service"] == "game"]

    @property
    def present(self):
        """Whether a game service is here (a fresh row)."""
        return bool(self._game())

    def links(self):
        """Every link of every game service now."""
        return [dict(link) for row in self._game() for link in row["facts"].get("links", [])]

    def online(self):
        """How many links have said who they are."""
        return sum(1 for link in self.links() if link.get("online"))

    def started(self):
        """When the game service started (the earliest of its processes'), or None without one."""
        game = self._game()
        return min(row["started"] for row in game) if game else None

    def received(self):
        """The newest messages each game service kept, oldest first."""
        return sorted((dict(m) for row in self._game() for m in row["facts"].get("messages", [])),
                      key=lambda m: m.get("at", 0))

    def message_count(self):
        """How many messages the game services keep."""
        return sum(int(row["facts"].get("kept", 0)) for row in self._game())

    def listening(self):
        """Whether a game service listens now (none here: it does not)."""
        return any(row["listening"] for row in self._game())

    def held(self):
        """Nothing of this process to hold: a restore and a reset hold the game service's writes off by the database's
        write lock (backups.writes_held)."""
        return contextlib.nullcontext()

    def anonymous(self):
        """The launchers heard unsigned by every site service: {"count", "now"} summed."""
        out = {"count": 0, "now": 0}
        for row in self.rows():
            heard = row["facts"].get("anonymous") or {}
            out["count"] += int(heard.get("count", 0))
            out["now"] += int(heard.get("now", 0))
        return out
