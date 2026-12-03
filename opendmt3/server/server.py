"""The game server: accepts cabinets on TCP 4725 and hands each decrypted message to its handler.

Handlers are registered by header with @handles. Until the handshake has let a client online, only its answer
(0x02) is read. A message with no handler yet is named in the log once per connection, and logged with its first
bytes at the debug level (--verbose), so a session with the real client shows what to build next; otherwise it is
ignored: the client keeps going without an answer for the messages it only reports.

The last MESSAGES_KEPT messages received are also kept in memory for the admin's log page: the header, the
size, and only for messages without a handler their first bytes (handled ones carry card numbers, and so do the
login messages without a handler yet: messages.CARRIES_SECRETS).

One address (an IPv6 /64, services/limits.py) holds at most PER_ADDRESS links and sends at most
connection.BYTES_PER_MINUTE a minute over all of them, a budget a new link does not refill. What is refused (links,
cards, results) is logged once per address a minute, with how many there were (Refusals).

The event loop never runs a query: every look into the database and every write runs on the game server's own
database thread (GameServer.database), one at a time and in the order asked, while the loop goes on answering every
cabinet's keep-alives. A card login's first places come from memory (services/firsts.py). A write that finds the
database held by another connection waits for it, and a write transaction that still finds it held is tried again
until it goes through (write): a player's results are never lost to a busy file, and no cabinet waits meanwhile.
"""

import asyncio
import base64
import collections
import concurrent.futures
import contextlib
import functools
import logging
import sqlite3
import threading
import time
import uuid

from opendmt3.server import connection, crew_modes, crypto, db, grades, messages, metrics
# A failed write's end (the local name `db` is a connection inside GameServer.write).
from opendmt3.server.db import errors as db_errors
from opendmt3.server.services import accounts as accounts_service
from opendmt3.server.services import activity as activity_service
from opendmt3.server.services import cards, catalog, firsts, limits, maintenance, players
# The crew points a session earns go to the player's crew (the game's count, or the server's by the game's table).
from opendmt3.server.services import crews, races
from opendmt3.server.services import records as records_service

log = logging.getLogger("opendmt3.server")

DEFAULT_PORT = 4725         # the port in the game's networksetting.ini
MAX_CONNECTIONS = 64        # cabinets at once; a small server has a few, a flood gets no more than this
# Links from one address at once. Cabinets behind one router (a game centre, a house) share its address; a server
# has far fewer than this, and one address can no longer take every place.
PER_ADDRESS = 16
# Cleared stages kept from one card login. The game sends a credit's results once, at its end, in one 0x6E with
# room for three stages; how many stages a credit holds is not known from the game, so this is a cap with
# room to spare, not a value of the game. Normal play never comes near it; forged results stop at it.
STAGES_PER_LOGIN = 8
LOGGED_BYTES = 64           # how much of an unhandled message the debug log shows
MESSAGES_KEPT = 500         # received messages the admin's log page can show (older ones drop off)
KEPT_BYTES = 32             # how much of an unhandled message that page shows
MINUTE = 60.0               # the stretch the byte budget and the refusal log count over
SENDERS_KEPT = 4096         # addresses the byte budgets and the refusal log remember at most
SWEEP_EVERY = 15.0          # seconds between tidying them (a minute that ended is told and forgotten)
MARKS_EVERY = 86400.0       # seconds between throwing away the old marks of the results written (_keep)
MARKS_KEPT = 30 * 86400     # how old they are by then: a write is tried again within seconds
# How long a write transaction of the game server is tried again while the database stays held past the busy timeout
# (db.BUSY_SECONDS each try), before it gives up and the failure is logged: far past any restore or backup.
WRITE_PATIENCE = 600.0
# How long a cabinet's results wait for a database that is held or away before they go to the spool
# (services/spool.py), so the database thread is free for the next cabinet; how often the spool is tried again while it
# holds results; and keep_results' answer for results handed to it (written in order once the database is back).
SPOOL_PATIENCE = 10.0
SPOOL_RETRY_SECONDS = 5.0
SPOOLED = "spooled"
CREW_PLACES_SECONDS = 60.0  # how long the crews' places found at a login are shown at the next ones
# The game's counts on the operations port's /metrics, each label's values a closed list: card logins by
# their result, the stages kept by the game's mode and those not kept by why, and how long a card login took to answer.
LOGINS = metrics.REGISTRY.counter("opendmt3_card_logins_total", "Card logins by their result.", ("result",))
PLAYS = metrics.REGISTRY.counter("opendmt3_plays_recorded_total", "Stages kept, by the game's mode.", ("mode",))
NOT_KEPT = metrics.REGISTRY.counter("opendmt3_plays_refused_total", "Stages not kept, by why.", ("reason",))
LOGIN_SECONDS = metrics.REGISTRY.histogram("opendmt3_login_seconds", "How long a card login took to answer.")
# A pause between two tries, so a held database is not asked again at once.
WRITE_RETRY_PAUSE = 0.2
# The longest paused() waits for the game server's threads to be free (a write waiting for a database another program
# holds), before it gives up with an error rather than run its block unheld.
PAUSE_MOST = 300.0
# The longest a hold lasts once had, counted from when the block began, whatever the block does (a restore or a reset
# of the largest database takes minutes): past it the game server goes on, and says so.
HOLD_MOST = 3600.0
# Threads that read for the game server beside its one writer (a card login's records and DJ card), each on a
# connection of its own: with the write-ahead log a read never waits for the writer, and a long history's records (45
# ms for the busiest player of 300,000 plays) no longer hold up every other cabinet's writes and logins.
READ_THREADS = 2

HANDLERS = {}


def handles(header):
    """Register a function(server, connection, message) for one client header."""
    def register(fn):
        if header in HANDLERS:
            raise ValueError("two handlers for 0x%02x" % header)
        if header not in messages.TO_SERVER and header not in messages.VARIABLE_TO_SERVER:
            raise ValueError("0x%02x is not a message the client sends" % header)
        HANDLERS[header] = fn
        return fn
    return register


