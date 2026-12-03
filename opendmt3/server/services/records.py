"""Plays: the cleared stages the game reports at the end of a session, kept per player, and what the site makes
of them: rankings, songs, each chart's board and a player's best scores.

A chart is a song's pattern in one mode. A player's score on a chart is their best on it; a ranking adds up
each player's best on every chart of a mode. Disabled accounts are left out of everything that shows other
players. Players are shown by their account number, never by their login ID (half of what signs them in).
"""

import threading
import time

# One transaction for a reset's two deletions (the plays and the crew points they earned).
from opendmt3.server import db, messages

# The accounts whose plays the lists of everyone's plays show.
ENABLED = "SELECT id FROM accounts WHERE disabled = 0"
# A chart's plays in the order its first place is picked by (the higher score, then the earlier play, then the lower
# id), as the index plays_by_chart (database step 8) holds them: the first of them is the chart's top play.
BEST_FIRST = "q.score DESC, q.played_at, q.id"
# What a play's result is shown from beside its score (profile.result).
RESULT = ("combo", "trophy", "grade", "counts", "record")
# The CLUB sets cleared, with how many stages each has and their patterns (bytes of the result the game sent:
# messages.set_patterns reads them; SUBSTR counts from 1).
SETS_CLEARED = ("SELECT account_id, grade, SUBSTR(record, %d, 1) AS stages, SUBSTR(record, %d, %d) AS patterns, COUNT(*)"
                " FROM plays WHERE mode = %d AND LENGTH(record) = %d AND account_id IS NOT NULL{where}"
                " GROUP BY account_id, grade, SUBSTR(record, %d, 1), SUBSTR(record, %d, %d)"
                % ((messages.SET_STAGES_AT + 1, messages.SET_PATTERNS_AT + 1, messages.SET_STAGES, messages.CLUB,
                    messages.SET_RECORD_SIZE, messages.SET_STAGES_AT + 1, messages.SET_PATTERNS_AT + 1,
                    messages.SET_STAGES)))
# Every chart's top play, by walking the index plays_by_chart from one chart to the next: a chart's top play is its
# first entry, and the next chart's is the first entry past the chart, found by three seeks (the next pattern of the
# same song, else the next song of the same mode, else the next mode; COALESCE stops at the first that finds one).
# A look per chart, so it costs as much for 1,000,000 plays as for 300,000 (30-35 ms for 3,500 charts, where a window
# function over every play took 0.7 s and 2.7 s). Each with its player's DJ name and whether their account is disabled.
TOP_PLAYS = (
    "WITH RECURSIVE c(id, mode, song, pattern) AS ("
    # The first chart's top play: the index's first entry.
    " SELECT id, mode, song, pattern FROM (SELECT q.id, q.mode, q.song, q.pattern FROM plays AS q"
    "  INDEXED BY plays_by_chart ORDER BY q.mode, q.song, q.pattern, " + BEST_FIRST + " LIMIT 1) AS f"
    " UNION ALL"
    # From each chart to the next one's top play.
    " SELECT p.id, p.mode, p.song, p.pattern FROM c JOIN plays AS p ON p.id = COALESCE("
    "  (SELECT q.id FROM plays AS q INDEXED BY plays_by_chart WHERE q.mode = c.mode AND q.song = c.song"
    "   AND q.pattern > c.pattern ORDER BY q.pattern, " + BEST_FIRST + " LIMIT 1),"
    "  (SELECT q.id FROM plays AS q INDEXED BY plays_by_chart WHERE q.mode = c.mode AND q.song > c.song"
    "   ORDER BY q.song, q.pattern, " + BEST_FIRST + " LIMIT 1),"
    "  (SELECT q.id FROM plays AS q INDEXED BY plays_by_chart WHERE q.mode > c.mode"
    "   ORDER BY q.mode, q.song, q.pattern, " + BEST_FIRST + " LIMIT 1)))"
    " SELECT p.mode, p.song, p.pattern, p.score, a.dj_name, p.played_at, p.id, p.account_id, a.disabled"
    " FROM c JOIN plays AS p ON p.id = c.id JOIN accounts AS a ON a.id = p.account_id")
# Every chart's best plays on MySQL and MariaDB, where the walk above takes a round a chart and minutes
# for a long history (86 s on 300,000 plays, measured): each chart's best score by one grouping over plays_by_chart,
# then its plays at that score (ties: first_places keeps the earliest, then the lower id, as BEST_FIRST orders them).
TOP_TIES = (
    "SELECT p.mode, p.song, p.pattern, p.score, a.dj_name, p.played_at, p.id, p.account_id, a.disabled"
    " FROM (SELECT mode, song, pattern, MAX(score) AS best FROM plays GROUP BY mode, song, pattern) AS m"
    " JOIN plays AS p ON p.mode = m.mode AND p.song = m.song AND p.pattern = m.pattern AND p.score = m.best"
    " JOIN accounts AS a ON a.id = p.account_id")
# One chart's first place among enabled players (top() and first_places() when a chart's top play is a disabled
# player's): down the chart's entries in plays_by_chart until an enabled player's.
TOP_ENABLED = (
    "SELECT q.mode, q.song, q.pattern, q.score, a.dj_name, q.played_at, q.id, q.account_id, a.disabled"
    " FROM plays AS q INDEXED BY plays_by_chart JOIN accounts AS a ON a.id = q.account_id"
    " WHERE q.mode = ? AND q.song = ? AND q.pattern = ? AND a.disabled = 0 ORDER BY " + BEST_FIRST + " LIMIT 1")

