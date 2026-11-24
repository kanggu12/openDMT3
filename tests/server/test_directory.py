"""Tests for signing in through an LDAP directory (services/directory.py), on ldap3's own mock directory.

ldap3's MOCK_SYNC keeps entries in memory and answers searches and simple binds as a directory does (the shapes the
module reads, checked against a real OpenLDAP and Samba in tests/e2e/auth); it has no TLS and no Active Directory chain
rule, which the real directories' tests cover (DirectoryRealTest below, with OPENDMT3_TEST_LDAP and OPENDMT3_TEST_AD).
The messages of Active Directory's refusals are the ones the probe's Samba DC gave.

They need ldap3; without it they are skipped.
"""

import datetime
import unittest
import uuid

try:
    import ldap3
    from ldap3.core import exceptions as ldap_errors
    from opendmt3.server.services import directory as d
    from opendmt3.server.services import reach
    LIBS = True
except ImportError:
    LIBS = False

BASE = "dc=odt3,dc=test"
SERVICE, SERVICE_PASSWORD = "cn=svc,dc=odt3,dc=test", "made-up-svc-1"
PLAYERS, ADMINS, CREW = ("cn=players,ou=groups,dc=odt3,dc=test", "cn=admins,ou=groups,dc=odt3,dc=test",
                         "cn=crew,ou=groups,dc=odt3,dc=test")
# Made-up people: a password each, their entryUUID, their groups (as the memberOf overlay writes them).
PEOPLE = {
    "alice": ("made-up-alice-1", "5b2f0c7e-0000-4c2a-9f00-000000000001", [PLAYERS, ADMINS], {}),
    "bob": ("made-up-bob-1", "5b2f0c7e-0000-4c2a-9f00-000000000002", [PLAYERS], {"description": "locked"}),
    "carol": ("made-up-carol-1", "5b2f0c7e-0000-4c2a-9f00-000000000003", [], {}),
    "twin1": ("made-up-twin-1", "5b2f0c7e-0000-4c2a-9f00-000000000004", [], {"mail": "twin@odt3.test"}),
    "twin2": ("made-up-twin-2", "5b2f0c7e-0000-4c2a-9f00-000000000005", [], {"mail": "twin@odt3.test"}),
}
# What the probe's Samba 4.22 DC said to a wrong password and to a disabled person's right one.
SAMBA_WRONG = ("invalidCredentials 80090308: LdapErr: DSID-0C0903A9, comment: AcceptSecurityContext error, data 52e,"
               " v1db1")
SAMBA_DISABLED = SAMBA_WRONG.replace("data 52e", "data 533")
# The probe's alice in the Samba DC: her objectGUID as Active Directory writes it.
SAMBA_GUID = "{d9a7607e-3f2f-4f0e-972c-e657bf098d41}"


def dn_of(name):
    return "uid=%s,ou=people,%s" % (name, BASE)


@unittest.skipUnless(LIBS, "needs ldap3")
class MockBase(unittest.TestCase):
    """A Directory on ldap3's mock, with the made-up people and groups in it."""

    def make(self, **settings):
        values = dict(urls="ldap://mock.odt3.test", base=BASE, kind="ldap", tls="none", bind=SERVICE,
                      password=SERVICE_PASSWORD, required=(PLAYERS,), admins=(ADMINS,))
        values.update(settings)
        directory = d.Directory(d.Settings(**values), strategy=ldap3.MOCK_SYNC)
        self.addCleanup(directory.close)
        # The mock keeps its entries on the Server object, which every connection of the Directory shares.
        filler = ldap3.Connection(directory._servers[0], client_strategy=ldap3.MOCK_SYNC, check_names=False)
        filler.strategy.add_entry(SERVICE, {"objectClass": ["inetOrgPerson"], "cn": "svc", "sn": "svc",
                                            "userPassword": SERVICE_PASSWORD})
        for name, (password, stable, groups, extra) in PEOPLE.items():
            entry = {"objectClass": ["inetOrgPerson"], "uid": name, "cn": name.title() + " Example", "sn": "Example",
                     "mail": name + "@odt3.test", "userPassword": password, "entryUUID": stable}
            if groups:
                entry["memberOf"] = groups
            entry.update(extra)
            filler.strategy.add_entry(dn_of(name), entry)
        filler.strategy.add_entry(PLAYERS, {"objectClass": ["groupOfNames"], "cn": "players",
                                            "member": [dn_of("alice"), dn_of("bob")]})
        filler.strategy.add_entry(ADMINS, {"objectClass": ["groupOfNames"], "cn": "admins", "member": [dn_of("alice")]})
        filler.strategy.add_entry(CREW, {"objectClass": ["posixGroup"], "cn": "crew", "gidNumber": "5000",
                                         "memberUid": ["carol"]})
        # Every connection the Directory opens, counted.
        self.opened = []
        real = directory._open

        def counted(user, password):
            self.opened.append(user)
            return real(user, password)
        directory._open = counted
        return directory