class Refusals:
    """What was refused, logged once per address a minute: the first refusal at once (with its detail), then at the
    minute's end how many more came and why, so a flood of refusals writes a line a minute, not a line each."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        # address -> [start of its minute, how many more of each reason]; the oldest minute first.
        self._open = collections.OrderedDict()

    def note(self, who, reason, detail=""):
        """One refusal of `who` (an address, limits.sender) for `reason`; `detail` goes only in the first line."""
        now = self.clock()
        self.flush(now)
        counted = self._open.get(who)
        if counted is not None:
            # Already told this minute: counted, and told at the minute's end.
            counted[1][reason] += 1
            return
        log.warning("%s refused: %s%s", who, reason, " (%s)" % detail if detail else "")
        self._open[who] = [now, collections.Counter()]
        if len(self._open) > SENDERS_KEPT:
            # Too many addresses at once: the oldest minute is told now instead of kept.
            oldest, (_, reasons) = self._open.popitem(last=False)
            self._tell(oldest, reasons)

    def flush(self, now=None, everything=False):
        """Tell the minutes that ended (all of them with `everything`, when the server stops)."""
        now = self.clock() if now is None else now
        while self._open:
            who, (start, reasons) = next(iter(self._open.items()))
            if not everything and now - start < MINUTE:
                # Oldest first: the rest are younger still.
                break
            del self._open[who]
            self._tell(who, reasons)
            if reasons and not everything:
                # Still coming: the next minute's are counted too, and told at its end (one line a minute).
                self._open[who] = [now, collections.Counter()]

    @staticmethod
    def _tell(who, reasons):
        if reasons:
            log.warning("%s refused %d more times in a minute: %s", who, sum(reasons.values()),
                        ", ".join("%s (%d)" % (reason, n) for reason, n in reasons.most_common()))


class GameServer:
    """Listens for cabinets; keeps the live connections for the pages that list them."""

    def __init__(self, host="127.0.0.1", port=DEFAULT_PORT, rng=None, accounts=None, records=None, activity=None,
                 webhook=None, data=None, spool=None):
        self.host, self.port = host, port
        # The data folder: the song list and the card tables read from the game, and whether the admin put the
        # server in maintenance (services/maintenance.py).
        self.data = data
        self.rng = rng                   # tests pass a seeded one; otherwise the system's
        self.accounts = accounts         # services.accounts.Accounts; without it every login is refused
        self.records = records           # services.records.Records; without it results are only logged
        self.activity = activity         # services.activity.Activity; without it cabinets and sessions go unrecorded
        self.webhook = webhook           # services.notify.Webhook: told when a first place changes hands
        self.spool = spool               # services.spool.Spool: results kept while the database is away (None: none)
        self._replayer = None            # the task that writes the spool's results back (while there is a spool)
        self.connections = set()
        self.messages = collections.deque(maxlen=MESSAGES_KEPT)
        # The site reads those two from its worker threads while the loop changes them: each change and each copy
        # (live(), received()) takes this lock, so a reader never meets a table changing under it.
        self.lock = threading.Lock()
        self.started = time.time()
        self.links = collections.Counter()      # address -> links open from it now
        self.budgets = {}                        # address -> [start of its minute, bytes received in it]
        self.refusals = Refusals()
        # Each chart's first place, in memory (services/firsts.py), made at start() when the server keeps records.
        self.firsts = None
        # The crews' places as the last login that made them found them: (when, the week they are of, the places).
        self._crew_places = None
        # CREW RACE and CREW CHALLENGE: their lists, their results.
        self.crew_modes = crew_modes.CrewModes(self)
        # The first places as the messages a login sends (first_places): (the table's version, the song list, the
        # messages), the database thread's own.
        self._first_messages = None
        # The one thread every write of the game server runs on, in the order asked (database()), made at start() and
        # ended at close().
        self._database = None
        # The threads its reads run on beside it (read()), each with its own connection to the database file
        # (_reader), made at start() for a database in a file and ended at close(); None: reads go to the writer.
        self._reading = None
        self._read_path = None
        self._readers = threading.local()
        # Every reading connection opened, closed at close() (each thread opens its own, so a list of them all).
        self._read_connections = []
        self._read_lock = threading.Lock()
        # The tasks serving the links now: close() waits for them to end (their sessions' ends are written) before
        # it ends the database's thread.
        self._serving = set()
        self._server = None
        self._sweeper = None

    # ------------------------------------------------------------------------------ the database's thread

    async def database(self, fn, *args, **kwargs):
        """fn(*args, **kwargs) on the game server's database thread, its result (or its exception) back here: the
        loop goes on with every other cabinet while it runs or waits for a busy database. One at a time, in the order
        asked, so the connection the services share is never used by two threads at once."""
        if self._database is None:
            # Before start() or after close() (a test's direct call): on this thread, as before there was one.
            return fn(*args, **kwargs)
        return await asyncio.get_running_loop().run_in_executor(self._database, functools.partial(fn, *args, **kwargs))

    @contextlib.contextmanager
    def paused(self):
        """Hold the game server's database thread for as long as the `with` block runs (from any thread but the loop:
        a site's request putting a backup back). The thread first finishes what it was doing; what cabinets ask of it
        meanwhile waits and runs after, in order (the loop answers their keep-alives all the while). Held for
        PAUSE_MOST seconds at most."""
        pools = [(pool, 1) for pool in (self._database,) if pool is not None]
        if self._reading is not None:
            # The reading threads too, every one of them: no login reads the database while it is put back.
            pools.append((self._reading, READ_THREADS))
        if not pools:
            # No thread (not started, or closed): nothing to hold.
            yield
            return
        release = threading.Event()
        holding = threading.Semaphore(0)
        # When the block began (every thread held), for the holds' own limit.
        began = [None]

        def hold():
            # Runs once a thread is free: it waits here until the block ends, HOLD_MOST from the block's beginning at
            # the very most (said, for a block that never ends).
            holding.release()
            while not release.wait(1.0):
                if began[0] is not None and time.monotonic() - began[0] > HOLD_MOST:
                    log.error("the game server was held for %d s by a restore or a reset: it goes on", HOLD_MOST)
                    return
        held = 0
        try:
            for pool, count in pools:
                for _ in range(count):
                    pool.submit(hold)
                    held += 1
        except RuntimeError:
            # The server is closing (its threads take nothing new, and what is queued still runs): the block would run
            # beside it unheld, so it does not run.
            release.set()
            raise RuntimeError("the game server is closing") from None
        try:
            # Every thread asked for is free and held from here on; one that is not within PAUSE_MOST (a write waiting
            # that long for a database another program holds) is an error, never a block run unheld.
            deadline = time.monotonic() + PAUSE_MOST
            for _ in range(held):
                if not holding.acquire(timeout=max(0.0, deadline - time.monotonic())):
                    raise TimeoutError("the game server's database work did not stop within %d s" % PAUSE_MOST)
            began[0] = time.monotonic()
            yield
        finally:
            release.set()

    def _file(self):
        """The file the game server's database is in, or None (no database, or one in memory: no other connection
        reaches it)."""
        shared = self._db()
        if shared is None or not isinstance(shared, sqlite3.Connection):
            # No database, or a server's: no file, and the reads go on the database thread's own connection.
            return None
        for _, name, path in shared.execute("PRAGMA database_list").fetchall():
            if name == "main":
                return path or None
        return None

    def _db(self):
        """The connection the services share (the records', else the accounts'), or None without either."""
        for service in (self.records, self.accounts, self.activity):
            if service is not None:
                return service.db
        return None

    def write(self, work, mark=None, patience=WRITE_PATIENCE, counted=None):
        """work() inside one write transaction on the database thread: all of it is kept or none. The layer's write
        (db.write) takes the write lock first (SQLite's BEGIN IMMEDIATE, a server's database-wide lock), waiting up to
        db.BUSY_SECONDS for another connection's write; while the database stays held, or a server's is away, the whole
        transaction is tried again (nothing of a failed try was kept), for up to `patience` seconds. mark: the guard a
        server database keeps against doing it twice (a spooled result's key: errors.DONE then). The first places
        follow what it wrote (services/firsts.py); `counted`: how many changes its result says it
        counted for the site's lists (none without it)."""
        shared = self._db()
        # What the connection had written before this transaction: the first places follow from there.
        before = shared.total_changes
        told = []

        def waiting(error):
            # Said once per write: the database is held by someone else (a restore, another program) or away.
            if not told:
                log.warning("the database is busy; the game server's write waits for it (%s)", error)
                told.append(error)
        result = db.write(shared, work, patience=patience, pause=WRITE_RETRY_PAUSE, mark=mark, waiting=waiting)
        if self.firsts is not None and result is not db_errors.DONE:
            # The game server's own write: the first places followed its plays already (offer).
            self.firsts.follow(before, counted(result) if counted is not None else 0)
        return result

    # ------------------------------------------------------------------------- what the site reads of it

    def live(self):
        """The links open now, as the site lists them (from any thread): [{"address", "online", "player" (the login ID
        logged in, or None), "version"}], by address. Each value is the link's as the loop last set it."""
        with self.lock:
            links = list(self.connections)
        return sorted(({"address": c.address, "online": c.online, "player": c.player,
                        "version": c.answer.version if c.answer else ""} for c in links), key=lambda c: c["address"])

    def live_counts(self):
        """The metrics' reading of the game now (from any thread): the links open, the addresses they come from, the
        database work waiting for its thread (0 before start() and after close())."""
        with self.lock:
            links = len(self.connections)
            addresses = len({c.address for c in self.connections})
        pool = self._database
        # The executor's own queue: what was asked of the database thread and not yet begun.
        waiting = pool._work_queue.qsize() if pool is not None else 0
        return {"links": links, "addresses": addresses, "waiting": waiting}

    def listening(self):
        """True while the game's port takes links (between start() and close())."""
        server = self._server
        return server is not None and server.is_serving()

    def received(self):
        """The messages kept for the admin's log (from any thread), oldest first: a copy."""
        with self.lock:
            return list(self.messages)

    # ------------------------------------------------------------------------------- what a login sends

    def card(self, row, records=None):
        """The DJ card's fields for an account's 0x65 (services/cards.py): its experience from the stages it
        cleared (read through `records`: the game server's own, or a reading thread's), its icon, title, comment and
        note skin, as far as the game's tables (read into the data folder) have them, and its crew."""
        tables = self.tables()
        records = records if records is not None else self.records
        connection = records.db if records is not None else self._db()
        return cards.of(row, tables, records, self.crew(connection, row["id"]) if connection is not None else None)

    def crew(self, connection, account_id):
        """A player's crew as the game shows it (crews.Crews.shown), or None: its points as they are now, its places as
        they were at most CREW_PLACES_SECONDS ago (they are counted over every crew's points)."""
        week, now, made = activity_service.week_start(time.time()), time.monotonic(), self._crew_places
        mine = crews.Crews(connection)
        if made is None or made[1] != week or now - made[0] > CREW_PLACES_SECONDS:
            if mine.of(account_id) is None:
                return None
            # Taken whole by whoever reads it: two logins at once may both count, the last one's stays.
            made = self._crew_places = (now, week, mine.places(week))
        return mine.shown(account_id, made[2])

    def tables(self):
        """The tables read from the game ({} without them)."""
        return cards.load(self.data) if self.data else {}

    def songs(self):
        """The server's song list ({} without one: then every song number is taken as it comes)."""
        return catalog.load(self.data) if self.data else {}

    def my_records(self, row, songs, records=None):
        """The messages of the player's own best on each chart they cleared (its score, max combo and trophy), for the
        song select's MY RECORD, MAX COMBO and the trophy on its tile (before 0x65), read through `records` (the game
        server's own, or a reading thread's): emptied first, the last player's records with it (the game would otherwise
        show them to this one)."""
        out = [messages.clear_my_records()]
        records = records if records is not None else self.records
        if records is None:
            return out
        for best in records.own_charts(row["id"]):
            # Only what the game keeps lists for: STAR and POP, its four patterns, songs it has.
            if best["mode"] in messages.SONG_SELECT_MODES and _charted(songs, best):
                # The game has no trophy above its all combo (a perfect play's tile shows that one).
                out.append(messages.my_record(best["mode"], best["song"], best["pattern"], best["score"], best["combo"],
                                              min(best["trophy"], grades.ALL_COMBO)))
        return out

    def first_places(self, songs):
        """The messages of each chart's first place on this server, for the song select's BEST RECORD and its DJ,
        from memory (services/firsts.py: built again first only when the database changed in a way it did not
        follow). None without records."""
        if self.records is None:
            return None
        if self.firsts is None:
            # A server that was never started (a test's own): the table made for it on first use.
            self.firsts = firsts.FirstPlaces(self.records)
        places = self.firsts.places()
        made = self._first_messages
        if made is not None and made[0] == self.firsts.version and (made[1] is songs or made[1] == songs):
            # The same table and the same song list as the last login: the same messages (made once, 35 ms on a long
            # history). The song list's object stays the same while its file does; without a file each look gives an
            # empty one of its own, equal to the last.
            return made[2]
        out = [messages.clear_bests()]
        for first in places:
            # The game indexes its lists by mode without a check: only its own modes and patterns go out, and with a
            # song list only its songs (a first place on a song nobody has would go to every cabinet).
            if first.mode in messages.BEST_MODES and _charted(songs, first._asdict()):
                out.append(messages.best_record(first.mode, first.song, first.pattern, first.score, first.dj_name))
        # Kept by the database thread, the only one that makes them; a tuple, so no login changes another's.
        self._first_messages = (self.firsts.version, songs, tuple(out))
        return self._first_messages[2]

    def card_login(self, card, host, last_session):
        """A card login's whole look into the database, on the database thread: the account whose card it is, and for
        an enabled one everything its answer sends (its records, its DJ card, the server's first places) and its new
        play session on the cabinet `host` (ending the cabinet's last one, `last_session`). Returns (the account's
        row or None, None) for a card that does not log in, else (row, {"records", "card", "firsts", "session"})."""
        row = self.accounts.by_card(card) if self.accounts is not None else None
        if row is None or row["disabled"]:
            return row, None
        songs = self.songs()
        answer = {"records": self.my_records(row, songs), "card": self.card(row),
                  "crew_modes": self.crew_modes.login(self.accounts.db, row), "firsts": self.first_places(songs),
                  "session": None}
        if self.activity is not None:
            def session():
                # Another card on the same cabinet ends the last player's session; the new one starts with it.
                self.activity.end(last_session)
                return self.activity.start(host, row["id"])
            answer["session"] = self.write(session)
        return row, answer

    async def read(self, fn, *args):
        """fn(accounts, records, *args) on a reading thread, with that thread's own services on its own connection
        (_reader), its result (or its exception) back here; on the database's thread with the game server's own
        services when there are no reading threads (before start(), or a database not in a file)."""
        if self._reading is None:
            return await self.database(fn, self.accounts, self.records, *args)
        return await asyncio.get_running_loop().run_in_executor(self._reading,
                                                                functools.partial(self._on_reader, fn, *args))

    def _on_reader(self, fn, *args):
        """read()'s work on a reading thread: fn with the thread's own services."""
        accounts, records = self._reader()
        return fn(accounts, records, *args)

    def _reader(self):
        """This reading thread's own (accounts, records) on a connection of its own, opened at its first read and
        closed at close(). Each read is its own transaction (autocommit): it sees every write committed before it."""
        mine = getattr(self._readers, "services", None)
        if mine is None:
            own = db.connect(self._read_path)
            with self._read_lock:
                self._read_connections.append(own)
            mine = self._readers.services = (
                accounts_service.Accounts(own) if self.accounts is not None else None,
                records_service.Records(own) if self.records is not None else None)
        return mine

    def login_reads(self, accounts, records, card):
        """A card login's reads, on a reading thread (read()): the account whose card it is and, for an enabled one,
        what its answer sends from the database but the first places: its records and its DJ card. (row, None) for a
        card that does not log in."""
        # The count of changes to players and plays first (a reset, a restore, a player renamed or disabled): the
        # writer finds it moved when one came between these reads and its own look (login_writes).
        changes = records_service.changes(records.db if records is not None else None)
        row = accounts.by_card(card) if accounts is not None else None
        if row is None or row["disabled"]:
            return row, None
        songs = self.songs()
        return row, {"records": self.my_records(row, songs, records), "card": self.card(row, records),
                     "crew_modes": self.crew_modes.login(accounts.db, row), "changes": changes}

    def login_writes(self, card, read, changes, host, last_session):
        """The rest of a card login, on the database's thread: the account looked up again on the writer's own
        connection, then the first places (from memory) and the new play session. None when the account is not the
        one the reads found (deleted, disabled or given another card since, or put back from a backup), or when
        players or plays changed since the reads (`changes`: a reset or a restore held the writer between them): the
        caller logs in again on this thread alone (card_login), so no answer mixes before and after."""
        row = self.accounts.by_card(card)
        if row is None or row["disabled"] or row["id"] != read["id"] or records_service.changes(
                self.records.db if self.records is not None else None) != changes:
            return None
        answer = {"firsts": self.first_places(self.songs()), "session": None}
        if self.activity is not None:
            def session():
                # Another card on the same cabinet ends the last player's session; the new one starts with it.
                self.activity.end(last_session)
                return self.activity.start(host, row["id"])
            answer["session"] = self.write(session)
        return row, answer

    async def login(self, card, host, last_session):
        """A card login's look into the database: its reads on a reading thread beside the writer (login_reads),
        the rest on the database's thread (login_writes). (row or None, None) for a card that does not log in, else
        (row, {"records", "card", "firsts", "session"}), as card_login gives them."""
        if self.accounts is None:
            return None, None
        row, read = await self.read(self.login_reads, card)
        if read is None:
            return row, None
        changes = read.pop("changes")
        written = await self.database(self.login_writes, card, row, changes, host, last_session)
        if written is None:
            # The account, or the players and plays, changed between the reads and the writer's look (rare): all of
            # it again, on the writer.
            return await self.database(self.card_login, card, host, last_session)
        row, rest = written
        return row, dict(read, **rest)

    def keep_results(self, player, address, session, mode, records, kept_before, count_crew=True):
        """A 0x6E's stages, on the database thread: the account logged in (`player`, its login ID) checked again, then
        each stage the game can have sent kept for it, all in one write transaction with the session's end (an account
        the site disables meanwhile cannot slip in between the check and the plays). Returns (row, what became of each
        stage: (record, why it was not kept or None, the first place it took from another player or None)); row None
        (a guest) or disabled: (row, None), nothing kept.

        A session that kept a stage earns the player's crew its mode's crew points by the game's own table (the server's
        count, in the same transaction) when they are the server's to count (`count_crew`): not when the game counts them
        itself (0x7B: the login named the player's crew), nor a second time in one login (the game counts once a session).

        The stages' raw bytes go into a spool as base64 (its entries are JSON)."""
        return self._keep("results", self._keep_work(player, address, session, mode, records, kept_before, count_crew),
                          lambda: {"player": player, "address": address, "session": session, "mode": mode,
                                   "records": [dict(r, raw=base64.b64encode(r["raw"]).decode("ascii")) for r in records],
                                   "kept_before": kept_before, "count_crew": bool(count_crew)})

    def _keep(self, kind, work, body, counted=None):
        """One message of a session's results written by `work`, its answer.

        With a spool (services/spool.py), one the database does not take within SPOOL_PATIENCE (held, or a server's
        away) is kept there instead (`body`() is what the replay makes the work from again), and after it every one while
        any waits (in order): (SPOOLED, None) then, written by the replay through the same work once the database is
        back.

        One key is the write's mark and the entry's in the spool: a server database whose answer to the commit was lost has
        it, and neither the next try nor the replay does the work again."""
        key, answered = uuid.uuid4().hex, []

        def marked():
            answered.append(work())
            return answered[-1]

        def write(**how):
            # (An SQLite file's commit answers here or did not happen: no mark for every result there.)
            result = self.write(marked, mark=None if isinstance(self._db(), sqlite3.Connection) else key, counted=counted,
                                **how)
            # Found done: the try whose commit's answer was lost had this one.
            return answered[-1] if result is db_errors.DONE else result
        if self.spool is None:
            return write()
        # What waits in the spool already goes first: this one after it, never before.
        if not self.spool.counts()["waiting"]:
            try:
                return write(patience=SPOOL_PATIENCE)
            except Exception as e:  # noqa: BLE001 - read: away or held (spooled), anything else raised
                if not db_errors.retryable(e):
                    raise
                log.warning("the database did not take a session's %s within %g s (%s): kept in the spool",
                            kind.replace("_", " "), SPOOL_PATIENCE, e)
        self.spool.put(kind, body(), key=key)
        return SPOOLED, None

    def _replay_one(self, kind, body, key, at):
        """One spooled result written through the same work as one written at once (the same checks), its key the
        write's mark: a try after a crash between the commit and the entry's removal does nothing (spool.replay)."""
        if kind in ("points", "crew_points"):
            work = self._points_work if kind == "points" else self._crew_points_work
            result = self.write(work(at=at, **body), mark=key, patience=SPOOL_PATIENCE)
            if result is not db_errors.DONE:
                log.info("%s: %d %s from the spool, %s (sent at %s)", body["player"], body["points"],
                         "MAX points" if kind == "points" else "crew points", "kept" if result[1] else "not kept",
                         time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(at)))
            return
        if kind in ("experience", "crew_result"):
            work = self.crew_modes.experience_work if kind == "experience" else self.crew_modes.result_work
            result = self.write(work(at=at, **body), mark=key, patience=SPOOL_PATIENCE,
                                counted=crew_modes.counted)
            if result is not db_errors.DONE:
                log.info("%s: a crew session's %s from the spool, %s (sent at %s)", body["player"],
                         "experience" if kind == "experience" else "result", "kept" if result[1] else "not kept",
                         time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(at)))
            return
        if kind != "results":
            raise ValueError("the spool holds an entry of a kind the game server does not write: %s" % kind)
        # Read from their bytes again: a result spooled by the version before comes as this one reads it.
        records = [messages.record(body["mode"], base64.b64decode(r["raw"])) for r in body["records"]]
        # At the moment the cabinet sent it: the plays and the session's end keep their own time.
        result = self.write(self._keep_work(body["player"], body["address"], body["session"], body["mode"], records,
                                            body["kept_before"], body["count_crew"], at=at),
                            mark=key, patience=SPOOL_PATIENCE)
        if result is not db_errors.DONE:
            row, outcome = result
            # The spool's stages counted once written, as those written at once are (stage_results).
            counted(body["mode"], row, outcome, len(records))
            kept = sum(1 for _, why, _ in outcome or () if why is None)
            log.info("%s %s: %d of %d stages kept from the spool (sent at %s)", body["address"], body["player"], kept,
                     len(records), time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(at)))

    async def _replay(self):
        """While the server runs with a spool: what it holds written once the database takes it again, oldest first,
        on the database thread (spool.replay stops at the first that meets the database away again)."""
        while True:
            await asyncio.sleep(SPOOL_RETRY_SECONDS)
            try:
                if self.spool.counts()["waiting"]:
                    done = await self.database(self.spool.replay, self._replay_one)
                    if done["done"] or done["refused"]:
                        log.info("the spool: %d results written, %d refused, %d waiting", done["done"],
                                 done["refused"], done["left"])
            except Exception:  # noqa: BLE001 - logged, tried again at the next round
                log.exception("the spool's replay failed")

    def _keep_work(self, player, address, session, mode, records, kept_before, count_crew, at=None):
        """keep_results' work for one write transaction (or a replay's: `at`, when the cabinet sent it; None: now): the
        function db.write runs."""
        songs = self.songs()

        def keep():
            row = self.accounts.by_login(player) if self.accounts is not None else None
            if row is None or row["disabled"]:
                return row, None
            outcome, kept, cleared = [], kept_before, []
            for record in records:
                why = _why_not_kept(mode, record, songs)
                if why is None and kept + _stages_in(record) > STAGES_PER_LOGIN:
                    why = "more than %d stages on one card login" % STAGES_PER_LOGIN
                if why is not None:
                    outcome.append((record, why, None))
                    continue
                kept += _stages_in(record)
                cleared.append(record["score"])
                taken = None
                if self.records is not None:
                    # The chart's first place before this play, for the players' chat (only when it is told).
                    before = self.records.top(mode, record["song"], record["pattern"]) if self.webhook else None
                    number, moment = self.records.add(row["id"], address, mode, record,
                                                      session_id=self._session_kept(session), at=at)
                    if self.firsts is not None:
                        # The first places follow the play at once: the next login sends it without a look.
                        self.firsts.offer(firsts.Place(mode, record["song"], record["pattern"], record["score"],
                                                       row["dj_name"], moment, number, row["id"]))
                    if before is not None and before[0] != row["id"] and record["score"] > before[2]:
                        # First place taken from someone else.
                        taken = before
                outcome.append((record, None, taken))
            if count_crew and any(why is None for _, why, _ in outcome):
                # The session kept a stage: its mode's crew points (the bonus the game's table gives a session of it) to
                # the player's crew, if they are in one.
                bonus = self._crew_bonus(mode)
                if bonus:
                    crews.Crews(self._db()).credit(row["id"], bonus, "server",
                                                          session_id=self._session_kept(session), now=at)
            if mode == races.POP and len(cleared) == races.STAGES and self._session_kept(session) is not None:
                # Three stages of POP cleared in one session: what others race, when no session before it was better.
                races.Races(self._db()).offer(row["id"], session, sum(cleared))
            if self.activity is not None and session is not None:
                # The results come when the player's game is over: the session ends here, not when the cabinet (left
                # on for days) finally disconnects. The next card starts the next one.
                self.activity.end(session, at=at)
            return row, outcome
        return keep

    def _crew_bonus(self, mode):
        """The crew points the game's table gives a session of `mode` (its win bonus: a session's total result counts
        it so), or 0 without the table (no value is made up) or for a mode past it."""
        table = self.tables().get("crew_points") or []
        return table[mode][0] if 0 <= mode < len(table) else 0

    def keep_crew_points(self, player, user, points, max_points, kept_before, session):
        """A 0x7B's crew points, on the database thread: credited to the crew of the account logged in (`player`, its
        login ID), checked again, when the message names that account (`user`) and what this card login brought by the
        game's count stays within what a login can bring (crews.EARNED_MOST, MAX_EARNED_MOST). Returns the row and
        whether they were kept (not when the player is in no crew), or (SPOOLED, None)."""
        body = {"player": player, "user": user, "points": points, "max_points": max_points, "kept_before": kept_before,
                "session": session}
        return self._keep("crew_points", self._crew_points_work(**body), lambda: body)

    def _crew_points_work(self, player, user, points, max_points, kept_before, session, at=None):
        """keep_crew_points' work for one write transaction (or a replay's: `at`, when the cabinet sent it)."""
        def keep():
            row = self.accounts.by_login(player) if self.accounts is not None else None
            if row is None or row["disabled"] or row["id"] != user:
                return row, False
            if kept_before[0] + points > crews.EARNED_MOST or kept_before[1] + max_points > crews.MAX_EARNED_MOST:
                return row, False
            crew = crews.Crews(self._db()).credit(row["id"], points, "game", session_id=self._session_kept(session),
                                                  max_points=max_points, now=at)
            return row, crew is not None
        return keep

    def keep_points(self, player, user, points, kept_before):
        """A 0x79's MAX points, on the database thread: added to the balance of the account logged in (`player`, its
        login ID), checked again, when the message names that account (`user`, the number 0x65 gave it) and what this
        card login earned with it stays within what a login can earn. Returns the row and whether they were kept, or
        (SPOOLED, None)."""
        body = {"player": player, "user": user, "points": points, "kept_before": kept_before}
        return self._keep("points", self._points_work(**body), lambda: body)

    def _points_work(self, player, user, points, kept_before, at=None):
        """keep_points' work for one write transaction (or a replay's: `at`, when the cabinet sent it)."""
        def keep():
            row = self.accounts.by_login(player) if self.accounts is not None else None
            if row is None or row["disabled"] or row["id"] != user:
                return row, False
            if kept_before + points > players.EARNED_MOST:
                return row, False
            # With the bonus of the crew's missions on top (within what a login can earn all the same).
            return row, players.Players(self._db()).earned(
                row["id"], min(self.crew_modes.points(self._db(), row["id"], points, at), players.EARNED_MOST))
        return keep

    def _session_kept(self, session):
        """`session` when the database still has it, else None: a restore can take the session a cabinet is in back
        out of the database, and a play pointing at a session that is not there would be refused."""
        if session is None:
            return None
        found = self._db().execute("SELECT 1 FROM sessions WHERE id = ?", (session,)).fetchone()
        return session if found else None

    def spend(self, who, size):
        """Count `size` bytes received from `who` this minute; False once its minute's bytes pass
        connection.BYTES_PER_MINUTE. Every link from the address shares the count, and a new link keeps it."""
        now = time.monotonic()
        budget = self.budgets.get(who)
        if budget is None or now - budget[0] >= MINUTE:
            if budget is None and len(self.budgets) >= SENDERS_KEPT:
                # Many addresses at once: the minutes that ended go first.
                self._sweep_budgets(now)
            budget = self.budgets[who] = [now, 0]
        budget[1] += size
        return budget[1] <= connection.BYTES_PER_MINUTE

    def _sweep_budgets(self, now):
        """Forget the budgets whose minute ended (an address heard from again starts a new one)."""
        for who in [w for w, (start, _) in self.budgets.items() if now - start >= MINUTE]:
            del self.budgets[who]

    async def _sweep(self):
        """Every SWEEP_EVERY seconds: the refusal minutes that ended are told, the budgets that ended forgotten, the cabinets
        with old lists of the crew modes let go; once a day the results' old marks thrown away."""
        marks = time.monotonic()
        while True:
            await asyncio.sleep(SWEEP_EVERY)
            self.refusals.flush()
            self._sweep_budgets(time.monotonic())
            if self.accounts is not None:
                try:
                    await crew_modes.renew(self)
                except Exception:  # noqa: BLE001 - logged, tried again at the next round
                    log.exception("the crew modes' lists could not be looked at")
                if time.monotonic() >= marks:
                    marks = time.monotonic() + MARKS_EVERY
                    await self._forget_marks()

    async def _forget_marks(self):
        """The marks no write is tried under any more go; none while the spool holds a result (its own may be among them)."""
        def forget():
            # Asked on the database's thread, the one a replay holds the spool on: the game's loop would wait that long.
            if self.spool is None or not self.spool.counts()["waiting"]:
                db.forget_marks(self._db(), time.time() - MARKS_KEPT)
        try:
            await self.database(forget)
        except Exception as e:  # noqa: BLE001 - the database held or away: tomorrow's round
            log.warning("the results' old marks stay another day (%s)", e)

    async def start(self):
        # The database's thread: every write of the game server from here on, in order (database()).
        self._database = concurrent.futures.ThreadPoolExecutor(1, thread_name_prefix="opendmt3-game-db")
        self._read_path = await self.database(self._file)
        if self._read_path is not None and READ_THREADS > 0:
            # Its reads beside it, each thread on its own connection to the same file (read()).
            self._reading = concurrent.futures.ThreadPoolExecutor(READ_THREADS, thread_name_prefix="opendmt3-game-read")
        if self.records is not None:
            # The first places, built now on that thread: the first card login does not wait for them.
            self.firsts = firsts.FirstPlaces(self.records)
            await self.database(self.firsts.places)
        if self.activity is not None:
            # Sessions a stopped server left open are over.
            await self.database(self.write, self.activity.close_left_open)
        self._server = await asyncio.start_server(self._accept, self.host, self.port)
        # Port 0 asks the system for a free one (the tests do); report the real one.
        self.port = self._server.sockets[0].getsockname()[1]
        self._sweeper = asyncio.ensure_future(self._sweep())
        if self.spool is not None:
            # What the spool holds (from this run, or one before it that ended with results kept) written back.
            self._replayer = asyncio.ensure_future(self._replay())
        log.info("game server listening on %s:%d", self.host, self.port)
        return self

    async def _accept(self, reader, writer):
        peer = writer.get_extra_info("peername") or ("?", 0)
        who = limits.sender(peer[0])
        if len(self.connections) >= MAX_CONNECTIONS:
            self.refusals.note(who, "the server has %d links already" % MAX_CONNECTIONS)
            writer.close()
            return
        if self.links[who] >= PER_ADDRESS:
            self.refusals.note(who, "%d links from this address already" % PER_ADDRESS)
            writer.close()
            return
        if not self.spend(who, connection.LINK_BYTES):
            # A new link spends part of the address's budget (reconnecting over and over is sending too); one that
            # spent its minute's bytes gets no new link until the minute ends.
            self.refusals.note(who, "more than %d bytes in a minute" % connection.BYTES_PER_MINUTE)
            writer.close()
            return
        conn = connection.Connection(self, reader, writer, rng=self.rng)
        with self.lock:
            self.connections.add(conn)
        self.links[who] += 1
        # This link's task, for close() to wait on.
        task = asyncio.current_task()
        self._serving.add(task)
        try:
            await conn.run()
        finally:
            with self.lock:
                self.connections.discard(conn)
            self.links[who] -= 1
            if self.links[who] <= 0:
                # Only addresses with links open stay in the table.
                del self.links[who]
            try:
                # What the link asked of the database is done first (results on their way are kept, a login
                # answered), so the session that ends is the last one it started.
                await conn.finish()
                if self.activity is not None and conn.answer is not None:
                    # The player's session ends with the link; the cabinet was last seen now (on the database's
                    # thread).
                    await self.database(self.write, functools.partial(self.activity.end, conn.session, conn.host))
            except Exception:  # noqa: BLE001  (a link's end is logged; the server goes on)
                log.exception("%s: the end of its session could not be written", conn.address)
            finally:
                # Only now is the link's work all done (close() waits for this).
                self._serving.discard(task)

    async def dispatch(self, conn, msg):
        handler = HANDLERS.get(msg[0])
        # The login messages carry what logs a player in: kept and logged without their bytes, handled or not.
        secret = msg[0] in messages.CARRIES_SECRETS
        kept = {"at": time.time(), "cabinet": conn.host, "header": msg[0], "name": messages.name(msg[0]),
                "size": len(msg), "handled": handler is not None,
                "bytes": "" if handler is not None or secret else bytes(msg[:KEPT_BYTES]).hex()}
        with self.lock:
            self.messages.append(kept)
        if not conn.online and msg[0] != 0x02:
            # Nothing counts before the handshake: a login or a result from a client that never answered it.
            log.debug("%s -> %s before the handshake: ignored", conn.address, messages.name(msg[0]))
            return
        if handler is None:
            if msg[0] not in conn.unhandled:
                conn.unhandled.add(msg[0])
                log.info("%s -> %s (%d bytes): no handler yet", conn.address, messages.name(msg[0]), len(msg))
            log.debug("%s -> %s: %s", conn.address, messages.name(msg[0]),
                      "(bytes not shown: a login message)" if secret else msg[:LOGGED_BYTES].hex())
            return
        result = handler(self, conn, msg)
        if asyncio.iscoroutine(result):
            # A handler that waits for the database (a card login, results) runs after the link's earlier ones, in
            # the order their messages came, apart from the link's reading (Connection.queue): the link's keep-alives
            # are answered while it waits, however long the database is held.
            conn.queue(result)

    async def close(self):
        if self._replayer is not None:
            self._replayer.cancel()
            await asyncio.gather(self._replayer, return_exceptions=True)
            self._replayer = None
        if self._sweeper is not None:
            self._sweeper.cancel()
            # Waited for, so the loop closing next finds no task of ours still pending.
            await asyncio.gather(self._sweeper, return_exceptions=True)
            self._sweeper = None
        # What was counted and not told yet is told now.
        self.refusals.flush(everything=True)
        if self._server is not None:
            # No new link from here on.
            self._server.close()
        # Every link closed before the wait: since Python 3.12 the server's wait_closed waits for its links too, so
        # with them still open it waited until each ended by itself (90 seconds after its last message, and never
        # while a cabinet kept its link alive).
        with self.lock:
            links = list(self.connections)
        for conn in links:
            conn.writer.close()
        if self._server is not None:
            await self._server.wait_closed()
        if self._serving:
            # Each closed link ends its session on the database's thread as its task ends: waited for (a few
            # seconds at most), so none is cut off by the thread's end below.
            await asyncio.wait(set(self._serving), timeout=5)
        if self._database is not None:
            # What was asked of the database's thread (a session's end as a link closed) is done before the caller
            # closes the connection; waited for off the loop, which goes on meanwhile.
            # Forgotten only once it has ended: until then nothing runs here on the loop beside it (database()).
            await asyncio.get_running_loop().run_in_executor(None, functools.partial(self._database.shutdown,
                                                                                     wait=True))
            self._database = None
        if self._reading is not None:
            # The reading threads ended (what they were asked is done), then their connections closed.
            await asyncio.get_running_loop().run_in_executor(None, functools.partial(self._reading.shutdown,
                                                                                     wait=True))
            self._reading = None
            with self._read_lock:
                opened, self._read_connections = self._read_connections, []
            for reading in opened:
                reading.close()


