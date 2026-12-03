"""Copy the data to another database: a backup of the database, an SQLite file of this project's tables, put
into the target, every table's rows, the target made at the same version first when it is empty.

    copy(backup_path, config)                 the backup's rows into the database `config` names (db.config.Config)
    copy(backup_path, config, replace=True)   the same into one that holds openDMT3's data already, replacing it

The backup is only read. The target's rows go in one write transaction, each table after the tables it refers to, in
batches by primary key; a failure keeps none of them. A server's own counters move past the largest id copied
(PostgreSQL's identities; MySQL and MariaDB move theirs by themselves). Then each table's rows are counted on both
sides inside the same transaction: a copy whose counts differ is a failure, said with the table, and kept nowhere. A
dry run does all of it and keeps none of it: what the Server tab's Copy shows before the start that switches. The steps are said to whoever follows the work
(services/progress.py): "prepare", then "rows" with done of total, then "check".
"""

import logging
import sqlite3

from opendmt3.server import db
from opendmt3.server.db import baseline, errors, upgrade
from opendmt3.server.services import progress

# Rows a statement inserts at once (a multi-row executemany: MySQL's driver sends them as one INSERT).
BATCH = 1000
log = logging.getLogger("opendmt3.server")


def export(database, path, batch=BATCH):
    """A server database's rows into a new SQLite file at `path`: the file a backup of SQLite's is (its tables made by
    SQLite's own steps at this version; the layer's own tables in neither's rows), read in one snapshot of the
    server's, every table as of one moment while the server goes on serving, and counted on both sides.
    {"rows", "tables": [{"name", "rows"}]}; CopyError for a database of another version, or counts that differ."""
    import os
    for leftover in (path, path + "-wal", path + "-shm"):
        if os.path.exists(leftover):
            os.remove(leftover)
    target = db.connect(path)
    # The game server's kind of connection: the site's cut a statement at 30 s, and a long history's table is read
    # in one statement.
    source = database.connect("game")
    try:
        version = upgrade.version_of(source, database.dialect.name)
        if version != db.VERSION:
            raise CopyError("the database is of version %s; this server backs up version %d" % (version, db.VERSION))
        out, total = [], 0
        source.begin_snapshot([table.name for table in _tables(version)])
        try:
            target.execute("BEGIN")
            for table in _tables(version):
                names = [c.name for c in table.columns]
                insert = "INSERT INTO %s (%s) VALUES (%s)" % (table.name, ", ".join(names), ", ".join("?" * len(names)))
                count = 0
                for chunk in _batches(source, table, names, batch):
                    target.executemany(insert, [tuple(r) for r in chunk])
                    count += len(chunk)
                there = _count(source, table.name)
                if there != count or _count(target, table.name) != count:
                    raise CopyError("%s: %d rows read of %d" % (table.name, count, there))
                out.append({"name": table.name, "rows": count})
                total += count
            target.execute("COMMIT")
        finally:
            source.rollback()
    except BaseException:
        target.close()
        for leftover in (path, path + "-wal", path + "-shm"):
            if os.path.exists(leftover):
                os.remove(leftover)
        raise
    finally:
        source.close()
    target.close()
    return {"rows": total, "tables": out}


def _batches(source, table, names, batch):
    """A table's rows in its key's order, `batch` a statement, each past the last one's key (inside the snapshot each
    statement reads the same moment). A server's driver reads a statement's whole answer at once, and while the rows
    were written here the server's transaction stood idle: under the crowd the plays took past PostgreSQL's minute
    for that (idle_in_transaction_session_timeout ended the session: the daily backup failed, measured). A table
    without a key is read in one statement (the small ones)."""
    columns = ", ".join(names)
    if not table.pk:
        yield source.execute("SELECT %s FROM %s" % (columns, table.name)).fetchall()
        return
    key = list(table.pk)
    order = ", ".join(key)
    positions = [names.index(k) for k in key]
    # Past the last row's key: one column's, or a row of them (PostgreSQL, MySQL and MariaDB compare rows in order).
    past = "%s > ?" % key[0] if len(key) == 1 else "(%s) > (%s)" % (order, ", ".join("?" * len(key)))
    last = None
    while True:
        if last is None:
            rows = source.execute("SELECT %s FROM %s ORDER BY %s LIMIT ?" % (columns, table.name, order),
                                  (batch,)).fetchall()
        else:
            rows = source.execute("SELECT %s FROM %s WHERE %s ORDER BY %s LIMIT ?" % (columns, table.name, past, order),
                                  last + (batch,)).fetchall()
        if not rows:
            return
        yield rows
        if len(rows) < batch:
            return
        last = tuple(rows[-1][p] for p in positions)


