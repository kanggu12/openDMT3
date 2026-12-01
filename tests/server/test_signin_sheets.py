"""SIGN-63 to SIGN-68 and SIGN-70: the first time through the Sign-in tab and the sheet its changes are made in
(web/signin_flows.py, web/wizard.py, templates/_wizard.html): the tab with no sign-in service yet draws its empty state
with the one key that adds one; a provider that cannot be reached, or answers in a way this server does not take, is
said in plain words with the one next step (English and Korean), never in the system's own words; a new service that
does not pass its check is never kept, nor half made; a directory's person is tried with nothing kept; and the sheet's
look is the shared one's alone (the Sign-in pages' style adds none of its own to it), as the Server tab's lit facts'
rules reach no sign-in row.
"""

import os
import re
import unittest
from unittest import mock

from tests.server.test_site_features import SiteBase
from tests.server.test_signin_pages import SheetSteps, kept
from tests.server.test_web import WEB

# The site's style sheet, read as the browser gets it.
CSS = os.path.join(os.path.dirname(__file__), "..", "..", "opendmt3", "server", "web", "static", "site.css")


def words(language):
    from opendmt3.server.web import strings
    return strings.words(language)


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class EmptyStateTest(SheetSteps, SiteBase):

    def test_with_no_service_yet_the_tab_draws_its_empty_state_and_its_one_key(self):
        # SIGN-63
        self.admin()
        page = self.client.get("/admin/sign_in").text
        # This server's own accounts, and beside them what could sign people in: the three kinds' icons, one sentence,
        # the key that adds one (the page's one main key then: none in the title row).
        self.assertIn('<section class="card tile" id="way-local"', page)
        empty = page[page.find('id="way-none"'):page.find("</section>", page.find('id="way-none"'))]
        self.assertEqual(len(re.findall(r'<svg class="icon tile-icon"', empty)), 3)
        self.assertIn("No sign-in service yet", empty)
        self.assertIn("Add Keycloak or another OpenID Connect service, Active Directory or an LDAP directory", empty)
        self.assertIn('<a class="btn primary tile-key" href="/admin/sign_in?flow=new#sheet">Add a sign-in service</a>',
                      empty)
        head = page[page.find('<section class="console-head">'):page.find("</section>", page.find("console-head"))]
        self.assertNotIn("btn primary", head)
        # The players' page as it is: the form alone. No field anywhere, and no invitations' card yet.
        self.assertIn('<p class="tile-sentence">The form alone</p>', page)
        self.assertEqual(self.shown(page), [])
        self.assertNotIn('id="invitations"', page)
        # In Korean, the same parts.
        self.client.get("/lang/ko")
        page = self.client.get("/admin/sign_in").text
        self.assertIn("아직 로그인 서비스가 없습니다", page)
        self.assertIn(">로그인 서비스 추가</a>", page)
        # The deployment gives the list: nothing to add here, said on the page, no key.
        self.client.get("/lang/en")
        with mock.patch.dict(os.environ, {"OPENDMT3_SIGNIN_PROVIDERS": ""}):
            from opendmt3.server.web import signin_tab
            with mock.patch.object(signin_tab, "model", lambda site, request=None: {"fixed_by":
                                                                                    "OPENDMT3_SIGNIN_PROVIDERS",
                                                                                    "providers": []}):
                page = self.client.get("/admin/sign_in").text
                self.assertIn("The providers are given by OPENDMT3_SIGNIN_PROVIDERS.", page)
                self.assertNotIn("flow=new#sheet", page)
                self.assertNotIn('class="wizard-sheet"', self.client.get("/admin/sign_in?flow=new").text)


