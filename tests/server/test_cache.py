"""CACHE-01..05: the cache (services/cache.py) without a server: its address read and shown without its
password, the settings' cache (none by default, the deployment's address, the page's fields), the releases taken, the
calls under the database's prefix, a failure marking it away until an ask in the background is answered (every call None
meanwhile, said once, counted), a call refused by a cache that answers, a limit's counter with its window, and a reset deleting this server's keys alone. A small stand-in for
redis-py's client answers here; tests/e2e/cache/run.sh tries each release for real."""

import fnmatch
import os
import shutil
import tempfile
import unittest
from unittest import mock

from opendmt3.server import db, settings as settings_mod
from opendmt3.server.services import cache, state


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class Down(Exception):
    """The stand-in's connection refused."""


class ResponseError(Exception):
    """As redis-py names an answer that is a refusal."""


class OutOfMemoryError(ResponseError):
    """As redis-py names the refusal of a cache whose memory is full (its first word, OOM, taken away)."""


class FakeClient:
    """The calls of redis-py's client the module makes, on a dict (keys with their expiry), failing while `down`."""

    def __init__(self):
        self.data, self.expiry, self.down, self.published, self.full, self.asked = {}, {}, False, [], False, []

    def _check(self):
        if self.down:
            raise Down("connection refused")

    def get(self, key):
        self._check()
        return self.data.get(key)

    def set(self, key, value, ex=None, nx=False):
        self._check()
        self.asked.append("set")
        if self.full:
            raise OutOfMemoryError("command not allowed when used memory > 'maxmemory'.")
        if nx and key in self.data:
            return None
        self.data[key] = value
        if ex:
            self.expiry[key] = ex
        return True

    def incr(self, key):
        self._check()
        self.data[key] = int(self.data.get(key, 0)) + 1
        return self.data[key]

    def publish(self, channel, message):
        self._check()
        self.published.append((channel, message))
        return 1

    def scan_iter(self, match, count=None):
        self._check()
        return [k for k in list(self.data) if fnmatch.fnmatchcase(k, match)]

    def unlink(self, *keys):
        self._check()
        for k in keys:
            self.data.pop(k, None)
        return len(keys)

    def pipeline(self, transaction=True):
        client, calls = self, []

        class Pipe:
            def __getattr__(self, name):
                return lambda *a, **kw: calls.append((name, a, kw))

            def execute(self):
                return [getattr(client, name)(*a, **kw) for name, a, kw in calls]
        return Pipe()

    def close(self):
        pass

    # What a check asks besides (cache.check): its answer, its release, events. `refuse` names the first call refused
    # (a NOPERM), `release` the INFO it gives.
    refuse, release = None, {"redis_version": "7.4.2"}

    def ping(self):
        self._check()
        if self.refuse == "ping":
            raise Exception("WRONGPASS invalid username-password pair or user is disabled.")
        return True

    def info(self, section=None):
        self._check()
        return dict(self.release)

    def pubsub(self, ignore_subscribe_messages=False):
        client = self

        class Listening:
            def subscribe(self, channel):
                if client.refuse == "subscribe":
                    raise Exception("NOPERM this user has no permissions to access the channel")

            def get_message(self, timeout=None):
                return {"type": "subscribe"}

            def close(self):
                pass
        return Listening()


