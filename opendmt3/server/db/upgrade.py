"""A server database brought to this openDMT3's version: made when empty, its later steps run when older, refused
when newer or when it holds tables openDMT3 did not record making.

Many processes may open the same database at once (the site's threads, the command line beside a running server,
the split's services): the work runs under the schema's lock and the version is read again under it, so a step runs
once and the others find it done. On PostgreSQL the whole of it is one transaction (its DDL is transactional: a step
cut short leaves nothing). On MySQL and MariaDB each DDL statement commits by itself (atomic since MySQL 8.0 and
MariaDB 10.6), so opendmt3_meta keeps the step and the statement reached after each one, and a run cut short goes on
from the next statement; one found already done there (it ran, and the cut came before its record) counts as done.

Before the first step runs on an existing database, `backup` (the caller's: a backup file of it) is called: the
server's counterpart of the copy SQLite's upgrade keeps.
"""

import time

from opendmt3.server.db import baseline, errors

# How long a process waits for another's upgrade to end before it gives up (a large one takes minutes).
LOCK_SECONDS = 600
# MySQL's numbers for a statement that finds its work done: the column, the index, the table already there; a
# DROP of what is gone.
DONE_ALREADY = {"1060", "1061", "1050", "1091"}
# From this version on, the count of a step's done statements names its step (the record's text).
COUNTS_NAMED = 17


class Newer(errors.Unsupported):
    """The database is from a newer openDMT3."""


def _meta_exists(connection, dialect):
    if dialect == "postgresql":
        return connection.execute("SELECT to_regclass(?)", (baseline.META,)).fetchone()[0] is not None
    return connection.execute("SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = DATABASE()"
                              " AND table_name = ?", (baseline.META,)).fetchone()[0] > 0


def _tables(connection, dialect):
    if dialect == "postgresql":
        query = ("SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema()"
                 " AND table_type = 'BASE TABLE'")
    else:
        query = ("SELECT table_name FROM information_schema.tables WHERE table_schema = DATABASE()"
                 " AND table_type = 'BASE TABLE'")
    return {row[0] for row in connection.execute(query)}


def _meta(connection):
    """opendmt3_meta's rows: {name: (value, text)}."""
    return {row[0]: (row[1], row[2]) for row in connection.execute("SELECT name, value, text FROM %s" % baseline.META)}


def _set(connection, name, value, text=None):
    """One row of opendmt3_meta set (written whole: the layer's own table, the same SQL on both servers)."""
    changed = connection.execute("UPDATE %s SET value = ?, text = ?, at = ? WHERE name = ?" % baseline.META,
                                 (value, text, int(time.time()), name)).rowcount
    if not changed:
        connection.execute("INSERT INTO %s (name, value, text, at) VALUES (?, ?, ?, ?)" % baseline.META,
                           (name, value, text, int(time.time())))


def version_of(connection, dialect):
    """The version of the server database behind `connection`, or None when it has no openDMT3 record."""
    if not _meta_exists(connection, dialect):
        return None
    meta = _meta(connection)
    return meta["version"][0] if "version" in meta else None


def prepare(database, steps, version, statements, made_by, backup=None):
    """Bring the server database of `database` (servers.Database) to `version`, the tables as SQLite's steps make
    them (steps: db.STEPS; statements(step, dialect): a step's statements in a dialect's words). Returns the version
    it was at before (None: made now)."""
    dialect = database.dialect
    kind = dialect.name
    sqlite_steps = [statements(step, "sqlite") for step in steps]
    connection = database.connect("game")
    try:
        refusal = dialect.refusal(connection)
        if refusal is not None:
            # Too old, a database in another encoding, no InnoDB: said with what to do (its code for the pages).
            raise refusal
        try:
            if kind == "postgresql":
                return _prepare_postgresql(connection, steps, sqlite_steps, version, statements, made_by, backup)
            return _prepare_mysql(connection, database, steps, sqlite_steps, version, statements, made_by, backup)
        except errors.Error as e:
            from opendmt3.server.db import servers
            if str(e.code) not in servers.DENIED:
                raise
            # An account that may not make the tables: the right it needs and the one command, in words (the server's
            # own words kept in the log's chain).
            raise database.no_tables() from e
    finally:
        connection.release()


def _refuse_not_ours(connection, kind, sqlite_steps, version):
    ours = set(baseline.sqlite_names(sqlite_steps, version))
    there = _tables(connection, kind) & ours
    if there:
        raise errors.Unsupported("this database has tables named as openDMT3's (%s) but no record of openDMT3 making"
                                 " them: give openDMT3 a database of its own" % ", ".join(sorted(there)), dialect=kind)


