"""Signing a person in through an outside provider, at any door (the players' site, the admin site, the launcher and
the API): what the provider says of the person, made into this server's account (DESIGN 4 and 5).

through() takes who a provider says the person is (an OpenID Connect provider's answer or a directory's person, as
Who) and finds their account: by the link of (provider, subject) alone; else an admin's invitation the person brought
links the account it names, or makes a new one; else the provider's provisioning decides (off: refused; invitation:
refused without one; first: a first sign-in; held: a first sign-in whose account waits for an admin). A first sign-in
comes back as Pending (the page shows the ID and DJ name made for the person, which they may change) and finish_first()
makes the account and its link in one write; where no page can be shown (the launcher's form, the API) it is made at
once with the ID made.

by_password() is the form's directory part, after the account's own password did not match (the site's door checks
that first, as it always has): the typed name is tried as the openDMT3 ID of an account linked to a directory, then
as a directory name a link holds, then in each directory that makes accounts, until one bind goes through; each try
checks one secret against its own owner. A directory person's wrong passwords are counted (Guesses): past a few in
half an hour the directory is not asked for that name, so guesses sent here never lock a person out there.

Nothing here holds a write transaction while a provider is asked: the provider answers first, then the account is
read and written in one short transaction (db.immediate) with nothing caught inside it.
"""

import collections
import time

from opendmt3.core.errors import Worded
from opendmt3.server import db
from opendmt3.server.services import accounts as acc
from opendmt3.server.services import limits
from opendmt3.server.services.identities import Identities, made_dj_name, made_id, name_key
from opendmt3.server.services.invitations import Invitations
from opendmt3.server.services.reach import Unreachable

# A directory person's wrong passwords through this server: at most this many in this many seconds, then the directory
# is not asked for that name until the oldest leaves the window (Active Directory locks after its own count, 5 to 10
# in most domains).
GUESSES, GUESS_WINDOW = 3, 1800
# Directory names with recent wrong passwords kept in memory at most (the oldest go first).
GUESS_NAMES = 10_000

# Who a provider says the person is: their subject there, the name a directory's form takes (or the provider's user
# name), their DN (a directory's), their groups, whether they may sign in and are an admin by the provider's groups, the
# values their ID and DJ name are made from, a new refresh token (sealed by the caller) and the provider's session id.
Who = collections.namedtuple("Who", "subject name dn groups allowed admin id_source dj_source refresh sid")
# A first sign-in waiting for the person's choice of ID and DJ name: the provider's key, the Who, the ID and DJ name
# made for them, and the invitation they brought (its id, or None).
Pending = collections.namedtuple("Pending", "provider_key who login_id dj_name invitation")
# What a sign-in came to: the account's row (signed in), or Pending (a first sign-in to finish), never both.
Outcome = collections.namedtuple("Outcome", "account pending")


class SignInRefused(Worded, Exception):
    """A sign-in through a provider that does not go through, worded for the person (errors.py). `reason`: "outside"
    (in none of the groups this server takes), "invitation" (the provider makes accounts by invitation alone),
    "closed" (the provider makes no accounts here), "held" (waiting for an admin), "disabled" (the account is disabled
    here), "provider" (the provider has the person disabled), "door" (the provider does not serve this door)."""

    def __init__(self, message, key, reason, **params):
        super().__init__(message, key, **params)
        self.reason = reason


def who_from_oidc(configured, signed_in):
    """A Who from an OpenID Connect provider's SignedIn, with the provider's groups read against its policy."""
    policy, claims = configured.policy, signed_in.claims
    groups = list(signed_in.groups or ())
    required, admins = policy["required"], policy["admins"]
    allowed = not required or any(g in groups for g in required)
    admin = any(g in groups for g in admins)
    name = claims.get("preferred_username") if isinstance(claims.get("preferred_username"), str) else None
    return Who(signed_in.subject, name, None, groups, allowed, admin, _text(claims.get(policy["id_from"])),
               _text(claims.get(policy["dj_from"])), signed_in.refresh_token, signed_in.sid)


