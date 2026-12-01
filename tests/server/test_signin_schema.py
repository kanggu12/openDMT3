"""Tests for the sign-in step of the database (db.STEPS, step 15): its tables on SQLite, an older database brought up to
it with its accounts as they were, each person linked once by (provider, subject), the links going with their account,
and each server's statements the very ones the baseline writes for the same tables (a released step is never edited:
this keeps a hand's change out of it)."""

import os
import shutil
import sqlite3
import tempfile
import unittest

from opendmt3.server import db
from opendmt3.server.db import baseline
from tests.server.test_db import older

# The step's place in the list (its number, from 1): after 0.5.0's 12 and 13 and 0.6.0's 14.
STEP = 15
TABLES = ("sign_in_identities", "sign_in_invitations", "sign_in_codes", "sign_in_ended")


class SignInStepTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.path = os.path.join(self.tmp, "openDMT3.sqlite")

    def test_the_tables_and_the_accounts_columns(self):
        # SIGN-07
        tables = db.schema(STEP)
        self.assertEqual(tables["sign_in_identities"][:6],
                         ("id", "account_id", "provider_key", "subject", "name", "name_key"))
        for table in TABLES:
            self.assertIn(table, tables)
        self.assertEqual(tables["accounts"][-4:], ("home_provider", "admin_from", "blocked_by", "held"))

    def test_an_older_database_comes_up_with_its_accounts_as_they_were(self):
        older(self.path, STEP - 1)
        connection = db.connect(self.path)
        try:
            row = connection.execute("SELECT login_id, home_provider, admin_from, blocked_by, held FROM accounts")
            self.assertEqual(tuple(row.fetchone()), ("NOVA", None, None, None, 0))
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM sign_in_identities").fetchone()[0], 0)
        finally:
            connection.close()

    def test_a_person_is_linked_once_and_the_links_go_with_the_account(self):
        older(self.path, STEP - 1)
        connection = db.connect(self.path)
        try:
            link = ("INSERT INTO sign_in_identities (account_id, provider_key, subject, linked_at, linked_by)"
                    " VALUES (1, ?, ?, 1, 'first sign-in')")
            connection.execute(link, ("keycloak", "8a4c0d63-0f6e-4c55-9d0e-2f1b7f3e9a01"))
            # The same subject at another provider is another person.
            connection.execute(link, ("corp-ad", "8a4c0d63-0f6e-4c55-9d0e-2f1b7f3e9a01"))
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute(link, ("keycloak", "8a4c0d63-0f6e-4c55-9d0e-2f1b7f3e9a01"))
            # Subjects are compared as they are written: another case is another subject (OpenID Connect's rule).
            connection.execute(link, ("keycloak", "8A4C0D63-0F6E-4C55-9D0E-2F1B7F3E9A01"))
            self.assertEqual(connection.execute("SELECT standing FROM sign_in_identities").fetchone()[0], "ok")
            connection.execute("DELETE FROM accounts")
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM sign_in_identities").fetchone()[0], 0)
        finally:
            connection.close()

    def test_each_servers_statements_are_what_the_baseline_writes(self):
        steps = [db.statements(s) for s in db.STEPS]
        step = db.STEPS[STEP - 1]
        for dialect in ("postgresql", "mysql", "mariadb"):
            with self.subTest(dialect=dialect):
                made = baseline.ddl(dialect, steps, STEP)
                mine = [s for s in made if any((" %s (" % t) in s or (" ON %s " % t) in s for t in TABLES)]
                written = db.statements(step, dialect)
                self.assertEqual(written[:len(mine)], mine)
                # Then the accounts' four columns, in the server's own words.
                self.assertEqual(len(written), len(mine) + 4)
                self.assertTrue(all(s.startswith("ALTER TABLE accounts ADD COLUMN ") for s in written[len(mine):]))


class OnServers:
    """The step on a real server (tests/e2e/db/run.sh's PostgreSQL, MySQL and MariaDB, named in the environment as
    tests/server/test_db_servers.py reads them): a database at the step before brought up to it in the server's own
    words, its tables then the ones a database made at the step has, and its rules kept."""

    kind = None

    def setUp(self):
        from tests.server.test_db_servers import Scratch
        self.scratch = Scratch(self.kind)
        self.addCleanup(self.scratch.drop_all)

    def test_a_database_at_the_step_before_comes_up_to_it(self):
        from opendmt3.server.db import servers, upgrade
        database = servers.Database(self.scratch.new(), db.dialect_for(self.kind))
        try:
            upgrade.prepare(database, db.STEPS[:STEP - 1], STEP - 1, db.statements, "test")
            before = upgrade.prepare(database, db.STEPS[:STEP], STEP, db.statements, "test")
            self.assertEqual(before, STEP - 1)
            with database.connect() as connection:
                found = baseline.read_server(connection, self.kind)
                sqlite_steps = [db.statements(s) for s in db.STEPS[:STEP]]
                # MariaDB before 10.8 builds an index column's DESC ascending: the comparison takes that as the same
                # index on such a server (tests/server/test_db_servers.py descending).
                from tests.server.test_db_servers import descending
                self.assertEqual(baseline.compare(sqlite_steps, STEP, self.kind, found,
                                                  descending=descending(connection)), [])
                self.assertEqual(upgrade.version_of(connection, self.kind), STEP)
                connection.execute("INSERT INTO accounts (login_id, login_key, password, dj_name, dj_key, created_at)"
                                   " VALUES ('NOVA', 'nova', '!', 'DJ NOVA', 'dj nova', 1)")
                account = connection.execute("SELECT id FROM accounts").fetchone()[0]
                link = ("INSERT INTO sign_in_identities (account_id, provider_key, subject, linked_at, linked_by)"
                        " VALUES (?, ?, ?, 1, 'first sign-in')")
                connection.execute(link, (account, "keycloak", "8a4c0d63-0f6e-4c55-9d0e-2f1b7f3e9a01"))
                # Another case is another subject on every server too (binary collations).
                connection.execute(link, (account, "keycloak", "8A4C0D63-0F6E-4C55-9D0E-2F1B7F3E9A01"))
                with self.assertRaises(Exception):
                    connection.execute(link, (account, "keycloak", "8a4c0d63-0f6e-4c55-9d0e-2f1b7f3e9a01"))
        finally:
            database.close()


def _named(kind):
    from tests.server.test_db_servers import ENV
    return os.environ.get(ENV[kind])


@unittest.skipUnless(_named("postgresql"), "OPENDMT3_TEST_POSTGRESQL is not set (tests/e2e/db/run.sh)")
class SignInStepOnPostgreSQLTest(OnServers, unittest.TestCase):
    kind = "postgresql"


@unittest.skipUnless(_named("mysql"), "OPENDMT3_TEST_MYSQL is not set (tests/e2e/db/run.sh)")
class SignInStepOnMySQLTest(OnServers, unittest.TestCase):
    kind = "mysql"


@unittest.skipUnless(_named("mariadb"), "OPENDMT3_TEST_MARIADB is not set (tests/e2e/db/run.sh)")
class SignInStepOnMariaDBTest(OnServers, unittest.TestCase):
    kind = "mariadb"


if __name__ == "__main__":
    unittest.main()
