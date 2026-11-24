"""The operations listener (DESIGN 9): what a monitoring system and an orchestrator ask of the server, on a port of its
own (--ops-port, 4729; --ops-host, this PC's loopback by default), with the standard library alone, so it answers
whether or not the site's libraries are there:

  GET /health/live    200 while the process and its event loop answer (never the database: a database away never
                      restarts the server and drops its cabinets)
  GET /health/ready   200 when the database answers at the schema's version and the game's port listens, else 503
                      with the reason
  GET /metrics        the registry (metrics.py) in Prometheus's text format, when the metrics are on (--metrics),
                      with "Authorization: Bearer <token>" when a token is set (OPENDMT3_METRICS_TOKEN); 404 when off

One request a connection (Connection: close), a GET or a HEAD, its head 8 KB at most and read within 5 seconds: what
asks anything else gets its 4xx and the connection's end. The site's own /health on its ports stays as it is.
"""

import asyncio
import hmac
import logging
import time

from opendmt3.server import metrics

# The operations port: below the site's 4730, clear of the admin port's walk upward (4731, then 4732 behind Caddy).
PORT = 4729
# A request's head: at most this many bytes, read within this many seconds.
HEAD_BYTES = 8192
HEAD_SECONDS = 5.0
# How long the readiness check may take before it counts as not ready.
READY_SECONDS = 2.0
REASONS = {200: "OK", 400: "Bad Request", 401: "Unauthorized", 404: "Not Found", 405: "Method Not Allowed",
           408: "Request Timeout", 431: "Request Header Fields Too Large", 503: "Service Unavailable"}

log = logging.getLogger("opendmt3.server.ops")


class Ops:
    """The listener. ready(): a function run on a worker thread, None when ready or the words of why not. metrics_on
    and token: as the run's settings give them (a restart takes a change)."""

    def __init__(self, host="127.0.0.1", port=PORT, ready=None, metrics_on=False, token=None,
                 registry=metrics.REGISTRY):
        self.host = host
        self.port = port
        self.ready = ready
        self.metrics_on = metrics_on
        self.token = token
        self.registry = registry
        self._server = None
        # When /metrics was last read: the loop's clock, and the wall's for the Server tab's "last read".
        self.last_scrape = None
        self.last_scrape_at = None

    async def start(self):
        self._server = await asyncio.start_server(self._client, self.host, self.port, limit=HEAD_BYTES)
        # The port it listens on (the system's pick for port 0, a test's).
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    def listening(self):
        """True while the port takes requests (between start() and close())."""
        return self._server is not None and self._server.is_serving()

    async def close(self):
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def _client(self, reader, writer):
        try:
            status, headers, body, head_only = await self._answer(reader)
            words = body.encode("utf-8")
            lines = ["HTTP/1.1 %d %s" % (status, REASONS[status]), "Content-Length: %d" % len(words),
                     "Connection: close", "Cache-Control: no-store"]
            lines += ["%s: %s" % pair for pair in headers]
            writer.write(("\r\n".join(lines) + "\r\n\r\n").encode("ascii") + (b"" if head_only else words))
            await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            # The asker went away: nothing to answer.
            pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except (ConnectionError, OSError):
                pass

    async def _answer(self, reader):
        """(status, headers, body, a HEAD's) for one request."""
        text = [("Content-Type", "text/plain; charset=utf-8")]
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), HEAD_SECONDS)
        except asyncio.TimeoutError:
            return 408, text, "the request's head did not come\n", False
        except asyncio.LimitOverrunError:
            return 431, text, "the request's head is over %d bytes\n" % HEAD_BYTES, False
        except asyncio.IncompleteReadError:
            raise
        lines = head.decode("latin-1").split("\r\n")
        parts = lines[0].split(" ")
        if len(parts) != 3 or not parts[2].startswith("HTTP/1."):
            return 400, text, "not an HTTP/1 request\n", False
        method, target = parts[0], parts[1]
        head_only = method == "HEAD"
        if method not in ("GET", "HEAD"):
            return 405, text + [("Allow", "GET, HEAD")], "GET or HEAD\n", False
        path = target.split("?", 1)[0]
        fields = {}
        for line in lines[1:]:
            if ":" in line:
                name, value = line.split(":", 1)
                fields[name.strip().lower()] = value.strip()
        if path == "/health/live":
            return 200, text, "live\n", head_only
        if path == "/health/ready":
            why = await self._readiness()
            return (200, text, "ready\n", head_only) if why is None else (503, text, "not ready: %s\n" % why, head_only)
        if path == "/metrics":
            if not self.metrics_on:
                return 404, text, "the metrics are off (--metrics)\n", head_only
            if self.token:
                given = fields.get("authorization", "")
                scheme, _, value = given.partition(" ")
                if scheme.lower() != "bearer" or not hmac.compare_digest(value.strip().encode("utf-8"),
                                                                         self.token.encode("utf-8")):
                    return 401, text + [("WWW-Authenticate", 'Bearer realm="metrics"')], "a token is asked for\n", \
                        head_only
            loop = asyncio.get_running_loop()
            # The rendering on a worker thread: a collector that reads (the process's memory) never holds the loop.
            body = await loop.run_in_executor(None, self.registry.render)
            self.last_scrape = loop.time()
            self.last_scrape_at = time.time()
            return 200, [("Content-Type", metrics.CONTENT_TYPE)], body, head_only
        return 404, text, "nothing here: /health/live, /health/ready, /metrics\n", head_only

    async def _readiness(self):
        """None when ready, else why not, in words (a check that does not end in time counts as not ready)."""
        if self.ready is None:
            return None
        loop = asyncio.get_running_loop()
        try:
            return await asyncio.wait_for(loop.run_in_executor(None, self.ready), READY_SECONDS)
        except asyncio.TimeoutError:
            return "the database did not answer within %g s" % READY_SECONDS
        except Exception as e:  # noqa: BLE001 - whatever the check met is the reason
            return "%s: %s" % (type(e).__name__, e)
