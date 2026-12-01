"""Every setting of the server, defined once, and where each one's value comes from.

A setting (Setting) has a key ("database.host"), a type, a default, its environment variable, its command-line
flag, whether it is a secret, when a change takes effect, and its words for the pages. The server's command line, the
reading of the environment, the admin site's Server tab, the API (GET and PATCH /api/v1/server/settings) and the
docs' table are all made from the one list (REGISTRY), so no surface has a setting the others lack. Other parts add
theirs the same way (register(): the external sign-in's providers, the cache).

Where a value comes from, the first that has one:

1. the command line (a flag given on it: never one that only fell back to its default);
2. the environment (Helm's values, compose's .env, a service manager's): OPENDMT3_...; a secret also as
   OPENDMT3_..._FILE, a file holding it (a Docker or Kubernetes secret), which wins over the plain variable;
3. the server's own files in its data folder: settings.json for the values, secrets.json (0600, its owner's alone)
   for the secrets: what setup, expose and the Server tab write;
4. the default.

A value the command line or the environment gives is the deployment's: the page shows it with where it is set and
offers no field for it (Discourse's rule), and the API refuses to change it. A secret is never read back out: the
page, the API and the logs say whether it is set, never what it is, and it is never in a backup (the files are not
the database). A change takes effect at the next start ("start") or at once ("now"); a start setting changed on the
page shows what runs and what comes, side by side, until the server starts again.
"""

import json
import os
import re
import threading

# The files in the data folder: the values, and the secrets apart (0600).
FILE, SECRETS = "settings.json", "secrets.json"
# What a change waits for: the next start, or nothing.
START, NOW = "start", "now"
# Where a value came from, as the page and the API say it.
SOURCES = ("command line", "environment", "file", "default")


# The server's services (DESIGN 11): "all" runs every one in this process; a split runs "game" (the cabinets' port),
# "site" (the players' pages, the API, downloads and updates) and "admin" (the admin pages, the jobs, the daily
# backup), each a process of its own on one database server.
ROLES = ("all", "game", "site", "admin")


class SettingsError(ValueError):
    """A value a setting refuses, or a change the deployment fixes: in words, with the setting's key."""

    def __init__(self, message, key=None, fixed=False):
        super().__init__(message)
        self.key = key
        # True when the deployment gives the setting (the command line, the environment, or never the page's).
        self.fixed = fixed


class Setting:
    """One setting. kind: "text", "int", "bool", "choice", "secret" (text never read back out). choices: a choice's
    values. low/high: an int's bounds. flag: its command-line flag ("--database"), env: its environment variable,
    file: its key in settings.json (the standalone package's own names where it has them), applies: START or NOW,
    editable: False for what only the deployment gives (the data folder, a container's published side), group: the
    page's section, words: (English, Korean) its name on the page."""

    __slots__ = ("key", "kind", "default", "flag", "env", "file", "applies", "editable", "group", "words", "choices",
                 "low", "high", "check", "shown")

    def __init__(self, key, kind, default=None, flag=None, env=None, file=None, applies=START, editable=True,
                 group=None, words=None, choices=None, low=None, high=None, check=None, shown=None):
        self.key = key
        self.kind = kind
        self.default = default
        self.flag = flag
        self.env = env
        self.file = file or key
        self.applies = applies
        self.editable = editable
        self.group = group or key.split(".", 1)[0]
        self.words = words or (key, key)
        self.choices = choices
        self.low, self.high = low, high
        # check(value): raises SettingsError for a value the type allows and the setting does not.
        self.check = check
        # shown(value): the words a value is shown in where it may hold a secret of its own (an address with its
        # password): what the page and the API show in its place.
        self.shown = shown

    @property
    def secret(self):
        return self.kind == "secret"

    def read(self, value):
        """A value from the command line, the environment, a file or the page as this setting's own: refused in
        words when it is none it takes (None and "" are the setting left unset)."""
        if value is None or (isinstance(value, str) and value.strip() == "" and self.kind != "secret"):
            return None
        if self.kind == "int":
            try:
                number = int(str(value).strip())
            except ValueError:
                raise SettingsError("%s is a whole number" % self.key, self.key) from None
            if (self.low is not None and number < self.low) or (self.high is not None and number > self.high):
                raise SettingsError("%s is %s to %s" % (self.key, self.low, self.high), self.key)
            value = number
        elif self.kind == "bool":
            if isinstance(value, bool):
                pass
            elif str(value).strip().lower() in ("1", "true", "yes", "on"):
                value = True
            elif str(value).strip().lower() in ("0", "false", "no", "off"):
                value = False
            else:
                raise SettingsError("%s is on or off" % self.key, self.key)
        elif self.kind == "choice":
            value = str(value).strip()
            if value not in self.choices:
                raise SettingsError("%s is one of %s" % (self.key, ", ".join(self.choices)), self.key)
        elif self.kind == "pem":
            # A certificate's (or several) PEM text: its lines kept, the text around them trimmed.
            value = str(value).strip()
            if "\x00" in value or "-----BEGIN " not in value:
                raise SettingsError("%s is a PEM certificate (-----BEGIN CERTIFICATE-----)" % self.key, self.key)
            value += "\n"
        else:
            value = str(value)
            if "\x00" in value or (self.kind != "secret" and any(ord(c) < 32 for c in value)):
                raise SettingsError("%s holds characters that are not text" % self.key, self.key)
            if self.kind == "text":
                value = value.strip()
        if self.check is not None:
            self.check(value)
        return value