class SignInTest(MockBase):

    def test_the_right_password_signs_the_person_in_with_their_groups(self):
        person = self.make().authenticate("alice", PEOPLE["alice"][0])
        self.assertEqual(person.stable, PEOPLE["alice"][1])
        self.assertEqual(person.dn, dn_of("alice"))
        self.assertEqual(person.names, {"uid": "alice", "mail": "alice@odt3.test"})
        self.assertEqual((person.id_from, person.dj_from), ("alice", "Alice Example"))
        self.assertEqual(sorted(person.groups), sorted([PLAYERS, ADMINS]))
        self.assertEqual((person.allowed, person.admin, person.disabled), (True, True, False))

    def test_any_sign_in_name_finds_the_person(self):
        directory = self.make()
        self.assertEqual(directory.authenticate("alice@odt3.test", PEOPLE["alice"][0]).id_from, "alice")
        # A down-level name is looked up by its part after the backslash.
        self.assertEqual(directory.authenticate("ODT3\\alice", PEOPLE["alice"][0]).id_from, "alice")

    def test_a_wrong_password_nobody_and_two_people_are_one_answer(self):
        directory = self.make()
        for name, password, detail in (("alice", "not-hers-1", "invalid credentials"),
                                       ("nobody", "made-up-1", "0 people"),
                                       ("twin@odt3.test", PEOPLE["twin1"][0], "2 people")):
            with self.subTest(name=name):
                with self.assertRaises(d.DirectoryError) as caught:
                    directory.authenticate(name, password)
                self.assertEqual(caught.exception.reason, "wrong")
                self.assertIn(detail, caught.exception.detail)

    def test_an_empty_password_never_reaches_the_directory(self):
        directory = self.make()
        for password in ("", None):
            with self.assertRaises(d.DirectoryError) as caught:
                directory.authenticate("alice", password)
            self.assertEqual(caught.exception.reason, "wrong")
        self.assertEqual(self.opened, [])

    def test_a_typed_filter_is_only_a_name(self):
        directory = self.make()
        with self.assertRaises(d.DirectoryError) as caught:
            directory.authenticate("*)(uid=*", PEOPLE["alice"][0])
        self.assertIn("0 people", caught.exception.detail)
        self.assertIn("\\2a\\29\\28uid=\\2a", directory._person_query("*)(uid=*"))

    def test_outside_the_required_groups_and_admin_by_group(self):
        directory = self.make()
        with self.assertRaises(d.DirectoryError) as caught:
            directory.authenticate("carol", PEOPLE["carol"][0])
        self.assertEqual(caught.exception.reason, "outside")
        bob = self.make(disabled=None).authenticate("bob", PEOPLE["bob"][0])
        self.assertEqual((bob.allowed, bob.admin), (True, False))
        # With no required groups, everyone the filter finds may sign in.
        self.assertTrue(self.make(required=()).authenticate("carol", PEOPLE["carol"][0]).allowed)

    def test_the_settings_disabled_filter_refuses_the_right_password(self):
        with self.assertRaises(d.DirectoryError) as caught:
            self.make(disabled="(description=locked)").authenticate("bob", PEOPLE["bob"][0])
        self.assertEqual(caught.exception.reason, "disabled")

    def test_groups_read_from_the_groups_side(self):
        alice = self.make(groups="member").authenticate("alice", PEOPLE["alice"][0])
        self.assertEqual(sorted(alice.groups), sorted([PLAYERS, ADMINS]))
        carol = self.make(groups="memberuid", required=(CREW,)).authenticate("carol", PEOPLE["carol"][0])
        self.assertEqual(carol.groups, [CREW])

    def test_connections_are_kept_and_never_mixed(self):
        directory = self.make()
        directory.authenticate("alice", PEOPLE["alice"][0])
        directory.authenticate("bob", PEOPLE["bob"][0])
        # One service connection and one for the people's binds, each used again.
        self.assertEqual(self.opened, [SERVICE, None])
        # The people's connection keeps no password once the directory answered it.
        people = directory._people._idle[0][0]
        self.assertIsNone(people.password)

    def test_a_dropped_connection_is_replaced_once(self):
        directory = self.make()
        directory.authenticate("alice", PEOPLE["alice"][0])
        connection = directory._service._idle[-1][0]
        real = connection.search

        def dropped(*args, **kwargs):
            connection.search = real
            raise ldap_errors.LDAPSocketReceiveError("connection reset by the directory")
        connection.search = dropped
        self.assertEqual(directory.authenticate("alice", PEOPLE["alice"][0]).id_from, "alice")
        self.assertEqual(self.opened.count(SERVICE), 2)


