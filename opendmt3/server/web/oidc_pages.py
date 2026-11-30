"""Signing in through an OpenID Connect provider in the browser, at the players' site and the admin site (DESIGN 3):

- GET /signin/oidc/{key} starts it: the provider's state, nonce and PKCE verifier sealed in a cookie of this path
  alone (10 minutes, SameSite=Lax so the provider's redirect back carries it), then to the provider's page.
- GET /signin/oidc/{key}/back is the provider's answer: the state checked against the cookie, the code traded, the ID
  token checked (services/oidc.py); then the account (services/signin.through): signed in, or a first sign-in that
  waits on /signin/first for the ID and DJ name the person keeps, or a refusal said on a page of its own.
- POST /signin/oidc/{key}/link (the Account page's Link, with the page's form token) starts the same for linking the
  provider to the account signed in now: the answer links only while the browser is still signed in to that account
  in that round, so nobody else's sign-in at the provider can be tied to it.
- POST /signin/oidc/{key}/logout is the provider's back-channel logout (its logout token checked): the provider's
  session ends, and with it every sign-in on the site made through it.

The admin site's sign-in cookie is strict, and a browser leaves strict cookies off every request of a navigation
another site began (the provider's redirect, and any redirect after it): a sign-in there answers a page of the site's
look that goes on from the admin site itself, whose next request carries the cookie.
"""

import hmac
import json
import logging
import secrets
import time

from starlette.responses import JSONResponse, RedirectResponse
from starlette.routing import Route

from opendmt3.server import db
from opendmt3.server.services import accounts as acc
from opendmt3.server.services import identities as ids
from opendmt3.server.services import invitations as inv
from opendmt3.server.services import signin, standing
from opendmt3.server.services.reach import Unreachable
from opendmt3.server.web import outside, strings
from opendmt3.server.web.common import (_local_path, _redirect, admin_side, cookies, set_sign_in)
from opendmt3.server.web.work import long, threaded

log = logging.getLogger("opendmt3.web")

# How long a sign-in at the provider may take, and a first sign-in may wait for its page (seconds).
STATE_SECONDS = 600
FIRST_SECONDS = 600
# Where each sealed cookie belongs (services/seal.py binds a value to it).
STATE_PLACE, FIRST_PLACE = "oidc state", "first sign-in"
# How long the provider's ended sessions are kept: a sign-in cookie lasts as long (common.SIGN_IN_DAYS).
ENDED_SECONDS = 30 * 86400
# The provider's answer to a back-channel logout is never kept on the way.
NO_STORE = {"Cache-Control": "no-store"}


def base(site, request):
    """The address of the site the request came to, as a provider's page and its redirect back name it: the address
    its owner gave (the players' --site-address, the admin site's public address), else the one this request used."""
    given = site.admin_public if admin_side(request) else site.address
    return (given or str(request.base_url)).rstrip("/")


def back_address(site, request, key):
    """The address provider `key` sends the browser back to on this site (the provider's settings list it)."""
    return "%s/signin/oidc/%s/back" % (base(site, request), key)


def logout_address(site, request, key):
    """The address provider `key` sends its back-channel logouts to."""
    return "%s/signin/oidc/%s/logout" % (base(site, request), key)


def _oidc(site, key, door=None):
    """Provider `key` when it is an OpenID Connect provider in use and ready (serving `door`, when one is named)."""
    for p in outside.configured(site):
        if p.key == key and p.kind == "oidc" and p.enabled and p.client is not None and (
                door is None or p.doors.get(door)):
            return p
    return None


def _sealed(site, value, place):
    return site.sealer.seal(json.dumps(value, separators=(",", ":")), place)


def _opened(site, text, place, seconds):
    """A sealed cookie's dict, or None: missing, changed, sealed for another place, or older than `seconds`."""
    if not text:
        return None
    opened = site.sealer.open(text, place)
    try:
        value = json.loads(opened) if opened else None
    except ValueError:
        return None
    if not isinstance(value, dict) or not 0 <= time.time() - value.get("made", 0) <= seconds:
        return None
    return value


