"""A server backend (PostgreSQL, MySQL, MariaDB) behind the same surface the server's code uses of sqlite3.

`Database` is one configured server with its pools; `connect()` lends a `Connection` whose `execute()` takes the
server's statements as they are written for SQLite (`?` placeholders, qmark.py) and answers a `Cursor` with sqlite3's
own surface: `fetchone()`, `fetchall()`, `fetchmany()`, iteration, `rowcount`, `lastrowid` (MySQL's; PostgreSQL's
inserts ask for their id with `insert_id()`), `description`. Rows are rows.Row: by name and by position, as
sqlite3.Row.

What a backend does its own way is its `Dialect` (postgresql.py, mysql.py): how it connects and sets up each
connection, its write lock, its errors' kinds, the SQL that differs.

A `Connection` keeps no transaction open by itself: each statement is its own (autocommit, as the server's SQLite
connections are), and a transaction is what `begin()` or `begin_write()` opens and `commit()` or `rollback()` ends
(db.immediate and db.write do both). A connection whose server was lost is put back broken and a new one is borrowed
at its next statement, so a connection held for good (the game server's) heals between transactions; within one, the
loss ends the transaction and is raised (errors.Gone), and the work is tried again whole by whoever began it.
"""

import contextlib
import re
import threading
import time

from opendmt3.server.db import errors, pool as pools, qmark, rows

# What a connection is borrowed for, and the session each one gets (Dialect.session): the site's requests have a
# time limit on every statement, the game server's never (its writes go through, however long a restore holds them).
PURPOSES = ("site", "game")
# The servers' own codes for a database of that name not there (PostgreSQL's 3D000, MySQL's and MariaDB's 1049), and
# for a right the account does not have (PostgreSQL's 42501; MySQL's and MariaDB's 1044 for a database, 1142 for a
# table's command).
MISSING = frozenset(("3D000", "1049"))
DENIED = frozenset(("42501", "1044", "1142"))


