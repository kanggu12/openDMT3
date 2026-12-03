"""Accounts: an ID and a password for the site and the launcher, a DJ name, and a card number for the game.

The game logs players in by card: the launcher's stand-in card reader hands it the account's card number (20
random digits), which the launcher gets by signing in with the ID and password. A new password also gives the
account a new card, so a card number copied off a PC stops working with the password it came with.

The stored secret is a slow hash (PBKDF2-SHA256) of the password's MD5 as hex text, the form the game's own ID
login sends (this build never shows that login, but the stored form already fits it), so the database does not
give away passwords. Card numbers are kept as they are, because the game sends them as they are: like a real
card, a card number alone logs in to the game, so the database stays private to the server.
"""

import hashlib
import hmac
import os
import re
import secrets
import string
import threading
import time

from opendmt3.core.errors import Worded
from opendmt3.server import db
# What the site's lists of everyone's plays are made of changes with a player's name, card, state or account: counted
# there, so the lists made before are made again (services/records.py, web/cache.py).
from opendmt3.server.services.records import changed

# The game's ID field (in its ID login) is 8 bytes of letters and digits.
# A name's key (accounts.login_key and dj_key, step 14; crews.name_key the same rule): its ASCII letters lowered and
# nothing else, as SQLite's NOCASE compares and its lower() folds, so every backend finds, compares and orders names as
# SQLite does (a server's case-blind collations fold letters beyond ASCII too). Hangul has no case; É and é stay two.
ASCII_LOWER = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)


def fold(name):
    """A login ID's or a DJ name's key, written beside it and compared in its place (None stays None)."""
    return None if name is None else name.translate(ASCII_LOWER)


ID_MAX = 8
ID_PATTERN = re.compile(r"^[A-Za-z0-9]{1,%d}$" % ID_MAX)
# A new password: at least as long as the sister project OpenDMTQ asks for (6), at most what the game's keypad
# login takes (16). Only new passwords are checked: an account made with a shorter one before keeps signing in.
PASSWORD_MIN, PASSWORD_MAX = 6, 16
DJ_NAME_MAX = 8                      # the game's DJ name field: 8 UTF-16 units and the closing zero
ITERATIONS = 200_000
CARD_DIGITS = 20
# The cards an account moved off kept for its admin's page (cards_retired, database step 12): the newest this many,
# so a script with the right password moving the card over and over never grows the table.
RETIRED_KEPT = 20
# Why a card was retired: its player moved to a new one, a new password made a new one, an admin moved the player, or
# the sign-in provider the account lives by blocked it (services/identities.py).
RETIRED_WHY = ("moved", "password", "admin", "blocked")
# The stored password of an account an outside provider signs in, with no password of its own: no PBKDF2 text, so no
# password the game, the site or the API sends ever matches it (_matches fails on its form).
NO_PASSWORD = "!"


class AccountError(Worded, ValueError):
    """A request the account rules refuse, worded for the person who made it (errors.py)."""


def game_digest(password):
    """What the game sends for a password: its MD5 as lower-case hex."""
    return hashlib.md5(password.encode("ascii")).hexdigest()


def _hash(digest, salt=None, iterations=ITERATIONS):
    salt = salt or os.urandom(16)
    value = hashlib.pbkdf2_hmac("sha256", digest.lower().encode("ascii"), salt, iterations)
    return "pbkdf2_sha256$%d$%s$%s" % (iterations, salt.hex(), value.hex())


def _matches(stored, digest):
    try:
        _, iterations, salt, value = stored.split("$")
    except ValueError:
        return False
    again = _hash(digest, bytes.fromhex(salt), int(iterations)).split("$")[3]
    # A constant-time comparison, so the time taken says nothing about how close a guess was.
    return hmac.compare_digest(again, value)


def check_id(login_id):
    if not ID_PATTERN.match(login_id or ""):
        raise AccountError("an ID is 1 to %d letters or digits (what the game's keypad can type)" % ID_MAX,
                           "error.account.id", max=ID_MAX)


def check_password(password):
    if not (PASSWORD_MIN <= len(password or "") <= PASSWORD_MAX) or not password.isascii() or not password.isalnum():
        raise AccountError("a password is %d to %d letters or digits" % (PASSWORD_MIN, PASSWORD_MAX),
                           "error.account.password", min=PASSWORD_MIN, max=PASSWORD_MAX)