class AddressTest(unittest.TestCase):

    def test_an_address_is_read_and_shown_without_its_password(self):
        # CACHE-01
        from opendmt3.server.web import strings
        found = cache.parse("redis://cache.example:6380/2")
        self.assertEqual((found.host, found.port, found.db, found.tls, found.user), ("cache.example", 6380, 2, "off",
                                                                                     None))
        found = cache.parse("rediss://dj:s3cret@cache.example/0")
        self.assertEqual((found.user, found.password, found.tls), ("dj", "s3cret", "verify"))
        self.assertEqual(found.shown(), "rediss://dj@cache.example:6379/0 (password set)")
        self.assertEqual(cache.parse("rediss://cache.example?tls=on").tls, "on")
        # A password given apart (OPENDMT3_CACHE_PASSWORD) wins over one in the address.
        self.assertEqual(cache.parse("redis://:old@cache.example", password="new").password, "new")
        for wrong, code in (("http://cache.example", "scheme"), ("redis://cache.example/x", "db"),
                            ("redis://cache.example:99999", "port"), ("redis:///0", "no_host"),
                            # A password's [ as it was typed: before, the server ended at its start with a traceback.
                            ("redis://:a[b@cache.example", "address"), ("redis://:a/b@cache.example", "port")):
            with self.assertRaises(cache.CacheError) as caught:
                cache.parse(wrong)
            self.assertEqual(caught.exception.code, code, wrong)
            # Said in either language where a page or a command shows it, never with the password.
            for language in ("en", "ko"):
                self.assertNotEqual(strings.words(language)("cache.refusal." + code), "cache.refusal." + code)
            self.assertNotIn("a[b", str(caught.exception))
        self.assertEqual(cache.parse("redis://:a%5Bb%2F@cache.example").password, "a[b/")

    def test_the_settings_name_no_cache_by_default_else_the_deployments_or_the_pages(self):
        # CACHE-02
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data, True)
        self.assertIsNone(cache.config_of(settings_mod.Settings(data, argv=(), environ={})))
        found = cache.config_of(settings_mod.Settings(data, argv=(), environ={
            "OPENDMT3_CACHE": "rediss://dj@cache.example:6380/1", "OPENDMT3_CACHE_PASSWORD": "pw"}))
        self.assertEqual((found.host, found.port, found.db, found.user, found.password, found.tls),
                         ("cache.example", 6380, 1, "dj", "pw", "verify"))
        settings_mod.Settings(data, argv=(), environ={}).change({"cache.kind": "redis", "cache.host": "10.0.0.7",
                                                                "cache.password": "kept"})
        found = cache.config_of(settings_mod.Settings(data, argv=(), environ={}))
        self.assertEqual((found.host, found.port, found.password, found.tls), ("10.0.0.7", 6379, "kept", "off"))
        # The page's value never holds the password; the API shows the address without it.
        view = settings_mod.Settings(data, argv=(), environ={"OPENDMT3_CACHE": "redis://:pw@c.example"}).view()
        shown = [v for v in view["groups"]["cache"] if v["key"] == "cache.url"][0]["value"]
        self.assertEqual(shown, "redis://c.example:6379/0 (password set)")

    def test_the_releases_taken_and_the_one_needed(self):
        # CACHE-03
        self.assertEqual(cache.version_of({"redis_version": "7.2.4"}), ("redis", (7, 2, 4)))
        # Valkey 8 keeps redis_version at 7.2.4 for its clients and says its own apart.
        self.assertEqual(cache.version_of({"redis_version": "7.2.4", "server_name": "valkey",
                                           "valkey_version": "8.1.0"}), ("valkey", (8, 1, 0)))
        self.assertEqual(cache.too_old("redis", (6, 0, 20)), "Redis 6.2 or later")
        self.assertIsNone(cache.too_old("redis", (6, 2, 0)))
        self.assertIsNone(cache.too_old("valkey", (7, 2, 4)))


