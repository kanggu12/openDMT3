"""The game's spool: the results a cabinet sent while the database could not take them, kept in a file of
their own on this PC until it can, then written in the order they came, each once.

A server database can be away in the middle of a song (a restart, a failover, the network). The game is sent nothing
back for its results, so a result the database cannot take within its patience goes here instead of being lost, and
the database thread is free for the next cabinet. When the database answers again the spool is replayed through the
same work (the same checks) as a result written at once; a result the checks refuse is kept aside with the reason,
never tried again, never lost.

- **Durable**: one SQLite file (`data/spool/<instance>.sqlite`, its owner's alone), each entry committed with a full
  sync before put() returns, so a restart of the game server, even a crash, keeps what it held.
- **Bounded**: at most MOST entries waiting (put() refuses the next with Full, which the caller counts and logs: the
  disk never fills because a database stayed away).
- **Once**: every try of an entry hands the work the entry's own key, which the work gives the layer as its write's
  mark (db.write(mark=)): a try after a crash between the result's commit and the entry's removal finds the mark and
  does nothing, and the entry goes.
- **In order**: entries are tried oldest first, and a replay stops at the first that meets the database away again,
  so a later result is never written before an earlier one.
"""

import json
import os
import sqlite3
import threading
import time
import uuid

from opendmt3.server import metrics
from opendmt3.server.db import errors

# The entries one spool keeps waiting at most: hours of a full arcade's results (a result's entry is a few hundred
# bytes), and a bound on the disk it takes.
MOST = 100000
# A result's body at most (a result message is under a kilobyte; this leaves room and still bounds the file).
BODY_BYTES = 65536
# The spool file's own format (PRAGMA user_version): a file of another is refused, never guessed at.
FORMAT = 1
# What a refused entry keeps of its reason.
WHY_CHARS = 500

ENTRIES = metrics.REGISTRY.gauge("opendmt3_spool_entries", "The game's spool: results waiting, and refused by the "
                                 "checks at their replay.", ("state",))
REPLAYED = metrics.REGISTRY.counter("opendmt3_spool_replayed_total", "Results replayed from the spool, by outcome.",
                                    ("result",))
FULL = metrics.REGISTRY.counter("opendmt3_spool_full_total", "Results the spool could not take: it was full.")


class SpoolError(Exception):
    """A spool file this server cannot use as it is (another format), in words."""


class Full(SpoolError):
    """The spool holds MOST entries waiting: the result is not kept."""


