"""The launcher's two ways in through the browser, beside its ID and password (the server's services/codes.py has
the other side):

- BrowserWay (RFC 8252): the launcher listens on this PC's loopback address (a port the system gives, one answer),
  makes a PKCE verifier, its S256 challenge and a state, and opens the server's /signin/launcher in the browser; the
  person signs in there any way the site has, the browser comes back to the loopback address with a one-use code, and
  the launcher trades it with its verifier for its sign-in (remote.sign_in_with_code).
- CodeWay (RFC 8628's shape): the server gives a user code and an address (with its QR code) to open on any device;
  the launcher asks every few seconds until the person approves or denies it there.

Only the standard library: the window and the command line run these on a worker thread; `cancelled` (a
threading.Event) stops a wait at once.
"""

import base64
import hashlib
import html
import http.server
import secrets
import threading
import time
import urllib.parse

from opendmt3.client import remote

# How long a way waits for the person (seconds): the code way's own time is the server's (its expires_in).
BROWSER_WAIT = 300
# How often a wait looks at `cancelled` (seconds).
TICK = 0.25

# The page the browser shows once it is back at the launcher, in the launcher's two languages: the site's colours.
BACK_PAGE = """<!doctype html><html lang="{lang}"><head><meta charset="utf-8"><title>openDMT3</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#0e1116;color:#e8ecf2;
font:16px/1.5 system-ui,sans-serif}}main{{max-width:28rem;padding:2rem 2.25rem;background:#171b22;border-radius:14px;
box-shadow:0 10px 30px rgba(0,0,0,.35)}}h1{{margin:0 0 .5rem;font-size:1.25rem}}p{{margin:0;color:#aab3c0}}</style>
</head><body><main><h1>{head}</h1><p>{line}</p></main></body></html>"""
BACK_WORDS = {"en": {"ok": ("Signed in", "Go back to the launcher: it has your card now."),
                     "no": ("Not signed in", "Go back to the launcher and start again.")},
              "ko": {"ok": ("로그인했습니다", "런처로 돌아가세요. 카드를 받았습니다."),
                     "no": ("로그인하지 못했습니다", "런처로 돌아가 다시 시작하세요.")}}


class Cancelled(Exception):
    """The person stopped the wait (Cancel), or it ran out of time."""


def pkce():
    """A PKCE verifier (64 characters) and its S256 challenge."""
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=")
    return verifier, challenge.decode("ascii")


class BrowserWay:
    """One sign-in through the browser: start() gives the address to open, wait() the player's answer."""

    def __init__(self, base, language="en"):
        self.base, self.language = base, language if language in BACK_WORDS else "en"
        self.verifier, self.challenge = pkce()
        self.state = secrets.token_urlsafe(24)
        self.answer = None
        self._server = None

    def start(self):
        """Listen on this PC's loopback address; the server's page to open in the browser."""
        way = self

        class Back(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                state, code = query.get("state", [""])[0], query.get("code", [""])[0]
                good = bool(code) and secrets.compare_digest(state, way.state)
                if good and way.answer is None:
                    way.answer = code
                words = BACK_WORDS[way.language]["ok" if good else "no"]
                page = BACK_PAGE.format(lang=way.language, head=html.escape(words[0]), line=html.escape(words[1]))
                body = page.encode("utf-8")
                self.send_response(200 if good else 400)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                # The code and the state never go to a log.
                pass

        self._server = http.server.HTTPServer(("127.0.0.1", 0), Back)
        self._server.timeout = TICK
        self.redirect_uri = "http://127.0.0.1:%d/back" % self._server.server_address[1]
        return self.base + "/signin/launcher?" + urllib.parse.urlencode({
            "redirect_uri": self.redirect_uri, "code_challenge": self.challenge, "code_challenge_method": "S256",
            "state": self.state})

    def wait(self, cancelled=None, seconds=BROWSER_WAIT, clock=time.monotonic):
        """The player's sign-in once the browser is back with its code (remote.sign_in_with_code's answer);
        Cancelled when `cancelled` is set or `seconds` pass first. The listener is closed either way."""
        ends = clock() + seconds
        try:
            while self.answer is None:
                if (cancelled is not None and cancelled.is_set()) or clock() > ends:
                    raise Cancelled("the sign-in in the browser was not finished")
                self._server.handle_request()
        finally:
            self.close()
        return remote.sign_in_with_code(self.base, self.answer, self.verifier, self.redirect_uri)

    def close(self):
        if self._server is not None:
            self._server.server_close()
            self._server = None


class CodeWay:
    """One sign-in with a code: start() gives the server's code and addresses, wait() the player's answer."""

    def __init__(self, base):
        self.base = base
        self.code = None

    def start(self):
        """{"user_code", "address", "address_with_code", "interval", "expires_in", ...} from the server."""
        self.code = remote.device_code(self.base)
        return self.code

    def wait(self, cancelled=None, sleep=None, clock=time.monotonic):
        """Ask the server every `interval` seconds (5 more after a slow_down) until the person answers: the player's
        sign-in; RemoteError (denied, expired) or Cancelled."""
        cancelled = cancelled or threading.Event()
        sleep = sleep or cancelled.wait
        interval = int(self.code.get("interval") or 5)
        ends = clock() + int(self.code.get("expires_in") or 600)
        while True:
            sleep(interval)
            if cancelled.is_set() or clock() > ends:
                raise Cancelled("the code was not answered")
            try:
                return remote.sign_in_with_device(self.base, self.code["device_code"])
            except remote.RemoteError as e:
                if e.code == "authorization_pending":
                    continue
                if e.code == "slow_down":
                    interval += 5
                    continue
                raise


def qr_lines(text):
    """The QR code of `text` for a terminal: two rows of modules to a line of half blocks, dark on light, with its
    quiet zone (the server's encoder, pure Python)."""
    from opendmt3.server.services import qr
    grid = qr.encode(text)
    quiet = 2
    size = len(grid) + 2 * quiet

    def dark(r, c):
        r, c = r - quiet, c - quiet
        return 0 <= r < len(grid) and 0 <= c < len(grid) and grid[r][c]

    lines = []
    for r in range(0, size, 2):
        # Light is the terminal's block drawn; dark is the space: read as dark on light whatever the terminal's colours.
        lines.append("".join({(False, False): "█", (True, False): "▄", (False, True): "▀",
                              (True, True): " "}[(dark(r, c), dark(r + 1, c))] for c in range(size)))
    return lines
