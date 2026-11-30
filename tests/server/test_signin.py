"""Tests for signing a person in through an outside provider (services/identities.py, invitations.py, signin.py,
standing.py) on SQLite, with made-up providers: a person is linked only by (provider, subject); an account is made at a
first sign-in or by an invitation as the provider's provisioning says; a provider's block ends every sign-in and token
and gives a new card, and lifts by itself; the form's directory part tries each way once and stops asking a directory
after a few wrong passwords; the standing check blocks, lets back in and follows the groups.

The made-up directory answers as services/directory.py's Directory does (Person, DirectoryError, Unreachable, Standing),
the made-up OpenID Connect provider as oidc.Provider's refresh does (Refreshed, Ended); the real ones are tested in
test_directory.py and test_oidc.py.
"""

import os
import shutil
import tempfile
import unittest
from unittest import mock

from opendmt3.server import db
from opendmt3.server.services import accounts as acc
from opendmt3.server.services import identities as ids
from opendmt3.server.services import invitations as inv
from opendmt3.server.services import providers as pv
from opendmt3.server.services import signin, standing
from opendmt3.server.services import tokens as tok
from opendmt3.server.services.reach import Unreachable

try:
    from opendmt3.server.services import directory, oidc, seal
    LIBS = True
except ImportError:
    LIBS = False

SUBJECT = "8a4c0d63-0f6e-4c55-9d0e-2f1b7f3e9a01"
POLICY = {"provisioning": "first", "id_from": "preferred_username", "dj_from": "name", "required": [], "admins": [],
          "standing": "offline", "check_minutes": 60, "local_passwords": False, "signout": False}


def configured(key="keycloak", kind="oidc", client=None, doors=None, **policy):
    return pv.Configured(key, kind, key.title(), True, doors or {"site": True, "admin": False, "launcher": True},
                         dict(POLICY, **policy), client, [], None)


def who(subject=SUBJECT, name="alice", allowed=True, admin=False, id_source="alice", dj_source="Alice Example"):
    return signin.Who(subject, name, None, [], allowed, admin, id_source, dj_source, None, None)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.db = db.connect(os.path.join(self.tmp, "openDMT3.sqlite"))
        self.addCleanup(self.db.close)
        self.accounts = acc.Accounts(self.db)
        # A local account of the server's (its own password), and its owner.
        self.accounts.create("BOSS", "boss1234", is_admin=True)
        self.accounts.create("NOVA", "nova1234")

    def account(self, login_id):
        return self.accounts.by_login(login_id)


class MadeIdTest(unittest.TestCase):
    def test_an_id_from_a_name_numbered_when_taken_random_when_nothing_is_left(self):
        taken = {"ALICE", "VERYLONG", "VERYLON2"}
        self.assertEqual(ids.made_id(taken.__contains__, "alice.smith"), "ALICESMI")
        self.assertEqual(ids.made_id(taken.__contains__, "alice"), "ALICE2")
        self.assertEqual(ids.made_id(taken.__contains__, "verylongname12345678"), "VERYLON3")
        self.assertEqual(ids.made_id(taken.__contains__, "Ångström"), "ANGSTROM")
        for nothing in ("김진구", "", None, "..."):
            made = ids.made_id(taken.__contains__, nothing)
            self.assertRegex(made, r"^P[A-Z2-9]{7}$")
        acc.check_id(ids.made_id(taken.__contains__, "x" * 40))

    def test_a_dj_name_cut_to_the_games_eight_places(self):
        self.assertEqual(ids.made_dj_name("Alice Example", "ALICE"), "Alice Ex")
        self.assertEqual(ids.made_dj_name("김진구김진구김진구", "ALICE"), "김진구김진구김진")
        self.assertEqual(ids.made_dj_name("", "ALICE"), "ALICE")
        self.assertEqual(ids.made_dj_name("\x00\x01", "ALICE"), "ALICE")


