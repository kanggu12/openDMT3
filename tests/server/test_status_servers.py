"""DB-22: the admin's Status (its page and GET /api/v1/server) on SQLite and on each server OPENDMT3_TEST_POSTGRESQL,
_MYSQL and _MARIADB name (tests/e2e/db/run.sh): what may want a look, among it every account but the admin's own
disabled. Before, PostgreSQL refused the count of the enabled ones (a sum of a comparison, a boolean there), and the
Status page, the admin's first after signing in, failed."""

import os
import shutil
import tempfile
import unittest

from opendmt3.server import db
from opendmt3.server.services import accounts as acc
from tests.server.test_db_servers import Scratch, on_server

try:
    from opendmt3.server.web import common
    from opendmt3.server.web.app import Site
except ImportError:  # the web libraries are not here: the class says so
    common = Site = None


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
        self.site = Site(self.data, database=self.db)

    def look(self, admin):
        return sorted(item["key"] for item in common._to_look_at(self.site, admin))

    def test_every_other_account_disabled_wants_a_look(self):
        # DB-22
        connection = self.db.connect("site")
        try:
            store = acc.Accounts(connection)
            admin = store.create("BOSS", "pass1234", None, is_admin=True)
            # No other account: nothing about accounts.
            self.assertNotIn("accounts", self.look(admin))
            store.create("NOVA", "pass1234", None)
            self.assertNotIn("accounts", self.look(admin))
            # Every other account disabled: the line, as the Status page shows it.
            store.set_disabled("NOVA", True)
            self.assertIn("accounts", self.look(admin))
        finally:
            connection.close()


class SQLiteStatusTest(Cases, unittest.TestCase):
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
class PostgreSQLStatusTest(ServerCases, unittest.TestCase):
    kind = "postgresql"


@on_server("mysql")
class MySQLStatusTest(ServerCases, unittest.TestCase):
    kind = "mysql"


@on_server("mariadb")
class MariaDBStatusTest(ServerCases, unittest.TestCase):
    kind = "mariadb"


if __name__ == "__main__":
    unittest.main()