class Dialect:
    """What one kind of server does its own way. Subclasses: postgresql.Dialect, mysql.Dialect."""

    # The backend's name (config.KINDS), and the placeholders' form its driver takes (qmark.convert's dialect).
    name = None
    placeholders = None

    def open(self, config, purpose):
        """A driver connection to the server of `config`, signed in, its session set for `purpose`."""
        raise NotImplementedError

    def ping(self, raw):
        """Raise when `raw` no longer answers."""
        raise NotImplementedError

    def close(self, raw):
        raw.close()

    def error(self, exc):
        """The errors.Error (a kind of it) that the driver's exception `exc` is, or None when it is none of the
        database's (a programming error of ours)."""
        raise NotImplementedError

    def write_lock(self):
        """The statement that takes the database-wide write lock inside a transaction (db.immediate)."""
        raise NotImplementedError

    # What lets a transaction stay open with nothing asked of it for as long as a hold on the writes lasts
    # (Database.writes_held), where the session's limits, the server's or openDMT3's own, would end it.
    def stay_open(self):
        """The statements that take those limits off this connection's session (closed after, never lent again)."""
        return []

    # A first start's words (Database.make, upgrade.prepare): the database made when it is not there, or the one
    # command the server's admin runs, and the right the account lacks to make tables, with its command.

    # The server's own databases to connect to for making another, in the order tried.
    maintenance_names = (None,)

    def maintenance(self, config):
        """A copy of `config` naming the server's own database, to make the one `config` names from."""
        raise NotImplementedError

    def make_database(self, name):
        """The statement that makes the database `name` in the encoding openDMT3's tables need."""
        raise NotImplementedError

    def may_make(self, raw, name):
        """Whether the account on the driver's connection `raw` may make the database `name`."""
        raise NotImplementedError

    # Whether the server's grants name an account by its user and the host it signs in from (MySQL's and MariaDB's
    # 'user'@'host'): the commands then name the one the server took (grantee()), never a guess of '%'.
    grants_by_host = False

    def grantee(self, raw):
        """The account the driver's connection `raw` signed in as, as the server's grants name it, or None where its
        user's name alone names it."""
        return None

    def make_command(self, config, grantee=None):
        """What the server's admin runs to make the database `config` names for its account (one line); grantee: the
        account as the server's grants name it (grantee()), else the settings' user."""
        raise NotImplementedError

    def grant_command(self, config, grantee=None):
        """What gives the account of `config` the right to make tables in its database (one line), and that right's
        code (RIGHTS)."""
        raise NotImplementedError

    def access_command(self, config, grantee=None):
        """(FIRST_START's code, the one line) for an account the server refused its database: what lets it in."""
        raise NotImplementedError

    def lastrowid(self, raw_cursor):
        """The id of the row an INSERT just made, where the driver tells it (MySQL); None elsewhere."""
        return None

    # The SQL that differs (each a fragment the services' statements put in their text).

    # The statements that open a read-only transaction reading one moment (Connection.begin_snapshot), in their order:
    # PostgreSQL's.
    SNAPSHOT = ("BEGIN ISOLATION LEVEL REPEATABLE READ, READ ONLY",)
    # The database's own clock, whole seconds since the epoch, as a term of a statement: what the services of a split,
    # on hosts whose clocks may be apart, tell one another's times by. PostgreSQL's.
    NOW = "CAST(EXTRACT(EPOCH FROM clock_timestamp()) AS BIGINT)"
    # The bytes the database takes on its server (the Status tab's size, where SQLite's is its file's): PostgreSQL's.
    SIZE = "SELECT pg_database_size(current_database())"

    def greatest(self, *terms):
        return "GREATEST(%s)" % ", ".join(terms)

    def least(self, *terms):
        return "LEAST(%s)" % ", ".join(terms)

    def idiv(self, a, b):
        """Whole-number division as SQLite's `/` of two integers: rounds toward zero."""
        raise NotImplementedError

    def insert_new(self, sql, key):
        """An INSERT (`sql`, its VALUES) that leaves a row already holding its key as it is, as SQLite's INSERT OR
        IGNORE does for a key (PostgreSQL's and SQLite's upsert, nothing done; `key` names the conflicting column for
        a backend that needs one)."""
        return sql + " ON CONFLICT DO NOTHING"

    def temp_table(self, name, columns):
        """The statement that makes this connection's own temporary table `name` (columns: its definition) when it has
        none yet; it is named without a schema everywhere (SQLite finds its temp table first)."""
        return "CREATE TEMP TABLE IF NOT EXISTS %s (%s)" % (name, columns)

    def empty(self, tables):
        """The statements that take every row out of `tables` (in the order of their references: a table after the
        ones it refers to) inside one transaction: PostgreSQL's TRUNCATE of them all at once, where a DELETE checks
        each row's references one by one (300,000 plays ran past the connection's 10 s, measured). It locks them in the
        order named, each before the tables it refers to, as an INSERT beside it does (a launcher's row, then its
        account): the other way round the two waited for each other, and the server ended the restore as a deadlock."""
        return ["TRUNCATE TABLE %s" % ", ".join(reversed(tables))]

    def keep_for_reading(self, tables):
        """The statements a snapshot (Connection.begin_snapshot) holds `tables` with before it reads any: PostgreSQL's
        weakest lock, which nothing but an emptying (empty) or a step of the tables waits for, in the order empty()
        names them. Taken as each table was read, the two waited for each other (a backup by another process, and a
        restore: the server ended the restore as a deadlock), and a table emptied before its turn was read as empty,
        whatever the snapshot's moment. None where the rows are deleted: a snapshot still reads those."""
        return ["LOCK TABLE %s IN ACCESS SHARE MODE" % ", ".join(reversed(tables))]

    def analyze(self, tables):
        """The statements that count the rows and values of `tables` again for the server's planner: after a copy
        fills new tables, whose statistics still say empty until the server's own counting comes round (minutes; a
        page's statement then took 8.9 s on MySQL where it takes 46 ms once counted, measured)."""
        return ["ANALYZE %s" % ", ".join(tables)]

    def upsert(self, sql, key, columns):
        """An INSERT (`sql`) whose row, when one with its `key` is there already, gives that row the new values of
        `columns` instead (PostgreSQL's ON CONFLICT, as SQLite's)."""
        return "%s ON CONFLICT(%s) DO UPDATE SET %s" % (sql, key, ", ".join("%s = excluded.%s" % (c, c)
                                                                             for c in columns))