def who_from_directory(configured, person):
    """A Who from a directory's Person (its groups read by the directory against the same policy)."""
    names = configured.client.settings.names if configured.client is not None else ()
    name = next((person.names[n] for n in names if person.names.get(n)), None)
    return Who(person.stable, name, person.dn, list(person.groups), person.allowed, person.admin, person.id_from,
               person.dj_from, None, None)


def _text(value):
    return value if isinstance(value, str) else None


def through(connection, configured, who, door, invitation=None, page=True, now=None):
    """The account `who` signs in to through the provider `configured` at `door` ("site", "admin", "launcher"):
    Outcome(account, None), or Outcome(None, Pending) for a first sign-in to finish on a page (page=False makes the
    account at once). `invitation`: an Invitation the person brought (Invitations.check made sure it works).
    SignInRefused when it does not go through."""
    key = configured.key
    if not configured.enabled or not configured.doors.get(door):
        raise SignInRefused("%s does not sign people in here" % configured.name, "error.signin.door", "door",
                            provider=configured.name)
    if not who.allowed:
        raise SignInRefused("%s has you in none of the groups this server takes" % configured.name,
                            "error.signin.outside", "outside", provider=configured.name)
    identities = Identities(connection)
    found = identities.find(key, who.subject)
    if found is not None:
        return Outcome(_signed_in(connection, configured, who, found, now), None)
    if invitation is not None and invitation.provider_key in (None, key):
        if invitation.account_id is not None:
            return Outcome(_link_invited(connection, configured, who, invitation, now), None)
        return _first(connection, configured, who, invitation.id, page, now)
    provisioning = configured.policy["provisioning"]
    if provisioning == "invitation":
        raise SignInRefused("this server takes people from %s by invitation" % configured.name,
                            "error.signin.invitation", "invitation", provider=configured.name)
    if provisioning not in ("first", "held"):
        raise SignInRefused("%s makes no accounts on this server" % configured.name, "error.signin.closed", "closed",
                            provider=configured.name)
    return _first(connection, configured, who, None, page, now)


def _signed_in(connection, configured, who, identity, now):
    """A linked person signed in: a block their provider set lifts, their admin right follows its groups, the link's
    name, DN and refresh token are brought up to date; an account disabled here otherwise stays out."""
    identities = Identities(connection)
    identities.lift(identity.account_id, configured.key)
    account = connection.execute("SELECT * FROM accounts WHERE id = ?", (identity.account_id,)).fetchone()
    if account["held"]:
        # Made by a first sign-in that waits for an admin, who has not let the person in yet.
        raise SignInRefused("an admin of this server lets you in first", "error.signin.held", "held")
    if account["disabled"]:
        # Disabled or banned here: a ban's own reason goes with the refusal, for the door to say to its person as it
        # says a local account's.
        refused = SignInRefused("this account is disabled on this server", "error.signin.disabled", "disabled")
        refused.ban_reason = account["ban_reason"]
        raise refused
    identities.apply_rights(identity.account_id, configured.key, who.admin)
    identities.signed_in(identity, name=who.name, dn=who.dn, refresh=who.refresh, now=now)
    return connection.execute("SELECT * FROM accounts WHERE id = ?", (identity.account_id,)).fetchone()


def _link_invited(connection, configured, who, invitation, now):
    """An invitation for an existing account: its link to the person, and the invitation used, in one write."""
    identities = Identities(connection)
    with db.immediate(connection):
        account = connection.execute("SELECT * FROM accounts WHERE id = ?", (invitation.account_id,)).fetchone()
        if account is None:
            raise SignInRefused("the invitation is for an account that is gone", "error.signin.gone", "closed")
        made = identities.link(account["id"], configured.key, who.subject, name=who.name, dn=who.dn,
                               linked_by="invitation %s" % invitation.id, refresh=who.refresh, now=now)
        if not Invitations(connection).use(invitation.id, made.id, now=now):
            # Used by another sign-in a moment ago: this one is not made (the transaction keeps nothing of it).
            raise SignInRefused("the invitation has been used", "error.signin.used", "invitation")
    identities.apply_rights(account["id"], configured.key, who.admin)
    return connection.execute("SELECT * FROM accounts WHERE id = ?", (account["id"],)).fetchone()


