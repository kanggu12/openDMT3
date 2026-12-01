"""The Sign-in tab, as the admin site shows it and the API gives it (GET /api/v1/server/sign_in and the calls under it):
the server's sign-in providers with their settings (services/providers.py: a secret only as whether it is set, each
field with where its value comes from), how each is doing, how many people are linked through it, the addresses a
provider needs from this server; and what the tab does: add, change, order and remove a provider, test it, try a
directory person, find people to link, run the standing check now, and the admins' invitations.

One model for the page and its API twin, as server_tab.py is the Server tab's.
"""

import os
import tempfile
import time

from opendmt3.server import settings as settings_mod
from opendmt3.server import trust
from opendmt3.server.services import identities as ids
from opendmt3.server.services import invitations as inv
from opendmt3.server.services import providers as pv
from opendmt3.server.services import qr, signin, standing
from opendmt3.server.services.reach import Unreachable
from opendmt3.server.web import oidc_pages, outside
from opendmt3.server.web.common import _players_address

# How many people a look-up in a directory shows at most.
FIND_MOST = 10


class NotFound(LookupError):
    """No provider (or invitation) of that key or id."""


class Refused(ValueError):
    """An action the provider's kind does not take (an OpenID Connect provider's person is tried in the browser)."""


def _configured(site, key):
    for p in outside.configured(site):
        if p.key == key:
            return p
    raise NotFound("there is no provider %s" % key)


def _counts(site):
    """{provider key: (people linked, the last sign-in through it or None, accounts it made that wait for an admin)}."""
    connection = site.connect()
    try:
        rows = connection.execute("SELECT provider_key, COUNT(*), MAX(last_sign_in) FROM sign_in_identities"
                                  " GROUP BY provider_key").fetchall()
        held = dict(connection.execute("SELECT home_provider, COUNT(*) FROM accounts WHERE held = 1"
                                       " AND home_provider IS NOT NULL GROUP BY home_provider").fetchall())
    finally:
        connection.close()
    out = {r[0]: (r[1], r[2], held.get(r[0], 0)) for r in rows}
    for key, n in held.items():
        out.setdefault(key, (0, None, n))
    return out


def last_check(site, key):
    """The provider's last standing check in this process ({"at", "ran"}: when, and what it did), or None."""
    found = getattr(getattr(site, "standing", None), "results", {}).get(key)
    return {"at": int(found[0]), "ran": found[1]} if found else None


def trusted_count(site):
    """How many authorities the server trusts beside the system's (the Server tab's: server/trust.py)."""
    from opendmt3.server.web import server_tab
    return len(trust.authorities(site.data_dir, server_tab.settings_of(site)))


def tls_view(site, view, configured, trusted):
    """How a provider's connection uses TLS, for its Connection row and the API: {"mode", "how" (an OpenID Connect
    provider's https or plain; a directory's ldaps, starttls, starttls_offered or plain, by its first address),
    "trusted" (the server's trusted authorities, a count), "ca_file", "client" (the client certificate's {"subject",
    "not_after"}, or None), "problem" (TLS that cannot be made: {"code", "error"}), "failure" (the last failure to
    reach it: {"at", "reason", "code", "host", "error"})}."""
    values = {f["key"].rsplit(".", 1)[1]: f.get("value") for f in view["fields"]}
    mode = values.get("tls") or "verify"
    out = {"mode": mode, "how": how_of(view["kind"], values), "trusted": trusted, "ca_file": values.get("tls_ca"),
           "client": pv.client_facts(site.data_dir, view["key"]), "problem": None, "failure": None}
    if configured is not None and configured.tls_code:
        out["problem"] = {"code": configured.tls_code, "error": configured.problem}
    failure = getattr(configured.client, "failure", None) if configured is not None else None
    if failure:
        at, error = failure
        out["failure"] = {"at": int(at), "reason": error.reason, "code": error.code, "host": error.host,
                          "error": str(error)}
    return out


def how_of(kind, values):
    """How a provider's connection uses TLS, by its address and mode: an OpenID Connect provider's "https" or
    "plain"; a directory's "ldaps", "starttls", "starttls_offered" (prefer) or "plain" (its first address's)."""
    mode = values.get("tls") or "verify"
    if kind == "ldap":
        first = ((values.get("urls") or "").split() or [""])[0].lower()
        return "ldaps" if first.startswith("ldaps://") else (
            "plain" if mode == "off" else "starttls_offered" if mode == "prefer" else "starttls")
    return "https" if (values.get("issuer") or "").lower().startswith("https://") else "plain"


