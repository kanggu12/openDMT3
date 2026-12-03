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
# The oldest of each taken: MySQL 8.0.23 (an upsert's row alias is 8.0.19's, the invisible column that stands for a
# partial unique index 8.0.23's), MariaDB 10.6 (a distribution's own still, Ubuntu 22.04's: before 10.8 it keeps an
# index column's DESC ascending, the same index read backwards; DESCENDING below).
OLDEST = {"mysql": (8, 0, 23), "mariadb": (10, 6, 0)}
# PyMySQL's number for a server that has no TLS when the connection asks for it (the client library's
# CR_SSL_CONNECTION_ERROR).
NO_TLS = 2026
# Each flavor's binary collation without padding (a trailing space counts, as in SQLite).
COLLATION = {"mysql": "utf8mb4_0900_bin", "mariadb": "utf8mb4_nopad_bin"}
# The write lock's statement.
WRITE_LOCK = "SELECT value FROM opendmt3_meta WHERE name = 'writer' FOR UPDATE"


def _number(text):
    """DECIMAL's text as SQLite's value: an int when whole, a float otherwise."""
    value = decimal.Decimal(text)
    return int(value) if value == value.to_integral_value() else float(value)


def version_of(words):
    """(flavor, (major, minor, patch)) from the server's version words: "8.4.13", "11.8.9-MariaDB-ubu2404", and the
    handshake's "5.5.5-10.6.21-MariaDB" (MariaDB before 11 puts 5.5.5- before its version there, for old replication
    clients: SELECT VERSION() says it without)."""
    flavor = "mariadb" if "mariadb" in words.lower() else "mysql"
    if flavor == "mariadb" and words.startswith("5.5.5-"):
        words = words[len("5.5.5-"):]
    found = re.match(r"(\d+)\.(\d+)\.(\d+)", words)
    return flavor, tuple(int(n) for n in found.groups()) if found else (0, 0, 0)


# The first release of each flavor that keeps an index column's DESC (MariaDB before 10.8 takes it and makes the
# column ascending: the same index, read backwards for that order).
DESCENDING = {"mysql": (8, 0, 1), "mariadb": (10, 8, 0)}


def keeps_descending(flavor, version):
    """Whether a server of this flavor and version (major, minor, patch) keeps an index column's DESC."""
    return version >= DESCENDING[flavor]


