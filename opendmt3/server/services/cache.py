"""The cache: a Redis or Valkey server the server's services share, optional. The database stays the record
of everything: a write goes there first and the cache is told after, and every read the cache cannot answer is made
from the database. So a cache that is away, slow or restarted never stops the server: each call waits WAIT seconds at
most, and the first failure marks the cache away: every call is answered None without asking it until the server's own
ask in the background (keep) is answered, said once in the log and on the Server tab's Data tile. No page's call tries
it again: finding a cache's host that is gone can take its name's server many seconds, which no wait here bounds. A
cache that answers but refuses a call (its memory full, a replica that takes no writes) is not away: that kind of call
alone is left for REFUSED seconds, said once too.

One address only (Redis 6.2 or later, Valkey 7.2 or later): Cluster and Sentinel are out of scope, a single endpoint (a
proxy) in front of them serves. Every key is under the database's own prefix (`opendmt3:<identity>:`, state.identity),
so two servers sharing one cache never meet, and goes after its time: a split's site lists (web/cache.py), the one use
today, each under the database's state it was made in, which a change, a reset and a restore move on, so none needs
deleting. incr, publish and delete_all (SCAN and UNLINK, never FLUSHDB) are the calls the uses to come take (the
sign-in pages' counts, the events, a clean-up), checked by the sheet's rights already. The driver is redis-py, pure
Python, which speaks to Valkey alike."""

import base64
import json
import logging
import ssl
import threading
import time
import urllib.parse

from opendmt3.server import metrics

log = logging.getLogger("opendmt3.server")

# The oldest of each server openDMT3 takes: their ACL users, their RESP3 and their TLS as this module uses them.
OLDEST = {"redis": (6, 2), "valkey": (7, 2)}
# Seconds a call waits for the cache at most (its connection's and its answer's): never a page held up behind it.
WAIT = 0.2
# Seconds a kind of call is left alone after the cache refused one; also how long a cache that went away again within
# as long of coming back is left alone (one that answers a ping but no call would go back and forth every few seconds).
REFUSED = 60.0
# The calls counted, by kind and result (opendmt3_cache_requests_total), and how long the ones made took.
UP = metrics.REGISTRY.gauge("opendmt3_cache_up", "Whether the cache answers (1) or is away (0); none without one.")
CALLS = metrics.REGISTRY.counter("opendmt3_cache_requests_total", "The cache's calls by kind and result (ok, error, "
                                 "refused by a cache that answers, skipped while it is away or after it refused).",
                                 ("op", "result"))
SECONDS = metrics.REGISTRY.histogram("opendmt3_cache_seconds", "How long a call to the cache took, in seconds.")


class CacheError(Exception):
    """An address or a field that names no cache, or a cache that refused a check: `code` the refusal's (the page's
    words, strings cache.refusal.<code>), `values` what its words name; the message is the log's English."""

    def __init__(self, message, code=None, values=None):
        super().__init__(message)
        self.code = code
        self.values = dict(values or {})


class Config:
    """Where the cache is and how to sign in to it: a host and port, a database number, a user (an ACL user; none:
    the default user), a password, TLS (off, on: encrypted, verify: its certificate checked against `cadata`)."""

    def __init__(self, host, port=6379, db=0, user=None, password=None, tls="off", cadata=None):
        if not host:
            raise CacheError("a cache needs its server's name or address", "no_host")
        if tls not in ("off", "on", "verify"):
            raise CacheError("tls is off, on or verify, not %r" % tls, "tls")
        self.host, self.port, self.db = host, int(port), int(db)
        self.user, self.password, self.tls, self.cadata = user or None, password, tls, cadata

    def shown(self, note=True):
        """The address as the log and the API show it: never the password, a note that there is one (note=False: the
        address alone, for a page that says the note in its own language)."""
        scheme = "rediss" if self.tls != "off" else "redis"
        who = "%s@" % urllib.parse.quote(self.user, safe="") if self.user else ""
        host = "[%s]" % self.host if ":" in self.host else self.host
        return "%s://%s%s:%d/%d%s" % (scheme, who, host, self.port, self.db,
                                     " (password set)" if self.password and note else "")


