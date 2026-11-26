"""Where the server's database is, read from an address (a URL) or from fields, and said again without its password.

    sqlite:///data/openDMT3.sqlite            a file, relative to where the server starts (three slashes)
    sqlite:////srv/opendmt3/openDMT3.sqlite    an absolute path (four slashes; sqlite:///C:/... on Windows)
    postgresql://USER@HOST:5432/NAME?tls=verify
    mysql://USER@HOST:3306/NAME                MySQL; mariadb:// for MariaDB (also told by the server's version)

A password may be in the address (percent-encoded), but the settings give it apart (a file, a variable) and that one
wins (settings.py). The address's options: tls (off, prefer, on, verify; PostgreSQL's sslmode is read as the same),
tls_ca (a CA file for verify), pool (connections), pool_wait (seconds a request waits for one), connect_timeout
(seconds). Any other option is refused in words, never left aside unread.

`Config.shown()` is the only way a database's address is ever written out (pages, the API, logs): the password is
never in it, only whether one is set.
"""

import os
import urllib.parse

# The kinds of database, as the address's scheme names them (postgres:// as PostgreSQL's own tools accept it too).
SCHEMES = {"sqlite": "sqlite", "postgresql": "postgresql", "postgres": "postgresql", "mysql": "mysql",
           "mariadb": "mariadb"}
KINDS = ("sqlite", "postgresql", "mysql", "mariadb")
# Each kind as people write its name (the label of a row that names the database: its own authority's).
NAMES = {"sqlite": "SQLite", "postgresql": "PostgreSQL", "mysql": "MySQL", "mariadb": "MariaDB"}
# Each server's port when the address gives none.
PORTS = {"postgresql": 5432, "mysql": 3306, "mariadb": 3306}
# TLS to the server: none; when the server has it (the default, as PostgreSQL's own clients do); always, the server's
# certificate taken as it is; always, the certificate checked against the CA and the host's name.
TLS_MODES = ("off", "prefer", "on", "verify")
# PostgreSQL's sslmode words read as ours (allow is prefer's weaker twin: the same here).
SSLMODES = {"disable": "off", "allow": "prefer", "prefer": "prefer", "require": "on", "verify-ca": "verify",
            "verify-full": "verify"}
# The pool's defaults: connections a process keeps at most, and how long a request waits for one before the busy
# answer (the site's two workers and four long-work threads, the game's writer and two readers: ten is room for all).
POOL, POOL_WAIT = 10, 5.0
# How long a connection's opening may take before it is a failure.
CONNECT_TIMEOUT = 10.0
# The options an address may carry.
OPTIONS = ("tls", "sslmode", "tls_ca", "sslrootcert", "pool", "pool_wait", "connect_timeout")


class ConfigError(ValueError):
    """An address or a field this program cannot read: said in words with what it expected."""


class Config:
    """One database: its kind and where it is (a file for SQLite, a server for the others), who signs in, how."""

    def __init__(self, kind, path=None, host=None, port=None, name=None, user=None, password=None, tls="prefer",
                 tls_ca=None, pool=POOL, pool_wait=POOL_WAIT, connect_timeout=CONNECT_TIMEOUT, tls_cadata=None,
                 tls_cert=None, tls_key=None):
        if kind not in KINDS:
            raise ConfigError("the database's kind is one of %s, not %r" % (", ".join(KINDS), kind))
        self.kind = kind
        self.path = path
        self.host = host
        self.port = int(port) if port else PORTS.get(kind)
        self.name = name
        self.user = user
        # The password is kept here and nowhere else in this object's words: shown() never says it.
        self.password = password
        if tls not in TLS_MODES:
            raise ConfigError("tls is one of %s, not %r" % (", ".join(TLS_MODES), tls))
        self.tls = tls
        # The connection's own authority's file; the server's trusted authorities as PEM text (server/trust.py),
        # trusted beside the system's; the client certificate's and its key's files, for a server that asks (mTLS).
        self.tls_ca = tls_ca
        self.tls_cadata = tls_cadata
        self.tls_cert = tls_cert
        self.tls_key = tls_key
        self.pool = _whole(pool, "pool", 1, 1000)
        self.pool_wait = _seconds(pool_wait, "pool_wait")
        self.connect_timeout = _seconds(connect_timeout, "connect_timeout")
        if kind == "sqlite":
            if not path:
                raise ConfigError("an SQLite database needs its file's path")
        else:
            for field in ("host", "name", "user"):
                if not getattr(self, field):
                    raise ConfigError("a %s database needs its %s" % (kind, field))

    @property
    def server(self):
        """True for a database on a server (PostgreSQL, MySQL, MariaDB), False for SQLite's file."""
        return self.kind != "sqlite"

    def shown(self):
        """The address as it may be written anywhere: never the password, only that one is set."""
        if self.kind == "sqlite":
            # Three slashes and the path: a relative one as it is, an absolute one with its own slash (four).
            return "sqlite:///%s" % self.path
        options = []
        if self.tls != "prefer":
            options.append("tls=%s" % self.tls)
        if self.tls_ca:
            options.append("tls_ca=%s" % urllib.parse.quote(self.tls_ca, safe="/:"))
        if self.tls_cert:
            # Its certificate's file only: the key is never named, as a password is not.
            options.append("tls_cert=%s" % urllib.parse.quote(self.tls_cert, safe="/:"))
        if self.pool != POOL:
            options.append("pool=%d" % self.pool)
        text = "%s://%s@%s:%d/%s" % (self.kind, urllib.parse.quote(self.user, safe=""), _host(self.host), self.port,
                                     urllib.parse.quote(self.name, safe=""))
        if options:
            text += "?" + "&".join(options)
        return text + (" (password set)" if self.password else " (no password)")

    def same_place(self, other):
        """True when `other` is this same database (the same file, or the same server, database and user): a copy
        from one to itself is refused."""
        if self.kind == "sqlite" or other.kind == "sqlite":
            return (self.kind == other.kind == "sqlite"
                    and os.path.realpath(self.path) == os.path.realpath(other.path))
        # MySQL and MariaDB speak one protocol: either name may be given for the same server.
        family = {"postgresql": "postgresql", "mysql": "mysql", "mariadb": "mysql"}
        return (family[self.kind], self.host.lower(), self.port, self.name) == (
            family[other.kind], other.host.lower(), other.port, other.name)

    def __repr__(self):
        # The address without its password even in a traceback's words.
        return "Config(%s)" % self.shown()