class Cursor:
    """A statement's answer with sqlite3.Cursor's surface."""

    __slots__ = ("_raw", "_make", "description", "rowcount", "lastrowid")

    def __init__(self, raw, dialect):
        self._raw = raw
        self.description = raw.description
        # The rows' class, by the answer's column names; None for a statement that answers no rows.
        self._make = rows.kind(tuple(column[0] for column in raw.description)) if raw.description else None
        # As sqlite3: the rows an INSERT, UPDATE or DELETE touched (MySQL's found rows: mysql.py), -1 for a query.
        self.rowcount = raw.rowcount if raw.description is None else -1
        self.lastrowid = dialect.lastrowid(raw)

    def fetchone(self):
        found = self._raw.fetchone() if self._make is not None else None
        return None if found is None else self._make(found)

    def fetchall(self):
        if self._make is None:
            return []
        make = self._make
        return [make(r) for r in self._raw.fetchall()]

    def fetchmany(self, size=1):
        if self._make is None:
            return []
        make = self._make
        return [make(r) for r in self._raw.fetchmany(size)]

    def __iter__(self):
        if self._make is None:
            return iter(())
        make = self._make
        return (make(r) for r in iter(self._raw.fetchone, None))

    def close(self):
        self._raw.close()


# A statement that writes rows (counted in a connection's total_changes): its first word.
WRITES = re.compile(r"\s*(INSERT|UPDATE|DELETE|REPLACE)\b", re.IGNORECASE)
# An INSERT whose VALUES are placeholders alone (a service's many rows, the copy's batches), with an ON CONFLICT after
# them or nothing: its head, its row of placeholders and its tail.
MANY_ROWS = re.compile(r"^(\s*INSERT\s+INTO\s+.+?\s+VALUES\s*)(\(\s*\?(?:\s*,\s*\?)*\s*\))(\s*(?:ON\s+CONFLICT\b.*)?)$",
                       re.IGNORECASE | re.DOTALL)
# Rows one such statement carries at most on PostgreSQL, and values (its protocol counts a statement's values in 16
# bits: 65,535 at most).
MANY_ROWS_MOST = 1000
MANY_VALUES_MOST = 30000


# The write locks this thread holds for a whole block (Database.writes_held): each the connection that holds it.
_held = threading.local()


def _held_here(config):
    """The connection by which this thread holds the writes of the database `config` names (whichever Database object
    reaches it), or None."""
    for connection in getattr(_held, "connections", ()):
        if connection.database.config.same_place(config):
            return connection
    return None


