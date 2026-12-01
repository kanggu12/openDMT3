"""Signing in through an LDAP directory: Active Directory, Samba as a domain controller, OpenLDAP, 389 Directory Server,
FreeIPA.

A sign-in searches for the person with the server's own account (the service account, or an anonymous search where the
directory allows one), then binds as the one entry it found with the password the person typed: the directory alone
checks the password, and the DN is always the one the search gave, never one made from the typed name (a Samba DC
names its people by their display name, so a made-up DN fails like a wrong password). Every value put into a filter
is escaped, a referral is never followed (it could carry the person's password to another server), an empty password
is never sent (an empty simple bind is an unauthenticated one, which some servers answer with success), a person's
bind is always a simple bind with their password. TLS is every outgoing connection's (db/tls.py): LDAPS on an ldaps://
address, StartTLS on an ldap:// one, nothing on an ldap:// one with TLS off; in verify mode the directory's certificate
is checked against the system's authorities, the server's trusted ones and the provider's own file, with its name; a
client certificate goes to a directory that asks for one. A failure says which in words (tls.explain()).

The person's groups come by Active Directory's chain rule (LDAP_MATCHING_RULE_IN_CHAIN: every group through nesting),
by `memberOf`, or from the groups that list them; the settings' required groups decide whether they may sign in and the
admin groups whether they are an admin. A person is known by a stable ID (`objectGUID`, `entryUUID`, ...), which the
standing check finds them by, in batches, with each group's members read once.

Nothing here knows about pages or the database. The directory is reached through a Gate and a Breaker (reach.py), on
pooled connections: the service account's for searches, and others for the people's binds, never mixed.
"""

import collections
import datetime
import re
import ssl
import threading
import time
import uuid

import ldap3
from ldap3.core import exceptions as ldap_errors
from ldap3.utils.conv import escape_bytes, escape_filter_chars
from ldap3.utils.dn import parse_dn

from opendmt3.server.db import tls as tlsmod
from opendmt3.server.services.reach import REACH, Breaker, Gate, Unreachable, explain, mark_client

# Active Directory's rule that follows nested groups (LDAP_MATCHING_RULE_IN_CHAIN), which Samba has too.
CHAIN = "1.2.840.113556.1.4.1941"
# userAccountControl's "account disabled" bit (ACCOUNTDISABLE).
ACCOUNT_DISABLED = 2
# accountExpires is counted in 100 ns steps from 1601-01-01; 0 and the largest value both mean "never".
WINDOWS_EPOCH = datetime.datetime(1601, 1, 1, tzinfo=datetime.timezone.utc)
NEVER = (0, 0x7FFFFFFFFFFFFFFF)
# Active Directory's reason inside an invalidCredentials answer ("... data 52e, v...") and what each says.
AD_REASON = re.compile(r"\bdata ([0-9a-f]{3,4})\b", re.IGNORECASE)
AD_REASONS = {"525": "no such person", "52e": "wrong password", "530": "not at this time", "531": "not from here",
              "532": "password expired", "533": "disabled", "701": "account expired", "773": "must change password",
              "775": "locked out"}
# The reasons that come only with the right password: the account exists and the password is its own, but the
# directory does not let it sign in now.
NOT_NOW = ("password expired", "disabled", "account expired", "must change password", "locked out")
# The longest name a person types (a userPrincipalName is longer than an ID, never this long).
NAME_MOST = 256
# People found by their stable IDs in one search, at most (a filter of fifty IDs stays a few kilobytes).
BATCH = 50
# Entries a page of a long search (a group's members, a big chain) brings; Active Directory serves 1000 at most.
PAGE = 500
# A pooled connection unused for this long is closed instead of used again (seconds): directories and proxies drop
# idle ones (Active Directory after 15 minutes).
IDLE = 300
# The defaults that differ between Active Directory and the others (OpenLDAP and the like).
PRESETS = {
    "ad": {"people": "(&(objectCategory=person)(objectClass=user))", "names": ("sAMAccountName", "userPrincipalName"),
           "stable": "objectGUID", "groups": "chain", "disabled": "ad", "id_from": "sAMAccountName",
           "dj_from": "displayName"},
    # Groups "auto": an OpenLDAP keeps memberOf only with its overlay, which many installs leave out.
    "ldap": {"people": "(objectClass=inetOrgPerson)", "names": ("uid", "mail"), "stable": "entryUUID",
             "groups": "auto", "disabled": None, "id_from": "uid", "dj_from": "cn"},
}
GROUP_WAYS = ("chain", "memberof", "member", "memberuid", "auto")
# The groups that list a person, by the three kinds an LDAP directory keeps (auto, member and memberuid's searches).
LISTING = ("(|(&(objectClass=groupOfNames)(member={dn}))(&(objectClass=groupOfUniqueNames)(uniqueMember={dn}))"
           "{uid})")