def parse(url, password=None, cadata=None):
    """The Config of a redis:// or rediss:// address (rediss: TLS, its certificate checked unless ?tls=on says
    encrypted alone); a password in the address is taken, one given apart wins. CacheError for any other."""
    try:
        parts = urllib.parse.urlsplit((url or "").strip())
    except ValueError:
        # A [ or ] outside an IPv6 address: a password's, as it was typed.
        raise CacheError("the address cannot be read: a password in it has its special characters written as %XX "
                         "(a [ as %5B, a ] as %5D, a / as %2F, an @ as %40), or is given apart "
                         "(OPENDMT3_CACHE_PASSWORD)", "address") from None
    if parts.scheme not in ("redis", "rediss"):
        raise CacheError("a cache's address starts with redis:// or rediss:// (TLS)", "scheme")
    try:
        port = parts.port or 6379
    except ValueError:
        raise CacheError("the address's port is a number from 1 to 65535", "port") from None
    path = parts.path.strip("/")
    if path and not path.isdigit():
        raise CacheError("the address's database is a number (redis://HOST:6379/0)", "db")
    options = dict(urllib.parse.parse_qsl(parts.query))
    tls = "off" if parts.scheme == "redis" else options.get("tls", "verify")
    return Config(parts.hostname, port, int(path or 0), urllib.parse.unquote(parts.username or "") or None,
                  password if password is not None else (urllib.parse.unquote(parts.password)
                                                         if parts.password else None), tls, cadata)


def config_of(settings):
    """The cache the settings name, or None (no cache: the default): the deployment's address when it gives one, else
    the page's fields; TLS's authorities the Trust tab's and the deployment's (trust.bundle)."""
    from opendmt3.server import trust
    url, password = settings.get("cache.url"), settings.get("cache.password")
    cadata = None
    if url or settings.get("cache.kind") == "redis":
        cadata = trust.bundle(settings.data, settings)
    if url:
        return parse(url, password=password, cadata=cadata)
    if settings.get("cache.kind") != "redis":
        return None
    return Config(settings.get("cache.host"), settings.get("cache.port"), settings.get("cache.db"),
                  settings.get("cache.user"), password, settings.get("cache.tls"), cadata)


def client_for(config, wait=WAIT):
    """redis-py's client for `config`, each call waiting `wait` seconds at most, bytes in and out (a key's value is
    the caller's JSON). CacheError when this openDMT3 has no driver (redis-py), as a database server's says it."""
    try:
        import redis
    except ImportError as e:
        raise CacheError("this openDMT3 has no driver for a cache (redis-py: %s)" % e, "no_library") from None
    from redis.backoff import NoBackoff
    from redis.retry import Retry
    options = dict(host=config.host, port=config.port, db=config.db, username=config.user, password=config.password,
                   socket_timeout=wait, socket_connect_timeout=wait, health_check_interval=0,
                   # Never tried again by the driver (its default tries 3 times with growing pauses: seconds a call):
                   # the breaker here leaves the cache alone instead.
                   retry=Retry(NoBackoff(), 0),
                   # RESP2's AUTH (HELLO is a command an ACL user may not be given), and no CLIENT SETINFO: the
                   # narrow user's rights are the commands this module sends (RIGHTS), nothing else.
                   protocol=2, lib_name=None, lib_version=None)
    if config.tls != "off":
        options.update(ssl=True, ssl_cert_reqs="required" if config.tls == "verify" else "none",
                       ssl_check_hostname=config.tls == "verify", ssl_ca_data=config.cadata,
                       ssl_min_version=ssl.TLSVersion.TLSv1_2)
    return redis.Redis(**options)


def version_of(info):
    """("redis" or "valkey", (major, minor, patch)) from INFO server's answer (Valkey 8 says so in server_name and
    keeps redis_version at 7.2.4 for its clients)."""
    name = "valkey" if (info.get("server_name") == "valkey" or "valkey_version" in info) else "redis"
    text = str(info.get("valkey_version") if name == "valkey" and "valkey_version" in info
               else info.get("redis_version", "0"))
    numbers = tuple(int(part) for part in text.split(".")[:3] if part.isdigit())
    return name, numbers + (0,) * (3 - len(numbers))