def provider_view(site, request, view, configured, counts, trusted=0):
    """One provider as the tab shows it: its settings' view, its state (ready, the fields it still needs, or why its
    client could not be made), its people and last sign-in, the addresses it needs from this server, and its TLS."""
    people, last, waiting = counts.get(view["key"], (0, None, 0))
    state = "ready" if configured is not None and configured.client is not None else (
        "missing" if view["missing"] else "problem")
    out = dict(view, name=configured.name if configured else view["key"],
               enabled=bool(configured and configured.enabled), state=state,
               problem=configured.problem if configured else None, people=people, last_sign_in=last,
               waiting=waiting, last_check=last_check(site, view["key"]),
               tls=tls_view(site, view, configured, trusted))
    if view["kind"] == "oidc" and request is not None:
        # Where the provider sends the browser back and its logouts: the client's settings there list them.
        out["addresses"] = {"back": oidc_pages.back_address(site, request, view["key"]),
                            "logout": oidc_pages.logout_address(site, request, view["key"])}
    return out


def model(site, request=None):
    """The Sign-in tab: the providers in their order and the variable that fixes the list, if one does."""
    view = pv.view(site.data_dir)
    made = {p.key: p for p in outside.configured(site)}
    counts = _counts(site)
    trusted = trusted_count(site)
    return {"fixed_by": view["fixed_by"],
            "providers": [provider_view(site, request, v, made.get(v["key"]), counts, trusted)
                          for v in view["providers"]]}


def one(site, request, key):
    """One provider as model() gives it; NotFound when there is none of that key."""
    for p in model(site, request)["providers"]:
        if p["key"] == key:
            return p
    raise NotFound("there is no provider %s" % key)


def add(site, key, kind, fields):
    """A new provider at the end of the list (settings.SettingsError when refused; "new" is the address of the admin
    site's steps for a new provider, never a key)."""
    if key == "new":
        raise settings_mod.SettingsError("new is the new provider's page, never a provider's key", "signin.providers")
    pv.add(site.data_dir, key, kind, fields)


def change(site, key, fields):
    """Keep a provider's fields given (None takes one back to its default); NotFound for an unknown key."""
    if key not in [p["key"] for p in pv.view(site.data_dir)["providers"]]:
        raise NotFound("there is no provider %s" % key)
    pv.change(site.data_dir, key, fields)


def order(site, keys):
    pv.order(site.data_dir, keys)


def remove(site, key):
    """Take a provider out of the list (its links to accounts stay, for a provider put back under the same key)."""
    if key not in [p["key"] for p in pv.view(site.data_dir)["providers"]]:
        raise NotFound("there is no provider %s" % key)
    pv.remove(site.data_dir, key)


def test(site, key):
    """What the provider says of itself now (its client's describe()): {"ok": true, ...}, or {"ok": false, "error",
    "reason"} when it is not ready or does not answer."""
    configured = _configured(site, key)
    if configured.client is None:
        return _not_made(configured)
    started = time.monotonic()
    try:
        said = configured.client.describe()
    except Unreachable as e:
        return _failed(e)
    return dict({"ok": True, "ms": int((time.monotonic() - started) * 1000)}, said=said)


def _not_made(configured):
    """A Test's answer for a provider whose client could not be made: the fields it needs, or why (with its TLS code
    when it is its TLS)."""
    out = {"ok": False, "error": "missing" if configured.missing else "problem",
           "reason": configured.problem or "fields still needed: %s" % ", ".join(configured.missing)}
    if configured.tls_code:
        out["tls_problem"] = configured.tls_code
    return out


def _failed(error):
    """A Test's answer for a provider that did not answer: why, and a TLS failure's code and the name connected to
    (db/tls.py: the pages say it in words)."""
    out = {"ok": False, "error": error.reason, "reason": str(error)}
    if error.code:
        out["tls_problem"], out["host"] = error.code, error.host
    return out


