"""Tests for the admin site's Sign-in pages and the ways in (web/signin_pages.py, web/signin_flows.py and their
templates): the tab shows the ways in as the Server tab's tiles, the players' sign-in page as they make it one; a
provider's page shows its settings as sentences, each row's Change opening its part in the sheet docked to the
window's edge (the Server tab's: web/wizard.py), never fields in place; a new sign-in service is added in that sheet,
its connection tried before going on; invitations are made, given a new link and revoked; a player's and one's own
ways in are a compact list.
"""

import json
import os
import re
import shutil
import tempfile
import unittest
from unittest import mock

from tests.server import tls_fixtures as fx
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


def secrets_kept(tmp):
    """What the data folder's secrets file keeps."""
    with open(os.path.join(tmp, "secrets.json")) as f:
        return json.load(f)


# A provider's try that answered (signin_tab.test_draft and test_change), as a made-up OpenID Connect provider's and a
# made-up directory's describe() say themselves.
OIDC_OK = {"ok": True, "ms": 12, "said": {"issuer": "https://sso.example.test/realms/arcade", "keys": [1, 2],
                                          "algorithms": ["RS256"], "offline_access": True}}
LDAP_OK = {"ok": True, "ms": 9, "said": {"address": "dc1.odt3.test:636", "tls": "TLSv1.3", "people": 42}}