# A person the directory knows: their stable ID (as text: objectGUID's 32 hex digits, entryUUID as it is), DN, the
# values of the sign-in names and of the ID and DJ name attributes, their groups' DNs, whether the directory has them
# disabled or expired, and what the settings make of their groups (may sign in, is an admin).
Person = collections.namedtuple("Person", "stable dn names id_from dj_from groups disabled allowed admin")
# What the standing check found for one stable ID: "ok", "gone" (not in the directory, or outside the base and the
# filter), "disabled" (disabled or expired there) or "outside" (in none of the required groups); the admin right as the
# groups give it now (None unless ok); the DN and the ID attribute's value now (None when gone).
Standing = collections.namedtuple("Standing", "state admin dn id_from")


class Settings:
    """One directory's settings (the settings model fills them; tests make them by hand).

    urls          the directory's addresses, tried in order: ldaps://dc1.example:636 (LDAPS) or ldap://...:389
    base          where people are searched
    kind          "ad" or "ldap": the defaults for the fields below that are not given
    tls           the TLS mode (db/tls.py): off (ldap:// addresses only), prefer, on or verify; an ldaps://
                  address is LDAPS, an ldap:// one StartTLS (prefer: when the directory offers it)
    ca            an authority's certificate (PEM text) beside the system's, for a context made here
    context       the TLS context the settings model made (tls.context(): the trusted authorities, the provider's
                  own file, its client certificate); None: one made here from `tls` and `ca`
    bind, password  the service account (a DN, a UPN or DOMAIN\\name) and its password; None for an anonymous search
    people        the filter every person matches
    names         the attributes a typed name is looked up in
    stable        the attribute that names a person for good
    groups        "chain" (AD's nesting), "memberof", "member" (groups listing the person's DN), "memberuid", or
                  "auto" (memberOf when the directory writes it, with the groups that list the person either way)
    group_base    where groups are searched (default: the base)
    required      group DNs one of which a person must be in to sign in (none: everyone the filter finds)
    admins        group DNs that make an admin
    disabled      "ad" (userAccountControl and accountExpires), a filter that matches a disabled person, or None
    id_from, dj_from  the attributes the openDMT3 ID and the DJ name are made from
    """

    def __init__(self, urls, base, kind="ad", tls="verify", ca=None, bind=None, password=None, required=(), admins=(),
                 group_base=None, connect_timeout=3, answer_timeout=5, connections=4, context=None, **fields):
        preset = dict(PRESETS[kind])
        unknown = set(fields) - set(preset)
        if unknown:
            raise TypeError("unknown directory settings: %s" % ", ".join(sorted(unknown)))
        preset.update(fields)
        self.urls = [urls] if isinstance(urls, str) else list(urls)
        self.base, self.kind, self.tls, self.ca, self.context = base, kind, tls, ca, context
        self.bind, self.password = bind, password
        self.people, self.names, self.stable = preset["people"], tuple(preset["names"]), preset["stable"]
        self.groups, self.disabled = preset["groups"], preset["disabled"]
        self.id_from, self.dj_from = preset["id_from"], preset["dj_from"]
        self.group_base = group_base or base
        self.required, self.admins = tuple(required), tuple(admins)
        self.connect_timeout, self.answer_timeout, self.connections = connect_timeout, answer_timeout, connections
        if self.groups not in GROUP_WAYS:
            raise ValueError("groups are read by %s, not %r" % (", ".join(GROUP_WAYS), self.groups))
        if tls not in tlsmod.MODES:
            raise ValueError("the TLS mode is one of %s, not %r" % (", ".join(tlsmod.MODES), tls))
        for url in self.urls:
            # An ldaps:// address is TLS from its first byte: TLS off cannot reach it.
            if tls == "off" and url.lower().startswith("ldaps://"):
                raise ValueError("%s is an ldaps:// address, which is always TLS: its TLS is prefer, on or verify, "
                                 "not off" % url)


class DirectoryError(Exception):
    """A sign-in the directory does not complete. `reason`: "wrong" (no such person, several, or a wrong password:
    one answer for all, as the site's door gives), "disabled" (the right password of a person the directory has
    disabled, expired, locked or asks for a new password), "outside" (in none of the required groups). `detail` says
    more for the log and the admin's test (Active Directory's own reason); the person is told its kind in words of
    their own (services/signin.py), never the directory's."""

    def __init__(self, reason, detail=""):
        super().__init__("%s: %s" % (reason, detail) if detail else reason)
        self.reason, self.detail = reason, detail


