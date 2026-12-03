"""The server's database: one SQLite file by default, or a PostgreSQL, MySQL or MariaDB server, its tables created
and upgraded in numbered steps.

Each step is a list of SQL statements run in one transaction, and PRAGMA user_version records how many have
run, so an older database is brought up to date on open and a newer one (from a later openDMT3) is refused.
Before any step runs on an existing file, a copy of it is kept next to it.

A server database starts at the version it is made at, its tables made from SQLite's (baseline.py), and the steps
after it run in each server's own words (statements(); upgrade.py). The server's statements are written once, for
SQLite (`?` placeholders); a server's connection takes them as they are (servers.py, qmark.py) and its rows read as
sqlite3.Row's (rows.py). open_database() gives either kind behind the same calls: connect(), immediate(), write().
"""

import contextlib
import os
import sqlite3
import threading
import time

# The kinds of a database's errors, every backend's (SQLite's own exceptions are read by errors.kind_of).
from opendmt3.server.db import errors


def _of_record(dialect, at, size):
    """A little-endian whole number of `size` bytes at `at` of plays.record, the bytes the game sent, as an expression
    of `dialect` (SQLite has no function from a byte to a number: its two hex digits, each by its place)."""
    def byte(place):
        if dialect == "sqlite":
            digits = "instr('0123456789ABCDEF', substr(hex(record), %d, 1)) - 1"
            return "((%s) * 16 + %s)" % (digits % (2 * place + 1), digits % (2 * place + 2))
        if dialect == "postgresql":
            # An INTEGER (32 bits) of its own: every byte as a BIGINT, or a fourth byte of 128 and more is past its end.
            return "CAST(get_byte(record, %d) AS BIGINT)" % place
        return "ORD(SUBSTRING(record, %d, 1))" % (place + 1)
    return "(%s)" % " + ".join([byte(at)] + ["%d * %s" % (256 ** i, byte(at + i)) for i in range(1, size)])


def _results_step(dialect):
    """Step 18's statements in `dialect`'s words (its note is beside it in STEPS)."""
    number = "INTEGER" if dialect == "sqlite" else "BIGINT"
    played, fever, combo = (_of_record(dialect, at, 4) for at in (7, 39, 43))
    # The game's own trophy, with its PERFECT PLAY one above its all combo (grades.PERFECT); no more than that all combo
    # from bytes the game does not write.
    own = _of_record(dialect, 5, 1)
    trophy = "CASE WHEN %s <> 0 THEN 5 WHEN %s > 4 THEN 4 ELSE %s END" % (_of_record(dialect, 29, 1), own, own)
    total = "(%s + %s + %s)" % (played, fever, combo)
    counts = [_of_record(dialect, 15 + 2 * i, 2) for i in range(7)]
    notes = "(%s)" % " + ".join(counts)
    # How well the notes were judged, in whole per cent (grades.accuracy: a MAX is 20, a COOL 18, a GOOD 17).
    judged = "CASE WHEN %s = 0 THEN 0 ELSE (20 * (%s + %s) + 18 * %s + 17 * %s) * 100 %s (20 * %s) END" % (
        notes, counts[5], counts[6], counts[4], counts[3], "DIV" if dialect == "mysql" else "/", notes)

    def places(least):
        # The first rank whose least the value reaches (the last takes anything).
        return "CASE %s END" % " ".join("WHEN -1 - grade >= %d THEN %d" % (n, i) for i, n in enumerate(least))
    return [
        "ALTER TABLE plays ADD COLUMN combo %s NOT NULL DEFAULT 0" % number,
        "ALTER TABLE plays ADD COLUMN trophy %s NOT NULL DEFAULT 0" % number,
        "ALTER TABLE plays ADD COLUMN grade %s" % number,
        # What the rank is taken from goes into `grade` first, below 0 (so neither statement does its work twice when a
        # MySQL upgrade cut short runs it again: the first finds the scores as they were, the second only these).
        "UPDATE plays SET combo = %s, trophy = %s, score = %s, grade = -1 - (CASE WHEN mode = 0 THEN %s ELSE %s END)"
        " WHERE LENGTH(record) = 47 AND score = %s"
        % (_of_record(dialect, 11, 4), trophy, total, judged, total, played),
        "UPDATE plays SET grade = CASE WHEN mode = 0 THEN %s ELSE %s END WHERE grade < 0"
        % (places((99, 98, 95, 90, 85, 80, 70, 0)), places((295000, 290000, 285000, 280000, 270000, 260000, 220000, 0))),
        # Every player's experience counts their plays by pattern and rank (records.cleared_by_account): on 1,000,000
        # plays 46 ms from this index alone, 1.5 s without it.
        "CREATE INDEX plays_by_rank ON plays (account_id, pattern, grade, mode)",
        # The note skin a player plays with (services/cards.py); 0 is the game's first, everyone's until they choose.
        "ALTER TABLE accounts ADD COLUMN skin %s NOT NULL DEFAULT 0" % number,
    ]


# Step 19's courses from the plays kept before it: each player's session of three cleared POP stages (mode 1) with the
# highest total, the first of equal ones. The same words on every backend; a MySQL upgrade cut short after it finds the
# players it has.
_COURSES_FILLED = (
    "INSERT INTO race_courses (account_id, session_id, score) SELECT s.account_id, MIN(s.session_id), s.score FROM"
    " (SELECT account_id, session_id, SUM(score) AS score FROM plays WHERE mode = 1 AND session_id IS NOT NULL"
    "  AND account_id IS NOT NULL GROUP BY account_id, session_id HAVING COUNT(*) = 3) AS s"
    " JOIN (SELECT t.account_id, MAX(t.score) AS score FROM"
    "  (SELECT account_id, session_id, SUM(score) AS score FROM plays WHERE mode = 1 AND session_id IS NOT NULL"
    "   AND account_id IS NOT NULL GROUP BY account_id, session_id HAVING COUNT(*) = 3) AS t GROUP BY t.account_id) AS b"
    " ON b.account_id = s.account_id AND b.score = s.score"
    " WHERE s.account_id NOT IN (SELECT account_id FROM race_courses) GROUP BY s.account_id, s.score")