def routes(site):
    """The browser's routes of OpenID Connect sign-ins for one Site (both sites take them)."""

    def said(request, status, text, title=None):
        """A sign-in that did not go through, said on a page of the door's look, with the way back to the form."""
        w = strings.words(site.language(request))
        return site.render(request, "signin_said.html", status=status, user=None, title=title or w("signin.title"),
                           text=text)

    def onward(request, target):
        """On to `target`, signed in: the players' site redirects; the admin site's strict cookie needs a request that
        starts on the admin site, so it answers a page that goes on from there."""
        if not admin_side(request):
            return _redirect(target)
        return site.render(request, "signin_onward.html", user=None, target=target)

    def provider_said(request, configured, e):
        """The words of a provider's sign-in that did not go through (oidc.SignInError), for the person."""
        w = strings.words(site.language(request))
        reason = getattr(e, "reason", "")
        key = {"expired": "signin.oidc.expired", "refused": "signin.oidc.refused"}.get(reason, "signin.oidc.failed")
        log.warning("a sign-in through %s did not go through: %s", configured.key if configured else "?", e)
        return said(request, 400, w(key, provider=configured.name if configured else ""))

    # ------------------------------------------------------------------------------------------------ starting

    def _start(request, configured, purpose):
        """To the provider's page, the sign-in's values sealed in this path's cookie."""
        names = cookies(request)
        try:
            address, pending = configured.client.begin(back_address(site, request, configured.key),
                                                       offline=purpose.get("offline", True))
        except Unreachable as e:
            log.warning("%s is not answering: %s", configured.key, e)
            w = strings.words(site.language(request))
            return said(request, 503, w("signin.oidc.unreachable", provider=configured.name))
        # When this server made it (`made`: the provider's own `at` is its client's clock), for the cookie's age.
        state = dict(pending, key=configured.key, door=outside.door_of(request), made=int(time.time()), **purpose)
        response = RedirectResponse(address, status_code=302)
        response.set_cookie(names.oidc, _sealed(site, state, STATE_PLACE), max_age=STATE_SECONDS,
                            path="/signin/oidc/", httponly=True, samesite="lax",
                            secure=request.url.scheme == "https")
        return response

    def begin(request):
        """GET /signin/oidc/{key}: a sign-in at this door (?next= the page after it, ?invite= an admin's invitation the
        person brings from its page)."""
        configured = _oidc(site, request.path_params["key"], outside.door_of(request))
        if configured is None:
            return _redirect("/signin")
        target = _local_path(request.query_params.get("next"), "/admin/status" if admin_side(request) else "/")
        purpose = {"do": "sign_in", "next": target}
        invite = request.query_params.get("invite")
        if invite and inv.SHAPE.match(invite):
            purpose["invite"] = invite
        return _start(request, configured, purpose)

    async def link(request):
        """POST /signin/oidc/{key}/link: the Account page's Link, for the account signed in now (its form token)."""
        form = await request.form()
        return await threaded(_link, request, form.get("csrf", ""))

    def _link(request, csrf):
        row = site.account(request)
        if row is None or not hmac.compare_digest(csrf, site.csrf(request)):
            return _redirect("/signin")
        configured = _oidc(site, request.path_params["key"], outside.door_of(request))
        if configured is None:
            return _redirect("/account")
        return _start(request, configured, {"do": "link", "uid": row["id"], "g": row["session_generation"],
                                            "next": "/account"})

    # ------------------------------------------------------------------------------------------ the answer

    async def back(request):
        """GET /signin/oidc/{key}/back: the provider's answer, traded and checked on a thread of the long work (the
        provider's time is the network's)."""
        return await long(_back, request)

    def _back(request):
        names = cookies(request)
        key = request.path_params["key"]
        state = _opened(site, request.cookies.get(names.oidc), STATE_PLACE, STATE_SECONDS)
        configured = _oidc(site, key, state.get("door") if state else None)
        if state is None or state.get("key") != key or configured is None:
            response = provider_said(request, configured, signin_expired())
        else:
            response = _answered(request, configured, state)
        # The sign-in's values work once: gone whatever came of them (a sign-in started again keeps its own new ones).
        if not getattr(response, "started_again", False):
            response.delete_cookie(names.oidc, path="/signin/oidc/")
        return response

    def _answered(request, configured, state):
        from opendmt3.server.services import oidc
        w = strings.words(site.language(request))
        try:
            signed = configured.client.finish(dict(request.query_params), state)
        except oidc.SignInError as e:
            if e.reason == "offline" and state.get("offline"):
                # The provider gives this person (or this client) no offline token: the same sign-in again without
                # asking one (the person is signed in there already, so no page of its comes between). Their standing
                # is then read at their next sign-in, the standing check passing them by.
                log.info("%s gives no offline token here (%s): signing in again without one", configured.key, e.code)
                purpose = {k: state[k] for k in ("do", "next", "invite", "uid", "g") if k in state}
                response = _start(request, configured, dict(purpose, offline=False))
                # Its own new values in the cookie (a provider that stopped answering meanwhile says so instead).
                response.started_again = response.status_code == 302
                return response
            return provider_said(request, configured, e)
        except Unreachable as e:
            log.warning("%s is not answering: %s", configured.key, e)
            return said(request, 503, w("signin.oidc.unreachable", provider=configured.name))
        if not state.get("offline"):
            # Asked without offline_access: a refresh token that came is the provider's session's, which ends with it;
            # the standing check reads offline tokens alone (a session's ending is no one's leaving).
            signed = signed._replace(refresh_token=None)
        who = signin.who_from_oidc(configured, signed)._replace(refresh=None)
        connection = site.connect()
        try:
            if state.get("do") == "link":
                return _linked(request, connection, configured, who, signed, state)
            invitation = inv.Invitations(connection).check(state["invite"]) if state.get("invite") else None
            try:
                outcome = signin.through(connection, configured, who, state["door"], invitation=invitation)
            except signin.SignInRefused as e:
                return refused(request, e)
            if outcome.pending is not None:
                return first_page_next(request, configured, outcome.pending, signed, state)
            return signed_in(request, connection, configured, outcome.account, signed, state["next"])
        finally:
            connection.close()

    def refused(request, e):
        """A provider's sign-in this server decided against: the ban's reason for a banned account, else its words."""
        w = strings.words(site.language(request))
        if e.reason == "disabled" and getattr(e, "ban_reason", None):
            return said(request, 403, w("signin.banned.reason") + ": " + e.ban_reason, w("signin.banned.head"))
        return said(request, 403, w.error(e))

    def signed_in(request, connection, configured, account, signed, target):
        """The person signed in: their refresh token kept (sealed) for the standing check, the door's cookie with the
        provider's session in it, and on to `target`. The admin site takes an admin's account only."""
        if admin_side(request) and not account["is_admin"]:
            w = strings.words(site.language(request))
            return said(request, 403, w("admin.signin.rights"))
        keep_refresh(connection, configured, signed)
        return set_sign_in(site, request, onward(request, target), account, provider=configured.key, sid=signed.sid)

    def keep_refresh(connection, configured, signed):
        """The person's offline refresh token, sealed to their link, when the provider's standing check uses it."""
        if not signed.refresh_token or configured.policy["standing"] != "offline":
            return
        identities = ids.Identities(connection)
        found = identities.find(configured.key, signed.subject)
        if found is not None:
            identities.set_refresh(found.id, site.sealer.seal(signed.refresh_token, standing.place(found.id)))

    def _linked(request, connection, configured, who, signed, state):
        """The Account page's Link: only for the account that started it, still signed in, in the same round."""
        w = strings.words(site.language(request))
        row = site.account(request)
        if row is None or row["id"] != state.get("uid") or row["session_generation"] != state.get("g"):
            return said(request, 403, w("signin.link.other"))
        try:
            ids.Identities(connection).link(row["id"], configured.key, who.subject, name=who.name,
                                            linked_by=row["login_id"])
        except ids.IdentityError as e:
            return said(request, 409, w.error(e))
        keep_refresh(connection, configured, signed)
        return _redirect(state.get("next") or "/account")

    # ------------------------------------------------------------------------------------- the first sign-in

    def first_page_next(request, configured, pending, signed, state):
        """A first sign-in: what the provider said, kept (sealed) for /signin/first, which asks for the ID and DJ
        name."""
        who = pending.who._replace(groups=[], refresh=signed.refresh_token)
        value = {"made": int(time.time()), "key": configured.key, "door": state["door"], "next": state["next"],
                 "who": list(who), "login_id": pending.login_id, "dj_name": pending.dj_name,
                 "invitation": pending.invitation, "sid": signed.sid, "t": secrets.token_urlsafe(16)}
        response = _redirect("/signin/first")
        response.set_cookie(cookies(request).first, _sealed(site, value, FIRST_PLACE), max_age=FIRST_SECONDS,
                            path="/signin/first", httponly=True, samesite="strict" if admin_side(request) else "lax",
                            secure=request.url.scheme == "https")
        return response

    async def first(request):
        """GET /signin/first: the ID and DJ name made for the person, theirs to change; POST makes the account."""
        form = await request.form() if request.method == "POST" else None
        return await threaded(_first, request, form)

    def _first(request, form):
        names = cookies(request)
        w = strings.words(site.language(request))
        value = _opened(site, request.cookies.get(names.first), FIRST_PLACE, FIRST_SECONDS)
        configured = _oidc(site, value["key"], value["door"]) if value else None
        if value is None or configured is None:
            return said(request, 400, w("signin.oidc.expired", provider=configured.name if configured else ""))
        login_id = value["login_id"] if form is None else form.get("login_id", "").strip().upper()
        dj_name = value["dj_name"] if form is None else form.get("dj_name", "").strip()
        error = None
        if form is not None:
            if not hmac.compare_digest(form.get("t", ""), value["t"]):
                return said(request, 400, w("form.expired"))
            who = signin.Who(*value["who"])
            pending = signin.Pending(configured.key, who._replace(refresh=None), login_id, dj_name,
                                     value["invitation"])
            connection = site.connect()
            try:
                try:
                    account = signin.finish_first(connection, configured, pending, login_id, dj_name)
                except acc.AccountError as e:
                    error = w.error(e)
                except signin.SignInRefused as e:
                    response = refused(request, e)
                    response.delete_cookie(names.first, path="/signin/first")
                    return response
                else:
                    keep_refresh(connection, configured, _Signed(who.subject, who.refresh))
                    response = set_sign_in(site, request, onward(request, value["next"]), account,
                                           provider=configured.key, sid=value.get("sid"))
                    response.delete_cookie(names.first, path="/signin/first")
                    return response
            finally:
                connection.close()
        return site.render(request, "signin_first.html", status=400 if error else 200, user=None,
                           provider=configured.name, login_id=login_id, dj_name=dj_name, error=error, t=value["t"])

    # --------------------------------------------------------------------------- the provider's own calls

    async def logout(request):
        """POST /signin/oidc/{key}/logout: the provider's back-channel logout (a form with its logout_token)."""
        form = await request.form()
        return await long(_logout, request.path_params["key"], form.get("logout_token", ""))

    def _logout(key, token):
        from opendmt3.server.services import oidc
        configured = _oidc(site, key)
        if configured is None:
            return JSONResponse({"error": "unknown provider"}, status_code=400, headers=NO_STORE)
        try:
            ended = configured.client.check_logout(token)
        except oidc.LogoutError as e:
            log.warning("a back-channel logout from %s refused: %s", key, e)
            return JSONResponse({"error": "invalid logout token"}, status_code=400, headers=NO_STORE)
        except Unreachable as e:
            log.warning("a back-channel logout from %s could not be checked: %s", key, e)
            return JSONResponse({"error": "keys unreachable"}, status_code=503, headers=NO_STORE)
        connection = site.connect()
        try:
            end_session(connection, key, ended)
        finally:
            connection.close()
        return JSONResponse({}, headers=NO_STORE)

    # ------------------------------------------------------------------------------------- an admin's invitation

    def invite(request):
        """GET /invite/{token}: an admin's invitation, opened by the person it is for: the providers it may be used
        with (the one it names, or each that serves the players' site), a key each; its token goes along to the
        provider's sign-in and back."""
        w = strings.words(site.language(request))
        token = request.path_params["token"]
        connection = site.connect()
        try:
            found = inv.Invitations(connection).check(token)
        finally:
            connection.close()
        if found is None:
            return said(request, 404, w("invite.gone"), w("invite.title"))
        ways = [p for p in outside.serving(site, "site") if p.kind == "oidc" and
                found.provider_key in (None, p.key)]
        return site.render(request, "signin_invite.html", user=None, token=token, providers=ways,
                           linking=found.account_id is not None, note=found.note)

    return [
        Route("/invite/{token}", invite),
        Route("/signin/oidc/{key}", begin),
        Route("/signin/oidc/{key}/back", back),
        Route("/signin/oidc/{key}/link", link, methods=["POST"]),
        Route("/signin/oidc/{key}/logout", logout, methods=["POST"]),
        Route("/signin/first", first, methods=["GET", "POST"]),
    ]