def _charted(songs, row):
    """Whether a chart (a row with song and pattern) is one the game has: one of its patterns, and with a song list
    one of its songs."""
    return row["pattern"] in messages.PATTERNS and (not songs or row["song"] in songs)


# --------------------------------------------------------------------------------------------- handlers


@handles(0x02)
def handshake_answer(server, conn, msg):
    """The client's answer: check it holds the same table, then let it online (or refuse)."""
    if conn.online:
        # One handshake per connection; a second answer changes nothing.
        return
    answer = messages.HandshakeAnswer(msg, conn.index0, conn.index1, crypto.TABLE)
    conn.answer = answer
    if not answer.words_match:
        server.refusals.note(conn.sender, "a handshake answer with other table words", conn.address)
        conn.send(messages.handshake_result(ok=False))
        # The result is sent, then the link closes: a client that failed the check gets no second try on it.
        conn.closing = True
        return
    conn.send(messages.handshake_result(ok=True))
    conn.online = True
    if server.activity is not None:
        # The cabinet as the admin pages know it, written on the database's thread after the link's earlier work.
        conn.queue(server.database(server.write, functools.partial(server.activity.seen, conn.host, answer.version,
                                                                   conn.address)))
    # What CREW CHALLENGE shows: sent once, kept by the game while the link lasts.
    conn.queue(crew_modes.online(server, conn))
    log.info("%s online: client %s, machine %08x", conn.address, answer.version, answer.machine)