def fits_game_field(name, most):
    """Whether a name is one the game can show in a field of `most` places: 1 to `most` places counted as the game
    stores it (UTF-16: a character outside the basic plane, an emoji, takes two), no control characters. The DJ name's
    rule, and the crew name's (services/crews.py)."""
    return bool(name) and len(name.encode("utf-16-le")) // 2 <= most and name.isprintable()


def check_dj_name(name):
    """A DJ name the game can show: 1 to 8 places in its UTF-16 field, no control characters."""
    if not fits_game_field(name, DJ_NAME_MAX):
        raise AccountError("a DJ name is 1 to %d characters" % DJ_NAME_MAX, "error.account.dj", max=DJ_NAME_MAX)


def card_hash(card):
    """How a retired card is known again (cards_retired): the SHA-256 of its number as hex, never the number."""
    return hashlib.sha256(card.encode("ascii", "replace")).hexdigest()


def _last_admin(login_id):
    """The refusal to disable the server's only enabled admin or take its rights: nobody could sign in to the admin
    pages after it (Accounts.set_admin, Accounts.set_disabled)."""
    return AccountError("the server needs an enabled admin, and %s is the only one" % login_id,
                        "error.account.last_admin", login_id=login_id)


_DUMMY = []
# Sign-ins are checked on several worker threads at once: the secret is made once, under this lock.
_DUMMY_LOCK = threading.Lock()


def _dummy_hash():
    """A stored secret no password matches, made once, to spend a check's time on an ID that does not exist."""
    with _DUMMY_LOCK:
        if not _DUMMY:
            _DUMMY.append(_hash(game_digest("no account has this")))
        return _DUMMY[0]