# Each entry upgrades the database by one version. Never edit a step once released; add a new one.
STEPS = [
    # 1: accounts (the ID typed at the cabinet is also the site's sign-in), cabinets seen, the change log.
    [
        """CREATE TABLE accounts (
               id INTEGER PRIMARY KEY,
               login_id TEXT NOT NULL UNIQUE COLLATE NOCASE,
               password TEXT NOT NULL,
               dj_name TEXT NOT NULL,
               card TEXT UNIQUE,
               is_admin INTEGER NOT NULL DEFAULT 0,
               disabled INTEGER NOT NULL DEFAULT 0,
               created_at INTEGER NOT NULL,
               last_login INTEGER
           )""",
        """CREATE TABLE cabinets (
               id INTEGER PRIMARY KEY,
               machine_key TEXT NOT NULL UNIQUE,
               name TEXT,
               version TEXT,
               address TEXT,
               first_seen INTEGER NOT NULL,
               last_seen INTEGER NOT NULL
           )""",
        """CREATE TABLE changes (
               id INTEGER PRIMARY KEY,
               at INTEGER NOT NULL,
               who TEXT NOT NULL,
               what TEXT NOT NULL
           )""",
    ],
    # 2: plays, one row per cleared stage the game reported (0x6e). The 47 bytes the game sent are kept as they
    # came, so fields understood later can still be read from old plays.
    [
        """CREATE TABLE plays (
               id INTEGER PRIMARY KEY,
               account_id INTEGER REFERENCES accounts(id) ON DELETE CASCADE,
               cabinet TEXT,
               mode INTEGER NOT NULL,
               song INTEGER NOT NULL,
               pattern INTEGER NOT NULL,
               score INTEGER NOT NULL,
               counts TEXT NOT NULL,
               record BLOB NOT NULL,
               played_at INTEGER NOT NULL
           )""",
        "CREATE INDEX plays_by_account ON plays (account_id, played_at)",
        "CREATE INDEX plays_best ON plays (account_id, mode, song, pattern, score)",
    ],
    # 3: play sessions, from a card login to the end of the link (or the next login on the same cabinet), for the
    # admin's status page and each DJ's activity; plays remember the session they came in. Cabinets (step 1) are
    # now written as they connect, keyed by their address.
    [
        """CREATE TABLE sessions (
               id INTEGER PRIMARY KEY,
               cabinet TEXT NOT NULL,
               account_id INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
               started_at INTEGER NOT NULL,
               ended_at INTEGER
           )""",
        "CREATE INDEX sessions_by_account ON sessions (account_id, started_at)",
        "CREATE INDEX sessions_by_time ON sessions (started_at)",
        "ALTER TABLE plays ADD COLUMN session_id INTEGER REFERENCES sessions(id) ON DELETE SET NULL",
    ],
    # 4: the DJ card the game shows beside the name: an icon, a title plate with a pattern drawn over it, and a
    # one-line comment over the plate (services/cards.py). Every account starts with the basic DJ icon (1) and
    # the Platinum Crew plate (32769) with no pattern, the values the game showed in the tests.
    [
        "ALTER TABLE accounts ADD COLUMN icon INTEGER NOT NULL DEFAULT 1",
        "ALTER TABLE accounts ADD COLUMN plate INTEGER NOT NULL DEFAULT 32769",
        "ALTER TABLE accounts ADD COLUMN pattern INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE accounts ADD COLUMN comment TEXT NOT NULL DEFAULT ''",
    ],
    # 5: the account's round of sign-ins on the site. Each sign-in cookie carries the round it was made in, and a
    # sign-out starts the next one, so the cookie (and any copy of it) stops working; the launcher's tokens do not
    # carry it and stay. Every account starts at round 0, the round of the cookies made before this step.
    [
        "ALTER TABLE accounts ADD COLUMN session_generation INTEGER NOT NULL DEFAULT 0",
    ],
    # 6: the API's tokens ended one by one before their time (DELETE /api/v1/session, the launcher's Sign out): each
    # by its id (a hash of the token, never the token itself), with the moment it would have expired anyway, after
    # which the row goes (services/accounts.py, end_token). The account's other tokens go on.
    [
        """CREATE TABLE revoked_tokens (
               id TEXT PRIMARY KEY,
               account_id INTEGER REFERENCES accounts(id) ON DELETE CASCADE,
               expires INTEGER NOT NULL
           )""",
    ],
    # 7: the API's named tokens a player makes on the Account page (services/tokens.py): each with the id that names it
    # in lists, the name its owner gave it, its scope (read, or write: read and write), the SHA-256 of the token (the
    # token itself is shown once and kept nowhere), when it was made and last used. They go with their account.
    [
        """CREATE TABLE api_tokens (
               id TEXT PRIMARY KEY,
               account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
               name TEXT NOT NULL,
               scope TEXT NOT NULL,
               hash TEXT NOT NULL,
               created_at INTEGER NOT NULL,
               used_at INTEGER
           )""",
        "CREATE INDEX api_tokens_by_account ON api_tokens (account_id, created_at)",
    ],
    # 8: indexes for what grows with the history (measured on a made-up history of 300,000 plays and 1,000,000).
    # Each chart's plays from its best down (the higher score, then the earlier play, then the lower id, the order
    # every first place is picked by): a chart's first place is its first entry, so the game server finds every
    # chart's first place by skipping through it (30-35 ms whatever the history's length, where a window function
    # over every play took 0.7 s and 2.7 s; records.first_places), and one chart's (records.top) at once, where
    # it took 18 ms. A cabinet's sessions and a session's plays: the admin's Cabinets page counts them per cabinet,
    # which read every session and every play for each cabinet without them (768 ms on 300,000 plays, 61 with them).
    [
        "CREATE INDEX plays_by_chart ON plays (mode, song, pattern, score DESC, played_at, id)",
        "CREATE INDEX sessions_by_cabinet ON sessions (cabinet)",
        "CREATE INDEX plays_by_session ON plays (session_id)",
    ],
    # 9: what an admin controls of a player in the game, and the player's own picture (services/players.py). The game's
    # currency, MAX points, is kept here: the game shows the balance beside the name (0x65 at 82) and reports what a
    # session earned (0x79); `unlimited_points` makes the game show the most instead. `exp_extra` is the admin's change
    # to the level, added to the experience of the stages cleared. A ban is a disabled account with the reason the
    # player is shown. `picture` counts the player's uploads (0: none), so a new one gets a new address. Each change
    # in the log names the account it was made to (NULL for the server's own), for the admin's page of one player.
    [
        "ALTER TABLE accounts ADD COLUMN max_points INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE accounts ADD COLUMN unlimited_points INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE accounts ADD COLUMN exp_extra INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE accounts ADD COLUMN ban_reason TEXT",
        "ALTER TABLE accounts ADD COLUMN picture INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE changes ADD COLUMN account_id INTEGER",
        "CREATE INDEX changes_by_account ON changes (account_id, id)",
    ],
    # 10: the account's round of sign-in tokens (POST /api/v1/session, the launcher's): each token carries the round it
    # was made in, and a ban starts the next one, so every token made before the ban stops for good (lifting the ban
    # brings none back), as the round of step 5 does it for the site's sign-ins. A sign-out on the site does not touch
    # it. Every account starts at round 0, the round of the tokens made before this step.
    [
        "ALTER TABLE accounts ADD COLUMN token_generation INTEGER NOT NULL DEFAULT 0",
    ],
    # 11: the plays and sessions of a stretch of time, read as a range of their own (measured on a made-up history of
    # 300,000 plays). The admin's numbers of the day, the week and the month (activity.status, on the Status and
    # Server pages at every visit) read every play's entry of the index on (account, time) for each stretch, 6 to 8 ms
    # each, and a month's sessions' ends from the table, 8 ms: 31 ms a visit, growing with the history. On (time,
    # account) a stretch's plays are a range that holds what the count needs (today 0.08 ms, the week 1.8), and the
    # sessions' index on their start also holds their end (the month 0.46 ms). Every other query's plan stays as it
    # was (the plays log, the rankings, the newest plays and records, a song's boards: compared one by one).
    [
        "CREATE INDEX plays_by_time ON plays (played_at, account_id)",
        # Step 3's index on the start alone, made again with the end: a database that lost it (dropped by hand) still
        # comes up.
        "DROP INDEX IF EXISTS sessions_by_time",
        "CREATE INDEX sessions_by_time ON sessions (started_at, ended_at)",
    ],
    # 12: a player's move to a new card (services/accounts.py, move_card), as the Platinum Crew service's card transfer:
    # when the account's card was dealt (NULL: when the account was made), and each card it moved off, by the SHA-256
    # of its number (never the number; one row a number), with its last four digits, when it was dealt and retired,
    # why (moved by its player, a new password, moved by an admin) and by whom. A cabinet's tries of a retired card are
    # counted on its row (the admin's page of the player lists them), and a retired number is never dealt again. Each
    # row has a number of its own, in the order they were retired (moves in one second keep it: no table of another
    # database has SQLite's own row number to order by).
    [
        "ALTER TABLE accounts ADD COLUMN card_since INTEGER",
        """CREATE TABLE cards_retired (
               id INTEGER PRIMARY KEY,
               hash TEXT NOT NULL UNIQUE,
               account_id INTEGER REFERENCES accounts(id) ON DELETE CASCADE,
               card_end TEXT NOT NULL,
               since INTEGER,
               retired_at INTEGER NOT NULL,
               why TEXT NOT NULL,
               who TEXT NOT NULL,
               tried INTEGER NOT NULL DEFAULT 0,
               tried_at INTEGER,
               tried_from TEXT
           )""",
        "CREATE INDEX cards_retired_by_account ON cards_retired (account_id, retired_at)",
    ],
    # 13: crews, the Platinum Crew service's teams (services/crews.py): a crew's name and its key (the name with its
    # ASCII letters lowered, written beside it by the program: SQLite's NOCASE exactly, so no two crews have one name
    # in any letter case, and a database without NOCASE compares and orders them the same), its emblem (a plate and
    # the pattern over it, the game's crew emblem tables), how many members it holds and when it was made; its members (one crew a player: the account is the key; one leader a crew), the invites it sent (one a
    # player and crew, kept a while once declined), and its points, a ledger of what its members earned and an admin
    # changed (who, the session, how many, the crew MAX points the game counted, from where, why, when), each index
    # holding the points so a crew's sum, a week's and a member's are read from the index alone. The change log names
    # the crew a line was made to, for the admin's page of a crew.
    [
        """CREATE TABLE crews (
               id INTEGER PRIMARY KEY,
               name TEXT NOT NULL,
               name_key TEXT NOT NULL UNIQUE,
               plate INTEGER NOT NULL DEFAULT 1,
               pattern INTEGER NOT NULL DEFAULT 1,
               members_most INTEGER NOT NULL DEFAULT 30,
               created_at INTEGER NOT NULL
           )""",
        """CREATE TABLE crew_members (
               account_id INTEGER PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE,
               crew_id INTEGER NOT NULL REFERENCES crews(id) ON DELETE CASCADE,
               role TEXT NOT NULL DEFAULT 'member',
               joined_at INTEGER NOT NULL
           )""",
        "CREATE INDEX crew_members_by_crew ON crew_members (crew_id, joined_at)",
        "CREATE UNIQUE INDEX crew_one_leader ON crew_members (crew_id) WHERE role = 'leader'",
        """CREATE TABLE crew_invites (
               crew_id INTEGER NOT NULL REFERENCES crews(id) ON DELETE CASCADE,
               account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
               invited_by INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
               at INTEGER NOT NULL,
               declined_at INTEGER,
               PRIMARY KEY (crew_id, account_id)
           )""",
        "CREATE INDEX crew_invites_by_account ON crew_invites (account_id, at)",
        """CREATE TABLE crew_points (
               id INTEGER PRIMARY KEY,
               crew_id INTEGER NOT NULL REFERENCES crews(id) ON DELETE CASCADE,
               account_id INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
               session_id INTEGER REFERENCES sessions(id) ON DELETE SET NULL,
               points INTEGER NOT NULL,
               max_points INTEGER NOT NULL DEFAULT 0,
               source TEXT NOT NULL,
               note TEXT,
               at INTEGER NOT NULL
           )""",
        "CREATE INDEX crew_points_by_crew ON crew_points (crew_id, at, points)",
        "CREATE INDEX crew_points_by_time ON crew_points (at, crew_id, points)",
        "CREATE INDEX crew_points_by_member ON crew_points (account_id, crew_id, points)",
        "ALTER TABLE changes ADD COLUMN crew_id INTEGER",
        "CREATE INDEX changes_by_crew ON changes (crew_id, id)",
    ],
    # 14: the keys the program folds, as crews.name_key is: a login ID's and a DJ name's ASCII letters
    # lowered (accounts.fold: SQLite's NOCASE and lower() exactly), written by the program beside the value they fold,
    # so every backend finds, compares and orders names alike (a server's own case-blind collations fold more letters
    # than SQLite does, and would make two of SQLite's names one); the login key unique as the login ID is. And the
    # server's rows of state: a counter or a line by its name, with when and by whom it last changed (the change
    # count the site keeps its lists by on a server database, which has no data_version of SQLite's).
    [
        "ALTER TABLE accounts ADD COLUMN login_key TEXT",
        "UPDATE accounts SET login_key = lower(login_id)",
        "CREATE UNIQUE INDEX accounts_by_login_key ON accounts (login_key)",
        "ALTER TABLE accounts ADD COLUMN dj_key TEXT",
        "UPDATE accounts SET dj_key = lower(dj_name)",
        "CREATE INDEX accounts_by_dj_key ON accounts (dj_key, id)",
        """CREATE TABLE server_state (
               name TEXT PRIMARY KEY,
               value INTEGER NOT NULL DEFAULT 0,
               note TEXT,
               at INTEGER,
               who TEXT
           )""",
        # The layer's marks (db.write(mark=): the work of a mark already here is not done again), on SQLite too from
        # this step: the game's spool replays a result under its key, and a crash between the result's commit and the
        # entry's removal must not keep it twice. The layer's own table, as on a server: in no backup, copy or schema
        # comparison (baseline.LAYER_TABLES).
        "CREATE TABLE opendmt3_marks (mark TEXT NOT NULL PRIMARY KEY, at INTEGER NOT NULL)",
    ],
    # 15: signing in through providers (services/providers.py, oidc.py, directory.py). Each person an outside
    # provider knows, linked to an account by the provider's key and that person's subject there, never by a
    # name or an e-mail: the directory's name for the form's look-up, their DN, how they came (first sign-in,
    # an invitation, the player, an admin), their standing at the last check, the offline refresh token
    # sealed (services/seal.py); the admins' one-use invitations (their secret as a hash); the launcher's
    # browser and code ways (a code by its hash); the provider sessions a back-channel logout ended. An account
    # gains the provider whose standing it lives by, the one its admin right comes from, the one that blocks
    # it now, and whether it waits for an admin to let it in (made by a provider that holds new people). The servers'
    # statements are what baseline.ddl() writes for the same tables.
    {
        "sqlite": [
            """CREATE TABLE sign_in_identities (
               id INTEGER PRIMARY KEY,
               account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
               provider_key TEXT NOT NULL,
               subject TEXT NOT NULL,
               name TEXT,
               name_key TEXT,
               dn TEXT,
               linked_at INTEGER NOT NULL,
               linked_by TEXT NOT NULL,
               last_sign_in INTEGER,
               checked_at INTEGER,
               standing TEXT NOT NULL DEFAULT 'ok',
               standing_note TEXT,
               refresh TEXT,
               admin_by_groups INTEGER NOT NULL DEFAULT 0
           )""",
            "CREATE UNIQUE INDEX sign_in_identity_key ON sign_in_identities (provider_key, subject)",
            "CREATE INDEX sign_in_identities_by_account ON sign_in_identities (account_id)",
            "CREATE INDEX sign_in_identities_by_name ON sign_in_identities (provider_key, name_key)",
            """CREATE TABLE sign_in_invitations (
               id TEXT PRIMARY KEY,
               hash TEXT NOT NULL,
               provider_key TEXT,
               account_id INTEGER REFERENCES accounts(id) ON DELETE CASCADE,
               note TEXT,
               made_by TEXT NOT NULL,
               made_at INTEGER NOT NULL,
               expires_at INTEGER NOT NULL,
               used_at INTEGER,
               used_identity INTEGER
           )""",
            """CREATE TABLE sign_in_codes (
               id TEXT PRIMARY KEY,
               kind TEXT NOT NULL,
               challenge TEXT,
               redirect_uri TEXT,
               user_code_key TEXT,
               account_id INTEGER REFERENCES accounts(id) ON DELETE CASCADE,
               from_address TEXT,
               launcher_version TEXT,
               made_at INTEGER NOT NULL,
               expires_at INTEGER NOT NULL,
               approved_at INTEGER,
               polled_at INTEGER,
               used_at INTEGER
           )""",
            "CREATE UNIQUE INDEX sign_in_codes_by_user_code ON sign_in_codes (user_code_key)",
            "CREATE INDEX sign_in_codes_by_expiry ON sign_in_codes (expires_at)",
            """CREATE TABLE sign_in_ended (
               id INTEGER PRIMARY KEY,
               provider_key TEXT NOT NULL,
               sid TEXT NOT NULL,
               ended_at INTEGER NOT NULL,
               expires INTEGER NOT NULL
           )""",
            "CREATE UNIQUE INDEX sign_in_ended_key ON sign_in_ended (provider_key, sid)",
            "CREATE INDEX sign_in_ended_by_expiry ON sign_in_ended (expires)",
            "ALTER TABLE accounts ADD COLUMN home_provider TEXT",
            "ALTER TABLE accounts ADD COLUMN admin_from TEXT",
            "ALTER TABLE accounts ADD COLUMN blocked_by TEXT",
            "ALTER TABLE accounts ADD COLUMN held INTEGER NOT NULL DEFAULT 0",
        ],
        "postgresql": [
            """CREATE TABLE sign_in_identities (
    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    account_id BIGINT NOT NULL,
    provider_key TEXT COLLATE "C" NOT NULL,
    subject TEXT COLLATE "C" NOT NULL,
    name TEXT COLLATE "C",
    name_key TEXT COLLATE "C",
    dn TEXT COLLATE "C",
    linked_at BIGINT NOT NULL,
    linked_by TEXT COLLATE "C" NOT NULL,
    last_sign_in BIGINT,
    checked_at BIGINT,
    standing TEXT COLLATE "C" NOT NULL DEFAULT 'ok',
    standing_note TEXT COLLATE "C",
    refresh TEXT COLLATE "C",
    admin_by_groups BIGINT NOT NULL DEFAULT 0,
    FOREIGN KEY (account_id) REFERENCES accounts (id) ON DELETE CASCADE
)""",
            "CREATE UNIQUE INDEX sign_in_identity_key ON sign_in_identities (provider_key, subject)",
            "CREATE INDEX sign_in_identities_by_account ON sign_in_identities (account_id)",
            "CREATE INDEX sign_in_identities_by_name ON sign_in_identities (provider_key, name_key)",
            """CREATE TABLE sign_in_invitations (
    id TEXT COLLATE "C" NOT NULL,
    hash TEXT COLLATE "C" NOT NULL,
    provider_key TEXT COLLATE "C",
    account_id BIGINT,
    note TEXT COLLATE "C",
    made_by TEXT COLLATE "C" NOT NULL,
    made_at BIGINT NOT NULL,
    expires_at BIGINT NOT NULL,
    used_at BIGINT,
    used_identity BIGINT,
    PRIMARY KEY (id),
    FOREIGN KEY (account_id) REFERENCES accounts (id) ON DELETE CASCADE
)""",
            """CREATE TABLE sign_in_codes (
    id TEXT COLLATE "C" NOT NULL,
    kind TEXT COLLATE "C" NOT NULL,
    challenge TEXT COLLATE "C",
    redirect_uri TEXT COLLATE "C",
    user_code_key TEXT COLLATE "C",
    account_id BIGINT,
    from_address TEXT COLLATE "C",
    launcher_version TEXT COLLATE "C",
    made_at BIGINT NOT NULL,
    expires_at BIGINT NOT NULL,
    approved_at BIGINT,
    polled_at BIGINT,
    used_at BIGINT,
    PRIMARY KEY (id),
    FOREIGN KEY (account_id) REFERENCES accounts (id) ON DELETE CASCADE
)""",
            "CREATE UNIQUE INDEX sign_in_codes_by_user_code ON sign_in_codes (user_code_key)",
            "CREATE INDEX sign_in_codes_by_expiry ON sign_in_codes (expires_at)",
            """CREATE TABLE sign_in_ended (
    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    provider_key TEXT COLLATE "C" NOT NULL,
    sid TEXT COLLATE "C" NOT NULL,
    ended_at BIGINT NOT NULL,
    expires BIGINT NOT NULL
)""",
            "CREATE UNIQUE INDEX sign_in_ended_key ON sign_in_ended (provider_key, sid)",
            "CREATE INDEX sign_in_ended_by_expiry ON sign_in_ended (expires)",
            'ALTER TABLE accounts ADD COLUMN home_provider TEXT COLLATE "C"',
            'ALTER TABLE accounts ADD COLUMN admin_from TEXT COLLATE "C"',
            'ALTER TABLE accounts ADD COLUMN blocked_by TEXT COLLATE "C"',
            "ALTER TABLE accounts ADD COLUMN held BIGINT NOT NULL DEFAULT 0",
        ],
        "mysql": [
            """CREATE TABLE sign_in_identities (
    id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    account_id BIGINT NOT NULL,
    provider_key VARCHAR(64) NOT NULL,
    subject VARCHAR(255) NOT NULL,
    name TEXT,
    name_key VARCHAR(255),
    dn TEXT,
    linked_at BIGINT NOT NULL,
    linked_by TEXT NOT NULL,
    last_sign_in BIGINT,
    checked_at BIGINT,
    standing VARCHAR(16) NOT NULL DEFAULT 'ok',
    standing_note TEXT,
    refresh TEXT,
    admin_by_groups BIGINT NOT NULL DEFAULT 0,
    FOREIGN KEY (account_id) REFERENCES accounts (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin""",
            "CREATE UNIQUE INDEX sign_in_identity_key ON sign_in_identities (provider_key, subject)",
            "CREATE INDEX sign_in_identities_by_account ON sign_in_identities (account_id)",
            "CREATE INDEX sign_in_identities_by_name ON sign_in_identities (provider_key, name_key)",
            """CREATE TABLE sign_in_invitations (
    id VARCHAR(64) NOT NULL,
    hash TEXT NOT NULL,
    provider_key TEXT,
    account_id BIGINT,
    note TEXT,
    made_by TEXT NOT NULL,
    made_at BIGINT NOT NULL,
    expires_at BIGINT NOT NULL,
    used_at BIGINT,
    used_identity BIGINT,
    PRIMARY KEY (id),
    FOREIGN KEY (account_id) REFERENCES accounts (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin""",
            """CREATE TABLE sign_in_codes (
    id VARCHAR(128) NOT NULL,
    kind TEXT NOT NULL,
    challenge TEXT,
    redirect_uri TEXT,
    user_code_key VARCHAR(64),
    account_id BIGINT,
    from_address TEXT,
    launcher_version TEXT,
    made_at BIGINT NOT NULL,
    expires_at BIGINT NOT NULL,
    approved_at BIGINT,
    polled_at BIGINT,
    used_at BIGINT,
    PRIMARY KEY (id),
    FOREIGN KEY (account_id) REFERENCES accounts (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin""",
            "CREATE UNIQUE INDEX sign_in_codes_by_user_code ON sign_in_codes (user_code_key)",
            "CREATE INDEX sign_in_codes_by_expiry ON sign_in_codes (expires_at)",
            """CREATE TABLE sign_in_ended (
    id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    provider_key VARCHAR(64) NOT NULL,
    sid VARCHAR(255) NOT NULL,
    ended_at BIGINT NOT NULL,
    expires BIGINT NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin""",
            "CREATE UNIQUE INDEX sign_in_ended_key ON sign_in_ended (provider_key, sid)",
            "CREATE INDEX sign_in_ended_by_expiry ON sign_in_ended (expires)",
            "ALTER TABLE accounts ADD COLUMN home_provider TEXT",
            "ALTER TABLE accounts ADD COLUMN admin_from TEXT",
            "ALTER TABLE accounts ADD COLUMN blocked_by TEXT",
            "ALTER TABLE accounts ADD COLUMN held BIGINT NOT NULL DEFAULT 0",
        ],
        "mariadb": [
            """CREATE TABLE sign_in_identities (
    id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    account_id BIGINT NOT NULL,
    provider_key VARCHAR(64) NOT NULL,
    subject VARCHAR(255) NOT NULL,
    name TEXT,
    name_key VARCHAR(255),
    dn TEXT,
    linked_at BIGINT NOT NULL,
    linked_by TEXT NOT NULL,
    last_sign_in BIGINT,
    checked_at BIGINT,
    standing VARCHAR(16) NOT NULL DEFAULT 'ok',
    standing_note TEXT,
    refresh TEXT,
    admin_by_groups BIGINT NOT NULL DEFAULT 0,
    FOREIGN KEY (account_id) REFERENCES accounts (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_nopad_bin""",
            "CREATE UNIQUE INDEX sign_in_identity_key ON sign_in_identities (provider_key, subject)",
            "CREATE INDEX sign_in_identities_by_account ON sign_in_identities (account_id)",
            "CREATE INDEX sign_in_identities_by_name ON sign_in_identities (provider_key, name_key)",
            """CREATE TABLE sign_in_invitations (
    id VARCHAR(64) NOT NULL,
    hash TEXT NOT NULL,
    provider_key TEXT,
    account_id BIGINT,
    note TEXT,
    made_by TEXT NOT NULL,
    made_at BIGINT NOT NULL,
    expires_at BIGINT NOT NULL,
    used_at BIGINT,
    used_identity BIGINT,
    PRIMARY KEY (id),
    FOREIGN KEY (account_id) REFERENCES accounts (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_nopad_bin""",
            """CREATE TABLE sign_in_codes (
    id VARCHAR(128) NOT NULL,
    kind TEXT NOT NULL,
    challenge TEXT,
    redirect_uri TEXT,
    user_code_key VARCHAR(64),
    account_id BIGINT,
    from_address TEXT,
    launcher_version TEXT,
    made_at BIGINT NOT NULL,
    expires_at BIGINT NOT NULL,
    approved_at BIGINT,
    polled_at BIGINT,
    used_at BIGINT,
    PRIMARY KEY (id),
    FOREIGN KEY (account_id) REFERENCES accounts (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_nopad_bin""",
            "CREATE UNIQUE INDEX sign_in_codes_by_user_code ON sign_in_codes (user_code_key)",
            "CREATE INDEX sign_in_codes_by_expiry ON sign_in_codes (expires_at)",
            """CREATE TABLE sign_in_ended (
    id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    provider_key VARCHAR(64) NOT NULL,
    sid VARCHAR(255) NOT NULL,
    ended_at BIGINT NOT NULL,
    expires BIGINT NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_nopad_bin""",
            "CREATE UNIQUE INDEX sign_in_ended_key ON sign_in_ended (provider_key, sid)",
            "CREATE INDEX sign_in_ended_by_expiry ON sign_in_ended (expires)",
            "ALTER TABLE accounts ADD COLUMN home_provider TEXT",
            "ALTER TABLE accounts ADD COLUMN admin_from TEXT",
            "ALTER TABLE accounts ADD COLUMN blocked_by TEXT",
            "ALTER TABLE accounts ADD COLUMN held BIGINT NOT NULL DEFAULT 0",
        ],
    },
    # 16: the launchers heard, kept where every service of a split reads them (web/launchers.py Rows: the site hears a
    # launcher's signed calls, the admin's Cabinets page and GET /api/v1/launchers show them): a row a PC's sender (an
    # IPv4 address, an IPv6 /64) and account, its address and version as last heard, when first and last, how many
    # calls; the oldest heard found by its time. The servers' statements are what baseline.ddl() writes for the table.
    {
        "sqlite": [
            """CREATE TABLE launchers_seen (
               sender TEXT NOT NULL,
               account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
               address TEXT NOT NULL,
               version TEXT NOT NULL,
               first_seen INTEGER NOT NULL,
               last_seen INTEGER NOT NULL,
               calls INTEGER NOT NULL DEFAULT 0,
               PRIMARY KEY (sender, account_id)
           )""",
            "CREATE INDEX launchers_seen_by_time ON launchers_seen (last_seen)",
        ],
        "postgresql": [
            """CREATE TABLE launchers_seen (
    sender TEXT COLLATE "C" NOT NULL,
    account_id BIGINT NOT NULL,
    address TEXT COLLATE "C" NOT NULL,
    version TEXT COLLATE "C" NOT NULL,
    first_seen BIGINT NOT NULL,
    last_seen BIGINT NOT NULL,
    calls BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (sender, account_id),
    FOREIGN KEY (account_id) REFERENCES accounts (id) ON DELETE CASCADE
)""",
            "CREATE INDEX launchers_seen_by_time ON launchers_seen (last_seen)",
        ],
        "mysql": [
            """CREATE TABLE launchers_seen (
    sender VARCHAR(64) NOT NULL,
    account_id BIGINT NOT NULL,
    address TEXT NOT NULL,
    version TEXT NOT NULL,
    first_seen BIGINT NOT NULL,
    last_seen BIGINT NOT NULL,
    calls BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (sender, account_id),
    FOREIGN KEY (account_id) REFERENCES accounts (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin""",
            "CREATE INDEX launchers_seen_by_time ON launchers_seen (last_seen)",
        ],
        "mariadb": [
            """CREATE TABLE launchers_seen (
    sender VARCHAR(64) NOT NULL,
    account_id BIGINT NOT NULL,
    address TEXT NOT NULL,
    version TEXT NOT NULL,
    first_seen BIGINT NOT NULL,
    last_seen BIGINT NOT NULL,
    calls BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (sender, account_id),
    FOREIGN KEY (account_id) REFERENCES accounts (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_nopad_bin""",
            "CREATE INDEX launchers_seen_by_time ON launchers_seen (last_seen)",
        ],
    },
    # 17: each service's presence (services/presence.py), where the others of a split read it: a row a service and
    # process (its role, its own name), when it started and last wrote, whether its listener listens, and what the
    # others show of it (the game's links and the messages it kept, the site's count of launchers heard unsigned) as
    # JSON; rows not written for long found by their time. The servers' statements are what baseline.ddl() writes.
    {
        "sqlite": [
            """CREATE TABLE service_presence (
               service TEXT NOT NULL,
               instance TEXT NOT NULL,
               started INTEGER NOT NULL,
               at INTEGER NOT NULL,
               listening INTEGER NOT NULL DEFAULT 0,
               facts TEXT,
               PRIMARY KEY (service, instance)
           )""",
            "CREATE INDEX service_presence_by_time ON service_presence (at)",
        ],
        "postgresql": [
            """CREATE TABLE service_presence (
    service TEXT COLLATE "C" NOT NULL,
    instance TEXT COLLATE "C" NOT NULL,
    started BIGINT NOT NULL,
    at BIGINT NOT NULL,
    listening BIGINT NOT NULL DEFAULT 0,
    facts TEXT COLLATE "C",
    PRIMARY KEY (service, instance)
)""",
            "CREATE INDEX service_presence_by_time ON service_presence (at)",
        ],
        "mysql": [
            """CREATE TABLE service_presence (
    service VARCHAR(16) NOT NULL,
    instance VARCHAR(128) NOT NULL,
    started BIGINT NOT NULL,
    at BIGINT NOT NULL,
    listening BIGINT NOT NULL DEFAULT 0,
    facts TEXT,
    PRIMARY KEY (service, instance)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin""",
            "CREATE INDEX service_presence_by_time ON service_presence (at)",
        ],
        "mariadb": [
            """CREATE TABLE service_presence (
    service VARCHAR(16) NOT NULL,
    instance VARCHAR(128) NOT NULL,
    started BIGINT NOT NULL,
    at BIGINT NOT NULL,
    listening BIGINT NOT NULL DEFAULT 0,
    facts TEXT,
    PRIMARY KEY (service, instance)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_nopad_bin""",
            "CREATE INDEX service_presence_by_time ON service_presence (at)",
        ],
    },
    # 18: a play's result as the game's result screen shows it, read from the bytes it sent (kept in `record` from step 2
    # on): its max combo, its trophy (0 none, 1 bronze, 2 silver, 3 gold, 4 all combo, 5 perfect play) and its rank
    # (grades.NAMES' place; NULL when the bytes do not say). And its score with the FEVER BONUS and the MAX COMBO BONUS,
    # the total the game shows and compares with the player's record; the points before the bonuses were kept until this
    # step. From here a CLUB session's set is kept as a play too (messages.set_record). And each account's note skin.
    {dialect: _results_step(dialect) for dialect in ("sqlite", "postgresql", "mysql")},
    # 19: the game's crew modes (services/races.py, services/missions.py). What they earned each account in experience, by
    # the game's own count (their sessions keep no play it could be counted from). Each player's course for CREW RACE: the
    # session of three POP stages with their highest total, which others race (its stages are that session's plays; filled
    # here from the plays kept before). The races that were raced: who, for which crew, against whom, the scores, the bytes
    # the game sent. CREW CHALLENGE's sets and missions an admin made (the others are made from the song list), and every
    # clear of a mission, whichever it was of, with its title at that time. The servers' statements are what
    # baseline.ddl() writes for the same tables.
    {
        "sqlite": [
            "ALTER TABLE accounts ADD COLUMN crew_exp INTEGER NOT NULL DEFAULT 0",
            """CREATE TABLE race_courses (
               account_id INTEGER PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE,
               session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
               score INTEGER NOT NULL
           )""",
            _COURSES_FILLED,
            """CREATE TABLE race_results (
               id INTEGER PRIMARY KEY,
               account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
               crew_id INTEGER REFERENCES crews(id) ON DELETE SET NULL,
               session_id INTEGER REFERENCES sessions(id) ON DELETE SET NULL,
               kind INTEGER NOT NULL,
               opponent INTEGER NOT NULL,
               opponent_name TEXT NOT NULL,
               won INTEGER NOT NULL,
               score INTEGER NOT NULL,
               opponent_score INTEGER NOT NULL,
               record BLOB,
               at INTEGER NOT NULL
           )""",
            "CREATE INDEX race_results_by_crew ON race_results (crew_id, kind, opponent, won)",
            "CREATE INDEX race_results_by_account ON race_results (account_id, kind, opponent, won)",
            """CREATE TABLE mission_sets (
               id INTEGER PRIMARY KEY,
               kind INTEGER NOT NULL,
               title TEXT NOT NULL,
               words TEXT NOT NULL,
               level INTEGER NOT NULL DEFAULT 1,
               picture INTEGER NOT NULL DEFAULT 1,
               starts INTEGER,
               ends INTEGER,
               built_in TEXT,
               shown INTEGER NOT NULL DEFAULT 1,
               made_by TEXT NOT NULL,
               made_at INTEGER NOT NULL
           )""",
            """CREATE TABLE missions (
               id INTEGER PRIMARY KEY,
               set_id INTEGER NOT NULL REFERENCES mission_sets(id) ON DELETE CASCADE,
               place INTEGER NOT NULL,
               title TEXT NOT NULL,
               stages TEXT NOT NULL,
               needs TEXT NOT NULL,
               earns TEXT NOT NULL,
               people INTEGER NOT NULL DEFAULT 0
           )""",
            "CREATE INDEX missions_by_set ON missions (set_id, place)",
            """CREATE TABLE mission_clears (
               id INTEGER PRIMARY KEY,
               account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
               crew_id INTEGER REFERENCES crews(id) ON DELETE SET NULL,
               session_id INTEGER REFERENCES sessions(id) ON DELETE SET NULL,
               mission INTEGER NOT NULL,
               kind INTEGER NOT NULL,
               title TEXT NOT NULL,
               score INTEGER NOT NULL,
               combo INTEGER NOT NULL,
               trophy INTEGER NOT NULL,
               grade INTEGER NOT NULL,
               counts TEXT NOT NULL,
               record BLOB,
               at INTEGER NOT NULL
           )""",
            "CREATE INDEX mission_clears_by_account ON mission_clears (account_id, mission, score)",
            "CREATE INDEX mission_clears_by_mission ON mission_clears (mission, account_id, score)",
            "CREATE INDEX mission_clears_by_crew ON mission_clears (crew_id, mission, account_id)",
        ],
        "postgresql": [
            "ALTER TABLE accounts ADD COLUMN crew_exp BIGINT NOT NULL DEFAULT 0",
            """CREATE TABLE race_courses (
    account_id BIGINT NOT NULL,
    session_id BIGINT NOT NULL,
    score BIGINT NOT NULL,
    PRIMARY KEY (account_id),
    FOREIGN KEY (session_id) REFERENCES sessions (id) ON DELETE CASCADE,
    FOREIGN KEY (account_id) REFERENCES accounts (id) ON DELETE CASCADE
)""",
            _COURSES_FILLED,
            """CREATE TABLE race_results (
    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    account_id BIGINT NOT NULL,
    crew_id BIGINT,
    session_id BIGINT,
    kind BIGINT NOT NULL,
    opponent BIGINT NOT NULL,
    opponent_name TEXT COLLATE "C" NOT NULL,
    won BIGINT NOT NULL,
    score BIGINT NOT NULL,
    opponent_score BIGINT NOT NULL,
    record BYTEA,
    at BIGINT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions (id) ON DELETE SET NULL,
    FOREIGN KEY (crew_id) REFERENCES crews (id) ON DELETE SET NULL,
    FOREIGN KEY (account_id) REFERENCES accounts (id) ON DELETE CASCADE
)""",
            "CREATE INDEX race_results_by_crew ON race_results (crew_id, kind, opponent, won)",
            "CREATE INDEX race_results_by_account ON race_results (account_id, kind, opponent, won)",
            """CREATE TABLE mission_sets (
    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    kind BIGINT NOT NULL,
    title TEXT COLLATE "C" NOT NULL,
    words TEXT COLLATE "C" NOT NULL,
    level BIGINT NOT NULL DEFAULT 1,
    picture BIGINT NOT NULL DEFAULT 1,
    starts BIGINT,
    ends BIGINT,
    built_in TEXT COLLATE "C",
    shown BIGINT NOT NULL DEFAULT 1,
    made_by TEXT COLLATE "C" NOT NULL,
    made_at BIGINT NOT NULL
)""",
            """CREATE TABLE missions (
    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    set_id BIGINT NOT NULL,
    place BIGINT NOT NULL,
    title TEXT COLLATE "C" NOT NULL,
    stages TEXT COLLATE "C" NOT NULL,
    needs TEXT COLLATE "C" NOT NULL,
    earns TEXT COLLATE "C" NOT NULL,
    people BIGINT NOT NULL DEFAULT 0,
    FOREIGN KEY (set_id) REFERENCES mission_sets (id) ON DELETE CASCADE
)""",
            "CREATE INDEX missions_by_set ON missions (set_id, place)",
            """CREATE TABLE mission_clears (
    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    account_id BIGINT NOT NULL,
    crew_id BIGINT,
    session_id BIGINT,
    mission BIGINT NOT NULL,
    kind BIGINT NOT NULL,
    title TEXT COLLATE "C" NOT NULL,
    score BIGINT NOT NULL,
    combo BIGINT NOT NULL,
    trophy BIGINT NOT NULL,
    grade BIGINT NOT NULL,
    counts TEXT COLLATE "C" NOT NULL,
    record BYTEA,
    at BIGINT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions (id) ON DELETE SET NULL,
    FOREIGN KEY (crew_id) REFERENCES crews (id) ON DELETE SET NULL,
    FOREIGN KEY (account_id) REFERENCES accounts (id) ON DELETE CASCADE
)""",
            "CREATE INDEX mission_clears_by_account ON mission_clears (account_id, mission, score)",
            "CREATE INDEX mission_clears_by_mission ON mission_clears (mission, account_id, score)",
            "CREATE INDEX mission_clears_by_crew ON mission_clears (crew_id, mission, account_id)",
        ],
        "mysql": [
            "ALTER TABLE accounts ADD COLUMN crew_exp BIGINT NOT NULL DEFAULT 0",
            """CREATE TABLE race_courses (
    account_id BIGINT NOT NULL,
    session_id BIGINT NOT NULL,
    score BIGINT NOT NULL,
    PRIMARY KEY (account_id),
    FOREIGN KEY (session_id) REFERENCES sessions (id) ON DELETE CASCADE,
    FOREIGN KEY (account_id) REFERENCES accounts (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin""",
            _COURSES_FILLED,
            """CREATE TABLE race_results (
    id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    account_id BIGINT NOT NULL,
    crew_id BIGINT,
    session_id BIGINT,
    kind BIGINT NOT NULL,
    opponent BIGINT NOT NULL,
    opponent_name TEXT NOT NULL,
    won BIGINT NOT NULL,
    score BIGINT NOT NULL,
    opponent_score BIGINT NOT NULL,
    record BLOB,
    at BIGINT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions (id) ON DELETE SET NULL,
    FOREIGN KEY (crew_id) REFERENCES crews (id) ON DELETE SET NULL,
    FOREIGN KEY (account_id) REFERENCES accounts (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin""",
            "CREATE INDEX race_results_by_crew ON race_results (crew_id, kind, opponent, won)",
            "CREATE INDEX race_results_by_account ON race_results (account_id, kind, opponent, won)",
            """CREATE TABLE mission_sets (
    id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    kind BIGINT NOT NULL,
    title TEXT NOT NULL,
    words TEXT NOT NULL,
    level BIGINT NOT NULL DEFAULT 1,
    picture BIGINT NOT NULL DEFAULT 1,
    starts BIGINT,
    ends BIGINT,
    built_in TEXT,
    shown BIGINT NOT NULL DEFAULT 1,
    made_by TEXT NOT NULL,
    made_at BIGINT NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin""",
            """CREATE TABLE missions (
    id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    set_id BIGINT NOT NULL,
    place BIGINT NOT NULL,
    title TEXT NOT NULL,
    stages TEXT NOT NULL,
    needs TEXT NOT NULL,
    earns TEXT NOT NULL,
    people BIGINT NOT NULL DEFAULT 0,
    FOREIGN KEY (set_id) REFERENCES mission_sets (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin""",
            "CREATE INDEX missions_by_set ON missions (set_id, place)",
            """CREATE TABLE mission_clears (
    id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    account_id BIGINT NOT NULL,
    crew_id BIGINT,
    session_id BIGINT,
    mission BIGINT NOT NULL,
    kind BIGINT NOT NULL,
    title TEXT NOT NULL,
    score BIGINT NOT NULL,
    combo BIGINT NOT NULL,
    trophy BIGINT NOT NULL,
    grade BIGINT NOT NULL,
    counts TEXT NOT NULL,
    record BLOB,
    at BIGINT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions (id) ON DELETE SET NULL,
    FOREIGN KEY (crew_id) REFERENCES crews (id) ON DELETE SET NULL,
    FOREIGN KEY (account_id) REFERENCES accounts (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin""",
            "CREATE INDEX mission_clears_by_account ON mission_clears (account_id, mission, score)",
            "CREATE INDEX mission_clears_by_mission ON mission_clears (mission, account_id, score)",
            "CREATE INDEX mission_clears_by_crew ON mission_clears (crew_id, mission, account_id)",
        ],
        "mariadb": [
            "ALTER TABLE accounts ADD COLUMN crew_exp BIGINT NOT NULL DEFAULT 0",
            """CREATE TABLE race_courses (
    account_id BIGINT NOT NULL,
    session_id BIGINT NOT NULL,
    score BIGINT NOT NULL,
    PRIMARY KEY (account_id),
    FOREIGN KEY (session_id) REFERENCES sessions (id) ON DELETE CASCADE,
    FOREIGN KEY (account_id) REFERENCES accounts (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_nopad_bin""",
            _COURSES_FILLED,
            """CREATE TABLE race_results (
    id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    account_id BIGINT NOT NULL,
    crew_id BIGINT,
    session_id BIGINT,
    kind BIGINT NOT NULL,
    opponent BIGINT NOT NULL,
    opponent_name TEXT NOT NULL,
    won BIGINT NOT NULL,
    score BIGINT NOT NULL,
    opponent_score BIGINT NOT NULL,
    record BLOB,
    at BIGINT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions (id) ON DELETE SET NULL,
    FOREIGN KEY (crew_id) REFERENCES crews (id) ON DELETE SET NULL,
    FOREIGN KEY (account_id) REFERENCES accounts (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_nopad_bin""",
            "CREATE INDEX race_results_by_crew ON race_results (crew_id, kind, opponent, won)",
            "CREATE INDEX race_results_by_account ON race_results (account_id, kind, opponent, won)",
            """CREATE TABLE mission_sets (
    id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    kind BIGINT NOT NULL,
    title TEXT NOT NULL,
    words TEXT NOT NULL,
    level BIGINT NOT NULL DEFAULT 1,
    picture BIGINT NOT NULL DEFAULT 1,
    starts BIGINT,
    ends BIGINT,
    built_in TEXT,
    shown BIGINT NOT NULL DEFAULT 1,
    made_by TEXT NOT NULL,
    made_at BIGINT NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_nopad_bin""",
            """CREATE TABLE missions (
    id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    set_id BIGINT NOT NULL,
    place BIGINT NOT NULL,
    title TEXT NOT NULL,
    stages TEXT NOT NULL,
    needs TEXT NOT NULL,
    earns TEXT NOT NULL,
    people BIGINT NOT NULL DEFAULT 0,
    FOREIGN KEY (set_id) REFERENCES mission_sets (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_nopad_bin""",
            "CREATE INDEX missions_by_set ON missions (set_id, place)",
            """CREATE TABLE mission_clears (
    id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    account_id BIGINT NOT NULL,
    crew_id BIGINT,
    session_id BIGINT,
    mission BIGINT NOT NULL,
    kind BIGINT NOT NULL,
    title TEXT NOT NULL,
    score BIGINT NOT NULL,
    combo BIGINT NOT NULL,
    trophy BIGINT NOT NULL,
    grade BIGINT NOT NULL,
    counts TEXT NOT NULL,
    record BLOB,
    at BIGINT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions (id) ON DELETE SET NULL,
    FOREIGN KEY (crew_id) REFERENCES crews (id) ON DELETE SET NULL,
    FOREIGN KEY (account_id) REFERENCES accounts (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_nopad_bin""",
            "CREATE INDEX mission_clears_by_account ON mission_clears (account_id, mission, score)",
            "CREATE INDEX mission_clears_by_mission ON mission_clears (mission, account_id, score)",
            "CREATE INDEX mission_clears_by_crew ON mission_clears (crew_id, mission, account_id)",
        ],
    },
]
VERSION = len(STEPS)
# How long a statement waits for another connection's write to end before it gives up with "database is locked", in
# seconds. Writes here take milliseconds; what holds the file longer is a restore copying a backup over it (a few
# seconds for a large one) or another program (the command line's --restore). Python's own default is 5 seconds.
BUSY_SECONDS = 15.0
# The first version a server database (PostgreSQL, MySQL, MariaDB) can be made at: the steps up to it are SQLite's
# alone (no server database is older), and each step after it lists its statements for every backend, as a dict
# {"sqlite": [...], "postgresql": [...], "mysql": [...]} (a "mariadb" list where MariaDB differs from MySQL). When the
# release that first takes server databases ships, this is fixed at its last step, never moved again.
SERVER_FIRST = 14
# The backends a step after SERVER_FIRST must name (MariaDB takes MySQL's unless it has its own).
DIALECTS = ("sqlite", "postgresql", "mysql")


