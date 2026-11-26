"""MySQL and MariaDB through PyMySQL (pure Python; `cryptography`, which the packages carry, for MySQL 8's
caching_sha2_password sign-in when there is no TLS).

One module for both: they speak one protocol, and where they differ (the recursion limit's name, a statement's time
limit, the upsert's form) the server's version says which it is (`flavor`: "mysql" or "mariadb"), whatever the
address's scheme said.

Each connection is set up once when it opens:

- TLS as the settings say: prefer uses it when the server has it (PyMySQL's own way) and goes on without it otherwise;
  on refuses a connection that ended up without it; verify checks the server's certificate and name.
- rowcount counts the rows an UPDATE found, as SQLite's does (CLIENT.FOUND_ROWS), not only those it changed.
- The session's rules: STRICT_TRANS_TABLES (a value too long for its column is an error, never cut short),
  ONLY_FULL_GROUP_BY (MariaDB then refuses a bare column beside MAX(), as MySQL does, instead of answering another
  row's value), READ COMMITTED, a lock waited for at most BUSY seconds, the recursion limits raised (MySQL's 1,000
  stops a walk with an error; MariaDB's 1,000 cut one without any: both measured), and for the site's connections a
  statement cut at STATEMENT_SECONDS.
- A whole-number DECIMAL (what SUM gives) comes back as an int, else a float, as SQLite's values.

The write lock is a row lock: SELECT ... FOR UPDATE on the writer's row of opendmt3_meta, held until the commit or the
rollback, nothing to release, through any proxy.
"""

import decimal
import re
import socket
import ssl

from opendmt3.server.db import errors, servers, tls

# Seconds a statement waits for a row lock, and the site's statements' longest run.
BUSY = 15
STATEMENT_SECONDS = 30
# How many rounds a recursive CTE may take (a walk takes one a chart: thousands).
RECURSION = 1000000
# The session's SQL modes: values never cut or bent to fit, a GROUP BY that names what it shows, no silent engine.
SQL_MODE = ("STRICT_TRANS_TABLES,ONLY_FULL_GROUP_BY,NO_ENGINE_SUBSTITUTION,ERROR_FOR_DIVISION_BY_ZERO,"
            "NO_ZERO_DATE,NO_ZERO_IN_DATE")
# The oldest of each taken: MySQL 8.0.19 (the row alias of an upsert), MariaDB 10.11 (the oldest it maintains).
OLDEST = {"mysql": (8, 0, 19), "mariadb": (10, 11, 0)}
# Each flavor's binary collation without padding (a trailing space counts, as in SQLite).
COLLATION = {"mysql": "utf8mb4_0900_bin", "mariadb": "utf8mb4_nopad_bin"}
# The write lock's statement.
WRITE_LOCK = "SELECT value FROM opendmt3_meta WHERE name = 'writer' FOR UPDATE"


def _number(text):
    """DECIMAL's text as SQLite's value: an int when whole, a float otherwise."""
    value = decimal.Decimal(text)
    return int(value) if value == value.to_integral_value() else float(value)


def version_of(words):
    """(flavor, (major, minor, patch)) from the server's version words: "8.4.13", "11.8.9-MariaDB-ubu2404"."""
    flavor = "mariadb" if "mariadb" in words.lower() else "mysql"
    found = re.match(r"(\d+)\.(\d+)\.(\d+)", words)
    return flavor, tuple(int(n) for n in found.groups()) if found else (0, 0, 0)