class _Signed:
    """What keep_refresh reads of a sign-in: the subject and its refresh token."""

    def __init__(self, subject, refresh_token):
        self.subject, self.refresh_token = subject, refresh_token


def signin_expired():
    """The error of an answer no sign-in waits for (no cookie, or too old)."""
    from opendmt3.server.services import oidc
    return oidc.SignInError("expired", "no sign-in is waiting for this answer")


def end_session(connection, key, ended, now=None):
    """A provider's back-channel logout (oidc.LoggedOut): its session ended (every site sign-in made through it stops),
    or, for a person without a session named, every site sign-in of the account linked to them (their next round)."""
    now = int(now if now is not None else time.time())
    with db.immediate(connection):
        connection.execute("DELETE FROM sign_in_ended WHERE expires < ?", (now,))
        if ended.sid:
            if connection.execute("SELECT 1 FROM sign_in_ended WHERE provider_key = ? AND sid = ?",
                                  (key, ended.sid)).fetchone() is None:
                connection.execute("INSERT INTO sign_in_ended (provider_key, sid, ended_at, expires)"
                                   " VALUES (?, ?, ?, ?)", (key, ended.sid, now, now + ENDED_SECONDS))
        elif ended.subject:
            found = ids.Identities(connection).find(key, ended.subject)
            if found is not None:
                acc.Accounts(connection).end_sign_ins(found.account_id)


def end_session_address(site, request, data):
    """Where the site's sign-out goes on to when the sign-in came through a provider that signs out there too (its
    signout setting and an end-session endpoint): that address, or None."""
    configured = _oidc(site, data.get("p") or "") if data else None
    if configured is None or not configured.policy.get("signout"):
        return None
    try:
        return configured.client.end_session_url(base(site, request) + "/signin")
    except Unreachable:
        return None