REGISTRY = {}
_lock = threading.Lock()


def register(*settings):
    """Add settings to the one list (each key once); returns them."""
    with _lock:
        for setting in settings:
            if setting.key in REGISTRY:
                raise ValueError("%s is defined twice" % setting.key)
            REGISTRY[setting.key] = setting
    return settings


def _port(key, default, flag, env, file, words, group="listeners", editable=True):
    return Setting(key, "int", default, flag=flag, env=env, file=file, group=group, words=words, low=0, high=65535,
                   editable=editable)


def _url(value):
    if value and not re.match(r"^https?://[^\s/]+", value):
        raise SettingsError("an address starts with http:// or https://")


# The settings 0.6.0 has. Their flags and variables are the server's own of before (server/__main__.py), kept.
register(
    # Where the database is (db/config.py): the address, or the fields; the password apart, never in the address shown.
    # An address may hold its password: shown without it, and given by the deployment alone (the page keeps fields).
    Setting("database.url", "text", None, flag="--database", env="OPENDMT3_DATABASE", group="database",
            editable=False, shown=lambda url: _shown_address(url), words=("Database address", "데이터베이스 주소")),
    Setting("database.kind", "choice", "sqlite", env="OPENDMT3_DB_KIND", group="database",
            choices=("sqlite", "postgresql", "mysql", "mariadb"), words=("Kind", "종류")),
    Setting("database.host", "text", None, env="OPENDMT3_DB_HOST", group="database", words=("Server", "서버")),
    Setting("database.port", "int", None, env="OPENDMT3_DB_PORT", group="database", low=1, high=65535,
            words=("Port", "포트")),
    Setting("database.name", "text", None, env="OPENDMT3_DB_NAME", group="database", words=("Database", "데이터베이스")),
    Setting("database.user", "text", None, env="OPENDMT3_DB_USER", group="database", words=("User", "사용자")),
    Setting("database.password", "secret", None, env="OPENDMT3_DB_PASSWORD", group="database",
            words=("Password", "비밀번호")),
    Setting("database.tls", "choice", "prefer", env="OPENDMT3_DB_TLS", group="database",
            choices=("off", "prefer", "on", "verify"), words=("TLS", "TLS")),
    Setting("database.tls_ca", "text", None, env="OPENDMT3_DB_TLS_CA", group="database",
            words=("TLS certificate authority", "TLS 인증 기관")),
    # A client certificate and its key, for a database server that asks for one (mTLS): the certificate shown as its
    # facts, the key a secret (never shown; its file its owner's alone).
    Setting("database.tls_cert", "pem", None, env="OPENDMT3_DB_TLS_CERT", group="database",
            shown=lambda pem: _pem_shown(pem), words=("Client certificate", "클라이언트 인증서")),
    Setting("database.tls_key", "secret", None, env="OPENDMT3_DB_TLS_KEY", group="database",
            words=("Client key", "클라이언트 키")),
    Setting("database.pool", "int", 10, env="OPENDMT3_DB_POOL", group="database", low=1, high=1000,
            words=("Connections", "연결")),
    # How long a request waits for a free connection, and for a server to answer a new one, in seconds.
    Setting("database.pool_wait", "int", 5, env="OPENDMT3_DB_POOL_WAIT", group="database", low=1, high=120,
            words=("Wait for a connection", "연결 기다림")),
    Setting("database.connect_timeout", "int", 10, env="OPENDMT3_DB_CONNECT_TIMEOUT", group="database", low=1,
            high=120, words=("Wait for the server", "서버 기다림")),
    # The listeners: where each listens and on which port.
    Setting("game.host", "text", "127.0.0.1", flag="--host", group="listeners", words=("Game address", "게임 주소")),
    _port("game.port", 4725, "--port", "OPENDMT3_GAME_PORT", "game_port", ("Game port", "게임 포트")),
    Setting("site.host", "text", None, flag="--web-host", group="listeners", words=("Site address", "사이트 주소")),
    _port("site.port", 4730, "--web-port", "OPENDMT3_WEB_PORT", "web_port", ("Site port", "사이트 포트")),
    _port("admin.port", 4731, "--admin-port", "OPENDMT3_ADMIN_PORT", "admin_port", ("Admin port", "관리 포트")),
    Setting("admin.host", "text", "127.0.0.1", flag="--admin-host", env="OPENDMT3_ADMIN_HOST", file="admin_host",
            group="listeners", words=("Admin address", "관리 주소")),
    Setting("site.address", "text", None, flag="--site-address", env="OPENDMT3_SITE_ADDRESS", file="site_address",
            group="site", check=_url, words=("Players' address", "플레이어 주소")),
    Setting("site.webhook", "secret", None, flag="--webhook", env="OPENDMT3_WEBHOOK", file="webhook", group="site",
            words=("Chat webhook", "채팅 웹훅")),
    Setting("site.proxy", "text", None, flag="--proxy", file="proxy", group="site",
            words=("Reverse proxy", "리버스 프록시")),
    # Which of the server's services this process runs: all of them (one process, the default), or one of
    # a split, each in a process (a container, a pod) of its own on one database server; the deployment says it.
    Setting("server.role", "choice", "all", flag="--role", env="OPENDMT3_ROLE", file="role", group="listeners",
            editable=False, choices=ROLES, words=("Service", "서비스")),
    # The operations listener and the metrics on it.
    _port("ops.port", 4729, "--ops-port", "OPENDMT3_OPS_PORT", "ops_port", ("Operations port", "운영 포트")),
    Setting("ops.host", "text", "127.0.0.1", flag="--ops-host", env="OPENDMT3_OPS_HOST", file="ops_host",
            group="listeners", words=("Operations address", "운영 주소")),
    Setting("metrics.enabled", "bool", False, flag="--metrics", env="OPENDMT3_METRICS", group="metrics",
            words=("Metrics", "메트릭")),
    Setting("metrics.token", "secret", None, env="OPENDMT3_METRICS_TOKEN", group="metrics",
            words=("Metrics token", "메트릭 토큰")),
    # The trusted authorities the deployment gives every outgoing TLS connection (server/trust.py: the page's own
    # are the data folder's certs/): PEM text, or OPENDMT3_TRUST_CA_FILE (a Secret mounted).
    Setting("trust.ca", "pem", None, env="OPENDMT3_TRUST_CA", editable=False, group="trust",
            shown=lambda pem: _pem_shown(pem), words=("Trusted authorities", "신뢰하는 인증 기관")),
    # What only the deployment says: never on the page's fields.
    Setting("server.data", "text", "data", flag="--data", env="OPENDMT3_DATA", editable=False, group="server",
            words=("Data folder", "데이터 폴더")),
)