def refusal(said):
    """(reason, detail) of a bind the directory refused, from what it said: "disabled" for Active Directory's reasons
    that come only with the right password (disabled, expired, locked, a new password asked), "wrong" for the rest."""
    code = AD_REASON.search(said or "")
    why = AD_REASONS.get(code.group(1).lower(), "") if code else ""
    # The right password, the account not usable there now: told to the admin as the directory's own reason.
    return ("disabled", why) if why in NOT_NOW else ("wrong", why or (said or "")[:200])


def same_dn(dn):
    """A DN as the comparison of groups takes it: each part's type and value in lower case, no spaces around the
    commas (Active Directory compares names without case)."""
    try:
        return ",".join("%s=%s" % (kind.lower(), value.lower()) for kind, value, _ in parse_dn(dn, strip=True))
    except ldap_errors.LDAPInvalidDnError:
        # A DN the parser does not read is compared as it was written, without case.
        return dn.strip().lower()


def stable_text(attribute, raw):
    """A stable ID as text from its raw value: objectGUID's 16 bytes as 32 hex digits, any other as its UTF-8 text."""
    if attribute.lower() == "objectguid":
        return raw.hex()
    return raw.decode("utf-8")


def stable_filter(attribute, text):
    """The filter part that finds a person by their stable ID's text (objectGUID's bytes escaped one by one)."""
    if attribute.lower() == "objectguid":
        return "(%s=%s)" % (attribute, escape_bytes(bytes.fromhex(text)))
    return "(%s=%s)" % (attribute, escape_filter_chars(text))


def guid_text(hex_digits):
    """objectGUID's hex as Active Directory writes a GUID ({d9a7607e-3f2f-...}: its first three parts little-endian),
    for the admin's pages."""
    return "{%s}" % uuid.UUID(bytes_le=bytes.fromhex(hex_digits))


def values(raw, attribute):
    """An attribute's raw values (bytes) from an entry, whatever case the directory wrote its name in."""
    wanted = attribute.lower()
    for name, found in raw.items():
        if name.lower() == wanted:
            return list(found)
    return []


def _first_text(raw, attribute):
    """An attribute's first value as text, or None."""
    found = values(raw, attribute)
    return found[0].decode("utf-8", "replace") if found else None


