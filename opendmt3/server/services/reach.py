"""How the server reaches a sign-in provider it does not run (an OpenID Connect issuer, an LDAP directory): a few calls
at a time, and a pause after failures in a row.

Every sign-in through a provider waits on someone else's server. A slow or stopped one must not take the site's worker
threads with it, and must not be asked again and again while it is down: each provider has a Gate (at most a few calls
at once, a caller waits a short while for a turn and then hears that the provider is busy) and a Breaker (after a run
of failures, calls are refused at once for a while, then one is let through to see whether the provider is back).
Neither knows what the call does; the clients (oidc.py, directory.py) wrap their calls in them.

A TLS failure is said by db/tls.py's explain(), knowing what this server's side sent (explain() here): a provider's
context says whether it presents a client certificate (mark_client()), which a context does not tell by itself.
"""

import threading
import time

from opendmt3.server.db import tls as tlsmod

# Calls to one provider at once, at most: a sign-in is one or two calls, so four is several people signing in at the
# same moment, and a directory's own connection limits are far above it.
AT_ONCE = 4
# How long a call waits for a turn before it is told the provider is busy (seconds): about one slow answer.
TURN_WAIT = 5.0
# Failures in a row that make the breaker stop calling (a down provider fails every call: five is a short burst of
# them, never one slow answer).
FAILURES = 5
# How long the breaker refuses calls before it lets one through again (seconds).
PAUSE = 30.0


class Unreachable(Exception):
    """The provider did not answer, answered with an error of its own (not a refusal of the person), is busy, or the
    breaker is holding calls back. `reason` names which, for the log and the admin's view: "busy", "paused",
    "network", "tls", "answer" (an answer that is not the protocol's); a TLS failure's `code` says which it was
    (db/tls.py's explain(): unknown_authority, expired, name_mismatch, client_cert_required, ...)."""

    def __init__(self, message, reason="network", code=None, host=None):
        super().__init__(message)
        # What kind of failure it was: the provider's row on the admin pages says it in words.
        self.reason = reason
        # A TLS failure's code, for the page's words in its reader's language (None for any other failure), and the
        # name connected to (a certificate for another name is said with it).
        self.code, self.host = code, host


# The failures that say the provider cannot be reached as configured (its Connection row shows the last of them);
# "busy" and "paused" are this server's own holding back, never news of the provider.
REACH = ("network", "tls", "answer")


class Gate:
    """At most `at_once` calls at a time; a caller waits up to `wait` seconds for a turn."""

    def __init__(self, at_once=AT_ONCE, wait=TURN_WAIT):
        # A bounded semaphore: releasing more than was taken is a bug, and it raises instead of growing the gate.
        self._turns = threading.BoundedSemaphore(at_once)
        self.wait = wait

    def __enter__(self):
        # A turn within the wait, or the call never goes out: a crowd waiting on one provider stays this long at most.
        if not self._turns.acquire(timeout=self.wait):
            raise Unreachable("the provider is busy with other sign-ins: no turn within %d seconds" % int(self.wait),
                              reason="busy")
        return self

    def __exit__(self, kind, value, trace):
        # The turn goes back whatever the call did.
        self._turns.release()
        return False


class Breaker:
    """Counts failures in a row; after `failures` of them, refuses calls for `pause` seconds, then lets one through
    (the next call after the pause): its success closes the breaker, its failure starts another pause."""

    def __init__(self, failures=FAILURES, pause=PAUSE, clock=time.monotonic):
        self.failures, self.pause, self.clock = failures, pause, clock
        # Failures since the last success, and when the breaker opened (None while it is closed).
        self._count, self._opened = 0, None
        # Calls from several worker threads count into the same breaker.
        self._lock = threading.Lock()

    def check(self):
        """Before a call: Unreachable("paused") while the breaker holds calls back."""
        with self._lock:
            if self._opened is None:
                return
            if self.clock() - self._opened < self.pause:
                raise Unreachable("the provider failed %d times in a row: not asked again for %d seconds"
                                  % (self._count, int(self.pause)), reason="paused")
            # The pause is over: this one call goes through, and the next ones wait for what it finds.
            self._opened = self.clock()

    def succeeded(self):
        """After a call the provider answered (a refusal of the person is an answer too)."""
        with self._lock:
            self._count, self._opened = 0, None

    def failed(self):
        """After a call the provider did not answer, or answered with an error of its own."""
        with self._lock:
            self._count += 1
            if self._count >= self.failures:
                # Open now (again, after a call let through at the end of a pause failed too).
                self._opened = self.clock()

    @property
    def open(self):
        """True while calls are held back (for the provider's row on the admin pages)."""
        with self._lock:
            return self._opened is not None and self.clock() - self._opened < self.pause


# The attribute a provider's TLS context carries to say whether it presents a client certificate: an SSLContext tells
# nothing of the certificate loaded into it, and the words of a refusal depend on it (explain()).
SENDS_CLIENT = "opendmt3_sends_client_cert"


def mark_client(context, sends):
    """Say on a TLS context whether it presents a client certificate (the settings model's contexts with one, the
    clients' own contexts without); None (no TLS) is left as it is."""
    if context is not None:
        # A plain attribute: SSLContext is a Python class, and this one is the server's own object.
        setattr(context, SENDS_CLIENT, bool(sends))
    return context


def explain(error, host, context):
    """db/tls.py's (code, words) of a TLS failure on a provider's connection made with `context`, or None for a failure
    that is not TLS's. A connection that sent no client certificate cannot have one refused: a provider that answers
    it with TLS's "bad certificate" or "unknown CA" alert is asking for one (Keycloak before 26 answers so where 26
    says "certificate required"), and the admin's next step is to add one, not to change it."""
    explained = tlsmod.explain(error, host)
    # Marked as sending none (an unmarked context keeps the words as they are: nothing is known of it).
    sent_none = getattr(context, SENDS_CLIENT, None) is False
    if explained is not None and explained[0] == "client_cert_refused" and sent_none:
        return "client_cert_required", tlsmod.WORDS["client_cert_required"]
    return explained
