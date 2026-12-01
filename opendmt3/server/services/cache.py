"""The cache: a Redis or Valkey server the server's services share (DESIGN 10), optional. The database stays the record
of everything: a write goes there first and the cache is told after, and every read the cache cannot answer is made
from the database. So a cache that is away, slow or restarted never stops the server: each call waits WAIT seconds at
most, and a failure marks the cache away for a pause (AWAY: 5 s, then 30 s while it stays away), every call answered
None meanwhile without asking it, said once in the log and on the Server tab's Data tile.

One address only (Redis 6.2 or later, Valkey 7.2 or later): Cluster and Sentinel are out of scope, a single endpoint (a
proxy) in front of them serves. Every key is under the database's own prefix (`opendmt3:<identity>:`, state.identity),
so two servers sharing one cache never meet, and a reset or a restore deletes that prefix's keys alone (SCAN and
UNLINK, never FLUSHDB). The driver is redis-py, pure Python, which speaks to Valkey alike."""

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
# Seconds the cache is left alone after a failure: the first pause, then each later one while it stays away.
AWAY = (5.0, 30.0)
# The calls counted, by kind and result (opendmt3_cache_requests_total), and how long the ones made took.
UP = metrics.REGISTRY.gauge("opendmt3_cache_up", "Whether the cache answers (1) or is away (0); none without one.")
CALLS = metrics.REGISTRY.counter("opendmt3_cache_requests_total", "The cache's calls by kind and result (ok, error, "
                                 "skipped while it is away).", ("op", "result"))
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

    def shown(self):
        """The address as the page, the log and the API show it: never the password, a note that there is one."""
        scheme = "rediss" if self.tls != "off" else "redis"
        who = "%s@" % urllib.parse.quote(self.user, safe="") if self.user else ""
        host = "[%s]" % self.host if ":" in self.host else self.host
        return "%s://%s%s:%d/%d%s" % (scheme, who, host, self.port, self.db,
                                     " (password set)" if self.password else "")


def parse(url, password=None, cadata=None):
    """The Config of a redis:// or rediss:// address (rediss: TLS, its certificate checked unless ?tls=on says
    encrypted alone); a password in the address is taken, one given apart wins. CacheError for any other."""
    parts = urllib.parse.urlsplit((url or "").strip())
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
    the caller's JSON)."""
    import redis
    options = dict(host=config.host, port=config.port, db=config.db, username=config.user, password=config.password,
                   socket_timeout=wait, socket_connect_timeout=wait, retry_on_timeout=False,
                   health_check_interval=0, client_name="opendmt3")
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
    away (AWAY), the database answering instead. Its state for the Server tab and its API (state())."""

    def __init__(self, config, prefix, client=None, clock=time.monotonic):
        self.config, self.prefix, self.clock = config, prefix, clock
        self._client = client
        self._lock = threading.Lock()
        # Away until this moment (0: up), the pause the next failure takes, and the failure's words.
        self._away_until, self._failures, self.error = 0.0, 0, None
        self.since = time.time()
        self.server = None
        UP.set(1)

    def client(self):
        """The driver's client, made at its first use."""
        if self._client is None:
            self._client = client_for(self.config)
        return self._client

    @property
    def up(self):
        """True unless a failure's pause still runs."""
        return self.clock() >= self._away_until

    def key(self, name):
        """A key of this server's under the prefix."""
        return self.prefix + name

    def call(self, op, fn):
        """fn(client)'s answer, or None while the cache is away or when the call fails (it then goes away for a
        pause): counted by kind and result, its time measured, a failure said once in the log until it answers."""
        if not self.up:
            CALLS.inc(op=op, result="skipped")
            return None
        started = self.clock()
        try:
            answer = fn(self.client())
        except Exception as e:  # noqa: BLE001 - any failure of the cache is the cache away; the database answers
            with self._lock:
                pause = AWAY[min(self._failures, len(AWAY) - 1)]
                self._failures += 1
                self._away_until = self.clock() + pause
                if self.error is None:
                    log.warning("the cache at %s does not answer (%s): reading from the database, asked again in "
                                "%d s", self.config.shown(), e, pause)
                    self.since = time.time()
                self.error = str(e) or type(e).__name__
            UP.set(0)
            CALLS.inc(op=op, result="error")
            return None
        SECONDS.observe(self.clock() - started)
        CALLS.inc(op=op, result="ok")
        if self._failures:
            with self._lock:
                log.info("the cache at %s answers again", self.config.shown())
                self._failures, self.error, self.since = 0, None, time.time()
            UP.set(1)
        return answer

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
        """Every key under this server's prefix deleted (a reset, a restore): SCAN and UNLINK, never FLUSHDB, so
        another server's keys in the same cache stay. The number deleted, or None while away."""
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
        and the server and release that answered last (None before any)."""
        return {"address": self.config.shown(), "up": self.up and self.error is None, "since": self.since,
                "error": self.error, "server": self.server}

    def close(self):
        if self._client is not None:
            try:
                self._client.close()
            except Exception:  # noqa: BLE001 - a client already gone has nothing to close
                pass