def _first(connection, configured, who, invitation_id, page, now):
    """A first sign-in: the ID and DJ name made for the person; Pending for the page, or the account made at once."""
    accounts = acc.Accounts(connection)
    login_id = made_id(lambda candidate: accounts.by_login(candidate) is not None, who.id_source or who.name)
    pending = Pending(configured.key, who, login_id, made_dj_name(who.dj_source or who.name, login_id), invitation_id)
    if page:
        return Outcome(None, pending)
    return Outcome(finish_first(connection, configured, pending, pending.login_id, pending.dj_name, now=now), None)


def finish_first(connection, configured, pending, login_id, dj_name, now=None):
    """The person's account, made with the ID and DJ name they chose (or the ones made), and its link, in one write:
    the home provider set, the admin right from the provider's groups when its policy names admin groups, held for an
    admin when its provisioning says so. AccountError for an ID or a DJ name the rules refuse (taken meanwhile among
    them); SignInRefused when the person was linked meanwhile or the invitation used."""
    who = pending.who
    held = configured.policy["provisioning"] == "held" and pending.invitation is None
    admin_from = configured.key if configured.policy["admins"] else None
    identities = Identities(connection)
    with db.immediate(connection):
        if identities.find(configured.key, who.subject) is not None:
            raise SignInRefused("you have an account on this server already", "error.signin.linked", "closed")
        row = acc.Accounts(connection).create_outside(login_id.strip().upper(), dj_name.strip(), configured.key,
                                                      is_admin=bool(admin_from) and who.admin, admin_from=admin_from,
                                                      held=held, who="first sign-in through %s" % configured.key)
        made = identities.link(row["id"], configured.key, who.subject, name=who.name, dn=who.dn,
                               linked_by=("invitation %s" % pending.invitation) if pending.invitation else
                               "first sign-in", refresh=who.refresh, now=now)
        if pending.invitation is not None and not Invitations(connection).use(pending.invitation, made.id, now=now):
            raise SignInRefused("the invitation has been used", "error.signin.used", "invitation")
    if held:
        raise SignInRefused("an admin of this server lets you in first", "error.signin.held", "held")
    return connection.execute("SELECT * FROM accounts WHERE id = ?", (row["id"],)).fetchone()


# ---------------------------------------------------------------------------------------------- the form's directories

class Guesses:
    """Wrong passwords for one directory person through this server, by (provider, name): at most GUESSES in
    GUESS_WINDOW seconds, after which their directory is not asked for that name until the oldest leaves the window."""

    def __init__(self, most=GUESSES, window=GUESS_WINDOW, clock=time.time):
        self.most = most
        self._recent = limits.Recent(window, lambda: GUESS_NAMES, clock=clock)

    def allowed(self, provider_key, name):
        return self._recent.count((provider_key, name_key(name))) < self.most

    def wrong(self, provider_key, name):
        self._recent.add((provider_key, name_key(name)))


# What the form's directory part came to: the account (signed in), Pending (a directory person's first sign-in), or
# neither with why ("wrong": one answer for every failure; "unreachable": no directory could be asked).
Tried = collections.namedtuple("Tried", "account pending why")