def too_old(name, version):
    """The release needed, in words, when `version` of `name` is older than openDMT3 takes, else None."""
    oldest = OLDEST[name]
    if version[:2] < oldest:
        return "%s %d.%d or later" % ("Valkey" if name == "valkey" else "Redis", oldest[0], oldest[1])
    return None


class Cache:
    """The running server's cache: calls under its prefix, each WAIT seconds at most, None for every call while it is
    away, the database answering instead, until an ask in the background (ask, which keep makes) is answered. Its state
    for the Server tab and its API (state())."""

    def __init__(self, config, prefix, client=None, clock=time.monotonic, asked=True):
        self.config, self.prefix, self.clock = config, prefix, clock
        # False: not used before the first ask in the background (keep) is answered (a running server's, from start):
        # a page at the start would else be the first to look its host's name up.
        self.asked = asked
        self._client = client
        self._lock = threading.Lock()
        # Away since a call failed, with the failure's words; when it came back last, and (one that fails again soon
        # after) how long it is not even asked.
        self._away, self.error = False, None
        self._back_at, self._left_until = None, 0.0
        # The kinds of call the cache refused while answering: {op: (left alone until, the error's words, its code)}.
        self._refused = {}
        self.since = time.time()
        self.server = None
        UP.set(1 if asked else 0)

    def client(self):
        """The driver's client, made at its first use."""
        if self._client is None:
            self._client = client_for(self.config)
        return self._client

    @property
    def up(self):
        """True unless it is away (its last call failed and no ask has been answered since), was not asked yet, or is
        too old to be used."""
        return self.asked and not self._away and self.old is None

    def key(self, name):
        """A key of this server's under the prefix."""
        return self.prefix + name

    def call(self, op, fn, asking=False):
        """fn(client)'s answer, or None while the cache is away or when the call fails (it is then away): counted by
        kind and result, its time measured, a failure said once in the log until it answers. asking: an ask in the
        background, the one call made while it is away."""
        refused = self._refused.get(op)
        if not asking and (not self.up or (refused is not None and self.clock() < refused[0])):
            CALLS.inc(op=op, result="skipped")
            return None
        started = self.clock()
        try:
            answer = fn(self.client())
        except Exception as e:  # noqa: BLE001 - any failure of the cache is the cache away; the database answers
            if not asking and _answered(e):
                self._refuses(op, e)
                return None
            with self._lock:
                if not self._away:
                    log.warning("the cache at %s does not answer (%s): reading from the database until it does",
                                self.config.shown(), e)
                    self.since = time.time()
                    if self._back_at is not None and self.clock() - self._back_at < REFUSED:
                        self._left_until = self.clock() + REFUSED
                self._away, self.error, self.asked = True, str(e) or type(e).__name__, True
            UP.set(0)
            CALLS.inc(op=op, result="error")
            return None
        SECONDS.observe(self.clock() - started)
        CALLS.inc(op=op, result="ok")
        if asking and not self.asked:
            self.asked = True
            UP.set(1)
        if asking and self._away:
            with self._lock:
                log.info("the cache at %s answers again", self.config.shown())
                self._away, self.error, self.since, self._back_at = False, None, time.time(), self.clock()
                # Started again, or another: what it refused before is tried anew.
                self._refused.clear()
            UP.set(1)
        elif refused is not None:
            with self._lock:
                if self._refused.pop(op, None) is not None:
                    log.info("the cache at %s takes %s again", self.config.shown(), op)
        return answer

    def _refuses(self, op, error):
        """The cache answered a call of kind `op` with a refusal: that kind left alone for REFUSED seconds, said once
        until one is taken."""
        with self._lock:
            if op not in self._refused:
                log.warning("the cache at %s answers but refuses %s (%s): the server does without, tried again every "
                            "%d s", self.config.shown(), op, error, REFUSED)
            self._refused[op] = (self.clock() + REFUSED, str(error) or type(error).__name__) + _why(error)
        CALLS.inc(op=op, result="refused")

    def get(self, name):
        return self.call("get", lambda c: c.get(self.key(name)))

    def set(self, name, value, seconds):
        return self.call("set", lambda c: c.set(self.key(name), value, ex=max(1, int(seconds))))

    def incr(self, name, seconds):
        """The counter `name` plus one, its expiry set at its first count (a limit's window), or None while away."""
        def counting(c):
            # Made with its expiry only when missing (SET NX EX: Redis 6.2 has no EXPIRE NX), then counted, in one
            # transaction: a counter never outlives its window, and INCR keeps the expiry it has.
            pipe = c.pipeline(transaction=True)
            pipe.set(self.key(name), 0, ex=max(1, int(seconds)), nx=True)
            pipe.incr(self.key(name))
            return pipe.execute()[1]
        return self.call("incr", counting)

    def publish(self, channel, message):
        return self.call("publish", lambda c: c.publish(self.key(channel), message))

    def delete_all(self):
        """Every key under this server's prefix deleted: SCAN and UNLINK, never FLUSHDB, so another server's keys in
        the same cache stay (for the uses to come: the lists' keys need none, see above). The number deleted, or None
        while away."""
        def deleting(c):
            gone, batch = 0, []
            for key in c.scan_iter(match=self.prefix + "*", count=500):
                batch.append(key)
                if len(batch) == 500:
                    gone += c.unlink(*batch)
                    batch = []
            if batch:
                gone += c.unlink(*batch)
            return gone
        return self.call("delete", deleting)

    def state(self):
        """The cache as the Server tab shows it: its address (no password), whether it answers, since when, why not,
        the server and release that answered last (None before any), whether its first ask has ended ("asked"), and what
        it refuses while answering: {"code", "values"} (the sheet's words, strings cache.refusal.<code>) or None."""
        with self._lock:
            refused = next(iter(self._refused.values()), None)
        return {"address": self.config.shown(), "up": self.up, "since": self.since,
                "error": self.error or (refused[1] if refused else None), "server": self.server, "asked": self.asked,
                "refused": {"code": refused[2], "values": refused[3]} if refused else None}

    def alive(self):
        """True when the cache answers a ping now."""
        return self.call("ping", lambda c: c.ping(), asking=True) is not None

    def ask(self):
        """The cache asked now, in the background (it may take longer than WAIT: its name looked up): its release
        (hello) until it has answered it, at the start and after each time it was away (another release may be there
        now), a ping else, then the calls the lists make, on a key of its own: what it refuses is known in every
        service (and that it takes it again), whether or not its pages ask it. True when it answered. One too old is
        never asked again, and one that went away again soon after it came back is left alone a while."""
        if self.old is not None or self.clock() < self._left_until:
            return False
        answered = self.hello() if self._away or self.server is None else self.alive()
        if answered and self.up:
            # One refused lately is left alone as any call's (REFUSED), then tried again here.
            self.set("asked", b"1", KEEP_SECONDS)
            self.get("asked")
        return answered

    def hello(self):
        """The server and release that answer (INFO), kept for the page; one older than openDMT3 takes is never used
        (said once, every call then None as while away). True when it answered."""
        info = self.call("info", lambda c: c.info("server"), asking=True)
        if info is None:
            return False
        name, version = version_of(info)
        self.server = "%s %s" % ("Valkey" if name == "valkey" else "Redis", ".".join(str(n) for n in version))
        needed = too_old(name, version)
        if needed:
            log.warning("the cache at %s is %s, older than openDMT3 takes (%s): the server runs without it",
                        self.config.shown(), self.server, needed)
            # Never asked again: its calls answered None as while it is away, for good.
            self.old = needed
            UP.set(0)
        return True

    # The release needed when the one that answered is too old (hello), else None.
    old = None

    def close(self):
        if self._client is not None:
            try:
                self._client.close()
            except Exception:  # noqa: BLE001 - a client already gone has nothing to close
                pass