class CopyError(errors.Refused):
    """A copy that cannot be made as asked, in words: the backup of another version, a target that holds openDMT3's
    data (with its rows counted: `held`) without replace, counts that differ afterwards."""

    def __init__(self, message, held=None, **kw):
        super().__init__(message, **kw)
        self.held = held


# The running server's own rows (services/state.py: the counts the services of a split share; the launchers heard
# this last day, web/launchers.py Rows): its state, not its data, so never in a backup, a copy or a restore (a count
# put back by a restore would go back to a value the services' lists were already kept under; the launchers heard
# are what this run heard, as the list a single process keeps in memory starts again at a restart), and no row of it
# makes a database one that holds openDMT3's data.
LIVE_TABLES = ("server_state", "launchers_seen", "service_presence")
# The live tables whose rows name the data's (a launcher heard names its account): emptied with the data a copy
# replaces, as none may name an account the copy takes away or numbers again (and PostgreSQL truncates no table
# another refers to). The rows of state name none: they stay.
EMPTIED_WITH_DATA = ("launchers_seen",)


def _tables(version):
    """The tables of a database of `version` that hold its data (not LIVE_TABLES), each after the tables it refers to
    (baseline.sqlite_tables' order)."""
    steps = [db.statements(step, "sqlite") for step in db.STEPS]
    return [t for t in baseline.sqlite_tables(steps, version) if t.name not in LIVE_TABLES]


def _count(connection, table):
    return connection.execute("SELECT COUNT(*) FROM %s" % table).fetchone()[0]


def _open(config, version, made_by):
    """(connection, dialect's name, closer) of the target, made at `version` when empty: SQLite's file by its own
    steps (db.connect), a server's by the baseline (upgrade.prepare)."""
    if config.kind == "sqlite":
        connection = db.connect(config.path)
        return connection, "sqlite", connection.close
    from opendmt3.server.db import servers
    database = servers.Database(config, db.dialect_for(config.kind))
    try:
        upgrade.prepare(database, db.STEPS, version, db.statements, made_by)
        connection = database.connect("game")
    except BaseException:
        database.close()
        raise

    def close():
        connection.release()
        database.close()
    return connection, database.dialect.name, close


def holds(config):
    """What the target holds of openDMT3's now, read without changing it: {"version": n or None, "rows": n,
    "tables": {name: rows}}; {"version": None, "rows": 0} for an empty one. For the Copy sheet's line."""
    if config.kind == "sqlite":
        import os
        if not os.path.isfile(config.path):
            return {"version": None, "rows": 0, "tables": {}}
        connection = sqlite3.connect("file:%s?mode=ro" % config.path, uri=True)
        try:
            version = connection.execute("PRAGMA user_version").fetchone()[0] or None
            tables = {t.name: _count(connection, t.name) for t in _tables(version)} if version else {}
        finally:
            connection.close()
    else:
        from opendmt3.server.db import servers
        database = servers.Database(config, db.dialect_for(config.kind))
        try:
            connection = database.connect("game")
            try:
                version = upgrade.version_of(connection, database.dialect.name)
                tables = {t.name: _count(connection, t.name) for t in _tables(version)} if version else {}
            finally:
                connection.release()
        finally:
            database.close()
    return {"version": version, "rows": sum(tables.values()), "tables": tables}


class _DryRun(Exception):
    """Raised inside a dry run's transaction once its rows are in and counted, so none of them is kept."""


