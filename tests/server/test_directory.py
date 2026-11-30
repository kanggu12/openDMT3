"""Tests for signing in through an LDAP directory (services/directory.py), on ldap3's own mock directory.

ldap3's MOCK_SYNC keeps entries in memory and answers searches and simple binds as a directory does (the shapes the
module reads, checked against a real OpenLDAP and Samba in tests/e2e/auth); it has no TLS and no Active Directory chain
rule, which the real directories' tests cover (DirectoryRealTest below, with OPENDMT3_TEST_LDAP and OPENDMT3_TEST_AD).
The messages of Active Directory's refusals are the ones the probe's Samba DC gave.

They need ldap3; without it they are skipped.
"""

import datetime
import os
import socket
import ssl
import threading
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

# Real directories (tests/e2e/auth/run.sh starts them and gives their names, authorities and the run's passwords):
# OpenLDAP with its memberOf overlay, the same OpenLDAP without it, Samba AD.
OPENLDAP, AD = os.environ.get("OPENDMT3_TEST_LDAP"), os.environ.get("OPENDMT3_TEST_AD")
OPENLDAP_PLAIN = os.environ.get("OPENDMT3_TEST_LDAP_PLAIN")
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

    def make(self, overlay=True, listed=True, **settings):
        """overlay: the people's entries carry memberOf (OpenLDAP's memberof overlay); listed: the groups list their
        members (a directory that keeps only memberOf has neither member nor memberUid)."""
        values = dict(urls="ldap://mock.odt3.test", base=BASE, kind="ldap", tls="off", bind=SERVICE,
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
            if groups and overlay:
                entry["memberOf"] = groups
            entry.update(extra)
            filler.strategy.add_entry(dn_of(name), entry)
        filler.strategy.add_entry(PLAYERS, dict({"objectClass": ["groupOfNames"], "cn": "players"},
                                                **({"member": [dn_of("alice"), dn_of("bob")]} if listed else {})))
        filler.strategy.add_entry(ADMINS, dict({"objectClass": ["groupOfNames"], "cn": "admins"},
                                               **({"member": [dn_of("alice")]} if listed else {})))
        filler.strategy.add_entry(CREW, dict({"objectClass": ["posixGroup"], "cn": "crew", "gidNumber": "5000"},
                                             **({"memberUid": ["carol"]} if listed else {})))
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

    def test_by_default_groups_are_found_with_or_without_the_overlay(self):
        # SIGN-58: another LDAP directory's default (auto): memberOf where the directory writes it, the groups that
        # list the person where it does not, and either alone.
        for overlay, listed in ((True, True), (False, True), (True, False)):
            with self.subTest(overlay=overlay, listed=listed):
                directory = self.make(overlay=overlay, listed=listed)
                self.assertEqual(directory.settings.groups, "auto")
                alice = directory.authenticate("alice", PEOPLE["alice"][0])
                self.assertEqual(sorted(alice.groups), sorted([PLAYERS, ADMINS]))
                self.assertEqual((alice.allowed, alice.admin), (True, True))
                with self.assertRaises(d.DirectoryError) as caught:
                    directory.authenticate("carol", PEOPLE["carol"][0])
                self.assertEqual(caught.exception.reason, "outside")
        # A posixGroup's memberUid too, with no overlay.
        carol = self.make(overlay=False, required=(CREW,)).authenticate("carol", PEOPLE["carol"][0])
        self.assertEqual(carol.groups, [CREW])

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
        # By memberOf (as an overlay's directory is read): the groups' people by paged searches alone; the default
        # (auto) also reads each group's own entry once (test_the_standing_check_finds_groups_with_or_without_...).
        directory = self.make(disabled="(description=locked)", groups="memberof")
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

    def test_the_standing_check_finds_groups_with_or_without_the_overlay(self):
        for overlay, listed in ((True, True), (False, True), (True, False)):
            with self.subTest(overlay=overlay, listed=listed):
                seen = self.make(overlay=overlay, listed=listed, disabled=None).standing(
                    [PEOPLE["alice"][1], PEOPLE["carol"][1]])
                self.assertEqual((seen[PEOPLE["alice"][1]].state, seen[PEOPLE["alice"][1]].admin), ("ok", True))
                self.assertEqual(seen[PEOPLE["carol"][1]].state, "outside")
        seen = self.make(overlay=False, required=(CREW,), admins=()).standing([PEOPLE["carol"][1]])
        self.assertEqual(seen[PEOPLE["carol"][1]], d.Standing("ok", False, dn_of("carol"), "carol"))
        # A few searches whatever the people: the batch, and each group's own entry once (beside the paged ones).
        directory = self.make(overlay=False, disabled=None)
        searches = []
        real = directory._search

        def counted(connection, base, query, *args, **kwargs):
            searches.append(base)
            return real(connection, base, query, *args, **kwargs)
        directory._search = counted
        directory.standing([PEOPLE[name][1] for name in ("alice", "bob", "carol")])
        self.assertEqual(sorted(b for b in searches if b in (PLAYERS, ADMINS)), sorted([PLAYERS, ADMINS]))
        self.assertEqual(len(searches), 3)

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
        # A TLS mode is one of the four (the address says LDAPS or StartTLS), and an ldaps:// address is never TLS off.
        with self.assertRaises(ValueError):
            d.Settings("ldap://dc1.odt3.test:389", BASE, tls="ldaps")
        with self.assertRaises(ValueError):
            d.Settings(["ldap://dc1.odt3.test:389", "ldaps://dc2.odt3.test:636"], BASE, tls="off")
        for mode in ("prefer", "on", "verify"):
            d.Settings(["ldap://dc1.odt3.test:389", "ldaps://dc2.odt3.test:636"], BASE, tls=mode)
        with self.assertRaises(TypeError):
            d.Settings("ldaps://dc1.odt3.test:636", BASE, colour="blue")
        with self.assertRaises(ValueError):
            d.Settings("ldaps://dc1.odt3.test:636", BASE, groups="by magic")

    def test_a_directory_that_keeps_failing_is_paused(self):
        directory = d.Directory(d.Settings("ldap://mock.odt3.test", BASE, kind="ldap", tls="off", bind=SERVICE,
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


def read(path):
    with open(path, encoding="ascii") as f:
        return f.read()


def password(name):
    return os.environ["OPENDMT3_TEST_" + name]


class TlsListener:
    """A TLS server on 127.0.0.1 with the run's expired certificate: a client that checks certificates leaves at the
    handshake, before any LDAP (tests the "expired" case without a second directory)."""

    def __init__(self, prefix):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(prefix + ".pem", prefix + ".key")
        self.sock = context.wrap_socket(socket.create_server(("127.0.0.1", 0)), server_side=True)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                connection, _ = self.sock.accept()
                connection.close()
            except (OSError, ssl.SSLError):
                if self.sock.fileno() < 0:
                    return

    def close(self):
        self.sock.close()


@unittest.skipUnless(LIBS and OPENLDAP, "needs an OpenLDAP (tests/e2e/auth/run.sh)")
class OpenLdapTest(unittest.TestCase):
    """Against a real OpenLDAP 2.6 (tests/e2e/auth/run.sh): LDAPS and StartTLS by the run's authority, memberOf by the
    overlay, groupOfNames and posixGroup, entryUUID, a person the password policy locked, and its refusals."""

    def make(self, url=None, tls="verify", **settings):
        values = dict(kind="ldap", tls=tls, ca=read(os.environ["OPENDMT3_TEST_LDAP_CA"]), bind="cn=svc," + BASE,
                      password=password("LDAP_SVC"), required=(PLAYERS,),
                      admins=(ADMINS,))
        values.update(settings)
        directory = d.Directory(d.Settings(url or "ldaps://%s:636" % OPENLDAP, BASE, **values))
        self.addCleanup(directory.close)
        return directory

    def test_it_answers_over_ldaps_and_starttls(self):
        # The address says which: LDAPS on ldaps://, StartTLS on ldap://, both checked in verify mode.
        for url in ("ldaps://%s:636" % OPENLDAP, "ldap://%s:389" % OPENLDAP):
            with self.subTest(url=url):
                seen = self.make(url).describe()
                self.assertTrue(seen["tls"].startswith("TLSv1."), seen)
                self.assertEqual(seen["people"], 4)

    def test_the_right_password_by_uid_or_mail(self):
        directory = self.make()
        for name in ("alice", "alice@odt3.test"):
            person = directory.authenticate(name, password("LDAP_ALICE"))
            self.assertEqual(len(person.stable), 36)
            self.assertEqual(sorted(d.same_dn(g) for g in person.groups), sorted([d.same_dn(PLAYERS),
                                                                                  d.same_dn(ADMINS)]))
            self.assertEqual((person.allowed, person.admin, person.id_from, person.dj_from),
                             (True, True, "alice", "Alice Example"))

    def test_its_refusals(self):
        directory = self.make()
        for name, secret, reason in (("alice", "Not-Hers-1", "wrong"), ("carol", password("LDAP_CAROL"), "outside"),
                                     ("*)(uid=*", password("LDAP_ALICE"), "wrong"),
                                     # Locked by the password policy: OpenLDAP answers as to a wrong password.
                                     ("dave", password("LDAP_DAVE"), "wrong")):
            with self.subTest(name=name):
                with self.assertRaises(d.DirectoryError) as caught:
                    directory.authenticate(name, secret)
                self.assertEqual(caught.exception.reason, reason, caught.exception)

    def test_groups_from_groupofnames_and_posixgroup(self):
        alice = self.make(groups="member").authenticate("alice", password("LDAP_ALICE"))
        self.assertTrue(alice.admin)
        carol = self.make(groups="memberuid", required=(CREW,)).authenticate("carol", password("LDAP_CAROL"))
        self.assertEqual([d.same_dn(g) for g in carol.groups], [d.same_dn(CREW)])

    def test_the_standing_check_by_entryuuid(self):
        directory = self.make(disabled="(pwdAccountLockedTime=*)")
        alice = directory.authenticate("alice", password("LDAP_ALICE"))
        bob = directory.authenticate("bob", password("LDAP_BOB"))
        stables = {}
        for name in ("carol", "dave"):
            found = directory._with(directory._service, lambda c, n=name: directory._search(
                c, BASE, "(uid=%s)" % n, ["entryUUID"]))
            stables[name] = found[0][1]["entryUUID"][0].decode()
        gone = "00000000-0000-4000-8000-000000000000"
        seen = directory.standing([alice.stable, bob.stable, stables["carol"], stables["dave"], gone])
        self.assertEqual((seen[alice.stable].state, seen[alice.stable].admin), ("ok", True))
        self.assertEqual((seen[bob.stable].state, seen[bob.stable].admin), ("ok", False))
        self.assertEqual(seen[stables["carol"]].state, "outside")
        self.assertEqual(seen[stables["dave"]].state, "disabled")
        self.assertEqual(seen[gone].state, "gone")

    def test_tls_that_does_not_check_out_is_refused(self):
        # Another name for the same server, which its certificate does not carry; the system's authorities alone;
        # each said as db/tls.py's code (the page's words), on LDAPS and on StartTLS alike.
        for directory, code in ((self.make("ldaps://ldap-other.odt3.test:636"), "name_mismatch"),
                                (self.make("ldap://ldap-other.odt3.test:389"), "name_mismatch"),
                                (self.make(ca=None), "unknown_authority"),
                                (self.make("ldap://%s:389" % OPENLDAP, ca=None), "unknown_authority")):
            with self.assertRaises(reach.Unreachable) as caught:
                directory.authenticate("alice", password("LDAP_ALICE"))
            self.assertEqual((caught.exception.reason, caught.exception.code), ("tls", code), caught.exception)
        listener = TlsListener(os.environ["OPENDMT3_TEST_EXPIRED"])
        self.addCleanup(listener.close)
        with self.assertRaises(reach.Unreachable) as caught:
            self.make("ldaps://localhost:%d" % listener.port).authenticate("alice", password("LDAP_ALICE"))
        self.assertEqual((caught.exception.reason, caught.exception.code), ("tls", "expired"), caught.exception)
        self.assertIn("expired", str(caught.exception))
        # The certificate taken as it comes (on): another name and an unknown authority both answer.
        for directory in (self.make("ldaps://ldap-other.odt3.test:636", "on"), self.make(tls="on", ca=None)):
            self.assertEqual(directory.authenticate("alice", password("LDAP_ALICE")).names["uid"], "alice")

    def test_through_the_settings_model_its_own_file_or_the_trusted_authorities(self):
        # SIGN-52: as the server makes its providers (services/providers.py), LDAPS and StartTLS by the address.
        import json
        import shutil
        import tempfile
        from opendmt3.server import trust
        from opendmt3.server.services import providers as pv
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data)
        for url in ("ldaps://%s:636" % OPENLDAP, "ldap://%s:389" % OPENLDAP):
            with self.subTest(url=url):
                fields = {"urls": url, "base": BASE, "directory": "ldap", "bind": "cn=svc," + BASE,
                          "bind_password": password("LDAP_SVC"), "required": json.dumps([PLAYERS]),
                          "tls_ca": os.environ["OPENDMT3_TEST_LDAP_CA"]}
                pv.add(data, "corp", "ldap", fields, environ={})
                made = {p.key: p for p in pv.load(data, environ={})}["corp"].client
                self.addCleanup(made.close)
                self.assertEqual(made.authenticate("alice", password("LDAP_ALICE")).names["uid"], "alice")
                # The run's authority as the server's trusted one instead of the provider's file.
                pv.change(data, "corp", {"tls_ca": None}, environ={})
                made = {p.key: p for p in pv.load(data, environ={})}["corp"].client
                with self.assertRaises(reach.Unreachable) as caught:
                    made.authenticate("alice", password("LDAP_ALICE"))
                self.assertEqual(caught.exception.code, "unknown_authority")
                trust.add(data, read(os.environ["OPENDMT3_TEST_LDAP_CA"]))
                made = {p.key: p for p in pv.load(data, environ={})}["corp"].client
                self.addCleanup(made.close)
                self.assertEqual(made.authenticate("alice", password("LDAP_ALICE")).names["uid"], "alice")
                for name in os.listdir(trust.folder(data)):
                    if name.endswith(".pem"):
                        os.remove(os.path.join(trust.folder(data), name))
                pv.remove(data, "corp", environ={})

    def test_without_tls_the_directory_takes_no_password(self):
        with self.assertRaises(reach.Unreachable) as caught:
            self.make("ldap://%s:389" % OPENLDAP, "off").authenticate("alice", password("LDAP_ALICE"))
        self.assertEqual(caught.exception.reason, "answer", caught.exception)


@unittest.skipUnless(LIBS and OPENLDAP_PLAIN, "needs an OpenLDAP without memberOf (tests/e2e/auth/run.sh)")
class OpenLdapPlainTest(unittest.TestCase):
    """Against the same OpenLDAP without its memberOf overlay (tests/e2e/auth/run.sh), as many installs leave it: the
    default way (auto) finds each person's groups on the groups' side, at a sign-in and in the standing check; memberOf
    alone finds none there (why it is not the default)."""

    def make(self, **settings):
        values = dict(kind="ldap", ca=read(os.environ["OPENDMT3_TEST_LDAP_CA"]), bind="cn=svc," + BASE,
                      password=password("LDAP_SVC"), required=(PLAYERS,), admins=(ADMINS,))
        values.update(settings)
        directory = d.Directory(d.Settings("ldaps://%s:636" % OPENLDAP_PLAIN, BASE, **values))
        self.addCleanup(directory.close)
        return directory

    def test_the_default_finds_the_groups_by_search(self):
        # SIGN-58 (on a real directory without the overlay)
        directory = self.make()
        self.assertEqual(directory.settings.groups, "auto")
        alice = directory.authenticate("alice", password("LDAP_ALICE"))
        self.assertEqual(sorted(d.same_dn(g) for g in alice.groups), sorted(d.same_dn(g) for g in (PLAYERS, ADMINS)))
        self.assertEqual((alice.allowed, alice.admin), (True, True))
        with self.assertRaises(d.DirectoryError) as caught:
            directory.authenticate("carol", password("LDAP_CAROL"))
        self.assertEqual(caught.exception.reason, "outside")
        carol = self.make(required=(CREW,)).authenticate("carol", password("LDAP_CAROL"))
        self.assertEqual([d.same_dn(g) for g in carol.groups], [d.same_dn(CREW)])

    def test_memberof_alone_finds_no_group_here(self):
        with self.assertRaises(d.DirectoryError) as caught:
            self.make(groups="memberof").authenticate("alice", password("LDAP_ALICE"))
        self.assertEqual(caught.exception.reason, "outside")

    def test_the_standing_check_by_search(self):
        directory = self.make()
        alice = directory.authenticate("alice", password("LDAP_ALICE"))
        carol = self.make(required=(CREW,)).authenticate("carol", password("LDAP_CAROL"))
        seen = directory.standing([alice.stable, carol.stable])
        self.assertEqual((seen[alice.stable].state, seen[alice.stable].admin), ("ok", True))
        self.assertEqual(seen[carol.stable].state, "outside")


AD_BASE = "DC=odt3,DC=test"
AD_PLAYERS, AD_ADMINS, AD_OPS = ("CN=dmt3-players,CN=Users,DC=odt3,DC=test", "CN=dmt3-admins,CN=Users,DC=odt3,DC=test",
                                 "CN=dmt3-ops,CN=Users,DC=odt3,DC=test")


@unittest.skipUnless(LIBS and AD, "needs a Samba AD DC (tests/e2e/auth/run.sh)")
class SambaAdTest(unittest.TestCase):
    """Against a real Samba 4.22 Active Directory DC (tests/e2e/auth/run.sh): its own TLS, sAMAccountName, UPN and
    DOMAIN\\name, nested groups by the chain rule, objectGUID, its reasons (disabled, expired, a new password asked) and
    the standing check while an admin changes people there."""

    def make(self, url=None, tls="verify", **settings):
        values = dict(kind="ad", tls=tls, ca=read(os.environ["OPENDMT3_TEST_AD_CA"]), bind="svc-odt3@odt3.test",
                      password=password("AD_SVC"), required=(AD_PLAYERS,), admins=(AD_ADMINS,))
        values.update(settings)
        directory = d.Directory(d.Settings(url or "ldaps://%s:636" % AD, AD_BASE, **values))
        self.addCleanup(directory.close)
        return directory

    def administrator(self):
        """The domain's administrator over LDAPS, for the tests' own changes (openDMT3 never writes to a directory)."""
        tls = ldap3.Tls(validate=ssl.CERT_REQUIRED, ca_certs_data=read(os.environ["OPENDMT3_TEST_AD_CA"]))
        connection = ldap3.Connection(ldap3.Server("ldaps://%s:636" % AD, tls=tls, get_info=ldap3.NONE),
                                      user="Administrator@odt3.test", password=password("AD_ADMIN"),
                                      authentication=ldap3.SIMPLE, auto_bind=True, raise_exceptions=True)
        self.addCleanup(connection.unbind)
        return connection

    def test_it_answers_over_ldaps_and_starttls(self):
        for url in ("ldaps://%s:636" % AD, "ldap://%s:389" % AD):
            with self.subTest(url=url):
                seen = self.make(url).describe()
                self.assertEqual(seen["root"]["defaultNamingContext"], [AD_BASE])
                self.assertGreaterEqual(seen["people"], 8)

    def test_every_sign_in_name_of_active_directory(self):
        directory = self.make()
        for name in ("alice", "alice@odt3.test", "ODT3\\alice"):
            with self.subTest(name=name):
                person = directory.authenticate(name, password("AD_ALICE"))
                self.assertEqual(person.dn, "CN=Alice Example,CN=Users,DC=odt3,DC=test")
                self.assertEqual((person.id_from, person.dj_from, person.allowed, person.admin),
                                 ("alice", "Alice Example", True, False))
                self.assertEqual(len(person.stable), 32)

    def test_an_admin_through_a_nested_group(self):
        carol = self.make().authenticate("carol", password("AD_CAROL"))
        self.assertTrue(carol.admin)
        self.assertIn(d.same_dn(AD_OPS), [d.same_dn(g) for g in carol.groups])
        self.assertIn(d.same_dn(AD_ADMINS), [d.same_dn(g) for g in carol.groups])

    def test_active_directorys_reasons(self):
        directory = self.make(required=())
        for name, secret, reason, detail in (("alice", "Not-Hers-1x", "wrong", "wrong password"),
                                             ("bob", password("AD_BOB"), "disabled", "disabled"),
                                             ("dave", password("AD_DAVE"), "disabled", "account expired"),
                                             ("erin", password("AD_ERIN"), "disabled", "must change password"),
                                             ("*)(sAMAccountName=*", password("AD_ALICE"), "wrong", "0 people")):
            with self.subTest(name=name):
                with self.assertRaises(d.DirectoryError) as caught:
                    directory.authenticate(name, secret)
                self.assertEqual(caught.exception.reason, reason, caught.exception)
                self.assertIn(detail, caught.exception.detail)

    def test_the_longest_name(self):
        person = self.make().authenticate("verylongname12345678", password("AD_LONG"))
        self.assertEqual(person.id_from, "verylongname12345678")

    def test_the_standing_check_while_an_admin_changes_people(self):
        directory = self.make()
        alice = directory.authenticate("alice", password("AD_ALICE"))
        carol = directory.authenticate("carol", password("AD_CAROL"))
        frank = directory.authenticate("frank", password("AD_FRANK"))
        gone = "00" * 16
        seen = directory.standing([alice.stable, carol.stable, frank.stable, gone])
        self.assertEqual([seen[s].state for s in (alice.stable, carol.stable, frank.stable, gone)],
                         ["ok", "ok", "ok", "gone"])
        self.assertEqual((seen[alice.stable].admin, seen[carol.stable].admin), (False, True))
        admin = self.administrator()
        # frank disabled there (userAccountControl 514: a normal account with the disabled bit).
        admin.modify(frank.dn, {"userAccountControl": [(ldap3.MODIFY_REPLACE, ["514"])]})
        # carol out of the nested group: no longer an admin; alice out of the players: outside.
        admin.modify(AD_OPS, {"member": [(ldap3.MODIFY_DELETE, [carol.dn])]})
        admin.modify(AD_PLAYERS, {"member": [(ldap3.MODIFY_DELETE, [alice.dn])]})
        self.addCleanup(admin.modify, AD_PLAYERS, {"member": [(ldap3.MODIFY_ADD, [alice.dn])]})
        self.addCleanup(admin.modify, AD_OPS, {"member": [(ldap3.MODIFY_ADD, [carol.dn])]})
        seen = directory.standing([alice.stable, carol.stable, frank.stable])
        self.assertEqual(seen[frank.stable].state, "disabled")
        self.assertEqual((seen[carol.stable].state, seen[carol.stable].admin), ("ok", False))
        self.assertEqual(seen[alice.stable].state, "outside")
        # frank removed from the directory: gone.
        admin.delete(frank.dn)
        self.assertEqual(directory.standing([frank.stable])[frank.stable].state, "gone")

    def test_through_the_settings_model_the_domains_own_file_or_the_trusted_authorities(self):
        # SIGN-57: Samba's own authority (the domain's internal CA), as the server makes its providers: LDAPS and
        # StartTLS by the address, its file first, then the server's trusted authorities in its place.
        import json
        import shutil
        import tempfile
        from opendmt3.server import trust
        from opendmt3.server.services import providers as pv
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data)
        for url in ("ldaps://%s:636" % AD, "ldap://%s:389" % AD):
            with self.subTest(url=url):
                fields = {"urls": url, "base": AD_BASE, "directory": "ad", "bind": "svc-odt3@odt3.test",
                          "bind_password": password("AD_SVC"), "required": json.dumps([AD_PLAYERS]),
                          "admins": json.dumps([AD_ADMINS]), "tls_ca": os.environ["OPENDMT3_TEST_AD_CA"]}
                pv.add(data, "corp-ad", "ldap", fields, environ={})
                made = {p.key: p for p in pv.load(data, environ={})}["corp-ad"].client
                self.addCleanup(made.close)
                self.assertEqual(made.authenticate("ODT3\\alice", password("AD_ALICE")).dn,
                                 "CN=Alice Example,CN=Users,DC=odt3,DC=test")
                pv.change(data, "corp-ad", {"tls_ca": None}, environ={})
                made = {p.key: p for p in pv.load(data, environ={})}["corp-ad"].client
                with self.assertRaises(reach.Unreachable) as caught:
                    made.authenticate("alice", password("AD_ALICE"))
                self.assertEqual(caught.exception.code, "unknown_authority")
                trust.add(data, read(os.environ["OPENDMT3_TEST_AD_CA"]))
                made = {p.key: p for p in pv.load(data, environ={})}["corp-ad"].client
                self.addCleanup(made.close)
                self.assertTrue(made.authenticate("alice@odt3.test", password("AD_ALICE")).allowed)
                for name in os.listdir(trust.folder(data)):
                    if name.endswith(".pem"):
                        os.remove(os.path.join(trust.folder(data), name))
                pv.remove(data, "corp-ad", environ={})

    def test_tls_that_does_not_check_out_and_no_tls_are_refused(self):
        for directory, code in ((self.make("ldaps://dc-other.odt3.test:636"), "name_mismatch"),
                                (self.make(ca=None), "unknown_authority")):
            with self.assertRaises(reach.Unreachable) as caught:
                directory.authenticate("alice", password("AD_ALICE"))
            self.assertEqual((caught.exception.reason, caught.exception.code), ("tls", code), caught.exception)
        # Samba takes no simple bind without TLS (strongerAuthRequired): the service account's own sign-in fails.
        with self.assertRaises(reach.Unreachable) as caught:
            self.make("ldap://%s:389" % AD, "off").authenticate("alice", password("AD_ALICE"))
        self.assertEqual(caught.exception.reason, "answer")
        self.assertIn("strongerAuthRequired", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