# What a check asks of the cache, in its order (the Server tab's sheet shows a row each): it answers at its address
# (and with TLS as set), signs in, is a release openDMT3 takes, lets this user write, read and delete its keys under the
# prefix, and pass events on (publish and subscribe on the prefix's channels).
CHECKS = ("reach", "sign_in", "version", "keys", "events")
# The ACL rule a user needs (the commands this module sends, its keys and channels alone), for the refusal's command.
# redis-py's incr() is INCRBY on the wire; SELECT is for an address with a database's number (/2).
RIGHTS = ("+select", "+ping", "+info", "+get", "+set", "+incrby", "+multi", "+exec", "+scan", "+unlink", "+publish",
          "+subscribe", "+unsubscribe")


def acl_command(user, prefix="opendmt3:"):
    """The command the cache's admin runs to give `user` what openDMT3 needs: its keys and channels under the prefix,
    those commands alone (the password a placeholder, never the one typed)."""
    # resetchannels first: Redis 6.2 starts a new user on every channel, where a channel's pattern is refused.
    return "ACL SETUSER %s on >PASSWORD resetchannels ~%s* &%s* %s" % (user or "opendmt3", prefix, prefix,
                                                                     " ".join(RIGHTS))


def _answered(error):
    """True when the cache itself answered a call with this error (redis-py's ResponseError: its memory full, a replica
    that takes no writes, a right missing), not a connection lost, refused or too slow. By name: the driver is loaded
    only where a cache is used."""
    return any(kind.__name__ == "ResponseError" for kind in type(error).__mro__)