@handles(0x5E)
def online_notify(server, conn, msg):
    """The client says it entered its online state; nothing to answer."""
    log.debug("%s online notice", conn.address)


@handles(0x0A)
def alive(server, conn, msg):
    """Keep-alive: answer at once, or the client reconnects after about a minute."""
    conn.send(messages.alive_ack())


@handles(0x07)
def pong(server, conn, msg):
    """The answer to our ping; receiving it is all that matters (the idle timer saw data)."""


@handles(0x60)
async def card_auth(server, conn, msg):
    """A card in the reader: the player whose card it is, or a refusal the game shows as a failed login. While the
    server is in maintenance (services/maintenance.py) every card is refused that way, before it is looked up.

    What the answer needs is looked up off the loop (GameServer.login): the account, its records and its DJ card on a
    reading thread beside the database's writer, the first places from memory and the new session on the writer; the
    loop only sends what came back, so a login never holds up another cabinet."""
    started = time.monotonic()
    if server.data is not None and maintenance.read(server.data) is not None:
        # The game shows a failed membership authentication and goes back to its card screen; the link stays online,
        # and a player who logged in before goes on playing. Told once a minute per address, as other refusals are.
        server.refusals.note(conn.sender, "a card login during maintenance", conn.address)
        conn.send(messages.auth_in_ack(messages.AUTH_FAILED))
        LOGINS.inc(result="maintenance")
        return
    card = messages.card_number(msg)
    row, answer = await server.login(card, conn.host, conn.session)
    if answer is None:
        what = "an unknown card" if row is None else "a disabled account's card"
        if row is None and server.accounts is not None:
            # A card its player moved off (or a new password replaced): refused as a banned card is, and the try
            # counted on its row for the admin's page of the player (on the database's thread: it writes).
            retired = await server.database(server.accounts.retired_try, card, conn.address)
            if retired is not None:
                what = "a retired card of %s" % retired[0]
        # A card number logs in by itself, so the log shows only its last four digits; once a minute per address.
        server.refusals.note(conn.sender, what, "%s, card ...%s" % (conn.address, card[-4:]))
        conn.send(messages.auth_in_ack(messages.AUTH_FAILED))
        # By what it was: a card nobody has, a card its player moved off, a disabled account's.
        LOGINS.inc(result="disabled" if row is not None else ("retired" if what.startswith("a retired") else
                                                                "unknown"))
        LOGIN_SECONDS.observe(time.monotonic() - started)
        return
    # The link's state first, then the answer: what the game reads next (its results) finds the player logged in.
    conn.player = row["login_id"]
    # A new login: its own count of stages kept.
    conn.stages_kept = 0
    # And its own count of MAX points earned (services/players.py EARNED_MOST), and of the crew points: those the game
    # counted (services/crews.py EARNED_MOST), which it does when this answer names the player's crew; the server counts
    # them only otherwise, once a login.
    conn.points_kept = 0
    conn.crew_kept, conn.crew_by_game, conn.crew_counted = (0, 0), answer["card"].get("crew") is not None, False
    # And the crew modes' own: the experience the game starts from, whom this login may race.
    conn.experience, conn.crew_exp_kept, conn.crew_results = answer["card"]["exp"], 0, 0
    if server.activity is not None:
        # The session card_login started (the cabinet's last one ended there), with no end of its own yet (0x78).
        conn.session, conn.ending = answer["session"], None
    # The player's records, then the player, then the result: the game takes the records over as it reads 0x65,
    # and fills its DJ card from 0x65 as it shows the success screen. Then the server's first places, thousands of
    # messages on a long history. Each part encrypted together off the loop (Connection.send_all), the result first so
    # the game shows it before the first places are ready.
    await crew_modes.logged_in(server, conn, answer["crew_modes"])
    await conn.send_all(list(answer["records"]) + [messages.user_info(row["id"], row["dj_name"], **answer["card"]),
                                                    messages.auth_in_ack(messages.AUTH_OK)])
    await conn.send_all(answer["firsts"] or ())
    LOGINS.inc(result="ok")
    # From the card to the last of the first places sent: what the player waits through.
    LOGIN_SECONDS.observe(time.monotonic() - started)
    log.info("%s logged in: %s (%s)", conn.address, row["login_id"], row["dj_name"])


