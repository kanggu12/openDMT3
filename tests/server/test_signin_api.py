"""Tests for the admin's sign-in calls (web/api_signin.py, signin_tab.py): providers added, changed, ordered and taken
out through the settings' files, a secret never given back, what the deployment gives fixed; a directory person tried
and the standing check run now with made-up providers; invitations made, opened and taken back.
"""

import json
import os
import unittest
from unittest import mock

from tests.server.test_api import ApiBase
from tests.server.test_web import WEB

try:
    from tests.server.test_signin import FakeDirectory, FakeStanding, configured
    LIBS = True
except ImportError:
    LIBS = False

BASE = "/api/v1/server/sign_in"


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class ProvidersCallsTest(ApiBase):
    def setUp(self):
        super().setUp()
        self.make("BOSS", dj="BOSS", admin=True)
        self.admin = self.token("BOSS")

    def add(self, key="corp-ad", kind="ldap", **fields):
        return self.call("POST", BASE + "/providers", self.admin, json={"key": key, "kind": kind, "fields": fields})

    def test_a_provider_added_changed_ordered_and_taken_out(self):
        # SIGN-26
        r = self.add(base="dc=odt3,dc=test")
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual((r.json()["state"], r.json()["missing"]), ("missing", ["urls"]))
        r = self.call("PATCH", BASE + "/providers/corp-ad", self.admin,
                      json={"fields": {"urls": "ldaps://dc1.odt3.test", "bind_password": "Made-Up-Secret-1"}})
        self.assertEqual(r.status_code, 200, r.text)
        password = next(f for f in r.json()["fields"] if f["key"] == "signin.corp-ad.bind_password")
        self.assertEqual(password.get("set"), True)
        self.assertNotIn("Made-Up-Secret-1", r.text)
        self.assertNotIn("Made-Up-Secret-1", self.call("GET", BASE, self.admin).text)
        # The secret is in the owner's secrets file alone; the change log names the fields, never a value.
        with open(os.path.join(self.tmp, "secrets.json")) as f:
            self.assertIn("Made-Up-Secret-1", f.read())
        with open(os.path.join(self.tmp, "settings.json")) as f:
            self.assertNotIn("Made-Up-Secret-1", f.read())
        self.assertIn("changed the settings signin.corp-ad.bind_password, signin.corp-ad.urls", self.changes())
        self.assertFalse(any("Made-Up-Secret-1" in line for line in self.changes()))
        # A second one, then the order.
        self.assertEqual(self.add("keycloak", "oidc", issuer="https://sso.example.test/realms/odt3",
                                  client_id="opendmt3").status_code, 201)
        keys = lambda: [p["key"] for p in self.call("GET", BASE, self.admin).json()["providers"]]
        self.assertEqual(keys(), ["corp-ad", "keycloak"])
        self.refused(self.call("PATCH", BASE, self.admin, json={"order": ["keycloak"]}), 400, "refused")
        self.assertEqual(self.call("PATCH", BASE, self.admin, json={"order": ["keycloak", "corp-ad"]})
                         .status_code, 200)
        self.assertEqual(keys(), ["keycloak", "corp-ad"])
        # Its addresses are this site's own.
        provider = self.call("GET", BASE + "/providers/keycloak", self.admin).json()
        self.assertEqual(provider["addresses"], {"back": "http://testserver/signin/oidc/keycloak/back",
                                                 "logout": "http://testserver/signin/oidc/keycloak/logout"})
        self.assertEqual(self.call("DELETE", BASE + "/providers/keycloak", self.admin).json(), {"removed": "keycloak"})
        self.assertEqual(keys(), ["corp-ad"])
        self.refused(self.call("GET", BASE + "/providers/keycloak", self.admin), 404, "unknown_provider")
        self.assertIn("removed the sign-in provider keycloak", self.changes())

    def test_what_a_provider_refuses_and_what_the_deployment_gives(self):
        self.refused(self.add("Bad Key"), 400, "refused")
        self.refused(self.add("x", "saml"), 400, "refused")
        self.refused(self.add(issuer="https://sso.example.test"), 400, "refused")
        self.refused(self.call("POST", BASE + "/providers", self.admin, json={"key": "x", "kind": "ldap",
                                                                            "fields": []}), 400, "bad_request")
        with mock.patch.dict(os.environ, {"OPENDMT3_SIGNIN_PROVIDERS": "corp-ad",
                                          "OPENDMT3_SIGNIN_CORP_AD_KIND": "ldap",
                                          "OPENDMT3_SIGNIN_CORP_AD_BASE": "dc=odt3,dc=test"}):
            self.refused(self.add("other"), 409, "fixed")
            self.refused(self.call("PATCH", BASE + "/providers/corp-ad", self.admin,
                                   json={"fields": {"base": "dc=other"}}), 409, "fixed")
            self.assertEqual(self.call("GET", BASE, self.admin).json()["fixed_by"], "OPENDMT3_SIGNIN_PROVIDERS")

    def test_an_invitation_made_opened_and_taken_back(self):
        # SIGN-27
        self.refused(self.call("POST", "/api/v1/server/invitations", self.admin, json={"login_id": "NOBODY"}), 404,
                     "unknown_player")
        r = self.call("POST", "/api/v1/server/invitations", self.admin, json={"note": "for alice"})
        self.assertEqual(r.status_code, 201, r.text)
        made = r.json()
        self.assertTrue(made["link"].startswith("http://testserver/invite/") and made["svg"].startswith("<svg"))
        page = self.client.get(made["link"][len("http://testserver"):])
        self.assertEqual(page.status_code, 200)
        self.assertIn("for alice", page.text)
        listed = self.call("GET", "/api/v1/server/invitations", self.admin).json()["invitations"]
        self.assertEqual([i["id"] for i in listed], [made["id"]])
        # The secret is in the link alone: the list never has it. The link is /invite/<id>_<secret>, the secret
        # everything after the id's underscore (it may hold underscores of its own: a piece of it could be anything).
        self.assertNotIn(made["link"].rsplit("/", 1)[1].split("_", 1)[1], json.dumps(listed))
        self.assertEqual(self.call("DELETE", "/api/v1/server/invitations/" + made["id"], self.admin).status_code, 200)
        self.refused(self.call("DELETE", "/api/v1/server/invitations/" + made["id"], self.admin), 404,
                     "unknown_invitation")
        self.assertEqual(self.client.get(made["link"][len("http://testserver"):]).status_code, 404)


