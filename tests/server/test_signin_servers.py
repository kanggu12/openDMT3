"""The sign-in services on each server backend (PostgreSQL, MySQL and MariaDB) as on SQLite: an account a provider
makes, found by its key in any letter case; a person linked once by (provider, subject), another case another person;
a block that retires the account's card and lifts by itself; an admin's invitation that works once; the launcher's
codes, each once; a back-channel logout's session kept once.

Each class runs on the server its variable names (OPENDMT3_TEST_POSTGRESQL, _MYSQL, _MARIADB: tests/e2e/db/run.sh
starts the three and gives them), each test of a class not named skipped with why (test_db_servers.on_server).
"""

import types
import unittest

from opendmt3.server import db
from opendmt3.server.services import accounts as acc
from opendmt3.server.services import codes
from opendmt3.server.services import identities as ids
from opendmt3.server.services import invitations as inv
from tests.server.test_db_servers import Scratch, on_server

# A made-up subject as Keycloak writes one (a UUID), and the same letters in capitals: another person there.
SUBJECT = "8a4c0d63-0f6e-4c55-9d0e-2f1b7f3e9a01"
LOOPBACK = "http://127.0.0.1:53682/back"
# The tables these tests write, emptied before each (the accounts' last: the others point at them).
TABLES = ("sign_in_codes", "sign_in_invitations", "sign_in_ended", "sign_in_identities", "cards_retired",
          "api_tokens", "revoked_tokens", "changes", "accounts")