class CallsTest(unittest.TestCase):

    def setUp(self):
        self.client, self.clock = FakeClient(), Clock()
        self.cache = cache.Cache(cache.Config("cache.example"), "opendmt3:42:", client=self.client, clock=self.clock)

    def test_a_failure_leaves_it_away_until_an_ask_in_the_background_is_answered(self):
        # CACHE-04: no page's call tries a cache that is away (a host that is gone can hold its name's lookup for many
        # seconds, which no wait of a call bounds): before, one did after each pause, holding a page each time.
        self.assertTrue(self.cache.set("lists:home", b"[1]", 300))
        self.assertEqual(self.cache.get("lists:home"), b"[1]")
        self.assertEqual(self.client.data, {"opendmt3:42:lists:home": b"[1]"})
        self.client.down = True
        with self.assertLogs("opendmt3.server", "WARNING") as logged:
            self.assertIsNone(self.cache.get("lists:home"))
            self.assertFalse(self.cache.state()["up"])
            # Answering again, and an hour later: still no page's call asks it.
            self.client.down = False
            self.clock.now += 3600
            self.assertIsNone(self.cache.get("lists:home"))
            self.client.down = True
            self.assertFalse(self.cache.ask())
        # Said once, not at each failure.
        self.assertEqual(len(logged.output), 1)
        self.client.down = False
        with self.assertLogs("opendmt3.server", "INFO") as logged:
            self.assertTrue(self.cache.ask())
        self.assertIn("answers again", logged.output[0])
        self.assertEqual((self.cache.get("lists:home"), self.cache.state()["up"]), (b"[1]", True))
        # Away again within a minute of coming back (it answers an ask and no call): left alone for a minute.
        self.client.down = True
        with self.assertLogs("opendmt3.server", "WARNING"):
            self.cache.get("lists:home")
        self.client.down = False
        self.assertFalse(self.cache.ask())
        self.clock.now += cache.REFUSED
        with self.assertLogs("opendmt3.server", "INFO"):
            self.assertTrue(self.cache.ask())

    def test_a_cache_that_answers_but_refuses_a_write_is_read_on_and_says_why(self):
        # CACHE-26: its memory full and set to keep what it has. Before, each write marked the whole cache away for 5 s
        # to 30 s, so nothing was read from it either, the log said it away and back over and over, and the Server tab
        # that it did not answer.
        from opendmt3.server.web import strings
        self.cache.set("lists:home", b"[1]", 300)
        self.client.full = True
        with self.assertLogs("opendmt3.server", "WARNING") as logged:
            self.assertIsNone(self.cache.set("lists:songs", b"[2]", 300))
            self.assertIsNone(self.cache.set("lists:songs", b"[2]", 300))
            self.assertEqual(self.cache.get("lists:home"), b"[1]")
            # Tried again after a minute, and refused again: not said again.
            self.clock.now += cache.REFUSED
            self.assertIsNone(self.cache.set("lists:songs", b"[2]", 300))
        self.assertEqual((len(logged.output), len(self.client.asked), cache.UP.value()), (1, 3, 1))
        found = self.cache.state()
        self.assertEqual((found["up"], found["refused"]["code"]), (True, "full"))
        for language in ("en", "ko"):
            self.assertIn("allkeys-lru", strings.words(language)("cache.refusal.full"))
        self.client.full = False
        self.clock.now += cache.REFUSED
        with self.assertLogs("opendmt3.server", "INFO"):
            self.assertTrue(self.cache.set("lists:songs", b"[2]", 300))
        self.assertIsNone(self.cache.state()["refused"])
        # The sheet's check of such a cache says the same.
        self.assertEqual(cache._why(OutOfMemoryError("command not allowed"))[0], "full")
        self.assertEqual(cache._why(ResponseError("READONLY You can't write against a read only replica."))[0],
                         "read_only")

    def test_a_process_whose_pages_never_ask_it_still_says_how_the_cache_is(self):
        # CACHE-14: keep() asks the cache every KEEP_SECONDS, and every AWAY_SECONDS while it does not answer, so the
        # gauge says it away while it is down and answering within seconds of its return. Before, only the pages' calls
        # set it: a game service, whose pages never ask the cache, said 1 for good after the cache had gone away.
        import asyncio
        said, waits = [], []
        # Between the keeper's asks: the cache goes down, stays down, then answers.
        steps = [lambda: setattr(self.client, "down", True), lambda: None,
                 lambda: setattr(self.client, "down", False)]

        async def sleep(seconds):
            waits.append(seconds)
            if len(waits) > len(steps):
                # The run's stop: the keeper ends with its task.
                raise asyncio.CancelledError()
            steps[len(waits) - 1]()

        async def ask():
            # The keeper's ask, made here on the loop (the server's runs it on a worker thread).
            self.cache.ask()
            said.append(cache.UP.value())

        # Named at the start (its release answered then): the keeper's steady pace.
        self.cache.server = "Redis 7.2.1"
        with self.assertLogs("opendmt3.server", "INFO"):
            with self.assertRaises(asyncio.CancelledError):
                asyncio.run(cache.keep(self.cache, sleep=sleep, ask=ask))
        self.assertEqual(said, [1, 0, 0, 1])
        self.assertEqual(waits, [cache.KEEP_SECONDS, cache.AWAY_SECONDS, cache.AWAY_SECONDS, cache.KEEP_SECONDS])
        # Another release answers now than before it went: named by it.
        self.assertEqual(self.cache.server, "Redis 7.4.2")

    def test_a_cache_that_has_not_answered_yet_is_asked_every_few_seconds(self):
        # CACHE-24: till the cache has answered once since the start (its release named), the keeper asks every
        # AWAY_SECONDS, then every KEEP_SECONDS: a cache that comes up after the server (a cluster starts both at once)
        # is said answering within seconds. Before, the gauge said 0 a whole KEEP_SECONDS more (on kind, the game and
        # admin services' still said 0 13 s after their start, the site's, asked by a page, 1).
        import asyncio
        said, waits = [], []
        self.client.down = True

        async def sleep(seconds):
            waits.append(seconds)
            if len(waits) == 1:
                # The cache up by the second ask.
                self.client.down = False
            if len(waits) > 4:
                raise asyncio.CancelledError()

        async def ask():
            self.cache.ask()
            said.append(cache.UP.value())

        with self.assertLogs("opendmt3.server", "INFO"):
            with self.assertRaises(asyncio.CancelledError):
                asyncio.run(cache.keep(self.cache, sleep=sleep, ask=ask))
        self.assertEqual(said, [0, 1, 1, 1, 1])
        self.assertEqual(self.cache.server, "Redis 7.4.2")
        self.assertEqual(waits, [cache.AWAY_SECONDS] + [cache.KEEP_SECONDS] * 4)

    def test_every_service_knows_what_the_cache_refuses_and_that_it_takes_it_again(self):
        # CACHE-27: the keeper's ask makes the lists' calls too, on a key of its own. Before, each service knew only
        # what its own pages had met: in a split the Data tile (the admin service's) said "answering" while the site's
        # writes were refused, and "its memory is full" for as long as no list was made there after the owner had
        # given it more.
        self.assertTrue(self.cache.ask())
        self.assertIsNone(self.cache.state()["refused"])
        self.client.full = True
        with self.assertLogs("opendmt3.server", "WARNING") as logged:
            self.assertTrue(self.cache.ask())
        self.assertIn("answers but refuses set", logged.output[0])
        self.assertEqual((self.cache.up, self.cache.state()["refused"]["code"]), (True, "full"))
        self.client.full = False
        # Left alone for its minute as any call's, then taken again.
        self.assertTrue(self.cache.ask())
        self.assertIsNotNone(self.cache.state()["refused"])
        self.clock.now += cache.REFUSED
        with self.assertLogs("opendmt3.server", "INFO"):
            self.assertTrue(self.cache.ask())
        self.assertIsNone(self.cache.state()["refused"])
        self.assertEqual(self.client.expiry["opendmt3:42:asked"], int(cache.KEEP_SECONDS))

    def test_no_page_asks_a_running_servers_cache_before_its_keeper_has_and_a_stop_waits_for_neither(self):
        # CACHE-28: a running server's cache (start()) is not used until the keeper's first ask is answered, and a stop
        # leaves an ask in flight behind. Before, a page at the start looked its host's name up itself (8 s where its
        # name's server took 8), and a stop waited for the keeper's lookup (17 s of 20).
        import asyncio
        import threading
        import time
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data, True)
        settings = settings_mod.Settings(data, argv=(), environ={"OPENDMT3_CACHE": "redis://cache.example:6379/0"})
        running = cache.start(settings, lambda: db.connect(os.path.join(data, "openDMT3.sqlite")))
        running._client = self.client
        self.assertEqual((running.get("lists:home"), running.up, running.state()["asked"], cache.UP.value()),
                         (None, False, False, 0))
        self.assertTrue(running.ask())
        self.assertEqual((running.up, running.state()["asked"], cache.UP.value()), (True, True, 1))
        # A cache that does not answer the first ask is away, said once.
        late = cache.start(settings, lambda: db.connect(os.path.join(data, "openDMT3.sqlite")))
        late._client = self.client
        self.client.down = True
        with self.assertLogs("opendmt3.server", "WARNING"):
            self.assertFalse(late.ask())
        self.assertEqual((late.state()["asked"], late.up), (True, False))
        # The ask of a name that takes its time, as the server stops.
        asked, go = threading.Event(), threading.Event()
        self.addCleanup(go.set)
        late.ask = lambda: (asked.set(), go.wait(30))

        async def run():
            keeper = asyncio.ensure_future(cache.keep(late))
            await asyncio.to_thread(asked.wait, 10)
            keeper.cancel()
        started = time.monotonic()
        asyncio.run(run())
        self.assertLess(time.monotonic() - started, 5)

    def test_a_cache_not_up_at_the_start_is_named_and_checked_once_it_answers(self):
        # CACHE-21: the start's own ask of its release (hello) meets a cache that is not up yet (a pod starting beside
        # the server): the next asks are for its release again until it answers, so it is named and its release
        # checked; then pings. Before, a cache that missed the start's ask stayed unnamed for good (the Server tab
        # called a Valkey "Redis"), and a release too old was never refused.
        self.client.down = True
        with self.assertLogs("opendmt3.server", "WARNING"):
            self.assertFalse(self.cache.hello())
        self.assertIsNone(self.cache.server)
        self.client.down = False
        asked = []
        self.client.info = lambda section=None, real=self.client.info: asked.append("info") or real(section)
        self.client.ping = lambda real=self.client.ping: asked.append("ping") or real()
        with self.assertLogs("opendmt3.server", "INFO"):
            self.assertTrue(self.cache.ask())
        self.assertEqual((asked, self.cache.server), (["info"], "Redis 7.4.2"))
        self.assertTrue(self.cache.ask())
        self.assertEqual(asked, ["info", "ping"])
        # A release too old that missed the start: refused at its first answer, never used after.
        old = FakeClient()
        old.release = {"redis_version": "6.0.20"}
        old.down = True
        late = cache.Cache(cache.Config("cache.example"), "opendmt3:42:", client=old, clock=self.clock)
        with self.assertLogs("opendmt3.server", "WARNING"):
            late.hello()
        old.down = False
        with self.assertLogs("opendmt3.server", "WARNING") as logged:
            late.ask()
        self.assertIn("older than openDMT3 takes", logged.output[-1])
        self.assertIsNone(late.get("lists:home"))

    def test_a_limits_counter_keeps_its_window_and_a_reset_deletes_this_servers_keys_alone(self):
        # CACHE-05
        self.assertEqual([self.cache.incr("door:192.0.2.7", 60) for _ in range(3)], [1, 2, 3])
        self.assertEqual(self.client.expiry["opendmt3:42:door:192.0.2.7"], 60)
        self.client.data["opendmt3:77:lists:home"] = b"another server's"
        self.cache.set("lists:home", b"[1]", 300)
        self.assertEqual(self.cache.delete_all(), 2)
        self.assertEqual(list(self.client.data), ["opendmt3:77:lists:home"])


