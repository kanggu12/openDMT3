"""PostgreSQL through pg8000 (pure Python: nothing compiled in any package).

Each connection is set up once when it opens:

- TLS as the settings say (config.TLS_MODES): prefer tries TLS first and goes on without it when the server has none
  (PostgreSQL's own clients do the same), on requires it, verify checks the server's certificate and name.
- The session's limits: a lock waited for at most BUSY seconds (lock_timeout: then errors.Busy, as SQLite's busy
  wait), a transaction left idle closed after a minute, and for the site's connections a statement cut at
  STATEMENT_SECONDS (a slow database answers busy, never a pile of waiting requests); the game server's statements
  have no limit (its writes go through, however long a restore holds them).
- The answers as SQLite's: numeric (what SUM of a bigint gives) as an int when whole, else a float; true and false
  as 1 and 0.

The write lock is a transaction's advisory lock on one key (pg_advisory_xact_lock): held until the commit or the
rollback, nothing to release, and it works through PgBouncer's transaction pooling.
"""

import decimal
import re
import socket
import ssl

from opendmt3.server.db import errors, servers, tls

# Seconds a statement waits for a lock (BUSY_SECONDS, the busy wait SQLite's connections have), and the site's
# statements' longest run.
BUSY = 15
STATEMENT_SECONDS = 30
# A transaction left open and idle this long is ended by the server (a program that died between two statements).
IDLE_IN_TRANSACTION = 60
# The advisory locks' keys: one for the writes (db.immediate), one for the schema's upgrade. Any two numbers; these
# spell "odt3" and a digit.
WRITE_KEY = 0x6F647433_00000001
SCHEMA_KEY = 0x6F647433_00000002
# The oldest PostgreSQL taken (the oldest the first start's matrix and the layer's tests run on: tests/e2e/db/init.sh,
# run.sh), and the encoding the database must have.
OLDEST = 130000
ENCODING = "UTF8"


def _quoted(name):
    """A name as an identifier in PostgreSQL's words: as it is when plain lower-case letters, digits and _, else in
    double quotes (its own doubled)."""
    text = str(name)
    return text if re.fullmatch(r"[a-z_][a-z0-9_]*", text) else '"%s"' % text.replace('"', '""')


# The OIDs whose text this module reads as SQLite would give it.
NUMERIC, BOOL = 1700, 16


def _number(text):
    """numeric's text as SQLite's value: an int when whole (SUM of integers), a float otherwise (an average)."""
    try:
        return int(text)
    except ValueError:
        value = decimal.Decimal(text)
        return int(value) if value == value.to_integral_value() else float(value)


def _truth(text):
    """A boolean as SQLite's 1 or 0 (`SELECT x = y` answers one)."""
    return 1 if text in ("t", "true") else 0