# A cache the services share (services/cache.py, DESIGN 10): Redis 6.2 or later, or Valkey 7.2 or later, at one
# address; none by default. The deployment's whole address (OPENDMT3_CACHE, redis:// or rediss://, its password apart),
# or the Server tab's fields; the password a secret (OPENDMT3_CACHE_PASSWORD, or its _FILE). TLS checks the server's
# certificate against the trusted authorities (the Trust tab's and the system's) with verify.
register(
    Setting("cache.url", "text", None, flag="--cache", env="OPENDMT3_CACHE", group="cache", editable=False,
            shown=lambda url: _shown_cache(url), words=("Cache address", "캐시 주소")),
    Setting("cache.kind", "choice", "none", env="OPENDMT3_CACHE_KIND", group="cache", choices=("none", "redis"),
            words=("Cache", "캐시")),
    Setting("cache.host", "text", None, env="OPENDMT3_CACHE_HOST", group="cache", words=("Server", "서버")),
    Setting("cache.port", "int", 6379, env="OPENDMT3_CACHE_PORT", group="cache", low=1, high=65535,
            words=("Port", "포트")),
    Setting("cache.db", "int", 0, env="OPENDMT3_CACHE_DB", group="cache", low=0, high=15,
            words=("Database number", "데이터베이스 번호")),
    Setting("cache.user", "text", None, env="OPENDMT3_CACHE_USER", group="cache", words=("User", "사용자")),
    Setting("cache.password", "secret", None, env="OPENDMT3_CACHE_PASSWORD", group="cache",
            words=("Password", "비밀번호")),
    Setting("cache.tls", "choice", "off", env="OPENDMT3_CACHE_TLS", group="cache", choices=("off", "on", "verify"),
            words=("TLS", "TLS")),
)