# What the site's lists of everyone's plays (rankings, songs, a song's boards, a DJ's page) are made of, beyond the
# plays added (which the newest play's number tells, web/cache.py): a count that goes up when a player is disabled,
# enabled, renamed or deleted, their DJ card changes, plays are reset or the database is restored. Shared by every
# thread of the process (the site's workers, the game server's database thread), so it changes under a lock.
_changes = [0]
_changes_lock = threading.Lock()


def changed(connection=None):
    """Count one change of what the lists are made of (see _changes): the lists made before it are made again. Called in
    the write transaction of the change, with its `connection`: on a server database its row of state (services/
    state.py: CHANGES) moves with it, which the other services of a split read (their lists, the game's logins), and
    this process's own count once the change is kept (before, a list made meanwhile would hold the old rows under the
    new count). SQLite, which a split never runs on, keeps the count of this process alone."""
    def count():
        with _changes_lock:
            _changes[0] += 1
    if connection is None:
        count()
        return
    db.kept_then(connection, count)
    if db.dialect_of(connection) is not db.SQLITE:
        # Imported here: services/state.py reads the layer this module does, and nothing of it is needed on SQLite.
        from opendmt3.server.services import state
        state.bump(connection, state.CHANGES)


# Whether this process is one service of a split (share()): its lists and logins then follow the database's shared
# count, which every service's changes move (services/state.py), not this process's alone.
_shared = [False]


def share(on=True):
    """This process runs one service of a split (--role): changes(connection) reads the database's shared count."""
    _shared[0] = bool(on)


def sharing():
    """Whether changes(connection) reads the database's shared count (share(): a split's service, on a database server,
    which a split always runs on): a count that never goes back, where this process's own starts again at 0 with it."""
    return _shared[0]


def changes(connection=None):
    """How many changes changed() has counted in this process; in a split's service (share()), the database's shared
    count, read on `connection` (every service's changes move it), when one is given."""
    if _shared[0] and connection is not None and db.dialect_of(connection) is not db.SQLITE:
        # A server database's row (SQLite, which a split never runs on, has none: its process's count). Imported here:
        # services/state.py reads the layer this module does.
        from opendmt3.server.services import state
        return state.read(connection, state.CHANGES)
    with _changes_lock:
        return _changes[0]


# Plays of the same player on the same chart before the play `p` (the id breaks a tie in time), as `e`: what the
# play is weighed against. The index plays_best (account, mode, song, pattern, score) finds them.
EARLIER = ("e.account_id = p.account_id AND e.mode = p.mode AND e.song = p.song AND e.pattern = p.pattern"
           " AND (e.played_at < p.played_at OR (e.played_at = p.played_at AND e.id < p.id))")
# The player's best on the chart before the play `p` (NULL before their first play of it).
BEFORE = "(SELECT MAX(e.score) FROM plays AS e WHERE " + EARLIER + ")"