class Dialect(servers.Dialect):
    name = "postgresql"
    placeholders = "numbered"

    def __init__(self):
        # pg8000's own placeholder reading, the module's setting: qmark leaves our $1, $2 and every % as they are
        # (qmark.py has turned each ? outside quotes into $n already, so pg8000 finds none to turn).
        import pg8000.dbapi
        pg8000.dbapi.paramstyle = "qmark"
        self._driver = pg8000.dbapi

    def _context(self, config):
        """The TLS context for the settings' mode (None for off): db/tls.py's, every connection's."""
        try:
            return tls.context(config.tls, cadata=config.tls_cadata, cafile=config.tls_ca, certfile=config.tls_cert,
                               keyfile=config.tls_key)
        except tls.TLSError as e:
            raise errors.Refused(str(e), code="tls_" + e.code, dialect=self.name) from None

    def open(self, config, purpose):
        # The name connected to, for a certificate that is for another (tls.explain).
        self._host = config.host
        context = self._context(config)
        try:
            try:
                raw = self._connect(config, context, purpose)
            except self._driver.InterfaceError as e:
                # pg8000 says "Server refuses SSL" for a server without TLS: prefer goes on without it; on and verify
                # stop there, the settings' to change (never a loss to try again).
                if context is None or "ssl" not in str(e).lower():
                    raise
                if config.tls != "prefer":
                    raise errors.Refused("the server at %s gave no TLS, and tls=%s asks for it"
                                         % (config.host, config.tls), dialect=self.name) from None
                raw = self._connect(config, None, purpose)
        except Exception as e:  # noqa: BLE001  (the driver's and the socket's errors, said as the database's)
            raise (self.error(e) or e) from e
        try:
            # Autocommit: each statement its own transaction unless db.immediate or begin() opens one.
            raw.autocommit = True
            raw.register_in_adapter(NUMERIC, _number)
            raw.register_in_adapter(BOOL, _truth)
            settings = ["SET lock_timeout = '%ds'" % BUSY,
                        "SET idle_in_transaction_session_timeout = '%ds'" % IDLE_IN_TRANSACTION]
            if purpose == "site":
                settings.append("SET statement_timeout = '%ds'" % STATEMENT_SECONDS)
            cursor = raw.cursor()
            # One round trip: without parameters pg8000 sends the text as one simple query, its statements in turn.
            cursor.execute("; ".join(settings))
        except Exception as e:  # noqa: BLE001
            raw.close()
            raise (self.error(e) or e) from e
        return raw

    def _connect(self, config, context, purpose):
        # Named in the server's own lists (pg_stat_activity) as this program and what the connection is for.
        return self._driver.connect(user=config.user, password=config.password, host=config.host,
                                    port=config.port, database=config.name, ssl_context=context,
                                    timeout=config.connect_timeout, application_name="opendmt3-%s" % purpose)

    def ping(self, raw):
        cursor = raw.cursor()
        cursor.execute("SELECT 1")
        cursor.fetchall()

    def error(self, exc):
        import pg8000.exceptions as pe
        if isinstance(exc, errors.Error):
            return exc
        if isinstance(exc, pe.DatabaseError) and exc.args and isinstance(exc.args[0], dict):
            fields = exc.args[0]
            code = fields.get("C", "")
            # The server's own refusal of a connection without the client certificate it asks for (28000).
            asked = tls.explain(Exception(fields.get("M", "")))
            if asked is not None and asked[0] == "client_cert_required":
                return errors.Refused(asked[1], code="tls_" + asked[0], dialect=self.name)
            kind = errors.POSTGRESQL.get(code)
            if kind is None and code[:2] == "08":
                kind = errors.Gone
            return (kind or errors.Error)(fields.get("M", "") or str(exc), code=code, dialect=self.name)
        if isinstance(exc, pe.InterfaceError) and "failed transaction" in str(exc):
            # pg8000's own refusal of a COMMIT after a statement of the transaction failed: the connection is fine,
            # the transaction is over (a ROLLBACK ends it); a mistake of ours, never a loss to try again.
            return errors.Error(str(exc), dialect=self.name)
        explained = tls.explain(exc, getattr(self, "_host", None))
        if explained is not None and explained[0] != "other" or isinstance(exc, ssl.SSLCertVerificationError):
            # A certificate that does not check out, a client certificate asked for or refused: the settings' (or
            # the trusted authorities'), never the network's, and never a loss to try again.
            code, words = explained if explained is not None else ("other", str(exc))
            return errors.Refused(words, code="tls_" + code, dialect=self.name)
        if isinstance(exc, (pe.InterfaceError, OSError, socket.timeout, ssl.SSLError, ConnectionError)):
            # The network or the connection itself: lost, refused, closed, timed out.
            return errors.Gone(str(exc) or type(exc).__name__, dialect=self.name)
        if isinstance(exc, pe.Error):
            return errors.Error(str(exc), dialect=self.name)
        return None

    def write_lock(self):
        return "SELECT pg_advisory_xact_lock(%d)" % WRITE_KEY

    def stay_open(self):
        return ["SET idle_in_transaction_session_timeout = 0"]

    # postgres, every account's to connect to as PostgreSQL makes it (PUBLIC's CONNECT); template1 where it is not.
    maintenance_names = ("postgres", "template1")

    def maintenance(self, config):
        # The server's own database every account may connect to (PUBLIC's CONNECT, as PostgreSQL makes it).
        import copy
        found = copy.copy(config)
        found.name = "postgres"
        return found

    def make_database(self, name):
        # UTF8 whatever the server's own locale (C for its order: the tables give each text column "C" anyway), from
        # template0, which takes any encoding.
        return "CREATE DATABASE %s ENCODING 'UTF8' LC_COLLATE 'C' LC_CTYPE 'C' TEMPLATE template0" % _quoted(name)

    def may_make(self, raw, name):
        cursor = raw.cursor()
        cursor.execute("SELECT rolcreatedb OR rolsuper FROM pg_roles WHERE rolname = current_user")
        found = cursor.fetchone()
        return bool(found and found[0])

    def make_command(self, config, name=None, grantee=None):
        # The account its owner, in UTF8 whatever the server's own locale (template0 takes any encoding); a role is
        # named by its name alone (grantee: MySQL's).
        return ("CREATE DATABASE %s OWNER %s ENCODING 'UTF8' LC_COLLATE 'C' LC_CTYPE 'C' TEMPLATE template0;"
                % (_quoted(name or config.name), _quoted(config.user)))

    def grant_command(self, config, grantee=None):
        # PostgreSQL 15 gives no account but the database's owner CREATE on its schema public (an older one gives it
        # to every account, unless its admin took it back).
        return "GRANT CREATE ON SCHEMA public TO %s;" % _quoted(config.user), "public_create"

    def access_command(self, config, grantee=None):
        # The database's CONNECT right (PUBLIC has it as PostgreSQL makes a database; an admin may take it back), and
        # the schema's CREATE beside it, in the same breath: an account that is not the database's owner has none
        # from PostgreSQL 15 on, and would be refused again one step later.
        user = _quoted(config.user)
        return "no_access", ("GRANT CONNECT ON DATABASE %s TO %s; GRANT CREATE ON SCHEMA public TO %s;"
                             % (_quoted(config.name), user, user))

    def schema_lock(self):
        """The upgrade's lock, taken inside the upgrade's one transaction."""
        return "SELECT pg_advisory_xact_lock(%d)" % SCHEMA_KEY

    def idiv(self, a, b):
        # DIV: the whole quotient toward zero for integers and for numerics alike (SUM of a BIGINT is a NUMERIC, whose
        # `/` keeps its fraction); a NUMERIC answer comes back as an int when whole (_number).
        return "DIV(%s, %s)" % (a, b)

    def server(self, connection):
        """(the version's number, its words, the encoding) of the server behind a Connection."""
        row = connection.execute("SELECT current_setting('server_version_num'), version(),"
                                 " current_setting('server_encoding')").fetchone()
        return int(row[0]), row[1], row[2]

    def refusal(self, connection):
        """Why this server cannot hold openDMT3's database, or None: errors.Unsupported, its code (too_old, encoding)
        and values for the pages, its words the log's English with what to do (servers.FIRST_START's way)."""
        number, words, encoding = self.server(connection)
        if number < OLDEST:
            # server_version_num: 130022 is 13.22 (from 10 on, two numbers).
            version, oldest = "%d.%d" % (number // 10000, number % 10000), "%d" % (OLDEST // 10000)
            return errors.Unsupported(
                "PostgreSQL %s is older than %s, the oldest openDMT3 runs on: upgrade the server, or keep the SQLite "
                "file" % (version, oldest), code="too_old", dialect=self.name,
                values={"kind": "PostgreSQL", "version": version, "oldest": oldest})
        if encoding.upper() != ENCODING:
            # Another database of the account's in UTF8 (the one named stays as it is: it may hold another's data).
            config = connection.database.config
            command = self.make_command(config, name="%s_utf8" % config.name)
            return errors.Unsupported(
                "the database %s is in %s, and openDMT3 keeps its names in UTF8; as the server's admin, make one in "
                "UTF8 and name it in the address: %s" % (config.name, encoding, command), code="encoding",
                dialect=self.name, values={"name": config.name, "encoding": encoding, "command": command})
        return None
