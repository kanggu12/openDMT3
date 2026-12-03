"""The people outside providers know, each linked to one account: by the provider's key and the person's subject there
(an OpenID Connect `sub`, a directory's objectGUID or entryUUID), never by a name or an e-mail.

A link is made only when the account's first sign-in through the provider makes the account, when an admin's
invitation names the account, when the player links it while signed in, or when an admin picks the directory's entry
(services/signin.py). One account may hold several identities; an identity belongs to one account, and goes with it.

An account made through a provider lives by that provider's standing (its home provider): a person removed there,
disabled, or outside the required groups is blocked here (disabled, with the provider's key in blocked_by: not an
admin's ban), which ends every sign-in and token of the account and gives it a new card; the block lifts by itself at
the next good sign-in or standing check through that provider, unless an admin banned the account meanwhile. A local
account that merely linked a provider loses that way in only (the identity's standing "ended"). An account whose admin
right comes from a provider's groups (admin_from) has it set from them at every sign-in and check; one given on the
admin page keeps it as given.

Every change here is one write transaction (db.immediate), with nothing caught inside it: PostgreSQL ends a transaction
whose statement failed.
"""

import collections
import secrets
import time
import unicodedata

from opendmt3.core.errors import Worded
from opendmt3.server import db
from opendmt3.server.services import accounts as acc
from opendmt3.server.services.records import changed

# The standing an identity has: as it should be, ended (a non-home identity the provider no longer has), or the
# provider could not be asked at the last check (nothing changed then).
STANDINGS = ("ok", "ended", "unreachable")
# The numbers a made ID takes when the name it is made from is taken (VERYLON2 ... VERYLO99), then a random one.
NUMBERED = range(2, 100)
# The letters of a random ID's tail: no 0/O or 1/I to mix up when the person types it at a cabinet's keypad.
RANDOM_LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

Identity = collections.namedtuple("Identity", "id account_id provider_key subject name dn linked_at linked_by "
                                              "last_sign_in standing standing_note")


class IdentityError(Worded, ValueError):
    """A link the rules refuse, worded for the person or the admin (errors.py)."""


def name_key(name):
    """A directory name as the form's look-up compares it: without case (Active Directory's names are)."""
    return (name or "").strip().lower() or None


def made_id(taken, source):
    """The openDMT3 ID made for a new person from `source` (a claim or an attribute's value): its letters and digits
    in capitals, accents taken off, cut to the ID's 8; numbered when that is taken (`taken(id)` says), a random one when
    nothing is left of it or every number is taken."""
    plain = unicodedata.normalize("NFKD", source or "")
    letters = "".join(ch for ch in plain if ch.isascii() and ch.isalnum()).upper()
    if letters:
        first = letters[:acc.ID_MAX]
        if not taken(first):
            return first
        for n in NUMBERED:
            tail = str(n)
            candidate = letters[:acc.ID_MAX - len(tail)] + tail
            if not taken(candidate):
                return candidate
    while True:
        candidate = "P" + "".join(secrets.choice(RANDOM_LETTERS) for _ in range(acc.ID_MAX - 1))
        if not taken(candidate):
            return candidate


def made_dj_name(source, login_id):
    """The DJ name made for a new person: `source` cut to the game's 8 UTF-16 places (never in the middle of a
    character), else the ID."""
    name = " ".join((source or "").split())
    while name and len(name.encode("utf-16-le")) // 2 > acc.DJ_NAME_MAX:
        name = name[:-1].rstrip()
    try:
        acc.check_dj_name(name)
        return name
    except acc.AccountError:
        return login_id