def _host(host):
    """A host as an address writes it: an IPv6 address in brackets."""
    return "[%s]" % host if ":" in host else host


def _whole(value, field, low, high):
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ConfigError("%s is a whole number, not %r" % (field, value)) from None
    if not low <= number <= high:
        raise ConfigError("%s is %d to %d, not %d" % (field, low, high, number))
    return number


def _seconds(value, field):
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ConfigError("%s is a number of seconds, not %r" % (field, value)) from None
    if not 0 < number <= 3600:
        raise ConfigError("%s is more than 0 and at most 3600 seconds, not %s" % (field, value))
    return number


def parse(url, password=None):
    """The Config an address gives (see the module's words). password: one given apart (a file, a variable), which
    takes the place of any in the address."""
    text = (url or "").strip()
    scheme, sep, rest = text.partition(":")
    kind = SCHEMES.get(scheme.lower())
    if not sep or kind is None:
        raise ConfigError("a database's address starts with sqlite:, postgresql:, mysql: or mariadb:, not %r"
                          % _first_part(text))
    if kind == "sqlite":
        if not rest.startswith("///"):
            raise ConfigError("an SQLite address is sqlite:///PATH (relative) or sqlite:////PATH (absolute)")
        path = urllib.parse.unquote(rest[3:])
        if not path:
            raise ConfigError("an SQLite address names its file: sqlite:///data/openDMT3.sqlite")
        return Config("sqlite", path=path)
    parts = urllib.parse.urlsplit(text)
    if parts.fragment:
        raise ConfigError("a database's address has no #part")
    options = urllib.parse.parse_qs(parts.query, keep_blank_values=True, strict_parsing=False)
    unknown = sorted(set(options) - set(OPTIONS))
    if unknown:
        raise ConfigError("the address's options are %s; %s is not one" % (", ".join(OPTIONS), unknown[0]))
    one = {key: values[-1] for key, values in options.items()}
    tls = one.get("tls")
    if tls is None and "sslmode" in one:
        tls = SSLMODES.get(one["sslmode"])
        if tls is None:
            raise ConfigError("sslmode is one of %s, not %r" % (", ".join(SSLMODES), one["sslmode"]))
    try:
        port = parts.port
    except ValueError:
        raise ConfigError("the address's port is a number from 1 to 65535") from None
    name = urllib.parse.unquote(parts.path.lstrip("/"))
    return Config(kind, host=parts.hostname, port=port, name=name or None,
                  user=urllib.parse.unquote(parts.username) if parts.username else None,
                  password=password if password is not None else (
                      urllib.parse.unquote(parts.password) if parts.password else None),
                  tls=tls or "prefer", tls_ca=one.get("tls_ca") or one.get("sslrootcert"),
                  pool=one.get("pool", POOL), pool_wait=one.get("pool_wait", POOL_WAIT),
                  connect_timeout=one.get("connect_timeout", CONNECT_TIMEOUT))


def _first_part(text):
    """The start of something given as an address, for a refusal's words: up to its first @ (a password before it
    stays out of the words)."""
    head = text.split("@", 1)[0] if "@" in text else text
    return head.split("://", 1)[0] + ("://..." if "://" in head else "")
