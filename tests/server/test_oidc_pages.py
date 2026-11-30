"""Tests for signing in through an OpenID Connect provider in the browser (web/oidc_pages.py): the start and the
provider's answer, a first sign-in's page, linking from a signed-in account, an invitation, the provider's refusals
and back-channel logout, and what the requests log keeps of these addresses.

The provider is made up (FakeProvider: it answers as services/oidc.Provider's begin, finish, check_logout and
end_session_url do, the checks of its tokens being tests/server/test_oidc.py's); a real Keycloak is tests/e2e/auth's.
"""

import urllib.parse
import unittest
from unittest import mock

from tests.server.test_web import WEB, WebBase

try:
    from opendmt3.server.services import oidc
    from tests.server.test_signin import configured
    LIBS = True
except ImportError:
    LIBS = False


class FakeProvider:
    """An OpenID Connect provider as the pages use one. Its people are the codes it hands back: code "alice" signs in
    the subject "sub-alice" with the user name alice, in the groups the test gives."""

    def __init__(self):
        self.groups, self.sids, self.unreachable = ["dmt3-players"], {}, False
        # The people it gives no offline token (Keycloak without their offline_access role): a code asked with it is
        # refused (not_allowed), one asked without it goes through; and each begin's offline_access.
        self.no_offline, self.asked = set(), []

    def begin(self, redirect_uri, offline=True):
        state = "state-%d-%d" % (len(self.sids), len(self.asked))
        self.redirect_uri = redirect_uri
        self.asked.append(offline)
        return ("https://sso.example.test/auth?state=" + state,
                {"state": state, "nonce": "n", "verifier": "v", "redirect_uri": redirect_uri, "at": 0,
                 "offline": offline})

    def finish(self, answer, pending):
        if answer.get("state") != pending["state"]:
            raise oidc.SignInError("state", "the answer is not for this sign-in")
        if answer.get("error"):
            raise oidc.SignInError("refused", code=answer["error"])
        name = answer["code"]
        if name in self.no_offline and pending.get("offline"):
            raise oidc.SignInError("offline", "no offline token for this person", code="not_allowed")
        sid = "sid-%s-%d" % (name, len(self.sids))
        self.sids[sid] = name
        claims = {"sub": "sub-" + name, "preferred_username": name, "name": name.title() + " Example"}
        return oidc.SignedIn("sub-" + name, claims, list(self.groups), sid, "refresh-" + name, "id-token")

    def check_logout(self, raw):
        kind, _, value = raw.partition(":")
        if kind not in ("sid", "sub"):
            raise oidc.LogoutError("not a logout token")
        return oidc.LoggedOut(value if kind == "sub" else None, value if kind == "sid" else None, "jti")

    def end_session_url(self, after, id_token=None):
        return "https://sso.example.test/logout?" + urllib.parse.urlencode({"post_logout_redirect_uri": after})