def statements(step, dialect="sqlite"):
    """One step's statements in `dialect`'s words (a step is a list for SQLite alone, or a dict of each backend's)."""
    if isinstance(step, dict):
        if dialect in step:
            return step[dialect]
        if dialect == "mariadb" and "mysql" in step:
            return step["mysql"]
        raise KeyError("this step has no statements for %s" % dialect)
    if dialect == "sqlite":
        return step
    raise ValueError("a step up to version %d is SQLite's alone: no %s database is that old" % (SERVER_FIRST, dialect))


class DatabaseError(Exception):
    """The database file is from a newer openDMT3, or cannot be opened."""


def schema_of(connection):
    """A database's tables as {table: (its columns' names, in order)}, SQLite's own tables (sqlite_...) left out:
    what tells this project's database from any other SQLite file."""
    tables = [r[0] for r in connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite\\_%' ESCAPE '\\'")]
    # Each table's columns by the pragma's table form, the name a parameter (never written into the SQL).
    return {table: tuple(r[0] for r in connection.execute("SELECT name FROM pragma_table_info(?) ORDER BY cid",
                                                          (table,)))
            for table in tables}


def schema(version):
    """The tables a database of `version` has, as schema_of() gives them: made by running the first `version` steps
    on an empty database in memory, so it can never differ from what the steps make."""
    connection = sqlite3.connect(":memory:")
    try:
        for step in STEPS[:version]:
            for statement in statements(step):
                connection.execute(statement)
        return schema_of(connection)
    finally:
        connection.close()


class Lent(sqlite3.Connection):
    """A connection lent to every part of one piece of work (the site opens one for each request: web/app.py): a part's
    close() leaves it open for the next part, and whoever lent it closes it with release() once the work is done.

    Each part of a page used to open a connection of its own (3 to 7 a page); with one a request, a part keeps its
    try/finally close() as it was. A Lent connection the program forgets is still closed when it is collected
    (SQLite's own close, not this method)."""

    def close(self):
        # Given back, not closed: the request's next part uses it too.
        pass

    def release(self):
        # The real close, once the request's answer is sent.
        super().close()


# What each write transaction open now does once it is kept, by its connection (kept_then).
_then = {}


def kept_then(connection, work):
    """work() once the write transaction open on `connection` (immediate) is kept, and never when it is not: a count of
    this process that a change moves, which another thread must not see before the change itself. At once outside one."""
    waiting = _then.get(id(connection))
    if waiting is None:
        work()
    else:
        waiting.append(work)


@contextlib.contextmanager
def immediate(connection):
    """One write transaction on `connection`, its write lock taken at once (BEGIN IMMEDIATE, waiting up to
    BUSY_SECONDS for another connection's write): what is read inside it cannot change before what is written inside
    it (a check that an ID is free, then the account; a count of tokens, then one more). All of it is kept, or none
    when the block raises. Inside a transaction the caller began already, the block is part of that one."""
    if connection.in_transaction:
        yield
        return
    if isinstance(connection, sqlite3.Connection):
        connection.execute("BEGIN IMMEDIATE")
    else:
        # A server's connection (servers.Connection): BEGIN and the database-wide write lock, waited for up to its
        # lock_timeout (BUSY_SECONDS), then errors.Busy as SQLite's "database is locked".
        connection.begin_write()
    # The connection is this block's as long as it runs, so its number names it alone.
    then = _then[id(connection)] = []
    try:
        yield
        if isinstance(connection, sqlite3.Connection):
            connection.execute("COMMIT")
        else:
            connection.commit()
    except BaseException:
        # Nothing of it kept (SQLite may have ended it already: roll_back).
        roll_back(connection)
        raise
    finally:
        del _then[id(connection)]
    for work in then:
        work()


def roll_back(connection):
    """End a failed write transaction, keeping none of it: a ROLLBACK while one is still open. SQLite ends the
    transaction itself on some failures (a full disk, an I/O error, no memory left: SQLITE_FULL, SQLITE_IOERR,
    SQLITE_NOMEM), and a ROLLBACK after that raised "cannot rollback - no transaction is active" in place of the
    failure itself, which the log and the caller then named (measured with a data folder on a full disk)."""
    if not connection.in_transaction:
        return
    if isinstance(connection, sqlite3.Connection):
        connection.execute("ROLLBACK")
    else:
        connection.rollback()


def connect(path, factory=None):
    """Open (creating or upgrading) the database at path; returns a sqlite3 connection with rows by name.

    factory: the connection's class (Lent for the site's requests), sqlite3's own when not given."""
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    existed = os.path.isfile(path)
    if not existed:
        # Card numbers live here: a new database is its owner's alone (the umask may say otherwise).
        os.close(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600))
        os.chmod(path, 0o600)
    # Autocommit (isolation_level=None): each statement is its own transaction unless a caller begins one. Usable from
    # any thread, one at a time (the site's request moves between worker threads; the game server's connection lives
    # on its database thread). A write waits up to BUSY_SECONDS for another connection's write to end.
    db = sqlite3.connect(path, timeout=BUSY_SECONDS, isolation_level=None, check_same_thread=False,
                         factory=factory or sqlite3.Connection)
    try:
        return _prepare(db, path, existed)
    except BaseException:
        # Not left open on a failure: Windows would keep the file locked while someone puts a backup in its place.
        # (sqlite3's own close: a Lent connection's close() would leave it open.)
        sqlite3.Connection.close(db)
        raise