class LinkTest(Base):
    def test_a_person_is_linked_once_and_the_last_way_in_stays(self):
        # SIGN-16
        identities = ids.Identities(self.db)
        nova = self.account("NOVA")
        made = identities.link(nova["id"], "keycloak", SUBJECT, name="alice", linked_by="NOVA")
        with self.assertRaises(ids.IdentityError):
            identities.link(self.account("BOSS")["id"], "keycloak", SUBJECT)
        # NOVA has a password of her own: the link can go.
        identities.unlink(nova["id"], made.id)
        # An account made by a provider has only its link: that one stays.
        outside = self.accounts.create_outside("ALICE", "Alice", "keycloak")
        only = identities.link(outside["id"], "keycloak", SUBJECT)
        with self.assertRaises(ids.IdentityError) as caught:
            identities.unlink(outside["id"], only.id)
        self.assertEqual(caught.exception.key, "error.identity.last")
        # No password of its own: nothing the game, the site or the API sends matches it.
        self.assertEqual(self.accounts.check_sign_in("ALICE", "!")[0], "wrong_password")
        self.assertEqual(self.accounts.check_sign_in("ALICE", "")[0], "wrong_password")


class BlockTest(Base):
    def setUp(self):
        super().setUp()
        self.identities = ids.Identities(self.db)
        self.alice = self.accounts.create_outside("ALICE", "Alice", "keycloak")
        self.identities.link(self.alice["id"], "keycloak", SUBJECT)

    def test_a_block_ends_every_sign_in_and_token_gives_a_new_card_and_lifts_by_itself(self):
        # SIGN-17
        before = self.account("ALICE")
        tok.Tokens(self.db).make(before, "bot", "read")
        self.assertEqual(self.identities.block(before["id"], "keycloak", "disabled in the directory"), "blocked")
        after = self.account("ALICE")
        self.assertEqual((after["disabled"], after["blocked_by"], after["ban_reason"]), (1, "keycloak", None))
        self.assertEqual((after["session_generation"], after["token_generation"]),
                         (before["session_generation"] + 1, before["token_generation"] + 1))
        self.assertNotEqual(after["card"], before["card"])
        # The old card retired as a moved one is (0.5.0's cards_retired): why, by the provider, never dealt again.
        retired = self.accounts.retired_cards(before["id"])
        self.assertEqual([(r["card_end"], r["why"], r["who"]) for r in retired],
                         [(before["card"][-4:], "blocked", "keycloak")])
        self.assertEqual(self.accounts.retired_try(before["card"], "203.0.113.9"), ("ALICE", before["card"][-4:]))
        self.assertEqual(tok.Tokens(self.db).all(before["id"]), [])
        # Once.
        self.assertIsNone(self.identities.block(before["id"], "keycloak", "again"))
        self.assertTrue(self.identities.lift(before["id"], "keycloak"))
        self.assertEqual((self.account("ALICE")["disabled"], self.account("ALICE")["blocked_by"]), (0, None))

    def test_an_admins_ban_is_never_lifted_by_a_provider(self):
        self.accounts.set_disabled("ALICE", True)
        self.assertIsNone(self.identities.block(self.alice["id"], "keycloak", "gone"))
        self.assertFalse(self.identities.lift(self.alice["id"], "keycloak"))
        self.assertEqual(self.account("ALICE")["disabled"], 1)

    def test_another_providers_way_in_ends_alone(self):
        nova = self.account("NOVA")
        self.identities.link(nova["id"], "corp-ad", "00" * 16)
        self.assertEqual(self.identities.block(nova["id"], "corp-ad", "not in the directory"), "ended")
        self.assertEqual(self.account("NOVA")["disabled"], 0)
        self.assertEqual(self.identities.of_account(nova["id"])[0].standing, "ended")

    def test_admin_rights_follow_the_groups_only_where_they_come_from(self):
        made = self.accounts.create_outside("CAROL", "Carol", "keycloak", admin_from="keycloak")
        self.assertTrue(self.identities.apply_rights(made["id"], "keycloak", True))
        self.assertEqual(self.account("CAROL")["is_admin"], 1)
        # NOVA's rights are the admin page's: the provider's groups never change them.
        self.assertFalse(self.identities.apply_rights(self.account("NOVA")["id"], "keycloak", True))
        self.assertEqual(self.account("NOVA")["is_admin"], 0)


