"""OPS: the metrics' registry (its text read back by a parser of the format's rules), the operations listener's
answers (live, ready and not, the metrics off, on, behind a token; what is no request of its), a run's readiness and
gauges on a real game server, and the site's requests counted by their route's template."""

import asyncio
import math
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from opendmt3.server import metrics, ops
from tests.server.test_web import WEB, WebBase

# A sample line of the text format: a name, its labels, its value.
SAMPLE = re.compile(r'^([a-zA-Z_:][a-zA-Z0-9_:]*)(\{((?:[a-zA-Z_][a-zA-Z0-9_]*="(?:[^"\\]|\\.)*",?)*)\})? (\S+)$')
LABEL = re.compile(r'([a-zA-Z_][a-zA-Z0-9_]*)="((?:[^"\\]|\\.)*)"')


def parse(text):
    """The text format read back as Prometheus reads it: {family: {"type", "help", "samples": [(name, labels,
    value)]}}, each rule of the format checked on the way (a family's HELP and TYPE before its samples, once; each
    sample's name its family's, or a histogram's _bucket, _sum, _count; values numbers; the text ends in a newline)."""
    assert text.endswith("\n"), "the text ends in a newline"
    families, current = {}, None
    for line in text.splitlines():
        if line.startswith("# HELP "):
            name = line.split(" ", 3)[2]
            assert name not in families, "%s said twice" % name
            families[name] = {"help": line.split(" ", 3)[3], "type": None, "samples": []}
            current = name
        elif line.startswith("# TYPE "):
            _, _, name, kind = line.split(" ")
            assert name == current and families[name]["type"] is None, line
            assert kind in ("counter", "gauge", "histogram"), line
            families[name]["type"] = kind
        else:
            found = SAMPLE.match(line)
            assert found, "not a sample: %r" % line
            name, labels, value = found.group(1), dict(LABEL.findall(found.group(3) or "")), found.group(4)
            base = re.sub(r"_(bucket|sum|count)$", "", name) if families[current]["type"] == "histogram" else name
            assert base == current, "%s is not of %s" % (name, current)
            families[current]["samples"].append((name, labels, float(value.replace("+Inf", "inf"))))
    return families


class RegistryTest(unittest.TestCase):

    def test_the_text_reads_back_by_the_formats_rules(self):
        # OPS-01
        registry = metrics.Registry()
        logins = registry.counter("opendmt3_card_logins_total", "Card logins by their result.", ("result",))
        logins.inc(result="ok")
        logins.inc(2, result="ok")
        logins.inc(result="unknown")
        registry.gauge("opendmt3_game_links", "Links now.").set(3)
        odd = registry.gauge("opendmt3_odd", "A label's value with \\ and \" and a newline.", ("words",))
        odd.set(1, words='a "quoted"\\ line\nnext')
        seconds = registry.histogram("opendmt3_login_seconds", "Logins' times.", buckets=(0.01, 0.1, 1))
        for value in (0.005, 0.05, 0.05, 5):
            seconds.observe(value)
        registry.gauge("opendmt3_nothing_yet", "No sample yet.")
        found = parse(registry.render())
        self.assertEqual(found["opendmt3_card_logins_total"]["type"], "counter")
        self.assertEqual(sorted((s[1]["result"], s[2]) for s in found["opendmt3_card_logins_total"]["samples"]),
                         [("ok", 3.0), ("unknown", 1.0)])
        self.assertEqual(found["opendmt3_game_links"]["samples"], [("opendmt3_game_links", {}, 3.0)])
        # The escapes come back as the value was.
        words = found["opendmt3_odd"]["samples"][0][1]["words"]
        self.assertEqual(words.encode().decode("unicode_escape"), 'a "quoted"\\ line\nnext')
        # A histogram's buckets are cumulative, +Inf holds them all and equals the count; the sum is the values'.
        samples = {(s[0], s[1].get("le")): s[2] for s in found["opendmt3_login_seconds"]["samples"]}
        self.assertEqual([samples[("opendmt3_login_seconds_bucket", le)] for le in ("0.01", "0.1", "1", "+Inf")],
                         [1, 3, 3, 4])
        self.assertEqual(samples[("opendmt3_login_seconds_count", None)], 4)
        self.assertTrue(math.isclose(samples[("opendmt3_login_seconds_sum", None)], 5.105))
        self.assertEqual(found["opendmt3_nothing_yet"]["samples"], [])

    def test_a_family_keeps_its_shape_and_its_rules(self):
        # OPS-02
        registry = metrics.Registry()
        with self.assertRaises(ValueError):
            registry.counter("opendmt3_logins", "A counter's name ends in _total.")
        family = registry.counter("opendmt3_x_total", "X.", ("a",))
        self.assertIs(registry.counter("opendmt3_x_total", "X.", ("a",)), family)
        with self.assertRaises(ValueError):
            registry.gauge("opendmt3_x_total", "Another kind.")
        with self.assertRaises(ValueError):
            family.inc(b="1")
        with self.assertRaises(ValueError):
            family.inc(-1, a="1")
        with self.assertRaises(ValueError):
            registry.histogram("opendmt3_h", "le is its own.", ("le",))

    def test_a_collector_that_fails_never_breaks_the_scrape(self):
        registry = metrics.Registry()
        gauge = registry.gauge("opendmt3_read", "Read when asked.")
        registry.collect(lambda: gauge.set(7))
        registry.collect(lambda: 1 / 0)
        self.assertIn("opendmt3_read 7\n", registry.render())

    def test_the_process_families_are_in_the_processs_registry(self):
        # OPS-11
        found = parse(metrics.REGISTRY.render())
        self.assertEqual(found["process_cpu_seconds_total"]["type"], "counter")
        self.assertGreater(found["process_start_time_seconds"]["samples"][0][2], 1.7e9)
        # The resident memory on the systems that tell it: Linux's resident set, Windows' working set (asked by the
        # system's name: under Wine a Windows program sees Linux's /proc/self/statm, and read none of it).
        if sys.platform.startswith("linux") or sys.platform == "win32":
            self.assertGreater(found["process_resident_memory_bytes"]["samples"][0][2], 1e6)


