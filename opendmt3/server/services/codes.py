"""The launcher's two ways in through the browser (DESIGN 6), as rows of sign_in_codes, so the browser's request and
the launcher's call may reach different processes:

- The browser way (RFC 8252, a loopback redirect with PKCE): the person signs in on the site's page, which makes a
  one-use code bound to the launcher's PKCE challenge and its loopback address, good for a minute; the launcher trades
  it with its verifier (POST /api/v1/session {"code", "code_verifier", "redirect_uri"}) for the account's token.
- The code way (RFC 8628's shape): the launcher asks for a code (POST /api/v1/session/code), shows the user code and
  its QR; the person opens the site's /code on any device, signed in, sees which launcher asks and approves or denies;
  the launcher polls with its device code (POST /api/v1/session {"device_code"}) until then.

A code's row keeps its SHA-256 alone (`id`), never the code: a backup gives none away. The user code is 8 letters of
an alphabet without vowels or look-alikes, typed in any case, with or without its dash.
"""

import base64
import collections
import hashlib
import hmac
import re
import secrets
import time

from opendmt3.server import db

# How long each kind of code works, and how often a launcher may ask about a device code (seconds).
BROWSER_SECONDS, DEVICE_SECONDS, INTERVAL = 60, 600, 5
# The user code's letters (no vowels, so no word; none that reads as another), its length and its shape when shown.
LETTERS = "BCDFGHJKLMNPQRSTVWXZ"
USER_CODE_LETTERS = 8
# A loopback address the browser way may send its code to: the launcher's listener on this PC, by number.
LOOPBACK = re.compile(r"^http://(127\.0\.0\.1|\[::1\]):(\d{1,5})(/[A-Za-z0-9._~/-]*)?$")
# A PKCE challenge (S256: 43 characters of base64url) and verifier (43 to 128 of RFC 7636's characters).
CHALLENGE = re.compile(r"^[A-Za-z0-9_-]{43}$")
VERIFIER = re.compile(r"^[A-Za-z0-9._~-]{43,128}$")

# A device code's asker as the approval page shows it: the launcher's address and version, and when it asked.
Asking = collections.namedtuple("Asking", "address version made_at expires_at")


def _digest(code):
    return hashlib.sha256(code.encode("ascii", "replace")).hexdigest()


def user_code_key(typed):
    """A typed user code as it is kept: its letters in capitals, the dash and spaces left out."""
    return "".join(ch for ch in (typed or "").upper() if ch.isalnum())[:32]


def shown(key):
    """A user code as it is shown: BCDF-GHJK."""
    return key[:4] + "-" + key[4:]


def challenge_of(verifier):
    """The S256 challenge of a PKCE verifier (RFC 7636 4.2)."""
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")


def loopback(address):
    """Whether `address` is a launcher's loopback address the browser way may send its code to."""
    found = LOOPBACK.match(address or "")
    return bool(found) and 0 < int(found.group(2)) < 65536


