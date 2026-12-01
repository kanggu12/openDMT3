"""The running server's rows of state (the table server_state, made by step 14): a counter or a line by its name,
with when it last changed. The services of a split share what they change through them (DESIGN 11, STATE_AUDIT A2):
the count of changes to players and plays that the site's lists and the game's logins are kept by, which one service
bumps and every other reads.

A row is written at its first use: a new server database is made from its tables alone (baseline.ddl), with no row in
them. A bump runs inside the transaction its connection is in, so the count moves with the change it counts, or in a
short one of its own outside any; on a server database every write holds the database-wide lock (db.write), so two
services never bump at once and none is lost.
"""

import time

from opendmt3.server import db as db_mod

# The row counting the changes to what the lists and the logins are made of (records.changed).
CHANGES = "changes"


def bump(connection, name, now=None):
    """Add one to the counter `name`, its row made at the first bump, in `connection`'s transaction (or one of its
    own outside any); returns nothing."""
    at = int(now if now is not None else time.time())
    with db_mod.immediate(connection):
        updated = connection.execute("UPDATE server_state SET value = value + 1, at = ? WHERE name = ?", (at, name))
        if updated.rowcount == 0:
            # No row yet: made with the count's first. Under the write lock no other service makes it meanwhile.
            dialect = db_mod.dialect_of(connection)
            connection.execute(dialect.insert_new("INSERT INTO server_state (name, value, at) VALUES (?, 1, ?)",
                                                  "name"), (name, at))


def read(connection, name):
    """The counter `name` now: 0 before its first bump."""
    row = connection.execute("SELECT value FROM server_state WHERE name = ?", (name,)).fetchone()
    return int(row[0]) if row is not None else 0


# The row naming this database in a cache two servers share (services/cache.py): a random number made at its first ask.
IDENTITY = "identity"


def identity(connection, now=None):
    """This database's own number, made (random, 48 bits) at the first ask and kept: a cache's keys carry it, so two
    servers sharing one cache never meet, and another database (a switch, a new one) starts with keys of its own. The
    row is the running server's, kept out of backups and restores (copy.LIVE_TABLES): a restore keeps it."""
    import secrets
    row = connection.execute("SELECT value FROM server_state WHERE name = ?", (IDENTITY,)).fetchone()
    if row is not None:
        return int(row[0])
    at = int(now if now is not None else time.time())
    with db_mod.immediate(connection):
        # Two services asking at once: the first one's number is kept, the other's insert does nothing.
        dialect = db_mod.dialect_of(connection)
        connection.execute(dialect.insert_new("INSERT INTO server_state (name, value, at) VALUES (?, ?, ?)", "name"),
                           (IDENTITY, secrets.randbits(48), at))
    return int(connection.execute("SELECT value FROM server_state WHERE name = ?", (IDENTITY,)).fetchone()[0])