class Records:
    # How many of the newest plays new_records() checks at first, and the most it checks that way before it takes
    # the bound from each chart's best instead (records_by_chart). Measured on 50,000 plays: checking 1,024 takes
    # about 4 ms; the bound takes 8 ms plus about 1.3 microseconds per chart played twice or more (40 ms with
    # 25,000 of them), where checking every play took 60 to 90 ms.
    CHECKED_FIRST, CHECKED_MOST = 256, 1024

    def __init__(self, db):
        self.db = db

    def add(self, account_id, cabinet, mode, record, at=None, session_id=None):
        """One result (a cleared stage's or a CLUB set's record from messages.py), with the session it came in when
        known. Returns the play's number and the moment it was kept, which the game server's first places take it by
        (services/firsts.py)."""
        moment = int(at or time.time())
        # The play's number on every backend (db.insert_id).
        play_id = db.insert_id(
            self.db,
            "INSERT INTO plays (account_id, cabinet, mode, song, pattern, score, combo, trophy, grade, counts, record,"
            " played_at, session_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (account_id, cabinet, mode, record["song"], record["pattern"], record["score"], record.get("combo", 0),
             record.get("trophy", 0), record.get("grade"), ",".join(str(c) for c in record["counts"]), record["raw"],
             moment, session_id))
        return play_id, moment

    def recent(self, account_id=None, limit=10, since=None, before=False):
        """The newest plays, of one player or of everyone (disabled accounts left out), optionally only after a
        moment. before=True adds `prior_best` to each (`before` is a word MySQL keeps for itself): the player's best on
        the chart before that play (None before their first play of it), so a page can mark the plays that beat it.

        The newest ids come first, from the index on (account, time), which holds each play's id: read per account
        from the newest down, it stops once `limit` are in hand, and no table page is read for the plays left out
        (on 50,000 plays everyone's newest took 4 ms as a sort of the whole table, 0.1 ms this way)."""
        where, args = [], []
        if account_id is not None:
            # One player's plays, whether their account is enabled or not (their own page decides that).
            where.append("n.account_id = ?")
            args.append(account_id)
        else:
            # Everyone's: the enabled accounts, as a list SQLite walks the index with, one account at a time.
            where.append("n.account_id IN (%s)" % ENABLED)
        if since is not None:
            # Still the same index: a range of time within each account.
            where.append("n.played_at >= ?")
            args.append(int(since))
        newest = ("SELECT n.id FROM plays AS n WHERE %s ORDER BY n.played_at DESC, n.id DESC LIMIT ?"
                  % " AND ".join(where))
        # The rows themselves for those ids only; the best before each is looked up for them only too. The ids as a
        # table of their own joined (MySQL takes no LIMIT inside an IN, 1235; every backend takes this form).
        return self.db.execute(
            "SELECT p.*, accounts.dj_name%s FROM (%s) AS t JOIN plays AS p ON p.id = t.id"
            " JOIN accounts ON accounts.id = p.account_id ORDER BY p.played_at DESC, p.id DESC"
            % (", %s AS prior_best" % BEFORE if before else "", newest), args + [limit]).fetchall()

    def count(self, account_id=None):
        """How many plays a list of recent() ones is cut from: one player's, or everyone's (enabled accounts)."""
        if account_id is not None:
            # A range of the index on (account, time), counted without the table.
            return self.db.execute("SELECT COUNT(*) FROM plays WHERE account_id = ?", (account_id,)).fetchone()[0]
        return self.db.execute("SELECT COUNT(*) FROM plays WHERE account_id IN (%s)" % ENABLED).fetchone()[0]

    def new_records(self, limit=10):
        """The newest plays that beat the player's previous best on the same chart (a first play of a chart has no
        best to beat, so it is not one), enabled accounts only, newest first; each row as recent() gives it with
        `prior_best`, the best it beat.

        The newest plays are checked first, a few hundred at a time (each check is a look into the index plays_best);
        when records are rare among the newest CHECKED_MOST plays, the exact answer comes from each chart's best
        instead (records_by_chart), so a long history with few records costs a bounded scan, not a check of every
        play."""
        enabled = self.db.execute("SELECT COUNT(*) FROM plays WHERE account_id IN (%s)" % ENABLED).fetchone()[0]
        checked = self.CHECKED_FIRST
        while True:
            # The newest `checked` plays, with the best before each, and the newest `limit` of those that beat it.
            # (The newest ids joined as a table of their own, the outer one named: MySQL takes no LIMIT inside an
            # IN and wants every derived table named.)
            rows = self.db.execute(
                "SELECT * FROM (SELECT p.*, accounts.dj_name, %s AS prior_best FROM (SELECT n.id FROM plays AS n"
                " WHERE n.account_id IN (%s) ORDER BY n.played_at DESC, n.id DESC LIMIT ?) AS t"
                " JOIN plays AS p ON p.id = t.id JOIN accounts ON accounts.id = p.account_id) AS r"
                " WHERE score > prior_best ORDER BY played_at DESC, id DESC LIMIT ?"
                % (BEFORE, ENABLED), (checked, limit)).fetchall()
            if len(rows) >= limit or checked >= enabled:
                # Enough, or every play was checked: exact either way.
                return rows
            if checked >= self.CHECKED_MOST:
                # Few records among the newest plays: the bound from each chart's best.
                return self.records_by_chart(limit)
            # Four times as many the next time round.
            checked *= 4

    def records_by_chart(self, limit=10):
        """new_records() for any history, from each chart's best: the newest record on a chart (one player's) is the
        play that set their best on it, when they had played it before. So the newest `limit` records overall lie
        on the `limit` charts whose best was set last as a record: any other record has `limit` newer ones before
        it. One scan of the index plays_best for the charts played more than once, then those few charts' plays."""
        charts = self.db.execute(
            # Each player's charts played twice or more (only those can hold a record), with their best score.
            "WITH g AS (SELECT account_id, mode, song, pattern, MAX(score) AS best FROM plays"
            "  WHERE account_id IN (%s) GROUP BY account_id, mode, song, pattern HAVING COUNT(*) >= 2),"
            # The play that set it: the first with that score (the id breaks a tie in time).
            # (The index named: without it SQLite walks the player's every play in time order for each chart.)
            " s AS (SELECT (SELECT p.id FROM plays AS p INDEXED BY plays_best WHERE p.account_id = g.account_id"
            "  AND p.mode = g.mode"
            "  AND p.song = g.song AND p.pattern = g.pattern AND p.score = g.best"
            "  ORDER BY p.played_at, p.id LIMIT 1) AS id FROM g)"
            # A record when it was not the chart's first play; the charts of the newest `limit` of those.
            " SELECT p.account_id, p.mode, p.song, p.pattern FROM s JOIN plays AS p ON p.id = s.id"
            " WHERE EXISTS (SELECT 1 FROM plays AS e WHERE %s)"
            " ORDER BY p.played_at DESC, p.id DESC LIMIT ?" % (ENABLED, EARLIER), (limit,)).fetchall()
        found = []
        for chart in charts:
            # Every play of the chart in time order; each one above the best so far is a record.
            best = None
            for row in self.db.execute(
                    # The chart's own plays through plays_best (by time, SQLite would walk the player's every play).
                    "SELECT p.*, accounts.dj_name FROM plays AS p INDEXED BY plays_best"
                    " JOIN accounts ON accounts.id = p.account_id"
                    " WHERE p.account_id = ? AND p.mode = ? AND p.song = ? AND p.pattern = ?"
                    " ORDER BY p.played_at, p.id", tuple(chart)):
                if best is not None and row["score"] > best:
                    # The row as recent(before=True) gives it: its columns and the best it beat.
                    found.append(dict(row, prior_best=best))
                best = row["score"] if best is None else max(best, row["score"])
        # The newest first, as everywhere: by time, then by id.
        found.sort(key=lambda r: (r["played_at"], r["id"]), reverse=True)
        return found[:limit]

    # ------------------------------------------------------------------------------------ the admin's plays log

    @staticmethod
    def _log_where(account_id=None, since=None, songs=None):
        """The plays log's filter as SQL on plays `n`, with its arguments: one player's plays or everyone's (disabled
        accounts too: it is the admin's log), only after a moment, only some songs."""
        if account_id is not None:
            where, args = ["n.account_id = ?"], [account_id]
        else:
            # Every account, as a list SQLite walks the index (account, time) with: newest first without a sort of
            # the whole table.
            where, args = ["n.account_id IN (SELECT id FROM accounts)"], []
        if since is not None:
            where.append("n.played_at >= ?")
            args.append(int(since))
        if songs is not None:
            # The songs whose title has the word; none at all matches no play.
            # (No song: a false comparison, which every backend reads as one; PostgreSQL takes no bare 0.)
            where.append("n.song IN (%s)" % ", ".join("?" * len(songs)) if songs else "1 = 0")
            args.extend(songs)
        return " AND ".join(where), args

    def log(self, account_id=None, since=None, songs=None, limit=50, offset=0):
        """One page of the plays log, newest first: each play with its player's DJ name and login ID."""
        where, args = self._log_where(account_id, since, songs)
        return self.db.execute(
            # The page's ids as a table of their own joined (no LIMIT inside an IN on MySQL).
            "SELECT p.id, p.played_at, p.mode, p.song, p.pattern, p.score, p.combo, p.trophy, p.grade, p.account_id,"
            " a.dj_name, a.login_id"
            " FROM (SELECT n.id FROM plays AS n WHERE %s ORDER BY n.played_at DESC, n.id DESC LIMIT ? OFFSET ?) AS t"
            " JOIN plays AS p ON p.id = t.id JOIN accounts AS a ON a.id = p.account_id"
            " ORDER BY p.played_at DESC, p.id DESC" % where, args + [limit, offset]).fetchall()

    def log_totals(self, account_id=None, since=None, songs=None):
        """What the plays log's filter leaves, counted: plays, players and charts."""
        where, args = self._log_where(account_id, since, songs)
        row = self.db.execute(
            "SELECT COUNT(*), COUNT(DISTINCT n.account_id),"
            " (SELECT COUNT(*) FROM (SELECT DISTINCT n.mode, n.song, n.pattern FROM plays AS n WHERE %s) AS c)"
            " FROM plays AS n WHERE %s" % (where, where), args + args).fetchone()
        return {"plays": row[0], "players": row[1], "charts": row[2]}

    def log_all(self, account_id=None, since=None, songs=None, batch=1000):
        """Every play the filter leaves, newest first, a batch of rows at a time (for a file of them).

        SQLite's cursor steps through the rows as they are read. A server's driver reads a statement's whole answer
        at once (300,000 plays: 200 MB, and seconds of the interpreter in one turn of a worker thread, measured), so
        there each batch is a statement of its own: the plays of one span of whole seconds, newest first, a range of
        the index on time and a sort of the span's own rows (from past a batch's last row instead, MySQL sorted
        every older play again for each batch, 81 to 178 ms a batch, measured). The span grows or shrinks to hold
        about `batch` plays. A play kept meanwhile is newer than the file's first row and stays out, as from SQLite's.
        """
        where, args = self._log_where(account_id, since, songs)
        select = ("SELECT n.id, n.played_at, n.mode, n.song, n.pattern, n.score, n.combo, n.trophy, n.grade,"
                  " n.account_id, a.dj_name, a.login_id"
                  " FROM plays AS n JOIN accounts AS a ON a.id = n.account_id WHERE %s" % where)
        order = " ORDER BY n.played_at DESC, n.id DESC"
        if db.dialect_of(self.db).name == "sqlite":
            cursor = self.db.execute(select + order, args)
            while True:
                rows = cursor.fetchmany(batch)
                if not rows:
                    return
                yield rows
        # The newest and the oldest moment the filter leaves (two looks at the index on time for everyone's).
        newest, oldest = self.db.execute(
            "SELECT MAX(n.played_at), MIN(n.played_at) FROM plays AS n WHERE %s" % where, args).fetchone()
        if newest is None:
            return
        # Seconds a span holds, first a minute: (low, high], high the newest moment, low past the oldest at the end.
        span, high = 60, newest
        while high >= oldest:
            low = high - span
            rows = self.db.execute(select + " AND n.played_at <= ? AND n.played_at > ?" + order,
                                   args + [high, low]).fetchall()
            if rows:
                yield rows
            # The next span sized by this one's plays: twice as long when it held less than half a batch, a quarter
            # when it held more than four (whole seconds, one at least).
            if len(rows) < batch // 2:
                span *= 2
            elif len(rows) > 4 * batch:
                span = max(1, span // 4)
            high = low

    # ------------------------------------------------------------------------------------ the admin's reset

    def reset(self, account_id=None):
        """Delete every play, or one player's (account_id): their cleared stages leave the rankings, the boards, the
        DJ pages and the game's song select, and the crew points they earned leave their crews. Accounts, their DJ
        cards, the play sessions, the cabinets and an admin's change of a crew's points stay. Returns how many plays
        went."""
        # Imported here: the crews' service reads the change count of this module.
        from opendmt3.server.services import crews, races
        # The plays and the crew points they earned go together, or neither does.
        with db.immediate(self.db):
            if account_id is None:
                # Every play, in one statement (SQLite empties the table without reading its rows one by one).
                cursor = self.db.execute("DELETE FROM plays")
            else:
                # One player's, found by the index on (account, time).
                cursor = self.db.execute("DELETE FROM plays WHERE account_id = ?", (account_id,))
            # The crew points those plays earned go with them; an admin's change of a crew's points stays.
            crews.forget_earned(self.db, account_id)
            # So do the courses made of them, the races, the missions cleared and the experience those earned.
            races.forget(self.db, account_id)
            # The site's lists of everyone's plays are made again (a reset can leave the newest play's number as it
            # was).
            changed(self.db)
        # How many went, for the change log and the answer.
        return cursor.rowcount

    def top(self, mode, song, pattern):
        """A chart's first place among enabled players: (player id, DJ name, score), or None before any clear. The
        chart's first entry in plays_by_chart that is an enabled player's (0 ms on 300,000 plays, where reading the
        chart's plays through the player's index took 18)."""
        row = self.db.execute(TOP_ENABLED, (mode, song, pattern)).fetchone()
        return (row["account_id"], row["dj_name"], row["score"]) if row else None

    def best(self, account_id, mode, song, pattern):
        """The player's best score on one chart before now, or None."""
        row = self.db.execute("SELECT MAX(score) FROM plays WHERE account_id = ? AND mode = ? AND song = ? AND pattern = ?",
                              (account_id, mode, song, pattern)).fetchone()
        return row[0]

    def modes(self):
        """The modes an enabled player has cleared a stage in, in the game's order.

        Read by skipping through the index plays_best (account, mode, ...): per enabled player, their lowest mode,
        then the next one above it, and so on, a few looks per player instead of reading every play (0.4 ms on
        50,000 plays, where the plain DISTINCT read them all in 6.5). On a server database the modes come from
        plays_by_chart (mode, ...) first, a look each, and each is kept when an enabled player has a play in it (the
        walk per player took 18 ms on PostgreSQL and 160 on MySQL for 300,000 plays, a look per mode 1 to 2,
        measured): PostgreSQL by the same skipping, MySQL and MariaDB by their own DISTINCT, which skips through an
        index's first column by itself where a skip written as above reads the whole mode each step."""
        name = db.dialect_of(self.db).name
        if name != "sqlite":
            found = ("SELECT DISTINCT mode FROM plays" if name in ("mysql", "mariadb") else
                     "WITH RECURSIVE f(mode) AS (SELECT MIN(mode) FROM plays UNION ALL"
                     " SELECT (SELECT MIN(q.mode) FROM plays AS q WHERE q.mode > f.mode) FROM f"
                     " WHERE f.mode IS NOT NULL) SELECT mode FROM f WHERE mode IS NOT NULL")
            return [row[0] for row in self.db.execute(
                "SELECT d.mode FROM (%s) AS d WHERE EXISTS (SELECT 1 FROM plays AS p JOIN accounts AS a"
                " ON a.id = p.account_id WHERE p.mode = d.mode AND a.disabled = 0) ORDER BY d.mode" % found)]
        return [row[0] for row in self.db.execute(
            "WITH RECURSIVE m(account, mode) AS ("
            " SELECT a.id, (SELECT MIN(p.mode) FROM plays AS p WHERE p.account_id = a.id) FROM accounts AS a"
            " WHERE a.disabled = 0"
            " UNION ALL SELECT m.account, (SELECT MIN(p.mode) FROM plays AS p WHERE p.account_id = m.account"
            " AND p.mode > m.mode) FROM m WHERE m.mode IS NOT NULL)"
            " SELECT DISTINCT mode FROM m WHERE mode IS NOT NULL ORDER BY mode")]

    # How many of a player's best charts the skill ranking averages.
    BEST_OF = 30

    def rankings(self, mode, by="total"):
        """A mode's ranking, highest first. by="total": each player's best scores on every chart added up (playing
        more raises it). by="best30": the average of each player's BEST_OF best charts, those they have not cleared
        counted as 0 (how well, more than how much); `charts` is then how many of the BEST_OF they have."""
        # Each player's best per chart of the mode read from plays_best (account, mode, song, pattern, score), which
        # holds all of it: named, because SQLite would rather seek the mode in plays_by_chart and read each play's row
        # for its player (1.3 s on 1,000,000 plays, where this takes 0.3).
        if by == "best30":
            # The average as a whole number toward zero in each backend's words (idiv: MySQL has no CAST AS INTEGER,
            # PostgreSQL's SUM of a BIGINT keeps the fraction of a `/`); the subquery named and every column read
            # beside the sums grouped, as the servers ask (MySQL's ONLY_FULL_GROUP_BY, PostgreSQL's own rule).
            return self.db.execute(
                "SELECT player, dj_name, %s AS total, COUNT(*) AS charts FROM ("
                " SELECT a.id AS player, a.dj_name, b.best,"
                " ROW_NUMBER() OVER (PARTITION BY b.account_id ORDER BY b.best DESC) AS n"
                " FROM (SELECT account_id, song, pattern, MAX(score) AS best FROM plays INDEXED BY plays_best"
                "       WHERE mode = ? GROUP BY account_id, song, pattern) AS b"
                " JOIN accounts AS a ON a.id = b.account_id WHERE a.disabled = 0) AS r"
                " WHERE n <= ? GROUP BY player, dj_name ORDER BY total DESC, charts DESC, player"
                % db.dialect_of(self.db).idiv("SUM(best)", "?"), (self.BEST_OF, mode, self.BEST_OF)).fetchall()
        return self.db.execute(
            "SELECT a.id AS player, a.dj_name, SUM(b.best) AS total, COUNT(*) AS charts"
            " FROM (SELECT account_id, song, pattern, MAX(score) AS best FROM plays INDEXED BY plays_best"
            "       WHERE mode = ? GROUP BY account_id, song, pattern) AS b"
            " JOIN accounts AS a ON a.id = b.account_id WHERE a.disabled = 0"
            " GROUP BY a.id, a.dj_name ORDER BY total DESC, charts DESC, a.id", (mode,)).fetchall()

    def rankings_between(self, mode, since, until):
        """A mode's ranking by total, as rankings() makes it, from the plays of a stretch of time only (a month's):
        each player's best on each chart in it, added up. The index on (account, time) gives each enabled player's
        plays of the stretch without reading the rest (named: SQLite would rather read the mode's every play
        through plays_best, 11 ms where this takes 4 on 50,000 plays, and more as the history grows)."""
        return self.db.execute(
            "SELECT a.id AS player, a.dj_name, SUM(b.best) AS total, COUNT(*) AS charts"
            " FROM (SELECT account_id, song, pattern, MAX(score) AS best FROM plays INDEXED BY plays_by_account"
            "       WHERE account_id IN (%s) AND played_at >= ? AND played_at < ? AND mode = ?"
            "       GROUP BY account_id, song, pattern) AS b"
            " JOIN accounts AS a ON a.id = b.account_id"
            " GROUP BY a.id, a.dj_name ORDER BY total DESC, charts DESC, a.id" % ENABLED, (since, until, mode)).fetchall()

    def past_months(self, mode, months, places=3):
        """The first `places` places of each month in `months` ((start, end) moments, newest first) in a mode, by
        total as rankings_between() makes it, equal totals sharing a place: [(index in `months`, rows)], months
        nobody played in left out.

        One read of the table from start to end (11 ms on 50,000 plays, where reading each player's months through
        the index took 33), each play put in its month, the disabled players left out before the places."""
        if not months:
            return []
        # Which month a play is in: its index in `months`, or none.
        which = "CASE %s END" % " ".join("WHEN p.played_at >= ? AND p.played_at < ? THEN %d" % i
                                         for i in range(len(months)))
        bounds = [value for start, until in months for value in (start, until)]
        rows = self.db.execute(
            # Each player's best per chart in each month.
            "WITH b AS (SELECT %s AS n, p.account_id, p.song, p.pattern, MAX(p.score) AS best"
            "  FROM plays AS p NOT INDEXED"
            "  WHERE p.played_at >= ? AND p.played_at < ? AND p.mode = ? GROUP BY 1, 2, 3, 4),"
            # Added up per player and month, then placed within the month (RANK: equal totals share a place).
            " t AS (SELECT n, account_id, SUM(best) AS total, COUNT(*) AS charts FROM b WHERE n IS NOT NULL"
            "  GROUP BY n, account_id),"
            " r AS (SELECT t.*, a.dj_name, RANK() OVER (PARTITION BY n ORDER BY total DESC) AS place FROM t"
            "  JOIN accounts AS a ON a.id = t.account_id WHERE a.disabled = 0)"
            " SELECT n, place, account_id AS player, dj_name, total, charts FROM r WHERE place <= ?"
            " ORDER BY n, place, charts DESC, account_id" % which,
            bounds + [min(m[0] for m in months), max(m[1] for m in months), mode, places]).fetchall()
        out = []
        for row in rows:
            if not out or out[-1][0] != row["n"]:
                # A month's first row starts its list.
                out.append((row["n"], []))
            out[-1][1].append(row)
        return out

    def totals(self):
        """Every enabled player's total in each mode, as rankings() adds them up (their best on each chart):
        {mode: {player: total}}. One pass over the index plays_best for every player at once."""
        totals = {}
        for mode, player, total in self.db.execute(
                # The subquery named, as MySQL and PostgreSQL before 16 ask.
                "SELECT mode, account_id, SUM(best) FROM (SELECT account_id, mode, MAX(score) AS best FROM plays"
                " WHERE account_id IN (%s) GROUP BY account_id, mode, song, pattern) AS b GROUP BY mode, account_id"
                % ENABLED):
            totals.setdefault(mode, {})[player] = total
        return totals

    def places(self, account_id):
        """The player's place in each mode's ranking by total (rankings(); equal totals share a place) and how many
        are ranked: {mode: (place, of)}, for the modes they played (places_in of totals())."""
        return places_in(self.totals(), account_id)

    def songs(self):
        """Per song cleared at least once: plays, players and the best score."""
        return self.db.execute(
            "SELECT p.song, COUNT(*) AS plays, COUNT(DISTINCT p.account_id) AS players, MAX(p.score) AS best"
            " FROM plays AS p JOIN accounts AS a ON a.id = p.account_id WHERE a.disabled = 0"
            " GROUP BY p.song ORDER BY plays DESC, p.song").fetchall()

    def boards(self, song):
        """Every chart of one song that was cleared: each player's best on it, highest first.

        One row per player and chart, with when that best was set (SQLite takes the other columns of an
        aggregate query from the row that holds the MAX)."""
        # The best's own play by a window (the first play of the best score: then the lower id), where SQLite alone
        # would take a bare column beside MAX from the best's row (MySQL refuses it, 1055; PostgreSQL too).
        return self.db.execute(
            "SELECT mode, pattern, player, dj_name, score, at, %s FROM (SELECT p.mode, p.pattern, a.id AS player,"
            " a.dj_name, p.score, p.played_at AS at, %s, ROW_NUMBER() OVER (PARTITION BY p.mode, p.pattern, a.id"
            " ORDER BY p.score DESC, p.played_at, p.id) AS n"
            " FROM plays AS p JOIN accounts AS a ON a.id = p.account_id WHERE p.song = ? AND a.disabled = 0) AS b"
            " WHERE n = 1 ORDER BY mode, pattern, score DESC, at, player"
            % (", ".join(RESULT), ", ".join("p." + name for name in RESULT)), (song,)).fetchall()

    # How many places a song's podium has (the Platinum Crew service's songs ranking: 1st, 2nd and 3rd).
    PODIUM = 3

    def podiums(self, mode, pattern):
        """Each song's podium on one pattern of a mode: its first PODIUM enabled players by their best (the higher
        score, then the earlier play, then the lower id, the order every first place is picked by), one place each:
        {song: [(player id, score, played_at)]}, the songs nobody enabled cleared on it left out.

        The songs of the mode come from the index plays_by_chart by skipping from one song to the next (a look per song,
        not a read of the mode's every play); each song's chart is read down its entries in that order until PODIUM
        different enabled players are found (a player's later plays below their best are passed over). On a server
        database a song's statement would send its chart's every play over the network to be passed over here (35,000
        rows for 180 songs on 300,000 plays, a statement each), so one statement there picks each song's places
        itself (_podiums_on_server)."""
        if db.dialect_of(self.db).name != "sqlite":
            return self._podiums_on_server(mode, pattern)
        disabled = {row[0] for row in self.db.execute("SELECT id FROM accounts WHERE disabled = 1")}
        songs = [row[0] for row in self.db.execute(
            # The mode's first song, then each next one: a seek each through plays_by_chart (mode, song, ...).
            "WITH RECURSIVE s(song) AS ("
            " SELECT (SELECT MIN(q.song) FROM plays AS q INDEXED BY plays_by_chart WHERE q.mode = ?)"
            " UNION ALL SELECT (SELECT MIN(q.song) FROM plays AS q INDEXED BY plays_by_chart"
            "  WHERE q.mode = ? AND q.song > s.song) FROM s WHERE s.song IS NOT NULL)"
            " SELECT song FROM s WHERE song IS NOT NULL", (mode, mode))]
        out = {}
        for song in songs:
            places, seen = [], set()
            # The chart's plays from its best down, read one at a time: most charts give their three at once.
            for account_id, score, at in self.db.execute(
                    "SELECT q.account_id, q.score, q.played_at FROM plays AS q INDEXED BY plays_by_chart"
                    " WHERE q.mode = ? AND q.song = ? AND q.pattern = ? ORDER BY " + BEST_FIRST,
                    (mode, song, pattern)):
                if account_id in seen or account_id in disabled or account_id is None:
                    # A player's own lower play, or a player the lists leave out.
                    continue
                seen.add(account_id)
                places.append((account_id, score, at))
                if len(places) == self.PODIUM:
                    break
            if places:
                out[song] = places
        return out

    def _podiums_on_server(self, mode, pattern):
        """podiums() in one statement: each enabled player's best play of each song's chart (the first by BEST_FIRST),
        then each song's first PODIUM of those in that order."""
        out = {}
        for song, account_id, score, at in self.db.execute(
                "SELECT song, account_id, score, played_at FROM (SELECT song, account_id, score, played_at,"
                " ROW_NUMBER() OVER (PARTITION BY song ORDER BY score DESC, played_at, id) AS place FROM ("
                "  SELECT q.song, q.account_id, q.score, q.played_at, q.id, ROW_NUMBER() OVER ("
                "   PARTITION BY q.song, q.account_id ORDER BY " + BEST_FIRST + ") AS own"
                "  FROM plays AS q JOIN accounts AS a ON a.id = q.account_id"
                "  WHERE q.mode = ? AND q.pattern = ? AND a.disabled = 0) AS b WHERE own = 1) AS r"
                " WHERE place <= ? ORDER BY song, place", (mode, pattern, self.PODIUM)).fetchall():
            out.setdefault(song, []).append((account_id, score, at))
        return out

    def cleared(self, account_id):
        """How many stages a player cleared on each pattern with each rank: rows of (pattern, rank, times), for
        experience (cards.experience). A CLUB set counts as its stages, each on its own pattern with the set's rank, as
        the game counts them."""
        return self._cleared(" AND account_id = ?", (account_id,)).get(account_id, [])

    def cleared_by(self, accounts, at_once=400):
        """cleared() of these players: {account id: rows of (pattern, rank, times)}, one without a play left out."""
        accounts, out = list(accounts), {}
        for at in range(0, len(accounts), at_once):
            some = accounts[at:at + at_once]
            out.update(self._cleared(" AND account_id IN (%s)" % ", ".join("?" * len(some)), tuple(some)))
        return out

    def cleared_by_account(self):
        """cleared() of every player at once: {account id: rows of (pattern, rank, times)}."""
        return self._cleared()

    def _cleared(self, where="", values=()):
        counts = {}

        def count(account_id, pattern, rank, times):
            found = counts.setdefault(account_id, {})
            found[pattern, rank] = found.get((pattern, rank), 0) + times
        for row in self.db.execute(
                "SELECT account_id, pattern, grade, COUNT(*) FROM plays WHERE mode <> ? AND account_id IS NOT NULL"
                + where + " GROUP BY account_id, pattern, grade", (messages.CLUB,) + values):
            count(*row)
        # A set's stages are in the bytes the game sent (one played again has the same ones, counted together here).
        for account_id, rank, stages, patterns, times in self.db.execute(SETS_CLEARED.format(where=where), values):
            for pattern, each in messages.set_patterns(stages, patterns):
                count(account_id, pattern, rank, each * times)
        # In the patterns' and the ranks' order on every backend (a rank not known first).
        return {account: [key + (times,) for key, times in
                          sorted(found.items(), key=lambda item: (item[0][0], -1 if item[0][1] is None else item[0][1]))]
                for account, found in sorted(counts.items())}

    def first_places(self):
        """Each chart's first place among enabled players, as top() picks it (the higher score, then the earlier play,
        then the lower id): rows of mode, song, pattern, score, dj_name, played_at, id (the play's number) and
        account_id, by mode, song and pattern.

        Each chart's top play from the walk through plays_by_chart (TOP_PLAYS); a chart whose top play is a disabled
        player's looks further down its own entries (TOP_ENABLED), and a chart only disabled players cleared has none."""
        out = []
        if db.dialect_of(self.db).name in ("mysql", "mariadb"):
            # The grouped form (TOP_TIES): of each chart's plays at its best, the earliest, then the lower id.
            top = {}
            for row in self.db.execute(TOP_TIES).fetchall():
                chart = (row["mode"], row["song"], row["pattern"])
                if chart not in top or (row["played_at"], row["id"]) < (top[chart]["played_at"], top[chart]["id"]):
                    top[chart] = row
            tops = list(top.values())
        else:
            tops = self.db.execute(TOP_PLAYS).fetchall()
        for row in tops:
            if row["disabled"]:
                # The chart's first enabled player, below the disabled one(s).
                row = self.db.execute(TOP_ENABLED, (row["mode"], row["song"], row["pattern"])).fetchone()
                if row is None:
                    # Nobody enabled cleared it: no first place, as the window function left it.
                    continue
            out.append(row)
        # The walk goes in the index's order already; sorted all the same, so the order never rests on a plan.
        out.sort(key=lambda r: (r["mode"], r["song"], r["pattern"]))
        return out

    def firsts(self):
        """Each chart's first place among enabled players, as top() picks it (the higher score, then the earlier):
        rows of mode, song, pattern, score and dj_name, for the game's song select (first_places, which the game server
        keeps in memory: services/firsts.py)."""
        return [{"mode": r["mode"], "song": r["song"], "pattern": r["pattern"], "score": r["score"],
                 "dj_name": r["dj_name"]} for r in self.first_places()]

    def bests(self, account_id):
        """A player's best on each chart they cleared, highest first, with when it was set."""
        # The best's own play by a window, as boards() names it.
        return self.db.execute(
            "SELECT mode, song, pattern, score, at, {0} FROM (SELECT mode, song, pattern, score, played_at AS at, {0},"
            " ROW_NUMBER() OVER (PARTITION BY mode, song, pattern ORDER BY score DESC, played_at, id) AS n"
            " FROM plays WHERE account_id = ?) AS b WHERE n = 1 ORDER BY score DESC, at".format(", ".join(RESULT)),
            (account_id,)).fetchall()

    def own_charts(self, account_id):
        """What the game shows of a player's own plays of each chart: rows of mode, song, pattern, the best score, the
        best max combo and the best trophy, each the best of all their plays of it (a play may have the longest combo and
        another the score)."""
        return self.db.execute(
            "SELECT mode, song, pattern, MAX(score) AS score, MAX(combo) AS combo, MAX(trophy) AS trophy FROM plays"
            " WHERE account_id = ? GROUP BY mode, song, pattern ORDER BY mode, song, pattern", (account_id,)).fetchall()

    def summary(self, account_id):
        """A player's plays, songs and charts cleared, and their last play (None for no play yet)."""
        row = self.db.execute(
            # The charts counted as distinct rows (MySQL reads || as OR: one chart for 28, measured).
            "SELECT COUNT(*) AS plays, COUNT(DISTINCT song) AS songs, (SELECT COUNT(*) FROM (SELECT DISTINCT mode,"
            " song, pattern FROM plays WHERE account_id = ?) AS c) AS charts, MAX(played_at) AS last"
            " FROM plays WHERE account_id = ?", (account_id, account_id)).fetchone()
        return {"plays": row["plays"], "songs": row["songs"], "charts": row["charts"], "last": row["last"]}


def places_in(totals, account_id):
    """A player's place in each mode's ranking by total and how many are ranked, from every player's totals (as
    Records.totals gives them, or a kept copy of them): {mode: (place, of)}, for the modes the player played."""
    out = {}
    for mode, players in totals.items():
        if account_id in players:
            # Placed after everyone with a higher total.
            mine = players[account_id]
            out[mode] = (1 + sum(1 for t in players.values() if t > mine), len(players))
    return out