class Codes:
    """The codes of the launcher's two ways (table sign_in_codes)."""

    def __init__(self, db_connection, clock=time.time):
        self.db, self.clock = db_connection, clock

    def _now(self):
        return int(self.clock())

    def _prune(self, now):
        self.db.execute("DELETE FROM sign_in_codes WHERE expires_at < ?", (now - DEVICE_SECONDS,))

    # ------------------------------------------------------------------------------------------- the browser way

    def make_browser(self, account_id, challenge, redirect_uri, address=None, version=None):
        """A one-use code for the launcher on the loopback address `redirect_uri`, for the account signed in on the
        page, bound to the launcher's PKCE challenge. ValueError for a challenge or an address the way does not take."""
        if not CHALLENGE.match(challenge or "") or not loopback(redirect_uri):
            raise ValueError("a PKCE S256 challenge and a loopback address of this PC are needed")
        now, code = self._now(), secrets.token_urlsafe(32)
        with db.immediate(self.db):
            self._prune(now)
            self.db.execute("INSERT INTO sign_in_codes (id, kind, challenge, redirect_uri, account_id, from_address,"
                            " launcher_version, made_at, expires_at, approved_at) VALUES (?, 'browser', ?, ?, ?, ?, ?,"
                            " ?, ?, ?)", (_digest(code), challenge, redirect_uri, account_id, address, version, now,
                                          now + BROWSER_SECONDS, now))
        return code

    def redeem_browser(self, code, verifier, redirect_uri):
        """The account a browser code signs in, once: its verifier's challenge and its address the ones it was made
        for, within its minute. None for any other (the one answer)."""
        if not isinstance(code, str) or not VERIFIER.match(verifier or "") or not isinstance(redirect_uri, str):
            return None
        now = self._now()
        row = self.db.execute("SELECT * FROM sign_in_codes WHERE id = ? AND kind = 'browser'",
                              (_digest(code),)).fetchone()
        if row is None or row["used_at"] is not None or row["expires_at"] < now:
            return None
        if not hmac.compare_digest(row["challenge"], challenge_of(verifier)) or row["redirect_uri"] != redirect_uri:
            return None
        cursor = self.db.execute("UPDATE sign_in_codes SET used_at = ? WHERE id = ? AND used_at IS NULL",
                                 (now, row["id"]))
        return row["account_id"] if cursor.rowcount == 1 else None

    # -------------------------------------------------------------------------------------------- the code way

    def make_device(self, address=None, version=None):
        """A device code (the launcher's to poll with) and its user code (the person's to type): (device_code,
        user_code as shown)."""
        now, device = self._now(), secrets.token_urlsafe(32)
        with db.immediate(self.db):
            self._prune(now)
            while True:
                key = "".join(secrets.choice(LETTERS) for _ in range(USER_CODE_LETTERS))
                if self.db.execute("SELECT 1 FROM sign_in_codes WHERE user_code_key = ?", (key,)).fetchone() is None:
                    break
            self.db.execute("INSERT INTO sign_in_codes (id, kind, user_code_key, from_address, launcher_version,"
                            " made_at, expires_at) VALUES (?, 'device', ?, ?, ?, ?, ?)",
                            (_digest(device), key, address, version, now, now + DEVICE_SECONDS))
        return device, shown(key)

    def _open(self, typed):
        now = self._now()
        row = self.db.execute("SELECT * FROM sign_in_codes WHERE user_code_key = ? AND kind = 'device'",
                              (user_code_key(typed),)).fetchone()
        if row is None or row["expires_at"] < now or row["approved_at"] is not None:
            return None
        return row

    def look(self, typed):
        """Who asks with a user code (Asking), or None: no such code waiting, or past its time."""
        row = self._open(typed)
        return None if row is None else Asking(row["from_address"], row["launcher_version"], row["made_at"],
                                               row["expires_at"])

    def decide(self, typed, account_id):
        """The person's answer to a user code: approved for their account, or denied (account_id None). False when
        no such code is waiting (wrong, used, decided or past its time)."""
        row = self._open(typed)
        if row is None:
            return False
        cursor = self.db.execute("UPDATE sign_in_codes SET approved_at = ?, account_id = ? WHERE id = ? AND"
                                 " approved_at IS NULL", (self._now(), account_id, row["id"]))
        return cursor.rowcount == 1

    def poll(self, device):
        """What a device code's launcher is told: ("approved", account_id) once, then ("expired", None); "pending"
        until the person decides, "slow_down" when asked again sooner than INTERVAL, "denied", "expired"."""
        if not isinstance(device, str):
            return "expired", None
        now = self._now()
        row = self.db.execute("SELECT * FROM sign_in_codes WHERE id = ? AND kind = 'device'",
                              (_digest(device),)).fetchone()
        if row is None or row["used_at"] is not None or row["expires_at"] < now:
            return "expired", None
        if row["approved_at"] is not None:
            if row["account_id"] is None:
                return "denied", None
            cursor = self.db.execute("UPDATE sign_in_codes SET used_at = ? WHERE id = ? AND used_at IS NULL",
                                     (now, row["id"]))
            return ("approved", row["account_id"]) if cursor.rowcount == 1 else ("expired", None)
        soon = row["polled_at"] is not None and now - row["polled_at"] < INTERVAL
        self.db.execute("UPDATE sign_in_codes SET polled_at = ? WHERE id = ?", (now, row["id"]))
        return ("slow_down" if soon else "pending"), None