def counted(mode, row, outcome, stages):
    """A 0x6E's stages on the metrics once their write is done: each kept by its mode, each not kept by why (a guest's
    and a disabled account's all of them)."""
    if outcome is None:
        NOT_KEPT.inc(stages, reason="guest" if row is None else "disabled")
        return
    for _, why, _ in outcome:
        if why is None:
            PLAYS.inc(mode=messages.MODE_NAMES.get(mode, "other"))
        else:
            # _why_not_kept's words and STAGES_PER_LOGIN's, by their first word: mode, pattern, song, score, more.
            first = why.split(" ", 1)[0]
            NOT_KEPT.inc(reason={"more": "limit"}.get(first, first if first in ("mode", "pattern", "song", "score") else
                                                       "other"))


def _why_not_kept(mode, record, songs):
    """Why a result is not one the game can have sent, or None: a mode whose results do not come (STAR's and POP's
    stages in 0x6E, CLUB's set in 0x71), a pattern outside its four, a score past what a stage has, a set past its
    numbers or (with a song list) a song it does not have."""
    if mode == messages.CLUB:
        if record["song"] > messages.SETS_FROM + messages.SET_MOST:
            return "song of a set %d" % (record["song"] - messages.SETS_FROM)
        stages = record.get("stages") or ()
    elif mode in messages.SONG_SELECT_MODES:
        stages = (record,)
    else:
        return "mode %d" % mode
    for stage in stages:
        if stage["score"] > messages.STAGE_MOST:
            return "score %d" % stage["score"]
        if stage["pattern"] not in messages.PATTERNS:
            return "pattern %d" % stage["pattern"]
        if songs and stage["song"] not in songs:
            return "song %d, not in the song list" % stage["song"]
    return None