def _shown_cache(url):
    """A cache's address as it may be shown: never its password, or in words why it cannot be read."""
    from opendmt3.server.services import cache
    try:
        return cache.parse(url).shown()
    except cache.CacheError as e:
        return "(an address that cannot be read: %s)" % e

def _pem_shown(pem):
    """A PEM's facts in words (its first certificate's subject and end), never its text."""
    from opendmt3.server import trust
    try:
        found = trust.blocks(pem)
        facts = trust.describe(found[0])
        more = " and %d more" % (len(found) - 1) if len(found) > 1 else ""
        return "%s, valid until %s%s" % (facts["subject"], trust._day(facts["not_after"]), more)
    except trust.TrustError as e:
        return "(a certificate that cannot be read: %s)" % e


def _shown_address(url):
    """A database's address as it may be shown: never its password (db.config.Config.shown), or in words why it
    cannot be read."""
    from opendmt3.server.db import config as dbconfig
    try:
        return dbconfig.parse(url).shown()
    except dbconfig.ConfigError as e:
        return "(an address that cannot be read: %s)" % e


def secret_env(setting):
    """A secret's (or a PEM's) file variable: OPENDMT3_X_FILE beside OPENDMT3_X."""
    return setting.env + "_FILE" if setting.env else None


class Value:
    """A setting's value as it is now: the value (never shown for a secret), where it came from, the variable or flag
    that fixes it (None when the page may change it), and the value waiting for the next start."""

    __slots__ = ("setting", "value", "source", "fixed_by", "pending")

    def __init__(self, setting, value, source, fixed_by=None, pending=None):
        self.setting, self.value, self.source, self.fixed_by, self.pending = setting, value, source, fixed_by, pending

    def view(self):
        """The value as the page and the API show it: a secret's "set" alone."""
        s = self.setting
        out = {"key": s.key, "group": s.group, "words": {"en": s.words[0], "ko": s.words[1]}, "kind": s.kind,
               "source": self.source, "applies": s.applies,
               "editable": s.editable and self.fixed_by is None}
        if self.fixed_by:
            out["fixed_by"] = self.fixed_by
        if s.secret:
            out["set"] = self.value is not None
        else:
            out["value"] = s.shown(self.value) if (s.shown and self.value is not None) else self.value
            if s.choices:
                out["choices"] = list(s.choices)
        if self.pending is not None:
            coming = self.pending[1]
            out["next_start"] = {"set": coming is not None} if s.secret else (
                s.shown(coming) if (s.shown and coming is not None) else coming)
        return out


