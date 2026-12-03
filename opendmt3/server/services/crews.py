"""Crews: the Platinum Crew service's teams of players (its CREW menu). A player makes a crew and leads it; the leader
invites players, who join on their invite; a crew has a leader and members, a name and an emblem (a plate with a
pattern drawn over it, from the game's crew emblem tables: cards.py), and crew points, which its members earn by
playing (the crews' rankings, all of them and this week's).

Crew points come from the game itself: the login names the player's crew (0x65 at 86), and at a session's end the game
sends what it counted (0x7B). For a player who was in no crew at the login and is in one when the session ends, the
server counts by the game's own table (cards.py, crew_points: the bonus of the session's mode), for a session that kept
a stage. Each earned amount is a row of a ledger (crew_points), as is an admin's change: a crew's points are the sum of
its rows (never shown below 0), its week's the sum since the week's first moment, a member's share the sum of theirs.

Every rule that reads and then writes (the last free place, one crew a player, one leader a crew, one invite a player
and crew, the leader's own right to a change) runs in one write transaction taken at once (db.immediate), so two
requests at once never both pass it. Players are named by their account number (never their login ID) and crews by
theirs; the change log names players by their login ID, as the accounts' own lines do (the log is the admins').
"""

import string
import time
import unicodedata

from opendmt3.core.errors import Worded
from opendmt3.server import db
from opendmt3.server.services import accounts, cards, players
# Every list of everyone's plays and players is made again after a change of what it shows (a crew's name, its
# members, its emblem): the crews' lists are among them (web/cache.py).
from opendmt3.server.services.records import changed

# A crew's two roles: the one who leads it (makes it, invites, hands it over, disbands it) and its members.
LEADER, MEMBER = "leader", "member"
# A crew's name: what the game's crew name field shows whole (0x65 at 90, ten places counted as the game stores them).
NAME_MOST = 10
# How many members a crew holds unless an admin sets it otherwise, and the most an admin may set.
MEMBERS_MOST = 30
MEMBERS_MOST_MAX = 100
# An invite lasts this long; a declined one keeps its crew from inviting the same player again for as long.
INVITE_SECONDS = 7 * 86400
DECLINED_SECONDS = 7 * 86400
# The invites a crew may have waiting at once.
PENDING_MOST = 20
# What one card login may bring by the game's own count (0x7B): its table's most for a session with the game's buffs
# (a crew race won with a challenge: the two bonuses, 30 % on top), doubled and rounded up; and the crew MAX points the
# same way from their table by chart level and rank, for the stages of a login.
EARNED_MOST = 100
MAX_EARNED_MOST = 400
# An admin's change of a crew's points at most, either way, and its reason's length.
ADJUST_MOST = 1_000_000
REASON_MAX = 120
# Where a ledger row's points came from: the game's count, the server's own count by the game's table, an admin.
SOURCES = ("game", "server", "admin")


class CrewError(Worded, ValueError):
    """A crew's change the rules refuse, worded for whoever asked (errors.py)."""


def clean_name(name):
    """A crew's name as it is kept: its ends trimmed and its letters in one form (NFC), so two names that look alike
    are one name."""
    return unicodedata.normalize("NFC", (name or "").strip())


# A name's key: its ASCII letters lowered, nothing else (SQLite's NOCASE and lower(), exactly).
ASCII_LOWER = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)


def name_key(name):
    """A crew name as the crews' key compares it (crews.name_key, unique): its ASCII letters lowered and nothing else,
    as SQLite's NOCASE compares, so a name in any letter case of another's is that name; Hangul has no case, and a
    letter beyond ASCII keeps its own (É and é are two names, as NOCASE has them)."""
    return name.translate(ASCII_LOWER)


def check_name(name):
    """A crew name the game can show (the DJ name's rule, in the crew name's ten places): CrewError otherwise."""
    if not accounts.fits_game_field(name, NAME_MOST):
        raise CrewError("a crew's name is 1 to %d characters" % NAME_MOST, "error.crew.name", max=NAME_MOST)


def _whole(value, low, high):
    """`value` as a whole number from `low` to `high` (JSON's, or a form's ASCII digits), else None: the players'
    own reading of a number (players.py), so every number the site takes is read one way."""
    return players._whole(value, low, high)