class CheckTest(unittest.TestCase):

    def test_each_check_in_its_order_the_first_refusal_ending_them_with_its_next_step(self):
        # CACHE-07: every check passed; a wrong password; none given; a release too old; a user without the rights
        # (the ACL command to paste, no password in it); events refused; a name, a refused port (their codes).
        def run(client, password=None, user=None):
            return cache.check(cache.Config("cache.example", password=password, user=user), "opendmt3:42:",
                               client=client)
        found = run(FakeClient())
        self.assertEqual([(r["key"], r["ok"]) for r in found["rows"]],
                         [(key, True) for key in cache.CHECKS])
        self.assertEqual((found["name"], found["version"]), ("redis", "7.4.2"))
        refused = FakeClient()
        refused.refuse = "ping"
        rows = run(refused, password="wrong")["rows"]
        self.assertEqual([(r["key"], r["ok"], r["code"]) for r in rows],
                         [("reach", True, None), ("sign_in", False, "wrong_password")])
        self.assertEqual(run(refused)["rows"][-1]["code"], "password_needed")
        old = FakeClient()
        old.release = {"redis_version": "6.0.20"}
        row = run(old)["rows"][-1]
        self.assertEqual((row["key"], row["code"], row["values"]["needed"]), ("version", "too_old", "Redis 6.2 or later"))
        limited = FakeClient()
        limited.refuse = "subscribe"
        row = run(limited, user="dj", password="secret")["rows"][-1]
        self.assertEqual((row["key"], row["code"]), ("events", "rights"))
        self.assertEqual(row["command"], "ACL SETUSER dj on >PASSWORD resetchannels ~opendmt3:* &opendmt3:* " +
                         " ".join(cache.RIGHTS))
        # An address with a database's number signs in with a SELECT too.
        self.assertIn(" +select ", row["command"])
        self.assertNotIn("secret", row["command"])
        # What a failed connection says, by its error.
        import socket
        self.assertEqual(cache._why(socket.gaierror(-2, "Name or service not known"))[0], "name")
        self.assertEqual(cache._why(ConnectionRefusedError(111, "Connection refused"))[0], "refused")
        self.assertEqual(cache._why(Exception("NOPERM this user has no permissions"))[0], "rights")

    def test_the_servers_own_check_says_each_check_in_a_line(self):
        # CACHE-16: --cache-check, the check ./dmt3 cache on runs before it keeps a cache: the address given, its
        # password the deployment's; each check a line in the sheet's English words; a refusal with its words, its
        # ACL command and the rest not tried, exit 1; no cache named, or an address that names none, exit 2.
        import contextlib
        import io
        from opendmt3.server import __main__ as server_cli
        from opendmt3.server.web import strings
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data, True)
        settings = settings_mod.Settings(data, argv=(), environ={"OPENDMT3_CACHE_PASSWORD": "made-up-pw"})
        asked = []

        def run(url, client, run_settings=settings):
            out, err = io.StringIO(), io.StringIO()

            def check(config, prefix):
                # The check itself on the stand-in client: what it was given kept for the test.
                asked.append((config.host, config.password, prefix))
                return cache.check(config, prefix, client=client)
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = server_cli.cache_check_command(run_settings, url, check=check)
            return code, out.getvalue(), err.getvalue()
        code, out, err = run("redis://cache:6379/0", FakeClient())
        self.assertEqual(code, 0)
        self.assertEqual(asked[-1], ("cache", "made-up-pw", "opendmt3:check:"))
        self.assertEqual(out.splitlines(), ["Checking the cache at redis://cache:6379/0 (password set)",
                                            "  ok    Answers at its address", "  ok    Signs in",
                                            "  ok    Its release: Redis 7.4.2",
                                            "  ok    Writes, reads and deletes its keys", "  ok    Passes events on",
                                            "The cache passed every check."])
        self.assertNotIn("made-up-pw", out + err)
        limited = FakeClient()
        limited.refuse = "subscribe"
        code, out, err = run("redis://dj@cache:6379/0", limited)
        self.assertEqual(code, 1)
        lines = out.splitlines()
        self.assertTrue(lines[-2].startswith("  FAIL  Passes events on: This user may not do what openDMT3 needs"))
        self.assertEqual(lines[-1], "        As the cache's admin: ACL SETUSER dj on >PASSWORD resetchannels "
                                    "~opendmt3:* &opendmt3:* " + " ".join(cache.RIGHTS))
        self.assertTrue(err.startswith("refused: Passes events on: This user may not do"))
        refused = FakeClient()
        refused.refuse = "ping"
        code, out, _ = run("redis://cache:6379/0", refused)
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines()[-3:], ["  --    Its release: not tried yet",
                                                 "  --    Writes, reads and deletes its keys: not tried yet",
                                                 "  --    Passes events on: not tried yet"])
        # On a system shown in Korean, the sheet's Korean words; the marks, the release and the ACL command as they are.
        with mock.patch("opendmt3.core.language.terminal", return_value="ko"):
            code, out, _ = run("redis://cache:6379/0", FakeClient())
            self.assertEqual(code, 0)
            lines = out.splitlines()
            self.assertEqual(lines[0], "캐시 확인: redis://cache:6379/0 (비밀번호 설정됨)")
            self.assertEqual(lines[3], "  ok    " + strings.words("ko")("cache.check.version") + ": Redis 7.4.2")
            self.assertEqual(lines[-1], "캐시가 모든 확인을 통과했습니다.")
            code, out, err = run("redis://dj@cache:6379/0", limited)
            self.assertEqual(code, 1)
            self.assertIn("ACL SETUSER dj on >PASSWORD resetchannels", out.splitlines()[-1])
            self.assertTrue(err.startswith("할 수 없습니다. "), err)
        # No cache named (no address, none in the settings), and an address that names none: 2, nothing asked.
        before = len(asked)
        code, _, err = run("", FakeClient(), settings_mod.Settings(data, argv=(), environ={}))
        self.assertEqual((code, err), (2, "refused: no cache is set (OPENDMT3_CACHE, or the admin's Server tab "
                                          "names one)\n"))
        code, _, err = run("http://cache:6379/0", FakeClient())
        self.assertEqual(code, 2)
        self.assertEqual(err, "refused: A cache's address starts with redis:// or rediss:// (TLS).\n")
        self.assertEqual(len(asked), before)
        # The settings' own cache when no address is given (the running server's, in its container).
        code, out, _ = run("", FakeClient(), settings_mod.Settings(data, argv=(), environ={
            "OPENDMT3_CACHE": "redis://cache:6379/0", "OPENDMT3_CACHE_PASSWORD": "made-up-pw"}))
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[0], "Checking the cache at redis://cache:6379/0 (password set)")
        # The flag: with an address, or alone for the settings' own.
        parser = server_cli.parser()
        self.assertEqual(parser.parse_args(["--cache-check", "redis://cache:6379/0"]).cache_check,
                         "redis://cache:6379/0")
        self.assertEqual(parser.parse_args(["--cache-check"]).cache_check, "")
        self.assertIsNone(parser.parse_args([]).cache_check)