class Settings:
    """The server's settings for one run: read from `argv` (the command line as given), `environ` and the data
    folder's files, as the module's words say."""

    def __init__(self, data, argv=(), environ=None, registry=None, copied=()):
        self.data = data
        self.argv = list(argv)
        self.environ = dict(os.environ if environ is None else environ)
        self.registry = REGISTRY if registry is None else registry
        # The flags the program that started the server copied from settings.json as they are (the server's own
        # program, opendmt3-server, gives its kept ports and addresses that way): read as the file's, so the page may
        # change them there, never as the command line's.
        self.copied = frozenset(copied)
        # What the files held when this run started: the start settings keep these until the next start.
        self._started = self._files()

    # ----------------------------------------------------------------------------------------------- reading

    def _files(self):
        return _read(os.path.join(self.data, FILE)), _read(os.path.join(self.data, SECRETS))

    def _given(self, setting):
        """The command line's value of a setting's flag (the last given), or None: `--flag value` or
        `--flag=value`, a bool's flag alone."""
        if not setting.flag:
            return None
        found = None
        for i, word in enumerate(self.argv):
            if word == setting.flag:
                if setting.kind == "bool":
                    found = True
                elif i + 1 < len(self.argv):
                    found = self.argv[i + 1]
            elif word.startswith(setting.flag + "="):
                found = word.split("=", 1)[1]
        return found

    def _from_env(self, setting):
        """(value, the variable) from the environment, a secret's file first; (None, None) when neither is set."""
        if (setting.secret or setting.kind == "pem") and secret_env(setting) in self.environ:
            name = secret_env(setting)
            path = self.environ[name]
            try:
                with open(path, encoding="utf-8") as f:
                    # A file's last line end is not part of the secret (echo and editors add one).
                    return f.read().rstrip("\r\n"), name
            except OSError as e:
                raise SettingsError("%s names %s, which cannot be read (%s)" % (name, path, e.strerror),
                                    setting.key) from None
        if setting.env and setting.env in self.environ:
            return self.environ[setting.env], setting.env
        return None, None

    def value(self, key, files=None):
        """The setting `key`'s Value now (files: the files' contents to read, the ones the run started with by
        default: what a start setting runs with)."""
        setting = self.registry[key]
        given = self._given(setting)
        if given is not None and setting.flag in self.copied and files is None:
            # A copy of the file's value the program that started the server gave on the command line: what runs,
            # read as the file's (the page changes it there, and that program gives the new one at the next start).
            return Value(setting, setting.read(given), "file")
        if given is not None and setting.flag not in self.copied:
            return Value(setting, setting.read(given), "command line", fixed_by=setting.flag)
        found, name = self._from_env(setting)
        # An empty variable is the setting left unset, a secret's too: Compose's ${VAR:-} hands every name its file
        # lists, set or not (compose.yaml's DB_PASSWORD), and an empty one must not put a page's password away. A
        # secret's file is read as it is, empty or not: the deployment wrote it.
        if found is not None and (found != "" or name == secret_env(setting)):
            return Value(setting, setting.read(found), "environment", fixed_by=name)
        values, secrets = files if files is not None else self._started
        kept = (secrets if setting.secret else values).get(setting.file)
        if kept is not None:
            return Value(setting, setting.read(kept), "file")
        return Value(setting, setting.default, "default")

    def get(self, key):
        """The value a setting runs with."""
        return self.value(key).value

    def check(self):
        """Every setting read once, as the start runs with it: SettingsError at once, naming where the value refused
        was given (the command line's flag, the variable, the data folder's file), rather than half way through."""
        for key, setting in self.registry.items():
            try:
                self.value(key)
            except SettingsError as e:
                raise SettingsError(self._where(setting, str(e)), key) from None

    def _where(self, setting, words):
        """A refused value's words with where it was given, as value() read it: the command line's flag, a secret's
        file variable (its own words name it and its file when that file cannot be read), the variable, or the data
        folder's file with its own name of the setting and what to do there."""
        if self._given(setting) is not None and setting.flag not in self.copied:
            return "%s: %s" % (setting.flag, words)
        if (setting.secret or setting.kind == "pem") and secret_env(setting) in self.environ:
            name = secret_env(setting)
            return words if name in words else "%s: %s" % (name, words)
        if setting.env and setting.env in self.environ:
            return "%s: %s" % (setting.env, words)
        path = os.path.join(self.data, SECRETS if setting.secret else FILE)
        if setting.file != setting.key:
            # The file's own name of it (the standalone package's: web_port for site.port), the key beside it.
            words = words.replace(setting.key, "%s (%s)" % (setting.file, setting.key), 1)
        return "%s: %s; put it right there, or take it out for the default" % (path, words)

    def unknown(self):
        """The keys the data folder's files hold that are no setting of this server (another version's, or a typo):
        left as they are, and said in the start's log."""
        known = {s.file for s in self.registry.values()}
        values, secrets = self._started
        return sorted(k for k in list(values) + list(secrets) if k not in known)

    def values(self):
        """Every setting's Value, with a start setting's value waiting for the next start beside it."""
        now = self._files()
        out = []
        for key, setting in self.registry.items():
            running = self.value(key)
            if running.fixed_by is None and setting.applies == START:
                coming = self.value(key, files=now)
                if coming.value != running.value:
                    running.pending = (coming.source, coming.value)
            out.append(running)
        return out

    def view(self):
        """Every setting as the page and the API show them, by group (no secret's value in it)."""
        groups = {}
        for value in self.values():
            groups.setdefault(value.setting.group, []).append(value.view())
        return {"groups": groups, "restart": any("next_start" in v for vs in groups.values() for v in vs)}

    # ----------------------------------------------------------------------------------------------- changing

    def change(self, changes):
        """Keep `changes` ({key: value}; None takes a value out, back to the default) in the data folder's files.
        Refused whole, nothing kept, when one key is unknown, fixed by the deployment, not the page's, or its value
        refused. Returns the keys that wait for the next start."""
        read = {}
        for key, value in changes.items():
            setting = self.registry.get(key)
            if setting is None:
                raise SettingsError("there is no setting %s" % key, key)
            current = self.value(key)
            if not setting.editable:
                raise SettingsError("%s is the deployment's to give, never the page's" % key, key, fixed=True)
            if current.fixed_by:
                raise SettingsError("%s is set by %s: change it there" % (key, current.fixed_by), key, fixed=True)
            read[key] = setting.read(value)
        values, secrets = self._files()
        for key, value in read.items():
            setting = self.registry[key]
            target = secrets if setting.secret else values
            if value is None:
                target.pop(setting.file, None)
            else:
                target[setting.file] = value
        _write(os.path.join(self.data, FILE), values, 0o600)
        _write(os.path.join(self.data, SECRETS), secrets, 0o600)
        return sorted(k for k in read if self.registry[k].applies == START)


