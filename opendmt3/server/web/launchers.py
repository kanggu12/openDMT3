"""The launchers that ask this server, as it hears them: every call of the API a launcher makes names it in its
User-Agent (openDMT3-launcher/<version>, client/remote.py), from its PC's address, and a signed one says whose account
it is. Kept in memory while the server runs (a restart starts again, as the cabinets connected now do), at most MOST
of them, each for a day after it was last heard; the admin's Cabinets page and GET /api/v1/launchers show them.

Only a signed call makes a row (whose launcher it is, its version): anyone can send a launcher's name in a User-Agent,
so a call without a sign-in is only counted, by its sender (an IPv6 /64 is one, as the sign-in limits count it), apart
from the rows: a flood of them never pushes a launcher that signed in out of the list, and never shows on it.

In a split the site hears the launchers and the admin service shows them: there the rows are kept in the database
(Rows, step 16's launchers_seen), the same calls on either.
"""

import collections
import logging
import re
import threading
import time

from opendmt3.server import db
from opendmt3.server.db import errors as db_errors
# Senders as the limits count them: an IPv6 /64 is one (a home's or a server's whole network).
from opendmt3.server.services import limits, presence

# How many launchers are kept at once (the oldest heard goes first) and for how long after they were last heard.
MOST = 256
KEPT = 86400
# A launcher heard within this many seconds counts as here now (it asks the server when it opens, signs in, starts a
# game and shows records; a launcher left open asks nothing, so "now" is a window, not a connection).
NOW = 600
# A launcher's row in the database (Rows) is written at most once in this many seconds; its calls in between are
# counted and written with the next (a launcher asks a few times a minute while a player uses it).
WRITE = 60
log = logging.getLogger("opendmt3.server")

# The launcher's own name in a request's User-Agent, and its version after it.
AGENT = re.compile(r"^openDMT3-launcher/([0-9A-Za-z.+-]{1,32})")


def version_of(agent):
    """The launcher's version a User-Agent says, or None when it is not a launcher's."""
    found = AGENT.match(agent or "")
    return found.group(1) if found else None


class Launchers:
    """The launchers that signed in, by their PC's sender and the account (rows), and the senders of calls that named a
    launcher without a sign-in (a count)."""

    def __init__(self, clock=time.time):
        self._clock, self._lock, self._seen = clock, threading.Lock(), {}
        # Senders of unsigned calls -> when last heard, the one heard longest ago first (dropped first past MOST).
        self._anonymous = collections.OrderedDict()
        # When this server began to listen: what "since" means on the page and in the API.
        self.since = int(clock())

    def heard(self, address, version, account=None):
        """A call from a launcher: its address, its version, and the account's row when the call was signed (a row of
        its own then; else its sender counted, nothing more)."""
        now = self._clock()
        sender = limits.sender(address)
        with self._lock:
            if account is None:
                # Heard now: last to be dropped.
                self._anonymous.pop(sender, None)
                self._anonymous[sender] = now
                self._trim(now)
                return
            key = (sender, account["login_id"])
            entry = self._seen.get(key)
            if entry is None:
                entry = self._seen[key] = {"first_seen": int(now), "calls": 0}
            # The address it came from last (one of its /64's), its version and its account.
            entry.update(address=str(address), version=str(version), last_seen=int(now), calls=entry["calls"] + 1,
                         login_id=account["login_id"], dj_name=account["dj_name"], player=account["id"])
            # The PC said whose launcher it is: its calls before the sign-in are no anonymous one any more.
            self._anonymous.pop(sender, None)
            self._trim(now)

    def _trim(self, now):
        """Those not heard for KEPT go, then the oldest heard past MOST, of each kind apart (under the lock)."""
        for key in [k for k, e in self._seen.items() if now - e["last_seen"] > KEPT]:
            del self._seen[key]
        if len(self._seen) > MOST:
            for key, _ in sorted(self._seen.items(), key=lambda item: item[1]["last_seen"])[:len(self._seen) - MOST]:
                del self._seen[key]
        while self._anonymous and (len(self._anonymous) > MOST or now - next(iter(self._anonymous.values())) > KEPT):
            # The one heard longest ago first: past MOST, or not heard for KEPT.
            self._anonymous.popitem(last=False)

    def view(self):
        """Every launcher that signed in, kept, the one heard last first: address, version, first_seen, last_seen,
        calls, now (heard within NOW), and the account (login_id, dj_name, player)."""
        now = self._clock()
        with self._lock:
            self._trim(now)
            rows = [dict(e) for e in self._seen.values()]
        for row in rows:
            row["now"] = now - row["last_seen"] <= NOW
        return sorted(rows, key=lambda r: -r["last_seen"])

    def anonymous(self):
        """The calls that named a launcher without a sign-in, as a count: {"count": senders heard within KEPT (MOST at
        most), "now": those heard within NOW}."""
        now = self._clock()
        with self._lock:
            self._trim(now)
            heard = list(self._anonymous.values())
        return {"count": len(heard), "now": sum(1 for at in heard if now - at <= NOW)}