class Accounts:
    """Account rows in the server's database (openDMT3.sqlite)."""

    def __init__(self, db):
        self.db = db

    def _log(self, who, what, login_id=None):
        """A line of the change log; `login_id` names the account it was made to, so the admin's page of that player
        lists it (the account's number is kept, found by its ID: NULL once the account is gone)."""
        self.db.execute("INSERT INTO changes (at, who, what, account_id) VALUES (?, ?, ?,"
                        " (SELECT id FROM accounts WHERE login_key = ?))", (int(time.time()), who, what,
                                                                            fold(login_id)))

    def _new_card(self):
        """A card number no account has and none ever had (a retired one is never dealt again), of random digits."""
        while True:
            card = "".join(secrets.choice("0123456789") for _ in range(CARD_DIGITS))
            if self.db.execute("SELECT 1 FROM accounts WHERE card = ?", (card,)).fetchone():
                continue
            if self.db.execute("SELECT 1 FROM cards_retired WHERE hash = ?", (card_hash(card),)).fetchone():
                continue
            return card

    def _retire(self, row, why, who, now):
        """The account's card (`row`, its row as it is now) retired: kept by its hash with its end, when it was dealt
        and why it goes, so it is never dealt again and a cabinet's tries of it are counted. The account's oldest beyond
        RETIRED_KEPT go. Inside the caller's write transaction."""
        if not row["card"]:
            # An account without a card (none in this release, kept for a database put back by hand).
            return
        # A number retired once stays retired once (its hash unique): a second retiring leaves the first row as it is
        # (each backend's words for it: db.dialect_of).
        self.db.execute(db.dialect_of(self.db).insert_new(
            "INSERT INTO cards_retired (hash, account_id, card_end, since, retired_at, why, who)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)", "hash"),
            (card_hash(row["card"]), row["id"], row["card"][-4:], row["card_since"], now, why, who))
        # The newest RETIRED_KEPT of this account's stay (in one second, the last retired: the rows' own order).
        # The kept ones read through a table of their own: MySQL takes no LIMIT in an IN (1235) and no DELETE that
        # reads its own table (1093); every backend takes this form.
        self.db.execute("DELETE FROM cards_retired WHERE account_id = ? AND id NOT IN (SELECT id FROM (SELECT id FROM"
                        " cards_retired WHERE account_id = ? ORDER BY retired_at DESC, id DESC LIMIT ?) AS kept)",
                        (row["id"], row["id"], RETIRED_KEPT))

    def move_card(self, login_id, why="moved", who="system", now=None):
        """The account moved to a new card (the Platinum Crew service's card transfer): a new number of the server's
        dealing, the old one retired at once (its next login at a cabinet is refused as a banned card's is, and counted
        on its row). The records, the DJ card, the MAX points and the crew stay: they are the account's. Returns the
        old card's last four digits and the new one's (all the change log and the admin's page ever show of them).
        AccountError for an ID no account has."""
        if why not in RETIRED_WHY:
            raise ValueError("why is one of %s" % ", ".join(RETIRED_WHY))
        now = int(now if now is not None else time.time())
        # The old card read, the new one dealt and both written in one write transaction: two moves at once each deal a
        # number of their own and retire the card the other left, never the same one twice.
        with db.immediate(self.db):
            row = self.by_login(login_id)
            if row is None:
                raise AccountError("no player with the ID %s" % login_id, "error.player.unknown", login_id=login_id)
            card = self._new_card()
            self._retire(row, why, who, now)
            self.db.execute("UPDATE accounts SET card = ?, card_since = ? WHERE id = ?", (card, now, row["id"]))
            ends = ((row["card"] or "")[-4:], card[-4:])
            self._log(who, "moved %s to a new card: ...%s to ...%s" % (row["login_id"], ends[0], ends[1]),
                      row["login_id"])
        return ends

    def retired_try(self, card, address, now=None):
        """A cabinet's login with `card` when no account has it: when it is a retired card, the try counted on its row
        (when, from the cabinet's address) and (the login ID it belonged to, its last four digits) returned for the
        game server's line; else None."""
        now = int(now if now is not None else time.time())
        cursor = self.db.execute("UPDATE cards_retired SET tried = tried + 1, tried_at = ?, tried_from = ?"
                                 " WHERE hash = ?", (now, address, card_hash(card)))
        if not cursor.rowcount:
            return None
        row = self.db.execute("SELECT a.login_id, r.card_end FROM cards_retired AS r JOIN accounts AS a"
                              " ON a.id = r.account_id WHERE r.hash = ?", (card_hash(card),)).fetchone()
        return (row["login_id"], row["card_end"]) if row else None

    def retired_cards(self, account_id):
        """The cards the account moved off, newest first: their ends, when each was dealt (None: when the account was
        made) and retired, why, by whom, and a cabinet's tries of it (how many, the last one's moment and address)."""
        return self.db.execute("SELECT card_end, since, retired_at, why, who, tried, tried_at, tried_from"
                               " FROM cards_retired WHERE account_id = ? ORDER BY retired_at DESC, id DESC",
                               (account_id,)).fetchall()

    def create(self, login_id, password, dj_name=None, is_admin=False, who="system", first=False):
        """A new account. `first`: the server's first (the owner's, the first run's): refused once any account is there
        (AccountError error.account.not_first), checked in the same write transaction as the account is made."""
        check_id(login_id)
        check_password(password)
        name = (dj_name or login_id).strip()
        check_dj_name(name)
        # The slow hash first, so the write lock below is held for milliseconds, never for a hash.
        secret = _hash(game_digest(password))
        # The check that the ID is free and the account in one write transaction: two admins making the same ID at
        # once get one account and one "taken", never a failure of the database's own rule. The first run's forms sent
        # at once likewise make one owner: the others find an account there.
        with db.immediate(self.db):
            if first and self.has_any():
                raise AccountError("the server has its first account already", "error.account.not_first")
            if self.by_login(login_id):
                raise AccountError("the ID %s is taken" % login_id, "error.account.taken", login_id=login_id)
            now = int(time.time())
            # The card is dealt as the account is made: it dates from then.
            # Each name with its key beside it (fold): the keys are what every backend compares and orders by. Its number
            # is one no account had (the change log and others' races go on naming a deleted one's).
            db.insert_new(self.db, "accounts", "account_id", {
                "login_id": login_id, "login_key": fold(login_id), "password": secret, "dj_name": name,
                "dj_key": fold(name), "card": self._new_card(), "is_admin": int(bool(is_admin)), "created_at": now,
                "card_since": now})
            self._log(who, "made the account %s" % login_id, login_id)
            # A new player in the lists of every player (the API's players with their cards).
            changed(self.db)
        return self.by_login(login_id)

    def create_outside(self, login_id, dj_name, provider_key, is_admin=False, admin_from=None, held=False,
                       who="system"):
        """A new account for a person an outside provider signs in (services/signin.py): no password of its own
        (NO_PASSWORD, which no check matches), a card, its home provider (whose standing it lives by) and, when the
        provider's groups give its admin right, admin_from. `held`: made disabled until an admin lets the person in.
        Inside the caller's write transaction when there is one (the link is made in the same one); AccountError
        error.account.taken when the ID is taken meanwhile."""
        check_id(login_id)
        check_dj_name(dj_name)
        with db.immediate(self.db):
            if self.by_login(login_id):
                raise AccountError("the ID %s is taken" % login_id, "error.account.taken", login_id=login_id)
            now = int(time.time())
            # Each name with its key beside it (fold), and the card dated from now, as create() makes an account.
            db.insert_new(self.db, "accounts", "account_id", {
                "login_id": login_id, "login_key": fold(login_id), "password": NO_PASSWORD, "dj_name": dj_name,
                "dj_key": fold(dj_name), "card": self._new_card(), "is_admin": int(bool(is_admin)),
                "disabled": int(bool(held)), "held": int(bool(held)), "created_at": now, "card_since": now,
                "home_provider": provider_key, "admin_from": admin_from})
            self._log(who, ("made the account %s for a person of %s, held for an admin" if held else
                            "made the account %s for a person of %s") % (login_id, provider_key), login_id)
            changed(self.db)
        return self.by_login(login_id)

    def let_in(self, login_id, who="system"):
        """An admin lets in a person their provider's first sign-in made held: the account enabled. True when it was
        held."""
        with db.immediate(self.db):
            # By the ID's key, as every lookup of an account (fold).
            cursor = self.db.execute("UPDATE accounts SET disabled = 0, held = 0 WHERE login_key = ? AND held = 1",
                                     (fold(login_id),))
            if cursor.rowcount != 1:
                return False
            self._log(who, "let %s in" % login_id, login_id)
            changed(self.db)
        return True

    def set_home_provider(self, login_id, provider_key, who="system"):
        """The provider whose standing the account lives by (its blocks disable the account), or none. False for an
        ID no account has."""
        with db.immediate(self.db):
            cursor = self.db.execute("UPDATE accounts SET home_provider = ? WHERE login_key = ?",
                                     (provider_key, fold(login_id)))
            if not cursor.rowcount:
                return False
            self._log(who, ("made %s the home provider of %s" % (provider_key, login_id)) if provider_key else
                      "took the home provider of %s away" % login_id, login_id)
        return True

    def set_admin_from(self, login_id, provider_key, who="system"):
        """Where the account's admin right comes from: a provider's admin groups (read again at each sign-in through
        it and each standing check), or none (the admin pages'). False for an ID no account has."""
        with db.immediate(self.db):
            cursor = self.db.execute("UPDATE accounts SET admin_from = ? WHERE login_key = ?",
                                     (provider_key, fold(login_id)))
            if not cursor.rowcount:
                return False
            self._log(who, ("made the admin rights of %s follow %s" % (login_id, provider_key)) if provider_key else
                      "made the admin rights of %s the admin pages' own" % login_id, login_id)
        return True

    def new_card(self, login_id, who="system"):
        """A new card for the account, so a card copied off a PC stops logging in (a block by its provider, as a new
        password does it): the old one retired as a moved one is (move_card, why "blocked"), never dealt again and
        its tries at a cabinet counted. Returns the old card's last four digits and the new one's."""
        return self.move_card(login_id, why="blocked", who=who)

    def by_login(self, login_id):
        # By its key: an ID in any letter case is that account's, on every backend (fold).
        return self.db.execute("SELECT * FROM accounts WHERE login_key = ?", (fold(login_id),)).fetchone()

    def dj_names(self, login_ids):
        """{login key (fold): DJ name} of the accounts these IDs name, one statement for 500 of them: the pages' list
        of the cabinets connected (64 of them each looked up alone took a round trip each on a server database, and
        Home's 95th answer under the crowd came 38 % after SQLite's, measured)."""
        keys = sorted({fold(i) for i in login_ids if i})
        out = {}
        for start in range(0, len(keys), 500):
            part = keys[start:start + 500]
            for key, name in self.db.execute("SELECT login_key, dj_name FROM accounts WHERE login_key IN (%s)"
                                             % ", ".join("?" * len(part)), part):
                out[key] = name
        return out

    def by_card(self, card):
        return self.db.execute("SELECT * FROM accounts WHERE card = ?", (card,)).fetchone()

    def all(self):
        # In the IDs' order without their case, as SQLite's NOCASE column gave it (the key is unique: no ties).
        return self.db.execute("SELECT * FROM accounts ORDER BY login_key").fetchall()

    def has_any(self):
        """True once the server has an account: a look at one row, where all() reads every one (the sign-in page asks
        on every visit whether the owner's first-run page comes first)."""
        return self.db.execute("SELECT 1 FROM accounts LIMIT 1").fetchone() is not None

    def check_game(self, login_id, digest):
        """A login from the game (ID and the MD5 hex it sent): ('ok', row), ('unknown', None),
        ('wrong_password', None) or ('disabled', None)."""
        row = self.by_login(login_id)
        if row is None:
            # As slow as a wrong password, so how long an answer takes does not tell which IDs exist.
            _matches(_dummy_hash(), digest)
            return "unknown", None
        if not _matches(row["password"], digest):
            return "wrong_password", None
        if row["disabled"]:
            return "disabled", None
        self.db.execute("UPDATE accounts SET last_login = ? WHERE id = ?", (int(time.time()), row["id"]))
        return "ok", row

    def check_web(self, login_id, password):
        """A sign-in on the site or from the launcher: the account, or None (the same answer for every failure).

        IDs match in any case (the column compares without it).
        """
        code, row = self.check_sign_in(login_id, password)
        return row if code == "ok" else None

    def check_sign_in(self, login_id, password):
        """check_web's one check of the password, with what it found as check_game says it: ('ok', row), or
        ('unknown' | 'wrong_password' | 'disabled', None), 'disabled' only for the right password of a disabled
        account. The site tells a banned player its reason from that one check (web/common.py)."""
        password = password or ""
        if not password.isascii():
            # No account has such a password (they are letters and digits): a wrong one, after the same wait.
            _matches(_dummy_hash(), game_digest("no account has this"))
            return "wrong_password", None
        return self.check_game((login_id or "").strip(), game_digest(password))

    def set_password(self, login_id, password, who="system"):
        check_password(password)
        # The slow hash first, so the write lock below is held for milliseconds, never for a hash.
        secret = _hash(game_digest(password))
        now = int(time.time())
        # A new card goes with the new password: a card file left on a PC stops logging in, and the launcher
        # fetches the new card when it signs in again. The old card is retired as a moved one is (move_card).
        with db.immediate(self.db):
            row = self.by_login(login_id)
            if row is not None:
                self._retire(row, "password", who, now)
            self.db.execute("UPDATE accounts SET password = ?, card = ?, card_since = ? WHERE login_key = ?",
                            (secret, self._new_card(), now, fold(login_id)))
            # The account's named API tokens end with it too, as its sign-ins and sign-in tokens do (services/
            # tokens.py): whoever made one with the old password keeps nothing.
            self.db.execute("DELETE FROM api_tokens WHERE account_id IN (SELECT id FROM accounts WHERE login_key = ?)",
                            (fold(login_id),))
            self._log(who, "set a new password (and card) for %s" % login_id, login_id)

    def end_sign_ins(self, account_id):
        """End the account's sign-ins on the site (a sign-out): each sign-in cookie carries the account's round of
        sign-ins when it was made, and this starts the next round. The launcher's tokens do not carry it."""
        # A write transaction of its own, as every change here: held off with the others while a restore or a reset
        # runs (Database.writes_held), never gone with it.
        with db.immediate(self.db):
            self.db.execute("UPDATE accounts SET session_generation = session_generation + 1 WHERE id = ?",
                            (account_id,))

    def end_all_sign_ins(self, login_id):
        """End every sign-in the account has, at once (a ban): its sign-ins on the site (their next round, as a
        sign-out starts it), the sign-in tokens of POST /api/v1/session (their own next round: each token carries the
        round it was made in) and its named API tokens. Its password and its card stay, and nothing of what ended comes
        back once the ban is lifted: the player signs in anew."""
        with db.immediate(self.db):
            self.db.execute("UPDATE accounts SET session_generation = session_generation + 1,"
                            " token_generation = token_generation + 1 WHERE login_key = ?", (fold(login_id),))
            # The named tokens go for good, as a new password takes them (set_password).
            self.db.execute("DELETE FROM api_tokens WHERE account_id IN (SELECT id FROM accounts WHERE login_key = ?)",
                            (fold(login_id),))

    def end_token(self, token_id, account_id, expires, now=None):
        """End one API token before its time (DELETE /api/v1/session: the launcher's Sign out), and no other: the
        account's other tokens (a launcher on another PC) go on. Its id (a hash of it, web/session.py) is kept until
        `expires`, the moment the token would have stopped working by itself; ids past theirs go now, so the table
        holds only the last 30 days' sign-outs."""
        now = int(now if now is not None else time.time())
        with db.immediate(self.db):
            # Pruned as it goes: a token past its moment is refused for its age, so its id is no longer needed. Strictly
            # past it: within its last second the token's age still lets it through, so its id stays until then.
            self.db.execute("DELETE FROM revoked_tokens WHERE expires < ?", (now,))
            # The same token ended twice (a sign-out sent again) keeps its one row: ended once is enough
            # (db.dialect_of's words).
            self.db.execute(db.dialect_of(self.db).insert_new(
                "INSERT INTO revoked_tokens (id, account_id, expires) VALUES (?, ?, ?)", "id"),
                (token_id, account_id, int(expires)))

    def token_ended(self, token_id):
        """True when the API token of this id was ended before its time (end_token)."""
        return self.db.execute("SELECT 1 FROM revoked_tokens WHERE id = ?", (token_id,)).fetchone() is not None

    def set_dj_name(self, login_id, dj_name, who="system"):
        """The name the game shows on the DJ card and the site shows everywhere."""
        check_dj_name(dj_name)
        with db.immediate(self.db):
            # The name and its key together (fold).
            self.db.execute("UPDATE accounts SET dj_name = ?, dj_key = ? WHERE login_key = ?",
                            (dj_name, fold(dj_name), fold(login_id)))
            # The rankings and the boards show the name.
            changed(self.db)
            self._log(who, "named %s %s" % (login_id, dj_name), login_id)

    def set_card(self, login_id, tables, icon=None, plate=None, pattern=None, comment=None, skin=None, who="system"):
        """The DJ card's icon, title plate, pattern, comment and note skin (cards.py); what is None stays. `tables` are the
        game's card tables as read (cards.load): a number they lack is refused before anything changes."""
        from opendmt3.server.services import cards
        comment = comment.strip() if comment is not None else None
        cards.check(tables, icon=icon, plate=plate, pattern=pattern, comment=comment, skin=skin)
        fields = {k: v for k, v in (("icon", icon), ("plate", plate), ("pattern", pattern), ("comment", comment),
                                    ("skin", skin)) if v is not None}
        if not fields:
            return
        with db.immediate(self.db):
            # Column names from the fixed list above, values as parameters.
            self.db.execute("UPDATE accounts SET %s WHERE login_key = ?" % ", ".join("%s = ?" % k for k in fields),
                            list(fields.values()) + [fold(login_id)])
            # The DJ page shows the card.
            changed(self.db)
            self._log(who, "changed the DJ card of %s (%s)" % (login_id, ", ".join(sorted(fields))), login_id)

    def leaves_no_admin(self, login_id):
        """True when the account is the server's only enabled admin: taking its admin rights, or disabling it, would
        leave nobody who can sign in to the admin pages."""
        row = self.by_login(login_id)
        if row is None or not row["is_admin"] or row["disabled"]:
            # Not an enabled admin: the enabled admins stay as many as they are.
            return False
        return not self.db.execute("SELECT 1 FROM accounts WHERE is_admin = 1 AND disabled = 0 AND id != ?",
                                   (row["id"],)).fetchone()

    def set_admin(self, login_id, is_admin, who="system"):
        """Give an account the admin pages, or take them away. Never from the only enabled admin (leaves_no_admin):
        AccountError then, and nothing changes. True once done; False for an ID no account has."""
        if not is_admin and self.leaves_no_admin(login_id):
            raise _last_admin(login_id)
        # The guard again in the change itself, so two admins taking each other's rights at once cannot both win:
        # under the writers' lock (db.immediate: SQLite's one writer, a server's database-wide lock, as a server's own
        # isolation lets two such changes pass each other), the other enabled admins read through a table of their own
        # (MySQL refuses an UPDATE that reads its own table, 1093), the number compared (PostgreSQL types it).
        with db.immediate(self.db):
            cursor = self.db.execute(
                # An admin's own change: the right is the admin pages' from now on, never a provider's groups'.
                "UPDATE accounts SET is_admin = ?, admin_from = NULL WHERE login_key = ? AND (? = 1 OR disabled = 1"
                " OR is_admin = 0 OR"
                " EXISTS (SELECT 1 FROM (SELECT id FROM accounts WHERE is_admin = 1 AND disabled = 0) AS other"
                " WHERE other.id != accounts.id))", (int(bool(is_admin)), fold(login_id), int(bool(is_admin))))
            if not cursor.rowcount:
                if self.by_login(login_id) is not None:
                    # The account is there: the other admin's change took the last other rights in the meantime.
                    raise _last_admin(login_id)
                # No such account: nothing changed.
                return False
            self._log(who, ("gave admin rights to %s" if is_admin else "took admin rights from %s") % login_id,
                      login_id)
        return True

    def set_disabled(self, login_id, disabled, who="system"):
        """Disable an account (it cannot log in at the cabinet or sign in, and leaves the rankings), or enable it
        again. Never the only enabled admin (leaves_no_admin): AccountError then, and nothing changes."""
        if disabled and self.leaves_no_admin(login_id):
            raise _last_admin(login_id)
        # The guard again in the change itself, as in set_admin: two admins disabling each other at once cannot both
        # win. Enabling, or disabling an account that is not an enabled admin, always goes through.
        # Enabling lifts a ban too: its reason goes with it (services/players.py).
        # Under the writers' lock, the other admins through a table of their own (set_admin).
        with db.immediate(self.db):
            cursor = self.db.execute(
                "UPDATE accounts SET disabled = ?, ban_reason = CASE WHEN ? = 0 THEN NULL ELSE ban_reason END"
                " WHERE login_key = ? AND (? = 0 OR is_admin = 0 OR disabled = 1 OR EXISTS (SELECT 1 FROM"
                " (SELECT id FROM accounts WHERE is_admin = 1 AND disabled = 0) AS other WHERE other.id != accounts.id))",
                (int(bool(disabled)), int(bool(disabled)), fold(login_id), int(bool(disabled))))
            if not cursor.rowcount:
                if self.by_login(login_id) is not None:
                    # The account is there: it became the last enabled admin in the meantime.
                    raise _last_admin(login_id)
                # No such account: nothing changed, so nothing goes into the change log either.
                return
            # A disabled player leaves everything that shows other players (and comes back when enabled).
            changed(self.db)
            self._log(who, "%s the account %s" % ("disabled" if disabled else "enabled", login_id), login_id)

    def delete(self, login_id, who="system"):
        # The crew it leads passes to its longest member, or goes with it (services/crews.py), in one transaction with
        # the account's deletion, so a crew is never left without a leader.
        from opendmt3.server.services import crews
        with db.immediate(self.db):
            row = self.by_login(login_id)
            if row is not None:
                crews.Crews(self.db).on_account_deleted(row["id"], who)
            # Logged first, while the account is there to name: its page's history keeps the line under its number.
            self._log(who, "deleted the account %s" % login_id, login_id)
            self.db.execute("DELETE FROM accounts WHERE login_key = ?", (fold(login_id),))
            # Its plays go with it (ON DELETE CASCADE).
            changed(self.db)