class Connection:
    """One borrowed connection to a server backend, with sqlite3.Connection's surface the server's code uses.

    lent: the site's request connection (db.Lent's way): close() leaves it open for the request's next part, and
    release() gives it back once the answer is sent. Otherwise close() gives it back."""

    # A connection of a pool's (web/work.py gives a request's back between its turns on a thread; SQLite's has none).
    pooled = True

    def __init__(self, database, purpose, lent=False):
        self.database = database
        self.dialect = database.dialect
        self.purpose = purpose
        self.lent = lent
        # The driver's connection, borrowed now and again after a loss (_raw_now).
        self._raw = None
        self._transaction = False
        self._closed = False
        # The rows this connection's INSERTs, UPDATEs and DELETEs touched, as sqlite3's total_changes counts them (the
        # game server tells its own writes from another's by it: services/firsts.py).
        self.total_changes = 0
        self._raw_now()

    # ------------------------------------------------------------------------------------------- statements

    @property
    def in_transaction(self):
        return self._transaction

    def execute(self, sql, parameters=()):
        """Run one statement written for SQLite (`?` placeholders); a Cursor of its answer."""
        values = tuple(parameters) if parameters else ()
        text, count = qmark.convert(sql, self.dialect.name, bool(values))
        if count != len(values):
            # As sqlite3's ProgrammingError: the statement and its values do not match (our own mistake).
            raise ValueError("the statement has %d placeholders and %d values were given" % (count, len(values)))
        raw = self._raw_now()
        cursor = raw.cursor()
        try:
            if values:
                cursor.execute(text, values)
            else:
                cursor.execute(text)
        except Exception as e:  # noqa: BLE001  (each driver's own errors: said as the database's kinds)
            raise self._failed(e) from e
        self._count(text, cursor)
        return Cursor(cursor, self.dialect)

    def _count(self, text, cursor):
        """Add a write's rows to total_changes (a statement that is no INSERT, UPDATE or DELETE adds none)."""
        if WRITES.match(text) and cursor.rowcount and cursor.rowcount > 0:
            self.total_changes += cursor.rowcount

    def executemany(self, sql, seq_of_parameters):
        """One statement for each set of values (PyMySQL joins an INSERT's into multi-row INSERTs, and so does this on
        PostgreSQL: _many_rows)."""
        seq = [tuple(p) for p in seq_of_parameters]
        if not seq:
            return None
        if self.dialect.name == "postgresql":
            found = MANY_ROWS.match(sql)
            if found is not None:
                return self._many_rows(found, seq)
        text, count = qmark.convert(sql, self.dialect.name, True)
        raw = self._raw_now()
        cursor = raw.cursor()
        try:
            cursor.executemany(text, seq)
        except Exception as e:  # noqa: BLE001
            raise self._failed(e) from e
        self._count(text, cursor)
        return Cursor(cursor, self.dialect)

    def _many_rows(self, found, seq):
        """An INSERT's rows sent in statements of many rows each (INSERT ... VALUES (...), (...), ...) where pg8000's
        executemany sends a statement a row, a round trip each: 2,000 rows of a temporary table took 1.2 s of a page
        and the copy of 440,000 rows 255 s (measured). A statement holds rows whose values are of the same kinds
        (None goes with any): PostgreSQL finds one type for each column of a VALUES list, and text beside a number
        in one column would be refused where each row alone is taken."""
        head, row, tail = found.group(1), found.group(2), found.group(3)
        width = row.count("?")
        for values in seq:
            if len(values) != width:
                raise ValueError("the statement has %d placeholders and %d values were given" % (width, len(values)))
        most = max(1, min(MANY_ROWS_MOST, MANY_VALUES_MOST // width))
        raw = self._raw_now()
        cursor = raw.cursor()
        touched = 0
        start = 0
        while start < len(seq):
            # The run of rows from `start` whose values are of the kinds of the run's first row's, `most` at most.
            kinds = [type(v) for v in seq[start]]
            end = start + 1
            while end < len(seq) and end - start < most:
                values = seq[end]
                if any(v is not None and k is not type(None) and type(v) is not k for v, k in zip(values, kinds)):
                    break
                # A kind the first row left open (None there) is the first value's that has one.
                kinds = [type(v) if k is type(None) else k for v, k in zip(values, kinds)]
                end += 1
            chunk = seq[start:end]
            text, count = qmark.convert(head + ", ".join([row] * len(chunk)) + tail, self.dialect.name, True)
            try:
                cursor.execute(text, [v for values in chunk for v in values])
            except Exception as e:  # noqa: BLE001
                raise self._failed(e) from e
            if cursor.rowcount and cursor.rowcount > 0:
                touched += cursor.rowcount
            start = end
        self.total_changes += touched
        answer = Cursor(cursor, self.dialect)
        # The rows every statement touched, as one executemany's.
        answer.rowcount = touched
        return answer

    def insert_id(self, sql, parameters=()):
        """Run an INSERT (written for SQLite) and give the id of the row it made: RETURNING id on PostgreSQL,
        the driver's lastrowid on MySQL and MariaDB (sqlite3's lastrowid's place)."""
        if self.dialect.name == "postgresql":
            row = self.execute(sql + " RETURNING id", parameters).fetchone()
            return row[0] if row is not None else None
        return self.execute(sql, parameters).lastrowid

    # ----------------------------------------------------------------------------------------- transactions

    def begin(self):
        """Open a transaction (a read's one moment, or writes kept together)."""
        self.execute("BEGIN")
        self._transaction = True

    def begin_snapshot(self, tables):
        """Open a read-only transaction in which every statement reads `tables` (in the order of their references) as of
        its start (a backup's, all of one moment while the server goes on writing); rollback() ends it."""
        for statement in self.dialect.SNAPSHOT:
            self.execute(statement)
        self._transaction = True
        try:
            for statement in self.dialect.keep_for_reading(tables):
                self.execute(statement)
        except BaseException:
            self.rollback()
            raise

    def begin_write(self):
        """Open a write transaction holding the database-wide write lock (db.immediate): one at a time across every
        process sharing the database, as SQLite's file lock gives it. Inside this thread's own hold on the writes
        (Database.writes_held) the lock is that hold's already."""
        self.execute("BEGIN")
        self._transaction = True
        try:
            held = _held_here(self.database.config)
            if held is None:
                self.execute(self.dialect.write_lock())
            else:
                held.still_holds()
        except BaseException:
            self.rollback()
            raise

    def commit(self):
        """Keep the transaction. Under this thread's hold on the writes, only while the hold is still there (errors.
        HoldLost, and nothing is kept): another service's write may have come in between once it was lost."""
        held = _held_here(self.database.config)
        if held is not None and held is not self:
            try:
                held.still_holds()
            except BaseException:
                self.rollback()
                raise
        try:
            self.execute("COMMIT")
        finally:
            self._transaction = False

    def rollback(self):
        """End the transaction keeping none of it (nothing to do when the server already ended it, or was lost)."""
        if not self._transaction:
            return
        self._transaction = False
        if self._raw is None:
            return
        try:
            self.execute("ROLLBACK")
        except errors.Error:
            # The connection went with its transaction: given back broken (_failed did), the next statement borrows
            # another.
            pass

    def still_holds(self):
        """Raise when the server ended this connection's transaction (a hold on the writes: Database.writes_held), so
        nothing is written as if the others were still held off. errors.HoldLost: never tried again by db.write, as the
        hold does not come back."""
        try:
            self.execute("SELECT 1").fetchone()
        except errors.Error as e:
            raise errors.HoldLost("the hold on the database's writes was lost (%s): nothing was changed" % e,
                                  dialect=self.dialect.name) from e
        if not self._transaction:
            raise errors.HoldLost("the hold on the database's writes was lost: nothing was changed",
                                  dialect=self.dialect.name)

    # -------------------------------------------------------------------------------------------- the end

    def discard(self):
        """End the transaction and close the driver's connection, never lent again (its session's limits were
        changed)."""
        self.rollback()
        raw, self._raw = self._raw, None
        self._closed = True
        if raw is not None:
            self.database.pool(self.purpose).put(raw, broken=True)

    def close(self):
        """A lent connection stays (the request's next part uses it); any other is given back."""
        if not self.lent:
            self.release()

    def park(self):
        """Give the driver's connection back to the pool for now, outside a transaction: this one stays open and its
        next statement borrows one again (the site's requests between their turns on a thread: web/work.py). A
        temporary table or a session's setting of its own goes with the driver's connection; the services make theirs
        and use them within one call."""
        if self._closed or self._transaction or self._raw is None:
            return
        raw, self._raw = self._raw, None
        self.database.pool(self.purpose).put(raw)

    def release(self):
        """Give the connection back to its pool, any transaction still open rolled back first."""
        if self._closed:
            return
        self._closed = True
        if self._transaction:
            self.rollback()
        raw, self._raw = self._raw, None
        if raw is not None:
            self.database.pool(self.purpose).put(raw)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.release()

    # ----------------------------------------------------------------------------------------- the driver's

    def _raw_now(self):
        """The driver's connection, borrowed again when the last one was lost."""
        if self._closed:
            raise errors.Gone("this connection was given back")
        if self._raw is None:
            self._raw = self.database.pool(self.purpose).get()
        return self._raw

    def _failed(self, exc):
        """The database's error for the driver's `exc`; a lost connection is given back broken (and its transaction
        is over), so the next statement borrows a new one."""
        error = self.dialect.error(exc)
        if error is None:
            return exc
        if isinstance(error, errors.Gone):
            raw, self._raw = self._raw, None
            self._transaction = False
            if raw is not None:
                self.database.pool(self.purpose).put(raw, broken=True)
        return error


# A first start's refusals by their codes, in the log's English: what is missing, and the one command the server's
# admin runs (the pages say the same codes in the reader's words: strings' db.refusal.<code>, from the values).
FIRST_START = {
    # No database of that name, and the account may not make one.
    "not_made": "the database {name} does not exist, and {user} may not make one; as the server's admin: {command}",
    # PostgreSQL: the account may not connect to that database (its CONNECT right).
    "no_access": ("{user} may not connect to the database {name}; as the server's admin, in the database {name}: "
                  "{command}"),
    # MySQL and MariaDB: no right of the account's on that name (the server says the same whether it is there or not).
    "no_access_or_missing": ("{user} may not open the database {name}, or it is not there yet; as the server's admin: "
                             "{command}"),
    # Signed in, but a table may not be made there.
    "no_tables": ("{user} may not make tables in the database {name} (it needs {right}); as the server's admin, in "
                  "the database {name}: {command}"),
}
# The rights an account may lack to make tables (Dialect.grant_command's codes), as the log's English says them; the
# pages say them in the reader's words (strings: db.right.*).
RIGHTS = {"public_create": "CREATE on the schema public", "create": "the CREATE privilege there"}


def refused(code, dialect, **values):
    """errors.Refused of a first start's `code` (FIRST_START), its words the log's English, its values kept for the
    pages (the right by its code)."""
    shown = dict(values)
    if "right" in shown:
        shown["right"] = RIGHTS.get(shown["right"], shown["right"])
    return errors.Refused(FIRST_START[code].format(**shown), code=code, dialect=dialect, values=values)


class Database:
    """One configured server: its dialect and a pool for each purpose (PURPOSES)."""

    def __init__(self, config, dialect, game_pool=5):
        self.config = config
        self.dialect = dialect
        self.kind = config.kind
        self._pools = {}
        # The site's pool takes the configured size; the game server's its database thread, its readers, and a restore's
        # or a reset's two beside them (its hold on the writes and its copy).
        self._sizes = {"site": config.pool, "game": game_pool}

    def pool(self, purpose):
        found = self._pools.get(purpose)
        if found is None:
            if purpose not in PURPOSES:
                raise ValueError("a connection is for one of %s" % ", ".join(PURPOSES))
            found = self._pools.setdefault(purpose, pools.Pool(
                lambda: self.dialect.open(self.config, purpose), self.dialect.ping, self.dialect.close,
                size=self._sizes[purpose], wait=self.config.pool_wait, name="%s database" % self.config.kind))
        return found

    def connect(self, purpose="site", lent=False):
        """A connection borrowed for `purpose`; lent: a request's (see Connection)."""
        return Connection(self, purpose, lent=lent)

    @contextlib.contextmanager
    def writes_held(self, patience=600.0, pause=0.2, clock=time.monotonic, sleep=time.sleep):
        """Every other write of the database held off for a `with` block, in every process that shares it: the write
        lock taken by a connection of its own (waited for as db.write waits, `patience` seconds) and kept until the
        block ends, while this thread's own write transactions run under it (begin_write). A restore and a reset hold
        it from their backup to their change, so a play is in one of the two or comes after both. Reads go on."""
        if _held_here(self.config) is not None:
            # This thread holds them already: the block is part of that hold.
            yield
            return
        started = clock()
        while True:
            connection = self.connect("game")
            try:
                connection.begin_write()
                # Its transaction stays open with nothing asked of it for as long as the backup takes.
                for statement in self.dialect.stay_open():
                    connection.execute(statement)
                break
            except BaseException as e:
                connection.discard()
                if not errors.retryable(e) or clock() - started >= patience:
                    raise
            sleep(pause)
        if not hasattr(_held, "connections"):
            _held.connections = []
        _held.connections.append(connection)
        try:
            yield
        finally:
            _held.connections.remove(connection)
            connection.discard()

    def _maintenance(self):
        """A driver connection to the server's own database (PostgreSQL's postgres, else template1 where an account
        may not connect to that one; MySQL's and MariaDB's none)."""
        names = self.dialect.maintenance_names
        for i, name in enumerate(names):
            config = self.dialect.maintenance(self.config)
            config.name = name
            try:
                return self.dialect.open(config, "game")
            except errors.Error as e:
                if i + 1 == len(names) or str(e.code) not in MISSING | DENIED:
                    raise
        raise errors.Refused("no database of the server's own to connect to", dialect=self.dialect.name)

    def may_make(self):
        """Whether the account may make the database the settings name (it is not there): asked of the server's own
        database (the server's own word, never a database made to see)."""
        raw = self._maintenance()
        try:
            return self.dialect.may_make(raw, self.config.name)
        except Exception as e:  # noqa: BLE001  (the driver's errors, said as the database's)
            raise (self.dialect.error(e) or e) from e
        finally:
            self.dialect.close(raw)

    def _grantee(self, raw=None):
        """The account as the server's grants name it (Dialect.grantee), asked on `raw` or on a connection to the
        server's own database; None where the user's name alone names it, or when the server does not say (the
        commands then name the settings' user)."""
        if not self.dialect.grants_by_host:
            return None
        own = raw is None
        try:
            if own:
                raw = self._maintenance()
            return self.dialect.grantee(raw)
        except Exception:  # noqa: BLE001  (a server that does not say: the settings' user serves)
            return None
        finally:
            if own and raw is not None:
                self.dialect.close(raw)

    def make_command(self):
        """What the server's admin runs to make the database the settings name for this account (one line)."""
        return self.dialect.make_command(self.config, grantee=self._grantee())

    def access_command(self):
        """(FIRST_START's code, the one line) that lets this account into the database the settings name."""
        return self.dialect.access_command(self.config, grantee=self._grantee())

    def grant_command(self):
        """(the one line, the right's code) that lets this account make tables in the database the settings name."""
        return self.dialect.grant_command(self.config, grantee=self._grantee())

    def make(self):
        """Make the database the settings name, its account its owner, in the encoding openDMT3's tables need (a first
        start on a server that has none of that name). errors.Refused (code "not_made") in words with the one command
        the server's admin runs when the account may not."""
        raw = self._maintenance()
        try:
            raw.cursor().execute(self.dialect.make_database(self.config.name))
        except Exception as e:  # noqa: BLE001  (the driver's errors, said as the database's)
            found = self.dialect.error(e) or e
            if isinstance(found, errors.Error) and str(found.code) in DENIED:
                # Not the account's to make: the one command its admin runs (the account its owner, in UTF-8).
                command = self.dialect.make_command(self.config, grantee=self._grantee(raw))
                raise refused("not_made", self.dialect.name, name=self.config.name, user=self.config.user,
                              command=command) from e
            raise found from e
        finally:
            self.dialect.close(raw)

    def no_access(self):
        """errors.Refused (code no_access, or no_access_or_missing where the server says the same for a database not
        there) of an account the server refused the database it names, with the one command its admin runs."""
        code, command = self.access_command()
        return refused(code, self.dialect.name, name=self.config.name, user=self.config.user, command=command)

    def no_tables(self):
        """errors.Refused (code no_tables) of an account that may not make tables in its database: the right it
        needs and the one command that gives it."""
        command, right = self.grant_command()
        return refused("no_tables", self.dialect.name, name=self.config.name, user=self.config.user, right=right,
                       command=command)

    def counts(self):
        """{purpose: (lent, waiting)} for the metrics and the Server page."""
        return {p: pool.counts() for p, pool in self._pools.items()}

    def close(self):
        for pool in self._pools.values():
            pool.close()