def _decision(site, configured, person):
    """What signing in would make of a directory person here, made nowhere: the ID and DJ name a first sign-in would
    get, whether they may sign in and are an admin, their groups, and the account they are linked to."""
    from opendmt3.server.services import accounts as acc
    who = signin.who_from_directory(configured, person)
    connection = site.connect()
    try:
        linked = ids.Identities(connection).find(configured.key, who.subject)
        # The accounts read on this same connection: site.accounts() outside a request (the sign-in command's
        # test-person and find) opened another that nothing closed.
        accounts = acc.Accounts(connection)
        made = ids.made_id(lambda candidate: accounts.by_login(candidate) is not None, who.id_source or who.name)
        account = connection.execute("SELECT login_id FROM accounts WHERE id = ?",
                                     (linked.account_id,)).fetchone() if linked else None
    finally:
        connection.close()
    return {"subject": who.subject, "name": who.name, "dn": who.dn, "groups": who.groups, "allowed": who.allowed,
            "admin": who.admin, "login_id": made, "dj_name": ids.made_dj_name(who.dj_source or who.name, made),
            "linked_to": account[0] if account else None}


def test_person(site, key, name, password):
    """A directory person tried with their password, nothing made: {"ok": true, "person": ...} (_decision), or
    {"ok": false, "error", "reason"} ("wrong", "disabled", "outside", or the directory not answering). Refused for an
    OpenID Connect provider (its person is tried by a sign-in in the browser)."""
    from opendmt3.server.services import directory
    configured = _configured(site, key)
    if configured.kind != "ldap":
        raise Refused("an OpenID Connect provider's person is tried by a sign-in in the browser")
    if configured.client is None:
        return {"ok": False, "error": "problem", "reason": configured.problem or "not ready"}
    try:
        person = configured.client.authenticate(name, password)
    except directory.DirectoryError as e:
        return {"ok": False, "error": e.reason, "reason": e.detail or e.reason}
    except Unreachable as e:
        return {"ok": False, "error": e.reason, "reason": str(e)}
    return {"ok": True, "person": _decision(site, configured, person)}


def find(site, key, name):
    """The directory's people a name finds, each as _decision gives it (to link one to an account)."""
    configured = _configured(site, key)
    if configured.kind != "ldap":
        raise Refused("an OpenID Connect provider's people are linked through an invitation")
    if configured.client is None:
        return []
    return [_decision(site, configured, person) for person in configured.client.find(name, most=FIND_MOST)]


def check(site, key):
    """The provider's standing check run now (services/standing.check): what it did, as counts."""
    configured = _configured(site, key)
    connection = site.connect()
    try:
        ran = standing.check(connection, configured, site.sealer)
    finally:
        connection.close()
    runner = getattr(site, "standing", None)
    if runner is not None:
        # The tab's "last check" line says this run too.
        runner.results[key] = (time.time(), dict(ran._asdict()))
    return dict(ran._asdict())


# ------------------------------------------------------------------------------------------- ways in

class Linked(ValueError):
    """A link the rules refuse (services/identities.IdentityError), with its API code."""

    def __init__(self, error, code):
        super().__init__(str(error))
        self.error, self.code = error, code


def ways_in(site, row, admin=False):
    """An account's ways in, for its owner (GET /api/v1/me/identities) and, with `admin`, for the admins: its own
    password (set or not), each identity, its home provider; the admins also see where its admin right comes from,
    the provider blocking it, whether it waits to be let in, and each identity's subject. `providers`: those its
    owner may link (they serve the players' site)."""
    from opendmt3.server.services import accounts as acc
    names = {p.key: p for p in outside.configured(site)}
    connection = site.connect()
    try:
        found = ids.Identities(connection).of_account(row["id"])
    finally:
        connection.close()
    out = {"password": row["password"] != acc.NO_PASSWORD, "home_provider": row["home_provider"],
           "identities": [], "providers": [{"key": p.key, "name": p.name, "kind": p.kind}
                                           for p in outside.serving(site, "site")]}
    for i in found:
        known = names.get(i.provider_key)
        one = {"id": i.id, "provider": i.provider_key, "provider_name": known.name if known else i.provider_key,
               "kind": known.kind if known else None, "name": i.name, "linked_at": i.linked_at,
               "linked_by": i.linked_by, "last_sign_in": i.last_sign_in, "standing": i.standing,
               "standing_note": i.standing_note}
        if admin:
            one.update(subject=i.subject, dn=i.dn)
        out["identities"].append(one)
    if admin:
        out.update(admin_from=row["admin_from"], blocked_by=row["blocked_by"], held=bool(row["held"]))
    return out