class SharedListsTest(unittest.TestCase):

    def test_a_list_made_by_one_service_is_read_by_another_exactly_and_made_again_while_the_cache_is_away(self):
        # CACHE-09: two services' lists on one cache: the second reads the first's (make not called), the same value
        # (tuples, numbers as keys, frozen); the cache away: each makes its own, nothing fails. A split's services
        # (records.share), as only they share.
        from opendmt3.server.services import files, records
        from opendmt3.server.web import cache as lists
        records.share(True)
        self.addCleanup(records.share, False)
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data, True)
        connection = db.connect(os.path.join(data, "openDMT3.sqlite"))
        self.addCleanup(connection.close)
        client = FakeClient()
        shared = cache.Cache(cache.Config("cache.example"), "opendmt3:42:", client=client)
        made = []
        value = {"rows": [(1, "NOVA", 990000), (2, "RIO", 980000)], "by_song": {56: [1, 2]}, "total": 2.5,
                 "record": b"\x00\x01made-up\xff"}

        def make():
            made.append(1)
            return value
        first, second = lists.Lists(), lists.Lists()
        first.shared = second.shared = shared
        found = first.get(connection, ("rankings", 0), make)
        self.assertEqual(len(made), 1)
        again = second.get(connection, ("rankings", 0), make)
        self.assertEqual(len(made), 1, "the second service made it again")
        self.assertEqual(again, found)
        self.assertEqual((again["rows"][0], list(again["by_song"])), ((1, "NOVA", 990000), [56]))
        self.assertIsInstance(again, files.FrozenDict)
        # Away: the third makes its own, as without a cache.
        client.down = True
        third = lists.Lists()
        third.shared = shared
        with self.assertLogs("opendmt3.server", "WARNING"):
            self.assertEqual(third.get(connection, ("rankings", 0), make), found)
        self.assertEqual(len(made), 2)
        # What the cache cannot give back exactly is made and kept here alone.
        self.assertRaises(TypeError, cache.encode, {"when": object()})
        self.assertEqual(cache.decode(cache.encode(value)), value)
        # Bytes under the list's key that are no list of this server's (cut, another program's): made again, put back.
        client.down = False
        shared.ask()
        key = [k for k in client.data if ":lists:" in k][0]
        for other in (b"", b"5", b"\xff", b"{}", b"[1,2]", b'[{"\\u0000d":5}]', b'[{"\\u0000b":7}]', b"[" * 100000):
            client.data[key] = other
            fourth = lists.Lists()
            fourth.shared = shared
            self.assertEqual(fourth.get(connection, ("rankings", 0), make), found, other[:20])
        self.assertEqual(len(made), 10)
        # Another version of openDMT3 on the same cache (a cluster moving to the next one): never its lists.
        with mock.patch("opendmt3.__version__", "99.0.0"):
            fifth = lists.Lists()
            fifth.shared = shared
            fifth.get(connection, ("rankings", 0), make)
        self.assertEqual(len(made), 11)

    def test_one_process_keeps_its_lists_itself_and_a_start_never_reads_the_last_ones(self):
        # CACHE-22: one process (no split: records not shared) counts its changes itself, from 0 at each start. Its
        # lists go nowhere but its own memory, so its next start never reads one kept under the same count but made
        # before changes it does not show. Before, a player renamed, then the server started again within the 300 s:
        # the rankings came back from the cache with the old name.
        from opendmt3.server.services import records
        from opendmt3.server.web import cache as lists
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data, True)
        connection = db.connect(os.path.join(data, "openDMT3.sqlite"))
        self.addCleanup(connection.close)
        client = FakeClient()
        shared = cache.Cache(cache.Config("cache.example"), "opendmt3:42:", client=client)
        before = records.changes()
        # The count put back as it was whatever happens below (other tests' lists follow it).
        self.addCleanup(lambda: records._changes.__setitem__(0, max(records._changes[0], before + 1)))
        first = lists.Lists()
        first.shared = shared
        self.assertEqual(first.get(connection, ("rankings", 0), lambda: ["NOVA"]), ["NOVA"])
        # Renamed (the count moves on), then the process started again: its count from where the first list's was.
        records.changed()
        records._changes[0] = before
        again = lists.Lists()
        again.shared = shared
        self.assertEqual(again.get(connection, ("rankings", 0), lambda: ["NOVA-X"]), ["NOVA-X"])
        self.assertEqual([k for k in client.data if ":lists:" in k], [], "one process put its lists in the cache")


class IdentityTest(unittest.TestCase):

    def test_the_databases_number_is_made_once_and_kept(self):
        # CACHE-06: the prefix's number, one for the database whoever asks first.
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data, True)
        first, second = (db.connect(os.path.join(data, "openDMT3.sqlite")) for _ in range(2))
        try:
            made = state.identity(first)
            self.assertEqual(state.identity(second), made)
            self.assertLess(made, 2 ** 48)
        finally:
            first.close()
            second.close()


if __name__ == "__main__":
    unittest.main()