@unittest.skipUnless(WEB and LIBS, "needs the web libraries, PyJWT and cryptography")
class OidcPagesTest(WebBase):
    def setUp(self):
        super().setUp()
        self.provider = FakeProvider()
        self.providers = [configured(client=self.provider, required=["dmt3-players"])]
        patch = mock.patch("opendmt3.server.web.outside.configured", lambda site: self.providers)
        patch.start()
        self.addCleanup(patch.stop)

    def through(self, code="alice", start="/signin/oidc/keycloak?next=/rankings", client=None):
        """A sign-in at the provider: the start, then the provider's answer with `code`, as a browser follows them."""
        client = client or self.client
        r = client.get(start, follow_redirects=False)
        self.assertEqual(r.status_code, 302, r.text[:200])
        state = urllib.parse.parse_qs(urllib.parse.urlparse(r.headers["location"]).query)["state"][0]
        return client.get("/signin/oidc/keycloak/back?" + urllib.parse.urlencode({"state": state, "code": code}),
                          follow_redirects=False)

    def first(self, login_id=None, dj_name=None):
        """The first sign-in page, then its form as the person sends it (the ID and DJ name kept or changed)."""
        page = self.client.get("/signin/first")
        self.assertEqual(page.status_code, 200, page.text[:200])
        t = page.text.split('name="t" value="', 1)[1].split('"', 1)[0]
        made = page.text.split('name="login_id" value="', 1)[1].split('"', 1)[0]
        return made, self.client.post("/signin/first", data={"t": t, "login_id": login_id or made,
                                                              "dj_name": dj_name or "DJ ALI"}, follow_redirects=False)

    def signed_in_as(self, client=None):
        page = (client or self.client).get("/account", follow_redirects=False)
        return page.status_code == 200

    def test_a_first_sign_in_asks_for_the_id_and_dj_name_then_signs_in(self):
        # SIGN-22
        r = self.through()
        self.assertEqual((r.status_code, r.headers["location"]), (303, "/signin/first"))
        # The provider's address back is this site's own.
        self.assertEqual(self.provider.redirect_uri, "http://testserver/signin/oidc/keycloak/back")
        made, r = self.first()
        self.assertEqual(made, "ALICE")
        self.assertEqual((r.status_code, r.headers["location"]), (303, "/rankings"))
        self.assertTrue(self.signed_in_as())
        # The offline token is kept sealed for the standing check, never as it came.
        from opendmt3.server import db
        connection = db.connect(self.site.db_path)
        try:
            kept = connection.execute("SELECT refresh FROM sign_in_identities").fetchone()[0]
        finally:
            connection.close()
        self.assertTrue(kept.startswith("s1.") and "refresh-alice" not in kept)
        # The next sign-in goes straight in; the first sign-in's cookie worked once.
        other = self.local
        self.assertEqual(self.through(client=other).headers["location"], "/rankings")
        self.assertEqual(self.client.post("/signin/first", data={"t": "x"}).status_code, 400)

    def test_a_person_the_provider_gives_no_offline_token_signs_in_without_one(self):
        # SIGN-59: Keycloak without the person's offline_access role refuses the code asked with it (not_allowed): the
        # same sign-in goes again without asking it, their first page then, and no refresh token is kept.
        self.provider.no_offline.add("alice")
        r = self.through()
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["location"].startswith("https://sso.example.test/auth?state="))
        self.assertEqual(self.provider.asked, [True, False])
        # The new sign-in's own values in the cookie, not the spent ones taken away.
        state = urllib.parse.parse_qs(urllib.parse.urlparse(r.headers["location"]).query)["state"][0]
        r = self.client.get("/signin/oidc/keycloak/back?" + urllib.parse.urlencode({"state": state, "code": "alice"}),
                            follow_redirects=False)
        self.assertEqual((r.status_code, r.headers["location"]), (303, "/signin/first"))
        made, r = self.first()
        self.assertEqual((made, r.status_code, r.headers["location"]), ("ALICE", 303, "/rankings"))
        self.assertTrue(self.signed_in_as())
        from opendmt3.server import db
        connection = db.connect(self.site.db_path)
        try:
            self.assertIsNone(connection.execute("SELECT refresh FROM sign_in_identities").fetchone()[0])
        finally:
            connection.close()

    def test_an_answer_for_another_sign_in_or_used_twice_signs_nobody_in(self):
        r = self.client.get("/signin/oidc/keycloak", follow_redirects=False)
        self.assertEqual(r.status_code, 302)
        r = self.client.get("/signin/oidc/keycloak/back?state=made-up&code=alice", follow_redirects=False)
        self.assertEqual(r.status_code, 400)
        self.assertFalse(self.signed_in_as())
        # No cookie at all: the same answer.
        self.client.cookies.clear()
        self.assertEqual(self.client.get("/signin/oidc/keycloak/back?state=state-0&code=alice").status_code, 400)

    def test_the_provider_refusing_and_the_groups_are_said(self):
        r = self.client.get("/signin/oidc/keycloak", follow_redirects=False)
        state = urllib.parse.parse_qs(urllib.parse.urlparse(r.headers["location"]).query)["state"][0]
        r = self.client.get("/signin/oidc/keycloak/back?state=%s&error=access_denied" % state)
        self.assertEqual(r.status_code, 400)
        self.assertIn("Keycloak did not sign you in.", r.text)
        self.provider.groups = []
        r = self.through()
        self.assertEqual(r.status_code, 403)
        self.assertIn("Keycloak has you in none of the groups this server takes", r.text)

    def test_a_provider_that_serves_another_door_has_no_way_in_here(self):
        self.providers[0] = self.providers[0]._replace(doors={"site": False, "admin": True, "launcher": True})
        self.assertEqual(self.client.get("/signin/oidc/keycloak", follow_redirects=False).headers["location"],
                         "/signin")
        self.assertNotIn("/signin/oidc/keycloak", self.client.get("/signin").text)

    def test_the_sign_in_page_has_a_key_per_provider(self):
        page = self.client.get("/signin?next=/songs").text
        self.assertIn('href="/signin/oidc/keycloak?next=/songs">Sign in with Keycloak</a>', page)

    def test_a_back_channel_logout_ends_the_sign_ins_made_through_that_session(self):
        # SIGN-23
        self.through()
        self.first()
        self.assertTrue(self.signed_in_as())
        sid = next(iter(self.provider.sids))
        self.assertEqual(self.client.post("/signin/oidc/keycloak/logout", data={"logout_token": "bad"}).status_code,
                         400)
        r = self.client.post("/signin/oidc/keycloak/logout", data={"logout_token": "sid:" + sid})
        self.assertEqual((r.status_code, r.headers["cache-control"]), (200, "no-store"))
        self.assertFalse(self.signed_in_as())
        # Signed in again (a new session there); a logout naming the person alone ends every site sign-in of theirs.
        self.through()
        self.assertTrue(self.signed_in_as())
        self.client.post("/signin/oidc/keycloak/logout", data={"logout_token": "sub:sub-alice"})
        self.assertFalse(self.signed_in_as())

    def test_linking_works_only_for_the_account_still_signed_in(self):
        self.make()
        self.sign_in(self.client)
        token = self.client.get("/account").text.split('name="csrf" value="', 1)[1].split('"', 1)[0]
        r = self.client.post("/signin/oidc/keycloak/link", data={"csrf": token}, follow_redirects=False)
        self.assertEqual(r.status_code, 302)
        state = urllib.parse.parse_qs(urllib.parse.urlparse(r.headers["location"]).query)["state"][0]
        r = self.client.get("/signin/oidc/keycloak/back?state=%s&code=alice" % state, follow_redirects=False)
        self.assertEqual((r.status_code, r.headers["location"]), (303, "/account"))
        from opendmt3.server import db
        from opendmt3.server.services import identities
        connection = db.connect(self.site.db_path)
        try:
            found = identities.Identities(connection).find("keycloak", "sub-alice")
            nova = connection.execute("SELECT id FROM accounts WHERE login_id = 'NOVA'").fetchone()[0]
        finally:
            connection.close()
        self.assertEqual(found.account_id, nova)
        # The provider's sign-in now opens NOVA.
        self.client.cookies.clear()
        self.assertEqual(self.through().headers["location"], "/rankings")
        # A link started, then the browser signed out: the answer links nothing.
        self.make("RIO", dj="RIO")
        self.sign_in(self.client, "RIO")
        token = self.client.get("/account").text.split('name="csrf" value="', 1)[1].split('"', 1)[0]
        r = self.client.post("/signin/oidc/keycloak/link", data={"csrf": token}, follow_redirects=False)
        state = urllib.parse.parse_qs(urllib.parse.urlparse(r.headers["location"]).query)["state"][0]
        self.client.cookies.delete("opendmt3")
        r = self.client.get("/signin/oidc/keycloak/back?state=%s&code=bob" % state)
        self.assertEqual(r.status_code, 403)

    def test_an_invitation_lets_a_person_in_where_the_provider_makes_no_accounts(self):
        from opendmt3.server import db
        from opendmt3.server.services import invitations
        self.providers[0] = configured(client=self.provider, provisioning="invitation")
        self.assertEqual(self.through().status_code, 403)
        connection = db.connect(self.site.db_path)
        try:
            _, token = invitations.Invitations(connection).make("BOSS")
        finally:
            connection.close()
        r = self.through(start="/signin/oidc/keycloak?invite=" + token)
        self.assertEqual(r.headers["location"], "/signin/first")
        made, r = self.first()
        self.assertEqual(r.status_code, 303)

    def test_signing_out_goes_on_to_the_provider_when_it_signs_out_there_too(self):
        self.providers[0] = configured(client=self.provider, signout=True)
        self.through()
        self.first()
        token = self.client.get("/account").text.split('name="csrf" value="', 1)[1].split('"', 1)[0]
        r = self.client.post("/signout", data={"csrf": token}, follow_redirects=False)
        self.assertTrue(r.headers["location"].startswith("https://sso.example.test/logout?"), r.headers["location"])
        self.assertFalse(self.signed_in_as())


class KeptPathTest(unittest.TestCase):
    def test_codes_states_and_invitations_never_reach_the_requests_log(self):
        from opendmt3.server.services import requestlog
        self.assertEqual(requestlog.kept_path("/signin/oidc/kc/back?state=s&code=c"), "/signin/oidc/kc/back?...")
        self.assertEqual(requestlog.kept_path("/invite/0123456789ab_secret"), "/invite/...")
        self.assertEqual(requestlog.kept_path("/code?user_code=BCDF-GHJK"), "/code?...")
        self.assertEqual(requestlog.kept_path("/songs?q=x"), "/songs?q=x")



if __name__ == "__main__":
    unittest.main()