def by_password(connection, providers, typed, password, door, guesses, now=None):
    """The form's directory part (see the module's words): Tried. `providers`: the server's Configured providers
    (services/providers.load), of which the directories that serve `door` are tried, in their order."""
    directories = [p for p in providers if p.kind == "ldap" and p.client is not None and p.enabled and
                   p.doors.get(door)]
    if not directories or not password:
        return Tried(None, None, "wrong")
    by_key = {p.key: p for p in directories}
    identities = Identities(connection)
    tries = []
    account = acc.Accounts(connection).by_login((typed or "").strip())
    if account is not None:
        # The ID of an account linked to a directory: each of its directory links, by the stable ID.
        tries += [(i, i.name) for i in identities.of_account(account["id"]) if i.provider_key in by_key]
    # A directory name a link holds (another account's link may answer to the same name).
    tries += [(i, i.name) for i in identities.by_name(typed) if i.provider_key in by_key and (i, i.name) not in tries]
    unreachable, outside, not_now = False, None, None
    for identity, name in tries:
        configured = by_key[identity.provider_key]
        if not guesses.allowed(configured.key, name or typed):
            continue
        person, why, detail = _bind(configured, lambda c=configured, i=identity: c.client.authenticate_stable(
            i.subject, password))
        if person is None:
            unreachable = unreachable or why == "unreachable"
            if why == "wrong":
                guesses.wrong(configured.key, name or typed)
            elif why == "provider":
                # The right password of a person the directory has disabled: their standing ends here too, and they
                # are told why (a new password asked first, locked for now, turned off there).
                Identities(connection).block(identity.account_id, configured.key, "disabled in the directory")
                not_now = not_now or _not_now(configured, detail)
            elif why == "outside":
                # The right password of a person taken out of every group the server takes: blocked as the standing
                # check blocks them, and told so (they proved who they are).
                Identities(connection).block(identity.account_id, configured.key,
                                             "in none of the groups this server takes")
                outside = outside or configured
            continue
        who = who_from_directory(configured, person)
        return Tried(_signed_in(connection, configured, who, identity, now), None, None)
    # A person of a directory that makes accounts, not linked yet.
    for configured in directories:
        if configured.policy["provisioning"] not in ("first", "held") or not guesses.allowed(configured.key, typed):
            continue
        person, why, detail = _bind(configured, lambda c=configured: c.client.authenticate(typed, password))
        if person is None:
            unreachable = unreachable or why == "unreachable"
            if why == "wrong":
                guesses.wrong(configured.key, typed)
            elif why == "outside":
                outside = outside or configured
            elif why == "provider":
                # A new person with the right password their directory does not let in now (a first password to
                # change, most often): told so, never "wrong".
                not_now = not_now or _not_now(configured, detail)
            continue
        who = who_from_directory(configured, person)
        found = identities.find(configured.key, who.subject)
        if found is not None:
            # Linked after all (under another name than the one typed): that account.
            return Tried(_signed_in(connection, configured, who, found, now), None, None)
        outcome = through(connection, configured, who, door, page=False, now=now)
        return Tried(outcome.account, outcome.pending, None)
    if not_now is not None:
        raise not_now
    if outside is not None:
        raise SignInRefused("%s has you in none of the groups this server takes" % outside.name,
                            "error.signin.outside", "outside", provider=outside.name)
    return Tried(None, None, "unreachable" if unreachable else "wrong")


# What a directory's "not now" (the right password, the account not usable there now: services/directory.NOT_NOW) is
# said as to the person: a new password asked first, locked for a while, or turned off there.
NOT_NOW_WORDS = {"must change password": "password", "password expired": "password", "locked out": "locked"}


def _bind(configured, attempt):
    """(Person, None, None), or (None, why, detail): "wrong" (no such person, several, a wrong password: the one
    answer), "provider" (the right password of a person the directory does not let in now: `detail` its reason),
    "outside" (the right password of a person in none of the groups the server takes), "unreachable"."""
    from opendmt3.server.services.directory import DirectoryError
    try:
        return attempt(), None, None
    except DirectoryError as e:
        return None, {"disabled": "provider", "outside": "outside"}.get(e.reason, "wrong"), e.detail
    except Unreachable:
        return None, "unreachable", None


def _not_now(configured, detail):
    """The refusal of a person who gave the right password to a directory that does not let them in now: told in
    plain words what to do (Windows' own sign-in says it after the right password too), the directory's own reason
    kept beside the words for the log (`detail`)."""
    kind, name = NOT_NOW_WORDS.get(detail or "", "not_now"), configured.name
    # One sentence a kind, each its own words' English (errors.py: a test holds every raise site to them).
    if kind == "password":
        refused = SignInRefused("%s asks you for a new password first: change it there, then sign in here" % name,
                                "error.signin.directory.password", "provider", provider=name)
    elif kind == "locked":
        refused = SignInRefused("%s has your account locked for now: try again later" % name,
                                "error.signin.directory.locked", "provider", provider=name)
    else:
        refused = SignInRefused("%s does not let your account sign in now: ask its admin" % name,
                                "error.signin.directory.not_now", "provider", provider=name)
    refused.detail = detail or "disabled"
    return refused
