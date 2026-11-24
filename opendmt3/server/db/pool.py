"""The connections a process keeps open to a server backend, lent to one user at a time.

Opening a connection to PostgreSQL or MySQL costs a sign-in (a few milliseconds, a TLS handshake more), so a
process keeps the ones it opened and lends them again: a site's request borrows one for its whole answer (as it opens
one SQLite connection today), the game server's database thread and its readers each hold one for good.

- At most `size` connections are open at once; a borrower past them waits up to `wait` seconds, then is told the
  database is busy (errors.Busy), as a request held by SQLite's lock is: never a pile of requests waiting without end.
- A connection that has waited unused for `idle_check` seconds is asked whether it still answers before it is lent
  (a server or a proxy closes idle ones: MySQL's wait_timeout, a firewall's), and one older than `lifetime` is closed
  and replaced, so none lives past what the servers and proxies between allow.
- A connection given back broken (its last statement lost the server) is closed, never lent again.

The most recently given back is lent first, so a quiet process keeps few connections warm and the rest age out.
"""

import threading
import time

from opendmt3.server.db import errors


class Pool:
    """Connections made by `opener()` (a driver's connection), checked by `pinger(conn)` (raises when it no longer
    answers) and closed by `closer(conn)`."""

    def __init__(self, opener, pinger, closer, size=10, wait=5.0, idle_check=30.0, lifetime=1800.0,
                 clock=time.monotonic, name="database"):
        self.opener, self.pinger, self.closer = opener, pinger, closer
        self.size, self.wait, self.idle_check, self.lifetime = size, wait, idle_check, lifetime
        self.clock = clock
        # Said in a busy refusal: which database's pool was full.
        self.name = name
        # The connections waiting to be lent: (connection, when it was opened, when it was given back), the most
        # recently given back last.
        self._idle = []
        # How many are open now, lent or waiting (the bound is on these), and each lent one's opening time.
        self._open = 0
        self._lent = {}
        self._lock = threading.Lock()
        self._freed = threading.Condition(self._lock)
        self._closed = False
        # For the metrics (9): how many waited for a connection, and the seconds they waited in all.
        self.waits = 0
        self.waited = 0.0
        self.opened = 0

    def counts(self):
        """(lent now, waiting to be lent): the pool's two gauges."""
        with self._lock:
            return len(self._lent), len(self._idle)

    def get(self):
        """A connection, lent until put() gives it back: a waiting one (checked when it waited long), else a new
        one while fewer than `size` are open, else the first one given back within `wait` seconds; errors.Busy
        past it."""
        deadline = None
        while True:
            with self._lock:
                if self._closed:
                    raise errors.Gone("the %s's connections are closed (the server is stopping)" % self.name)
                if self._idle:
                    conn, opened, back = self._idle.pop()
                    self._lent[id(conn)] = opened
                    fresh = False
                elif self._open < self.size:
                    # A place for a new one: counted now, opened outside the lock (a sign-in takes milliseconds).
                    self._open += 1
                    conn = None
                    fresh = True
                else:
                    now = self.clock()
                    if deadline is None:
                        deadline = now + self.wait
                        self.waits += 1
                    left = deadline - now
                    if left <= 0:
                        raise errors.Busy("all %d connections to the %s were in use for %.0f s"
                                          % (self.size, self.name, self.wait))
                    started = now
                    self._freed.wait(left)
                    self.waited += self.clock() - started
                    continue
            if fresh:
                try:
                    conn = self.opener()
                except BaseException:
                    # Its place is free again for the next borrower (or this one's next try).
                    with self._lock:
                        self._open -= 1
                        self._freed.notify()
                    raise
                with self._lock:
                    self._lent[id(conn)] = self.clock()
                    self.opened += 1
                return conn
            now = self.clock()
            if now - opened > self.lifetime:
                # Older than any server or proxy between may allow: closed, and the next one taken or made.
                self._discard(conn)
                continue
            if now - back > self.idle_check:
                try:
                    self.pinger(conn)
                except Exception:  # noqa: BLE001  (a connection that cannot answer is no use: another is taken)
                    self._discard(conn)
                    continue
            return conn

    def put(self, conn, broken=False):
        """Give a connection back: lent again later, or closed when it is broken (its server lost) or the pool is
        closing."""
        with self._lock:
            opened = self._lent.pop(id(conn), None)
            if opened is None:
                # Not one of this pool's lent ones (given back twice): nothing to do.
                return
            if not broken and not self._closed:
                self._idle.append((conn, opened, self.clock()))
                self._freed.notify()
                return
            self._open -= 1
            self._freed.notify()
        self._close_quietly(conn)

    def _discard(self, conn):
        """Close a lent connection that will not be used (too old, or it did not answer the check)."""
        with self._lock:
            if self._lent.pop(id(conn), None) is not None:
                self._open -= 1
            self._freed.notify()
        self._close_quietly(conn)

    def _close_quietly(self, conn):
        try:
            self.closer(conn)
        except Exception:  # noqa: BLE001  (a connection already lost closes with an error; it is gone either way)
            pass

    def close(self):
        """Close every waiting connection now and each lent one as it is given back; nothing more is lent."""
        with self._lock:
            self._closed = True
            idle, self._idle = self._idle, []
            self._open -= len(idle)
            self._freed.notify_all()
        for conn, _, _ in idle:
            self._close_quietly(conn)