class Dialect(servers.Dialect):
    name = "mysql"
    placeholders = "format"

    def __init__(self, kind="mysql"):
        import pymysql
        import pymysql.converters
        self._driver = pymysql
        # The flavor the address named; each connection learns the real one from its server (open()).
        self.name = kind
        self.flavor = kind
        conversions = dict(pymysql.converters.conversions)
        for field in (pymysql.constants.FIELD_TYPE.NEWDECIMAL, pymysql.constants.FIELD_TYPE.DECIMAL):
            conversions[field] = _number
        self._conversions = conversions

    def _ssl(self, config):
        """PyMySQL's TLS context for the settings' mode, None for off: db/tls.py's, every connection's."""
        try:
            return tls.context(config.tls, cadata=config.tls_cadata, cafile=config.tls_ca, certfile=config.tls_cert,
                               keyfile=config.tls_key)
        except tls.TLSError as e:
            raise errors.Refused(str(e), code="tls_" + e.code, dialect=self.name) from None

    def open(self, config, purpose):
        driver = self._driver
        # The name connected to, for a certificate that is for another (tls.explain).
        self._host = config.host
        context = self._ssl(config)
        try:
            raw = driver.connect(host=config.host, port=config.port, user=config.user,
                                 password=config.password or "", database=config.name, charset="utf8mb4",
                                 autocommit=True, client_flag=driver.constants.CLIENT.FOUND_ROWS, conv=self._conversions,
                                 connect_timeout=config.connect_timeout, ssl=context,
                                 ssl_disabled=True if context is None else None,
                                 program_name="opendmt3-%s" % purpose)
        except Exception as e:  # noqa: BLE001  (the driver's and the socket's errors, said as the database's)
            raise (self.error(e) or e) from e
        try:
            if config.tls in ("on", "verify") and not isinstance(getattr(raw, "_sock", None), ssl.SSLSocket):
                raise errors.Refused("the server at %s gave no TLS, and tls=%s asks for it" % (config.host, config.tls),
                                     dialect=self.name)
            flavor, _ = version_of(raw.get_server_info())
            self.flavor = flavor
            settings = ["SESSION sql_mode = '%s'" % SQL_MODE, "SESSION innodb_lock_wait_timeout = %d" % BUSY]
            if flavor == "mariadb":
                settings.append("SESSION max_recursive_iterations = %d" % RECURSION)
                if purpose == "site":
                    settings.append("SESSION max_statement_time = %d" % STATEMENT_SECONDS)
            else:
                settings.append("SESSION cte_max_recursion_depth = %d" % RECURSION)
                if purpose == "site":
                    settings.append("SESSION max_execution_time = %d" % (STATEMENT_SECONDS * 1000))
            cursor = raw.cursor()
            cursor.execute("SET " + ", ".join(settings))
            cursor.execute("SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")
        except BaseException as e:
            raw.close()
            if isinstance(e, Exception) and not isinstance(e, errors.Error):
                raise (self.error(e) or e) from e
            raise
        return raw

    def ping(self, raw):
        raw.ping(reconnect=False)

    def error(self, exc):
        driver = self._driver
        if isinstance(exc, errors.Error):
            return exc
        # A certificate that does not check out, or a client certificate asked for or refused, first: PyMySQL wraps
        # the ssl error in its own OperationalError (2003, "Can't connect"), which read as a lost connection would be
        # tried again for ever, never said.
        asked = tls.explain(exc, getattr(self, "_host", None))
        if asked is not None and asked[0] != "other":
            return errors.Refused(asked[1], code="tls_" + asked[0], dialect=self.name)
        if isinstance(exc, driver.err.MySQLError):
            code = exc.args[0] if exc.args and isinstance(exc.args[0], int) else None
            message = exc.args[1] if len(exc.args) > 1 else str(exc)
            if isinstance(exc, driver.err.InterfaceError) or code == 0:
                # PyMySQL's own "the connection is closed" (0, ''): lost.
                return errors.Gone(message or "the connection is closed", code=str(code), dialect=self.name)
            kind = errors.MYSQL.get(code, errors.Error)
            return kind(message, code=None if code is None else str(code), dialect=self.name)
        explained = tls.explain(exc, getattr(self, "_host", None))
        if explained is not None and explained[0] != "other" or isinstance(exc, ssl.SSLCertVerificationError):
            # A certificate that does not check out, a client certificate asked for or refused: the settings' (or
            # the trusted authorities'), never the network's, and never a loss to try again.
            code, words = explained if explained is not None else ("other", str(exc))
            return errors.Refused(words, code="tls_" + code, dialect=self.name)
        if isinstance(exc, (OSError, socket.timeout, ssl.SSLError, ConnectionError, EOFError)):
            return errors.Gone(str(exc) or type(exc).__name__, dialect=self.name)
        if isinstance(exc, RuntimeError) and "cryptography" in str(exc):
            # PyMySQL without `cryptography` against MySQL 8's sign-in over a plain connection (the packages carry it).
            return errors.Refused("this MySQL's sign-in (caching_sha2_password) needs TLS or the cryptography package",
                                  dialect=self.name)
        return None

    def write_lock(self):
        return WRITE_LOCK

    def lastrowid(self, raw_cursor):
        found = raw_cursor.lastrowid
        return found if found else None

    def idiv(self, a, b):
        # MySQL's / gives a decimal (0.0083 for 0, measured); DIV is the whole number toward zero.
        return "(%s) DIV (%s)" % (a, b)

    # InnoDB's own snapshot of one moment, read only (MySQL 5.6 and MariaDB 10.0 or later). Only REPEATABLE READ
    # reads one moment: under the session's READ COMMITTED (connect) WITH CONSISTENT SNAPSHOT is ignored and each
    # statement reads the moment it runs (a backup's count of a table then took a row its read did not, measured
    # under the crowd), so the transaction it opens is set to REPEATABLE READ first (SET TRANSACTION: the next one).
    SNAPSHOT = ("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ",
                "START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
    # Its tables' data and indexes, as InnoDB counts them.
    SIZE = ("SELECT COALESCE(SUM(data_length + index_length), 0) FROM information_schema.tables"
            " WHERE table_schema = DATABASE()")

    def insert_new(self, sql, key):
        # No ON CONFLICT: the key set to itself on a duplicate (INSERT IGNORE would also pass a foreign key's refusal
        # by as a warning, probed). The connection counts found rows (CLIENT.FOUND_ROWS), so a duplicate counts 1.
        return "%s ON DUPLICATE KEY UPDATE %s = %s" % (sql, key, key)

    def temp_table(self, name, columns):
        # MySQL's and MariaDB's word for it.
        return "CREATE TEMPORARY TABLE IF NOT EXISTS %s (%s)" % (name, columns)

    def empty(self, tables):
        # A DELETE a table, those referring to others first: MySQL's TRUNCATE ends the transaction and refuses a
        # table another one refers to.
        return ["DELETE FROM %s" % table for table in reversed(tables)]

    def analyze(self, tables):
        # MySQL's and MariaDB's words: one statement for every table, which answers a row of each table's outcome.
        return ["ANALYZE TABLE %s" % ", ".join(tables)]

    def upsert(self, sql, key, columns):
        # VALUES(c), the new row's value: MariaDB refuses MySQL's row alias (probed), and MySQL 8 still takes VALUES()
        # (a mysql:// address may name either flavor). The key is the table's own unique one.
        return "%s ON DUPLICATE KEY UPDATE %s" % (sql, ", ".join("%s = VALUES(%s)" % (c, c) for c in columns))

    def server(self, connection):
        """(flavor, version, words, the default collation's character set) of the server behind a Connection."""
        row = connection.execute("SELECT VERSION(), @@character_set_database").fetchone()
        flavor, version = version_of(row[0])
        return flavor, version, row[0], row[1]

    def refusal(self, connection):
        """Why this server cannot hold openDMT3's database, in words, or None."""
        flavor, version, words, _ = self.server(connection)
        oldest = OLDEST[flavor]
        if version < oldest:
            return "%s %s is older than the %s openDMT3 needs" % (
                "MariaDB" if flavor == "mariadb" else "MySQL", words, ".".join(map(str, oldest)))
        engines = connection.execute("SELECT SUPPORT FROM information_schema.ENGINES WHERE ENGINE = 'InnoDB'"
                                     ).fetchone()
        if engines is None or engines[0] not in ("YES", "DEFAULT"):
            return "this server has no InnoDB, which openDMT3's tables need"
        return None
