"""Signing in through the server's sign-in providers (services/providers.py) at the site's doors and the API: which
providers serve a door, and the form's directory part, which common._check_password tries after the account's own
password did not match.

The doors are named as the providers' settings name them: "site" (the players' site), "admin" (the admin site) and
"launcher" (POST /api/v1/session, which the launcher and other programs use). What a provider decides is said by
Refused, which the sign-in page and the API both turn into their own answer: the same refusal in either.
"""

import logging
import os
import threading
import time

from opendmt3.core.errors import Worded
from opendmt3.server.services import providers as pv
from opendmt3.server.services import signin, standing
from opendmt3.server.web.common import admin_side

log = logging.getLogger("opendmt3.server.web")

# The doors a provider may serve, as its settings name them.
DOORS = ("site", "admin", "launcher")
# How long a sign-in waits before it asks a directory that did not answer again (a 503's Retry-After).
UNREACHABLE_WAIT = 30


class Unanswered(Worded):
    """No directory that could sign the person in answered (said for the person, errors.py)."""


class Refused(Exception):
    """A sign-in a provider decided against, or could not decide: the HTTP status, the API's code, the worded error
    (errors.py) both the page and the API say, the seconds to wait (a 503's Retry-After, or None), and whether the
    person proved who they are (their password was right: the door's wrong-password count lets the try go)."""

    def __init__(self, status, code, error, retry=None, proven=False):
        super().__init__(str(error))
        self.status, self.code, self.error, self.retry, self.proven = status, code, error, retry, proven


def door_of(request, api=False):
    """The door a request came to: the API's sign-in ("launcher"), the admin site's or the players' site's."""
    if api:
        return "launcher"
    return "admin" if admin_side(request) else "site"


def configured(site):
    """Every provider of the server, in its order (services/providers.load: read again only when its settings
    changed)."""
    return pv.load(site.data_dir)


def serving(site, door):
    """The providers in use that serve `door` and are ready (a client made), in their order."""
    return [p for p in configured(site) if p.enabled and p.client is not None and p.doors.get(door)]


def directories(site, door):
    """Whether a directory serves `door`: its form then takes directory names (up to 256 characters) and passwords."""
    return any(p.kind == "ldap" for p in serving(site, door))


def by_password(site, door, typed, password):
    """The form's directory part, on a worker thread (signin.by_password, on the request's connection): (the account,
    None) signed in, (None, the ban's reason) for a banned account's person with the right password, (None, None) for
    the one answer of every failure; Refused for a decision the person is told (held for an admin, outside the groups
    this server takes) or no directory answering."""
    connection = site.connect()
    try:
        tried = signin.by_password(connection, configured(site), typed, password, door, site.guesses)
    except signin.SignInRefused as e:
        if e.reason == "disabled":
            # Disabled here: a ban's reason is said to its person as a local account's is; else the one answer.
            return None, getattr(e, "ban_reason", None)
        # The directory's own reason beside it, when it said one (a first password to change, locked out).
        log.info("a sign-in through a directory refused: %s%s", e.reason,
                 " (%s)" % e.detail if getattr(e, "detail", None) else "")
        raise Refused(403, e.reason, e, proven=True) from None
    finally:
        connection.close()
    if tried.account is not None:
        return tried.account, None
    if tried.why == "unreachable":
        raise Refused(503, "provider_unreachable",
                      Unanswered("the directory is not answering: try again in a minute", "error.signin.unreachable"),
                      retry=UNREACHABLE_WAIT)
    return None, None


def sign_in_view(site, door="launcher"):
    """What GET /api/v1/status says of the ways in at `door`, for a launcher before it signs in: a password always,
    directory names when a directory serves the door, the browser and code ways, and the providers there."""
    found = serving(site, door)
    return {"password": True, "directory_names": any(p.kind == "ldap" for p in found), "browser": True,
            "code": True, "providers": [{"key": p.key, "name": p.name, "kind": p.kind} for p in found]}



class StandingRunner:
    """Each provider's standing check (services/standing.py), every check_minutes, on a thread of its own (a daemon: it
    ends with the server), for the providers whose standing is checked (a directory's search, an OpenID Connect
    provider's offline refresh). The first run of each comes check_minutes after the server starts; the admin's Check
    now runs one at once (signin_tab.check). In a split the admin service alone runs it (app.Site.wake)."""

    # How often the thread looks for a provider whose check is due (seconds); the shortest check it runs (minutes).
    EVERY, SHORTEST = 60, 5

    def __init__(self, site, clock=time.time):
        self.site, self.clock = site, clock
        self.started, self.last = clock(), {}
        # Each provider's last check: {key: (when, what it did as a dict)}, the Sign-in tab's line (in this process).
        self.results = {}
        self._thread = None
        self._lock = threading.Lock()

    def start(self):
        with self._lock:
            if self._thread is not None:
                return
            self._thread = threading.Thread(target=self._run, name="opendmt3-standing", daemon=True)
            self._thread.start()

    def _run(self):
        # Until its data folder goes (a test's, removed): looked at after each wait, before anything is read. A run
        # on a folder gone meanwhile loaded its providers, none, into the process's one cache of them
        # (providers.load), closing the clients of the folder in use there: another test's, lost mid-test.
        while True:
            time.sleep(self.EVERY)
            if not os.path.isdir(self.site.data_dir):
                return
            try:
                self.run_due()
            except Exception:
                # A provider's trouble never ends the thread: the next look tries again.
                log.exception("the standing check could not run")

    def run_due(self):
        """Every provider whose check is due, one after another; what each did goes to the log."""
        now = self.clock()
        for provider in configured(self.site):
            if provider.client is None or not provider.enabled or provider.policy["standing"] not in ("offline",
                                                                                                    "check"):
                continue
            every = 60 * max(self.SHORTEST, provider.policy.get("check_minutes") or 60)
            if now - self.last.get(provider.key, self.started) < every:
                continue
            self.last[provider.key] = now
            connection = self.site.connect()
            try:
                ran = standing.check(connection, provider, self.site.sealer)
            finally:
                connection.close()
            self.results[provider.key] = (now, dict(ran._asdict()))
            log.info("the standing check of %s: %s", provider.key, dict(ran._asdict()))
