"""CACHE-25: the site's lists as a split's site makes them (records shared: services/records.share), through the cache
the services share (web/cache.py Lists.shared, services/cache.py on a stand-in client), on SQLite and on each server
OPENDMT3_TEST_POSTGRESQL, _MYSQL and _MARIADB name (tests/e2e/db/run.sh): every list one site process makes goes to
the cache (none it cannot hold exactly, whatever the driver gives its rows as), and another process of the site asking
the same pages in the same state reads every one of them there, making none, and draws the same pages."""

import os
import re
import shutil
import tempfile
import unittest

from opendmt3.server import db
from opendmt3.server.services import accounts as acc, cache, records as rec
from tests.server.test_cache import FakeClient
from tests.server.test_db_servers import Scratch, on_server

try:
    from starlette.testclient import TestClient

    from opendmt3.server.web.app import Site, create_app
except ImportError:  # the web libraries are not here: the class says so
    TestClient = Site = create_app = None

# The players' pages that make lists of everyone's plays (the rankings each way, the songs and a song's boards, a DJ's
# page, Home's newest plays and records, the crews), each asked as a signed-in player asks it.
PAGES = ("/", "/rankings", "/rankings?by=best30", "/rankings?by=week", "/rankings?by=month", "/rankings/levels",
         "/rankings/songs", "/rankings/crews", "/songs", "/songs/1", "/songs/2", "/crews", "/dj/{nova}")


class Cases:

    def database(self):
        """The database a test runs on (SQLite's file here; each server's below)."""
        return db.SQLiteDatabase(os.path.join(self.data, "openDMT3.sqlite"))

    def setUp(self):
        if Site is None:
            self.skipTest("needs the web libraries")
        self.data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.data, True)
        self.db = self.database()
        self.addCleanup(self.db.close)
        if self.db.kind == "sqlite":
            # Made and brought up to this version, as the server's start does.
            db.connect(self.db.path).close()
        # A split's site: its lists' state the database's own count (only a split's services share their lists).
        rec.share(True)
        self.addCleanup(rec.share, False)
        connection = self.db.connect("site")
        try:
            store = acc.Accounts(connection)
            players = rec.Records(connection)
            ids = [store.create(login, "pass1234", dj)["id"] for login, dj in (("NOVA", "DJ NOVA"), ("RIO", "RIO"))]
            at = 1762560000
            for n, account in enumerate(ids):
                for song in (1, 2, 3):
                    at += 60
                    play = {"song": song, "pattern": 1, "counts": [0] * 7, "score": 900000 + n * 1000 + song,
                            "raw": bytes(47)}
                    players.add(account, "198.51.100.7", 0, play, at=at)
        finally:
            connection.close()
        self.nova = ids[0]
        self.client = FakeClient()
        self.sets = []
        real_set = self.client.set
        # Each list put in the cache, counted (the second process should put none).
        self.client.set = lambda key, value, *a, **k: self.sets.append(key) or real_set(key, value, *a, **k)

    def process(self):
        """One process of the site on this database, its lists through the shared cache, a player signed in: its
        Site and its client."""
        site = Site(self.data, database=self.db)
        site.lists.shared = cache.Cache(cache.Config("cache.example"), "opendmt3:42:", client=self.client)
        visitor = TestClient(create_app(site))
        csrf = re.search(r'name="csrf" value="([^"]+)"', visitor.get("/signin").text).group(1)
        signed = visitor.post("/signin", data={"csrf": csrf, "login_id": "NOVA", "password": "pass1234"},
                              follow_redirects=False)
        self.assertEqual(signed.status_code, 303)
        return site, visitor

    def visit(self, visitor):
        """Each page's status and its words (the page's own text, its form tokens and times left out)."""
        out = {}
        for path in PAGES:
            answer = visitor.get(path.format(nova=self.nova), follow_redirects=False)
            text = re.sub(r'name="csrf" value="[^"]*"', "", answer.text)
            out[path] = (answer.status_code, re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)))
        return out

    def test_every_list_one_process_makes_is_read_by_another_from_the_cache(self):
        # CACHE-25
        first, visitor = self.process()
        drawn = self.visit(visitor)
        self.assertEqual({path: status for path, (status, _) in drawn.items()}, {path: 200 for path in PAGES})
        kept = sorted(k for k in self.client.data if ":lists:" in k)
        # Every list made went to the cache: none it could not hold (a value of a type the cache does not keep
        # exactly would be made here alone, and the other process would make it again).
        self.assertGreater(first.lists.made, 5)
        self.assertEqual(len(kept), first.lists.made, "lists made %d, in the cache %d" % (first.lists.made,
                                                                                         len(kept)))
        # Another process of the site, the same pages in the same state: every list read there, none made or put.
        del self.sets[:]
        second, visitor = self.process()
        again = self.visit(visitor)
        self.assertEqual(self.sets, [], "the second process made lists the cache had")
        self.assertEqual(again, drawn)


class SQLiteSharedListsTest(Cases, unittest.TestCase):
    pass


class ServerCases(Cases):

    @classmethod
    def setUpClass(cls):
        cls.scratch = Scratch(cls.kind)

    @classmethod
    def tearDownClass(cls):
        cls.scratch.drop_all()

    def database(self):
        return db.open_database(self.scratch.new(), made_by="test")


@on_server("postgresql")
class PostgreSQLSharedListsTest(ServerCases, unittest.TestCase):
    kind = "postgresql"


@on_server("mysql")
class MySQLSharedListsTest(ServerCases, unittest.TestCase):
    kind = "mysql"


@on_server("mariadb")
class MariaDBSharedListsTest(ServerCases, unittest.TestCase):
    kind = "mariadb"


if __name__ == "__main__":
    unittest.main()