class Crews:
    """The crews of the server's database."""

    def __init__(self, connection):
        self.db = connection

    # ------------------------------------------------------------------------------------------- reading

    def _log(self, who, what, crew_id, account_id=None):
        """A line of the change log, naming the crew it was made to (the admin's page of the crew lists it) and the
        player it was about, if one (the admin's page of the player lists it too)."""
        self.db.execute("INSERT INTO changes (at, who, what, account_id, crew_id) VALUES (?, ?, ?, ?, ?)",
                        (int(time.time()), who, what, account_id, crew_id))

    def by_id(self, crew_id):
        """A crew's row, or None."""
        return self.db.execute("SELECT * FROM crews WHERE id = ?", (crew_id,)).fetchone()

    def _crew(self, crew_id):
        """A crew's row, or CrewError when there is none."""
        row = self.by_id(crew_id)
        if row is None:
            raise CrewError("no crew %s" % crew_id, "error.crew.unknown", crew=crew_id)
        return row

    def of(self, account_id):
        """The crew an account is in, as one row (the crew's columns, with the account's role and when it joined), or
        None."""
        return self.db.execute(
            "SELECT c.*, m.role, m.joined_at FROM crew_members AS m JOIN crews AS c ON c.id = m.crew_id"
            " WHERE m.account_id = ?", (account_id,)).fetchone()

    def _dj(self, account_id):
        """An account's row for a crew's change, or CrewError when there is none or it is disabled (no change brings a
        banned player in: they have left what players see)."""
        row = self.db.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
        if row is None or row["disabled"]:
            raise CrewError("no DJ %s" % account_id, "error.crew.no_player", player=account_id)
        return row

    def _login(self, account_id):
        """An account's login ID for the change log (its number when the account is gone)."""
        row = self.db.execute("SELECT login_id FROM accounts WHERE id = ?", (account_id,)).fetchone()
        return row[0] if row else str(account_id)

    def held(self, crew_id):
        """How many members a crew has in all: a banned one keeps their place (an admin may enable them again)."""
        return self.db.execute("SELECT COUNT(*) FROM crew_members WHERE crew_id = ?", (crew_id,)).fetchone()[0]

    def _role(self, crew_id, account_id):
        """An account's role in a crew, or None when it is not in it."""
        row = self.db.execute("SELECT role FROM crew_members WHERE crew_id = ? AND account_id = ?",
                              (crew_id, account_id)).fetchone()
        return row[0] if row else None

    def is_leader(self, crew_id, account_id):
        """Whether an account leads a crew (what the pages show its leader)."""
        return self._role(crew_id, account_id) == LEADER

    def _check_leader(self, crew_id, leader):
        """Inside a change's transaction: CrewError unless `leader`, the account acting as the crew's leader, leads it
        (a hand-over a moment before takes the right away); None is an admin's change, which needs no role."""
        if leader is not None and not self.is_leader(crew_id, leader):
            raise CrewError("only the crew's leader may do this", "error.crew.not_leader")

    def _name_taken(self, name, but=None):
        """Whether another crew has this name in any letter case (by the names' key)."""
        row = self.db.execute("SELECT id FROM crews WHERE name_key = ?", (name_key(name),)).fetchone()
        return row is not None and row["id"] != but

    # ------------------------------------------------------------------------------------------- making and naming

    def make(self, account_id, name, who, now=None):
        """A new crew of `name` with the account as its leader (a player in no crew yet); returns its number. Its
        emblem is the basic one; the account's waiting invites go (it is in a crew now)."""
        name = clean_name(name)
        check_name(name)
        now = int(now if now is not None else time.time())
        # The checks and the writes in one transaction: two crews of one name, or one player making two at once, never
        # both pass.
        with db.immediate(self.db):
            self._dj(account_id)
            if self.of(account_id) is not None:
                raise CrewError("you are in a crew already", "error.crew.you_in_crew")
            if self._name_taken(name):
                raise CrewError("the name %s is taken" % name, "error.crew.taken", name=name)
            # The basic plate and pattern (the game's first after "no crew") until the leader picks.
            # A number no crew had: the races against a crew and its lines in the change log outlive it.
            crew_id = db.insert_new(self.db, "crews", "crew_id", {
                "name": name, "name_key": name_key(name), "plate": cards.CREW_PLATE, "pattern": cards.CREW_PATTERN,
                "members_most": MEMBERS_MOST, "created_at": now})
            self.db.execute("INSERT INTO crew_members (account_id, crew_id, role, joined_at) VALUES (?, ?, ?, ?)",
                            (account_id, crew_id, LEADER, now))
            # Invites to other crews are moot now: a player in a crew is invited by none.
            self.db.execute("DELETE FROM crew_invites WHERE account_id = ?", (account_id,))
            self._log(who, "made the crew %s" % name, crew_id, account_id)
            changed(self.db)
        return crew_id

    def rename(self, crew_id, name, who, leader=None):
        """The crew's new name: its leader's change (`leader`, checked) or an admin's (None)."""
        name = clean_name(name)
        check_name(name)
        with db.immediate(self.db):
            row = self._crew(crew_id)
            self._check_leader(crew_id, leader)
            if self._name_taken(name, but=crew_id):
                raise CrewError("the name %s is taken" % name, "error.crew.taken", name=name)
            if row["name"] == name:
                # The same name again: nothing to change or log.
                return
            # The key beside the name, always.
            self.db.execute("UPDATE crews SET name = ?, name_key = ? WHERE id = ?", (name, name_key(name), crew_id))
            self._log(who, "renamed the crew %s to %s" % (row["name"], name), crew_id)
            changed(self.db)

    def set_emblem(self, crew_id, plate, pattern, tables, who, leader=None):
        """The crew's emblem: a plate and the pattern over it, each a number the game's tables have a picture for
        (cards.check_emblem: CardError otherwise), None leaving one as it is; the leader's change or an admin's."""
        cards.check_emblem(tables, plate=plate, pattern=pattern)
        # Only the parts asked for (column names from this fixed list, values as parameters).
        fields = {k: v for k, v in (("plate", plate), ("pattern", pattern)) if v is not None}
        with db.immediate(self.db):
            row = self._crew(crew_id)
            self._check_leader(crew_id, leader)
            if all(row[k] == v for k, v in fields.items()):
                # The emblem it has already: nothing to change or log.
                return
            self.db.execute("UPDATE crews SET %s WHERE id = ?" % ", ".join("%s = ?" % k for k in fields),
                            list(fields.values()) + [crew_id])
            self._log(who, "changed the emblem of the crew %s" % row["name"], crew_id)
            changed(self.db)

    def set_most(self, crew_id, most, who):
        """How many members the crew holds (an admin's change): 1 to MEMBERS_MOST_MAX, never fewer than it has now.
        Returns the number set."""
        value = _whole(most, 1, MEMBERS_MOST_MAX)
        with db.immediate(self.db):
            row = self._crew(crew_id)
            # Counted inside the transaction: a member joining at the same moment is counted too.
            if value is None or value < self.held(crew_id):
                raise CrewError("a crew holds 1 to %d members, and not fewer than it has" % MEMBERS_MOST_MAX,
                                "error.crew.most", most=MEMBERS_MOST_MAX)
            self.db.execute("UPDATE crews SET members_most = ? WHERE id = ?", (value, crew_id))
            self._log(who, "let the crew %s hold %d members" % (row["name"], value), crew_id)
            changed(self.db)
        return value

    # ------------------------------------------------------------------------------------------- invites

    def invite(self, crew_id, account_id, by_id, who, now=None):
        """The leader (`by_id`, checked) invites a player in no crew to the crew. Refused when the crew is full or has
        PENDING_MOST invites waiting, when the player is in a crew or invited already, or declined this crew's invite
        less than DECLINED_SECONDS ago."""
        now = int(now if now is not None else time.time())
        with db.immediate(self.db):
            crew = self._crew(crew_id)
            self._check_leader(crew_id, by_id)
            target = self._dj(account_id)
            if account_id == by_id:
                raise CrewError("you cannot invite yourself", "error.crew.self")
            if self.of(account_id) is not None:
                raise CrewError("%s is in a crew already" % target["dj_name"], "error.crew.in_crew",
                                dj=target["dj_name"])
            # A full crew cannot take the player in, so it does not ask them.
            if self.held(crew_id) >= crew["members_most"]:
                raise CrewError("the crew is full (%d members)" % crew["members_most"], "error.crew.full",
                                most=crew["members_most"])
            kept = self.db.execute("SELECT at, declined_at FROM crew_invites WHERE crew_id = ? AND account_id = ?",
                                   (crew_id, account_id)).fetchone()
            # A player's no stands for a while: the crew cannot ask again at once.
            if kept is not None and kept["declined_at"] is not None and now - kept["declined_at"] < DECLINED_SECONDS:
                raise CrewError("%s declined this crew's invite less than %d days ago"
                                % (target["dj_name"], DECLINED_SECONDS // 86400), "error.crew.declined",
                                dj=target["dj_name"], days=DECLINED_SECONDS // 86400)
            # One waiting invite a player and crew.
            if kept is not None and kept["declined_at"] is None and now - kept["at"] < INVITE_SECONDS:
                raise CrewError("%s is invited already" % target["dj_name"], "error.crew.invited",
                                dj=target["dj_name"])
            pending = self.db.execute("SELECT COUNT(*) FROM crew_invites WHERE crew_id = ? AND declined_at IS NULL"
                                      " AND at > ?", (crew_id, now - INVITE_SECONDS)).fetchone()[0]
            # A crew asks a few players at a time, not the whole server.
            if pending >= PENDING_MOST:
                raise CrewError("the crew has %d invites waiting already" % PENDING_MOST, "error.crew.pending",
                                most=PENDING_MOST)
            # A new invite in place of an old one (expired, or declined long enough ago).
            # A new invite in the place of one before it (declined or past its days): each backend's upsert on the
            # pair, every other column taken anew (SQLite's INSERT OR REPLACE did it by a delete and an insert).
            self.db.execute(db.dialect_of(self.db).upsert(
                "INSERT INTO crew_invites (crew_id, account_id, invited_by, at, declined_at) VALUES (?, ?, ?, ?, NULL)",
                "crew_id, account_id", ("invited_by", "at", "declined_at")), (crew_id, account_id, by_id, now))
            self._log(who, "invited %s to the crew %s" % (target["login_id"], crew["name"]), crew_id, account_id)

    def cancel(self, crew_id, account_id, who, leader=None):
        """A waiting invite taken back: the leader's (`leader`, checked) or an admin's. CrewError when there is none."""
        with db.immediate(self.db):
            crew = self._crew(crew_id)
            self._check_leader(crew_id, leader)
            gone = self.db.execute("DELETE FROM crew_invites WHERE crew_id = ? AND account_id = ? AND declined_at IS"
                                   " NULL", (crew_id, account_id)).rowcount
            if not gone:
                raise CrewError("no invite from this crew", "error.crew.no_invite")
            self._log(who, "took back the invite of %s to the crew %s" % (self._login(account_id), crew["name"]),
                      crew_id, account_id)

    def _pending(self, where, args, now):
        """Waiting invites (neither declined nor past their days, the invited player enabled) with their crew's and
        players' names (and the invited player's card icon), and the crew's members shown, newest first."""
        return self.db.execute(
            "SELECT i.crew_id, i.account_id, i.invited_by, i.at, c.name, c.plate, c.pattern, c.members_most,"
            " a.dj_name, a.login_id, a.icon, b.dj_name AS by_name,"
            " (SELECT COUNT(*) FROM crew_members AS m JOIN accounts AS x ON x.id = m.account_id"
            "  WHERE m.crew_id = c.id AND x.disabled = 0) AS members"
            " FROM crew_invites AS i JOIN crews AS c ON c.id = i.crew_id JOIN accounts AS a ON a.id = i.account_id"
            " LEFT JOIN accounts AS b ON b.id = i.invited_by"
            " WHERE i.declined_at IS NULL AND i.at > ? AND a.disabled = 0 AND %s ORDER BY i.at DESC, i.crew_id" % where,
            [now - INVITE_SECONDS] + list(args)).fetchall()

    def invites_of(self, account_id, now=None):
        """A player's waiting invites, newest first."""
        return self._pending("i.account_id = ?", (account_id,), int(now if now is not None else time.time()))

    def invites_to(self, crew_id, now=None):
        """A crew's waiting invites, newest first."""
        return self._pending("i.crew_id = ?", (crew_id,), int(now if now is not None else time.time()))

    def invite_of(self, crew_id, account_id, now=None):
        """A player's waiting invite to one crew, or None."""
        found = self._pending("i.crew_id = ? AND i.account_id = ?", (crew_id, account_id),
                              int(now if now is not None else time.time()))
        return found[0] if found else None

    def declined_lately(self, crew_id, account_id, now=None):
        """Whether a player declined this crew's invite less than DECLINED_SECONDS ago (it cannot invite them yet)."""
        now = int(now if now is not None else time.time())
        row = self.db.execute("SELECT declined_at FROM crew_invites WHERE crew_id = ? AND account_id = ?",
                              (crew_id, account_id)).fetchone()
        return row is not None and row[0] is not None and now - row[0] < DECLINED_SECONDS

    def join(self, crew_id, account_id, who, now=None):
        """A player joins a crew on its waiting invite: in no crew, the crew not full. Their other invites go."""
        now = int(now if now is not None else time.time())
        with db.immediate(self.db):
            crew = self._crew(crew_id)
            dj = self._dj(account_id)
            invite = self.db.execute("SELECT at, declined_at FROM crew_invites WHERE crew_id = ? AND account_id = ?",
                                     (crew_id, account_id)).fetchone()
            # Only a waiting invite opens the crew: none, a declined one or one past its days does not.
            if invite is None or invite["declined_at"] is not None or now - invite["at"] >= INVITE_SECONDS:
                raise CrewError("no invite from this crew", "error.crew.no_invite")
            if self.of(account_id) is not None:
                raise CrewError("you are in a crew already", "error.crew.you_in_crew")
            # Counted inside the transaction: of two players taking the last place at once, one gets it.
            if self.held(crew_id) >= crew["members_most"]:
                raise CrewError("the crew is full (%d members)" % crew["members_most"], "error.crew.full",
                                most=crew["members_most"])
            self.db.execute("INSERT INTO crew_members (account_id, crew_id, role, joined_at) VALUES (?, ?, ?, ?)",
                            (account_id, crew_id, MEMBER, now))
            # Every invite of the player goes: it is in a crew now.
            self.db.execute("DELETE FROM crew_invites WHERE account_id = ?", (account_id,))
            self._log(who, "%s joined the crew %s" % (dj["login_id"], crew["name"]), crew_id, account_id)
            changed(self.db)

    def decline(self, crew_id, account_id, who, now=None):
        """A player declines a crew's waiting invite: kept as declined, so the crew does not invite them again for
        DECLINED_SECONDS."""
        now = int(now if now is not None else time.time())
        with db.immediate(self.db):
            crew = self._crew(crew_id)
            # Only a waiting invite can be declined; the moment stays on its row for the crew's next try.
            done = self.db.execute("UPDATE crew_invites SET declined_at = ? WHERE crew_id = ? AND account_id = ?"
                                   " AND declined_at IS NULL AND at > ?",
                                   (now, crew_id, account_id, now - INVITE_SECONDS)).rowcount
            if not done:
                raise CrewError("no invite from this crew", "error.crew.no_invite")
            self._log(who, "%s declined the invite of the crew %s" % (self._login(account_id), crew["name"]),
                      crew_id, account_id)

    # ------------------------------------------------------------------------------------------- members

    def leave(self, account_id, who, crew_id=None):
        """A member leaves their crew; their points stay with it. The leader hands the crew over first (or, alone,
        disbands it). `crew_id`: the crew the page asking was about (a crew's page), refused when the player is in
        another one by now (left and joined another since the page was made); None: whichever it is (the API's call
        names none). Returns the crew's number."""
        with db.immediate(self.db):
            mine = self.of(account_id)
            if mine is None:
                raise CrewError("you are not in a crew", "error.crew.no_crew")
            # Read inside the transaction: the crew left is the one asked about, never another the player joined since.
            if crew_id is not None and mine["id"] != crew_id:
                raise CrewError("you are not in this crew", "error.crew.not_in")
            # No crew is left without a leader.
            if mine["role"] == LEADER:
                raise CrewError("the leader hands the crew over before leaving", "error.crew.leader_leaves")
            self.db.execute("DELETE FROM crew_members WHERE account_id = ?", (account_id,))
            self._log(who, "%s left the crew %s" % (self._login(account_id), mine["name"]), mine["id"], account_id)
            changed(self.db)
        return mine["id"]

    def remove(self, crew_id, account_id, who, leader=None):
        """A member taken out of the crew: the leader's change (`leader`, checked) or an admin's; their points stay
        with it. Never the leader."""
        with db.immediate(self.db):
            crew = self._crew(crew_id)
            self._check_leader(crew_id, leader)
            role = self._role(crew_id, account_id)
            if role is None:
                raise CrewError("player %s is not a member of this crew" % account_id, "error.crew.not_member",
                                player=account_id)
            # The leader hands the crew over first, as they would to leave it.
            if role == LEADER:
                raise CrewError("the leader cannot be removed", "error.crew.leader_removed")
            self.db.execute("DELETE FROM crew_members WHERE account_id = ?", (account_id,))
            self._log(who, "took %s out of the crew %s" % (self._login(account_id), crew["name"]), crew_id, account_id)
            changed(self.db)

    def hand_over(self, crew_id, account_id, who, leader=None):
        """A member becomes the crew's leader: the leader's change (`leader`, checked) or an admin's; the leader before
        stays a member."""
        with db.immediate(self.db):
            crew = self._crew(crew_id)
            self._check_leader(crew_id, leader)
            if self._role(crew_id, account_id) != MEMBER:
                raise CrewError("player %s is not a member of this crew" % account_id, "error.crew.not_member",
                                player=account_id)
            # The old leader first: the index allows one leader a crew, not two for a moment.
            self.db.execute("UPDATE crew_members SET role = ? WHERE crew_id = ? AND role = ?",
                            (MEMBER, crew_id, LEADER))
            self.db.execute("UPDATE crew_members SET role = ? WHERE crew_id = ? AND account_id = ?",
                            (LEADER, crew_id, account_id))
            self._log(who, "made %s the leader of the crew %s" % (self._login(account_id), crew["name"]), crew_id,
                      account_id)
            changed(self.db)

    def disband(self, crew_id, who, leader=None):
        """The crew gone with its members, invites and points (as the service had it): the leader's change (`leader`,
        checked) or an admin's. Its lines in the change log stay, naming it. Returns its name."""
        with db.immediate(self.db):
            crew = self._crew(crew_id)
            self._check_leader(crew_id, leader)
            # Logged first: the line keeps the crew's number, which its admin page's history no longer finds, but the
            # whole log does.
            self._log(who, "disbanded the crew %s" % crew["name"], crew_id)
            # Its members, invites and points go with it (ON DELETE CASCADE).
            self.db.execute("DELETE FROM crews WHERE id = ?", (crew_id,))
            changed(self.db)
        return crew["name"]

    def on_account_deleted(self, account_id, who):
        """An account about to be deleted: when it leads a crew, its longest member leads it from now on (an enabled one
        first), or the crew goes when it has no other member. Inside the deletion's own transaction."""
        mine = self.of(account_id)
        if mine is None or mine["role"] != LEADER:
            # A member's row goes with the account (ON DELETE CASCADE); its points stay with the crew.
            return
        heir = self.db.execute("SELECT m.account_id FROM crew_members AS m JOIN accounts AS a ON a.id = m.account_id"
                               " WHERE m.crew_id = ? AND m.account_id != ? ORDER BY a.disabled, m.joined_at,"
                               " m.account_id LIMIT 1", (mine["id"], account_id)).fetchone()
        if heir is None:
            # The last member: the crew goes with them (its invites and points with it).
            self._log(who, "disbanded the crew %s" % mine["name"], mine["id"])
            self.db.execute("DELETE FROM crews WHERE id = ?", (mine["id"],))
        else:
            # The leader first steps down (one leader a crew), then the heir leads.
            self.db.execute("UPDATE crew_members SET role = ? WHERE account_id = ?", (MEMBER, account_id))
            self.db.execute("UPDATE crew_members SET role = ? WHERE account_id = ?", (LEADER, heir[0]))
            self._log(who, "made %s the leader of the crew %s" % (self._login(heir[0]), mine["name"]), mine["id"],
                      heir[0])
        changed(self.db)

    # ------------------------------------------------------------------------------------------- points

    def credit(self, account_id, points, source, session_id=None, max_points=0, now=None):
        """Crew points a member earned (the game server's: the game's count, or its own by the game's table), credited
        to the crew they are in now, inside the caller's transaction; returns the crew's number, or None when they are
        in none. Not in the change log: the plays are their record."""
        if source not in SOURCES[:2]:
            raise ValueError("source is one of %s" % ", ".join(SOURCES[:2]))
        mine = self.of(account_id)
        if mine is None or (points <= 0 and max_points <= 0):
            return None
        self.db.execute("INSERT INTO crew_points (crew_id, account_id, session_id, points, max_points, source, at)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (mine["id"], account_id, session_id, points, max_points, source,
                         int(now if now is not None else time.time())))
        return mine["id"]

    def add_points(self, crew_id, amount, reason, who, now=None):
        """An admin's change of a crew's points (below 0 takes them), with a reason; a crew's points never go below 0.
        Returns its points after it."""
        value = _whole(amount, -ADJUST_MOST, ADJUST_MOST)
        reason = (reason or "").strip()
        # One line a person reads in the ledger and the change log.
        if not reason or len(reason) > REASON_MAX or not reason.isprintable():
            raise CrewError("a reason is 1 to %d characters on one line" % REASON_MAX, "error.crew.reason",
                            max=REASON_MAX)
        with db.immediate(self.db):
            crew = self._crew(crew_id)
            # The crew's points read inside the transaction: two takings at once cannot both pass 0.
            total = self.points(crew_id)
            if value is None or value == 0 or total + value < 0:
                raise CrewError("a change of crew points is a whole number from -%d to %d, not 0, and leaves the crew"
                                " at 0 or more" % (ADJUST_MOST, ADJUST_MOST), "error.crew.points", most=ADJUST_MOST)
            self.db.execute("INSERT INTO crew_points (crew_id, account_id, session_id, points, max_points, source,"
                            " note, at) VALUES (?, NULL, NULL, ?, 0, 'admin', ?, ?)",
                            (crew_id, value, reason, int(now if now is not None else time.time())))
            if value > 0:
                self._log(who, "gave %d crew points to the crew %s: %s" % (value, crew["name"], reason), crew_id)
            else:
                self._log(who, "took %d crew points from the crew %s: %s" % (-value, crew["name"], reason), crew_id)
        return total + value

    def points(self, crew_id, since=None, until=None):
        """A crew's points: every row's, or a stretch's (from `since` to before `until`), never below 0 (an admin's
        taking stays in the ledger when a reset later takes the plays' points)."""
        if since is None:
            # Never below 0: the larger of the sum and 0 in each backend's words (greatest: SQLite's scalar MAX).
            return self.db.execute("SELECT %s FROM crew_points WHERE crew_id = ?"
                                   % db.dialect_of(self.db).greatest("COALESCE(SUM(points), 0)", "0"),
                                   (crew_id,)).fetchone()[0]
        return self.db.execute("SELECT %s FROM crew_points WHERE crew_id = ? AND at >= ? AND at < ?"
                               % db.dialect_of(self.db).greatest("COALESCE(SUM(points), 0)", "0"),
                               (crew_id, since, until)).fetchone()[0]

    def places(self, since):
        """{crew: (its place by all its points, its place by the points it had before `since`)}, 1 the first, equal
        points sharing the better place; a place is 0 for a crew without points then (shown as no place in the game)."""
        rows = self.db.execute("SELECT crew_id, SUM(points), SUM(CASE WHEN at < ? THEN points ELSE 0 END) FROM crew_points"
                               " GROUP BY crew_id", (since,)).fetchall()
        found = {}
        for which in (1, 2):
            place, last = 0, None
            for i, (crew, points) in enumerate(sorted(((r[0], int(r[which] or 0)) for r in rows), key=lambda r: -r[1])):
                if points != last:
                    place, last = i + 1, points
                found.setdefault(crew, []).append(place if points > 0 else 0)
        return {crew: tuple(both) for crew, both in found.items()}

    def shown(self, account_id, places):
        """A player's crew as a card login shows it in the game: its number, name, emblem's plate and pattern, points
        and places (`places`, as places() gives them); None in none."""
        mine = self.of(account_id)
        if mine is None:
            return None
        place, before = places.get(mine["id"], (0, 0))
        return {"id": mine["id"], "name": mine["name"], "plate": mine["plate"], "pattern": mine["pattern"],
                "points": int(self.points(mine["id"])), "place": place, "before": before}

    def newest_point(self):
        """The ledger's newest row's number (0 before any): what the crews' kept lists are made from, beside the count
        of changes (web/cache.py)."""
        return self.db.execute("SELECT COALESCE(MAX(id), 0) FROM crew_points").fetchone()[0]

    def ledger(self, crew_id, limit=50, offset=0):
        """A crew's point rows, newest first, `limit` of them after the newest `offset` (the admin's page shows them a
        page at a time): when, whose (None: an admin's, or a deleted player's), how many, the crew MAX points the game
        counted, from where, why."""
        return self.db.execute(
            "SELECT p.at, p.account_id, a.dj_name, a.login_id, p.points, p.max_points, p.source, p.note"
            " FROM crew_points AS p LEFT JOIN accounts AS a ON a.id = p.account_id WHERE p.crew_id = ?"
            " ORDER BY p.at DESC, p.id DESC LIMIT ? OFFSET ?", (crew_id, int(limit), int(offset))).fetchall()

    def ledger_count(self, crew_id):
        """How many point rows a crew's ledger holds (its pages' count)."""
        return self.db.execute("SELECT COUNT(*) FROM crew_points WHERE crew_id = ?", (crew_id,)).fetchone()[0]

    # ------------------------------------------------------------------------------------------- the lists

    def ranking(self, since=None, until=None):
        """Every crew by its points, highest first (equal points: the older crew first, sharing the place), each with
        its members shown (enabled ones) and its place: by every row, or by a stretch's (from `since` to before
        `until`: this week's), a crew without points in it left out."""
        if since is None:
            # Every crew, one without points at 0 (its points never shown below 0).
            rows = self.db.execute(
                "SELECT c.id AS crew, c.name, c.plate, c.pattern, c.members_most, c.created_at,"
                " %s AS points FROM crews AS c"
                " LEFT JOIN (SELECT crew_id, SUM(points) AS points FROM crew_points GROUP BY crew_id) AS p"
                " ON p.crew_id = c.id ORDER BY points DESC, c.id"
                # Never below 0 (greatest: SQLite's scalar MAX).
                % db.dialect_of(self.db).greatest("COALESCE(p.points, 0)", "0")).fetchall()
        else:
            # The crews that earned points in the stretch, by the index on (time, crew, points).
            rows = self.db.execute(
                "SELECT c.id AS crew, c.name, c.plate, c.pattern, c.members_most, c.created_at, p.points"
                " FROM crews AS c JOIN (SELECT crew_id, SUM(points) AS points FROM crew_points WHERE at >= ? AND at < ?"
                " GROUP BY crew_id) AS p ON p.crew_id = c.id WHERE p.points > 0 ORDER BY p.points DESC, c.id",
                (since, until)).fetchall()
        # Members as players see them: a banned one has left what players see.
        members = dict(self.db.execute(
            "SELECT m.crew_id, COUNT(*) FROM crew_members AS m JOIN accounts AS a ON a.id = m.account_id"
            " WHERE a.disabled = 0 GROUP BY m.crew_id").fetchall())
        out, place, last = [], 0, None
        for i, row in enumerate(rows):
            # Equal points share the place of the first of them.
            if row["points"] != last:
                place, last = i + 1, row["points"]
            out.append(dict(row, place=place, members=members.get(row["crew"], 0)))
        return out

    def every(self, since, until):
        """Every crew by name for the admin's list: its leader (number, DJ name, login ID), members (every one, a banned
        one too), most, points in all and in the stretch (this week's), when it was made."""
        week = dict(self.db.execute("SELECT crew_id, SUM(points) FROM crew_points WHERE at >= ? AND at < ?"
                                    " GROUP BY crew_id", (since, until)).fetchall())
        total = dict(self.db.execute("SELECT crew_id, SUM(points) FROM crew_points GROUP BY crew_id").fetchall())
        rows = self.db.execute(
            "SELECT c.id AS crew, c.name, c.plate, c.pattern, c.members_most, c.created_at,"
            " (SELECT COUNT(*) FROM crew_members AS m WHERE m.crew_id = c.id) AS members,"
            " l.account_id AS leader, a.dj_name AS leader_name, a.login_id AS leader_login"
            " FROM crews AS c LEFT JOIN crew_members AS l ON l.crew_id = c.id AND l.role = ?"
            " LEFT JOIN accounts AS a ON a.id = l.account_id ORDER BY c.name_key, c.id",
            (LEADER,)).fetchall()
        # Points never shown below 0, as everywhere.
        return [dict(row, points=max(total.get(row["crew"], 0), 0), week=max(week.get(row["crew"], 0), 0))
                for row in rows]

    def members(self, crew_id, everyone=False):
        """A crew's members with their points for it, by those points (the leader first among equals, then the longest
        member), each with their account's columns for their card; a banned one only for an admin (`everyone`)."""
        return self.db.execute(
            # Each member's points from the index that holds them (crew_points_by_member): a member's thousand rows are read
            # in a fraction of a millisecond, where the crew's rows grouped were each looked up in the table.
            "SELECT a.*, m.role, m.joined_at, (SELECT COALESCE(SUM(p.points), 0) FROM crew_points AS p"
            " WHERE p.account_id = a.id AND p.crew_id = ?) AS crew_points FROM crew_members AS m"
            " JOIN accounts AS a ON a.id = m.account_id"
            " WHERE m.crew_id = ? AND (? OR a.disabled = 0)"
            " ORDER BY crew_points DESC, m.role = 'leader' DESC, m.joined_at, a.id",
            (crew_id, crew_id, int(bool(everyone)))).fetchall()

    def history(self, crew_id, limit=50):
        """The newest lines of the change log made to a crew (at, who, what), newest first."""
        return self.db.execute("SELECT at, who, what FROM changes WHERE crew_id = ? ORDER BY id DESC LIMIT ?",
                               (crew_id, int(limit))).fetchall()


def forget_earned(connection, account_id=None):
    """The crew points the plays earned (the game's count and the server's), of one player or of everyone, taken with
    those plays inside the caller's transaction (records.reset): an admin's changes stay."""
    if account_id is None:
        connection.execute("DELETE FROM crew_points WHERE source != 'admin'")
    else:
        connection.execute("DELETE FROM crew_points WHERE source != 'admin' AND account_id = ?", (account_id,))
