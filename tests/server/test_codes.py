"""Tests for the launcher's browser and code ways (services/codes.py, web/launcher_pages.py, POST /api/v1/session with
a code, /api/v1/session/code): a code works once, for its own verifier and loopback address, within its time; the
code way's launcher is told to wait, to slow down, that it was denied, and then signed in once; wrong user codes are
held back per address.
"""

import os
import secrets
import shutil
import tempfile
import unittest
import urllib.parse

from opendmt3.server import db
from opendmt3.server.services import codes
from tests.server.test_api import ApiBase
from tests.server.test_web import WEB

LOOPBACK = "http://127.0.0.1:53682/back"


def pkce():
    verifier = secrets.token_urlsafe(48)
    return verifier, codes.challenge_of(verifier)


class CodesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.db = db.connect(os.path.join(self.tmp, "openDMT3.sqlite"))
        self.addCleanup(self.db.close)
        self.now = [1_000_000]
        self.codes = codes.Codes(self.db, clock=lambda: self.now[0])
        # With its keys, as the accounts service writes an account (step 14).
        self.db.execute("INSERT INTO accounts (login_id, login_key, password, dj_name, dj_key, card, created_at)"
                        " VALUES ('NOVA', 'nova', '!', 'NOVA', 'nova', '1234', 0)")
        self.nova = self.db.execute("SELECT id FROM accounts").fetchone()[0]

    def test_a_browser_code_works_once_for_its_verifier_and_address_within_its_minute(self):
        verifier, challenge = pkce()
        for address in ("http://192.0.2.1:53682/back", "https://127.0.0.1:53682/", "http://localhost:53682/"):
            with self.assertRaises(ValueError):
                self.codes.make_browser(self.nova, challenge, address)
        code = self.codes.make_browser(self.nova, challenge, LOOPBACK)
        self.assertIsNone(self.codes.redeem_browser(code, pkce()[0], LOOPBACK))
        self.assertIsNone(self.codes.redeem_browser(code, verifier, "http://127.0.0.1:1/back"))
        self.assertEqual(self.codes.redeem_browser(code, verifier, LOOPBACK), self.nova)
        self.assertIsNone(self.codes.redeem_browser(code, verifier, LOOPBACK))
        late = self.codes.make_browser(self.nova, challenge, "http://[::1]:5000")
        self.now[0] += codes.BROWSER_SECONDS + 1
        self.assertIsNone(self.codes.redeem_browser(late, verifier, "http://[::1]:5000"))
        # The table keeps the code's hash, never the code.
        self.assertFalse(any(code in str(tuple(r)) for r in self.db.execute("SELECT * FROM sign_in_codes")))

    def test_a_device_code_waits_slows_down_and_signs_in_once(self):
        device, user = self.codes.make_device("198.51.100.9", "0.7.0")
        self.assertRegex(user, r"^[%s]{4}-[%s]{4}$" % (codes.LETTERS, codes.LETTERS))
        self.assertEqual(self.codes.poll(device), ("pending", None))
        self.assertEqual(self.codes.poll(device), ("slow_down", None))
        self.now[0] += codes.INTERVAL
        self.assertEqual(self.codes.look(user.lower().replace("-", " ")).address, "198.51.100.9")
        self.assertTrue(self.codes.decide(user, self.nova))
        self.assertFalse(self.codes.decide(user, self.nova))
        self.assertEqual(self.codes.poll(device), ("approved", self.nova))
        self.assertEqual(self.codes.poll(device), ("expired", None))
        denied, user = self.codes.make_device()
        self.codes.decide(user, None)
        self.assertEqual(self.codes.poll(denied), ("denied", None))
        old, user = self.codes.make_device()
        self.now[0] += codes.DEVICE_SECONDS + 1
        self.assertIsNone(self.codes.look(user))
        self.assertEqual(self.codes.poll(old), ("expired", None))


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class LauncherWaysTest(ApiBase):
    def test_the_browser_way_signs_the_launcher_in_as_the_account_signed_in(self):
        # SIGN-29
        self.make()
        verifier, challenge = pkce()
        asked = "/signin/launcher?" + urllib.parse.urlencode({"redirect_uri": LOOPBACK, "code_challenge": challenge,
                                                              "code_challenge_method": "S256", "state": "st-1"})
        # Not signed in yet: the sign-in first, then back here.
        r = self.client.get(asked, follow_redirects=False)
        self.assertTrue(r.headers["location"].startswith("/signin?next=%2Fsignin%2Flauncher%3F"), r.headers)
        self.sign_in(self.client)
        page = self.client.get(asked)
        self.assertIn("Sign in the launcher on this PC as NOVA", page.text)
        form = {"csrf": page.text.split('name="csrf" value="', 1)[1].split('"', 1)[0], "redirect_uri": LOOPBACK,
                "code_challenge": challenge, "code_challenge_method": "S256", "state": "st-1"}
        r = self.client.post("/signin/launcher", data=form, follow_redirects=False)
        back = urllib.parse.urlparse(r.headers["location"])
        self.assertEqual("%s://%s%s" % (back.scheme, back.netloc, back.path), LOOPBACK)
        query = urllib.parse.parse_qs(back.query)
        self.assertEqual(query["state"], ["st-1"])
        trade = {"code": query["code"][0], "code_verifier": verifier, "redirect_uri": LOOPBACK}
        r = self.client.post("/api/v1/session", json=trade)
        self.assertEqual((r.status_code, r.json()["login_id"]), (200, "NOVA"))
        self.refused(self.client.post("/api/v1/session", json=trade), 401, "wrong_code")
        # A page of another site, or an address that is not this PC's loopback: nothing.
        self.assertEqual(self.client.post("/signin/launcher", data=dict(form, csrf="x")).status_code, 400)
        self.assertEqual(self.client.get(asked.replace("127.0.0.1", "203.0.113.9")).status_code, 400)

    def test_the_code_way_waits_for_the_person_then_signs_in_once(self):
        # SIGN-30
        self.make()
        made = self.client.post("/api/v1/session/code", headers={"User-Agent": "openDMT3-launcher/0.7.0"}).json()
        self.assertEqual(made["address_with_code"], "http://testserver/code?user_code=" + made["user_code"])
        self.refused(self.client.post("/api/v1/session", json={"device_code": made["device_code"]}), 400,
                     "authorization_pending")
        self.refused(self.client.post("/api/v1/session", json={"device_code": made["device_code"]}), 400,
                     "slow_down")
        self.sign_in(self.client)
        page = self.client.get("/code?user_code=" + made["user_code"])
        token = page.text.split('name="csrf" value="', 1)[1].split('"', 1)[0]
        look = self.client.post("/code", data={"csrf": token, "user_code": made["user_code"]})
        self.assertIn("(openDMT3 0.7.0) asks to be signed in as NOVA", look.text)
        done = self.client.post("/code", data={"csrf": token, "user_code": made["user_code"], "answer": "allow"})
        self.assertIn("The launcher is signed in as NOVA.", done.text)
        # The launcher's next ask after its interval (moved back here rather than waited for).
        connection = db.connect(self.site.db_path)
        try:
            connection.execute("UPDATE sign_in_codes SET polled_at = polled_at - 10")
        finally:
            connection.close()
        r = self.client.post("/api/v1/session", json={"device_code": made["device_code"]})
        self.assertEqual((r.status_code, r.json()["login_id"]), (200, "NOVA"), r.text)
        self.refused(self.client.post("/api/v1/session", json={"device_code": made["device_code"]}), 400, "expired")

    def test_a_denied_code_and_wrong_codes_are_said(self):
        self.make()
        made = self.client.post("/api/v1/session/code").json()
        nova = self.token()
        r = self.call("POST", "/api/v1/session/code/approve", nova, json={"user_code": made["user_code"],
                                                                          "allow": False})
        self.assertEqual(r.json()["approved"], False)
        self.refused(self.client.post("/api/v1/session", json={"device_code": made["device_code"]}), 400, "denied")
        for _ in range(5):
            self.refused(self.call("POST", "/api/v1/session/code/approve", nova, json={"user_code": "BCDF-GHJK"}),
                         404, "unknown_code")
        self.refused(self.call("POST", "/api/v1/session/code/approve", nova, json={"user_code": "BCDF-GHJK"}), 429,
                     "too_many_tries")


if __name__ == "__main__":
    unittest.main()