def shown_version(version):
    """A release as people name it: 10.11 (its first), 8.0.23 (a release within 8.0)."""
    return ".".join(map(str, version[:2] if version[2] == 0 else version))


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
            try:
                raw = self._connect(config, context, purpose)
            except driver.err.OperationalError as e:
                # A server without TLS (MariaDB before 11.4 as installed, or one an admin left without it): PyMySQL
                # given a context asks for TLS and says 2026 when the server has none. prefer goes on without it, as
                # PostgreSQL's does; on and verify stop there, the settings' to change.
                if context is None or not e.args or e.args[0] != NO_TLS:
                    raise
                if config.tls != "prefer":
                    raise errors.Refused("the server at %s gave no TLS, and tls=%s asks for it"
                                         % (config.host, config.tls), dialect=self.name) from None
                raw = self._connect(config, None, purpose)
        except Exception as e:  # noqa: BLE001  (the driver's and the socket's errors, said as the database's)
            raise (self.error(e) or e) from e
        try:
            if config.tls in ("on", "verify") and not isinstance(getattr(raw, "_sock", None), ssl.SSLSocket):
                raise errors.Refused("the server at %s gave no TLS, and tls=%s asks for it" % (config.host, config.tls),
                                     dialect=self.name)
            flavor, version = version_of(raw.get_server_info())
            self.flavor = flavor
            aged = self._too_old(flavor, version)
            if aged is not None:
                # Older than the oldest taken: said so before its session's settings (an older one lacks some).
                raise aged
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

    def _connect(self, config, context, purpose):
        # Named in the server's own lists (its processlist's program) as this program and what the connection is for.
        driver = self._driver
        return driver.connect(host=config.host, port=config.port, user=config.user, password=config.password or "",
                              database=config.name, charset="utf8mb4", autocommit=True,
                              client_flag=driver.constants.CLIENT.FOUND_ROWS, conv=self._conversions,
                              connect_timeout=config.connect_timeout, ssl=context,
                              ssl_disabled=True if context is None else None, program_name="opendmt3-%s" % purpose)

    def _too_old(self, flavor, version):
        """errors.Unsupported (code too_old) of a server older than the oldest taken of its flavor, or None."""
        oldest = OLDEST[flavor]
        if version >= oldest:
            return None
        kind = "MariaDB" if flavor == "mariadb" else "MySQL"
        shown, least = ".".join(map(str, version)), shown_version(oldest)
        return errors.Unsupported(
            "%s %s is older than %s, the oldest openDMT3 runs on: upgrade the server, or keep the SQLite file"
            % (kind, shown, least), code="too_old", dialect=self.name,
            values={"kind": kind, "version": shown, "oldest": least})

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

    def maintenance(self, config):
        # No database: the server's own words are asked without one.
        import copy
        found = copy.copy(config)
        found.name = None
        return found

    def make_database(self, name):
        # utf8mb4 whatever the server's defaults (latin1 on some): the tables give their own collation anyway.
        return "CREATE DATABASE `%s` CHARACTER SET utf8mb4" % str(name).replace("`", "``")

    # The server's grants name an account by its user and the host it signs in from: the commands name that one.
    grants_by_host = True

    def grantee(self, raw):
        # The account the server took ('user'@'host' as CREATE USER made it: the host part may be a pattern).
        cursor = raw.cursor()
        cursor.execute("SELECT CURRENT_USER()")
        user, _, host = cursor.fetchone()[0].rpartition("@")
        return "'%s'@'%s'" % (user.replace("'", "''"), host.replace("'", "''"))

    def may_make(self, raw, name):
        # The account's CREATE on every database, or on this one (a grant on a database not made yet lets it make
        # it), as the server's information_schema lists them for the account it signed in as.
        grantee = self.grantee(raw)
        cursor = raw.cursor()
        cursor.execute("SELECT COUNT(*) FROM information_schema.USER_PRIVILEGES WHERE GRANTEE = %s"
                       " AND PRIVILEGE_TYPE = 'CREATE'", (grantee,))
        if cursor.fetchone()[0]:
            return True
        # A grant's database is a pattern (_ and % match, \_ is a _ itself): the name matched against it as the server
        # matches it.
        cursor.execute("SELECT COUNT(*) FROM information_schema.SCHEMA_PRIVILEGES WHERE GRANTEE = %s"
                       " AND PRIVILEGE_TYPE = 'CREATE' AND %s LIKE TABLE_SCHEMA", (grantee, name))
        return bool(cursor.fetchone()[0])

    @staticmethod
    def _account(config, grantee):
        """The account a command names: the one the server took, else the settings' user from any host."""
        return grantee or "'%s'@'%%'" % str(config.user).replace("'", "''")

    def make_command(self, config, grantee=None):
        # Made if it is not there (the server says the same of a database not there and one the account has no right
        # on), in utf8mb4, and the account's every right on it.
        name = str(config.name).replace("`", "``")
        return ("CREATE DATABASE IF NOT EXISTS `%s` CHARACTER SET utf8mb4; GRANT ALL PRIVILEGES ON `%s`.* TO %s;"
                % (name, name, self._account(config, grantee)))

    def grant_command(self, config, grantee=None):
        return ("GRANT ALL PRIVILEGES ON `%s`.* TO %s;" % (str(config.name).replace("`", "``"),
                                                           self._account(config, grantee)), "create")

    def access_command(self, config, grantee=None):
        # The server says "access denied" alike for a database not there and one the account has no right on: the
        # command that makes it if need be and gives the rights does both.
        return "no_access_or_missing", self.make_command(config, grantee=grantee)

    def write_lock(self):
        return WRITE_LOCK

    def stay_open(self):
        # A day: past any backup's time, whatever the server's own wait_timeout is. MariaDB ends an idle transaction
        # by limits of its own besides, when its admin set them: the hold has only locked a row (WRITE_LOCK), which it
        # counts as a transaction that reads.
        settings = ["SESSION wait_timeout = 86400"]
        if self.flavor == "mariadb":
            settings += ["SESSION idle_transaction_timeout = 0", "SESSION idle_write_transaction_timeout = 0",
                         "SESSION idle_readonly_transaction_timeout = 0"]
        return ["SET " + ", ".join(settings)]

    def lastrowid(self, raw_cursor):
        found = raw_cursor.lastrowid
        return found if found else None

    def idiv(self, a, b):
        # MySQL's / gives a decimal (0.0083 for 0, measured); DIV is the whole number toward zero.
        return "(%s) DIV (%s)" % (a, b)

    NOW = "UNIX_TIMESTAMP()"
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

    def keep_for_reading(self, tables):
        return []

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
        """Why this server cannot hold openDMT3's database, or None: errors.Unsupported, its code (too_old,
        no_innodb) and values for the pages, its words the log's English with what to do."""
        flavor, version, words, _ = self.server(connection)
        aged = self._too_old(flavor, version)
        if aged is not None:
            return aged
        engines = connection.execute("SELECT SUPPORT FROM information_schema.ENGINES WHERE ENGINE = 'InnoDB'"
                                     ).fetchone()
        if engines is None or engines[0] not in ("YES", "DEFAULT"):
            return errors.Unsupported("this server has no InnoDB, which openDMT3's tables need: turn it on in the "
                                      "server's settings", code="no_innodb", dialect=self.name)
        return None