class Cases:
    """Every case, for the class's `kind`: one database made for the class, its rows emptied before each test."""

    kind = None

    @classmethod
    def setUpClass(cls):
        cls.scratch = Scratch(cls.kind)
        cls.database = db.open_database(cls.scratch.new(), made_by="test")

    @classmethod
    def tearDownClass(cls):
        cls.database.close()
        cls.scratch.drop_all()

    def setUp(self):
        self.connection = self.database.connect()
        for table in TABLES:
            self.connection.execute("DELETE FROM %s" % table)
        self.accounts = acc.Accounts(self.connection)
        self.identities = ids.Identities(self.connection)

    def tearDown(self):
        self.connection.release()

    def test_a_providers_account_is_linked_once_and_found_by_its_key(self):
        # SIGN-55
        made = self.accounts.create_outside("ALICE", "Alice", "keycloak", held=True)
        # Its keys written beside its names, as an account the site makes: any letter case finds it.
        self.assertEqual(self.accounts.by_login("alice")["id"], made["id"])
        row = self.connection.execute("SELECT login_key, dj_key, held, disabled, card_since FROM accounts").fetchone()
        self.assertEqual((row["login_key"], row["dj_key"], row["held"], row["disabled"]), ("alice", "alice", 1, 1))
        self.assertIsNotNone(row["card_since"])
        with self.assertRaises(acc.AccountError):
            self.accounts.create_outside("Alice", "Other", "keycloak")
        self.assertTrue(self.accounts.let_in("alice"))
        self.assertFalse(self.accounts.let_in("ALICE"))
        self.assertTrue(self.accounts.set_home_provider("Alice", "corp-ad"))
        self.assertTrue(self.accounts.set_admin_from("ALICE", "corp-ad"))
        moved = self.accounts.by_login("ALICE")
        self.assertEqual((moved["home_provider"], moved["admin_from"]), ("corp-ad", "corp-ad"))
        # Linked once by (provider, subject); a subject in other letters is another person (the server's binary
        # collation compares as SQLite does).
        self.identities.link(made["id"], "keycloak", SUBJECT, name="Alice Liddell")
        with self.assertRaises(ids.IdentityError):
            self.identities.link(made["id"], "keycloak", SUBJECT)
        self.assertIsNone(self.identities.find("keycloak", SUBJECT.upper()))
        self.assertEqual([i.subject for i in self.identities.by_name("ALICE LIDDELL")], [SUBJECT])
        # The account's last way in stays (no password of its own).
        only = self.identities.of_account(made["id"])[0]
        with self.assertRaises(ids.IdentityError):
            self.identities.unlink(made["id"], only.id)

    def test_a_block_retires_the_card_and_lifts_by_itself(self):
        made = self.accounts.create_outside("BOB", "Bob", "keycloak")
        self.identities.link(made["id"], "keycloak", SUBJECT)
        before = self.accounts.by_login("BOB")
        self.assertEqual(self.identities.block(made["id"], "keycloak", "disabled there"), "blocked")
        after = self.accounts.by_login("BOB")
        self.assertEqual((after["disabled"], after["blocked_by"], after["ban_reason"]), (1, "keycloak", None))
        self.assertNotEqual(after["card"], before["card"])
        self.assertEqual([(r["card_end"], r["why"], r["who"]) for r in self.accounts.retired_cards(made["id"])],
                         [(before["card"][-4:], "blocked", "keycloak")])
        self.assertEqual(self.accounts.retired_try(before["card"], "203.0.113.9"), ("BOB", before["card"][-4:]))
        self.assertIsNone(self.identities.block(made["id"], "keycloak", "again"))
        self.assertTrue(self.identities.lift(made["id"], "keycloak"))
        self.assertEqual((self.accounts.by_login("BOB")["disabled"], self.accounts.by_login("BOB")["blocked_by"]),
                         (0, None))
        # A provider's groups give the right where it comes from them.
        self.assertTrue(self.accounts.set_admin_from("BOB", "keycloak"))
        self.assertTrue(self.identities.apply_rights(made["id"], "keycloak", True))
        self.assertEqual(self.accounts.by_login("BOB")["is_admin"], 1)

    def test_an_invitation_works_once_and_the_launchers_codes_each_once(self):
        nova = self.accounts.create_outside("NOVA", "Nova", "corp-ad")["id"]
        invitations = inv.Invitations(self.connection)
        made, token = invitations.make("BOSS", provider_key="corp-ad", account_id=nova, note="for nova")
        self.assertEqual(invitations.check(token).id, made.id)
        identity = self.identities.link(nova, "corp-ad", "00" * 16)
        with db.immediate(self.connection):
            self.assertTrue(invitations.use(made.id, identity.id))
        self.assertFalse(invitations.use(made.id, identity.id))
        self.assertIsNone(invitations.check(token))
        self.assertEqual([i.id for i in invitations.all()], [made.id])
        # The browser way: a code for its own verifier and loopback address, once.
        now = [1_000_000]
        launcher = codes.Codes(self.connection, clock=lambda: now[0])
        verifier = "v" * 48
        code = launcher.make_browser(nova, codes.challenge_of(verifier), LOOPBACK)
        self.assertIsNone(launcher.redeem_browser(code, "w" * 48, LOOPBACK))
        self.assertEqual(launcher.redeem_browser(code, verifier, LOOPBACK), nova)
        self.assertIsNone(launcher.redeem_browser(code, verifier, LOOPBACK))
        # The code way: waiting, then approved once.
        device, user = launcher.make_device("198.51.100.9", "0.7.0")
        self.assertEqual(launcher.poll(device), ("pending", None))
        now[0] += codes.INTERVAL
        self.assertEqual(launcher.look(user.lower()).address, "198.51.100.9")
        self.assertTrue(launcher.decide(user, nova))
        self.assertFalse(launcher.decide(user, nova))
        self.assertEqual(launcher.poll(device), ("approved", nova))
        self.assertEqual(launcher.poll(device), ("expired", None))

    def test_a_back_channel_logout_keeps_its_session_once(self):
        from opendmt3.server.web import oidc_pages
        ended = types.SimpleNamespace(sid="made-up-session-1", subject=None)
        oidc_pages.end_session(self.connection, "keycloak", ended, now=1000)
        oidc_pages.end_session(self.connection, "keycloak", ended, now=1001)
        self.assertEqual(self.connection.execute("SELECT COUNT(*) FROM sign_in_ended").fetchone()[0], 1)
        # Past its time it goes at the next one.
        oidc_pages.end_session(self.connection, "keycloak", types.SimpleNamespace(sid="made-up-session-2",
                                                                                   subject=None),
                               now=1001 + oidc_pages.ENDED_SECONDS + 1)
        self.assertEqual([r[0] for r in self.connection.execute("SELECT sid FROM sign_in_ended").fetchall()],
                         ["made-up-session-2"])


@on_server("postgresql")
class PostgreSQLTest(Cases, unittest.TestCase):
    kind = "postgresql"


@on_server("mysql")
class MySQLTest(Cases, unittest.TestCase):
    kind = "mysql"


@on_server("mariadb")
class MariaDBTest(Cases, unittest.TestCase):
    kind = "mariadb"


if __name__ == "__main__":
    unittest.main()