class Identities:
    """The links in the database (table sign_in_identities) and what a provider's standing does to their accounts."""

    def __init__(self, db_connection):
        self.db = db_connection
        self.accounts = acc.Accounts(db_connection)

    # ------------------------------------------------------------------------------------------------ reading

    def find(self, provider_key, subject):
        """The identity of (provider, subject), or None; compared as written (a subject's case is part of it)."""
        row = self.db.execute("SELECT * FROM sign_in_identities WHERE provider_key = ? AND subject = ?",
                              (provider_key, subject)).fetchone()
        return _identity(row)

    def by_name(self, name):
        """The identities whose directory name is `name` (without case), of any provider."""
        rows = self.db.execute("SELECT * FROM sign_in_identities WHERE name_key = ? ORDER BY id", (name_key(name),))
        return [_identity(r) for r in rows]

    def of_account(self, account_id):
        """The account's identities, the oldest first."""
        rows = self.db.execute("SELECT * FROM sign_in_identities WHERE account_id = ? ORDER BY id", (account_id,))
        return [_identity(r) for r in rows]

    def of_provider(self, provider_key):
        """Every identity of a provider (the standing check's list)."""
        rows = self.db.execute("SELECT * FROM sign_in_identities WHERE provider_key = ? ORDER BY id", (provider_key,))
        return [_identity(r) for r in rows]

    def refresh_of(self, identity_id):
        """The identity's sealed refresh token as kept (services/seal.py opens it), or None."""
        row = self.db.execute("SELECT refresh FROM sign_in_identities WHERE id = ?", (identity_id,)).fetchone()
        return row[0] if row is not None else None

    # ------------------------------------------------------------------------------------------------ linking

    def link(self, account_id, provider_key, subject, name=None, dn=None, linked_by="system", refresh=None, now=None):
        """Link (provider, subject) to the account. IdentityError error.identity.linked when that person is linked to
        an account already (this one or another): a person is linked once."""
        now = int(now if now is not None else time.time())
        with db.immediate(self.db):
            found = self.find(provider_key, subject)
            if found is not None:
                raise IdentityError("that person of %s is linked to an account already" % provider_key,
                                    "error.identity.linked", provider=provider_key)
            self.db.execute(
                "INSERT INTO sign_in_identities (account_id, provider_key, subject, name, name_key, dn, linked_at,"
                " linked_by, last_sign_in, refresh) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (account_id, provider_key, subject, name, name_key(name), dn, now, linked_by, now, refresh))
            self._log(linked_by, "linked a person of %s to the account" % provider_key, account_id)
        return self.find(provider_key, subject)

    def unlink(self, account_id, identity_id, who="system"):
        """Take one identity off the account. IdentityError error.identity.last when it is the account's last way in
        (no password of its own and no other identity), error.identity.unknown when the account has no such one."""
        with db.immediate(self.db):
            row = self.db.execute("SELECT provider_key FROM sign_in_identities WHERE id = ? AND account_id = ?",
                                  (identity_id, account_id)).fetchone()
            if row is None:
                raise IdentityError("no such way in on this account", "error.identity.unknown")
            account = self.db.execute("SELECT password FROM accounts WHERE id = ?", (account_id,)).fetchone()
            others = self.db.execute("SELECT COUNT(*) FROM sign_in_identities WHERE account_id = ? AND id != ?",
                                     (account_id, identity_id)).fetchone()[0]
            if (account is None or account[0] == acc.NO_PASSWORD) and not others:
                raise IdentityError("this is the account's last way in", "error.identity.last")
            self.db.execute("DELETE FROM sign_in_identities WHERE id = ?", (identity_id,))
            self._log(who, "unlinked a person of %s from the account" % row[0], account_id)

    # ------------------------------------------------------------------------------------------------ signing in

    def signed_in(self, identity, name=None, dn=None, refresh=None, now=None):
        """A sign-in through the identity went through: its name and DN as the provider says them now, the new
        sealed refresh token when one came, its standing ok."""
        now = int(now if now is not None else time.time())
        fields = {"last_sign_in": now, "standing": "ok", "standing_note": None, "checked_at": now}
        if name is not None:
            fields.update(name=name, name_key=name_key(name))
        if dn is not None:
            fields["dn"] = dn
        if refresh is not None:
            fields["refresh"] = refresh
        self._update(identity.id, fields)

    def set_refresh(self, identity_id, refresh):
        """Keep the identity's new sealed refresh token (or none)."""
        self._update(identity_id, {"refresh": refresh})

    def set_standing(self, identity_id, standing, note=None, now=None, dn=None):
        """The identity's standing as the last check found it, with words for the admin's page (and its DN when the
        directory has moved the person)."""
        if standing not in STANDINGS:
            raise ValueError("a standing is one of %s" % ", ".join(STANDINGS))
        fields = {"standing": standing, "standing_note": note,
                  "checked_at": int(now if now is not None else time.time())}
        if dn is not None:
            fields["dn"] = dn
        self._update(identity_id, fields)

    def _update(self, identity_id, fields):
        # Column names from this module's own fixed lists; the values as parameters.
        self.db.execute("UPDATE sign_in_identities SET %s WHERE id = ?" % ", ".join("%s = ?" % k for k in fields),
                        list(fields.values()) + [identity_id])

    # ------------------------------------------------------------------------------------------------ standing

    def apply_rights(self, account_id, provider_key, admin):
        """The admin right as the provider's groups give it now, for an account whose right comes from that provider
        (admin_from); any other account keeps its own. A provider's decision applies to the last admin too (the
        server's own owner account and its command line are the way back). Returns True when it changed."""
        row = self.db.execute("SELECT login_id, is_admin, admin_from FROM accounts WHERE id = ?",
                              (account_id,)).fetchone()
        if row is None or row["admin_from"] != provider_key or bool(row["is_admin"]) == bool(admin):
            return False
        with db.immediate(self.db):
            self.db.execute("UPDATE accounts SET is_admin = ? WHERE id = ?", (int(bool(admin)), account_id))
            self._log(provider_key, ("gave admin rights to %s (the provider's groups)" if admin else
                                     "took admin rights from %s (the provider's groups)") % row["login_id"], account_id)
        return True

    def block(self, account_id, provider_key, why, who=None):
        """The provider no longer has the person in good standing. The account's home provider: the account is
        blocked (disabled with blocked_by, its sign-ins, sign-in tokens and named tokens ended, a new card), once.
        Another provider's identity: that way in ends, the account untouched. Returns "blocked", "ended" or None (no
        change: blocked already, or no identity of that provider)."""
        who = who or provider_key
        row = self.db.execute("SELECT login_id, home_provider, disabled, blocked_by FROM accounts WHERE id = ?",
                              (account_id,)).fetchone()
        if row is None:
            return None
        if row["home_provider"] != provider_key:
            with db.immediate(self.db):
                self.db.execute("UPDATE sign_in_identities SET standing = 'ended', standing_note = ? WHERE"
                                " account_id = ? AND provider_key = ?", (why, account_id, provider_key))
            return "ended"
        if row["blocked_by"] == provider_key:
            return None
        if row["disabled"]:
            # Banned by an admin already: the ban stays the ban (its reason, its lifting by an admin alone).
            return None
        with db.immediate(self.db):
            self.db.execute("UPDATE accounts SET disabled = 1, blocked_by = ?, ban_reason = NULL WHERE id = ?",
                            (provider_key, account_id))
            # Every sign-in and token of the account ends (as a ban ends them), and the card a PC holds stops.
            self.accounts.end_all_sign_ins(row["login_id"])
            self.accounts.new_card(row["login_id"], who=who)
            self.db.execute("UPDATE sign_in_identities SET standing = 'ended', standing_note = ? WHERE account_id = ?"
                            " AND provider_key = ?", (why, account_id, provider_key))
            self._log(who, "blocked %s: %s" % (row["login_id"], why), account_id)
            changed(self.db)
        return "blocked"

    def lift(self, account_id, provider_key, who=None):
        """The provider has the person in good standing again: a block it set lifts (never an admin's ban). Returns
        True when it lifted one."""
        row = self.db.execute("SELECT login_id, blocked_by FROM accounts WHERE id = ?", (account_id,)).fetchone()
        if row is None or row["blocked_by"] != provider_key:
            return False
        with db.immediate(self.db):
            self.db.execute("UPDATE accounts SET disabled = 0, blocked_by = NULL WHERE id = ? AND blocked_by = ?",
                            (account_id, provider_key))
            self._log(who or provider_key, "lifted the block of %s" % row["login_id"], account_id)
            changed(self.db)
        return True

    def _log(self, who, what, account_id):
        self.db.execute("INSERT INTO changes (at, who, what, account_id) VALUES (?, ?, ?, ?)",
                        (int(time.time()), who, what, account_id))


def _identity(row):
    if row is None:
        return None
    return Identity(row["id"], row["account_id"], row["provider_key"], row["subject"], row["name"], row["dn"],
                    row["linked_at"], row["linked_by"], row["last_sign_in"], row["standing"], row["standing_note"])