# One upgrade at a time in this process (_prepare).
_UPGRADING = threading.Lock()


def _keep_copy(db, path, version):
    """A copy of the database before an upgrade changes anything, named after the version it was. SQLite's own backup
    reads the database as one moment, the part still in the write-ahead log included (a file copy would miss it)."""
    kept = "%s.v%d-%s.bak" % (path, version, time.strftime("%Y%m%d-%H%M%S"))
    # The card numbers are in the copy too: made readable by its owner only before anything is written into it,
    # as the database is (SQLite gives its journal the same permissions).
    os.close(os.open(kept, os.O_WRONLY | os.O_CREAT, 0o600))
    os.chmod(kept, 0o600)
    copy = sqlite3.connect(kept)
    try:
        db.backup(copy)
    finally:
        copy.close()


def _upgrade(db, version):
    """Each step from `version` on, each in its own transaction."""
    for number in range(version, VERSION):
        # The write lock first (IMMEDIATE), then the version again under it: another process (the command line beside
        # a running server) may find the same older database at once. The second waits here for the first's step and
        # then finds it done, instead of running it again ("index already exists").
        db.execute("BEGIN IMMEDIATE")
        try:
            if db.execute("PRAGMA user_version").fetchone()[0] > number:
                # Another connection ran this step meanwhile.
                db.execute("COMMIT")
                continue
            for statement in statements(STEPS[number]):
                db.execute(statement)
            # user_version cannot take a parameter; the number is ours, not input.
            db.execute("PRAGMA user_version=%d" % (number + 1))
            db.execute("COMMIT")
        except Exception:
            # The step's failure itself goes on, not one of the rollback's (roll_back).
            roll_back(db)
            raise


