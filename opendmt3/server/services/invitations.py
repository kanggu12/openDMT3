"""An admin's one-use invitations to sign in through a provider: for a new account (the person's first sign-in through
the provider makes it, whatever the provider's provisioning), or to link an existing account (the person's sign-in
through the provider links that account to them).

The link an admin hands out carries the invitation's id and a secret: `/invite/<id>_<secret>` (the site's page); the
database keeps the secret's SHA-256 alone (table sign_in_invitations), so a backup gives none away. An invitation works
once and for a while: a week for a new account, a day to link an existing one (whoever uses that link owns the
account's way in through the provider). Used, it keeps who used it; revoked, it goes.
"""

import collections
import hashlib
import hmac
import re
import secrets
import time

from opendmt3.core.errors import Worded
from opendmt3.server import db

# How long an invitation works (seconds): a new account's, and one that links an existing account.
NEW_DAYS, LINK_DAYS = 7, 1
# An invitation as its link carries it: 12 hex digits of its id, an underscore, 32 random bytes in base64url.
SHAPE = re.compile(r"^([0-9a-f]{12})_([A-Za-z0-9_-]{43})$")
# The note an admin writes beside it (who it is for), on one line.
NOTE_MAX = 60

Invitation = collections.namedtuple("Invitation", "id provider_key account_id note made_by made_at expires_at used_at "
                                                  "used_identity")


class InvitationError(Worded, ValueError):
    """An invitation the rules refuse to make or revoke, worded for the admin (errors.py)."""


def digest(secret):
    return hashlib.sha256(secret.encode("ascii", "replace")).hexdigest()


class Invitations:
    """The invitations in the database (table sign_in_invitations)."""

    def __init__(self, db_connection):
        self.db = db_connection

    def make(self, made_by, provider_key=None, account_id=None, note=None, now=None):
        """A new invitation: (its row, the token its link carries, which only this answer has). provider_key None: any
        provider that serves the players' site; account_id None: a new account."""
        note = " ".join((note or "").split()) or None
        if note is not None and (len(note) > NOTE_MAX or not note.isprintable()):
            raise InvitationError("an invitation's note is 1 to %d characters on one line" % NOTE_MAX,
                                  "error.invitation.note", most=NOTE_MAX)
        now = int(now if now is not None else time.time())
        days = LINK_DAYS if account_id is not None else NEW_DAYS
        with db.immediate(self.db):
            while True:
                invitation_id = secrets.token_hex(6)
                if not self.db.execute("SELECT 1 FROM sign_in_invitations WHERE id = ?", (invitation_id,)).fetchone():
                    break
            secret = secrets.token_urlsafe(32)
            self.db.execute("INSERT INTO sign_in_invitations (id, hash, provider_key, account_id, note, made_by,"
                            " made_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                            (invitation_id, digest(secret), provider_key, account_id, note, made_by, now,
                             now + days * 86400))
        return self.get(invitation_id), "%s_%s" % (invitation_id, secret)

    def get(self, invitation_id):
        row = self.db.execute("SELECT * FROM sign_in_invitations WHERE id = ?", (invitation_id,)).fetchone()
        return _invitation(row)

    def check(self, token, now=None):
        """The invitation a link's token names when it works now (the right secret, not used, not past its time), else
        None; the secret is compared in constant time."""
        match = SHAPE.match(token or "")
        if not match:
            return None
        row = self.db.execute("SELECT * FROM sign_in_invitations WHERE id = ?", (match.group(1),)).fetchone()
        if row is None or not hmac.compare_digest(row["hash"], digest(match.group(2))):
            return None
        now = int(now if now is not None else time.time())
        if row["used_at"] is not None or row["expires_at"] < now:
            return None
        return _invitation(row)

    def use(self, invitation_id, identity_id, now=None):
        """Mark the invitation used by the identity it made or linked, in the caller's write transaction (with the
        link); False when another use came first (each works once)."""
        now = int(now if now is not None else time.time())
        cursor = self.db.execute("UPDATE sign_in_invitations SET used_at = ?, used_identity = ? WHERE id = ? AND"
                                 " used_at IS NULL", (now, identity_id, invitation_id))
        return cursor.rowcount == 1

    def renew(self, invitation_id, now=None):
        """A new link for an open invitation (the old one's secret stops working; the database never kept it to show
        again): (its row, the new token), its time counted again from now. InvitationError error.invitation.unknown
        when there is no open invitation of that id."""
        now = int(now if now is not None else time.time())
        secret = secrets.token_urlsafe(32)
        with db.immediate(self.db):
            row = self.db.execute("SELECT account_id FROM sign_in_invitations WHERE id = ? AND used_at IS NULL",
                                  (invitation_id,)).fetchone()
            if row is None:
                raise InvitationError("no open invitation %s" % invitation_id, "error.invitation.unknown",
                                      id=invitation_id)
            days = LINK_DAYS if row[0] is not None else NEW_DAYS
            self.db.execute("UPDATE sign_in_invitations SET hash = ?, made_at = ?, expires_at = ? WHERE id = ?",
                            (digest(secret), now, now + days * 86400, invitation_id))
        return self.get(invitation_id), "%s_%s" % (invitation_id, secret)

    def all(self):
        """Every invitation, the newest first (the admin's list: open, used and past)."""
        rows = self.db.execute("SELECT * FROM sign_in_invitations ORDER BY made_at DESC, id")
        return [_invitation(r) for r in rows]

    def revoke(self, invitation_id):
        """Take an open invitation back. InvitationError error.invitation.unknown when there is none of that id."""
        with db.immediate(self.db):
            cursor = self.db.execute("DELETE FROM sign_in_invitations WHERE id = ? AND used_at IS NULL",
                                     (invitation_id,))
        if cursor.rowcount != 1:
            raise InvitationError("no open invitation %s" % invitation_id, "error.invitation.unknown", id=invitation_id)


def _invitation(row):
    if row is None:
        return None
    return Invitation(row["id"], row["provider_key"], row["account_id"], row["note"], row["made_by"], row["made_at"],
                      row["expires_at"], row["used_at"], row["used_identity"])