def _why(error):
    """(code, values) of a failed call, for the page's words: a name not found, refused, too slow, TLS (not signed by a
    trusted authority, another name, one side without it), a sign-in (wrong, needed), rights missing, its memory full, a replica's, else other."""
    import socket
    text = str(error)
    chain, seen = [], error
    while seen is not None and len(chain) < 6:
        chain.append(seen)
        seen = seen.__cause__ or seen.__context__
    kinds = " ".join(type(e).__name__ for e in chain)
    if any(isinstance(e, ssl.SSLCertVerificationError) for e in chain):
        return ("tls_name" if "match" in text.lower() or "hostname" in text.lower() else "tls_untrusted"), {}
    if any(isinstance(e, ssl.SSLError) for e in chain) or "WRONG_VERSION_NUMBER" in text or "wrong version" in text:
        return "tls_mismatch", {}
    if any(isinstance(e, socket.gaierror) for e in chain) or "Name or service not known" in text or \
            "nodename nor servname" in text or "Temporary failure in name resolution" in text:
        return "name", {}
    if "WRONGPASS" in text or "invalid username-password" in text or "AuthenticationError" in kinds or \
            "NOAUTH" in text or "Authentication required" in text:
        # Refused at the sign-in: check() tells a wrong password from none given.
        return "sign_in", {}
    if "NOPERM" in text or "no permissions" in text or "NoPermissionError" in kinds:
        return "rights", {}
    # redis-py takes the answer's first word (OOM, READONLY) away and says it with the error's class.
    if "OutOfMemoryError" in kinds or text.startswith("OOM") or "'maxmemory'" in text:
        return "full", {}
    if "ReadOnlyError" in kinds or text.startswith("READONLY"):
        return "read_only", {}
    if "Timeout" in kinds or "timed out" in text.lower():
        return "timeout", {}
    if "refused" in text.lower() or "ConnectionRefused" in kinds:
        return "refused", {}
    if "Connection closed" in text or "reset by peer" in text or "EOF" in text:
        return "tls_mismatch", {}
    return "other", {"why": text}