def _while_locked(work):
    """work(), asked again every 50 ms while the database is locked, up to BUSY_SECONDS; any other error at once."""
    end = time.monotonic() + BUSY_SECONDS
    while True:
        try:
            return work()
        except sqlite3.OperationalError as e:
            # Locked by another connection's turn (it ends): asked again until the time is up; anything else is raised.
            if "locked" not in str(e) or time.monotonic() >= end:
                raise
            time.sleep(0.05)


def _prepare(db, path, existed):
    """connect()'s work on the open connection: refuse a newer database, then bring an older one up to date."""
    db.row_factory = sqlite3.Row
    # The version first: a database from a newer openDMT3 is refused before anything here writes to it (even the
    # journal mode below is a write to the file's header).
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version > VERSION:
        raise DatabaseError("%s is from a newer openDMT3 (version %d, this one knows %d)" % (path, version, VERSION))
    # WAL keeps the site's reads from waiting on the game server's writes. Turning a file to it takes the file whole:
    # connections opening at once in this process take turns (two that both read the file and then both ask for it
    # whole get "database is locked" at once, SQLite's busy wait being no use to either), and one held off by another
    # program's connection asks again for up to BUSY_SECONDS. A file in WAL already needs none of it.
    with _UPGRADING:
        _while_locked(lambda: db.execute("PRAGMA journal_mode=WAL").fetchone())
    db.execute("PRAGMA foreign_keys=ON")
    if version < VERSION:
        # One upgrade at a time in this process (_UPGRADING), the version read again under it: the site's threads
        # open a connection each, and each found the same older file and copied all of it into the same copy of the
        # same second. The one that upgrades makes the copy; the others find it done.
        with _UPGRADING:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version < VERSION and existed and version > 0:
                _keep_copy(db, path, version)
            _upgrade(db, version)
    return db