class FailureWordsTest(unittest.TestCase):
    """What each failure the clients say (oidc.py, directory.py: Unreachable's reason and words, db/tls.py's code)
    becomes on the sheet's check and the provider's page."""

    OIDC = {"issuer": "https://sso.example.test/realms/arcade", "client_id": "opendmt3"}
    LDAP = {"urls": "ldaps://dc1.corp.example", "base": "OU=Staff,DC=corp,DC=example", "bind": "svc@corp.example"}

    def said(self, kind, error, reason, code=None, language="en"):
        from opendmt3.server.web import signin_flows
        tested = {"ok": False, "error": error, "reason": reason}
        if code:
            tested.update(tls_problem=code, host="sso.example.test")
        return signin_flows.failure(words(language), kind, tested, self.OIDC if kind == "oidc" else self.LDAP)

    def test_a_failure_is_said_in_plain_words_with_its_next_step(self):
        # SIGN-64
        address = "https://sso.example.test/realms/arcade/.well-known/openid-configuration"
        # The system's words (Linux, macOS and Windows say them so), as what they mean and what to do.
        for reason, check, start in (
                (address + " cannot be reached: [Errno -2] Name or service not known", "reach",
                 "This server cannot find the name sso.example.test. Check the address for a typo"),
                (address + " cannot be reached: [Errno 8] nodename nor servname provided, or not known", "reach",
                 "This server cannot find the name sso.example.test."),
                (address + " cannot be reached: [Errno 11001] getaddrinfo failed", "reach",
                 "This server cannot find the name sso.example.test."),
                (address + " cannot be reached: [Errno 111] Connection refused", "reach",
                 "sso.example.test turns connections away at port 443. Check the port"),
                (address + " cannot be reached: [WinError 10061] No connection could be made because the target "
                           "machine actively refused it", "reach", "sso.example.test turns connections away"),
                (address + " cannot be reached: timed out", "reach", "sso.example.test did not answer in time."),
                (address + " cannot be reached: [Errno 113] No route to host", "reach",
                 "This server has no way to sso.example.test."),
                (address + " did not answer: ConnectionResetError", "reach",
                 "sso.example.test closed the connection at once.")):
            with self.subTest(reason=reason):
                found = self.said("oidc", "network", reason)
                self.assertEqual(found[0], check)
                self.assertTrue(found[1].startswith(start), found[1])
                self.assertNotIn("Errno", found[1])
        # A directory's name not found (ldap3's words for it).
        self.assertTrue(self.said("ldap", "network", "dc1.corp.example: invalid server address")[1].startswith(
            "This server cannot find the name dc1.corp.example."))
        # Answers this server does not take, each with its next step.
        for reason, check, start in (
                ("https://sso.example.test/realms/arcade has no discovery document (404)", "provider",
                 "sso.example.test answered, but no OpenID Connect service is at this address."),
                ("the provider names itself 'https://sso.example.test/realms/other', not 'x'", "provider",
                 "The service calls itself https://sso.example.test/realms/other: use that address."),
                ("the provider does not offer PKCE with S256", "provider", "It does not offer PKCE (S256)"),
                ("the provider signs ID tokens with none of RS256", "provider",
                 "It signs with no algorithm this server takes."),
                ("https://sso.example.test/realms/arcade answered 503", "provider",
                 "sso.example.test answered with an error of its own.")):
            with self.subTest(reason=reason):
                self.assertEqual(self.said("oidc", "answer", reason)[0], check)
                self.assertTrue(self.said("oidc", "answer", reason)[1].startswith(start))
        self.assertEqual(self.said("ldap", "answer", "the service account could not sign in to dc1.corp.example: "
                                                     "invalidCredentials")[0], "account")
        self.assertEqual(self.said("ldap", "answer", "the directory refused the search under 'OU=Staff': "
                                                     "noSuchObject")[0], "people")
        # TLS by its code, the name connected to in it; and a busy one asked again in a minute.
        self.assertEqual(self.said("oidc", "tls", "made-up", "name_mismatch"),
                         ("encryption", "Its certificate is for another name than sso.example.test. Write the name "
                                        "its certificate carries in the address."))
        self.assertTrue(self.said("oidc", "busy", "made-up")[1].endswith("Check again in a minute."))
        # Korean: the same, in its own words.
        found = self.said("oidc", "network", address + " cannot be reached: [Errno -2] Name or service not known",
                          language="ko")
        self.assertEqual(found[1], "이 서버가 sso.example.test 이름을 찾지 못합니다. 주소에 오타가 없는지, 이 서버의 DNS가 "
                                   "그 이름을 아는지 확인하세요.")

    def test_the_checks_after_the_one_that_failed_are_not_tried(self):
        # SIGN-64
        from opendmt3.server.web import signin_flows
        rows = signin_flows.check_rows(words("en"), "ldap", {"ok": False, "error": "answer", "reason":
                                                             "the service account could not sign in to dc1: 49"},
                                       self.LDAP)
        self.assertEqual([(r["key"], r["state"]) for r in rows], [("reach", "on"), ("encryption", "on"),
                                                                  ("account", "bad"), ("people", "quiet")])
        self.assertEqual(rows[2]["words"], "The directory turned the service account svc@corp.example away. Check its "
                                           "name and password.")
        # Passed: what it found, an OpenID Connect provider without offline tokens said as what it means.
        rows = signin_flows.check_rows(words("en"), "oidc", {"ok": True, "ms": 8, "said": {
            "issuer": self.OIDC["issuer"], "algorithms": ["RS256"], "offline_access": False}}, self.OIDC)
        self.assertEqual([r["state"] for r in rows], ["on", "on", "on", "wait"])
        self.assertEqual(rows[3]["words"], "No offline tokens: someone's leaving shows at their next sign-in")


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class NothingHalfMadeTest(SheetSteps, SiteBase):

    def test_a_service_that_does_not_pass_its_check_is_never_kept(self):
        # SIGN-66
        from opendmt3.server.web import signin_tab
        self.admin()
        path = "/admin/sign_in"
        unreachable = {"ok": False, "error": "network", "reason": "dc1.corp.example: invalid server address"}
        with mock.patch.object(signin_tab, "test_draft", lambda site, kind, fields: unreachable):
            connect = self.step(self.client.get(path + "?flow=new").text, {"choice": "ad"}, path)
            # A directory's fields, Active Directory's examples in them.
            self.assertIn('placeholder="svc-opendmt3@corp.example"', connect)
            self.assertIn('placeholder="OU=Staff,DC=corp,DC=example"', connect)
            checked = self.step(connect, {"urls": "ldaps://dc1.corp.example", "bind": "svc@corp.example",
                                          "bind_password": "Made-Up-Secret-4", "base": "OU=Staff,DC=corp,DC=example"},
                                path)
            self.assertEqual(self.at(checked), "check")
            self.assertEqual(self.checks(checked)[0][0], "bad")
            # Next refused, at the check, again and again: never the steps after it.
            for _ in range(2):
                checked = self.step(checked, {}, path)
                self.assertEqual(self.at(checked), "check")
        # Closed (the sheet's Close is the tab's own address): nothing of it kept, its secret nowhere.
        page = self.client.get(path).text
        self.assertNotIn('class="wizard-sheet"', page)
        self.assertNotIn("signin.providers", kept(self.tmp) if os.path.exists(os.path.join(self.tmp, "settings.json"))
                         else {})
        for name in os.listdir(self.tmp):
            if name.endswith(".json"):
                with open(os.path.join(self.tmp, name), encoding="utf-8") as f:
                    self.assertNotIn("Made-Up-Secret-4", f.read(), name)
        # A draft is its admin's own: another admin's address starts the sheet again, from its first step.
        draft = re.search(r'name="draft" value="([^"]+)"', checked).group(1)
        self.client.get("/signout")
        other = self.make_admin("ROOT")
        page = other.get(path + "?flow=new&step=check&draft=" + draft).text
        self.assertEqual(self.at(page), "kind")

    def make_admin(self, login_id):
        """Another admin of this server, signed in on a client of their own."""
        from starlette.testclient import TestClient
        store = self.site.accounts()
        try:
            store.create(login_id, "pass1234", login_id, is_admin=True)
        finally:
            store.db.close()
        client = TestClient(self.app)
        self.sign_in(client, login_id)
        return client


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class PersonTriedTest(SheetSteps, SiteBase):

    def test_a_directory_person_is_tried_in_the_sheet_and_nothing_is_kept(self):
        # SIGN-68
        from opendmt3.server.services import providers
        from opendmt3.server.web import signin_tab
        self.admin()
        providers.add(self.tmp, "corp-ad", "ldap", {"name": "Corp AD", "urls": "ldaps://dc1.odt3.test", "base":
                                                    "dc=odt3,dc=test", "enabled": True, "site": True})
        path = "/admin/sign_in/corp-ad"
        answers = {"alice": {"ok": True, "person": {"subject": "a1" * 16, "name": "alice", "dn": "CN=Alice",
                                                     "groups": ["CN=Arcade,OU=Groups,DC=odt3,DC=test"], "allowed": True,
                                                     "admin": False, "login_id": "ALICE", "dj_name": "Alice",
                                                     "linked_to": None}},
                   "bob": {"ok": False, "error": "disabled", "reason": "must change password"}}
        with mock.patch.object(signin_tab, "test_person", lambda site, key, name, password: answers[name]):
            sheet = self.client.get(path + "?flow=person").text
            self.assertIn("The password is used for this try alone: nothing is made or kept.", sheet)
            refused = self.step(sheet, {"person_name": "alice"}, path)
            self.assertIn("Password is empty.", refused)
            result = self.step(sheet, {"person_name": "alice", "person_password": "Dir-Pass-1"}, path)
            self.assertEqual(self.checks(result), [("on", "Right for alice"), ("on", "In Arcade"),
                                                   ("on", "May sign in here"), ("quiet", "No admin rights"),
                                                   ("on", "A first sign-in makes ALICE, DJ Alice")])
            self.assertNotIn("Dir-Pass-1", result)
            again = self.step(self.client.get(path + "?flow=person").text, {"person_name": "bob",
                                                                           "person_password": "Dir-Pass-2"}, path)
            self.assertEqual(self.checks(again), [("bad", "The right password, but the directory does not let them "
                                                          "in now")])
        # Nothing made: no account, no link.
        store = self.site.accounts()
        try:
            self.assertIsNone(store.by_login("ALICE"))
        finally:
            store.db.close()