async def ask(port, request):
    """One request as bytes to the listener on this PC, its whole answer: (status, headers, body)."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(request)
    await writer.drain()
    answer = await reader.read()
    writer.close()
    head, _, body = answer.partition(b"\r\n\r\n")
    lines = head.decode("latin-1").split("\r\n")
    headers = dict(line.split(": ", 1) for line in lines[1:])
    return int(lines[0].split(" ")[1]), headers, body.decode("utf-8")


def get(port, path, *headers):
    return ask(port, ("GET %s HTTP/1.1\r\nHost: x\r\n%s\r\n" % (path, "".join(h + "\r\n" for h in headers))).encode())


class ListenerTest(unittest.TestCase):

    def run_with(self, check, **kw):
        async def go():
            registry = metrics.Registry()
            registry.counter("opendmt3_seen_total", "Seen.").inc()
            listener = await ops.Ops("127.0.0.1", 0, registry=registry, **kw).start()
            try:
                return await check(listener.port, listener)
            finally:
                await listener.close()
        return asyncio.run(go())

    def test_live_and_ready_answer_and_not_ready_says_why(self):
        # OPS-03
        async def check(port, _):
            live = await get(port, "/health/live")
            ready = await get(port, "/health/ready")
            return live, ready
        live, ready = self.run_with(check, ready=lambda: None)
        self.assertEqual((live[0], live[2]), (200, "live\n"))
        self.assertEqual((ready[0], ready[2]), (200, "ready\n"))
        _, ready = self.run_with(check, ready=lambda: "the database does not answer")
        self.assertEqual((ready[0], ready[2]), (503, "not ready: the database does not answer\n"))
        # A check that does not end in time, or that fails, is not ready either.
        with mock.patch.object(ops, "READY_SECONDS", 0.2):
            _, ready = self.run_with(check, ready=lambda: __import__("time").sleep(1))
        self.assertEqual(ready[0], 503)
        self.assertIn("did not answer within", ready[2])
        _, ready = self.run_with(check, ready=lambda: 1 / 0)
        self.assertEqual(ready[0], 503)
        self.assertIn("ZeroDivisionError", ready[2])

    def test_the_metrics_off_on_and_behind_a_token(self):
        # OPS-04
        async def check(port, listener):
            return [await get(port, "/metrics"), await get(port, "/metrics", "Authorization: Bearer wrong-token"),
                    await get(port, "/metrics", "Authorization: Bearer Tok-Made-Up-1"),
                    await get(port, "/metrics", "authorization: bearer Tok-Made-Up-1"), listener.last_scrape]
        off = self.run_with(check)
        self.assertEqual([a[0] for a in off[:4]], [404, 404, 404, 404])
        self.assertIsNone(off[4])
        on = self.run_with(check, metrics_on=True)
        self.assertEqual(on[0][0], 200)
        self.assertEqual(on[0][1]["Content-Type"], metrics.CONTENT_TYPE)
        self.assertIn("opendmt3_seen_total 1\n", on[0][2])
        token = self.run_with(check, metrics_on=True, token="Tok-Made-Up-1")
        self.assertEqual([a[0] for a in token[:4]], [401, 401, 200, 200])
        self.assertEqual(token[0][1]["WWW-Authenticate"], 'Bearer realm="metrics"')
        self.assertNotIn("Tok-Made-Up-1", token[1][2])
        self.assertIsNotNone(token[4])

    def test_what_is_no_request_of_its_gets_its_refusal(self):
        # OPS-05
        async def check(port, _):
            return [await ask(port, b"POST /metrics HTTP/1.1\r\nHost: x\r\n\r\n"),
                    await ask(port, b"nonsense\r\n\r\n"),
                    await ask(port, b"GET /health/live HTTP/1.1\r\nX: " + b"a" * 9000 + b"\r\n\r\n"),
                    await get(port, "/"), await ask(port, b"HEAD /health/live HTTP/1.1\r\nHost: x\r\n\r\n"),
                    await get(port, "/health/live?probe=1")]
        post, nonsense, big, root, head, query = self.run_with(check)
        self.assertEqual((post[0], post[1]["Allow"]), (405, "GET, HEAD"))
        self.assertEqual(nonsense[0], 400)
        self.assertEqual(big[0], 431)
        self.assertEqual(root[0], 404)
        self.assertEqual((head[0], head[1]["Content-Length"], head[2]), (200, "5", ""))
        self.assertEqual(query[0], 200)

    def test_a_head_that_never_comes_is_let_go(self):
        async def check(port, _):
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.write(b"GET /health/live HTTP/1.1\r\n")
            answer = await asyncio.wait_for(reader.read(), 3)
            writer.close()
            return answer
        with mock.patch.object(ops, "HEAD_SECONDS", 0.2):
            self.assertTrue(self.run_with(check).startswith(b"HTTP/1.1 408 "))


class RunTest(unittest.TestCase):
    """A run's readiness and gauges on a real game server and its database file."""

    def setUp(self):
        self.data = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.data)

    def test_a_run_is_ready_once_its_game_listens_and_its_database_is_at_its_version(self):
        # OPS-06
        from opendmt3.server import __main__ as main, db
        from opendmt3.server.server import GameServer

        async def go():
            path = os.path.join(self.data, "openDMT3.sqlite")
            connection = db.connect(path)
            game = GameServer("127.0.0.1", 0)
            seen = [main.ready_check(db.SQLiteDatabase(path), game)]
            await game.start()
            args = main.parser().parse_args(["--data", self.data, "--ops-port", "0", "--metrics"])
            # Port 0 is "none" for the command line: a free port of the system's for the test.
            args.ops_port = free_port()
            listener, measure = await main.start_ops(args, self.data, game, None)
            try:
                seen.append(main.ready_check(db.SQLiteDatabase(path), game))
                seen.append(await get(listener.port, "/health/ready"))
                seen.append(parse((await get(listener.port, "/metrics"))[2]))
                connection.execute("PRAGMA user_version=%d" % (db.VERSION + 1))
                seen.append(main.ready_check(db.SQLiteDatabase(path), game))
            finally:
                await listener.close()
                metrics.REGISTRY.forget(measure)
                await game.close()
                connection.close()
            return seen
        before, ready, answer, found, newer = asyncio.run(go())
        self.assertEqual(before, "the game's port does not listen")
        self.assertIsNone(ready)
        self.assertEqual(answer[0], 200)
        self.assertEqual(found["opendmt3_game_links"]["samples"][0][2], 0)
        self.assertEqual(found["opendmt3_db_thread_queue"]["samples"][0][2], 0)
        build = found["opendmt3_build_info"]["samples"][0][1]
        self.assertEqual((build["service"], build["database"]), ("all", "sqlite"))
        self.assertIn("this server's is", newer)

    def test_a_port_the_runs_other_listeners_have_keeps_the_operations_listener_off(self):
        from opendmt3.server import __main__ as main
        from opendmt3.server.server import GameServer
        args = main.parser().parse_args(["--web-port", "4729"])

        async def go():
            with self.assertLogs("opendmt3.server", "WARNING") as said:
                listener, measure = await main.start_ops(args, self.data, GameServer("127.0.0.1", 0), None)
            metrics.REGISTRY.forget(measure)
            return listener, said.output
        listener, said = asyncio.run(go())
        self.assertIsNone(listener)
        self.assertIn("one of this server's own", said[0])

    def test_the_command_line_and_the_settings_give_the_ports_flags(self):
        from opendmt3.server import __main__ as main, settings as st
        args = main.parser().parse_args(["--ops-port", "4800", "--ops-host", "0.0.0.0"])
        self.assertEqual((args.ops_port, args.ops_host, args.metrics), (4800, "0.0.0.0", False))
        settings = st.Settings(self.data, argv=["--metrics"], environ={"OPENDMT3_OPS_PORT": "4801"})
        st.apply(args, settings)
        self.assertEqual((args.ops_port, args.ops_host, args.metrics), (4801, "127.0.0.1", True))