# ---------------------------------------------------------------------------------------- every backend's calls

class SQLiteDialect:
    """SQLite's own words for what the servers say otherwise (servers.Dialect's SQL methods)."""

    name = "sqlite"
    NOW = "CAST(strftime('%s', 'now') AS INTEGER)"

    def greatest(self, *terms):
        # SQLite's MAX of two or more values is the largest (it has no GREATEST).
        return "MAX(%s)" % ", ".join(terms)

    def least(self, *terms):
        return "MIN(%s)" % ", ".join(terms)

    def idiv(self, a, b):
        # An integer divided by an integer is a whole number toward zero in SQLite already.
        return "(%s) / (%s)" % (a, b)

    def insert_new(self, sql, key):
        # SQLite's upsert, nothing done on a key already there (INSERT OR IGNORE's way for a key; SQLite 3.24 or later).
        return sql + " ON CONFLICT DO NOTHING"

    def temp_table(self, name, columns):
        # The connection's own table, no row number of its own (WITHOUT ROWID: its key is all it needs).
        return "CREATE TEMP TABLE IF NOT EXISTS %s (%s) WITHOUT ROWID" % (name, columns)

    def empty(self, tables):
        # A DELETE a table, those referring to others first (SQLite empties a table without reading its rows).
        return ["DELETE FROM %s" % table for table in reversed(tables)]

    def analyze(self, tables):
        # Nothing: SQLite's plans are the ones its statements name (INDEXED BY), with no statistics tables to count.
        return []

    def upsert(self, sql, key, columns):
        # SQLite's upsert: the row with `key` already there takes the new values of `columns`.
        return "%s ON CONFLICT(%s) DO UPDATE SET %s" % (sql, key, ", ".join("%s = excluded.%s" % (c, c)
                                                                             for c in columns))