def _prepare_postgresql(connection, steps, sqlite_steps, version, statements, made_by, backup):
    connection.begin()
    try:
        # The schema's lock, waited for longer than a write's: another process's upgrade may take minutes.
        connection.execute("SET LOCAL lock_timeout = '%ds'" % LOCK_SECONDS)
        connection.execute(connection.dialect.schema_lock())
        before = version_of(connection, "postgresql")
        if before is None:
            _refuse_not_ours(connection, "postgresql", sqlite_steps, version)
            for statement in baseline.ddl("postgresql", sqlite_steps, version):
                connection.execute(statement)
            _record_new(connection, version, made_by)
        elif before > version:
            raise Newer("the database is from a newer openDMT3 (version %d, this one knows %d)" % (before, version),
                        dialect="postgresql")
        elif before < version:
            if backup is not None:
                backup(before)
            for number in range(before, version):
                for statement in statements(steps[number], "postgresql"):
                    connection.execute(statement)
                _set(connection, "version", number + 1)
        connection.commit()
        return before
    except BaseException:
        connection.rollback()
        raise


def _record_new(connection, version, made_by):
    _set(connection, "version", version)
    _set(connection, "statement", 0)
    _set(connection, "made_by", 0, made_by)
    # The row db.immediate's MySQL lock is taken on (PostgreSQL's is an advisory lock: the row is there all the same).
    _set(connection, "writer", 0)


def _prepare_mysql(connection, database, steps, sqlite_steps, version, statements, made_by, backup):
    kind = connection.dialect.name
    name = "opendmt3:%s:schema" % database.config.name
    got = connection.execute("SELECT GET_LOCK(?, ?)", (name[:64], LOCK_SECONDS)).fetchone()[0]
    if got != 1:
        raise errors.Busy("another openDMT3 kept the database's schema for more than %d s" % LOCK_SECONDS,
                          dialect=kind)
    try:
        if _meta_exists(connection, kind):
            meta = _meta(connection)
        else:
            _refuse_not_ours(connection, kind, sqlite_steps, version)
            meta = {}
        if "making" not in meta and meta.get("version", (0, None))[0] == 0:
            # A new database, or a first start cut short before its record said what it was making (the layer's
            # tables made, or the first of them, its rows not yet; nothing of openDMT3's own made then): the layer's
            # tables (one there counts as made), then version 0 with the version being made beside it, so a run cut
            # short from here goes on where it stopped.
            for statement in baseline.layer_ddl(kind):
                _run_once(connection, statement)
            _set(connection, "version", 0)
            _set(connection, "making", version)
            _set(connection, "statement", 0)
            meta = _meta(connection)
        if "making" in meta:
            # The tables of a new database, one statement at a time, the count kept after each.
            target = meta["making"][0]
            made = baseline.ddl(kind, sqlite_steps, target)[len(baseline.LAYER_TABLES):]
            # Every statement done once the version is the one being made (a run cut short in the end's records).
            done = len(made) if meta["version"][0] == target else meta.get("statement", (0, None))[0]
            for index in range(done, len(made)):
                _run_once(connection, made[index])
                _set(connection, "statement", index + 1)
            # The end's records in an order a cut anywhere in them leaves to finish: the rows the layer reads first,
            # then the version (from here a start only finishes the end), the count back to 0, then the mark of
            # making gone.
            _set(connection, "made_by", 0, made_by)
            _set(connection, "writer", 0)
            _set(connection, "version", target)
            _set(connection, "statement", 0)
            connection.execute("DELETE FROM %s WHERE name = 'making'" % baseline.META)
            return None
        before = meta["version"][0]
        if before > version:
            raise Newer("the database is from a newer openDMT3 (version %d, this one knows %d)" % (before, version),
                        dialect=kind)
        if before < version:
            done, of = meta.get("statement", (0, None))
            if before >= COUNTS_NAMED and of != str(before + 1):
                # A count of the step before, left by a run cut short between the version and the count's own record
                # (releases up to 0.7.1 wrote them one after the other): no statement of this step was run.
                done = 0
            if backup is not None and done == 0:
                backup(before)
            for number in range(before, version):
                step = statements(steps[number], kind)
                for index in range(done, len(step)):
                    _run_once(connection, step[index])
                    _set(connection, "statement", index + 1, str(number + 1))
                # Both or neither: a new version beside the old count would begin the next step in its middle.
                connection.begin()
                try:
                    _set(connection, "version", number + 1)
                    _set(connection, "statement", 0)
                    connection.commit()
                except BaseException:
                    connection.rollback()
                    raise
                done = 0
        return before
    finally:
        connection.execute("SELECT RELEASE_LOCK(?)", (name[:64],))


def _run_once(connection, statement):
    """A DDL statement of a MySQL step; one that finds its work already done counts as done."""
    try:
        connection.execute(statement)
    except errors.Error as e:
        if e.code not in DONE_ALREADY:
            raise