def _stages_in(record):
    """How many stages a result is of, for STAGES_PER_LOGIN: one, or a CLUB set's four (which earns the experience of each;
    a set of one long song stands for four: messages.set_patterns)."""
    return messages.SET_STAGES if record.get("stages") else 1


def _not_kept(conn, why):
    """Say once per link why results were not kept (a client sending many would otherwise fill the log)."""
    if conn.results_told:
        log.debug("%s results not kept: %s", conn.address, why)
        return
    conn.results_told = True
    log.info("%s results not kept: %s (no more lines about results on this link)", conn.address, why)


@handles(0x79)
async def session_points(server, conn, msg):
    """The MAX points the session earned, by the game's own count (it sends them with its results): added to the
    balance of the player logged in on this cabinet, which the next login shows on the song select. A guest's, another
    account's number, or more than a login can earn are not kept (GameServer.keep_points)."""
    user, points = messages.session_points(msg)
    if points == 0:
        # Nothing earned (a guest's session, a tutorial): nothing to keep or say.
        return
    if server.accounts is None or not conn.player:
        _not_kept(conn, "%d MAX points of a guest" % points)
        return
    row, kept = await server.database(server.keep_points, conn.player, user, points, conn.points_kept)
    if row == SPOOLED:
        conn.points_kept += points
        log.info("%s %s: %d MAX points kept in the spool until the database answers", conn.address, conn.player, points)
        return
    if not kept:
        _not_kept(conn, "%d MAX points for player %d" % (points, user))
        return
    conn.points_kept += points
    log.info("%s %s: %d MAX points", conn.address, row["login_id"], points)


