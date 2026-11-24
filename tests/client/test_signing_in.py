"""Tests for the launcher's browser and code ways (client/signing_in.py) against a real server on this PC: the
browser way's loopback listener gets its code back from the site's page and trades it for the player's card; the
code way asks until the person approves (or denies) it on the site; a wait stops when cancelled. The "browser" here is
urllib with a cookie jar: nothing opens on the screen.
"""

import http.cookiejar
import importlib.util
import re
import shutil
import tempfile
import threading
import time
import unittest
import urllib.parse
import urllib.request

from opendmt3.client import remote, signing_in
from tests.client.test_remote import free_port

WEB = all(importlib.util.find_spec(m) for m in ("starlette", "jinja2", "uvicorn", "multipart"))


class Browser:
    """A browser as far as these pages need one: cookies kept, redirects followed, forms posted."""

    def __init__(self):
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def get(self, url):
        with self.opener.open(url, timeout=10) as r:
            return r.geturl(), r.read().decode("utf-8")

    def post(self, url, fields):
        data = urllib.parse.urlencode(fields).encode()
        with self.opener.open(urllib.request.Request(url, data=data), timeout=10) as r:
            return r.geturl(), r.read().decode("utf-8")


def token_of(page, name):
    return re.search(r'name="%s" value="([^"]*)"' % name, page).group(1)


@unittest.skipUnless(WEB, "needs starlette, jinja2, uvicorn and python-multipart")
class SigningInTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import uvicorn
        from opendmt3.server.web.app import Site, create_app
        cls.tmp = tempfile.mkdtemp()
        cls.site = Site(cls.tmp, game_port=24726)
        store = cls.site.accounts()
        store.create("NOVA", "pass1234", "DJ NOVA")
        store.db.close()
        cls.port = free_port()
        cls.base = "http://127.0.0.1:%d" % cls.port
        cls.server = uvicorn.Server(uvicorn.Config(create_app(cls.site), host="127.0.0.1", port=cls.port,
                                                   log_level="error"))
        cls.thread = threading.Thread(target=cls.server.run, daemon=True)
        cls.thread.start()
        end = time.time() + 10
        while not cls.server.started and time.time() < end:
            time.sleep(0.05)

    @classmethod
    def tearDownClass(cls):
        cls.server.should_exit = True
        cls.thread.join(5)
        shutil.rmtree(cls.tmp)

    def signed_in_browser(self):
        browser = Browser()
        _, page = browser.get(self.base + "/signin")
        browser.post(self.base + "/signin", {"csrf": token_of(page, "csrf"), "login_id": "NOVA",
                                             "password": "pass1234"})
        return browser

    def test_the_browser_way_brings_the_card_back_to_the_launcher(self):
        # SIGN-32
        way = signing_in.BrowserWay(self.base)
        address = way.start()
        self.assertTrue(address.startswith(self.base + "/signin/launcher?redirect_uri=http%3A%2F%2F127.0.0.1%3A"))
        got = {}
        waiting = threading.Thread(target=lambda: got.update(me=way.wait(seconds=20)))
        waiting.start()
        browser = self.signed_in_browser()
        _, page = browser.get(address)
        self.assertIn("Sign in the launcher on this PC as NOVA", page)
        fields = {name: token_of(page, name) for name in ("csrf", "redirect_uri", "code_challenge", "state")}
        fields["code_challenge_method"] = "S256"
        landed, back = browser.post(self.base + "/signin/launcher", fields)
        self.assertTrue(landed.startswith(way.redirect_uri), landed)
        self.assertIn("Signed in", back)
        waiting.join(20)
        self.assertEqual((got["me"]["login_id"], got["me"]["card"] is not None), ("NOVA", True))
        self.assertTrue(remote.me(self.base, got["me"]["token"])["login_id"] == "NOVA")

    def test_a_wait_stops_when_cancelled_and_its_listener_closes(self):
        way = signing_in.BrowserWay(self.base)
        way.start()
        cancelled = threading.Event()
        cancelled.set()
        with self.assertRaises(signing_in.Cancelled):
            way.wait(cancelled)
        self.assertIsNone(way._server)

    def test_the_code_way_asks_until_the_person_approves(self):
        # SIGN-33
        way = signing_in.CodeWay(self.base)
        code = way.start()
        self.assertRegex(code["user_code"], r"^[A-Z]{4}-[A-Z]{4}$")
        got = {}
        waiting = threading.Thread(target=lambda: got.update(me=way.wait(sleep=lambda s: time.sleep(0.05))))
        waiting.start()
        token = remote.sign_in(self.base, "NOVA", "pass1234")["token"]
        approve = urllib.request.Request(self.base + "/api/v1/session/code/approve", method="POST",
                                         data=b'{"user_code": "%s"}' % code["user_code"].encode(),
                                         headers={"Authorization": "Bearer " + token,
                                                  "Content-Type": "application/json"})
        urllib.request.urlopen(approve, timeout=10).close()
        waiting.join(20)
        self.assertEqual(got["me"]["login_id"], "NOVA")
        # Denied: said with the server's own code.
        way = signing_in.CodeWay(self.base)
        code = way.start()
        browser = self.signed_in_browser()
        _, page = browser.get(code["address_with_code"])
        csrf = token_of(page, "csrf")
        browser.post(self.base + "/code", {"csrf": csrf, "user_code": code["user_code"], "answer": "deny"})
        with self.assertRaises(remote.RemoteError) as caught:
            way.wait(sleep=lambda s: None)
        self.assertEqual(caught.exception.code, "denied")

    def test_the_qr_code_for_a_terminal_is_square_half_blocks(self):
        lines = signing_in.qr_lines("http://192.0.2.10:4730/code?user_code=BCDF-GHJK")
        self.assertTrue(all(len(line) == len(lines[0]) for line in lines))
        self.assertEqual(set("".join(lines)) - {"█", "▄", "▀", " "}, set())


if __name__ == "__main__":
    unittest.main()