class Spool:
    """One spool file. Every call takes the spool's lock: the game's database thread puts and replays, a page reads
    the counts."""

    def __init__(self, path, most=MOST):
        self.path = path
        self.most = most
        self.lock = threading.Lock()
        folder = os.path.dirname(os.path.abspath(path))
        os.makedirs(folder, mode=0o700, exist_ok=True)
        if not os.path.exists(path):
            # Made its owner's alone before SQLite writes a byte of it (a result names its player).
            os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        # Each put a full sync: what put() returned is on the disk, a crash or a power cut after it keeps it.
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version not in (0, FORMAT):
            self.db.close()
            raise SpoolError("%s is a spool of format %d; this server reads format %d" % (path, version, FORMAT))
        self.db.execute("CREATE TABLE IF NOT EXISTS entries (id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT NOT NULL "
                        "UNIQUE, kind TEXT NOT NULL, body TEXT NOT NULL, at INTEGER NOT NULL, tries INTEGER NOT NULL "
                        "DEFAULT 0, state TEXT NOT NULL DEFAULT 'waiting', why TEXT)")
        self.db.execute("PRAGMA user_version=%d" % FORMAT)
        self._count()

    def _count(self):
        """The gauges from the file (at open, after each change)."""
        found = dict(self.db.execute("SELECT state, COUNT(*) FROM entries GROUP BY state").fetchall())
        for state in ("waiting", "refused"):
            ENTRIES.set(found.get(state, 0), state=state)
        return found

    def counts(self):
        """{"waiting": n, "refused": n}."""
        with self.lock:
            found = self._count()
        return {"waiting": found.get("waiting", 0), "refused": found.get("refused", 0)}

    def put(self, kind, body, at=None, key=None):
        """Keep one result (kind: what the work that writes it is; body: its JSON-able fields) until a replay writes
        it; its key (`key`: the mark of the write that was tried first, None for a new one). Full when MOST wait already; ValueError for a body over BODY_BYTES."""
        text = json.dumps(body, separators=(",", ":"), sort_keys=True)
        if len(text.encode("utf-8")) > BODY_BYTES:
            raise ValueError("a spooled result is %d bytes at most" % BODY_BYTES)
        key = key or uuid.uuid4().hex
        with self.lock:
            waiting = self.db.execute("SELECT COUNT(*) FROM entries WHERE state = 'waiting'").fetchone()[0]
            if waiting >= self.most:
                FULL.inc()
                raise Full("the spool holds %d results already" % waiting)
            self.db.execute("INSERT INTO entries (key, kind, body, at) VALUES (?, ?, ?, ?)",
                            (key, kind, text, int(time.time() if at is None else at)))
            self._count()
        return key

    def waiting(self):
        """The entries waiting, oldest first: [{"key", "kind", "body", "at", "tries"}]."""
        with self.lock:
            rows = self.db.execute("SELECT key, kind, body, at, tries FROM entries WHERE state = 'waiting' ORDER BY id"
                                   ).fetchall()
        return [{"key": k, "kind": kind, "body": json.loads(b), "at": at, "tries": t} for k, kind, b, at, t in rows]

    def refused(self):
        """The entries the checks refused at their replay, oldest first, with why: [{"key", "kind", "body", "at",
        "why"}]."""
        with self.lock:
            rows = self.db.execute("SELECT key, kind, body, at, why FROM entries WHERE state = 'refused' ORDER BY id"
                                   ).fetchall()
        return [{"key": k, "kind": kind, "body": json.loads(b), "at": at, "why": why} for k, kind, b, at, why in rows]

    def replay(self, apply, retryable=errors.retryable):
        """Write what waits, oldest first, each through apply(kind, body, key, at) (the work a result written at once
        does, with key as its write's mark); each entry goes once its work returned. A failure `retryable` says the
        database is away again (the layer's lost connection, a held database) ends the replay there, the entry kept
        for the next; any other is the checks' refusal: the entry is kept aside with why, never tried again.
        {"done", "refused", "left"}."""
        done = refused = 0
        with self.lock:
            rows = self.db.execute("SELECT id, key, kind, body, at FROM entries WHERE state = 'waiting' ORDER BY id"
                                   ).fetchall()
            left = len(rows)
            for number, key, kind, body, at in rows:
                try:
                    apply(kind, json.loads(body), key, at)
                except Exception as e:  # noqa: BLE001 - each failure is read: away again, or refused
                    if retryable(e):
                        self.db.execute("UPDATE entries SET tries = tries + 1 WHERE id = ?", (number,))
                        break
                    self.db.execute("UPDATE entries SET state = 'refused', tries = tries + 1, why = ? WHERE id = ?",
                                    (("%s: %s" % (type(e).__name__, e))[:WHY_CHARS], number))
                    REPLAYED.inc(result="refused")
                    refused += 1
                    left -= 1
                    continue
                # Written (or found written by its mark): it goes.
                self.db.execute("DELETE FROM entries WHERE id = ?", (number,))
                REPLAYED.inc(result="done")
                done += 1
                left -= 1
            self._count()
        return {"done": done, "refused": refused, "left": left}

    def close(self):
        with self.lock:
            self.db.close()


def path_for(data, instance="game"):
    """The spool file of one game server (`instance`: "game" in one process; a pod's name once the game is a service
    of its own) in a data folder."""
    return os.path.join(data, "spool", "%s.sqlite" % instance)
