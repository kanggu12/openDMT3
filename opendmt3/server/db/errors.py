"""What went wrong in a database, said the same way for every backend.

Each driver raises its own exceptions with its own codes: PostgreSQL's SQLSTATE (pg8000 puts it in the error's "C"),
MySQL's and MariaDB's error numbers (PyMySQL's first argument), SQLite's words ("database is locked"). The server needs
one answer to a few questions about each: may the work be tried again (the database was held, a deadlock, the
connection was lost), is the database refusing writes for now (a standby during a failover), was a value already
there. Every server backend's error is raised as one of the classes below, from the driver's own (its `__cause__`);
SQLite's errors stay sqlite3's own (SQLite's code paths are as they were), and `kind_of()` reads both.

The words of an error are the server's own and name no password: a driver never puts one in its messages.
"""

import sqlite3


class Error(Exception):
    """A server backend's error: `code` is its SQLSTATE or error number (a string), `dialect` the backend's name.
    values: what a refusal of the layer's own names (a first start's: servers.FIRST_START, a dialect's refusal), for
    the pages to say it in the reader's words (strings: db.refusal.<code>); the message is the log's English."""

    def __init__(self, message, code=None, dialect=None, values=None):
        super().__init__(message)
        self.code = code
        self.dialect = dialect
        self.values = dict(values or {})


class Busy(Error):
    """Held by another connection longer than the wait allowed (a lock's wait, a statement's time, the pool full):
    the work may be tried again later."""


class Deadlock(Error):
    """Two transactions waited for each other and the server ended this one: tried again at once, it goes through."""


class Conflict(Error):
    """A serialization failure: another transaction's change came between this one's read and its write."""


class Gone(Error):
    """The connection was lost, refused, or the server is shutting down or starting: a new connection may work."""


class ReadOnly(Error):
    """The server takes no writes for now (a standby, a failover going on, a read-only switch)."""


class Duplicate(Error):
    """A value a unique key already holds."""


class Refused(Error):
    """The server refused this program itself: a wrong user or password, a database it does not have, a right the
    user lacks, a TLS the server cannot give. Trying again changes nothing; the settings do."""


class HoldLost(Refused):
    """The hold on every other write (Database.writes_held: a restore's, a reset's) ended before the change under it was
    kept: nothing of it was. Not tried again within the hold, which does not come back; a new restore or reset works."""


class Unsupported(Error):
    """The server is one this program cannot use as it is (too old, the wrong encoding, a missing feature)."""


# Every database's error, a server's and SQLite's own: what `except` takes where one kind is as good as another.
DATABASE = (Error, sqlite3.Error)


class _Done:
    """db.write's answer for work found done before (its mark kept by an earlier try whose commit's answer was lost)."""

    def __repr__(self):
        return "DONE"


DONE = _Done()

# The kinds the game server's write tries again (each try in a transaction of its own, nothing of a failed one kept).
RETRY = (Busy, Deadlock, Conflict, Gone, ReadOnly)

# PostgreSQL's SQLSTATEs by kind (the codes these questions need; any other is a plain Error).
POSTGRESQL = {
    "40P01": Deadlock,      # deadlock_detected
    "40001": Conflict,      # serialization_failure
    "55P03": Busy,          # lock_not_available: lock_timeout passed
    "57014": Busy,          # query_canceled: statement_timeout passed
    "53300": Busy,          # too_many_connections
    "25006": ReadOnly,      # read_only_sql_transaction
    "57P01": Gone,          # admin_shutdown
    "57P02": Gone,          # crash_shutdown
    "57P03": Gone,          # cannot_connect_now: starting or in recovery
    "08000": Gone, "08001": Gone, "08003": Gone, "08004": Gone, "08006": Gone,   # connection exceptions
    "23505": Duplicate,     # unique_violation
    "28P01": Refused,       # invalid_password
    "28000": Refused,       # invalid_authorization_specification
    "3D000": Refused,       # invalid_catalog_name: no such database
    "42501": Refused,       # insufficient_privilege
}

# MySQL's and MariaDB's error numbers by kind.
MYSQL = {
    1213: Deadlock,         # ER_LOCK_DEADLOCK
    1205: Busy,             # ER_LOCK_WAIT_TIMEOUT
    3024: Busy,             # ER_QUERY_TIMEOUT (MySQL's max_execution_time)
    1969: Busy,             # ER_STATEMENT_TIMEOUT (MariaDB's max_statement_time)
    1040: Busy,             # ER_CON_COUNT_ERROR: too many connections
    1290: ReadOnly,         # ER_OPTION_PREVENTS_STATEMENT (--read-only)
    1836: ReadOnly,         # ER_READ_ONLY_MODE
    1792: ReadOnly,         # ER_CANT_EXECUTE_IN_READ_ONLY_TRANSACTION
    2002: Gone, 2003: Gone, 2006: Gone, 2013: Gone, 2055: Gone,   # can't connect, gone away, lost
    4031: Gone,             # ER_CLIENT_INTERACTION_TIMEOUT: closed by the server for being idle
    1053: Gone,             # ER_SERVER_SHUTDOWN
    1927: Gone,             # ER_CONNECTION_KILLED (MariaDB)
    1317: Gone,             # ER_QUERY_INTERRUPTED (the session killed under it)
    1062: Duplicate,        # ER_DUP_ENTRY
    1045: Refused,          # ER_ACCESS_DENIED_ERROR
    1044: Refused,          # ER_DBACCESS_DENIED_ERROR
    1049: Refused,          # ER_BAD_DB_ERROR
    1142: Refused,          # ER_TABLEACCESS_DENIED_ERROR
    1227: Refused,          # ER_SPECIFIC_ACCESS_DENIED_ERROR
}


def kind_of(error):
    """The kind of any database error (a class above), SQLite's included; None for an error that is not one."""
    if isinstance(error, Error):
        return type(error)
    if isinstance(error, sqlite3.Error):
        text = str(error).lower()
        if isinstance(error, sqlite3.OperationalError) and ("locked" in text or "busy" in text):
            return Busy
        if isinstance(error, sqlite3.IntegrityError) and "unique" in text:
            return Duplicate
        return Error
    return None


def retryable(error):
    """True when the work may be tried again on this error (RETRY's kinds, SQLite's "locked" among them)."""
    kind = kind_of(error)
    return kind is not None and issubclass(kind, RETRY)