def check(config, prefix, client=None, wait=3.0):
    """The cache tried with `config` as the Server tab's sheet checks it, nothing kept: a row a check in CHECKS'
    order, {"key", "ok", "code", "values", "command"}, the first that fails ending them (the rest not tried);
    `version` (name, release) and `ms` beside them."""
    import secrets
    rows, found = [], {"name": None, "version": None, "ms": None}
    try:
        client = client or client_for(config, wait=wait)
    except CacheError as e:
        rows.append({"key": "reach", "ok": False, "code": e.code, "values": {"why": str(e)}, "command": None})
        return {"rows": rows, **found}
    started = time.monotonic()

    def failed(key, error=None, code=None, values=None, command=None):
        if error is not None:
            code, values = _why(error)
        if code == "rights":
            command = acl_command(config.user, prefix.split(":", 1)[0] + ":")
        rows.append({"key": key, "ok": False, "code": code, "values": dict(values or {}), "command": command})
        return {"rows": rows, **found}
    try:
        try:
            client.ping()
        except Exception as e:  # noqa: BLE001 - the first answer's failure says which of reach and sign-in failed
            code, values = _why(e)
            if code == "sign_in":
                code = "wrong_password" if config.password else "password_needed"
            if code in ("wrong_password", "password_needed", "rights"):
                rows.append({"key": "reach", "ok": True, "code": None, "values": {}, "command": None})
                return failed("sign_in", code=code, values=values,
                              command=acl_command(config.user, prefix.split(":", 1)[0] + ":") if code == "rights"
                              else None)
            return failed("reach", code=code, values=values)
        found["ms"] = int((time.monotonic() - started) * 1000)
        rows.append({"key": "reach", "ok": True, "code": None, "values": {}, "command": None})
        rows.append({"key": "sign_in", "ok": True, "code": None, "values": {}, "command": None})
        try:
            name, version = version_of(client.info("server"))
        except Exception as e:  # noqa: BLE001 - INFO refused (a user without +info) or the server gone
            return failed("version", e)
        found["name"], found["version"] = name, ".".join(str(n) for n in version)
        needed = too_old(name, version)
        if needed:
            return failed("version", code="too_old", values={"server": "Valkey" if name == "valkey" else "Redis",
                                                            "version": found["version"], "needed": needed})
        rows.append({"key": "version", "ok": True, "code": None, "values": {}, "command": None})
        key = prefix + "check:" + secrets.token_hex(6)
        try:
            # Written with its window, counted, read back, found by the prefix's scan, deleted.
            pipe = client.pipeline(transaction=True)
            pipe.set(key, 0, ex=60, nx=True)
            pipe.incr(key)
            if pipe.execute()[1] != 1 or int(client.get(key) or 0) != 1:
                return failed("keys", code="other", values={"why": "a key written was not read back"})
            list(client.scan_iter(match=prefix + "check:*", count=100))
            client.unlink(key)
        except Exception as e:  # noqa: BLE001 - a right missing (NOPERM) or the server gone
            return failed("keys", e)
        rows.append({"key": "keys", "ok": True, "code": None, "values": {}, "command": None})
        try:
            listening = client.pubsub(ignore_subscribe_messages=False)
            try:
                listening.subscribe(prefix + "check")
                answer = listening.get_message(timeout=wait)
                if not answer or answer.get("type") not in ("subscribe", b"subscribe"):
                    return failed("events", code="other", values={"why": "no answer to a subscription"})
                client.publish(prefix + "check", b"check")
            finally:
                listening.close()
        except Exception as e:  # noqa: BLE001 - a right missing (NOPERM) or the server gone
            return failed("events", e)
        rows.append({"key": "events", "ok": True, "code": None, "values": {}, "command": None})
        return {"rows": rows, **found}
    finally:
        try:
            client.close()
        except Exception:  # noqa: BLE001 - nothing left to close
            pass


# Seconds between a running server's own asks of its cache (keep), so every process's lamp and opendmt3_cache_up say
# how the cache is now, whether or not its pages ask it: a game service's never do, and a gauge set only by the calls
# made said 1 for good after the cache had gone away.
KEEP_SECONDS = 15.0
# Seconds between those asks while the cache does not answer: at the start (a cache starting beside the server, as a
# cluster or Compose starts both at once) and while it is away. These asks alone bring it back into use.
AWAY_SECONDS = 5.0


async def keep(cache, every=KEEP_SECONDS, sleep=None, ask=None, away=AWAY_SECONDS):
    """`cache` asked until cancelled (on a thread of its own, never on the loop): now, every `away` seconds while it is
    away or has not answered its release (INFO) since the start, a ping every `every` seconds else. A failure marks it
    away as any call's does, and the first answer brings it back. sleep and ask are the tests' (asyncio.sleep and
    cache.ask on a thread by default)."""
    import asyncio
    sleep = sleep or asyncio.sleep
    ask = ask or (lambda: _aside(cache.ask))
    while True:
        await ask()
        # Answering and named, or one too old (refused for good): the steady pace.
        await sleep(every if cache.old is not None or (cache.up and cache.server is not None) else away)