class InvitationTest(Base):
    def test_an_invitation_works_once_and_for_a_while(self):
        # SIGN-18
        invitations = inv.Invitations(self.db)
        row, token = invitations.make("BOSS", note="for alice")
        self.assertEqual(invitations.check(token).id, row.id)
        self.assertIsNone(invitations.check(token.replace(token[-1], "A" if token[-1] != "A" else "B")))
        self.assertTrue(invitations.use(row.id, 1))
        self.assertFalse(invitations.use(row.id, 2))
        self.assertIsNone(invitations.check(token))
        # A link to an existing account works a day; a new account's a week.
        link, token = invitations.make("BOSS", account_id=self.account("NOVA")["id"])
        self.assertEqual(link.expires_at - link.made_at, inv.LINK_DAYS * 86400)
        self.assertIsNone(invitations.check(token, now=link.expires_at + 1))
        invitations.revoke(link.id)
        with self.assertRaises(inv.InvitationError):
            invitations.revoke(link.id)


class ThroughTest(Base):
    def test_a_first_sign_in_waits_for_the_page_then_makes_the_account_and_its_link(self):
        # SIGN-19
        keycloak = configured()
        outcome = signin.through(self.db, keycloak, who(), "site")
        self.assertIsNone(outcome.account)
        self.assertEqual((outcome.pending.login_id, outcome.pending.dj_name), ("ALICE", "Alice Ex"))
        account = signin.finish_first(self.db, keycloak, outcome.pending, "alice", "DJ ALICE")
        self.assertEqual((account["login_id"], account["dj_name"], account["home_provider"]),
                         ("ALICE", "DJ ALICE", "keycloak"))
        # The next sign-in finds the link.
        self.assertEqual(signin.through(self.db, keycloak, who(), "site").account["id"], account["id"])
        # The same name elsewhere is no link: another subject is another person.
        other = signin.through(self.db, keycloak, who(subject="another"), "site")
        self.assertEqual(other.pending.login_id, "ALICE2")

    def test_where_no_page_can_be_shown_the_account_is_made_at_once(self):
        account = signin.through(self.db, configured(), who(), "launcher", page=False).account
        self.assertEqual(account["login_id"], "ALICE")

    def test_the_providers_provisioning_and_groups_decide(self):
        for policy, door, person, reason in (({"provisioning": "off"}, "site", who(), "closed"),
                                             ({"provisioning": "invitation"}, "site", who(), "invitation"),
                                             ({}, "admin", who(), "door"),
                                             ({}, "site", who(allowed=False), "outside")):
            with self.subTest(policy=policy, door=door):
                with self.assertRaises(signin.SignInRefused) as caught:
                    signin.through(self.db, configured(**policy), person, door)
                self.assertEqual(caught.exception.reason, reason)

    def test_held_people_wait_for_an_admin(self):
        keycloak = configured(provisioning="held")
        with self.assertRaises(signin.SignInRefused) as caught:
            signin.through(self.db, keycloak, who(), "site", page=False)
        self.assertEqual(caught.exception.reason, "held")
        self.assertEqual((self.account("ALICE")["disabled"], self.account("ALICE")["held"]), (1, 1))
        with self.assertRaises(signin.SignInRefused):
            signin.through(self.db, keycloak, who(), "site")
        self.assertTrue(self.accounts.let_in("ALICE", who="BOSS"))
        self.assertEqual(signin.through(self.db, keycloak, who(), "site").account["login_id"], "ALICE")

    def test_an_invitation_links_the_account_it_names_once(self):
        invitations = inv.Invitations(self.db)
        row, token = invitations.make("BOSS", account_id=self.account("NOVA")["id"])
        keycloak = configured(provisioning="off")
        account = signin.through(self.db, keycloak, who(), "site", invitation=invitations.check(token)).account
        self.assertEqual(account["login_id"], "NOVA")
        self.assertIsNone(invitations.check(token))
        # A new account's invitation, at a provider that makes none by itself.
        row, token = invitations.make("BOSS")
        outcome = signin.through(self.db, keycloak, who(subject="b-2", id_source="bob"), "site",
                                 invitation=invitations.check(token))
        made = signin.finish_first(self.db, keycloak, outcome.pending, outcome.pending.login_id, "Bob")
        self.assertEqual(made["login_id"], "BOB")
        self.assertEqual(invitations.get(row.id).used_identity,
                         ids.Identities(self.db).find("keycloak", "b-2").id)

    def test_a_block_lifts_at_the_next_good_sign_in(self):
        keycloak = configured()
        account = signin.through(self.db, keycloak, who(), "site", page=False).account
        ids.Identities(self.db).block(account["id"], "keycloak", "the provider refused the refresh")
        self.assertEqual(signin.through(self.db, keycloak, who(), "site").account["disabled"], 0)


