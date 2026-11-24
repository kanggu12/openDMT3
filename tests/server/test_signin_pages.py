"""Tests for the admin site's Sign-in pages and the ways in (web/signin_pages.py and its templates): the tab shows the
ways in as tiles beside the players' sign-in page as it will look; a provider's page shows its settings as sentences,
each row's Change opening its few fields (a secret kept until one is typed, groups as chips), the doors as switches
acting at once; a new provider is added in steps (its connection tried before going on); invitations are made, given
a new link and revoked; a player's and one's own ways in are a compact list.
"""

import json
import os
import re
import unittest
from unittest import mock

from tests.server.test_site_features import SiteBase
from tests.server.test_web import WEB

try:
    from tests.server.test_signin import FakeDirectory, configured
    LIBS = True
except ImportError:
    LIBS = False


def csrf(page):
    return re.search(r'name="csrf" value="([^"]*)"', page).group(1)


def kept(tmp):
    """What the data folder's settings file keeps."""
    with open(os.path.join(tmp, "settings.json")) as f:
        return json.load(f)


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class SignInTabTest(SiteBase):
    def setUp(self):
        super().setUp()
        self.admin()
        from opendmt3.server.services import providers
        providers.add(self.tmp, "corp-ad", "ldap", {"name": "Corp AD", "urls": "ldaps://dc1.odt3.test", "base":
                                                    "dc=odt3,dc=test", "enabled": True, "site": True})

    def test_the_tab_shows_the_ways_in_as_tiles_beside_the_sign_in_page(self):
        # SIGN-34
        page = self.client.get("/admin/sign_in").text
        self.assertIn('href="/admin/sign_in" class="on"', page)
        # A tile each: this server's accounts, the directory (its lamp, its kind, its doors), and the way to add one.
        self.assertIn('<a class="way-tile" href="/admin/players">', page)
        self.assertIn('<a class="way-tile" href="/admin/sign_in/corp-ad">', page)
        self.assertIn('<a class="way-tile add" href="/admin/sign_in/new">', page)
        self.assertIn('<span class="lampchip net on">In use</span>', page)
        # The players' sign-in page as it will look, and what its form takes.
        self.assertIn('class="preview-door"', page)
        self.assertIn("Its form takes this server&#39;s IDs and the names of Corp AD", page)
        # No field on the tab but the invitation's, folded.
        self.assertEqual(len(re.findall(r"<input(?![^>]*type=\"hidden\")", page.split('id="invitations"')[0])), 2)

    def test_a_row_changed_in_place_keeps_its_own_fields(self):
        page = self.client.get("/admin/sign_in/corp-ad").text
        # At first sight facts, not fields: the settings read as sentences.
        self.assertIn("ldaps://dc1.odt3.test</b>", page)
        self.assertNotIn('name="urls"', page)
        page = self.client.get("/admin/sign_in/corp-ad?open=connection").text
        self.assertIn('name="urls"', page)
        self.assertNotIn('name="names"', page)
        r = self.client.post("/admin/sign_in/corp-ad", data={
            "csrf": csrf(page), "action": "save", "row": "connection",
            "urls": "ldaps://dc1.odt3.test\nldaps://dc2.odt3.test",
            "tls": "ldaps", "bind": "svc@odt3.test", "bind_password": "Made-Up-Secret-3"})
        self.assertIn("Kept. It takes effect now.", r.text)
        self.assertEqual(kept(self.tmp)["signin.corp-ad.urls"], "ldaps://dc1.odt3.test ldaps://dc2.odt3.test")
        self.assertNotIn("Made-Up-Secret-3", r.text)
        # The secret stays as it is when its box is left empty.
        self.client.post("/admin/sign_in/corp-ad", data={"csrf": csrf(r.text), "action": "save", "row": "connection",
                                                         "urls": "ldaps://dc1.odt3.test", "tls": "ldaps", "bind": "",
                                                         "bind_password": ""})
        with open(os.path.join(self.tmp, "secrets.json")) as f:
            self.assertEqual(json.load(f)["signin.corp-ad.bind_password"], "Made-Up-Secret-3")
        # More's rows show their defaults as facts, said so.
        page = self.client.get("/admin/sign_in/corp-ad").text
        self.assertIn("objectGUID</b><span class=\"default-mark\">default</span>", page)

    def test_groups_as_chips_new_people_as_a_choice_and_doors_as_switches(self):
        page = self.client.get("/admin/sign_in/corp-ad?open=who").text
        r = self.client.post("/admin/sign_in/corp-ad", data={
            "csrf": csrf(page), "action": "save", "row": "who", "add_required": "CN=Arcade,OU=Groups,DC=odt3,DC=test",
            "add_admins": ""})
        self.assertEqual(json.loads(kept(self.tmp)["signin.corp-ad.required"]), ["CN=Arcade,OU=Groups,DC=odt3,DC=test"])
        self.assertIn('<li class="group-chip" title="CN=Arcade,OU=Groups,DC=odt3,DC=test">Arcade</li>', r.text)
        # A chip unticked is left out.
        self.client.post("/admin/sign_in/corp-ad", data={"csrf": csrf(r.text), "action": "save", "row": "who"})
        self.assertNotIn("signin.corp-ad.required", kept(self.tmp))
        page = self.client.get("/admin/sign_in/corp-ad?open=new").text
        self.client.post("/admin/sign_in/corp-ad", data={"csrf": csrf(page), "action": "save", "row": "new",
                                                         "provisioning": "first", "held": "on"})
        self.assertEqual(kept(self.tmp)["signin.corp-ad.provisioning"], "held")
        r = self.client.post("/admin/sign_in/corp-ad", data={"csrf": csrf(page), "action": "toggle",
                                                             "field": "launcher"})
        self.assertIn("Launcher: off.", r.text)
        self.assertIs(kept(self.tmp)["signin.corp-ad.launcher"], False)

    def test_a_new_provider_in_steps_its_connection_tried_before_going_on(self):
        # SIGN-36
        from opendmt3.server.web import signin_tab
        answers = iter([{"ok": False, "error": "network", "reason": "made-up: timed out"},
                        {"ok": True, "ms": 12, "said": {"issuer": "x", "keys": [1, 2], "algorithms": ["RS256"]}}])
        with mock.patch.object(signin_tab, "test_draft", lambda site, kind, fields: next(answers)):
            def step(**data):
                page = self.client.get("/admin/sign_in/new").text
                return self.client.post("/admin/sign_in/new", data=dict(data, csrf=csrf(page)), follow_redirects=False)
            self.assertIn("What do your people sign in with?", self.client.get("/admin/sign_in/new").text)
            self.assertIn("Pick one of the two.", step(move="next").text)
            self.assertIn("Where is the provider?", step(move="next", kind="oidc").text)
            failed = step(move="next", issuer="https://sso.example.test/realms/arcade", client_id="opendmt3")
            self.assertIn("made-up: timed out", failed.text)
            self.assertIn("Where is the provider?", failed.text)
            again = step(move="next", issuer="https://sso.example.test/realms/arcade", client_id="opendmt3")
            self.assertIn("Who may sign in, and where?", again.text)
            done = step(move="next", name="Arcade SSO", provisioning="first", site="on")
            self.assertIn("Add Arcade SSO?", done.text)
            self.assertIn("/signin/oidc/arcade-sso/back", done.text)
            r = step(move="next")
        self.assertEqual(r.headers["location"], "/admin/sign_in/arcade-sso?added=1")
        self.assertEqual(kept(self.tmp)["signin.arcade-sso.issuer"], "https://sso.example.test/realms/arcade")
        self.assertIn("Added Arcade SSO. It is in use now.", self.client.get(r.headers["location"]).text)

    def test_a_provider_moved_up_in_the_order(self):
        from opendmt3.server.services import providers
        providers.add(self.tmp, "keycloak", "oidc", {"issuer": "https://sso.example.test/realms/arcade",
                                                     "client_id": "opendmt3"})
        page = self.client.get("/admin/sign_in/keycloak").text
        self.assertIn("2 of 2 in order", page)
        r = self.client.post("/admin/sign_in/keycloak", data={"csrf": csrf(page), "action": "up"})
        self.assertIn("1 of 2 in order", r.text)
        self.assertEqual(kept(self.tmp)["signin.providers"], "keycloak corp-ad")

    def test_invitations_made_given_a_new_link_and_revoked_on_the_tab(self):
        page = self.client.get("/admin/sign_in").text
        page = self.client.post("/admin/sign_in", data={"csrf": csrf(page), "action": "invite",
                                                        "note": "for alice"}).text
        link = re.search(r'<code id="made-link">(http://testserver/invite/[^<]+)</code>', page).group(1)
        invitation = re.search(r'name="action" value="relink"><input type="hidden" name="id" value="([0-9a-f]{12})"',
                               page).group(1)
        self.assertNotIn(link, self.client.get("/admin/sign_in").text)
        page = self.client.post("/admin/sign_in", data={"csrf": csrf(page), "action": "relink", "id": invitation}).text
        fresh = re.search(r'<code id="made-link">(http://testserver/invite/[^<]+)</code>', page).group(1)
        self.assertNotEqual(fresh, link)
        self.assertEqual(self.client.get(link[len("http://testserver"):]).status_code, 404)
        page = self.client.post("/admin/sign_in", data={"csrf": csrf(page), "action": "revoke", "id": invitation}).text
        self.assertIn("The invitation is taken back.", page)
        self.assertEqual(self.client.get(fresh[len("http://testserver"):]).status_code, 404)

    def test_a_players_ways_in_and_let_in(self):
        store = self.site.accounts()
        try:
            store.create_outside("CAROL", "Carol", "corp-ad", held=True)
        finally:
            store.db.close()
        page = self.client.get("/admin/players/CAROL").text
        self.assertIn("Waits for an admin to let them in.", page)
        self.client.post("/admin/players/CAROL/ways", data={"csrf": csrf(page), "action": "let_in"})
        page = self.client.get("/admin/players/CAROL").text
        self.assertNotIn("Waits for an admin to let them in.", page)
        self.assertIn("Lives by Corp AD", page)