def _read(path):
    """A settings file's table: none (no file, or one with nothing in it) is no setting; one that is not JSON, or not
    a table, is refused with what to do about it (the server never starts on defaults the owner did not choose)."""
    try:
        # utf-8-sig: a file an editor saved with a byte-order mark (Windows' Notepad did) reads as one without.
        with open(path, encoding="utf-8-sig") as f:
            text = f.read()
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise SettingsError("%s cannot be read (%s): put it right, or move it away to start with the defaults"
                            % (path, e)) from None
    if not text.strip():
        return {}
    try:
        found = json.loads(text)
    except ValueError as e:
        raise SettingsError("%s is not JSON (%s): put it right, or move it away to start with the defaults"
                            % (path, e)) from None
    if not isinstance(found, dict):
        raise SettingsError("%s is not a table of settings ({\"key\": value, ...}): put it right, or move it away to "
                            "start with the defaults" % path)
    return found


def _write(path, content, mode):
    """A file written whole, readable by its owner only, then moved over the old one (a reader never sees half)."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    partial = path + ".part"
    fd = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(content, f, indent=1, sort_keys=True, ensure_ascii=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        try:
            os.remove(partial)
        except OSError:
            pass
        raise
    os.chmod(partial, mode)
    os.replace(partial, path)


def database_config(settings):
    """The database's db.config.Config from the settings: the address when one is given (the password apart wins),
    else the fields; SQLite's file in the data folder by default."""
    from opendmt3.server.db import config as dbconfig
    password = settings.get("database.password")
    url = settings.get("database.url")
    # The trusted authorities (the page's and the deployment's), and the client certificate and key as files.
    from opendmt3.server import trust
    cert, key = trust.client_files(settings.data, "database", settings.get("database.tls_cert"),
                                   settings.get("database.tls_key"))
    if url:
        config = dbconfig.parse(url, password=password)
        config.tls_cadata = trust.bundle(settings.data, settings)
        config.tls_cert, config.tls_key = config.tls_cert or cert, config.tls_key or key
        return config
    kind = settings.get("database.kind") or "sqlite"
    if kind == "sqlite":
        # The data folder's own file, as the server has always kept it.
        return dbconfig.Config("sqlite", path=os.path.join(os.path.abspath(settings.data), "openDMT3.sqlite"))
    return dbconfig.Config(kind, host=settings.get("database.host"), port=settings.get("database.port"),
                           name=settings.get("database.name"), user=settings.get("database.user"), password=password,
                           tls_cadata=trust.bundle(settings.data, settings), tls_cert=cert, tls_key=key,
                           tls=settings.get("database.tls") or "prefer", tls_ca=settings.get("database.tls_ca"),
                           pool=settings.get("database.pool") or dbconfig.POOL,
                           pool_wait=settings.get("database.pool_wait") or dbconfig.POOL_WAIT,
                           connect_timeout=settings.get("database.connect_timeout") or dbconfig.CONNECT_TIMEOUT)