# SQLite's dialect, the one a plain sqlite3 connection speaks.
SQLITE = SQLiteDialect()


def insert_id(connection, sql, parameters=()):
    """Run an INSERT and give the id of the row it made, on every backend: sqlite3's lastrowid, or a server
    connection's insert_id (RETURNING id on PostgreSQL, whose drivers give no lastrowid)."""
    if isinstance(connection, sqlite3.Connection):
        return connection.execute(sql, parameters).lastrowid
    return connection.insert_id(sql, parameters)


def insert_new(connection, table, logged, values):
    """Insert a row of `values` ({column: value}) into a table whose rows other tables and the change log go on naming by
    their number once they are gone (`logged`, the change log's column for them), and give its number: one no row had.
    SQLite gives the newest row's number again when that row is gone, and a new crew would come with the last one's lines
    and races; a server's own counter never goes back."""
    if isinstance(connection, sqlite3.Connection):
        last = connection.execute("SELECT MAX(COALESCE((SELECT MAX(id) FROM %s), 0), COALESCE((SELECT MAX(%s) FROM"
                                  " changes), 0))" % (table, logged)).fetchone()[0]
        values = dict(values, id=last + 1)
    return insert_id(connection, "INSERT INTO %s (%s) VALUES (%s)" % (table, ", ".join(values),
                                                                      ", ".join("?" * len(values))), tuple(values.values()))


