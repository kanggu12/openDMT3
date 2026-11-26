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
# The oldest PostgreSQL taken, and the encoding the database must have.
OLDEST = 150000
ENCODING = "UTF8"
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
        """Why this server cannot hold openDMT3's database, in words, or None."""
        number, words, encoding = self.server(connection)
        if number < OLDEST:
            return "PostgreSQL %d.%d is older than the 15 openDMT3 needs" % (number // 10000, number % 10000 // 100)
        if encoding.upper() != ENCODING:
            return ("the database's encoding is %s; openDMT3 needs UTF8 (CREATE DATABASE ... ENCODING 'UTF8'"
                    " TEMPLATE template0)" % encoding)
        return None
