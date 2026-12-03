"""The lists the site makes from everyone's plays (rankings, songs, a song's boards, the totals behind a DJ's places, a
DJ's page, Home's newest plays and records), kept until what they are made of changes.

On a history of 300,000 plays each of them took 80 to 400 ms of the database's time a request (1,000,000: up to 1.5 s),
and 20 visitors at once waited 2.5 to 9 seconds for a page. A list is the same for every visitor until a play is
kept or a player changes, so it is made once and handed to everyone until then:

- Each list is kept under its name and arguments together with the database's state when it was made: the newest
  play's number (SELECT MAX(id) FROM plays: one look at the end of the table's own index), which every play the game
  server keeps moves on, and records.changes(), which a disabled, enabled, renamed or deleted player, a new DJ card,
  plays reset and a restore move on (in this process). A request asks with the state now, so it never gets a list
  older than the plays it can see. A list made of one player's plays alone (a DJ's page) gives its own newest play
  instead: it stays while others play.
- One list a name and arguments: a list made in a newer state takes the place of the older one, which no request can
  ask for again (on a server where a play is kept every second, the old ones would otherwise fill the table).
- A list older than KEEP_SECONDS is made again whatever the state says: a change made by another program while the
  server runs (the command line's --restore) shows within that time.
- A list is made once for everyone asking at the same moment: the first request makes it, the others wait for it (a
  burst of 20 visitors after a new play does the work once, not 20 times). A list that fails to be made is not kept,
  and each of those waiting tries again.
- What is kept is shared by every request, so it is made read-only (files.frozen: a page that changes a list must
  change a copy, dict() or list() of it).

On a server database (Lists(fresh=, behind=, later=), which app.Site gives one) a list costs more to make (its rows
come over the network and the driver reads them in Python, holding the interpreter the cabinets' loop needs too:
under the crowd of 64 cabinets and 20 visitors, PostgreSQL's pages took 1.1 to 2.1 s for 95 % of them where SQLite's
took 0.2 to 0.44, measured), and a play kept every third of a second had every visitor's page make its lists again.
So there a list of everyone's plays (not a DJ's own page, which keeps SQLite's way) is handed out as it is for
`fresh` seconds after it was made, newer plays or not; past that the request still gets it at once while the list is
made again once its answer is sent (one key at a time, on the lists' own thread: web/work.py later), and a list past
`behind` seconds is made before the answer, as SQLite's are. A page there shows a new play within about `fresh`
seconds and one making.

The site's requests run on worker threads: the table is guarded by one lock, held only to look up and store, never
while a list is made.
"""

import collections
import threading
import time

from opendmt3.server.services import files, records

# Lists kept at most: a few per mode and ranking, one per song's boards and per DJ looked at lately. The one used
# longest ago goes first.
MOST = 512
# Seconds a list is handed out for at most, whatever the database's state says (see above).
KEEP_SECONDS = 300.0
# On a server database: seconds a list of everyone's plays is handed out as it is, newer plays or not, and the most
# a list handed out while it is made again may be behind (see above).
FRESH_SECONDS = 2.0
BEHIND_SECONDS = 30.0
# What _held answers when no kept list may be handed out.
_NOTHING = object()


def _order(state):
    """A state's place in time (state()): the change count first (it only goes up), then the newest play's number (it
    only goes up between two changes)."""
    return state[1], state[0] if state[0] is not None else -1


class _Entry:
    """One list: its value once made (or the failure that left it unmade), when it was made, and the event the
    requests waiting for it wait on."""

    __slots__ = ("value", "made", "ready", "failed")

    def __init__(self):
        self.value = None
        self.made = None
        self.ready = threading.Event()
        self.failed = False