def copy(backup_path, config, replace=False, made_by="copy", batch=BATCH, dry_run=False, then=None):
    """The backup's rows into the target (see the module's words). dry_run: the whole copy made and counted in its
    transaction, then rolled back (the target keeps only the tables an empty one was given). then: called with the
    target's connection before the copy is kept, for what goes with it (a restore's count of changes). {"rows": total,
    "tables": [{"name", "source", "target"}], "dry_run"}."""
    source = sqlite3.connect("file:%s?mode=ro" % backup_path, uri=True)
    try:
        version = source.execute("PRAGMA user_version").fetchone()[0]
        if version != db.VERSION:
            raise CopyError("the backup is of version %d; this server copies version %d" % (version, db.VERSION))
        tables = _tables(version)
        counts = {t.name: _count(source, t.name) for t in tables}
        total = sum(counts.values())
        progress.step("prepare")
        target, kind, close = _open(config, version, made_by)
        try:
            held = {t.name: _count(target, t.name) for t in tables}
            if any(held.values()) and not replace:
                # Its code and count kept for the pages (the start's failed switch says it in the reader's words).
                raise CopyError("the target holds openDMT3's data already (%d rows): copy with replace to put this "
                                "data in its place" % sum(held.values()), held=held, code="holds_data",
                                values={"rows": sum(held.values())})
            done = 0
            progress.step("rows", 0, total)
            out = []
            try:
                with db.immediate(target):
                    if replace:
                        # Each table's rows out before those of the tables it refers to, the live rows that name
                        # them with them (after them in the list: they refer to its tables).
                        names = [t.name for t in tables] + list(EMPTIED_WITH_DATA)
                        for statement in db.dialect_of(target).empty(names):
                            target.execute(statement)
                    for table in tables:
                        names = [c.name for c in table.columns]
                        order = ", ".join(table.pk) if table.pk else "rowid"
                        insert = "INSERT INTO %s (%s) VALUES (%s)" % (table.name, ", ".join(names),
                                                                     ", ".join("?" * len(names)))
                        rows = source.execute("SELECT %s FROM %s ORDER BY %s" % (", ".join(names), table.name,
                                                                                order))
                        while True:
                            chunk = rows.fetchmany(batch)
                            if not chunk:
                                break
                            target.executemany(insert, [tuple(r) for r in chunk])
                            done += len(chunk)
                            progress.step("rows", done, total)
                        if kind == "postgresql" and table.rowid_key:
                            # The identity past the largest id copied: the next row the server makes takes a new one.
                            target.execute("SELECT setval(pg_get_serial_sequence('%s', '%s'), COALESCE(MAX(%s), 0) + "
                                           "1, false) FROM %s" % (table.name, table.pk[0], table.pk[0], table.name))
                    # Counted inside the transaction: a copy whose counts differ is never kept.
                    progress.step("check")
                    for table in tables:
                        there = _count(target, table.name)
                        out.append({"name": table.name, "source": counts[table.name], "target": there})
                        if there != counts[table.name]:
                            raise CopyError("%s has %d rows in the target and %d in the backup" % (
                                table.name, there, counts[table.name]))
                    if dry_run:
                        # The whole copy made and counted, then none of it kept.
                        raise _DryRun()
                    if then is not None:
                        then(target)
                # The copied tables counted for the server's planner now, outside the copy's transaction (MySQL's
                # ANALYZE TABLE ends one): until its own counting comes round their statistics say empty, and a
                # page's statement took 8.9 s on MySQL where it takes 46 ms once counted (measured).
                try:
                    for statement in db.dialect_of(target).analyze([t.name for t in tables]):
                        target.execute(statement).fetchall()
                except errors.DATABASE as e:
                    # The rows are kept already: slower pages until the server counts them itself, never a copy said to
                    # have failed.
                    log.warning("the copied tables were not counted for the server's planner: %s", e)
            except _DryRun:
                pass
            return {"rows": total, "tables": out, "dry_run": bool(dry_run)}
        finally:
            close()
    finally:
        source.close()
