"""SPLIT-11: the image's health check (opendmt3/server/alive.py), which every service of a split passes: alive when the
operations port's /health/live answers (the game's service has no site), else when the site's /health does, and not
alive when neither does. On made-up listeners on this PC's free ports."""

import http.server
import threading
import unittest

from opendmt3.server import alive
from tests.ports import free_port


class Answering:
    """A listener on 127.0.0.1:`port` answering `path` with 200 and anything else with 404, while in a `with`."""

    def __init__(self, port, path):
        wanted = path

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200 if self.path == wanted else 404)
                self.end_headers()

            def log_message(self, *args):
                pass
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


class AliveTest(unittest.TestCase):

    def test_alive_by_the_operations_port_else_by_the_site_and_not_when_neither_answers(self):
        ops, web = free_port(), free_port()
        environ = {"OPENDMT3_OPS_PORT": str(ops), "OPENDMT3_WEB_PORT": str(web)}
        self.assertEqual(alive.addresses(environ), ["http://127.0.0.1:%d/health/live" % ops,
                                                    "http://127.0.0.1:%d/health" % web])
        # Nothing listening: not alive.
        self.assertFalse(alive.alive(environ, wait=1))
        # The game's service: its operations port alone.
        with Answering(ops, "/health/live"):
            self.assertTrue(alive.alive(environ, wait=1))
        # A run without the operations port: the site's health.
        with Answering(web, "/health"):
            self.assertTrue(alive.alive(environ, wait=1))
        # Something that answers there, but not the health it is asked for: not alive.
        with Answering(ops, "/elsewhere"):
            self.assertFalse(alive.alive(environ, wait=1))


if __name__ == "__main__":
    unittest.main()