class Lists:
    """The kept lists of one site (one database)."""

    def __init__(self, most=MOST, keep=KEEP_SECONDS, clock=time.monotonic, fresh=0.0, behind=0.0, later=None):
        self.most = most
        self.keep = keep
        self.clock = clock
        # A server database's way (see above): 0 behind, every list made in the state its request reads (SQLite's).
        # later(job): job() run once the request being answered has sent its answer (False when none is).
        self.fresh, self.behind, self.later = fresh, behind, later
        # The keys being made again behind an answer now: one at a time a key.
        self._again = set()
        # (name and arguments, state) -> _Entry; the one used last at the end.
        self._entries = collections.OrderedDict()
        # name and arguments -> the (name and arguments, state) kept for them now: one list a name, the newest.
        self._current = {}
        self._lock = threading.Lock()
        # How many lists were made and how many were handed out as kept (the tests and the measurements read them),
        # and of those how many behind the plays (a server database's way).
        self.made = 0
        self.kept = 0
        self.behind_count = 0

    @staticmethod
    def state(connection, newest=None):
        """What the lists of this database are made of, now: (the newest play's number, the process's change count).
        `newest`: the newest play a list is made of when it is not everyone's (a query and its arguments)."""
        if newest is None:
            newest = ("SELECT MAX(id) FROM plays", ())
        row = connection.execute(*newest).fetchone()
        # The play's number (None before any play), and the count of changes beside the plays.
        # The count of changes on this connection: the process's own, or a split service's shared one.
        return (row[0] if row is not None else None), records.changes(connection)

    def get(self, connection, key, make, newest=None, now=False):
        """The list `key` (a tuple: its name and arguments) of the database on `connection`, as make() makes it from
        the database now: the kept one when it was made in the same state and not too long ago, else made (once for
        every request asking at the same moment) and kept, read-only. `newest`: the query (and its arguments) of the
        newest play the list is made of, when it is made of some plays only (state()). On a server database a list
        of everyone's plays may be handed out behind the plays (see above); now: never (its making again)."""
        full = (key, self.state(connection, newest))
        while True:
            with self._lock:
                entry = self._entries.get(full)
                if entry is not None and entry.ready.is_set() and not entry.failed \
                        and self.clock() - entry.made <= self.keep:
                    # Made in the same state, not too long ago: handed out as it is.
                    self._entries.move_to_end(full)
                    self.kept += 1
                    return entry.value
                if self.behind and newest is None and not now:
                    # A server database's way: the kept list of an older state, while it may be behind.
                    held = self._held(connection, key, full, make)
                    if held is not _NOTHING:
                        return held
                if entry is None or entry.ready.is_set():
                    # Nobody is making it: this request does (a stale or failed one is replaced).
                    entry = self._entries[full] = _Entry()
                    self._entries.move_to_end(full)
                    mine = True
                else:
                    # Another request is making it right now: wait for that one.
                    mine = False
            if not mine:
                entry.ready.wait()
                # Made (handed out above at the next turn), or failed (this request makes it then).
                continue
            try:
                value = files.frozen(self._made_or_shared(full, make))
                # The state again, now that the list is made: the same as before means nothing changed while it was
                # made, so the database is in that state now, whatever was kept before (another program may have put
                # an older database back, the newest play's number going down with it).
                now = self.state(connection, newest)
            except BaseException:
                with self._lock:
                    entry.failed = True
                    # Not kept: the next request makes it again.
                    if self._entries.get(full) is entry:
                        del self._entries[full]
                entry.ready.set()
                raise
            with self._lock:
                entry.value, entry.made = value, self.clock()
                self.made += 1
                kept = self._current.get(key)
                if kept is not None and kept != full and now != full[1] and _order(kept[1]) > _order(full[1]):
                    # A request that read the database before the last change made this one late (the state moved
                    # while it was made): the newer list stays, and this one goes to its request only.
                    if self._entries.get(full) is entry:
                        del self._entries[full]
                    entry.ready.set()
                    return value
                if kept is not None and kept != full:
                    # The same list in an older state: no request asks for it again.
                    self._entries.pop(kept, None)
                self._current[key] = full
                while len(self._entries) > self.most:
                    # The list used longest ago goes (a list being made is rarely the oldest: it was just added).
                    gone, _ = self._entries.popitem(last=False)
                    if self._current.get(gone[0]) == gone:
                        del self._current[gone[0]]
            entry.ready.set()
            return value

    # The cache the services share (services/cache.py), set by the server's start when it has one: a list made in a
    # state is read in that state by another process of the site, or by the site started again, instead of made
    # again (each 80 to 400 ms of the database's time on a long history).
    shared = None

    def _made_or_shared(self, full, make):
        """make()'s list, or the one another process made in the same state, read from the shared cache under its key
        and state: made here when the cache has none (or is away), then put there for the others, for as long as a
        list is kept. A list the cache cannot hold exactly is made here alone. Only a split's services share (their
        state's count of changes is the database's, which never goes back): one process keeps its lists itself."""
        shared = self.shared
        if shared is None or not records.sharing():
            # One process's count of changes is its own and starts again at 0 with it: a list kept under it would be
            # read by its next start in the same count, made before changes it does not show (a player renamed,
            # disabled or deleted). And it has no one to share with.
            return make()
        import hashlib
        from opendmt3 import __version__
        from opendmt3.server.services import cache as shared_cache
        # The version in the key: while a cluster moves from one to the next, both run on one cache, and a page of one
        # cannot be made of a list with the other's fields.
        name = "lists:" + hashlib.sha256(repr((__version__, full)).encode("utf-8")).hexdigest()[:32]
        found = shared.get(name)
        if found is not None:
            try:
                return shared_cache.decode(found)
            except ValueError:
                # Cut, or not a list at all (another program's under this key): made here, and put back below.
                pass
        value = make()
        try:
            shared.set(name, shared_cache.encode(value), self.keep)
        except (TypeError, ValueError):
            pass
        return value

    def _held(self, connection, key, full, make):
        """(Under the lock.) The kept list of `key` made in an older state than `full`'s, when it may be handed out
        behind the plays: made `behind` seconds ago at most; past `fresh` seconds it is made again once the request's
        answer is sent, unless it is being made again already. _NOTHING when it may not (a request then makes it,
        as SQLite's): none kept, one being made the first time, one in a newer state than the database's (another
        program put an older database back), or one too old."""
        kept = self._current.get(key)
        if kept is None or kept == full:
            return _NOTHING
        old = self._entries.get(kept)
        if old is None or not old.ready.is_set() or old.failed:
            return _NOTHING
        age = self.clock() - old.made
        if age > self.behind or _order(kept[1]) > _order(full[1]):
            return _NOTHING
        if age > self.fresh and key not in self._again and self.later is not None:
            def again():
                try:
                    # Made in the database's state then, as a request would make it (now: never handed out behind).
                    self.get(connection, key, make, now=True)
                finally:
                    with self._lock:
                        self._again.discard(key)
            if self.later(again):
                self._again.add(key)
        self._entries.move_to_end(kept)
        self.kept += 1
        self.behind_count += 1
        return old.value

    def clear(self):
        """Forget every list (a restore in this process counts as a change already; the tests use this)."""
        with self._lock:
            self._entries.clear()
            self._current.clear()