# The settings the server's start reads (server/__main__.py), each beside the attribute of the command line's
# arguments it fills: what the command line and the environment say as before, the data folder's file where they say
# nothing, the default last.
ARGUMENTS = (("game.host", "host"), ("game.port", "port"), ("site.host", "web_host"), ("site.port", "web_port"),
             ("admin.port", "admin_port"), ("admin.host", "admin_host"), ("site.address", "site_address"),
             ("site.webhook", "webhook"), ("site.proxy", "proxy"), ("ops.port", "ops_port"), ("ops.host", "ops_host"),
             ("metrics.enabled", "metrics"), ("server.role", "role"))


def apply(args, settings):
    """Fill the server's arguments from the settings (ARGUMENTS); returns args."""
    for key, attribute in ARGUMENTS:
        setattr(args, attribute, settings.get(key))
    return args


def _database_authority(settings):
    """The database connection's own authority file (database.tls_ca), for the Server tab's trusted authorities, its
    kind as the row's label: [("database", "PostgreSQL", path)]. None for SQLite, which opens a file, no connection."""
    from opendmt3.server.db import config as dbconfig
    path = settings.get("database.tls_ca")
    if not path:
        return []
    # The kind the settings name (the next start's): an address's scheme when an address is given, else the field.
    url = settings.get("database.url")
    kind = dbconfig.SCHEMES.get(str(url).partition(":")[0].lower()) if url else settings.get("database.kind")
    if (kind or "sqlite") == "sqlite":
        return []
    return [("database", dbconfig.NAMES.get(kind), path)]


def _register_own():
    from opendmt3.server import trust
    trust.own_authority(_database_authority)


_register_own()