class SheetSteps:
    """A change's sheet walked as a browser walks it (as the Server tab's tests do): each step's form sent with the
    fields the page filled in (a text's value, the checked choices), `fields` over them."""

    def step(self, page, fields, path):
        sheet = page[page.find('<aside class="wizard-sheet"'):]
        sent = {}
        for tag in re.findall(r"<input [^>]*>", sheet):
            name = re.search(r'name="([^"]+)"', tag)
            value = re.search(r'value="([^"]*)"', tag)
            kind = re.search(r'type="(\w+)"', tag)
            if not name or (kind and kind.group(1) in ("radio", "checkbox") and " checked" not in tag):
                continue
            if kind and kind.group(1) in ("file", "password"):
                continue
            sent.setdefault(name.group(1), []).append(value.group(1).replace("&amp;", "&") if value else "")
        sent = {k: v if len(v) > 1 else v[0] for k, v in sent.items()}
        sent.update(action="wizard", go="next")
        sent.update(fields)
        r = self.client.post(path, data=sent, follow_redirects=False)
        if r.status_code == 303:
            return self.client.get(r.headers["location"]).text
        return r.text

    def at(self, page):
        """The step the page's sheet is at (None: no sheet)."""
        found = re.search(r'<input type="hidden" name="step" value="([^"]*)"', page)
        return found.group(1) if found else None

    def checks(self, page):
        """The check rows of a page: (state, words) each."""
        return re.findall(r'<li class="check-row (\w+)">.*?<span class="check-words">([^<]*)</span>', page)

    def shown(self, page):
        """The fields a page shows to type into outside its sheet (a closed part's none)."""
        page = re.sub(r'<aside class="wizard-sheet".*?</aside>', "", page, flags=re.S)
        page = re.sub(r"<details(?![^>]* open)[^>]*>.*?</details>", "", page, flags=re.S)
        return re.findall(r'<(?:input|textarea) (?![^>]*type="hidden")[^>]*name="([^"]+)"', page)


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class SignInTabTest(SheetSteps, SiteBase):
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
        # A tile each, as the Server tab's: this server's accounts, the directory (its icon, its lamp and name, one
        # sentence of what it does, its key), and the page's one main key adding a service in the sheet.
        self.assertIn('<section class="card tile" id="way-local"', page)
        self.assertIn('<a class="btn tile-key" href="/admin/players">Players</a>', page)
        self.assertRegex(page, r'<h3 id="tile-corp-ad"><i class="dot on" aria-hidden="true"></i><span>Corp AD</span>')
        self.assertIn('<p class="tile-sentence">People sign in at the site and the launcher</p>', page)
        self.assertIn('<a class="btn tile-key" href="/admin/sign_in/corp-ad">Settings and people</a>', page)
        self.assertIn('<a class="btn primary" href="/admin/sign_in?flow=new#sheet">Add a sign-in service</a>', page)
        # The players' sign-in page as these make it, a tile of its own: its keys, what its form takes, the page itself.
        self.assertIn('<h3 id="tile-page"><i class="dot on" aria-hidden="true"></i>'
                      '<span>Players&#39; sign-in page</span>', page)
        self.assertIn("<dt>Its form takes</dt><dd>This server&#39;s IDs, Corp AD</dd>", page)
        self.assertIn('<a class="btn tile-key" href="http://testserver/signin">See the page</a>', page)
        # No field on the tab but the invitation's, folded.
        self.assertEqual(self.shown(page), [])
        # Turned off: its lamp dark and its sentence said so; out of reach: the lamp pink and plain words.
        from opendmt3.server.services import providers
        providers.change(self.tmp, "corp-ad", {"enabled": False})
        page = self.client.get("/admin/sign_in").text
        self.assertRegex(page, r'<h3 id="tile-corp-ad"><i class="dot quiet"')
        self.assertIn("Turned off: nobody signs in through it now", page)

    def test_every_part_is_changed_in_the_sheet_never_in_place(self):
        # SIGN-65
        from opendmt3.server.web import signin_tab
        page = self.client.get("/admin/sign_in/corp-ad").text
        # At first sight facts, not fields: each row's Change opens its part's sheet.
        self.assertIn("ldaps://dc1.odt3.test</b>", page)
        self.assertEqual(self.shown(page), [])
        for flow in ("connection", "who", "people", "where", "standing", "person", "names", "tls", "time"):
            self.assertIn('href="?flow=%s#sheet"' % flow, page)
        # The older address of a row's change opens its sheet.
        r = self.client.get("/admin/sign_in/corp-ad?open=connection", follow_redirects=False)
        self.assertEqual(r.headers["location"], "/admin/sign_in/corp-ad?flow=connection#sheet")
        path = "/admin/sign_in/corp-ad"
        tried = []
        with mock.patch.object(signin_tab, "test_change",
                               lambda site, key, changes: tried.append(changes) or LDAP_OK):
            sheet = self.client.get(path + "?flow=connection").text
            self.assertIn('<h2 class="sheet-title" id="sheet-title">Corp AD: connection</h2>', sheet)
            # The row's keys go while a sheet is over the page (one change at a time).
            self.assertNotIn('href="?flow=who#sheet"', sheet)
            self.assertIn('value="ldaps://dc1.odt3.test"', sheet)
            checked = self.step(sheet, {"urls": "ldaps://dc1.odt3.test ldaps://dc2.odt3.test", "bind": "svc@odt3.test",
                                        "bind_password": "Made-Up-Secret-3"}, path)
            self.assertEqual(self.at(checked), "check")
            self.assertEqual(self.checks(checked)[0][0], "on")
            self.assertIn(("on", "42 people under dc=odt3,dc=test"), self.checks(checked))
            # Tried with what was typed over what is kept.
            self.assertEqual(tried[-1]["urls"], "ldaps://dc1.odt3.test ldaps://dc2.odt3.test")
            review = self.step(checked, {}, path)
            self.assertIn("Addresses: ldaps://dc1.odt3.test → ldaps://dc1.odt3.test ldaps://dc2.odt3.test", review)
            self.assertIn("Service account&#39;s password: a new one", review)
            self.assertNotIn("Made-Up-Secret-3", review)
            done = self.step(review, {}, path)
        self.assertIn("Kept. It takes effect now.", done)
        self.assertEqual(kept(self.tmp)["signin.corp-ad.urls"], "ldaps://dc1.odt3.test ldaps://dc2.odt3.test")
        self.assertEqual(secrets_kept(self.tmp)["signin.corp-ad.bind_password"], "Made-Up-Secret-3")
        # Its line in the change log, as the API's twin writes it: the keys changed, never a value.
        log = self.client.get("/admin/log").text
        self.assertIn("changed the settings signin.corp-ad.bind, signin.corp-ad.bind_password, "
                      "signin.corp-ad.urls", log)
        self.assertNotIn("Made-Up-Secret-3", log)
        # A secret left empty stays as it is.
        with mock.patch.object(signin_tab, "test_change", lambda site, key, changes: LDAP_OK):
            sheet = self.client.get(path + "?flow=connection").text
            self.assertIn("Set: left empty, it stays", sheet)
            review = self.step(self.step(sheet, {"bind_password": ""}, path), {}, path)
            self.assertIn("Nothing changes.", review)
            self.step(review, {}, path)
        self.assertEqual(secrets_kept(self.tmp)["signin.corp-ad.bind_password"], "Made-Up-Secret-3")
        # More's rows show their defaults as facts, said so.
        page = self.client.get(path).text
        self.assertIn("objectGUID</b><span class=\"default-mark\">default</span>", page)

    def test_groups_new_people_and_places_each_in_their_sheet(self):
        # SIGN-65
        path = "/admin/sign_in/corp-ad"
        sheet = self.client.get(path + "?flow=who").text
        review = self.step(sheet, {"add_required": "CN=Arcade,OU=Groups,DC=odt3,DC=test"}, path)
        self.assertIn("<li>Groups that may sign in: none → Arcade</li>", review)
        # Nothing else changes: the admins' list stays as it was (empty either way).
        self.assertNotIn("Groups with admin rights", review[review.find('class="will"'):])
        page = self.step(self.step(review, {}, path), {}, path)
        self.assertEqual(json.loads(kept(self.tmp)["signin.corp-ad.required"]), ["CN=Arcade,OU=Groups,DC=odt3,DC=test"])
        self.assertIn('<li class="group-chip" title="CN=Arcade,OU=Groups,DC=odt3,DC=test">Arcade</li>', page)
        # A chip unticked is left out.
        sheet = self.client.get(path + "?flow=who").text
        self.assertIn('name="required" value="CN=Arcade,OU=Groups,DC=odt3,DC=test" checked hidden', sheet)
        self.step(self.step(sheet, {"required": []}, path), {}, path)
        self.assertNotIn("signin.corp-ad.required", kept(self.tmp))
        # New people: a card each; held for an admin is one of them.
        sheet = self.client.get(path + "?flow=people").text
        self.assertIn("Anyone, once an admin lets them in", sheet)
        self.step(self.step(sheet, {"provisioning": "held"}, path), {}, path)
        self.assertEqual(kept(self.tmp)["signin.corp-ad.provisioning"], "held")
        # Where: in use, then its places as cards ticked; none ticked is refused in words.
        sheet = self.client.get(path + "?flow=where").text
        doors = self.step(sheet, {"use": "on"}, path)
        self.assertEqual(self.at(doors), "doors")
        refused = self.step(doors, {"site": "", "launcher": ""}, path)
        self.assertIn("Choose at least one place.", refused)
        review = self.step(doors, {"site": "on", "launcher": ""}, path)
        self.assertIn("Launcher: yes → no", review)
        self.step(review, {}, path)
        self.assertIs(kept(self.tmp)["signin.corp-ad.launcher"], False)
        # Turned off: its places are not asked.
        sheet = self.client.get(path + "?flow=where").text
        review = self.step(sheet, {"use": "off"}, path)
        self.assertEqual(self.at(review), "review")
        self.assertIn("In use: yes → no", review)

    def test_a_new_service_in_the_sheet_its_connection_tried_before_going_on(self):
        # SIGN-36
        from opendmt3.server.web import signin_tab
        answers = iter([{"ok": False, "error": "network",
                         "reason": "https://sso.example.test/realms/arcade/.well-known/openid-configuration cannot be "
                                   "reached: [Errno -2] Name or service not known"}, OIDC_OK, OIDC_OK])
        path = "/admin/sign_in"
        with mock.patch.object(signin_tab, "test_draft", lambda site, kind, fields: next(answers)):
            # The older address of the steps opens the sheet over the tab.
            r = self.client.get("/admin/sign_in/new", follow_redirects=False)
            self.assertEqual(r.headers["location"], "/admin/sign_in?flow=new#sheet")
            sheet = self.client.get(path + "?flow=new").text
            self.assertIn("What do your people sign in with?", sheet)
            self.assertIn("Choose what your people sign in with.", self.step(sheet, {}, path))
            connect = self.step(sheet, {"choice": "oidc"}, path)
            self.assertIn("How does this server reach it?", connect)
            # TLS under Advanced, folded while nothing of it is asked.
            self.assertRegex(connect, r'<details class="step-advanced">')
            self.assertIn('name="tls_ca"', connect)
            # The connection tried: a name not found said in plain words with its next step; Next refused, and the
            # foot's main key the refusal's one way on, Check again (the shared sheet's foot).
            failed = self.step(connect, {"issuer": "https://sso.example.test/realms/arcade", "client_id": "opendmt3"},
                               path)
            self.assertEqual(self.checks(failed)[0], ("bad", "This server cannot find the name sso.example.test. "
                                                             "Check the address for a typo, and that this server&#39;s"
                                                             " DNS knows the name."))
            self.assertNotIn("Errno", failed)
            foot = failed[failed.find('<footer class="sheet-foot">'):]
            self.assertIn('<button class="btn primary" name="go" value="again">Check again</button>', foot)
            self.assertNotIn('value="next"', foot)
            self.assertIn("A check did not pass", self.step(failed, {}, path))
            again = self.step(failed, {"go": "again"}, path)
            self.assertEqual([state for state, _ in self.checks(again)], ["on", "on", "on", "on"])
            # Passed: Next is the main key again.
            self.assertIn('name="go" value="next"', again[again.find('<footer class="sheet-foot">'):])
            people = self.step(again, {}, path)
            self.assertIn("Who gets an account here?", people)
            where = self.step(people, {"provisioning": "first", "add_required": "dmt3-players"}, path)
            self.assertIn("Choose at least one place.", self.step(where, {"name": "Arcade SSO", "site": "",
                                                                          "launcher": ""}, path))
            review = self.step(where, {"name": "Arcade SSO", "site": "on", "launcher": "on"}, path)
            self.assertIn("Adds Arcade SSO: OpenID Connect at https://sso.example.test/realms/arcade.", review)
            # Its key said where it is made.
            self.assertIn("Its key here will be arcade-sso: its addresses and settings are named by it.", review)
            self.assertIn("Its people sign in at: the site and the launcher.", review)
            self.assertIn("Only these groups may sign in: dmt3-players.", review)
            # Nothing kept before its review's key.
            self.assertNotIn("signin.arcade-sso.issuer", kept(self.tmp))
            done = self.step(review, {}, path)
        self.assertIn("Arcade SSO is in use now.", done)
        self.assertIn("its redirect URI, then its back-channel logout URL", done)
        self.assertIn("http://testserver/signin/oidc/arcade-sso/back\nhttp://testserver/signin/oidc/arcade-sso/logout",
                      done)
        self.assertIn('<a class="btn" href="/admin/sign_in/arcade-sso">Open its page</a>', done)
        self.assertEqual(kept(self.tmp)["signin.arcade-sso.issuer"], "https://sso.example.test/realms/arcade")
        self.assertEqual(json.loads(kept(self.tmp)["signin.arcade-sso.required"]), ["dmt3-players"])
        # The change log says what was added.
        self.assertIn("added the sign-in provider arcade-sso", self.client.get("/admin/log").text)
        # Its page's sentence on taking it out names that key, the one a provider put back needs.
        self.assertIn("their accounts stay. Added again with the same key (arcade-sso), it links them as before.",
                      self.client.get("/admin/sign_in/arcade-sso").text)

    @unittest.skipUnless(fx.HAVE, "needs the cryptography package")
    def test_tls_in_its_sheet_said_in_the_connection_row_with_its_failure(self):
        # SIGN-47
        from opendmt3.server.web import signin_tab
        where = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, where)
        ca = fx.authority(where)
        client = fx.signed(where, fx.authority(where, common="Made-up Clients CA", name="cca"), common="odt3-client",
                           client=True, name="client")
        path = "/admin/sign_in/corp-ad"
        page = self.client.get(path).text
        # In verify mode (the default): the system's authorities, no client certificate.
        self.assertIn("Asks <b>ldaps://dc1.odt3.test</b> over LDAPS.", page)
        self.assertIn("It checks the certificate against the system&#39;s authorities.", page)
        self.assertIn("It sends no client certificate.", page)
        with mock.patch.object(signin_tab, "test_change", lambda site, key, changes: LDAP_OK):
            # Its sheet: the mode in the Server tab's words, a file, a certificate and its key pasted whole.
            sheet = self.client.get(path + "?flow=tls").text
            self.assertIn("<span>If offered</span>", sheet)
            self.assertRegex(sheet, r'<textarea id="w-tls_cert" name="tls_cert"')
            self.assertRegex(sheet, r'<textarea id="w-tls_key" name="tls_key"')
            # A certificate without its key is refused before anything connects.
            refused = self.step(sheet, {"tls": "verify", "tls_ca": ca.cert_file, "tls_cert": client.cert_pem}, path)
            self.assertIn("A client certificate needs its key, and a key its certificate.", refused)
            checked = self.step(sheet, {"tls": "verify", "tls_ca": ca.cert_file, "tls_cert": client.cert_pem,
                                        "tls_key": client.key_pem}, path)
            self.step(self.step(checked, {}, path), {}, path)
        page = self.client.get(path).text
        self.assertIn("It checks the certificate against the system&#39;s authorities,"
                      '<span class="apart"> </span><code>%s</code>.' % ca.cert_file,
                      page)
        # (Names and days are kept whole: a word joiner after each dash.)
        self.assertIn("It sends a client certificate: <b>odt3-client</b>, valid until", page.replace("\u2060", ""))
        # Its own authority's file on the Server tab, beside the trusted authorities.
        self.assertIn("The Corp AD provider&#39;s authority · %s" % ca.cert_file, self.client.get("/admin/server").text)
        self.assertNotIn("BEGIN", page)
        # Taken away together, by its tick.
        with mock.patch.object(signin_tab, "test_change", lambda site, key, changes: LDAP_OK):
            sheet = self.client.get(path + "?flow=tls").text
            self.assertIn("Take the client certificate and its key away", sheet)
            review = self.step(self.step(sheet, {"client_remove": "on"}, path), {}, path)
            self.assertIn("Client certificate: taken away", review)
            self.step(review, {}, path)
        self.assertIn("It sends no client certificate.", self.client.get(path).text)
        # A file that cannot be read: refused at the check in words naming it, nothing kept.
        sheet = self.client.get(path + "?flow=tls").text
        checked = self.step(sheet, {"tls": "verify", "tls_ca": "/nowhere/corp-ca.pem"}, path)
        self.assertEqual(self.checks(checked)[1][0], "bad")
        self.assertIn("/nowhere/corp-ca.pem", self.checks(checked)[1][1])
        self.assertEqual(kept(self.tmp)["signin.corp-ad.tls_ca"], ca.cert_file)

    @unittest.skipUnless(fx.HAVE, "needs the cryptography package")
    def test_a_new_services_client_certificate_waits_in_its_draft_then_goes_with_it(self):
        # SIGN-49
        from opendmt3.server import trust
        from opendmt3.server.web import signin_tab
        where = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, where)
        client = fx.signed(where, fx.authority(where), common="odt3-client", client=True, name="client")
        tried = []

        def answer(site, kind, fields):
            tried.append(fields)
            return OIDC_OK
        path = "/admin/sign_in"
        with mock.patch.object(signin_tab, "test_draft", answer):
            connect = self.step(self.client.get(path + "?flow=new").text, {"choice": "oidc"}, path)
            # A certificate without its key is refused; the pair is tried with the connection.
            fields = {"issuer": "https://sso.example.test/realms/arcade", "client_id": "opendmt3"}
            refused = self.step(connect, dict(fields, tls_cert=client.cert_pem), path)
            self.assertIn("A client certificate needs its key, and a key its certificate.", refused)
            # Advanced opens where the check asked.
            self.assertIn('<details class="step-advanced" open>', refused)
            checked = self.step(connect, dict(fields, tls_cert=client.cert_pem, tls_key=client.key_pem), path)
            self.assertEqual(tried[-1]["tls_cert"].strip(), client.cert_pem.strip())
            # Kept in the draft alone between the steps: no file of the data folder holds it yet.
            folder = os.path.join(trust.folder(self.tmp), trust.CLIENT)
            self.assertFalse(os.path.isdir(folder) and os.listdir(folder))
            where_step = self.step(self.step(checked, {}, path), {"provisioning": "first"}, path)
            self.step(self.step(where_step, {"name": "Arcade SSO", "site": "on"}, path), {}, path)
        self.assertIn("-----BEGIN CERTIFICATE-----", kept(self.tmp)["signin.arcade-sso.tls_cert"])
        self.assertEqual(sorted(os.listdir(folder)), ["signin-arcade-sso.crt", "signin-arcade-sso.key"])

    @unittest.skipUnless(LIBS, "needs PyJWT, cryptography and ldap3")
    def test_a_tls_failure_is_said_by_its_code(self):
        # SIGN-48
        from opendmt3.server.services import directory, reach
        failure = reach.Unreachable("dc1.odt3.test: made-up", reason="tls", code="unknown_authority",
                                    host="dc1.odt3.test")

        def fails(self):
            self.failure = (1700000000, failure)
            raise failure
        with mock.patch.object(directory.Directory, "describe", fails):
            page = self.client.get("/admin/sign_in/corp-ad").text
            r = self.client.post("/admin/sign_in/corp-ad", data={"csrf": csrf(page), "action": "test"})
        # Test's answer: the sheet's check rows on the page, the failure by its code's words.
        self.assertEqual(self.checks(r.text)[0][0], "on")
        self.assertEqual(self.checks(r.text)[1][0], "bad")
        self.assertIn("Its certificate is signed by an authority this server does not trust yet", r.text)
        # The last failure stays in the Connection row, with when.
        page = self.client.get("/admin/sign_in/corp-ad").text
        self.assertIn('<p class="row-error">Could not connect at', page)

    def test_a_provider_moved_up_in_the_order(self):
        # SIGN-69
        from opendmt3.server.services import providers
        providers.add(self.tmp, "keycloak", "oidc", {"name": "Keycloak", "client_id": "opendmt3", "enabled": True,
                                                     "issuer": "https://sso.example.test/realms/arcade", "site": True})
        page = self.client.get("/admin/sign_in/keycloak").text
        # Its place under where it is used, a hint's line; Move up with the row's keys, beside its Change.
        self.assertIn('<p class="order-line">2 of 2 in order', page)
        self.assertRegex(page, r'<div class="row-acts"><form method="post" action="/admin/sign_in/keycloak#doors">'
                               r'<input type="hidden" name="csrf" value="[0-9a-f]+"><input type="hidden" name="action" '
                               r'value="up"><button class="btn small">Move up</button></form>'
                               r'<a class="btn small" href="\?flow=where#sheet">Change</a></div>')
        r = self.client.post("/admin/sign_in/keycloak", data={"csrf": csrf(page), "action": "up"})
        self.assertIn("1 of 2 in order", r.text)
        self.assertEqual(kept(self.tmp)["signin.providers"], "keycloak corp-ad")
        # At the top: no Move up, its Change alone.
        self.assertNotIn(">Move up</button>", r.text)
        self.assertIn('<div class="row-acts"><a class="btn small" href="?flow=where#sheet">Change</a></div>', r.text)
        # The players' page's tile says them as the page draws them: the form, then the provider's key under it.
        tab = self.client.get("/admin/sign_in").text
        self.assertIn('<p class="tile-sentence">The form, then a key for Keycloak</p>', tab)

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