def link_directory(site, row, key, name, password):
    """The account's owner links a directory person by signing in as them (their name and password there): the link,
    as ways_in gives it. Refused for an OpenID Connect provider (its link starts on the Account page, in the browser),
    Linked for a person linked already or a wrong sign-in (counted toward the directory's guesses)."""
    from opendmt3.server.services import directory
    configured = _configured(site, key)
    if configured.kind != "ldap":
        raise Refused("an OpenID Connect provider is linked on the Account page, in the browser")
    if configured.client is None or not configured.enabled:
        raise Refused("%s cannot be used now" % configured.name)
    if not site.guesses.allowed(key, name):
        raise Linked("wrong", "wrong_sign_in")
    try:
        person = configured.client.authenticate(name, password)
    except directory.DirectoryError as e:
        if e.reason == "wrong":
            site.guesses.wrong(key, name)
        raise Linked("that name and password do not sign anyone in there", "wrong_sign_in") from None
    who = signin.who_from_directory(configured, person)
    connection = site.connect()
    try:
        try:
            made = ids.Identities(connection).link(row["id"], key, who.subject, name=who.name, dn=who.dn,
                                                   linked_by=row["login_id"])
        except ids.IdentityError as e:
            raise Linked(e, "linked") from None
    finally:
        connection.close()
    return made.id


def link_subject(site, login_id, key, subject, who):
    """An admin links a directory person to an account by their stable ID (from find()), once the directory says
    they are there. NotFound, Refused (an OpenID Connect provider, or nobody of that ID), Linked."""
    from opendmt3.server.services import accounts as acc
    # Read on a connection closed at once (site.accounts() alone left it open outside a request: the sign-in command's
    # link).
    connection = site.connect()
    try:
        row = acc.Accounts(connection).by_login((login_id or "").strip().upper())
    finally:
        connection.close()
    if row is None:
        raise NotFound("no player %s on this server" % login_id)
    configured = _configured(site, key)
    if configured.kind != "ldap":
        raise Refused("an OpenID Connect provider's people are linked through an invitation")
    if configured.client is None:
        raise Refused("%s cannot be used now" % configured.name)
    seen = configured.client.standing([subject]).get(subject)
    if seen is None or seen.state == "gone":
        raise Refused("%s has nobody of that ID" % configured.name)
    connection = site.connect()
    try:
        try:
            ids.Identities(connection).link(row["id"], key, subject, name=seen.id_from, dn=seen.dn, linked_by=who)
        except ids.IdentityError as e:
            raise Linked(e, "linked") from None
    finally:
        connection.close()
    return row


def unlink(site, account_id, identity_id, who):
    """A way in taken off the account; Linked ("last_way_in", "unknown_identity") when the rules refuse it."""
    connection = site.connect()
    try:
        ids.Identities(connection).unlink(account_id, identity_id, who=who)
    except ids.IdentityError as e:
        raise Linked(e, "last_way_in" if e.key == "error.identity.last" else "unknown_identity") from None
    finally:
        connection.close()


def find_groups(site, key, name):
    """A directory's groups whose name has `name` in it ([{"dn", "name"}]), to pick the groups that may sign in."""
    configured = _configured(site, key)
    if configured.kind != "ldap":
        raise Refused("an OpenID Connect provider's groups are the names its groups claim carries")
    if configured.client is None:
        return []
    return configured.client.find_groups(name, most=FIND_MOST)


def test_draft(site, kind, fields):
    """A provider not kept yet (the new provider's steps) tried with these fields: test()'s answer. Nothing is kept;
    its client certificate is written to a folder of its own for the try, removed after with the directory's
    connections closed. The server's trusted authorities count, as for a provider kept."""
    if kind not in pv.KINDS:
        raise Refused("a provider is oidc or ldap")
    return _try(site, kind, {f.name: fields.get(f.name, f.default) for f in pv.FIELDS if kind in f.kinds})


def test_change(site, key, changes):
    """A provider kept here tried with `changes` over its kept fields (its secrets and its client certificate as the
    settings keep them, never shown): test()'s answer, nothing kept. NotFound for an unknown key."""
    model, keys = pv._model(site.data_dir, None)
    if key not in keys:
        raise NotFound("there is no provider %s" % key)
    kind = model.get("signin.%s.kind" % key)
    values = {f.name: model.get("signin.%s.%s" % (key, f.name)) for f in pv.FIELDS if kind in f.kinds}
    if values.get("tls_ca") is None and model.get("signin.%s.ca_file" % key):
        # The authority file under its older name, as the provider is made with it.
        values["tls_ca"] = model.get("signin.%s.ca_file" % key)
    values.update(changes)
    return _try(site, kind, values)