def free_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class DashboardTest(unittest.TestCase):

    def test_the_dashboard_reads_only_families_the_server_has(self):
        # OPS-09
        import json
        # Every module that adds families, imported as the server's start imports them.
        from opendmt3.server import __main__ as main
        from opendmt3.server.services import spool
        main.game_gauges(None)
        self.assertIn(spool.ENTRIES.name, metrics.REGISTRY.families)
        metrics.build_info("0", "all", "sqlite")
        if WEB:
            from opendmt3.server.web import app
            self.assertIn(app.HTTP_REQUESTS.name, metrics.REGISTRY.families)
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        with open(os.path.join(root, "deploy", "grafana", "opendmt3.json"), encoding="utf-8") as f:
            board = json.load(f)
        names = set()
        for panel in board["panels"]:
            for target in panel["targets"]:
                names |= set(re.findall(r"\b((?:opendmt3|process)_[a-z_]+)", target["expr"]))
        self.assertTrue(names)
        have = set(metrics.REGISTRY.families)
        for name in sorted(names):
            family = re.sub(r"_(bucket|sum|count)$", "", name)
            if not WEB and family.startswith("opendmt3_http_"):
                continue
            self.assertIn(family, have, "the dashboard reads %s, which the server does not have" % name)
        # The panels do not overlap on the dashboard's grid of 24 columns.
        cells = set()
        for panel in board["panels"]:
            g = panel["gridPos"]
            self.assertLessEqual(g["x"] + g["w"], 24, panel["title"])
            for x in range(g["x"], g["x"] + g["w"]):
                for y in range(g["y"], g["y"] + g["h"]):
                    self.assertNotIn((x, y), cells, panel["title"])
                    cells.add((x, y))


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class SiteRequestsTest(WebBase):

    def test_each_request_counts_under_its_routes_template(self):
        # OPS-07
        from opendmt3.server.web import app
        before = {route: app.HTTP_REQUESTS.value(service="site", route=route, method="GET", status=status)
                  for route, status in (("/signin", "2xx"), ("other", "3xx"))}
        self.client.get("/signin")
        # An address no route has: the wall sends the visitor to the sign-in (not followed here).
        self.client.get("/no-such-page-here", follow_redirects=False)
        self.assertEqual(app.HTTP_REQUESTS.value(service="site", route="/signin", method="GET", status="2xx"),
                         before["/signin"] + 1)
        self.assertEqual(app.HTTP_REQUESTS.value(service="site", route="other", method="GET", status="3xx"),
                         before["other"] + 1)
        # A player's page counts under its template, never its number.
        self.make()
        self.sign_in(self.client)
        self.client.get("/dj/1")
        text = metrics.REGISTRY.render()
        self.assertNotIn('route="/dj/1"', text)
        self.assertRegex(text, r'opendmt3_http_requests_total\{service="site",route="/dj/\{[a-z_]+(:int)?\}"')
        self.assertGreater(app.HTTP_SECONDS.count(service="site", route="/signin"), 0)


if __name__ == "__main__":
    unittest.main()