async def _aside(work):
    """work() on a daemon thread of its own, waited for: a stop leaves it behind, where it waits for every thread of the
    loop's pool (an ask whose host's name takes its name's server 20 s held a stop as long)."""
    import asyncio
    loop, done = asyncio.get_running_loop(), asyncio.Event()

    def run():
        try:
            work()
        except Exception:  # noqa: BLE001 - the keeper goes on: what a failure of the cache means is ask's own to say
            log.exception("the cache could not be asked")
        try:
            loop.call_soon_threadsafe(done.set)
        except RuntimeError:
            # The loop closed meanwhile: nobody waits any more.
            pass
    threading.Thread(target=run, name="opendmt3-cache", daemon=True).start()
    await done.wait()


def start(settings, connect):
    """The running server's Cache from its settings, or None without one (or with an address that names none: said
    once in the log, the server runs without it). Its prefix is the database's number (state.identity, read on a
    connection `connect` gives); nothing is asked of the cache here, so it never holds a start up."""
    from opendmt3.server.services import state
    try:
        config = config_of(settings)
    except CacheError as e:
        log.warning("the cache's settings name no cache (%s): the server runs without one", e)
        return None
    if config is None:
        return None
    connection = connect()
    try:
        prefix = "opendmt3:%d:" % state.identity(connection)
    finally:
        connection.close()
    return Cache(config, prefix, asked=False)


# A list's value as the cache keeps it (encode, decode): JSON, its tuples, its dicts keyed by anything but text and its
# bytes (a play's record as the game sent it, in Home's newest plays) tagged, so the list another service reads is
# exactly the one made (a tuple stays a tuple, a song's number a number, a record its bytes).
TUPLE, PAIRS, BYTES = "\u0000t", "\u0000d", "\u0000b"


def encode(value):
    """`value` (dicts, lists, tuples, bytes and plain values: the site's lists) as the cache's bytes; TypeError or
    ValueError for one it cannot give back exactly (another type, a float that is no number)."""
    def walk(v):
        if v is None or isinstance(v, (bool, int, float, str)):
            return v
        if isinstance(v, (bytes, bytearray, memoryview)):
            # As base64 text (JSON has no bytes), read back as bytes (what every driver here gives a record as).
            return {BYTES: base64.b64encode(bytes(v)).decode("ascii")}
        if isinstance(v, tuple):
            return {TUPLE: [walk(x) for x in v]}
        if isinstance(v, list):
            return [walk(x) for x in v]
        if isinstance(v, dict):
            if all(isinstance(k, str) and not k.startswith("\u0000") for k in v):
                return {k: walk(x) for k, x in v.items()}
            return {PAIRS: [[walk(k), walk(x)] for k, x in v.items()]}
        raise TypeError("a %s cannot be kept in the cache" % type(v).__name__)
    # In a list of one: what decode() tells a value of encode()'s by.
    return json.dumps([walk(value)], separators=(",", ":"), allow_nan=False).encode("utf-8")


def decode(data):
    """encode()'s bytes as the value they were made of; ValueError for any other bytes (cut, another program's)."""
    def walk(v):
        if isinstance(v, list):
            return [walk(x) for x in v]
        if isinstance(v, dict):
            if len(v) == 1 and TUPLE in v:
                return tuple(walk(x) for x in v[TUPLE])
            if len(v) == 1 and PAIRS in v:
                return {walk(k): walk(x) for k, x in v[PAIRS]}
            if len(v) == 1 and BYTES in v:
                return base64.b64decode(v[BYTES])
            return {k: walk(x) for k, x in v.items()}
        return v
    try:
        kept = json.loads(data)
        if isinstance(kept, list) and len(kept) == 1:
            return walk(kept[0])
    except (TypeError, ValueError, KeyError, RecursionError) as e:
        raise ValueError("not a value this openDMT3 kept (%s)" % type(e).__name__) from None
    raise ValueError("not a value this openDMT3 kept")