def _try(site, kind, values):
    """test()'s answer for a provider made of `values` alone, made and closed here (test_draft, test_change)."""
    with tempfile.TemporaryDirectory() as scratch:
        configured = pv._configure("draft", kind, dict(values, kind=kind), data=scratch,
                                   trusted=pv._trusted(site.data_dir, dict(os.environ)))
        if configured.client is None:
            return _not_made(configured)
        started = time.monotonic()
        try:
            said = configured.client.describe()
        except Unreachable as e:
            return _failed(e)
        finally:
            if hasattr(configured.client, "close"):
                configured.client.close()
    return {"ok": True, "ms": int((time.monotonic() - started) * 1000), "said": said}


def linked_people(site, key, most=50):
    """The people linked through a provider, the last sign-in first: [{"login_id", "dj_name", "name", "last_sign_in",
    "standing", "disabled", "held"}], at most `most`."""
    connection = site.connect()
    try:
        rows = connection.execute(
            "SELECT a.login_id, a.dj_name, a.disabled, a.held, i.name, i.last_sign_in, i.standing FROM"
            " sign_in_identities i JOIN accounts a ON a.id = i.account_id WHERE i.provider_key = ?"
            # Ties in the IDs' order without their case (the key: the same order on every backend).
            " ORDER BY COALESCE(i.last_sign_in, 0) DESC, a.login_key LIMIT ?", (key, most)).fetchall()
    finally:
        connection.close()
    return [{"login_id": r[0], "dj_name": r[1], "disabled": bool(r[2]), "held": bool(r[3]), "name": r[4],
             "last_sign_in": r[5], "standing": r[6]} for r in rows]


def local_accounts(site):
    """This server's own accounts as the tab's first tile says them: how many have a password of their own."""
    from opendmt3.server.services import accounts as acc
    connection = site.connect()
    try:
        return connection.execute("SELECT COUNT(*) FROM accounts WHERE password != ?", (acc.NO_PASSWORD,)
                                  ).fetchone()[0]
    finally:
        connection.close()


def provider_keys(site):
    return [p.key for p in outside.configured(site)]


# ---------------------------------------------------------------------------------------------- invitations

def invitation_view(row, link=None):
    out = {"id": row.id, "provider": row.provider_key, "player": row.account_id, "note": row.note,
           "made_by": row.made_by, "made_at": row.made_at, "expires_at": row.expires_at, "used_at": row.used_at}
    if link is not None:
        out["link"] = link
    return out


def invitations(site):
    """Every invitation, the newest first, with the ID of the account one links (or None)."""
    connection = site.connect()
    try:
        rows = inv.Invitations(connection).all()
        ids_of = dict(connection.execute("SELECT id, login_id FROM accounts").fetchall())
    finally:
        connection.close()
    return [dict(invitation_view(r), login_id=ids_of.get(r.account_id)) for r in rows]


def invite(site, request, made_by, provider=None, login_id=None, note=None):
    """A new invitation: its view with the link to hand out (which only this answer has) and the link's QR code as
    an SVG picture. NotFound for a provider or an account that is not there."""
    from opendmt3.server.services import accounts as acc
    if provider is not None:
        _configured(site, provider)
    connection = site.connect()
    try:
        account_id = None
        if login_id is not None:
            # By the ID's key, as every lookup of an account (accounts.fold): any letter case finds it.
            row = connection.execute("SELECT id FROM accounts WHERE login_key = ?", (acc.fold(login_id.strip()),)
                                     ).fetchone()
            if row is None:
                raise NotFound("no player %s on this server" % login_id)
            account_id = row[0]
        made, token = inv.Invitations(connection).make(made_by, provider_key=provider, account_id=account_id,
                                                        note=note)
    finally:
        connection.close()
    # On the players' site, at the address the players' message carries (a command's: the one it was given).
    base = _players_address(site, request)[0] if request is not None else (site.address or "")
    link = "%s/invite/%s" % (base.rstrip("/"), token)
    return dict(invitation_view(made, link), svg=qr.svg(link))


def renew(site, request, invitation_id):
    """A new link for an open invitation (the old one stops working): its view with the link and its QR code."""
    connection = site.connect()
    try:
        made, token = inv.Invitations(connection).renew(invitation_id)
    finally:
        connection.close()
    base = _players_address(site, request)[0] if request is not None else (site.address or "")
    link = "%s/invite/%s" % (base.rstrip("/"), token)
    return dict(invitation_view(made, link), svg=qr.svg(link))


def revoke(site, invitation_id):
    connection = site.connect()
    try:
        inv.Invitations(connection).revoke(invitation_id)
    finally:
        connection.close()


# The model's refusals, for the callers' answers.
SettingsError = settings_mod.SettingsError