class SheetLookTest(unittest.TestCase):
    """The Sign-in pages add no rule of their own to the sheet's parts: its steps, its lamps and its question keep the
    shared sheet's look on every page that opens one (the Server tab's among them)."""

    def setUp(self):
        with open(CSS, encoding="utf-8") as f:
            self.css = f.read()

    def rules(self, pattern):
        """The style sheet's rules one of whose selectors matches `pattern` whole (a rule inside @media counted too),
        each as that selector."""
        found = []
        for m in re.finditer(r"([^{}]+)\{[^{}]*\}", self.css):
            selectors = [part.strip() for part in re.sub(r"/\*.*?\*/", "", m.group(1), flags=re.S).split(",")]
            found += [part for part in selectors if re.fullmatch(pattern, part)]
        return found

    def test_the_sheets_rules_are_the_shared_ones_alone(self):
        # SIGN-67
        # The steps over the sheet are drawn by one block: none written again further down for another page.
        steps = [m.start() for m in re.finditer(r"(^|\n)\.wizard-steps\b", self.css)]
        block = self.css.index("the Server tab's tiles and the change sheet")
        signin = self.css.index("--- sign-in */")
        self.assertTrue(steps and all(block < at < signin for at in steps), steps)
        # Each lamp's state is one rule.
        for state in ("on", "bad", "wait", "quiet"):
            with self.subTest(state=state):
                self.assertEqual(self.rules(r"\.dot\.%s" % state), [".dot." + state])
        # A question is the dialog's alone (the sheet's is .step-question).
        self.assertEqual(self.rules(r"(.*\s)?\.question"), [".ask .question"])

    def test_the_server_tabs_lit_facts_rules_reach_no_sign_in_row(self):
        # SIGN-70
        # The Server tab's lit facts (.fact: a margin between two, a space after an address) are theirs alone: a
        # provider's rows and an account's ways in, read as sentences, have a class of their own.
        templates = os.path.join(os.path.dirname(CSS), "..", "templates")
        for name in ("admin_sign_in_provider.html", "_ways.html"):
            with self.subTest(template=name), open(os.path.join(templates, name), encoding="utf-8") as f:
                page = f.read()
                self.assertNotRegex(page, r'class="row fact\b')
                self.assertIn('class="row said', page)
        self.assertTrue(self.rules(r"\.fact \+ \.fact"))
        self.assertEqual(self.rules(r"(.*\s)?\.row\.fact\b.*"), [])


if __name__ == "__main__":
    unittest.main()