class Rows(Launchers):
    """The launchers that signed in, kept in the database (step 16: launchers_seen) where every service of a split
    reads them: the site writes what it hears, a launcher's row at its first call and then at most once a WRITE
    seconds (its calls counted in between, so a row's count may be a minute behind), the admin service's pages read
    them. The calls without a sign-in are counted in this process, as Launchers counts them. connect(): a connection
    to the database, closed after each use (the request's own on the site: db.Lent). A row is written once the call's
    answer is sent (later: app.Site gives work.later), in statements of their own: noting a launcher never holds its answer, whatever
    holds the database (a restore holds every write transaction off for as long as it runs)."""

    def __init__(self, connect, clock=time.time, unsigned=None, later=None):
        super().__init__(clock)
        # A row's times are the database's own, as presence's are: the site and the admin service may run on hosts whose
        # clocks are apart, and a row judged by the other's would never be heard now. A test's clock stands in for it.
        self._row_clock = presence.database_now if clock is time.time else (lambda connection: int(clock()))
        self._connect = connect
        self._later = later
        # The admin service's count of unsigned calls: the site services', from their rows of presence (it hears
        # none itself); None: this process's own.
        self._unsigned = unsigned
        # (sender, account id) -> when its row was last written, and the calls heard since.
        self._written, self._pending = {}, {}

    def heard(self, address, version, account=None):
        if account is None:
            # Unsigned: counted here, as Launchers does.
            return super().heard(address, version)
        now = self._clock()
        sender = limits.sender(address)
        key = (sender, account["id"])
        with self._lock:
            # The PC said whose launcher it is: its calls before the sign-in are no anonymous one any more.
            self._anonymous.pop(sender, None)
            self._pending[key] = self._pending.get(key, 0) + 1
            if now - self._written.get(key, now - WRITE) < WRITE:
                return
            calls = self._pending.pop(key)
            self._written[key] = now
            # Launchers not written for a day are forgotten here too (their rows go by their time, below).
            for old in [k for k, at in self._written.items() if now - at > KEPT]:
                del self._written[old]
                self._pending.pop(old, None)

        def write():
            try:
                connection = self._connect()
                try:
                    self._keep(connection, key, str(address), str(version), self._row_clock(connection), calls)
                finally:
                    connection.close()
            except db_errors.DATABASE as e:
                # The database away or held: its calls go with the launcher's next row, WRITE seconds on.
                log.debug("a launcher's row was not written: %s", e)
                with self._lock:
                    self._pending[key] = self._pending.get(key, 0) + calls
        if self._later is None or not self._later(write):
            # No request is being answered (a call from elsewhere, a test's): written now.
            write()

    @staticmethod
    def _keep(connection, key, address, version, now, calls):
        """The launcher's row as heard now (made at its first call), and the rows not heard for KEPT gone."""
        sender, account_id = key
        updated = connection.execute(
            "UPDATE launchers_seen SET address = ?, version = ?, last_seen = ?, calls = calls + ?"
            " WHERE sender = ? AND account_id = ?", (address, version, now, calls, sender, account_id))
        if updated.rowcount == 0:
            connection.execute(db.dialect_of(connection).insert_new(
                "INSERT INTO launchers_seen (sender, account_id, address, version, first_seen, last_seen, calls)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)", "sender"), (sender, account_id, address, version, now, now, calls))
        connection.execute("DELETE FROM launchers_seen WHERE last_seen < ?", (now - KEPT,))

    def anonymous(self):
        """The calls that named a launcher without a sign-in, as Launchers counts them: this process's, or the site
        services' (unsigned) on the admin service of a split."""
        return self._unsigned() if self._unsigned is not None else super().anonymous()

    def view(self):
        """Every launcher that signed in and was heard within KEPT, MOST at most, the one heard last first: the same
        fields as Launchers.view (address, version, first_seen, last_seen, calls, now, login_id, dj_name, player)."""
        connection = self._connect()
        try:
            now = self._row_clock(connection)
            rows = connection.execute(
                "SELECT l.address, l.version, l.first_seen, l.last_seen, l.calls, a.login_id, a.dj_name, a.id"
                " FROM launchers_seen AS l JOIN accounts AS a ON a.id = l.account_id WHERE l.last_seen >= ?"
                " ORDER BY l.last_seen DESC LIMIT ?", (int(now - KEPT), MOST)).fetchall()
        finally:
            connection.close()
        return [{"address": r[0], "version": r[1], "first_seen": int(r[2]), "last_seen": int(r[3]), "calls": int(r[4]),
                 "login_id": r[5], "dj_name": r[6], "player": int(r[7]), "now": now - r[3] <= NOW} for r in rows]