def _expired(value, now):
    """Whether accountExpires (as the directory sends it: a number of 100 ns steps since 1601) is in the past."""
    try:
        steps = int(value)
    except (TypeError, ValueError):
        return False
    if steps in NEVER or steps < 0:
        return False
    return WINDOWS_EPOCH + datetime.timedelta(microseconds=steps // 10) <= now


class _Pool:
    """Connections kept open between calls, at most `size` in use at once (the Gate), each used by one thread at a
    time; one that failed, or sat idle past IDLE, is closed and not used again."""

    def __init__(self, open_one, size):
        self.open_one = open_one
        self.gate = Gate(size)
        # Idle connections, the last one put back first (it is the warmest), with when each was put back.
        self._idle, self._lock = [], threading.Lock()

    def take(self):
        with self._lock:
            while self._idle:
                connection, since = self._idle.pop()
                if time.monotonic() - since < IDLE and not connection.closed:
                    return connection
                _close(connection)
        return self.open_one()

    def give_back(self, connection):
        with self._lock:
            self._idle.append((connection, time.monotonic()))

    def close(self):
        with self._lock:
            idle, self._idle = self._idle, []
        for connection, _ in idle:
            _close(connection)


class _ContextTls(ldap3.Tls):
    """ldap3's TLS on the context the server made (db/tls.py: the system's authorities, the server's trusted ones, the
    provider's own file, its client certificate). ldap3's own Tls makes a context of its own from files, and drops the
    system's authorities once it is given any: this one wraps with the server's context alone, sends the directory's
    name (SNI) and has it checked in the handshake when the mode verifies. The ssl error a handshake meets stays on
    the connection (`tls_error`), as ldap3 raises it again without OpenSSL's code."""

    def __init__(self, context):
        # ldap3 reads validate (CERT_REQUIRED in verify mode, CERT_NONE otherwise); it never makes a context here.
        super().__init__(validate=context.verify_mode)
        self.context = context

    def wrap_socket(self, connection, do_handshake=False):
        try:
            # The address's name for SNI and the context's name check (an IP address is checked as one).
            connection.socket = self.context.wrap_socket(connection.socket, server_side=False,
                                                         do_handshake_on_connect=do_handshake,
                                                         server_hostname=connection.server.host)
        except ssl.SSLError as e:
            # The original, with its verify_code, for tls.explain() (ldap3's own exception carries only its words).
            connection.tls_error = e
            raise


def _close(connection):
    """Close a connection whatever state it is in (a failed one may not close cleanly)."""
    try:
        connection.unbind()
    except Exception:  # noqa: BLE001  (closing is best effort: the connection is not used again either way)
        pass


class Directory:
    """One directory: the sign-in, a person's groups, the standing check and the admin's test, as the module's
    docstring says."""

    def __init__(self, settings, breaker=None, clock=None, strategy=ldap3.SYNC):
        self.settings = settings
        self.breaker = breaker or Breaker()
        # How ldap3 talks to the directory: SYNC, one answer awaited at a time (tests give ldap3's MOCK_SYNC).
        self.strategy = strategy
        # The time accountExpires is compared with (tests move it).
        self.clock = clock or (lambda: datetime.datetime.now(datetime.timezone.utc))
        # TLS as the settings' mode says (db/tls.py's context): made by the settings model with the trusted
        # authorities, the provider's own file and its client certificate, or here from the mode and `ca` alone.
        context = settings.context
        if context is None and settings.tls != "off":
            # Made here: no client certificate in it (a refusal of one is then the directory asking for one).
            context = mark_client(tlsmod.context(settings.tls, cadata=settings.ca), False)
        self._tls = _ContextTls(context) if context is not None else None
        # No schema read (Active Directory's is megabytes): values come raw and are read here. An ldaps:// address is
        # wrapped as it opens; an ldap:// one starts TLS after (_open).
        self._servers = [ldap3.Server(url, tls=self._tls, get_info=ldap3.NONE,
                                      connect_timeout=settings.connect_timeout) for url in settings.urls]
        # The last failure to reach the directory (time.time(), Unreachable), for the provider's Connection row; None
        # once a call goes through again.
        self.failure = None
        # The service account's connections (searches) and the people's (binds), never mixed: a connection bound as a
        # person is never used to search.
        self._service = _Pool(lambda: self._open(self.settings.bind, self.settings.password), settings.connections)
        self._people = _Pool(lambda: self._open(None, None), settings.connections)

    def close(self):
        self._service.close()
        self._people.close()

    def _context(self):
        """The TLS context of the directory's connections (None without TLS), for the words of a failure."""
        return self._tls.context if self._tls is not None else None

    # ------------------------------------------------------------------------------------------------ connections

    def _open(self, user, password):
        """A new connection on the first address that answers, with StartTLS when the settings ask, bound as `user`
        (none bound for None: an anonymous search, or a connection for the people's binds). Unreachable when no address
        answers or TLS does not check out; the service account's refusal is Unreachable("answer"): nobody signs in
        until the settings are right."""
        last = None
        for server in self._servers:
            # A simple bind always: a connection made for the people's binds must never fall back to an anonymous one.
            connection = ldap3.Connection(
                server, user=user, password=password,
                authentication=ldap3.SIMPLE if user is not None else ldap3.ANONYMOUS,
                client_strategy=self.strategy, auto_bind=ldap3.AUTO_BIND_NONE, read_only=True,
                receive_timeout=self.settings.answer_timeout, auto_referrals=False, raise_exceptions=False,
                check_names=False, return_empty_attributes=False)
            try:
                connection.open()
                if self._tls is not None and not server.ssl and not connection.start_tls():
                    # StartTLS on an ldap:// address, refused by the directory: the connection is refused too, unless
                    # the mode is prefer (TLS when the directory offers it), which goes on as it is.
                    if self.settings.tls != "prefer":
                        raise ldap_errors.LDAPStartTLSError(_said(connection))
                if user is not None and not connection.bind(read_server_info=False):
                    said = _said(connection)
                    _close(connection)
                    raise Unreachable("the service account could not sign in to %s: %s" % (server.host, said),
                                      reason="answer")
                return connection
            except ldap_errors.LDAPException as e:
                _close(connection)
                last = _unreachable(server.host, e, getattr(connection, "tls_error", None), self._context())
        raise last or Unreachable("no address to reach", reason="network")

    def _with(self, pool, work):
        """Run `work(connection)` on a pooled connection, within the gate and the breaker. A connection that fails
        under the work is closed and the work tried once more on a new one (a directory that dropped an idle
        connection); a refusal the directory answers (Unreachable("answer") from the work) gives the healthy
        connection back. Only failures to reach the directory count toward the breaker."""
        try:
            result = self._with_once(pool, work)
        except Unreachable as e:
            if e.reason in REACH:
                # The directory as configured cannot be reached: its Connection row says so, until a call goes through.
                self.failure = (time.time(), e)
            raise
        self.failure = None
        return result

    def _with_once(self, pool, work):
        """_with()'s call itself."""
        self.breaker.check()
        with pool.gate:
            for attempt in (1, 2):
                try:
                    connection = pool.take()
                except Unreachable as e:
                    if e.reason in ("network", "tls"):
                        self.breaker.failed()
                    raise
                try:
                    result = work(connection)
                except ldap_errors.LDAPException as e:
                    _close(connection)
                    if attempt == 2:
                        self.breaker.failed()
                        raise _unreachable(connection.server.host, e, getattr(connection, "tls_error", None),
                                           self._context()) from None
                    continue
                except BaseException:
                    pool.give_back(connection)
                    raise
                pool.give_back(connection)
                self.breaker.succeeded()
                return result

    def _search(self, connection, base, query, attributes, scope=ldap3.SUBTREE, limit=0):
        """Entries of one search as (dn, {attribute: [raw values]}), referrals left out; Unreachable("answer") when the
        directory refuses the search itself (a base that is not there, a filter it does not take)."""
        connection.search(base, query, scope, attributes=list(attributes), size_limit=limit)
        if connection.result.get("result") not in (0, 4):
            # 4: the size limit reached, which the caller's limit asked for; any other refusal is the settings' trouble.
            raise Unreachable("the directory refused the search under %r: %s" % (base, _said(connection)),
                              reason="answer")
        return [(e["dn"], e.get("raw_attributes", {})) for e in connection.response or ()
                if e.get("type") == "searchResEntry"]

    def _paged(self, connection, base, query, attributes):
        """Every entry of a search that may be long, a page at a time: (dn, raw attributes)."""
        found = []
        for e in connection.extend.standard.paged_search(base, query, ldap3.SUBTREE, attributes=list(attributes),
                                                         paged_size=PAGE, generator=True):
            if e.get("type") == "searchResEntry":
                found.append((e["dn"], e.get("raw_attributes", {})))
        if connection.result.get("result") not in (0, None):
            raise Unreachable("the directory refused the search under %r: %s" % (base, _said(connection)),
                              reason="answer")
        return found

    # ------------------------------------------------------------------------------------------------ sign-in

    def _attributes(self):
        """What a person's entry is read with: the sign-in names, the stable ID, the ID and DJ name attributes, and what
        the disabled rule and the groups need."""
        wanted = set(self.settings.names) | {self.settings.stable, self.settings.id_from, self.settings.dj_from}
        if self.settings.disabled == "ad":
            wanted |= {"userAccountControl", "accountExpires"}
        if self.settings.groups in ("memberof", "auto"):
            wanted.add("memberOf")
        if self.settings.groups in ("memberuid", "auto"):
            wanted.add("uid")
        return sorted(wanted)

    def _person_query(self, name):
        """The filter that finds a typed name: the people filter and the name in any of the sign-in attributes. A
        down-level name (DOMAIN\\name) is looked up by its part after the backslash."""
        if "\\" in name:
            name = name.rsplit("\\", 1)[1]
        value = escape_filter_chars(name)
        names = "".join("(%s=%s)" % (attribute, value) for attribute in self.settings.names)
        return "(&%s(|%s))" % (self.settings.people, names)

    def authenticate(self, name, password):
        """The person with this name and password, as Person; DirectoryError ("wrong", "disabled", "outside") when the
        directory does not sign them in, Unreachable when it cannot be asked."""
        name = (name or "").strip()
        if not password or not name or len(name) > NAME_MOST or not name.isprintable():
            # Never an empty password (an unauthenticated bind), nor a name no directory has.
            raise DirectoryError("wrong", "an empty or impossible name or password")
        return self._bind_one(self._person_query(name), password, "the name")

    def authenticate_stable(self, stable, password):
        """The person of this stable ID (a link's subject) with this password, found again where they are now (a DN
        moves with renames and moves), as Person; DirectoryError and Unreachable as authenticate()'s."""
        if not password or not stable:
            raise DirectoryError("wrong", "an empty password or no person")
        query = "(&%s%s)" % (self.settings.people, stable_filter(self.settings.stable, stable))
        return self._bind_one(query, password, "the stable ID")

    def _bind_one(self, query, password, what):
        """The one entry `query` finds, bound as with the password: the sign-in's search, then its bind."""
        found = self._with(self._service, lambda c: self._search(c, self.settings.base, query, self._attributes(),
                                                                 limit=2))
        if len(found) != 1:
            # Nobody, or two people answering to it: the same answer as a wrong password.
            raise DirectoryError("wrong", "%d people answer to %s" % (len(found), what))
        dn, raw = found[0]

        def bind(connection):
            # A simple bind with the person's own password, never the connection's default kind; nothing of the server
            # is read after it. A failed bind leaves the connection unbound, usable for the next person's bind.
            bound = connection.rebind(user=dn, password=password, authentication=ldap3.SIMPLE, read_server_info=False)
            # The password is not kept on the pooled connection once the directory has answered it.
            connection.password = None
            return None if bound else _said(connection)

        refused = self._with(self._people, bind)
        if refused is not None:
            raise DirectoryError(*refusal(refused))
        person = self._person(dn, raw)
        if person.disabled:
            raise DirectoryError("disabled", "the directory has the person disabled")
        if not person.allowed:
            raise DirectoryError("outside", "in none of the required groups")
        return person

    def _person(self, dn, raw, groups=None, disabled=None):
        """A Person from an entry's raw attributes, with their groups and disabled state read now (or as given) and
        what the settings make of their groups."""
        stable = values(raw, self.settings.stable)
        if not stable:
            # A person without the stable ID cannot be linked for good: the settings name another attribute.
            raise Unreachable("%s has no %s" % (dn, self.settings.stable), reason="answer")
        names = {a: _first_text(raw, a) for a in self.settings.names if values(raw, a)}
        if groups is None:
            groups = self.groups(dn, raw)
        if disabled is None:
            disabled = self._disabled(dn, raw)
        allowed, admin = self._decide(groups)
        return Person(stable_text(self.settings.stable, stable[0]), dn, names, _first_text(raw, self.settings.id_from),
                      _first_text(raw, self.settings.dj_from), groups, disabled, allowed, admin)

    def _disabled(self, dn, raw):
        """Whether the directory has the person disabled (or expired): Active Directory's own attributes, or a search
        of the person's own entry with the settings' filter."""
        rule = self.settings.disabled
        if rule is None:
            return False
        if rule == "ad":
            return self._ad_disabled(raw)
        found = self._with(self._service, lambda c: self._search(c, dn, rule, ["1.1"], scope=ldap3.BASE))
        return bool(found)

    def _ad_disabled(self, raw):
        """userAccountControl's disabled bit, or accountExpires in the past."""
        flags = values(raw, "userAccountControl")
        expires = values(raw, "accountExpires")
        try:
            disabled = bool(flags) and int(flags[0]) & ACCOUNT_DISABLED != 0
        except ValueError:
            disabled = False
        return disabled or bool(expires) and _expired(expires[0], self.clock())

    def groups(self, dn, raw=None):
        """The DNs of the person's groups: through every nesting (chain), as memberOf lists them, or the groups that
        list them (member, memberuid)."""
        mode, base, raw = self.settings.groups, self.settings.group_base, raw or {}
        if mode == "memberof":
            found = values(raw, "memberOf")
            if not found and not any(k.lower() == "memberof" for k in raw):
                # Not read with the entry: read now from the person's own entry.
                entry = self._with(self._service, lambda c: self._search(c, dn, "(objectClass=*)", ["memberOf"],
                                                                         scope=ldap3.BASE))
                found = values(entry[0][1], "memberOf") if entry else []
            return [v.decode("utf-8", "replace") for v in found]
        if mode == "auto":
            # Whatever the directory keeps: memberOf as written with the entry (the overlay, 389 DS, FreeIPA), and the
            # groups that list the person (groupOfNames, groupOfUniqueNames, posixGroup), found with or without it.
            found = {same_dn(g): g for g in (v.decode("utf-8", "replace") for v in values(raw, "memberOf"))}
            uid = _first_text(raw, "uid")
            query = LISTING.format(dn=escape_filter_chars(dn), uid="(&(objectClass=posixGroup)(memberUid=%s))"
                                   % escape_filter_chars(uid) if uid else "")
            for group, _ in self._with(self._service, lambda c: self._paged(c, base, query, ["1.1"])):
                found.setdefault(same_dn(group), group)
            return list(found.values())
        if mode == "chain":
            query = "(&(objectClass=group)(member:%s:=%s))" % (CHAIN, escape_filter_chars(dn))
        elif mode == "member":
            value = escape_filter_chars(dn)
            query = ("(|(&(objectClass=groupOfNames)(member=%s))(&(objectClass=groupOfUniqueNames)(uniqueMember=%s)))"
                     % (value, value))
        else:
            uid = _first_text(raw, "uid")
            if uid is None:
                return []
            query = "(&(objectClass=posixGroup)(memberUid=%s))" % escape_filter_chars(uid)
        return [d for d, _ in self._with(self._service, lambda c: self._paged(c, base, query, ["1.1"]))]

    def _decide(self, groups):
        """(may sign in, is an admin) from the person's group DNs and the settings' required and admin groups."""
        held = {same_dn(g) for g in groups}
        allowed = not self.settings.required or any(same_dn(g) in held for g in self.settings.required)
        admin = any(same_dn(g) in held for g in self.settings.admins)
        return allowed, admin

    # ------------------------------------------------------------------------------------------------ standing

    def find(self, name, most=10):
        """The people a name finds (an admin's look-up to link one to an account), up to `most`, as Person with their
        groups read: found as the form finds them, bound as nobody. Unreachable when the directory cannot be asked."""
        name = (name or "").strip()
        if not name or len(name) > NAME_MOST or not name.isprintable():
            return []
        found = self._with(self._service, lambda c: self._search(c, self.settings.base, self._person_query(name),
                                                                 self._attributes(), limit=most))
        return [self._person(dn, raw) for dn, raw in found]

    def find_groups(self, name, most=10):
        """The groups whose name has `name` in it (an admin picking the groups that may sign in): [{"dn", "name"}], up
        to `most`, found under the groups' base (the people's when none is given). Unreachable when the directory
        cannot be asked."""
        name = (name or "").strip()
        if not name or len(name) > NAME_MOST or not name.isprintable():
            return []
        query = ("(&(|(objectClass=group)(objectClass=groupOfNames)(objectClass=groupOfUniqueNames)"
                 "(objectClass=posixGroup))(cn=*%s*))" % escape_filter_chars(name))
        found = self._with(self._service, lambda c: self._search(c, self.settings.group_base or self.settings.base,
                                                                 query, ["cn"], limit=most))
        return [{"dn": dn, "name": _first_text(raw, "cn") or dn} for dn, raw in found]

    def standing(self, stables):
        """What the directory says now of each stable ID given: {stable: Standing}. People are found BATCH at a time,
        and each required and admin group's members are read once (through nesting, for chain), so the check costs a
        few searches whatever the number of people. Unreachable for the whole run when the directory cannot be asked:
        the caller then changes nothing."""
        stables = list(dict.fromkeys(stables))
        found, disabled = {}, set()
        rule = self.settings.disabled
        for start in range(0, len(stables), BATCH):
            ids = "".join(stable_filter(self.settings.stable, s) for s in stables[start:start + BATCH])
            query = "(&%s(|%s))" % (self.settings.people, ids)
            for dn, raw in self._with(self._service, lambda c, q=query: self._search(c, self.settings.base, q,
                                                                                     self._attributes())):
                got = values(raw, self.settings.stable)
                if got:
                    found[stable_text(self.settings.stable, got[0])] = (dn, raw)
            if rule not in (None, "ad"):
                # The settings' disabled filter, over the same batch at once.
                query = "(&%s(|%s)%s)" % (self.settings.people, ids, rule)
                for _, raw in self._with(self._service, lambda c, q=query: self._search(
                        c, self.settings.base, q, [self.settings.stable])):
                    got = values(raw, self.settings.stable)
                    if got:
                        disabled.add(stable_text(self.settings.stable, got[0]))
        # Each group's members once; a group that is not there has none.
        groups = {group: self._members(group) for group in set(self.settings.required) | set(self.settings.admins)}
        result = {}
        for stable in stables:
            if stable not in found:
                result[stable] = Standing("gone", None, None, None)
                continue
            dn, raw = found[stable]
            held = [group for group, test in groups.items() if test(stable, dn, raw)]
            person = self._person(dn, raw, groups=held,
                                  disabled=self._ad_disabled(raw) if rule == "ad" else stable in disabled)
            if person.disabled:
                result[stable] = Standing("disabled", None, dn, person.id_from)
            elif not person.allowed:
                result[stable] = Standing("outside", None, dn, person.id_from)
            else:
                result[stable] = Standing("ok", person.admin, dn, person.id_from)
        return result

    def _members(self, group):
        """A test of whether a person (stable ID, DN, raw entry) is in the group, with the group's members read once:
        through every nesting (chain) or memberOf as stable IDs, the group's own member lists as DNs or uids."""
        mode, stable = self.settings.groups, self.settings.stable
        if mode == "auto":
            # The group's own lists (member, uniqueMember, memberUid) and the people whose memberOf names it (a
            # directory that keeps only that side), one read and one search a group.
            entry = self._with(self._service, lambda c: self._search(c, group, "(objectClass=*)",
                                                                     ["member", "uniqueMember", "memberUid"],
                                                                     scope=ldap3.BASE))
            raw = entry[0][1] if entry else {}
            dns = {same_dn(v.decode("utf-8", "replace")) for v in values(raw, "member") + values(raw, "uniqueMember")}
            uids = {v.decode("utf-8", "replace").lower() for v in values(raw, "memberUid")}
            query = "(&%s(memberOf=%s))" % (self.settings.people, escape_filter_chars(group))
            entries = self._with(self._service, lambda c: self._paged(c, self.settings.base, query, [stable]))
            ids = {stable_text(stable, values(raw, stable)[0]) for _, raw in entries if values(raw, stable)}
            return lambda person, dn, entry_raw: (person in ids or same_dn(dn) in dns
                                                  or (_first_text(entry_raw, "uid") or "").lower() in uids)
        if mode in ("chain", "memberof"):
            rule = "memberOf:%s:" % CHAIN if mode == "chain" else "memberOf"
            query = "(&%s(%s=%s))" % (self.settings.people, rule, escape_filter_chars(group))
            entries = self._with(self._service, lambda c: self._paged(c, self.settings.base, query, [stable]))
            ids = {stable_text(stable, values(raw, stable)[0]) for _, raw in entries if values(raw, stable)}
            return lambda person, dn, raw: person in ids
        entry = self._with(self._service, lambda c: self._search(c, group, "(objectClass=*)",
                                                                 ["member", "uniqueMember", "memberUid"],
                                                                 scope=ldap3.BASE))
        raw = entry[0][1] if entry else {}
        if mode == "member":
            dns = {same_dn(v.decode("utf-8", "replace")) for v in values(raw, "member") + values(raw, "uniqueMember")}
            return lambda person, dn, entry_raw: same_dn(dn) in dns
        uids = {v.decode("utf-8", "replace").lower() for v in values(raw, "memberUid")}
        return lambda person, dn, entry_raw: (_first_text(entry_raw, "uid") or "").lower() in uids

    # ------------------------------------------------------------------------------------------------ the admin's test

    def describe(self):
        """What the admin's Test says of the directory, read now: the address that answered, TLS, the service
        account's sign-in, what the root entry says it is, how many people match under the base (up to a thousand),
        and how long it took. Unreachable (in words) when it cannot be used."""
        started = time.monotonic()

        def look(connection):
            root = self._search(connection, "", "(objectClass=*)", ["vendorName", "vendorVersion",
                                                                    "defaultNamingContext", "supportedLDAPVersion"],
                                scope=ldap3.BASE)
            people = self._search(connection, self.settings.base, self.settings.people, ["1.1"], limit=1000)
            cipher = connection.socket.cipher() if hasattr(connection.socket, "cipher") else None
            said = {k: [v.decode("utf-8", "replace") for v in vs] for k, vs in (root[0][1] if root else {}).items()}
            return {"address": "%s:%d" % (connection.server.host, connection.server.port),
                    "tls": cipher[1] if cipher else None, "root": said, "people": len(people)}

        seen = self._with(self._service, look)
        seen["took_ms"] = int((time.monotonic() - started) * 1000)
        return seen


def _said(connection):
    """A refusal as the directory said it: its result's name and message, short and on one line."""
    result = connection.result or {}
    text = "%s %s" % (result.get("description") or "", result.get("message") or "")
    return " ".join(text.split())[:200]


def _unreachable(host, error, original=None, context=None):
    """ldap3's failure to reach a directory as Unreachable: "tls" when its certificate or the TLS handshake failed,
    with tls.explain()'s code, read from the ssl error the handshake met (`original`, which the connection kept) when
    there is one, and said knowing whether the connection's `context` sent a client certificate (reach.explain());
    "network" when it did not answer in time (a TLS handshake that times out included: the directory is not there for
    this purpose); "network" otherwise.

    The handshake's own error comes first: a name with two addresses fails on each, and ldap3 says both in one error.
    localhost on Windows is ::1 then 127.0.0.1, and a connect where nothing listens takes Windows two seconds there:
    past the connect timeout ::1 "timed out", while 127.0.0.1 answered and its TLS failed for a reason the admin can
    fix. Those words alone made it "network"."""
    text = " ".join(str(error).split())[:300]
    lower = text.lower()
    if original is not None:
        # A handshake met it (never a timeout: the handshake's timeout is no ssl error, the connection keeps none).
        explained = explain(original, host, context)
        if explained is not None:
            return Unreachable("%s: %s" % (host, explained[1]), reason="tls", code=explained[0], host=host)
    if "timed out" in lower or "timeout" in lower:
        return Unreachable("%s: %s" % (host, text), reason="network")
    explained = explain(error, host, context)
    if explained is not None:
        return Unreachable("%s: %s" % (host, explained[1]), reason="tls", code=explained[0], host=host)
    if isinstance(error, ldap_errors.LDAPStartTLSError) or any(
            word in lower for word in ("ssl", "certificate", "tls", "doesn't match")):
        # A TLS failure ldap3 says in words alone (StartTLS refused by the directory, say).
        return Unreachable("%s: %s" % (host, tlsmod.WORDS["other"] % text), reason="tls", code="other", host=host)
    return Unreachable("%s: %s" % (host, text), reason="network")
