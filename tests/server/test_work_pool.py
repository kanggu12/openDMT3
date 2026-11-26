"""A request's server database connection goes back to its pool at the end of each of its turns on a thread
(web/work.py charged): a request waiting for a thread holds none (the crowd on PostgreSQL ran out of the site's ten
connections before), while one inside a transaction, and SQLite's (a file of its own), stay with the request."""

import unittest

from opendmt3.server.web import work


class Pooled:
    """A server database's connection as the site lends it (servers.Connection's surface used here)."""

    pooled = True

    def __init__(self, in_transaction=False):
        self.in_transaction = in_transaction
        self.released = 0

    def release(self):
        self.released += 1


class TurnTest(unittest.TestCase):

    def turn(self, connection):
        request = work.Request()
        request.connection = connection
        token = work.REQUEST.set(request)
        try:
            work.charged(lambda: None)()
        finally:
            work.REQUEST.reset(token)
        return request

    def test_a_server_connection_goes_back_after_each_turn_unless_in_a_transaction(self):
        # SERVICES-04
        lent = Pooled()
        request = self.turn(lent)
        self.assertEqual((lent.released, request.connection), (1, None))
        # Inside a transaction (a write the request began): kept for its next turn.
        busy = Pooled(in_transaction=True)
        request = self.turn(busy)
        self.assertEqual((busy.released, request.connection), (0, busy))
        # SQLite's connection (no pool): kept for the request, closed at its end as before.
        import sqlite3
        own = sqlite3.connect(":memory:")
        self.addCleanup(own.close)
        self.assertIs(self.turn(own).connection, own)