@handles(0x7B)
async def session_crew_points(server, conn, msg):
    """The crew points (and crew MAX points) the session earned by the game's own count, sent with its results: credited
    to the crew of the player logged in on this cabinet. The game counts them for a player whose login named a crew; for
    one who joined a crew since, the server counts with the results (GameServer.keep_results)."""
    user, points, max_points = messages.session_crew_points(msg)
    if points == 0 and max_points == 0:
        # Nothing counted (a player outside a crew, a session without a total result): nothing to keep or say.
        return
    if server.accounts is None or not conn.player:
        _not_kept(conn, "%d crew points of a guest" % points)
        return
    # The game counts this login's crew points itself: the results that follow add no count of the server's own,
    # whether this count is kept or not.
    conn.crew_by_game = True
    row, kept = await server.database(server.keep_crew_points, conn.player, user, points, max_points,
                                      conn.crew_kept, conn.session)
    if row == SPOOLED:
        conn.crew_kept = (conn.crew_kept[0] + points, conn.crew_kept[1] + max_points)
        log.info("%s %s: %d crew points kept in the spool until the database answers", conn.address, conn.player, points)
        return
    if not kept:
        _not_kept(conn, "%d crew points for player %d" % (points, user))
        return
    conn.crew_kept = (conn.crew_kept[0] + points, conn.crew_kept[1] + max_points)
    log.info("%s %s: %d crew points", conn.address, row["login_id"], points)