@unittest.skipUnless(WEB and LIBS, "needs the web libraries, ldap3, PyJWT and cryptography")
class AccountWaysTest(SiteBase):
    def test_a_directory_account_linked_and_unlinked_on_the_account_page(self):
        # SIGN-35
        fake = FakeDirectory({"alice": ("Dir-Pass-1", "a1" * 16, False)})
        with mock.patch("opendmt3.server.web.outside.configured",
                        lambda site: [configured("corp-ad", "ldap", fake, id_from=None, dj_from=None)]):
            self.make()
            self.sign_in(self.client)
            page = self.client.get("/account").text
            self.assertIn("Link a directory account", page)
            page = self.client.get("/account?open=directory").text
            r = self.client.post("/account/ways", data={"csrf": csrf(page), "action": "link", "provider": "corp-ad",
                                                        "name": "alice", "password": "Wrong-1"}, follow_redirects=False)
            self.assertEqual(r.headers["location"], "/account?ways=wrong_sign_in#ways")
            self.client.post("/account/ways", data={"csrf": csrf(page), "action": "link", "provider": "corp-ad",
                                                    "name": "alice", "password": "Dir-Pass-1"})
            page = self.client.get("/account").text
            way = re.search(r'name="action" value="unlink"><input type="hidden" name="id" value="(\d+)"', page).group(1)
            self.assertIn("<b>alice</b>", page)
            self.client.post("/account/ways", data={"csrf": csrf(page), "action": "unlink", "id": way})
            self.assertNotIn("<b>alice</b>", self.client.get("/account").text)

    def test_a_directorys_groups_found_for_the_picker(self):
        fake = FakeDirectory({})
        fake.find_groups = lambda name, most=10: [{"dn": "CN=Arcade,OU=Groups,DC=odt3,DC=test", "name": "Arcade"}]
        with mock.patch("opendmt3.server.web.outside.configured",
                        lambda site: [configured("corp-ad", "ldap", fake)]):
            self.admin()
            found = self.client.get("/admin/sign_in/corp-ad/groups?q=arc").json()
        self.assertEqual(found["groups"], [{"dn": "CN=Arcade,OU=Groups,DC=odt3,DC=test", "name": "Arcade",
                                            "short": "Arcade"}])


if __name__ == "__main__":
    unittest.main()