@unittest.skipUnless(WEB and LIBS, "needs the web libraries, ldap3, PyJWT and cryptography")
class MadeUpProvidersTest(ApiBase):
    def setUp(self):
        super().setUp()
        self.make("BOSS", dj="BOSS", admin=True)
        self.admin = self.token("BOSS")
        self.ad = FakeDirectory({"alice": ("Dir-Pass-1", "a1" * 16, False)})
        self.providers = [configured("corp-ad", "ldap", self.ad, id_from=None, dj_from=None)]
        patch = mock.patch("opendmt3.server.web.outside.configured", lambda site: self.providers)
        patch.start()
        self.addCleanup(patch.stop)

    def test_a_directory_person_tried_makes_nothing(self):
        r = self.call("POST", BASE + "/providers/corp-ad/test_person", self.admin,
                      json={"name": "alice", "password": "Dir-Pass-1"})
        self.assertEqual(r.status_code, 200, r.text)
        person = r.json()["person"]
        self.assertEqual((person["login_id"], person["allowed"], person["linked_to"]), ("ALICE", True, None))
        self.assertIsNone(self.site.accounts().by_login("ALICE"))
        wrong = self.call("POST", BASE + "/providers/corp-ad/test_person", self.admin,
                          json={"name": "alice", "password": "Wrong-1"}).json()
        self.assertEqual((wrong["ok"], wrong["error"]), (False, "wrong"))
        self.refused(self.call("POST", BASE + "/providers/nobody/test_person", self.admin,
                               json={"name": "a", "password": "b"}), 404, "unknown_provider")

    def test_the_standing_check_now(self):
        fake = FakeStanding()
        self.providers[0] = configured("corp-ad", "ldap", fake, standing="check")
        from opendmt3.server.services import identities
        store = self.site.accounts()
        try:
            made = store.create_outside("ALICE", "Alice", "corp-ad")
            identities.Identities(store.db).link(made["id"], "corp-ad", "a1" * 16)
        finally:
            store.db.close()
        ran = self.call("POST", BASE + "/providers/corp-ad/check", self.admin).json()
        self.assertEqual((ran["blocked"], ran["ok"]), (1, 0))
        self.assertEqual(self.site.accounts().by_login("ALICE")["blocked_by"], "corp-ad")
        # The server's own runs: none before the provider's minutes pass, then one, then none until they pass again.
        from opendmt3.server.web import outside
        now = [1000.0]
        runner = outside.StandingRunner(self.site, clock=lambda: now[0])
        fake.states["a1" * 16] = ("ok", False, "CN=Alice,DC=odt3,DC=test", "alice")
        runner.run_due()
        self.assertEqual(self.site.accounts().by_login("ALICE")["blocked_by"], "corp-ad")
        now[0] += 60 * 60
        runner.run_due()
        self.assertIsNone(self.site.accounts().by_login("ALICE")["blocked_by"])
        fake.states["a1" * 16] = ("disabled", None, None, None)
        now[0] += 60
        runner.run_due()
        self.assertIsNone(self.site.accounts().by_login("ALICE")["blocked_by"])


    def test_ways_in_linked_by_their_owner_and_by_an_admin(self):
        # SIGN-28
        self.make()
        nova = self.token()
        r = self.call("POST", "/api/v1/me/identities", nova, json={"provider": "corp-ad", "name": "alice",
                                                                    "password": "Wrong-1"})
        self.refused(r, 401, "wrong_sign_in")
        r = self.call("POST", "/api/v1/me/identities", nova, json={"provider": "corp-ad", "name": "alice",
                                                                    "password": "Dir-Pass-1"})
        self.assertEqual(r.status_code, 200, r.text)
        ways = r.json()
        self.assertEqual((ways["password"], [i["provider"] for i in ways["identities"]]), (True, ["corp-ad"]))
        self.assertNotIn("subject", ways["identities"][0])
        # A person is linked once.
        self.make("RIO", dj="RIO")
        self.refused(self.call("POST", "/api/v1/me/identities", self.token("RIO"),
                               json={"provider": "corp-ad", "name": "alice", "password": "Dir-Pass-1"}), 409, "linked")
        # The admin sees its subject; NOVA has her own password, so the link may go.
        seen = self.call("GET", "/api/v1/players/NOVA/identities", self.admin).json()
        self.assertEqual(seen["identities"][0]["subject"], "a1" * 16)
        way = ways["identities"][0]["id"]
        self.assertEqual(self.call("DELETE", "/api/v1/me/identities/%d" % way, nova).json()["identities"], [])
        self.refused(self.call("DELETE", "/api/v1/me/identities/%d" % way, nova), 404, "unknown_identity")
        # An account a provider made keeps its last way in.
        store = self.site.accounts()
        try:
            made = store.create_outside("CAROL", "Carol", "corp-ad", held=True)
            from opendmt3.server.services import identities
            only = identities.Identities(store.db).link(made["id"], "corp-ad", "b2" * 16).id
        finally:
            store.db.close()
        self.refused(self.call("DELETE", "/api/v1/players/CAROL/identities/%d" % only, self.admin), 409,
                     "last_way_in")
        # Held: let in once.
        self.assertTrue(self.call("GET", "/api/v1/players/CAROL", self.admin).json()["disabled"])
        self.assertEqual(self.call("POST", "/api/v1/players/CAROL/let_in", self.admin).json()["held"], False)
        self.refused(self.call("POST", "/api/v1/players/CAROL/let_in", self.admin), 409, "not_held")

    def test_the_home_provider_and_where_the_admin_right_comes_from(self):
        self.make()
        r = self.call("POST", "/api/v1/players/NOVA/admin_from", self.admin, json={"provider": "corp-ad"})
        self.assertEqual(r.json()["admin_from"], "corp-ad")
        self.refused(self.call("POST", "/api/v1/players/NOVA/home_provider", self.admin, json={"provider": "x"}),
                     404, "unknown_provider")
        self.assertEqual(self.call("POST", "/api/v1/players/NOVA/home_provider", self.admin,
                                   json={"provider": "corp-ad"}).json()["home_provider"], "corp-ad")
        # Giving the right on the admin pages makes it theirs.
        self.call("POST", "/api/v1/players/NOVA/admin", self.admin)
        self.assertIsNone(self.call("GET", "/api/v1/players/NOVA", self.admin).json()["admin_from"])
        self.assertIn("made the admin rights of NOVA follow corp-ad", self.changes())
        self.assertIn("made corp-ad the home provider of NOVA", self.changes())


if __name__ == "__main__":
    unittest.main()