@handles(0x78)
def session_ended(server, conn, msg):
    """A session's end, the first message of it: which mode was played (what the 0x7A after it is counted for)."""
    conn.ending, conn.quiet = crew_modes.session_mode(msg), time.monotonic()


@handles(0x7A)
async def session_experience(server, conn, msg):
    """The player's experience after the session: kept for the crew modes, whose sessions keep no play."""
    await crew_modes.experience(server, conn, msg, _not_kept)


@handles(0x7C)
def gift(server, conn, msg):
    """The gift of a cleared mission, which the game sends for one without a gift too: openDMT3's missions have none."""


@handles(0x72)
@handles(0x73)
@handles(0x82)
async def crew_result(server, conn, msg):
    """A crew race's result, a race's against a member of the player's crew, or a cleared mission's."""
    await crew_modes.result(server, conn, msg, _not_kept)


@handles(0x6E)
async def stage_results(server, conn, msg):
    """The session's cleared stages (STAR and POP): kept for the player logged in on this cabinet (keep_session)."""
    _user, mode, _cleared, records = messages.stage_results(msg)
    await keep_session(server, conn, mode, records)


@handles(0x71)
async def set_result(server, conn, msg):
    """A CLUB session's DJ set, its result kept as one play when it was cleared (keep_session)."""
    _user, record = messages.set_result(msg)
    await keep_session(server, conn, messages.CLUB, [record] if record is not None else [])


async def keep_session(server, conn, mode, records):
    """A session's results: kept for the player logged in on this cabinet (guests' are not kept, and neither are those
    of an account disabled since it logged in), when the game can have sent them: its modes, patterns and songs, and no
    more than STAGES_PER_LOGIN stages a card login. Kept on the database's thread, all of a message's stages in one
    transaction with the session's end (GameServer.keep_results)."""
    row, outcome = (None, None)
    if server.accounts is not None and conn.player:
        row, outcome = await server.database(server.keep_results, conn.player, conn.address, conn.session, mode,
                                             records, conn.stages_kept, not (conn.crew_by_game or conn.crew_counted))
    if row == SPOOLED:
        # Kept in the spool while the database is held or away: written in order once it answers, through the same
        # checks (their stages counted for this login now, its crew points with them).
        conn.stages_kept += sum(_stages_in(record) for record in records)
        conn.crew_counted = True
        if server.activity is not None and conn.session is not None:
            # The session ends with the results at their replay; the next card starts the next one.
            conn.session = None
        log.info("%s %s: %d stages kept in the spool until the database answers", conn.address, conn.player,
                 len(records))
        return
    counted(mode, row, outcome, len(records))
    if outcome is None:
        _not_kept(conn, "%d stages of %s" % (len(records), "a guest" if row is None else "a disabled account"))
        return
    for record, why, taken in outcome:
        if why is not None:
            _not_kept(conn, "%s: %s" % (row["login_id"], why))
            continue
        conn.stages_kept += _stages_in(record)
        # A stage kept: this login's crew points are counted (keep_results did, for a player in a crew), once a login.
        conn.crew_counted = True
        if taken is not None:
            # First place taken from someone else: a line to the players' chat (on a thread of its own).
            server.webhook.new_top(row["dj_name"], taken[1], mode, record)
        # Each stage kept, in the log: what the player cleared, as the server read it (a CLUB set by its number).
        what = ("set %d" % (record["song"] - messages.SETS_FROM) if mode == messages.CLUB
                else "song %d pattern %d" % (record["song"], record["pattern"]))
        log.info("%s %s: %s %s score %d (%s, max combo %d)", conn.address, row["login_id"],
                 messages.MODE_NAMES.get(mode, "mode %d" % mode), what, record["score"],
                 grades.name(record.get("grade")) or "no rank", record.get("combo", 0))
    if server.activity is not None and conn.session is not None:
        # keep_results ended the session with the results; the next card starts the next one.
        conn.session = None
