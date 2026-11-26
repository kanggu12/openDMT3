"""A request's server database connection gives its driver's connection back to the pool at the end of each of its
turns on a thread (web/work.py charged, servers.Connection.park): a request waiting for a thread holds none (the crowd
on PostgreSQL ran out of the site's ten connections before), while one inside a transaction keeps it, and SQLite's (a
file of its own) stays with the request. The connection stays the request's: its next statement borrows again."""

import unittest

from opendmt3.server.db import servers
from opendmt3.server.web import work


class Pool:
    """A pool's surface as a Connection uses it: what was lent out, what was given back."""

    def __init__(self):
        self.out, self.back = 0, []

    def get(self):
        self.out += 1
        return "raw %d" % self.out

    def put(self, raw, broken=False):
        self.back.append(raw)


class Database:
    """A server database's surface as a Connection uses it (its pools, its dialect)."""

    dialect = None

    def __init__(self):
        self.pools = Pool()

    def pool(self, purpose):
        return self.pools


class TurnTest(unittest.TestCase):

    def turn(self, connection, inside=lambda: None):
        request = work.Request()
        request.connection = connection
        token = work.REQUEST.set(request)
        try:
            work.charged(inside)()
        finally:
            work.REQUEST.reset(token)
        return request

    def test_a_server_connection_goes_back_after_each_turn_unless_in_a_transaction(self):
        # SERVICES-04
        database = Database()
        lent = servers.Connection(database, "site", lent=True)
        request = self.turn(lent)
        # Given back at the turn's end, the connection still the request's; its next use borrows again.
        self.assertEqual((database.pools.back, request.connection), (["raw 1"], lent))
        self.assertEqual(lent._raw_now(), "raw 2")
        # Inside a transaction (a write the request began): kept for its next turn.
        lent._transaction = True
        self.turn(lent)
        self.assertEqual(database.pools.back, ["raw 1"])
        lent._transaction = False
        lent.release()
        self.assertEqual(database.pools.back, ["raw 1", "raw 2"])
        # SQLite's connection (no pool): kept for the request, closed at its end as before.
        import sqlite3
        own = sqlite3.connect(":memory:")
        self.addCleanup(own.close)
        self.assertIs(self.turn(own).connection, own)
        self.assertEqual(own.execute("SELECT 1").fetchone()[0], 1)
