"""The players' site's pages of the launcher's two ways in through the browser (services/codes.py):

- /signin/launcher: the launcher on this PC opened it with its loopback address, PKCE challenge and state; the person
  signs in on the site (any way the site's door has), says yes to signing the launcher in as that account, and the
  browser goes back to the launcher's loopback address with a one-use code the launcher trades for its token.
- /code: the person, signed in on any device, types the user code a launcher shows (or opens its QR code's address,
  which carries it), sees which launcher asks, and approves or denies it.

Both are form posts with the site's form token, so no other site can answer for the person.
"""

import hmac
import urllib.parse

from starlette.responses import RedirectResponse
from starlette.routing import Route

from opendmt3.server.services import codes
from opendmt3.server.web import strings
from opendmt3.server.web.api import CODE_GUESSES
from opendmt3.server.web.common import _address, _redirect
from opendmt3.server.web.work import threaded

# The launcher's state, as it may come: printable, short.
STATE_MOST = 200


def _asked(params):
    """The launcher's request (redirect_uri, code_challenge, its method, state) when the browser way takes it, else
    None."""
    redirect_uri, challenge = params.get("redirect_uri", ""), params.get("code_challenge", "")
    state = params.get("state", "")
    if params.get("code_challenge_method", "S256") != "S256" or not codes.loopback(redirect_uri):
        return None
    if not codes.CHALLENGE.match(challenge) or not state or len(state) > STATE_MOST or not state.isprintable():
        return None
    return {"redirect_uri": redirect_uri, "code_challenge": challenge, "state": state}


def routes(site):

    def said(request, status, text):
        w = strings.words(site.language(request))
        return site.render(request, "signin_said.html", status=status, user=None, title=w("launcher.title"),
                           text=text)

    async def launcher(request):
        form = await request.form() if request.method == "POST" else None
        return await threaded(_launcher, request, form)

    def _launcher(request, form):
        w = strings.words(site.language(request))
        asked = _asked(form if form is not None else request.query_params)
        if asked is None:
            return said(request, 400, w("launcher.bad"))
        row = site.account(request)
        if row is None:
            # Signed in first, any way this door has, then back here with the launcher's request.
            here = "/signin/launcher?" + urllib.parse.urlencode(dict(asked, code_challenge_method="S256"))
            return _redirect("/signin?next=" + urllib.parse.quote(here, safe=""))
        if form is None:
            return site.render(request, "signin_launcher.html", user=row, asked=asked)
        if not hmac.compare_digest(form.get("csrf", ""), site.csrf(request)):
            return said(request, 400, w("form.expired"))
        connection = site.connect()
        try:
            code = codes.Codes(connection).make_browser(row["id"], asked["code_challenge"], asked["redirect_uri"],
                                                        _address(request))
        finally:
            connection.close()
        back = asked["redirect_uri"] + "?" + urllib.parse.urlencode({"code": code, "state": asked["state"]})
        return RedirectResponse(back, status_code=303)

    async def code(request):
        form = await request.form() if request.method == "POST" else None
        return await threaded(_code, request, form)

    def _code(request, form):
        w = strings.words(site.language(request))
        row = site.account(request)
        if row is None:
            return _redirect("/signin?next=/code")
        if form is None:
            typed = request.query_params.get("user_code", "")
            return site.render(request, "code.html", user=row, typed=codes.user_code_key(typed)[:8], asking=None,
                               error=None)
        if not hmac.compare_digest(form.get("csrf", ""), site.csrf(request)):
            return said(request, 400, w("form.expired"))
        typed, address = form.get("user_code", ""), _address(request)
        if site.code_guesses.count(address) >= CODE_GUESSES:
            return site.render(request, "code.html", status=429, user=row, typed=typed, asking=None,
                               error=w("code.wait"))
        connection = site.connect()
        try:
            store = codes.Codes(connection)
            asking = store.look(typed)
            if asking is None:
                site.code_guesses.add(address)
                return site.render(request, "code.html", status=404, user=row, typed=typed, asking=None,
                                   error=w("code.unknown"))
            if form.get("answer") not in ("allow", "deny"):
                # The launcher that asks, shown before the person answers.
                return site.render(request, "code.html", user=row, typed=codes.shown(codes.user_code_key(typed)),
                                   asking=asking, error=None)
            allow = form["answer"] == "allow"
            store.decide(typed, row["id"] if allow else None)
        finally:
            connection.close()
        return site.render(request, "code_done.html", user=row, allowed=allow)

    return [
        Route("/signin/launcher", launcher, methods=["GET", "POST"]),
        Route("/code", code, methods=["GET", "POST"]),
    ]