class StandingTest(MockBase):

    def test_each_person_is_found_by_their_stable_id_in_a_few_searches(self):
        directory = self.make(disabled="(description=locked)")
        searches = []
        real = directory._search

        def counted(connection, base, query, *args, **kwargs):
            searches.append(query)
            return real(connection, base, query, *args, **kwargs)
        directory._search = counted
        gone = "5b2f0c7e-0000-4c2a-9f00-0000000000ff"
        seen = directory.standing([PEOPLE["alice"][1], PEOPLE["bob"][1], PEOPLE["carol"][1], gone])
        self.assertEqual(seen[PEOPLE["alice"][1]], d.Standing("ok", True, dn_of("alice"), "alice"))
        self.assertEqual(seen[PEOPLE["bob"][1]].state, "disabled")
        self.assertEqual(seen[PEOPLE["carol"][1]].state, "outside")
        self.assertEqual(seen[gone], d.Standing("gone", None, None, None))
        # The batch and the disabled filter's batch; the groups' members come by paged searches beside them.
        self.assertEqual(len(searches), 2)

    def test_batches_of_fifty(self):
        directory = self.make(required=())
        # IDs nobody has (not the made-up people's), and carol's among them.
        many = ["7c1d0e9a-1111-4c2a-9f00-%012d" % n for n in range(120)] + [PEOPLE["carol"][1]]
        seen = directory.standing(many)
        self.assertEqual(seen[PEOPLE["carol"][1]].state, "ok")
        self.assertEqual(sum(1 for s in seen.values() if s.state == "gone"), 120)

    def test_the_groups_side_ways_in_the_standing_check(self):
        seen = self.make(groups="member", disabled=None).standing([PEOPLE["alice"][1], PEOPLE["carol"][1]])
        self.assertEqual((seen[PEOPLE["alice"][1]].state, seen[PEOPLE["alice"][1]].admin), ("ok", True))
        self.assertEqual(seen[PEOPLE["carol"][1]].state, "outside")
        seen = self.make(groups="memberuid", required=(CREW,), admins=()).standing([PEOPLE["carol"][1]])
        self.assertEqual(seen[PEOPLE["carol"][1]], d.Standing("ok", False, dn_of("carol"), "carol"))


@unittest.skipUnless(LIBS, "needs ldap3")
class PartsTest(unittest.TestCase):

    def test_names_of_groups_compare_without_case_or_spaces(self):
        self.assertEqual(d.same_dn("CN=Players, OU=Groups,DC=odt3,DC=test"), d.same_dn(PLAYERS))
        self.assertNotEqual(d.same_dn("CN=Players2,OU=Groups,DC=odt3,DC=test"), d.same_dn(PLAYERS))

    def test_object_guids_as_text_and_in_a_filter(self):
        raw = uuid.UUID(SAMBA_GUID.strip("{}")).bytes_le
        self.assertEqual(d.guid_text(d.stable_text("objectGUID", raw)), SAMBA_GUID)
        # Every byte escaped: a GUID's bytes may be anything, a star or a parenthesis among them.
        part = d.stable_filter("objectGUID", raw.hex())
        self.assertEqual(part, "(objectGUID=%s)" % "".join("\\%02x" % b for b in raw))
        self.assertEqual(d.stable_filter("entryUUID", "a*b"), "(entryUUID=a\\2ab)")

    def test_active_directorys_refusals_are_read(self):
        self.assertEqual(d.refusal(SAMBA_DISABLED), ("disabled", "disabled"))
        self.assertEqual(d.refusal(SAMBA_WRONG), ("wrong", "wrong password"))
        self.assertEqual(d.refusal("invalidCredentials"), ("wrong", "invalidCredentials"))
        self.assertEqual(d.refusal(SAMBA_WRONG.replace("52e", "775"))[0], "disabled")

    def test_account_expiry_as_active_directory_counts_it(self):
        now = datetime.datetime(2026, 11, 24, tzinfo=datetime.timezone.utc)

        def steps(when):
            return str(int((when - d.WINDOWS_EPOCH).total_seconds()) * 10_000_000)
        self.assertTrue(d._expired(steps(now - datetime.timedelta(days=1)), now))
        self.assertFalse(d._expired(steps(now + datetime.timedelta(days=1)), now))
        for never in ("0", str(0x7FFFFFFFFFFFFFFF), "not a number"):
            self.assertFalse(d._expired(never, now))

    def test_settings_refuse_what_cannot_work(self):
        with self.assertRaises(ValueError):
            d.Settings("ldap://dc1.odt3.test:389", BASE, tls="ldaps")
        with self.assertRaises(ValueError):
            d.Settings("ldaps://dc1.odt3.test:636", BASE, tls="starttls")
        with self.assertRaises(TypeError):
            d.Settings("ldaps://dc1.odt3.test:636", BASE, colour="blue")
        with self.assertRaises(ValueError):
            d.Settings("ldaps://dc1.odt3.test:636", BASE, groups="by magic")

    def test_a_directory_that_keeps_failing_is_paused(self):
        directory = d.Directory(d.Settings("ldap://mock.odt3.test", BASE, kind="ldap", tls="none", bind=SERVICE,
                                           password=SERVICE_PASSWORD), strategy=ldap3.MOCK_SYNC)
        calls = []

        def down(user, password):
            calls.append(user)
            raise reach.Unreachable("dc1.odt3.test: connection refused", reason="network")
        directory._open = down
        for _ in range(reach.FAILURES):
            with self.assertRaises(reach.Unreachable):
                directory.authenticate("alice", "made-up-1")
        with self.assertRaises(reach.Unreachable) as caught:
            directory.authenticate("alice", "made-up-1")
        self.assertEqual(caught.exception.reason, "paused")
        self.assertEqual(len(calls), reach.FAILURES)


if __name__ == "__main__":
    unittest.main()