class FakeDirectory:
    """A directory as signin.by_password uses one: authenticate(name, password), authenticate_stable(subject,
    password), with made-up people and the calls kept."""

    class settings:
        names = ("sAMAccountName", "userPrincipalName")

    def __init__(self, people, down=False):
        # name -> (password, subject, disabled)
        self.people, self.down, self.calls = people, down, []

    def _person(self, name, subject):
        return directory.Person(subject, "CN=%s,CN=Users,DC=odt3,DC=test" % name, {"sAMAccountName": name}, name,
                                name.title(), [], False, True, False)

    def _check(self, name, password):
        if self.down:
            raise Unreachable("dc1.odt3.test: timed out", reason="network")
        if name not in self.people or self.people[name][0] != password:
            raise directory.DirectoryError("wrong", "52e wrong password")
        if self.people[name][2]:
            raise directory.DirectoryError("disabled", "disabled")
        return self._person(name, self.people[name][1])

    def authenticate(self, name, password):
        self.calls.append(("name", name))
        return self._check(name, password)

    def authenticate_stable(self, subject, password):
        self.calls.append(("stable", subject))
        name = next((n for n, p in self.people.items() if p[1] == subject), "")
        return self._check(name, password)


@unittest.skipUnless(LIBS, "needs ldap3, PyJWT and cryptography")
class ByPasswordTest(Base):
    def setUp(self):
        super().setUp()
        self.ad = FakeDirectory({"alice": ("Dir-Pass-1", "a1" * 16, False), "nova": ("Dir-Pass-2", "b2" * 16, False),
                                 "bob": ("Dir-Pass-3", "c3" * 16, True)})
        self.corp = configured("corp-ad", "ldap", self.ad, id_from=None, dj_from=None)

    def test_an_unlinked_person_of_a_directory_that_makes_accounts_gets_one(self):
        # SIGN-20
        tried = signin.by_password(self.db, [self.corp], "alice", "Dir-Pass-1", "site", signin.Guesses())
        self.assertEqual(tried.account["login_id"], "ALICE")
        # Then the openDMT3 ID or the directory name, each by the link's stable ID.
        for typed in ("ALICE", "alice"):
            self.ad.calls.clear()
            tried = signin.by_password(self.db, [self.corp], typed, "Dir-Pass-1", "site", signin.Guesses())
            self.assertEqual(tried.account["login_id"], "ALICE")
            self.assertEqual(self.ad.calls, [("stable", "a1" * 16)])

    def test_a_directory_name_that_is_a_local_accounts_id_still_signs_its_person_in(self):
        # NOVA is the server's own account; the directory's nova is another person, who gets an account of her own.
        tried = signin.by_password(self.db, [self.corp], "nova", "Dir-Pass-2", "site", signin.Guesses())
        self.assertEqual(tried.account["login_id"], "NOVA2")
        self.assertEqual(self.account("NOVA")["home_provider"], None)

    def test_wrong_passwords_stop_reaching_the_directory_after_a_few(self):
        guesses = signin.Guesses(most=3)
        signin.by_password(self.db, [self.corp], "alice", "Dir-Pass-1", "site", guesses)
        self.ad.calls.clear()
        for _ in range(5):
            self.assertEqual(signin.by_password(self.db, [self.corp], "alice", "Wrong-1", "site", guesses).why,
                             "wrong")
        # Three binds reached the directory, then none: the person is never locked out there through this server.
        self.assertEqual(len(self.ad.calls), 3)

    def test_the_right_password_of_a_person_disabled_there_blocks_their_account(self):
        # SIGN-60: told in plain words (the right password proved who they are), no account made.
        with self.assertRaises(signin.SignInRefused) as caught:
            signin.by_password(self.db, [self.corp], "bob", "Dir-Pass-3", "site", signin.Guesses())
        self.assertEqual((caught.exception.key, caught.exception.reason), ("error.signin.directory.not_now", "provider"))
        self.assertIsNone(self.account("BOB"))
        # Linked and then disabled in the directory: the account is blocked at its next sign-in, and said so.
        self.ad.people["bob"] = ("Dir-Pass-3", "c3" * 16, False)
        signin.by_password(self.db, [self.corp], "bob", "Dir-Pass-3", "site", signin.Guesses())
        self.ad.people["bob"] = ("Dir-Pass-3", "c3" * 16, True)
        with self.assertRaises(signin.SignInRefused):
            signin.by_password(self.db, [self.corp], "BOB", "Dir-Pass-3", "site", signin.Guesses())
        self.assertEqual(self.account("BOB")["blocked_by"], "corp-ad")

    def test_a_first_password_to_change_and_a_lock_are_said_as_what_to_do(self):
        # SIGN-60: a new person's temporary password (Active Directory's "must change password") and a lock, each in
        # its own words; a wrong password stays the one answer.
        for detail, key in (("must change password", "error.signin.directory.password"),
                            ("password expired", "error.signin.directory.password"),
                            ("locked out", "error.signin.directory.locked")):
            with self.subTest(detail=detail):
                with mock.patch.object(self.ad, "_check", side_effect=directory.DirectoryError("disabled", detail)):
                    with self.assertRaises(signin.SignInRefused) as caught:
                        signin.by_password(self.db, [self.corp], "erin", "Temp-Pass-1", "site", signin.Guesses())
                self.assertEqual(caught.exception.key, key)
        self.assertEqual(signin.by_password(self.db, [self.corp], "erin", "Not-Hers-1", "site",
                                            signin.Guesses()).why, "wrong")

    def test_a_directory_that_does_not_answer_says_so(self):
        self.ad.down = True
        self.assertEqual(signin.by_password(self.db, [self.corp], "alice", "Dir-Pass-1", "site",
                                            signin.Guesses()).why, "unreachable")

    def test_a_directory_that_makes_no_accounts_is_not_asked_for_strangers(self):
        closed = configured("corp-ad", "ldap", self.ad, provisioning="off")
        self.assertEqual(signin.by_password(self.db, [closed], "alice", "Dir-Pass-1", "site", signin.Guesses()).why,
                         "wrong")
        self.assertEqual(self.ad.calls, [])


