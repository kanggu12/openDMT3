"""Tests for the site's doors and the API with sign-in providers (web/outside.py, common._check_password): a directory
that serves a door takes its people's names and passwords at the players' sign-in page and at POST /api/v1/session,
what a provider decides is said at both alike, and the status tells a launcher the ways in.

The providers are made up (tests/server/test_signin.py's FakeDirectory, answering as services/directory.py does), so
these tests need neither a directory nor its libraries' network; the real ones are tests/e2e/auth's.
"""

import os
import shutil
import tempfile
import time
import types
import unittest
from unittest import mock

from tests.server.test_api import ApiBase
from tests.server.test_web import WEB

try:
    from opendmt3.server.services import directory
    from tests.server.test_signin import FakeDirectory, configured
    LIBS = True
except ImportError:
    LIBS = False


class Directory(FakeDirectory if LIBS else object):
    """FakeDirectory with people the directory has outside every group the server takes."""

    def __init__(self, people, outside=()):
        super().__init__(people)
        self.outside = set(outside)

    def _check(self, name, password):
        person = super()._check(name, password)
        if name in self.outside:
            raise directory.DirectoryError("outside", "in none of the required groups")
        return person


@unittest.skipUnless(WEB and LIBS, "needs the web libraries, ldap3, PyJWT and cryptography")
class DirectoryDoorTest(ApiBase):
    def setUp(self):
        super().setUp()
        self.ad = Directory({"alice": ("Dir-Pass-1", "a1" * 16, False), "carol": ("Dir-Pass-4", "d4" * 16, False)},
                            outside={"carol"})
        self.providers = [configured("corp-ad", "ldap", self.ad, id_from=None, dj_from=None)]
        patch = mock.patch("opendmt3.server.web.outside.configured", lambda site: self.providers)
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_status_tells_a_launcher_the_ways_in(self):
        said = self.client.get("/api/v1/status").json()["sign_in"]
        self.assertEqual(said, {"password": True, "directory_names": True, "browser": True, "code": True,
                                "providers": [{"key": "corp-ad", "name": "Corp-Ad", "kind": "ldap"}]})
        # A provider that does not serve the launcher is not offered there.
        self.providers[0] = self.providers[0]._replace(doors={"site": True, "admin": False, "launcher": False})
        said = self.client.get("/api/v1/status").json()["sign_in"]
        self.assertEqual((said["directory_names"], said["providers"]), (False, []))

    def test_a_directory_name_and_password_sign_in_through_the_api_and_the_page(self):
        r = self.client.post("/api/v1/session", json={"login_id": "alice", "password": "Dir-Pass-1"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["login_id"], "ALICE")
        # The token works as any other; the page's form takes the same name.
        self.assertEqual(self.call("GET", "/api/v1/me", r.json()["token"]).json()["login_id"], "ALICE")
        page = self.sign_in(self.client, "alice", "Dir-Pass-1")
        self.assertIn(page.status_code, (200, 303), page.text[:200])
        self.assertEqual(self.client.get("/api/v1/me").status_code, 401)
        self.assertIn('href="/dj/', self.client.get("/").text)

    def test_wrong_passwords_answer_as_ever_and_count_toward_the_limits(self):
        for _ in range(5):
            self.refused(self.client.post("/api/v1/session", json={"login_id": "alice", "password": "Wrong-1"}), 401,
                         "wrong_sign_in")
        # The address's five wrong tries for the name hold it back, as for an ID.
        self.refused(self.client.post("/api/v1/session", json={"login_id": "alice", "password": "Dir-Pass-1"}), 429,
                     "too_many_tries")
        # The directory was asked three times (its guesses), not five.
        self.assertEqual(len([c for c in self.ad.calls if c == ("name", "alice")]), 3)

    def test_a_person_outside_the_groups_or_held_is_told_so(self):
        self.refused(self.client.post("/api/v1/session", json={"login_id": "carol", "password": "Dir-Pass-4"}), 403,
                     "outside")
        self.providers[0] = configured("corp-ad", "ldap", self.ad, provisioning="held", id_from=None, dj_from=None)
        self.refused(self.client.post("/api/v1/session", json={"login_id": "alice", "password": "Dir-Pass-1"}), 403,
                     "held")
        # The page says the same in its words, for the whole form.
        page = self.sign_in(self.client, "alice", "Dir-Pass-1")
        self.assertEqual(page.status_code, 403)
        self.assertIn("An admin of this server lets you in first.", page.text)
        # A directory serves the door: its form takes a directory's longer names and passwords.
        self.assertIn('name="login_id" value="alice" autocomplete="username" autocapitalize="none"', page.text)
        self.assertIn('maxlength="256"', page.text)

    def test_a_banned_directory_persons_right_password_is_told_the_reason(self):
        self.client.post("/api/v1/session", json={"login_id": "alice", "password": "Dir-Pass-1"})
        from opendmt3.server.services import players
        from opendmt3.server import db
        connection = db.connect(self.site.db_path)
        try:
            players.Players(connection).ban("ALICE", "Made-up reason")
        finally:
            connection.close()
        r = self.client.post("/api/v1/session", json={"login_id": "alice", "password": "Dir-Pass-1"})
        self.refused(r, 403, "banned")
        self.assertEqual(r.json()["error"]["reason"], "Made-up reason")

    def test_a_directory_that_does_not_answer_says_when_to_try_again(self):
        self.ad.down = True
        r = self.client.post("/api/v1/session", json={"login_id": "alice", "password": "Dir-Pass-1"})
        self.refused(r, 503, "provider_unreachable")
        self.assertEqual(r.headers["Retry-After"], "30")

    def test_a_local_accounts_password_is_checked_first_and_alone(self):
        self.make()
        self.ad.calls.clear()
        self.assertEqual(self.client.post("/api/v1/session", json={"login_id": "NOVA", "password": "pass1234"})
                         .status_code, 200)
        self.assertEqual(self.ad.calls, [])


@unittest.skipUnless(WEB, "needs the web libraries (the standing check's runner is the site's)")
class StandingRunnerTest(unittest.TestCase):
    """The providers' standing check on its thread (outside.StandingRunner): it ends once its data folder is gone."""

    def test_a_runner_whose_folder_went_while_it_waited_reads_nothing_more(self):
        # SIGN-74: a test's site starts the runner with its first request; the test ends and removes its folder while
        # the runner waits. Its run after that wait loaded the gone folder's providers (none) into the process's one
        # cache of them, closing the providers of the folder in use there: another test's, whose provider lost the
        # last failure its page shows between two requests (a minute after each test of a long run, at any moment).
        from opendmt3.server.web import outside
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        runner = outside.StandingRunner(types.SimpleNamespace(data_dir=folder))
        ran = []
        # The wait, in place of the runner's minute: the folder removed meanwhile. outside's own time module alone is
        # replaced (time.sleep itself stays as it is for every other thread of the run).
        waits = types.SimpleNamespace(sleep=lambda seconds: shutil.rmtree(folder), time=time.time,
                                      monotonic=time.monotonic)
        with mock.patch.object(outside, "time", waits), mock.patch.object(runner, "run_due", lambda: ran.append(1)):
            runner._run()
        self.assertFalse(os.path.isdir(folder))
        self.assertEqual(ran, [])


if __name__ == "__main__":
    unittest.main()