def dialect_of(connection):
    """The words `connection`'s backend uses where SQLite's differ (SQLITE, or a server's servers.Dialect): a service's
    statements put its fragments in their text."""
    return getattr(connection, "dialect", SQLITE)


class SQLiteDatabase:
    """The default database, one SQLite file, behind the calls a server's Database answers (servers.Database)."""

    kind = "sqlite"
    dialect = SQLiteDialect()

    def __init__(self, path):
        self.path = path

    def connect(self, purpose="site", lent=False):
        """A connection of its own (SQLite's are cheap), opened (made or upgraded) as connect() does; lent: a
        request's, which close() leaves open until release()."""
        return connect(self.path, factory=Lent) if lent else connect(self.path)

    def counts(self):
        # No pool: each connection is opened for its user.
        return {}

    def close(self):
        pass


# Each server backend's driver, as a program without it is told (the packages and the image carry both).
DRIVERS = {"postgresql": "pg8000", "mysql": "PyMySQL", "mariadb": "PyMySQL"}


def dialect_for(kind):
    """The servers.Dialect of a server backend (its driver imported then: SQLite's code never imports one);
    errors.Unsupported when this program has no driver for it."""
    if kind not in DRIVERS:
        raise ValueError("no server backend named %s" % kind)
    try:
        if kind == "postgresql":
            from opendmt3.server.db import postgresql
            return postgresql.Dialect()
        from opendmt3.server.db import mysql
        return mysql.Dialect(kind)
    except ImportError as e:
        raise errors.Unsupported("this openDMT3 has no driver for %s (%s: %s)" % (kind, DRIVERS[kind], e),
                                 dialect=kind) from None


def open_database(config, made_by=None, backup=None):
    """The database `config` (config.Config) names, ready: SQLite's file opened and upgraded at its first connection,
    as today; a server's made or brought up to this version now (upgrade.prepare; backup(version): the caller's copy
    before a step runs). made_by: this openDMT3's version, kept with a server database it makes."""
    if config.kind == "sqlite":
        return SQLiteDatabase(config.path)
    from opendmt3.server.db import errors, servers, upgrade
    database = servers.Database(config, dialect_for(config.kind))
    try:
        try:
            upgrade.prepare(database, STEPS, VERSION, statements, made_by or "openDMT3", backup=backup)
        except errors.Error as e:
            if str(e.code) in servers.DENIED:
                # The server refused the account the database it names (its connection's first statement): the one
                # command its admin runs (the right to make tables is upgrade.prepare's own words).
                raise database.no_access() from e
            if str(e.code) not in servers.MISSING:
                raise
            # No database of that name on the server: made now when the account may (its owner the account, in the
            # encoding the tables need), else refused with the one command its admin runs; then made ready as any.
            database.make()
            upgrade.prepare(database, STEPS, VERSION, statements, made_by or "openDMT3", backup=backup)
    except BaseException:
        database.close()
        raise
    return database


class _AlreadyDone(Exception):
    """write()'s own: the mark was there, the work done before."""


def _keeps_marks(connection):
    """Whether a write's mark is kept on this connection's database: always on a server's (its baseline makes the
    table); on SQLite when its file has the table (from the step that adds it; a file before it takes no mark, as an
    SQLite commit's answer is never lost on its way back: only a replay of the game's spool needs one there)."""
    if not isinstance(connection, sqlite3.Connection):
        return True
    from opendmt3.server.db import baseline
    return connection.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                              (baseline.MARKS,)).fetchone() is not None


def forget_marks(connection, before):
    """The marks of writes made before a moment: none of them is tried again."""
    if _keeps_marks(connection):
        from opendmt3.server.db import baseline
        with immediate(connection):
            connection.execute("DELETE FROM %s WHERE at < ?" % baseline.MARKS, (int(before),))


def write(connection, work, patience=600.0, pause=0.2, mark=None, waiting=None, clock=time.monotonic,
          sleep=time.sleep):
    """work() inside one write transaction (immediate()), tried again while the database is held, a deadlock or a
    serialization failure ends it, the server takes no writes for now, or the connection is lost (errors.RETRY),
    for up to `patience` seconds; its result. Nothing of a failed try is kept; any other error is raised at once.

    mark: a server database's guard against doing the work twice (a string of up to 64 characters, new for each
    piece of work): kept in the same transaction, so a try after a commit whose answer was lost finds it and does
    nothing (returns errors.Done). waiting(error): told each time a try is put off (the game server logs it once)."""
    from opendmt3.server.db import baseline
    started = clock()
    while True:
        try:
            with immediate(connection):
                if mark is not None and _keeps_marks(connection):
                    try:
                        connection.execute("INSERT INTO %s (mark, at) VALUES (?, ?)" % baseline.MARKS,
                                           (mark, int(time.time())))
                    except (errors.Duplicate, sqlite3.IntegrityError):
                        # Done before: a commit whose answer did not come back. Out of the block, so the transaction
                        # is rolled back (PostgreSQL ends one whose statement failed: it takes no COMMIT).
                        raise _AlreadyDone() from None
                return work()
        except _AlreadyDone:
            return errors.DONE
        except Exception as e:  # noqa: BLE001  (each kind is read: the ones that pass are tried again)
            if not errors.retryable(e) or clock() - started >= patience:
                raise
            if waiting is not None:
                waiting(e)
            sleep(pause)