class FakeRefresher:
    """An OpenID Connect provider as the standing check uses one: refresh(token, subject)."""

    def __init__(self):
        self.ended, self.down, self.groups = set(), False, ["dmt3-players"]

    def refresh(self, token, subject):
        if self.down:
            raise Unreachable("sso.example.test: timed out", reason="network")
        if subject in self.ended:
            raise oidc.Ended("the provider refused the refresh")
        return oidc.Refreshed(token + "+", list(self.groups), {"sub": subject, "groups": list(self.groups)})


class FakeStanding:
    """A directory as the standing check uses one: standing(stables)."""

    def __init__(self):
        self.states, self.down = {}, False

    def standing(self, stables):
        if self.down:
            raise Unreachable("dc1.odt3.test: timed out", reason="network")
        return {s: directory.Standing(*self.states.get(s, ("gone", None, None, None))) for s in stables}


@unittest.skipUnless(LIBS, "needs ldap3, PyJWT and cryptography")
class StandingTest(Base):
    def test_a_directorys_check_blocks_lets_back_and_follows_the_groups(self):
        # SIGN-21
        fake = FakeStanding()
        corp = configured("corp-ad", "ldap", fake, admins=["CN=dmt3-admins,CN=Users,DC=odt3,DC=test"])
        alice = self.accounts.create_outside("ALICE", "Alice", "corp-ad", admin_from="corp-ad")
        ids.Identities(self.db).link(alice["id"], "corp-ad", "a1" * 16)
        fake.states["a1" * 16] = ("ok", True, "CN=Alice,CN=Users,DC=odt3,DC=test", "alice")
        ran = standing.check(self.db, corp)
        self.assertEqual((ran.ok, self.account("ALICE")["is_admin"]), (1, 1))
        fake.states["a1" * 16] = ("disabled", None, None, None)
        self.assertEqual(standing.check(self.db, corp).blocked, 1)
        self.assertEqual(self.account("ALICE")["blocked_by"], "corp-ad")
        fake.states["a1" * 16] = ("ok", False, "CN=Alice,OU=Moved,DC=odt3,DC=test", "alice")
        ran = standing.check(self.db, corp)
        self.assertEqual((ran.lifted, self.account("ALICE")["disabled"], self.account("ALICE")["is_admin"]), (1, 0, 0))
        self.assertEqual(ids.Identities(self.db).of_account(alice["id"])[0].dn, "CN=Alice,OU=Moved,DC=odt3,DC=test")
        # A directory that does not answer changes nothing.
        fake.down = True
        ran = standing.check(self.db, corp)
        self.assertEqual((ran.unreachable, self.account("ALICE")["disabled"]), (1, 0))

    def test_a_providers_check_renews_the_offline_token_and_blocks_when_it_is_refused(self):
        fake = FakeRefresher()
        keycloak = configured(client=fake, required=["dmt3-players"])
        sealer = seal.Sealer(os.urandom(32))
        alice = self.accounts.create_outside("ALICE", "Alice", "keycloak")
        made = ids.Identities(self.db).link(alice["id"], "keycloak", SUBJECT)
        ids.Identities(self.db).set_refresh(made.id, sealer.seal("token-1", standing.place(made.id)))
        self.assertEqual(standing.check(self.db, keycloak, sealer).ok, 1)
        kept = sealer.open(ids.Identities(self.db).refresh_of(made.id), standing.place(made.id))
        self.assertEqual(kept, "token-1+")
        # Out of the groups the server takes: blocked.
        fake.groups = []
        self.assertEqual(standing.check(self.db, keycloak, sealer).blocked, 1)
        fake.groups = ["dmt3-players"]
        self.assertEqual(standing.check(self.db, keycloak, sealer).lifted, 1)
        # Refused: blocked, and no token kept for the next run.
        fake.ended.add(SUBJECT)
        self.assertEqual(standing.check(self.db, keycloak, sealer).blocked, 1)
        self.assertIsNone(ids.Identities(self.db).refresh_of(made.id))
        self.assertEqual(standing.check(self.db, keycloak, sealer).skipped, 1)


if __name__ == "__main__":
    unittest.main()
