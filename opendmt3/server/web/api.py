"""The API (/api/v1/) that the launcher and other programs use, signed in with a token from POST /api/v1/session (or
a named token made on the Account page: services/tokens.py) and signed out with DELETE /api/v1/session (every page and
action of the site has its twin here: docs/api.md lists them for people, calls.py for programs, as the OpenAPI document
GET /api/v1/openapi.json, and tests/server/test_api.py checks both against these routes), and the open route beside it that
programs read: the launcher's update feed (/updates/). The health check is app.py's.

routes(site) gives create_app (app.py) their routes, in the order the route table has always had them;
api_unknown is how create_app answers a wrong path or method under /api/.

As on the site's pages, a call without a body to read is a plain function (Starlette runs it on a worker thread, so its
queries never run on the event loop the game server shares); one with a JSON body reads it on the loop and hands the
rest to a worker thread, and a password is made or checked through Site.hashed and the sign-in limits as everywhere.
"""

import io
import json
import os
import re
import secrets
import stat

from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route

from opendmt3 import __version__
from opendmt3.server.services import accounts as acc
# A cabinet's name's length (activity.NAME_MOST).
from opendmt3.server.services import activity as act
from opendmt3.server.services import backups as bak
from opendmt3.server.services import cards
from opendmt3.server.services import catalog as cat
# The launcher's browser and code ways (POST /api/v1/session with a code, /api/v1/session/code).
from opendmt3.server.services import codes
from opendmt3.server.services import maintenance
from opendmt3.server.services import notice
from opendmt3.server.services import players as pl
from opendmt3.server.services import songlist, sources
from opendmt3.server.services import tokens as tok
# The worker threads a handler hands its work to, its processor time counted (work.py).
from opendmt3.server.web.work import long, threaded
from opendmt3.server.web import calls, control, launchers, outside, player_pages, upload
# The account's crew and invites in its answer (crew_views.py, the crews' pages' own).
from opendmt3.server.web import crew_views, mode_views
from opendmt3.server.web import session as sess
from opendmt3.server.web import strings
# The password check and what the pages show and do too, which the API gives and takes as JSON (common.py).
from opendmt3.server.web.common import (LICENCE_FACES, _accounts_call, _allowed, _cabinets_for, _card, _check_password,
                                 _delete_backup, _dj, _dj_cards, _dj_places, _download, _installer, _known_cabinets,
                                 _licence_texts, _log, _log_change, _log_counts, _message, _mode_asked, _mode_name,
                                 _modes, _month_rankings, _new_password, _new_records, _plays_file, _plays_log,
                                 _plays_wanted, _rankings, _recent, _reset_plays, _set_maintenance,
                                 _set_notice, _song, _song_number, _songs, _songs_found, _status, _to_look_at, _week_rankings, _levels,
                                 _pattern_asked, _podiums,
                                 _upload_backup, _song_list_state, _song_list_found,
                                 _upload_song_list, LICENCE_PARTS, _own_licence)
# The Status page's lines to look at, in the page's words (a line of its own here: the list above is shared work).
from opendmt3.server.web.common import _address, _digits, _invite, _look_text, _import_outcome, _start_import
# A new server's first steps on the Status tab, their words and their Hide.
from opendmt3.server.web.common import _first_steps, _first_step_text, _hide_first_steps
# The launcher's code way: the players' site's address its page is at.
from opendmt3.server.web.common import _players_address
# The machine, when people play, the requests log, the players' last two weeks, stopping the server and the long jobs,
# as the admin pages show and do them (insights.py).
from opendmt3.server.web import insights
# The data copied to the next start's database (db/copy.py), the Server tab's Copy; the trusted authorities.
from opendmt3.server.db import copy as dbcopy
# A database's fields as the Test and the copy's try read them (a typed one that is no database: refused in words).
from opendmt3.server.db import config as dbconfig
from opendmt3.server import trust
# The Server tab's settings (server_tab.py) and the model's refusals (server/settings.py).
from opendmt3.server import settings as settings_mod
from opendmt3.server.web import server_tab

# What the launcher's update feed holds (GET /updates/{name}), by name: the feed for a channel, a package, or a
# package's signature. Letters, digits, dots, dashes, underscores and plus signs, a letter or digit first: no folder,
# no drive, no stream of a file, no space, no name that begins with a dot; 200 characters at most.
UPDATE_FILE = re.compile(r"(?=.{1,200}\Z)(?:(?P<feed>releases\.[a-z0-9]+\.json)"
                         r"|(?P<signature>[A-Za-z0-9][A-Za-z0-9._+-]*\.nupkg\.sig)"
                         r"|(?P<package>[A-Za-z0-9][A-Za-z0-9._+-]*\.nupkg))")
# Each kind's type as it is handed out: the feed is JSON, a package and a signature are bytes to keep as they are.
UPDATE_TYPES = {"feed": "application/json", "package": "application/octet-stream",
                "signature": "application/octet-stream"}

# How long an API token works (the sign-in cookie's own is SIGN_IN_DAYS, in common.py).
TOKEN_DAYS = 30
# The plays answers (GET /api/v1/plays): the newest this many, as the API has always given.
PLAYS_SHOWN = 50
# What a query's yes is (?everyone=1, ?records=true).
YES = ("1", "true", "yes")
# The methods that only read: all a read-only named token may use.
READS = ("GET", "HEAD")
# A song's and a DJ's own address (not their files'), whatever follows the slash: api_unknown's unknown_song and
# unknown_player for one the routes' number converters did not take.
NO_SUCH_SONG = re.compile(r"/api/v1/songs/[^/]+")
NO_SUCH_DJ = re.compile(r"/api/v1/djs/[^/]+")
# A path with a NUL in it: no file or folder has one, and the system refuses to look one up.
NO_NUL = "a path has no NUL character"
# The most a JSON body sent to the song list's import may be (the route also takes files, so the site's wall leaves its
# body to it).
SMALL_BODY = 64 * 1024


# The helpers below need no Site, so they are plain functions; api_unknown uses the first.
def _error(status, code, message, headers=None):
    # headers: what an error says beside its body (a 429's Retry-After, a 405's Allow).
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status, headers=headers)


def _decoded(data):
    """A JSON object from a body's bytes, or None when they are no JSON object: no text JSON reads (UTF-8, with a byte
    order mark or not, as Starlette's request.json() read it), not JSON, nested past what the decoder takes
    (RecursionError: a body any client could send, answered as unreadable, never as a failure with a traceback in the
    log for each), or JSON of another kind."""
    try:
        body = json.loads(bytes(data))
    except (ValueError, UnicodeDecodeError, RecursionError):
        return None
    return body if isinstance(body, dict) else None


async def _json_object(request):
    """The request's JSON body as a dict, or None when it is not JSON or not an object (_decoded). The site's wall has
    capped the body at its limit before it comes here."""
    return _decoded(await request.body())


class BadField(Exception):
    """A field of a call's JSON body that is not of the kind the call keeps (text where a string goes, true or false
    where a switch goes, a whole number where a number goes): 400 bad_request with the field named, wherever a handler
    raises it (create_app answers it: bad_field). No value is ever turned into another kind (str() of null was "None",
    bool() of "false" an admin's rights)."""


async def bad_field(request, exc):
    """BadField's answer, as every other bad request under /api/ is."""
    return _error(400, "bad_request", str(exc))


def _text(body, key, default=""):
    """A text field of a JSON body: the string sent, `default` when the field is not there; anything else (a number,
    null, a list) is a BadField."""
    value = body.get(key, default)
    if not isinstance(value, str):
        raise BadField("%s is text" % key)
    return value


def _optional_text(body, key):
    """A text field a call may leave out or send as null (it then keeps what is there, or makes its own): the string,
    or None; anything else is a BadField."""
    value = body.get(key)
    if value is not None and not isinstance(value, str):
        raise BadField("%s is text" % key)
    return value


def _flag(body, key, default=False):
    """A switch of a JSON body: true or false as JSON says them, `default` when the field is not there; anything else
    ("false", 0, null) is a BadField."""
    value = body.get(key, default)
    if not isinstance(value, bool):
        raise BadField("%s is true or false" % key)
    return value


def _whole(body, key, required=True):
    """A whole number of a JSON body (JSON's number, never text, a fraction or true/false): the number, None when the
    field is not there (or null) and not required; else a BadField. Its range is the rules' to check (their words)."""
    value = body.get(key)
    if value is None and not required:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise BadField("%s is a whole number" % key)
    return value


def _card_fields(body):
    """The DJ card's fields a call sent (POST /api/v1/me/dj_card and the admin's twin): icon, plate, pattern and skin
    whole numbers, comment text, each left out (or null) to stay as it is; anything else is a BadField."""
    card = {key: _whole(body, key, required=False) for key in cards.CHOICES}
    card["comment"] = _optional_text(body, "comment")
    return card


def _words(request):
    """The words of an answer meant for people (a message to send, a line to look at, a font's faces): English, or
    Korean with ?lang=ko, as the site shows them in either language (strings.py)."""
    return strings.words("ko" if request.query_params.get("lang") == "ko" else "en")


# What a launcher polling with a device code is told before the person decides (RFC 8628's codes and its own words).
CODE_SAID = {"pending": ("authorization_pending", "the person has not answered yet: ask again after the interval"),
             "slow_down": ("slow_down", "asked too soon: wait 5 seconds more between asks"),
             "denied": ("denied", "the person denied this launcher"),
             "expired": ("expired", "the code is past its time or used: ask for a new one")}


# How many codes an address may ask for, and wrong user codes it may type, in ten minutes (app.py's).
CODE_ASKS, CODE_GUESSES = 10, 5


def _refused(refused):
    """The answer of a sign-in a provider decided against (outside.Refused): its status and code, its English
    sentence, and when to try again where it says."""
    headers = {"Retry-After": str(refused.retry)} if refused.retry else None
    return _error(refused.status, refused.code, str(refused.error), headers=headers)


def _waited(held):
    """The 429 of a sign-in the limits hold back (common._check_password's why): its message, and when to try again."""
    return _error(429, "too_many_tries", held[1], headers={"Retry-After": str(held[2])})


# Here rather than in routes(): create_app's 404 and 405 handlers answer with it under /api/.
async def api_unknown(request, exc=None):
    """Under /api/ a wrong path or method answers JSON like every other API error; a wrong method's answer names the
    ones the path takes (Allow)."""
    if getattr(exc, "status_code", 404) == 405:
        return _error(405, "method_not_allowed", "this path does not take %s" % request.method, headers=_allowed(exc))
    # A song's or a DJ's address whose number is no number (-1, abc), which the routes' converters leave to this
    # handler: the same answer as for a number nobody has, so a program checks one code for "no such song".
    path = request.url.path
    if NO_SUCH_SONG.fullmatch(path):
        return _error(404, "unknown_song", "no song with that number on this server")
    if NO_SUCH_DJ.fullmatch(path):
        return _error(404, "unknown_player", "no player with that number on this server")
    return _error(404, "not_found", "no such API path")


def routes(site):
    """The API's routes for one Site, with the update feed. The handlers are made here as closures over the Site, as
    they were in create_app."""

    def _bearer(request):
        """The token the request carries (Authorization: Bearer ...), or ""."""
        header = request.headers.get("authorization", "")
        return header[7:] if header.lower().startswith("bearer ") else ""

    def _signed(request):
        """(the account, what signs it in, the token) for a token that works, else None. A sign-in token (POST
        /api/v1/session; what signs in is its signed values): made here, not too old, of an enabled account, from its
        current password, in the account's round of sign-in tokens (a ban starts the next one), and not ended by a
        sign-out (DELETE /api/v1/session). A named token: _named."""
        token = _bearer(request)
        if token.startswith(tok.PREFIX):
            # A named token, made on the Account page: the database knows it, by a hash.
            return _named(token)
        data = site.signer.unsign(token, TOKEN_DAYS * 86400)
        if not data or data.get("kind") != "api":
            return None
        store = site.accounts()
        try:
            row = store.db.execute("SELECT * FROM accounts WHERE id = ?", (data.get("uid"),)).fetchone()
            if row is None or row["disabled"] or data.get("pw") != sess.password_mark(row["password"]):
                return None
            if data.get("g", 0) != row["token_generation"]:
                # Made before a ban ended every token of the account (tokens from before rounds counted as 0).
                return None
            if store.token_ended(sess.token_id(token)):
                # Signed out with this very token: the account's other tokens go on.
                return None
        finally:
            store.db.close()
        return row, data, token

    def _named(token):
        """(the account, the named token's row with kind "named", the token) for a named token (services/tokens.py)
        the database holds, of an enabled account, else None. Its last use is noted (at most once a minute)."""
        store = site.accounts()
        try:
            tokens = tok.Tokens(store.db)
            found = tokens.check(token)
            if found is None:
                return None
            row = store.db.execute("SELECT * FROM accounts WHERE id = ?", (found["account_id"],)).fetchone()
            if row is None or row["disabled"]:
                # A disabled account's tokens stop; they work again once it is enabled.
                return None
            tokens.touch(found)
        finally:
            store.db.close()
        return row, dict(found, kind="named"), token

    def _caller(request, admin=False, own_id=None):
        """(the caller, None) for a working token that may make this call (an admin's for an admin's call, `admin`),
        else (None, the error to answer). The caller is the account's row as a dict, with `who` (how the change log
        names whoever made a change: the ID, and a named token's name beside it) and `admin` (whether this call may
        use the account's admin rights).

        A named token of the read scope makes GET (and HEAD) calls only, and none of an admin's: 403 read_only for
        any other, and `admin` is never true with it (an admin's part of a call, such as the cabinets' addresses,
        is left out). A sign-in token, or a named token of the write scope, has every right of its account."""
        signed = _signed(request)
        if signed is None:
            return None, _error(401, "sign_in", "sign in first (POST /api/v1/session)")
        row, data, _ = signed
        named = data.get("kind") == "named"
        read_only = named and data["scope"] != "write"
        # A token ending itself (own_id: the token the call ends) may, whatever its scope: it changes nothing else.
        itself = named and own_id is not None and data.get("id") == own_id
        if read_only and request.method not in READS and not itself:
            return None, _error(403, "read_only", str(tok.read_only()))
        if admin and not row["is_admin"]:
            return None, _error(403, "admin_only", "an admin account's token is needed")
        if admin and read_only:
            return None, _error(403, "read_only", str(tok.read_only()))
        caller = dict(row)
        # A launcher's signed call: the Cabinets page shows whose launcher it is.
        _heard(request, row)
        # The change log's name for the caller: "NOVA", or "NOVA (token nightly backup)".
        caller["who"] = "%s (token %s)" % (row["login_id"], data["name"]) if named else row["login_id"]
        caller["admin"] = bool(row["is_admin"]) and not read_only
        return caller, None

    def _new_token(row):
        """A token for the account: tied to its password (a new one ends it) and to its round of sign-in tokens (g: a
        ban ends it), with an id of its own (j), so each sign-in's token differs from the next and a sign-out ends that
        one alone."""
        return site.signer.sign({"kind": "api", "uid": row["id"], "pw": sess.password_mark(row["password"]),
                                 "g": row["token_generation"], "j": secrets.token_urlsafe(12)})

    def _me(row, card=None, crew=None):
        # player: the account's number, as the rankings and GET /api/v1/djs/{player} name it. card: the card number
        # the game logs in with; dj_card: what the game shows on the DJ card (given when made for many at once).
        # card_since: when the card was dealt (None: when the account was made). crew: the crew the account is in
        # (its number, name, emblem and the account's role; None outside one); invites: how many wait for it (both
        # given, as the card, when made for many at once).
        return dict({"login_id": row["login_id"], "dj_name": row["dj_name"], "card": row["card"],
                     "card_since": row["card_since"], "is_admin": bool(row["is_admin"]), "player": row["id"],
                     "dj_card": card if card is not None else _card(site, row)},
                    **(crew if crew is not None else crew_views.mine(site, row["id"])))

    # ------------------------------------------------------------------ the server, signing in and out

    def _heard(request, row=None):
        """A launcher's call (its User-Agent says it, client/remote.py) noted for the admin's Cabinets page: its PC's
        address, its version, and the account when the call is signed (launchers.py). Anything else is not noted."""
        version = launchers.version_of(request.headers.get("user-agent", ""))
        if version is not None:
            site.launchers.heard(_address(request), version, row)

    def api_status(request):
        """What a launcher needs before signing in: that this is openDMT3, its version, the game's port, and whether
        it hands out the launcher's updates (/updates/)."""
        _heard(request)
        return JSONResponse({"server": "openDMT3", "version": __version__, "game_port": site.game_port,
                             "updates": os.path.isfile(os.path.join(site.updates, "releases.win.json")),
                             # The ways in a launcher may offer (the providers that serve its door).
                             "sign_in": outside.sign_in_view(site)})

    def update_file(request):
        """One file of the launcher's update feed (data/updates/), for the connected launchers' Velopack, which
        signs in nowhere: the feed, a package or a package's signature by its plain name (UPDATE_FILE), a file of its
        own right in that folder, with the type its kind has (UPDATE_TYPES). Anything else is not there for anyone:
        another kind of file the folder holds (a copy of the database put there by mistake), a folder, a link, a name
        that reaches above or below."""
        name = request.path_params["name"]
        kind = UPDATE_FILE.fullmatch(name)
        if kind is None:
            return Response("Not Found", status_code=404, media_type="text/plain")
        path = os.path.join(site.updates, name)
        try:
            # The file itself, never what a link at that name points to.
            regular = stat.S_ISREG(os.lstat(path).st_mode)
        except (OSError, ValueError):
            regular = False
        if not regular:
            return Response("Not Found", status_code=404, media_type="text/plain")
        # Its type from its kind, never guessed from the name by this PC's own table (a package came as text/plain),
        # and never guessed again by a browser.
        return FileResponse(path, media_type=UPDATE_TYPES[kind.lastgroup],
                            headers={"X-Content-Type-Options": "nosniff"})

    async def api_session(request):
        """POST: sign in, for the account and a token. DELETE: sign out, ending the token sent (only that one)."""
        if request.method == "DELETE":
            return await threaded(_sign_out, request)
        body = await _json_object(request)
        if body is None:
            return _error(400, "bad_request", "send JSON: {\"login_id\": ..., \"password\": ...}")
        if "code" in body or "device_code" in body:
            # The launcher's browser or code way: a code the site's page made, in place of a password.
            return await threaded(_by_code, request, body)
        # Text alone (BadField otherwise), before any password is checked: never counted as a wrong one.
        login_id, password = _text(body, "login_id").strip(), _text(body, "password")
        # Checked after the body is read and right before the password, which counts as wrong until it is checked:
        # tries sent at once cannot all slip under the limit (_check_password).
        try:
            row, held = await _check_password(site, request, login_id, password, way="launcher")
        except outside.Refused as e:
            # What a sign-in provider decided (held for an admin, outside its groups) or a directory not answering.
            return _refused(e)
        if held:
            return _waited(held)
        if row is None:
            # A banned account's own password: the launcher is told why (anyone else gets the one answer for all).
            reason = await long(control.ban_note, site, login_id, password)
            if reason is not None:
                # The reason in the sentence too: a launcher older than 0.4.0 shows the server's sentence as it is
                # (this one reads reason and says it in its own words).
                return JSONResponse({"error": {"code": "banned", "message": "this account is banned: %s" % reason,
                                               "reason": reason}}, status_code=403)
            return _error(401, "wrong_sign_in", "that ID and password do not match an account")
        # A launcher signing in: the Cabinets page shows whose it is from now.
        _heard(request, row)
        # The account's card (a look at its plays) on a worker thread.
        return await threaded(lambda: JSONResponse(dict(_me(row), token=_new_token(row))))

    def _by_code(request, body):
        """POST /api/v1/session with a code (services/codes.py): the browser way's {"code", "code_verifier",
        "redirect_uri"}, or the code way's {"device_code"}, answered as a password's sign-in is once it works."""
        connection = site.connect()
        try:
            store = codes.Codes(connection)
            if "device_code" in body:
                said, account_id = store.poll(_text(body, "device_code"))
                if said != "approved":
                    code, message = CODE_SAID[said]
                    return _error(400, code, message)
            else:
                account_id = store.redeem_browser(_text(body, "code"), _text(body, "code_verifier"),
                                                  _text(body, "redirect_uri"))
            row = connection.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone() if (
                account_id is not None) else None
        finally:
            connection.close()
        if row is None or row["disabled"]:
            return _error(401, "wrong_code", "that code signs nobody in: used, past its time, or for another launcher")
        _heard(request, row)
        return JSONResponse(dict(_me(row), token=_new_token(row)))

    async def api_session_code(request):
        """POST: a code for the launcher's code way: its device code, the user code the person types at /code, the
        addresses to show (and draw as a QR code), how often to ask, and for how long."""
        return await threaded(_session_code, request)

    def _session_code(request):
        address = _address(request)
        if site.code_asks.count(address) >= CODE_ASKS:
            return _error(429, "too_many_tries", "too many codes asked from this address; wait a few minutes",
                          headers={"Retry-After": "600"})
        site.code_asks.add(address)
        connection = site.connect()
        try:
            device, user = codes.Codes(connection).make_device(address, launchers.version_of(
                request.headers.get("user-agent", "")))
        finally:
            connection.close()
        page = _players_address(site, request)[0].rstrip("/") + "/code"
        return JSONResponse({"device_code": device, "user_code": user, "address": page,
                             "address_with_code": page + "?user_code=" + user, "interval": codes.INTERVAL,
                             "expires_in": codes.DEVICE_SECONDS})

    async def api_session_code_approve(request):
        """POST {"user_code", "allow"}: the signed-in person's answer to a launcher's code."""
        body = await _json_object(request)
        return await threaded(_session_code_approve, request, body)

    def _session_code_approve(request, body):
        row, refused = _caller(request)
        if refused:
            return refused
        if body is None:
            return _error(400, "bad_request", "send JSON: {\"user_code\", \"allow\": true or false}")
        typed, allow = _text(body, "user_code"), _flag(body, "allow", True)
        address = _address(request)
        if site.code_guesses.count(address) >= CODE_GUESSES:
            return _error(429, "too_many_tries", "too many wrong codes from this address; wait a few minutes",
                          headers={"Retry-After": "600"})
        connection = site.connect()
        try:
            store = codes.Codes(connection)
            asking = store.look(typed)
            if asking is None or not store.decide(typed, row["id"] if allow else None):
                site.code_guesses.add(address)
                return _error(404, "unknown_code", "no launcher waits with that code")
        finally:
            connection.close()
        return JSONResponse({"approved": allow, "launcher": {"address": asking.address, "version": asking.version,
                                                            "made_at": asking.made_at}})

    def _sign_out(request):
        """The token sent stops working now (the launcher's Sign out); the account's other tokens, a launcher's on
        another PC, and its sign-ins on the site go on. Its id is kept until it would have expired anyway. A named
        token is revoked as DELETE /api/v1/tokens/{id} does it (a change: not with a read-only one)."""
        signed = _signed(request)
        if signed is None:
            return _error(401, "sign_in", "sign in first (POST /api/v1/session)")
        row, data, token = signed
        if data.get("kind") == "named":
            # Revoked as DELETE /api/v1/tokens/{id} does it, a read-only token too: it ends itself alone.
            caller, refused = _caller(request, own_id=data["id"])
            if refused:
                return refused
            store = site.accounts()
            try:
                tok.Tokens(store.db).revoke(caller, data["id"], who=caller["who"])
            finally:
                store.db.close()
            return JSONResponse({"signed_out": True})
        store = site.accounts()
        try:
            store.end_token(sess.token_id(token), row["id"], int(data["t"]) + TOKEN_DAYS * 86400)
        finally:
            store.db.close()
        return JSONResponse({"signed_out": True})

    def api_openapi(request):
        """The OpenAPI document of every call (calls.py): open to anyone, as it holds no data, only what the API takes
        and gives."""
        return JSONResponse(calls.openapi(__version__))

    def api_licenses(request):
        """The Licenses page: openDMT3's own licence (its text when the server has it beside the package), the parts
        the server and what it hands out are made with, each with what it is used for and its licence, and the fonts
        the site serves, each licence with the faces it covers and its text in full. Open to anyone, as the page is."""
        w, texts = _words(request), _licence_texts()
        return JSONResponse({"own": {"name": "MIT License", "text": _own_licence()},
                             "parts": [{"part": part, "used_for": w(use), "license": w(licence)}
                                       for part, use, licence in LICENCE_PARTS],
                             "licenses": [{"name": w("licenses.ofl"), "faces": [w(face) for face in faces],
                                           "text": texts[key]} for key, faces in LICENCE_FACES]})

    # ------------------------------------------------------------------------------- your account

    async def api_me_or_delete(request):
        """GET: the account; DELETE: the account deleted (api_me_delete)."""
        if request.method == "DELETE":
            return await api_me_delete(request)
        return await threaded(api_me, request)

    def api_me(request):
        row, refused = _caller(request)
        if refused:
            return refused
        return JSONResponse(_me(row))

    async def api_me_password(request):
        """POST {"password": current, "new_password": ...}: a new password and card; the answer has a new token
        (the old ones end with the old password)."""
        row, refused = await threaded(_caller, request)
        if refused:
            return refused
        body = await _json_object(request)
        if body is None:
            return _error(400, "bad_request", "send JSON: {\"password\": ..., \"new_password\": ...}")
        # Text alone, both of them, before the current one is checked.
        current, new = _text(body, "password"), _text(body, "new_password")
        # The current password is checked like a sign-in: the same limits, on a worker thread.
        checked, held = await _check_password(site, request, row["login_id"], current)
        if held:
            return _waited(held)
        if checked is None:
            return _error(403, "wrong_password", "the current password is not right")
        try:
            await site.hashed(_accounts_call, site, "set_password", row["login_id"], new, who=row["who"])
        except acc.AccountError as e:
            return _error(400, "refused", str(e))

        def answer():
            # The account as it is now, its card and a new token, on a worker thread.
            fresh = _accounts_call(site, "by_login", row["login_id"])
            return JSONResponse(dict(_me(fresh), token=_new_token(fresh)))
        return await threaded(answer)

    async def api_me_card(request):
        """POST {"password": current}: the account moved to a new card (the Platinum Crew service's card transfer): its
        old card stops logging in at once; the answer is the account with its new card. Its tokens go on (the
        launcher takes the new card at its next PLAY)."""
        row, refused = await threaded(_caller, request)
        if refused:
            return refused
        body = await _json_object(request)
        if body is None:
            return _error(400, "bad_request", "send JSON: {\"password\": ...}")
        # The current password is checked like a sign-in: the same limits, on a worker thread.
        checked, held = await _check_password(site, request, row["login_id"], _text(body, "password"))
        if held:
            return _waited(held)
        if checked is None:
            return _error(403, "wrong_password", "the current password is not right")

        def moved():
            # The new card dealt and the old one retired, then the account as it is now, on a worker thread.
            _accounts_call(site, "move_card", row["login_id"], "moved", who=row["who"])
            return JSONResponse(_me(_accounts_call(site, "by_login", row["login_id"])))
        return await threaded(moved)

    async def api_me_dj_name(request):
        """POST {"dj_name": ...}: the name on the DJ card and the site."""
        body = await _json_object(request)
        return await threaded(_me_dj_name, request, body)

    def _me_dj_name(request, body):
        """api_me_dj_name on a worker thread, with its body read."""
        row, refused = _caller(request)
        if refused:
            return refused
        if body is None:
            return _error(400, "bad_request", "send JSON: {\"dj_name\": ...}")
        store = site.accounts()
        try:
            try:
                store.set_dj_name(row["login_id"], _text(body, "dj_name").strip(), who=row["who"])
            except acc.AccountError as e:
                return _error(400, "refused", str(e))
            fresh = store.by_login(row["login_id"])
        finally:
            store.db.close()
        return JSONResponse(_me(fresh))

    async def api_me_dj_card(request):
        """POST {"icon", "plate", "pattern", "comment", "skin"} (any of them): the DJ card the game shows from the next
        login. Numbers come from GET /api/v1/dj_cards."""
        body = await _json_object(request)
        return await threaded(_me_dj_card, request, body)

    def _me_dj_card(request, body):
        """api_me_dj_card on a worker thread, with its body read."""
        row, refused = _caller(request)
        if refused:
            return refused
        if body is None:
            return _error(400, "bad_request", "send JSON: {\"icon\": ..., \"plate\": ..., \"pattern\": ..., \"comment\": ..., "
                                              "\"skin\": ...}")
        # Each of its own kind (BadField otherwise); one left out (or null) stays as it is.
        card = _card_fields(body)
        store = site.accounts()
        try:
            try:
                store.set_card(row["login_id"], cards.load(site.data_dir), who=row["who"], **card)
            except cards.CardError as e:
                return _error(400, "refused", str(e))
            fresh = store.by_login(row["login_id"])
        finally:
            store.db.close()
        return JSONResponse(_me(fresh))

    async def api_tokens(request):
        """GET: the caller's named tokens, newest first (never the tokens themselves). POST {"name", "scope"}: a new
        one for the caller's account, the token itself in this answer only, as the Account page shows it once."""
        body = await _json_object(request) if request.method == "POST" else None
        return await threaded(_tokens, request, body)

    def _tokens(request, body):
        """api_tokens on a worker thread, with a POST's body read."""
        row, refused = _caller(request)
        if refused:
            return refused
        store = site.accounts()
        try:
            tokens = tok.Tokens(store.db)
            if request.method == "POST":
                if body is None:
                    return _error(400, "bad_request", "send JSON: {\"name\": ..., \"scope\": \"read\" or \"write\"}")
                try:
                    made, token = tokens.make(row, _text(body, "name"), _text(body, "scope"), who=row["who"])
                except tok.TokenError as e:
                    # A name too long or empty, a scope that is neither, too many tokens: the reason in words.
                    return _error(400, "refused", str(e))
                return JSONResponse(dict(made, token=token), status_code=201)
            return JSONResponse({"tokens": tokens.all(row["id"])})
        finally:
            store.db.close()

    def api_token(request):
        """DELETE: one of the caller's named tokens revoked for good (it may be the one calling: a read-only token may
        end itself, never another), as the Account page's Revoke does."""
        row, refused = _caller(request, own_id=request.path_params["id"])
        if refused:
            return refused
        token_id = request.path_params["id"]
        store = site.accounts()
        try:
            name = tok.Tokens(store.db).revoke(row, token_id, who=row["who"])
        except tok.TokenError as e:
            # Not one of the caller's: revoked already, never made, or another account's.
            return _error(404, "unknown_token", str(e))
        finally:
            store.db.close()
        return JSONResponse({"revoked": token_id, "name": name})

    def api_dj_cards(request):
        """The DJ card's choices this server has pictures for (read from the owner's game files), each with the
        grade the game gives it, the note skins, and the comment's length."""
        _, refused = _caller(request)
        if refused:
            return refused
        tables = cards.load(site.data_dir)
        return JSONResponse({kind: tables.get(kind, []) for kind in cards.CHOICES} | {"comment_max": cards.COMMENT_MAX})

    def api_card_picture(request):
        """A choice's picture, for programs signed in with a token (the site's own pages use /cards/)."""
        _, refused = _caller(request)
        if refused:
            return refused
        # A DJ card's kinds only (a crew emblem's picture has its own call).
        kind = request.path_params["kind"]
        path = cards.picture(site.data_dir, kind, request.path_params["number"]) if kind in cards.CHOICES else None
        if path is None:
            return _error(404, "not_found", "no such picture")
        return FileResponse(path, media_type="image/png")

    def api_crew_emblems(request):
        """A crew emblem's choices this server has pictures for (read from the owner's game files with the DJ cards),
        each with the grade the game gives it: its plates and the patterns drawn over them."""
        _, refused = _caller(request)
        if refused:
            return refused
        tables = cards.load(site.data_dir)
        return JSONResponse({"plate": tables.get("crew_plate", []), "pattern": tables.get("crew_pattern", [])})

    def api_crew_emblem_picture(request):
        """An emblem choice's picture, for programs signed in with a token (the site's own pages use /cards/)."""
        _, refused = _caller(request)
        if refused:
            return refused
        kind = {"plate": "crew_plate", "pattern": "crew_pattern"}.get(request.path_params["kind"])
        path = cards.picture(site.data_dir, kind, request.path_params["number"]) if kind else None
        if path is None:
            return _error(404, "not_found", "no such picture")
        return FileResponse(path, media_type="image/png")

    # ------------------------------------------------------------------- records: plays, rankings, songs, DJs

    async def api_plays(request):
        """GET (and HEAD): Home's lists: the caller's newest plays, or everyone's (?everyone=1), each marked when it
        beat its player's best on the chart (NEW), with how many there are in all; or the newest records (?records=1).
        DELETE: an admin resets every play, as the Players tab's Reset every play does (the database backed up first,
        on a thread of the long work's own)."""
        if request.method == "DELETE":
            return await long(_reset_every_play, request)
        return await threaded(_plays, request)

    def _plays(request):
        """api_plays' lists on their thread."""
        row, refused = _caller(request)
        if refused:
            return refused
        if request.query_params.get("records") in YES:
            # The plays that beat their player's best on a chart, enabled players only, newest first.
            return JSONResponse({"plays": _new_records(site, PLAYS_SHOWN)})
        everyone = request.query_params.get("everyone") in YES
        plays, total = _recent(site, None if everyone else row["id"], PLAYS_SHOWN)
        return JSONResponse({"plays": plays, "total": total})

    def _reset_every_play(request):
        """DELETE /api/v1/plays: every player's plays go, the database backed up first (common._reset_plays): how
        many went and the backup that keeps them."""
        row, refused = _caller(request, admin=True)
        if refused:
            return refused
        try:
            gone, kept = _reset_plays(site, row["who"])
        except bak.BackupError as e:
            return _backup_refused(e)
        return JSONResponse({"plays": gone, "kept_as": kept})

    def api_rankings(request):
        """A mode's ranking by total, by the best 30's average, this week's, or this month's (with the first three of
        the months before it), as the Rankings page shows it; Home's top DJs are its first rows by total."""
        _, refused = _caller(request)
        if refused:
            return refused
        modes = _modes(site)
        mode = _mode_asked(request.query_params.get("mode"), modes)
        if mode is None:
            return _error(400, "bad_request", "mode is a number from 0 to 255 (0 is STAR)")
        by = request.query_params.get("by", "total")
        if by not in ("total", "best30", "week", "month"):
            return _error(400, "bad_request", "by is total, best30, week or month")
        answer = {"mode": mode, "name": _mode_name(mode), "modes": modes, "by": by}
        if by == "month":
            # This calendar month on the server's clock, and each month before it that anybody played in.
            month = _month_rankings(site, mode)
            return JSONResponse(dict(answer, rows=month["rows"], start=month["start"], past=month["past"]))
        if by == "week":
            # This week, from its Monday at midnight on the server's clock.
            week = _week_rankings(site, mode)
            return JSONResponse(dict(answer, rows=week["rows"], start=week["start"]))
        return JSONResponse(dict(answer, rows=_rankings(site, mode, by)))

    def api_rankings_levels(request):
        """The ranking by level, then the experience in it, as the Rankings page's LEVEL shows it: every enabled DJ with
        experience (none before the server read the game's table of levels)."""
        _, refused = _caller(request)
        if refused:
            return refused
        return JSONResponse({"rows": _levels(site)})

    def api_rankings_songs(request):
        """Each song's podium on one pattern of a mode, as the Rankings page's By song shows it (?q= narrows the songs
        as Find does)."""
        _, refused = _caller(request)
        if refused:
            return refused
        modes = _modes(site)
        mode = _mode_asked(request.query_params.get("mode"), modes)
        if mode is None:
            return _error(400, "bad_request", "mode is a number from 0 to 255 (0 is STAR)")
        pattern = _pattern_asked(request.query_params.get("pattern"), mode)
        if pattern is None:
            return _error(400, "bad_request", "pattern is 1, 2, 3 or 4")
        songs = _podiums(site, mode, pattern) if modes else []
        return JSONResponse({"mode": mode, "name": _mode_name(mode), "modes": modes, "pattern": pattern,
                             "songs": _songs_found(songs, request.query_params.get("q", "").strip()),
                             "total": len(songs)})

    def api_songs(request):
        """Every song with what was played (or every CLUB set: ?kind=sets), or those Find leaves (?q=), and how many there
        are in all."""
        _, refused = _caller(request)
        if refused:
            return refused
        kind = request.query_params.get("kind") or "songs"
        if kind not in ("songs", "sets"):
            return _error(400, "bad_request", "kind is songs or sets")
        rows = _songs(site, kind == "sets")
        return JSONResponse({"songs": _songs_found(rows, request.query_params.get("q", "").strip()),
                             "total": len(rows)})

    def api_song(request):
        _, refused = _caller(request)
        if refused:
            return refused
        number = _song_number(request)
        song = _song(site, number) if number is not None else None
        if song is None:
            return _error(404, "unknown_song", "no song with that number on this server")
        return JSONResponse(song)

    def api_jacket(request):
        """A song's picture, as the site's pages show it (/jackets/), read from the owner's own game files."""
        _, refused = _caller(request)
        if refused:
            return refused
        number = _song_number(request)
        path = cat.jacket_path(site.data_dir, number) if number is not None else None
        if path is None:
            return _error(404, "not_found", "no such picture")
        return FileResponse(path, media_type="image/png")

    def api_records(request):
        """A DJ's page: their card, numbers, best scores, recent plays, activity, their place in each mode, what they did
        in the crew modes, and their crew (with the caller's own crew when the caller leads one that may ask this DJ in
        now)."""
        row, refused = _caller(request)
        if refused:
            return refused
        player = request.path_params["player"]
        dj = _dj(site, player) if player < 2 ** 63 else None
        if dj is None:
            return _error(404, "unknown_player", "no player with that number on this server")
        # Where they stand in each mode's ranking by total, and their crew, as the DJ page shows them.
        return JSONResponse(dict(dj, places=_dj_places(site, dj["player"]), modes=mode_views.dj_modes(site, dj["player"]),
                                 **crew_views.dj_crew(site, dj["player"], row["id"])))

    # ------------------------------------------------------------------------------------- downloads

    def api_download(request):
        """The Download page: the installer's facts (None without one), the address the launcher asks for and the
        name the installer is handed out under, both from the address this request came to."""
        _, refused = _caller(request)
        if refused:
            return refused
        return JSONResponse(_download(site, request))

    def api_installer(request):
        """The installer with this server on its end, as /download/windows hands it out."""
        _, refused = _caller(request)
        if refused:
            return refused
        answer = _installer(site, request)
        if answer is None:
            return _error(404, "no_installer", "this server has no installer to hand out")
        return answer

    # ------------------------------------------------------------------------------------ the players

    async def api_players(request):
        """GET: every account. POST: an account made, with its password (made when none is sent) and the message
        to send the player, as the admin's Players page gives them."""
        if request.method != "POST":
            return await threaded(_players_listed, request)
        row, refused = await threaded(_caller, request, True)
        if refused:
            return refused
        body = await _json_object(request)
        if body is None:
            return _error(400, "bad_request", "send JSON: {\"login_id\": ..., \"password\": ..., \"dj_name\": ...}")
        # Each of its own kind (BadField otherwise): the ID text, the password and the DJ name text or left out (or
        # null), the admin's rights true or false (left out: none).
        login_id = _text(body, "login_id")
        typed, dj_name = _optional_text(body, "password"), _optional_text(body, "dj_name")
        is_admin = _flag(body, "is_admin")
        # The password sent, or one the server makes when none is (as the site's form does).
        password = typed if typed else _new_password()
        try:
            # Hashed on a worker thread (Site.hashed), as every password is.
            made = await site.hashed(_accounts_call, site, "create", login_id.strip().upper(), password,
                                     dj_name or None, is_admin=is_admin, who=row["who"])
        except acc.AccountError as e:
            return _error(400, "refused", str(e))
        # The password this once, and what the player needs, ready to send (the card made on a worker thread).
        return await threaded(lambda: JSONResponse(
            dict(_me(made), password=password,
                 message=_message(site, request, _words(request), made["login_id"], password)),
            status_code=201))

    def _players_listed(request):
        """GET /api/v1/players on a worker thread: every account with its DJ card and its last two weeks, sorted as
        the Players tab sorts them (?sort=, ?order=; by ID unless asked otherwise, as the API has always listed
        them)."""
        row, refused = _caller(request, admin=True)
        if refused:
            return refused
        rows, sort, order, start, _ = insights.players_rows(site, request.query_params.get("sort") or "id",
                                                            request.query_params.get("order"))
        # Every player's DJ card at once: one query over the plays (kept until the plays change), the tables and the
        # song list read once.
        dj_cards = _dj_cards(site, rows)
        # And every player's crew and invites at once, as their cards.
        crews = crew_views.for_accounts(site)
        nothing = {"crew": None, "invites": 0}
        return JSONResponse({"players": [dict(_me(r, dj_cards[r["id"]], crews.get(r["id"], nothing)),
                                              disabled=bool(r["disabled"]),
                                              last_login=r["last_login"], last_play=r["last_play"], plays=r["plays"],
                                              days=list(r["days"])) for r in rows],
                             "sort": sort, "order": order, "days_from": start})

    def api_players_file(request):
        """Every player as the Players tab's CSV file."""
        _, refused = _caller(request, admin=True)
        if refused:
            return refused
        return insights.players_file(site)

    def _player_named(request):
        """(the admin calling, the ID the path names, None) when an admin's token names an account that is there,
        else (None, None, the error to answer), on a worker thread."""
        row, refused = _caller(request, admin=True)
        if refused:
            return None, None, refused
        login_id = request.path_params["login_id"].upper()
        if _accounts_call(site, "by_login", login_id) is None:
            return None, None, _error(404, "unknown_player", "no player with that ID on this server")
        return row, login_id, None

    def _on_player(request, change):
        """An admin's change to the account the path names, on a worker thread: an admin's token, an account with that
        ID, then change(store, login_id, admin) answers. An account rule's refusal answers 400 with its reason."""
        row, login_id, refused = _player_named(request)
        if refused:
            return refused
        store = site.accounts()
        try:
            try:
                return change(store, login_id, row)
            except acc.AccountError as e:
                return _error(400, "refused", str(e))
        finally:
            store.db.close()

    async def api_player_password(request):
        """A new password (and card) the server makes, with the message to send the player."""
        row, login_id, refused = await threaded(_player_named, request)
        if refused:
            return refused
        password = _new_password()
        try:
            await site.hashed(_accounts_call, site, "set_password", login_id, password, who=row["who"])
        except acc.AccountError as e:
            return _error(400, "refused", str(e))
        return JSONResponse({"login_id": login_id, "password": password,
                             "message": _message(site, request, _words(request), login_id, password)})

    def api_player_disabled(request):
        """POST .../disable or .../enable (the path's last word). The only enabled admin is never disabled."""
        disable = request.url.path.rsplit("/", 1)[1] == "disable"

        def change(store, login_id, admin):
            store.set_disabled(login_id, disable, who=admin["who"])
            return JSONResponse({"login_id": login_id, "disabled": disable})
        return _on_player(request, change)

    def api_player_admin(request):
        """POST: give the account admin rights; DELETE: take them. The only enabled admin keeps theirs."""
        give = request.method == "POST"

        def change(store, login_id, admin):
            store.set_admin(login_id, give, who=admin["who"])
            return JSONResponse({"login_id": login_id, "is_admin": give})
        return _on_player(request, change)

    async def api_player_dj_name(request):
        """POST {"dj_name": ...}: the player's DJ name, by the rules of their own (POST /api/v1/me/dj_name)."""
        body = await _json_object(request)

        def change(store, login_id, admin):
            if body is None:
                return _error(400, "bad_request", "send JSON: {\"dj_name\": ...}")
            name = _text(body, "dj_name").strip()
            store.set_dj_name(login_id, name, who=admin["who"])
            return JSONResponse({"login_id": login_id, "dj_name": name})
        return await threaded(_on_player, request, change)

    async def api_player_plays(request):
        """DELETE: the player's plays go, the database backed up first, as the Players tab's Reset plays does; the
        account, its DJ card and its settings stay. On a thread of the long work's own (the backup copies the
        database)."""
        def change(store, login_id, admin):
            try:
                gone, kept = _reset_plays(site, admin["who"], store.by_login(login_id))
            except bak.BackupError as e:
                return _backup_refused(e)
            return JSONResponse({"login_id": login_id, "plays": gone, "kept_as": kept})
        return await long(_on_player, request, change)

    def api_player_delete(request):
        """The account goes, and its plays with it; never the caller's own."""
        def change(store, login_id, admin):
            if login_id == admin["login_id"]:
                return _error(400, "refused", "an admin cannot delete their own account")
            store.delete(login_id, who=admin["who"])
            return JSONResponse({"deleted": login_id})
        return _on_player(request, change)

    # ------------------------------------------------------- the admin's control of one player (control.py)

    def api_player(request):
        """GET: everything the admin's page of the player shows (control.state). DELETE: the account goes."""
        if request.method == "DELETE":
            return api_player_delete(request)
        row, login_id, refused = _player_named(request)
        if refused:
            return refused
        return JSONResponse(control.state(site, login_id))

    def _controlled(request, body, pick):
        """An admin's change of control.ACTIONS to the player the path names, on a worker thread: pick(body) gives
        (the action, its values) or an error answer; the answer is the player's state after it."""
        row, login_id, refused = _player_named(request)
        if refused:
            return refused
        if body is None:
            return _error(400, "bad_request", "send a JSON object")
        picked = pick(body)
        if not isinstance(picked, tuple):
            return picked
        action, values = picked
        try:
            control.change(site, row["who"], login_id, action, values)
        except (pl.PlayerError, acc.AccountError, cards.CardError) as e:
            return _error(400, "refused", str(e))
        return JSONResponse(control.state(site, login_id))

    async def api_player_points(request):
        """POST {"amount"} sets the balance, {"add"} adds (below 0: takes), {"unlimited": true|false} switches it."""
        body = await _json_object(request)

        def pick(body):
            # One change a call, as the guide says: two at once were both kept, or one was left out in silence.
            given = [key for key in ("amount", "add", "unlimited") if key in body]
            if len(given) != 1:
                return _error(400, "bad_request", "send one of: {\"amount\": ...}, {\"add\": ...} or "
                                                  "{\"unlimited\": ...}")
            if given == ["unlimited"]:
                return ("unlimited_on" if _flag(body, "unlimited") else "unlimited_off"), {}
            # A whole number as JSON gives it; its range is the rules' (their words).
            return ("points_add" if given == ["add"] else "points_set"), {"amount": _whole(body, given[0])}
        return await threaded(_controlled, request, body, pick)

    async def api_player_level(request):
        """POST {"level"}: the level the game shows set; DELETE: back to the level of the stages cleared."""
        body = await _json_object(request) if request.method == "POST" else {}
        return await threaded(_controlled, request, body,
                              lambda b: ("level_set", {"level": _whole(b, "level")}) if request.method == "POST"
                              else ("level_clear", {}))

    async def api_player_ban(request):
        """POST {"reason"}: the player banned with the reason they are shown; DELETE: the ban lifted."""
        body = await _json_object(request) if request.method == "POST" else {}
        return await threaded(_controlled, request, body,
                              lambda b: ("ban", {"reason": _text(b, "reason")}) if request.method == "POST"
                              else ("unban", {}))

    async def api_player_dj_card(request):
        """POST any of {"icon", "plate", "pattern", "comment", "skin"}: the player's DJ card, by their own rules."""
        body = await _json_object(request)
        # Each field of its own kind (BadField otherwise), as the player's own call takes them.
        return await threaded(_controlled, request, body,
                              lambda b: ("card", {k: v for k, v in _card_fields(b).items() if v is not None}))

    def api_player_picture(request):
        """DELETE: the player's picture taken away."""
        return _controlled(request, {}, lambda b: ("picture_clear", {}))

    def api_player_card(request):
        """POST: the player moved to a new card by an admin (control.change: card_move); the old card stops logging in
        at once."""
        return _controlled(request, {}, lambda b: ("card_move", {}))

    async def api_players_points(request):
        """POST {"add", "login_ids"}: MAX points added to (or taken from) many players at once, every player without
        login_ids; each balance stays within its range."""
        row, refused = await threaded(_caller, request, True)
        if refused:
            return refused
        body = await _json_object(request)
        if body is None or "add" not in body:
            return _error(400, "bad_request", "send JSON: {\"add\": ..., \"login_ids\": [...]}")
        # A whole number as JSON gives it (BadField otherwise).
        add = _whole(body, "add")
        ids = body.get("login_ids")
        if ids is not None and (not isinstance(ids, list) or not all(isinstance(i, str) for i in ids)):
            return _error(400, "bad_request", "login_ids is a list of IDs")

        def work():
            connection = site.connect()
            try:
                done = pl.Players(connection).add_points(None if ids is None else [i.upper() for i in ids],
                                                         add, who=row["who"])
            except pl.PlayerError as e:
                if e.key == "error.player.unknown":
                    return _error(404, "unknown_player", str(e))
                return _error(400, "refused", str(e))
            finally:
                connection.close()
            return JSONResponse({"players": done})
        return await threaded(work)

    # ------------------------------------------------------- the account area's own (player_pages.py)

    async def api_me_picture(request):
        """POST: a new picture, the request's body itself (at most PICTURE_UPLOAD_MOST bytes, read as it comes);
        DELETE: none. The answer is the account."""
        row, refused = await threaded(_caller, request)
        if refused:
            return refused
        if request.method == "DELETE":
            await threaded(player_pages.clear_picture, site, row)
        else:
            if upload.declared_too_large(request, pl.PICTURE_UPLOAD_MOST):
                return _error(413, "too_large", str(pl.picture_too_large()))
            data = io.BytesIO()
            try:
                await upload.body_to(request, data, pl.PICTURE_UPLOAD_MOST, too_large=pl.picture_too_large)
                await threaded(player_pages.keep_picture, site, row, data.getvalue())
            except pl.PlayerError as e:
                return _error(413 if e.key == "error.player.picture.size" else 400,
                              "too_large" if e.key == "error.player.picture.size" else "refused", str(e))
        fresh = await threaded(_accounts_call, site, "by_login", row["login_id"])
        return await threaded(lambda: JSONResponse(dict(_me(fresh), picture=fresh["picture"])))

    def api_dj_picture(request):
        """A player's picture by their number (the site's own: the game shows its icon)."""
        _, refused = _caller(request)
        if refused:
            return refused
        player = request.path_params["player"]
        path = control.picture_file(site, player) if player < 2 ** 63 else None
        if path is None:
            return _error(404, "not_found", "no such picture")
        return FileResponse(path, media_type="image/png")

    def api_me_sign_ins(request):
        """DELETE: every sign-in on the site ends (the site's own sign-out of all of them); the launcher's tokens and
        this one go on."""
        row, refused = _caller(request)
        if refused:
            return refused
        store = site.accounts()
        try:
            store.end_sign_ins(row["id"])
            store._log(row["who"], "signed %s out everywhere else" % row["login_id"], row["login_id"])
        finally:
            store.db.close()
        return JSONResponse({"signed_out": True})

    async def api_me_delete(request):
        """DELETE {"password"}: the caller's own account deleted, its plays and picture with it. Never the server's only
        enabled admin."""
        row, refused = await threaded(_caller, request)
        if refused:
            return refused
        body = await _json_object(request)
        if body is None:
            return _error(400, "bad_request", "send JSON: {\"password\": ...}")
        # Text alone (BadField otherwise), before it is checked.
        checked, held = await _check_password(site, request, row["login_id"], _text(body, "password"))
        if held:
            return _waited(held)
        if checked is None:
            return _error(403, "wrong_password", "the password is not right")

        def work():
            store = site.accounts()
            try:
                if store.leaves_no_admin(row["login_id"]):
                    return _error(400, "refused", "the server's only enabled admin keeps their account")
                if row["picture"]:
                    pl.Players(store.db).clear_picture(row["login_id"], site.data_dir, who=row["who"])
                store.delete(row["login_id"], who=row["who"])
            finally:
                store.db.close()
            return JSONResponse({"deleted": row["login_id"]})
        return await threaded(work)

    # ----------------------------------------------------------------- cabinets, status, notice, logs

    def api_cabinets(request):
        row, refused = _caller(request)
        if refused:
            return refused
        if request.query_params.get("all") == "1":
            # Every cabinet seen: the admin's Cabinets tab (an admin's call, so a read-only token is refused it too).
            if not row["is_admin"]:
                return _error(403, "admin_only", "an admin account's token is needed")
            if not row["admin"]:
                return _error(403, "read_only", str(tok.read_only()))
            return JSONResponse({"cabinets": _known_cabinets(site)})
        # A player gets who plays on each; an admin the addresses and login IDs too (Home's cabinets), unless the
        # token is read-only.
        return JSONResponse({"cabinets": _cabinets_for(site, dict(row, is_admin=row["admin"]))})

    def api_launchers(request):
        """The launchers that signed in to this server's API since it started (launchers.py), the one heard last first,
        and the count of calls that named a launcher without a sign-in: the admin's Cabinets page's twin. An admin's
        call (a read-only token may make it: it changes nothing)."""
        row, refused = _caller(request)
        if refused:
            return refused
        if not row["is_admin"]:
            return _error(403, "admin_only", "an admin account's token is needed")
        return JSONResponse({"launchers": site.launchers.view(), "anonymous": site.launchers.anonymous(),
                             "since": site.launchers.since, "now_seconds": launchers.NOW})

    async def api_cabinet_name(request):
        """POST {"name": ...}: the name the admin pages show for a cabinet (empty: its address again)."""
        body = await _json_object(request)
        return await threaded(_cabinet_named, request, body)

    def _cabinet_named(request, body):
        """api_cabinet_name on a worker thread, with its body read."""
        row, refused = _caller(request, admin=True)
        if refused:
            return refused
        if body is None:
            return _error(400, "bad_request", "send JSON: {\"name\": ...}")
        name = _text(body, "name").strip()
        if len(name) > act.NAME_MOST:
            # Said, as a token's name is: it was cut there in silence.
            return _error(400, "refused", "a cabinet's name is up to %d characters" % act.NAME_MOST)
        activity = site.activity()
        try:
            done = activity.rename_cabinet(request.path_params["id"], name)
        finally:
            activity.db.close()
        if not done:
            return _error(404, "unknown_cabinet", "no cabinet with that number on this server")
        _log_change(site, row["who"], "named cabinet %s %r" % (request.path_params["id"], name))
        return JSONResponse({"cabinets": _known_cabinets(site)})

    def api_server(request):
        """The admin's Status tab as JSON: the numbers, what may want a look (each line only while it is so), and the
        song list's state (its Song list card)."""
        row, refused = _caller(request, admin=True)
        if refused:
            return refused
        w = _words(request)
        # Each line with the words the page shows for it, beside its key and values (all of them: the page leaves out
        # the song list's and the installer's while the first steps say them).
        look = [dict(item, text=_look_text(w, item)) for item in _to_look_at(site, row)]
        server = _status(site)
        # When people play (the Status tab's grid of hours), who started the server (its Stop), and a new server's
        # first steps (the head's group).
        return JSONResponse(dict(server, look=look, song_list=_song_list_state(site), hours=insights.play_hours(site),
                                 runner=site.runner.view(), first_steps=_first_steps_for(request, server)))

    def _first_steps_for(request, server=None):
        """The Status tab's first steps as GET /api/v1/server and their own path give them: {"shown", "hidden",
        "steps"}, each step's state in the caller's words (?lang=) beside its key and values."""
        first = _first_steps(site, request, server if server is not None else _status(site))
        w = _words(request)
        for step in first["steps"]:
            step["text"] = _first_step_text(w, step)
        return first

    def api_first_steps(request):
        """GET (and HEAD): a new server's first steps, as the Status tab's head shows them. DELETE: an admin hides them
        for good, written and logged as the page's Hide does it."""
        # Only DELETE changes them: a HEAD, which Starlette lets through with GET, reads like GET.
        reading = request.method in READS
        row, refused = _caller(request, admin=True)
        if refused:
            return refused
        if not reading:
            _hide_first_steps(site, row["who"])
        return JSONResponse(_first_steps_for(request))

    async def api_cache(request):
        """GET (and HEAD): the cache as the Server tab's Data tile shows it (server_tab.cache_view): none, its address
        (no password) answering with its server and release, away, too old, or waiting for the next start."""
        return await threaded(_cache_view, request)

    def _cache_view(request):
        row, refused = _caller(request, admin=True)
        if refused:
            return refused
        found = server_tab.cache_view(site, _words(request))
        # The row's notes too (what waits for the next start, who set it, what a cache is worth with the layout):
        # every line the tile says, as the page's other calls give theirs.
        return JSONResponse(dict({key: found[key] for key in ("configured", "address", "up", "server", "since",
                                                               "error", "text", "notes", "away", "command")},
                                 note=found["command_note"]))

    async def api_cache_test(request):
        """POST {"host", "port", "db", "user", "password", "tls"}: the cache's checks as the sheet makes them
        (server_flows.cache_check_rows), nothing kept: {"ok", "name", "version", "checks"}."""
        body = await _json_object(request)
        return await threaded(_cache_test, request, body)

    def _cache_test(request, body):
        row, refused = _caller(request, admin=True)
        if refused:
            return refused
        if not isinstance(body, dict):
            return _error(400, "bad_request", "send JSON: {\"host\": ..., \"port\": ..., \"password\": ...}")
        from opendmt3.server import trust
        from opendmt3.server.services import cache as cache_mod, state
        from opendmt3.server.web import server_flows
        settings = server_tab.settings_of(site)
        try:
            config = cache_mod.Config(body.get("host"), body.get("port") or 6379, body.get("db") or 0,
                                      body.get("user"), body.get("password") or settings.get("cache.password"),
                                      body.get("tls") or "off", trust.bundle(site.data_dir, settings))
        except (cache_mod.CacheError, TypeError, ValueError) as e:
            return _error(400, "refused", str(e))
        connection = site.connect()
        try:
            prefix = "opendmt3:%d:" % state.identity(connection)
        finally:
            connection.close()
        found = cache_mod.check(config, prefix)
        checks = server_flows.cache_check_rows(_words(request), found)
        return JSONResponse({"ok": all(c["state"] == "on" for c in checks), "name": found.get("name"),
                             "version": found.get("version"), "checks": checks})

    async def api_services(request):
        """GET (and HEAD): how the server's services run, as the Server tab's Network tile shows it: the layout (one
        process, or game, site and admin apart), the command to the other where who runs the server takes one, and
        apart each service with its lamp (from the services' rows of presence)."""
        return await threaded(_services_view, request)

    def _services_view(request):
        """api_services on a worker thread: the database's kind and the rows of presence are read from the database."""
        row, refused = _caller(request, admin=True)
        if refused:
            return refused
        w = _words(request)
        layout = server_tab.layout_view(site, w, server_tab.database_state(site).get("kind"))
        return JSONResponse({"layout": layout["layout"], "words": layout["value"], "command": layout["command"],
                             "note": layout["note"], "services": server_tab.split_services(site, w) or []})

    async def api_settings(request):
        """GET (and HEAD): the Server tab's settings (server_tab.model). PATCH {"changes": {key: value or null}}: kept
        in the data folder's files for the next start (or at once, as each says), refused whole when one key is
        unknown, its value refused, or the deployment gives it."""
        body = await _json_object(request) if request.method == "PATCH" else None
        return await threaded(_settings, request, body)

    def _settings(request, body):
        """api_settings on a worker thread, with a PATCH's body read."""
        row, refused = _caller(request, admin=True)
        if refused:
            return refused
        if request.method in ("GET", "HEAD"):
            return JSONResponse(server_tab.model(site))
        changes = body.get("changes") if isinstance(body, dict) else None
        if not isinstance(changes, dict) or not changes:
            return _error(400, "bad_request", "send JSON: {\"changes\": {\"key\": value}} (null takes a value away)")
        try:
            waiting = server_tab.change(site, changes)
        except settings_mod.SettingsError as e:
            return _error(409, "fixed", str(e)) if e.fixed else _error(400, "refused", str(e))
        # The change log names the keys, never a value (a secret's included).
        _log_change(site, row["who"], "changed the settings %s" % ", ".join(sorted(changes)))
        return JSONResponse(dict(server_tab.model(site), waiting=waiting))

    async def api_settings_test(request):
        """POST {"database": {kind, host, port, name, user, password, tls, tls_ca}}: the database server tried with
        the settings a change would keep and these over them (server_tab.test_database), on a thread of the long work's
        (signing in may take seconds)."""
        body = await _json_object(request)
        return await long(_settings_test, request, body)

    def _settings_test(request, body):
        _, refused = _caller(request, admin=True)
        if refused:
            return refused
        fields = body.get("database") if isinstance(body, dict) else None
        if not isinstance(fields, dict):
            return _error(400, "bad_request", "send JSON: {\"database\": {\"kind\", \"host\", ...}}")
        found = server_tab.test_database(site, fields)
        # What the target holds once it answers, and the checks as the page's step shows them (server_flows), in the
        # caller's words: the same answer the Server tab's flow reads.
        holds = None
        if found.get("ok"):
            try:
                holds = dbcopy.holds(server_tab._pending(server_tab.settings_of(site), fields))
                found["holds"] = holds
            except (dbcopy.errors.Error, OSError) as e:
                holds = {"error": str(e)}
                found["holds"] = None
                found["holds_reason"] = str(e)
        from opendmt3.server.web import server_flows
        found["checks"] = [{"key": c["key"], "state": c["state"], "words": c["words"]}
                           for c in server_flows.check_rows(strings.words(site.language(request)), found, holds,
                                                            found.get("kind") or fields.get("kind", ""))]
        return JSONResponse(found)

    async def api_settings_copy(request):
        """GET: what Copy the data would copy (the database running now, the one the next start opens, what that one
        holds), asked on a thread of the long work's. POST {"replace": bool}: the copy as a job (insights.start_copy),
        followed to its end, or handed back at once with ?wait=0."""
        if request.method == "GET":
            return await long(_settings_copy_view, request)
        body = await _json_object(request)
        row, refused = await threaded(_caller, request, True)
        if refused:
            return refused
        replace = body.get("replace", False) if isinstance(body, dict) else False
        if not isinstance(replace, bool):
            return _error(400, "bad_request", "send JSON: {\"replace\": true or false}")
        given = body.get("database") if isinstance(body, dict) else None
        target = None
        if given is not None:
            # A database not kept yet, as the Server tab's flow tries it: these fields over the settings a change
            # would keep (the Test's).
            if not isinstance(given, dict):
                return _error(400, "bad_request", "send JSON: {\"database\": {\"kind\", \"host\", ...}}")
            try:
                target = server_tab._pending(server_tab.settings_of(site), given)
            except (settings_mod.SettingsError, dbconfig.ConfigError) as e:
                return _error(400, "bad_request", str(e))
        try:
            job = insights.start_copy(site, row["who"], replace=replace, target=target)
        except ValueError as e:
            return _error(409, "not_now", str(e))
        if not _wait_asked(request):
            return _job_answer(request, job)
        await job.finished
        if job.state == "failed":
            error = job.exception
            held = getattr(error, "held", None)
            if held is not None:
                return JSONResponse({"error": {"code": "holds_data", "message": str(error)}, "held": held},
                                    status_code=409)
            return _error(400 if isinstance(error, dbcopy.CopyError) else 502, "not_copied", str(error))
        return JSONResponse(job.result)

    def _settings_copy_view(request):
        _, refused = _caller(request, admin=True)
        if refused:
            return refused
        target = server_tab.next_config(site)
        if target is None:
            return _error(409, "not_now", "the next start opens the database running now: change it first")
        out = {"from": server_tab.database_state(site), "to": dict(server_tab.next_database(site))}
        try:
            out["holds"] = dbcopy.holds(target)
        except (dbcopy.errors.Error, OSError) as e:
            out["holds"] = None
            out["reason"] = str(e)
        return JSONResponse(out)

    async def api_trust(request):
        """GET: the trusted authorities (the page's and the deployment's) with their facts, and the connections' own
        files beside them. POST {"pem": text}: authorities kept once checked (one, or a bundle refused whole)."""
        body = await _json_object(request) if request.method == "POST" else None
        return await threaded(_trust, request, body)

    def _trust(request, body):
        row, refused = _caller(request, admin=True)
        if refused:
            return refused
        settings = server_tab.settings_of(site)
        if request.method in ("GET", "HEAD"):
            return JSONResponse({"authorities": trust.authorities(site.data_dir, settings),
                                 "own": trust.own_authorities(settings)})
        pem = body.get("pem") if isinstance(body, dict) else None
        if not isinstance(pem, str) or not pem.strip():
            return _error(400, "bad_request", "send JSON: {\"pem\": \"-----BEGIN CERTIFICATE-----...\"}")
        try:
            added = trust.add(site.data_dir, pem)
        except trust.TrustError as e:
            return _error(409 if e.code == "known" else 400, e.code, str(e))
        _log_change(site, row["who"], "trusted the authority %s" % ", ".join(a["subject"] for a in added))
        return JSONResponse({"added": added}, status_code=201)

    def api_trust_one(request):
        """DELETE: the page's authority of that fingerprint (its hex digits, 16 at least) no longer trusted."""
        row, refused = _caller(request, admin=True)
        if refused:
            return refused
        try:
            gone = trust.remove(site.data_dir, request.path_params["fingerprint"], server_tab.settings_of(site))
        except trust.TrustError as e:
            return _error({"fixed": 409, "unknown": 404}.get(e.code, 400), e.code, str(e))
        _log_change(site, row["who"], "stopped trusting the authority %s" % gone.get("subject",
                                                                                  gone.get("fingerprint", "")))
        return JSONResponse({"removed": gone})

    def api_machine(request):
        """The Status tab's Resources card: the machine now and over the last day, and what takes its disk."""
        _, refused = _caller(request, admin=True)
        if refused:
            return refused
        return JSONResponse(insights.machine_figures(site))

    def _asked(request, action, delete_data=False):
        """The Server tab's Stop, Restart and Remove: the server's runner asked (202), or 409 not_here with the command
        that does it when the server cannot ask the one that started it (Docker Compose, or a way it cannot tell),
        409 asked_already while it does what it was asked."""
        row, refused = _caller(request, admin=True)
        if refused:
            return refused
        if not site.runner.can(action):
            key = "remove_data" if action == "remove" and delete_data else action
            command = site.runner.commands.get(key)
            return JSONResponse({"error": {"code": "not_here",
                                           "message": "this server is %s by what started it (%s)%s" % (
                                               {"stop": "stopped", "restart": "restarted",
                                                "remove": "removed"}[action], site.runner.kind,
                                               ": " + command if command else "")},
                                 "runner": site.runner.view()}, status_code=409)
        if not insights.ask_runner(site, row["who"], action, delete_data):
            return _error(409, "asked_already", "the server was asked to %s already" % site.runner.asked)
        return JSONResponse({"asked": action, "delete_data": bool(delete_data), "stopping": True,
                             "runner": site.runner.view()}, status_code=202)

    def api_stop(request):
        """Stop the server (_asked)."""
        return _asked(request, "stop")

    def api_restart(request):
        """Restart the server (_asked)."""
        return _asked(request, "restart")

    async def api_remove(request):
        """Remove the server, its data too with {"delete_data": true} (_asked). The body is read only for an admin's
        token."""
        _, refused = await threaded(_caller, request, True)
        if refused:
            return refused
        body = await _small_json(request) if _has_body(request) else {}
        if body is None or not isinstance(body.get("delete_data", False), bool):
            return _error(400, "bad_request", 'send JSON: {"delete_data": true or false}, or no body')
        return await threaded(_asked, request, "remove", body.get("delete_data", False))

    def _wait_asked(request):
        """False when a program asks not to wait for a long job (?wait=0): it is answered 202 with the job instead."""
        return request.query_params.get("wait", "1").lower() not in ("0", "false", "no")

    def _job_answer(request, job):
        """202 with a job just started: its id, as the answer without ?wait=0 and the guide give it, to follow at GET
        /api/v1/jobs/{id} (which has the rest of it)."""
        return JSONResponse({"job": job.id}, status_code=202)

    def api_jobs(request):
        """Every job kept (the last hour's), newest first."""
        _, refused = _caller(request, admin=True)
        if refused:
            return refused
        w = _words(request)
        return JSONResponse({"jobs": [insights.job_words(w, job) for job in site.jobs.all()]})

    def api_job(request):
        """One job: the step it is on, how far, and how it ended."""
        _, refused = _caller(request, admin=True)
        if refused:
            return refused
        job = site.jobs.get(request.path_params["id"])
        if job is None:
            return _error(404, "unknown_job", "no such job (a job is kept for an hour after it ends)")
        return JSONResponse(insights.job_words(_words(request), job))

    def api_invite(request):
        """The Players tab's invite (its twin): the site's address for players, whether another PC reaches it, and its
        QR code as SVG; ?format=svg answers the picture itself (image/svg+xml)."""
        row, refused = _caller(request, admin=True)
        if refused:
            return refused
        invite = _invite(site, request)
        if request.query_params.get("format") == "svg":
            return Response(invite["svg"], media_type="image/svg+xml")
        return JSONResponse(invite)

    async def api_song_list(request):
        """GET: the Song list tab (its twin): the song list's state as GET /api/v1/server gives it, the game's files
        found on the server PC with their lines, the places looked in, and whether this server shows its PC's other
        folders. POST: import the song list, as the tab does: with no body from the game folder the server was given
        (--game; in Docker, GAME_DIR: the Status page's old Read again), with a JSON body {"path"} from that path on
        the server PC (a game folder, an archive holding one, or a song list), or with a song list as the body
        (application/zip: the tab's upload). Answers the song list's state and the reading's own lines."""
        row, refused = await threaded(_caller, request, True)
        if refused:
            return refused
        if request.method == "GET":
            found = await long(_song_list_found, site)
            for item in found["found"]:
                # Each one's line in the words asked for (?lang=ko), beside the English one.
                item["text"] = sources.said(item, "ko" if request.query_params.get("lang") == "ko" else "en")
            return await threaded(lambda: JSONResponse(dict(found, song_list=_song_list_state(site))))
        kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
        try:
            # The import is a job (jobs.py): followed here to its end, or handed back at once with ?wait=0.
            if kind == "application/json":
                body = await _small_json(request)
                if body is None or not isinstance(body.get("path"), str) or not body["path"].strip():
                    return _error(400, "bad_request", 'send JSON: {"path": a folder or file on the server PC}')
                if "\x00" in body["path"]:
                    return _error(400, "refused", NO_NUL)
                job, failed = _start_import(site, row["who"], path=body["path"].strip())
            elif _has_body(request):
                job, failed = await _upload_song_list(site, request, row["who"], wait=False)
            else:
                if not site.game_folder:
                    # No folder to read: the tab offers the other ways.
                    return _error(404, "no_game_folder", "the server was not given client data to read (GAME_DIR, "
                                                         "--game); send a path or a song list, or run ./dmt3 catalog "
                                                         "PATH on the server PC")
                job, failed = _start_import(site, row["who"])
            if job is not None:
                if not _wait_asked(request):
                    return _job_answer(request, job)
                await job.finished
                report, failed = _import_outcome(job)
        except songlist.SongListError as e:
            # Past the limit: 413, as HTTP says it; no file: 400 with the reason.
            if e.key == "error.songlist.too_large":
                return _error(413, "too_large", str(e))
            return _error(400, "refused", str(e))
        if failed:
            # busy (409), refused (400, the path's or the file's own line) or not_read (409).
            return _error(400 if failed[0] == "refused" else 409, failed[0], failed[1])
        return await threaded(lambda: JSONResponse({"song_list": _song_list_state(site),
                                                             "lines": [text for _, text in cat.lines(report)],
                                                             "job": job.id}))

    async def api_folders(request):
        """The Song list tab's folder browser: a folder of the server PC (?path=, the top when not given) and the
        folders in it."""
        row, refused = await threaded(_caller, request, True)
        if refused:
            return refused
        path = request.query_params.get("path") or "/"
        if "\x00" in path:
            # No folder has a NUL in its name, and the system refuses to look one up (it failed with a traceback).
            return _error(400, "refused", NO_NUL)
        try:
            listed = await threaded(sources.folders, path)
        except sources.SourceError as e:
            return _error(400, "refused", str(e))
        return JSONResponse(listed)

    async def _small_json(request):
        """A JSON object sent in a body of at most a form's size (this route's wall is its own: it also takes files),
        or None (_decoded)."""
        data = bytearray()
        async for chunk in request.stream():
            data += chunk
            if len(data) > SMALL_BODY:
                return None
        return _decoded(data)

    def _has_body(request):
        """True when the request says it brings a body (a length above 0, or one sent in pieces)."""
        length = request.headers.get("content-length")
        if length is not None:
            return length.strip() not in ("", "0")
        return "chunked" in request.headers.get("transfer-encoding", "").lower()

    def _notice_for(row):
        """The notice as an account sees it: its line and since when; who set it (a login ID) for admins only."""
        kept = notice.read(site.data_dir)
        if kept is None:
            return {"notice": None}
        shown = {"text": kept["text"], "at": kept.get("at")}
        if row["admin"]:
            shown["by"] = kept.get("by")
        return {"notice": shown}

    async def api_notice(request):
        """GET (and HEAD): the notice every page shows at its top. POST {"text": ...}: an admin sets it (an empty text
        clears it); DELETE: an admin clears it."""
        body = await _json_object(request) if request.method == "POST" else None
        return await threaded(_notice, request, body)

    def _notice(request, body):
        """api_notice on a worker thread, with a POST's body read."""
        # Only POST and DELETE change it: a HEAD, which Starlette lets through with GET, reads like GET.
        reading = request.method in ("GET", "HEAD")
        row, refused = _caller(request, admin=not reading)
        if refused:
            return refused
        if reading:
            return JSONResponse(_notice_for(row))
        text = ""
        if request.method == "POST":
            if body is None or not isinstance(body.get("text"), str):
                return _error(400, "bad_request", "send JSON: {\"text\": ...}")
            text = body["text"]
        try:
            # Written and logged as the Status page does it.
            _set_notice(site, row["who"], text)
        except notice.NoticeError as e:
            return _error(400, "refused", str(e))
        return JSONResponse(_notice_for(row))

    def _maintenance_for(row):
        """Maintenance as an account sees it: {"on": false}, or {"on": true, "at"} with who turned it on (a login ID)
        for an admin's rights only, as the notice's `by`."""
        state = maintenance.read(site.data_dir)
        if state is None:
            return {"on": False}
        shown = {"on": True, "at": state["at"]}
        if row["admin"]:
            shown["by"] = state["by"]
        return shown

    def api_maintenance(request):
        """GET (and HEAD): whether the server is in maintenance (the line beside the notice on every page). POST: an
        admin turns it on (the game server refuses card logins); DELETE: an admin turns it off. Written and logged as
        the Status page does it."""
        # Only POST and DELETE change it: a HEAD, which Starlette lets through with GET, reads like GET.
        reading = request.method in READS
        row, refused = _caller(request, admin=not reading)
        if refused:
            return refused
        if not reading:
            _set_maintenance(site, row["who"], request.method == "POST")
        return JSONResponse(_maintenance_for(row))

    def api_log(request):
        """The admin's Log tab as JSON: changes and received messages, newest first, and how many there are."""
        _, refused = _caller(request, admin=True)
        if refused:
            return refused
        return JSONResponse(dict(_log(site), counts=_log_counts(site)))

    def _log_wanted(request):
        """(the plays log's filter, None), or (None, the error) when a value given cannot be read: the page leaves
        such a value out, a program is told."""
        wanted = _plays_wanted(request.query_params)
        if wanted["unread"]:
            return None, _error(400, "bad_request", "player is an account number, days is 1, 7 or 30, and page is a "
                                                    "number from 1 (not read: %s)" % ", ".join(wanted["unread"]))
        return wanted, None

    def api_log_plays(request):
        """The Logs tab's plays: every play the filter leaves, a page of 50, with what it leaves counted."""
        _, refused = _caller(request, admin=True)
        if refused:
            return refused
        wanted, refused = _log_wanted(request)
        if refused:
            return refused
        return JSONResponse(dict(_plays_log(site, wanted), page=wanted["page"]))

    def _requests_wanted(request):
        """(the requests log's filter, None), or (None, the error) when its kind cannot be read."""
        wanted = insights.requests_wanted(request.query_params)
        if wanted["unread"]:
            return None, _error(400, "bad_request", "kind is ok, moved, refused, failed or a status of three digits")
        return wanted, None

    def api_log_requests(request):
        """The Logs tab's requests: the last day by half hours, and the newest requests the filter leaves."""
        _, refused = _caller(request, admin=True)
        if refused:
            return refused
        wanted, refused = _requests_wanted(request)
        if refused:
            return refused
        # A page of ?per= (1 to 200), as the Logs tab shows them a page; without ?per= the newest 200, as before. Values
        # that cannot be read are refused, as the plays log's are (they were clamped or left out in silence); the page
        # asked for as it is (past the last one: said by past and last_page).
        per, page = request.query_params.get("per"), request.query_params.get("page")
        if per is not None and not (_digits(per) and len(per) <= 3 and 1 <= int(per) <= 200):
            return _error(400, "bad_request", "per is a whole number from 1 to 200")
        if page is not None and not (_digits(page) and len(page) < 7 and int(page) > 0):
            return _error(400, "bad_request", "page is a whole number from 1")
        if page is not None:
            wanted["page"] = int(page)
        return JSONResponse(insights.requests_log(site, wanted, per=int(per) if per is not None else None))

    def api_log_requests_csv(request):
        """Every request the log keeps that the filter leaves, as the Logs tab's CSV file."""
        _, refused = _caller(request, admin=True)
        if refused:
            return refused
        wanted, refused = _requests_wanted(request)
        if refused:
            return refused
        return insights.requests_file(site, wanted)

    def api_log_plays_csv(request):
        """Every play the filter leaves, as the Logs tab's CSV file."""
        _, refused = _caller(request, admin=True)
        if refused:
            return refused
        wanted, refused = _log_wanted(request)
        if refused:
            return refused
        return _plays_file(site, wanted)

    # ------------------------------------------------------------------------------------- backups

    async def api_backups(request):
        """GET: every backup; POST: back up now (on a thread of the long work's own: it copies the database)."""
        return await (long if request.method == "POST" else threaded)(_backups, request)

    def _backups(request):
        """api_backups on its thread."""
        row, refused = _caller(request, admin=True)
        if refused:
            return refused
        if request.method == "POST":
            name = bak.make(site.database, site.data_dir, "manual")
            _log_change(site, row["who"], "backed up the database as %s" % name)
            return JSONResponse({"made": name}, status_code=201)
        return JSONResponse({"backups": bak.all_backups(site.data_dir), "keep": bak.KEEP})

    def _backup_refused(e):
        """A backup's BackupError as an answer: no such backup (404), a change the database server ended before it was
        kept (503: the same call again works), or one this server cannot put back (400)."""
        if e.key == "error.backup.unknown":
            return _error(404, "unknown_backup", str(e))
        if e.key == "error.backup.hold_lost":
            return _error(503, "interrupted", str(e))
        return _error(400, "refused", str(e))

    def api_backup(request):
        """GET (and HEAD): the backup's file; DELETE: the backup goes. Only the restore route restores: any other
        method here reads or deletes, never puts the database back."""
        row, refused = _caller(request, admin=True)
        if refused:
            return refused
        name = request.path_params["name"]
        try:
            if request.method == "DELETE":
                # Only a backup's own name (backups.path_of), deleted and logged as the Backups tab does it.
                _delete_backup(site, row["who"], name)
                return JSONResponse({"deleted": name})
            return FileResponse(bak.path_of(site.data_dir, name), filename=name, media_type="application/vnd.sqlite3")
        except bak.BackupError as e:
            return _backup_refused(e)

    async def api_backup_upload(request):
        """POST .../upload: the request's body is a database file (from another server or PC), kept as a backup of the
        kind "upload" once it passes the checks, to restore as any other (common._upload_backup, shared with the
        Backups tab). The body is read only for an admin's token, and only up to the limit."""
        row, refused = await threaded(_caller, request, True)
        if refused:
            return refused
        try:
            name = await _upload_backup(site, request, row["who"])
        except bak.BackupError as e:
            # Past the limit: 413, as HTTP says it; a file refused by the checks, or none: 400 with the reason.
            if e.key == "error.backup.too_large":
                return _error(413, "too_large", str(e))
            return _error(400, "refused", str(e))
        return JSONResponse({"uploaded": name}, status_code=201)

    async def api_backup_restore(request):
        """POST .../restore: put the database back to the backup (the database as it is backed up first; the game
        server's writes wait meanwhile: common._restore), as a job (insights.start_restore) followed here to its end,
        or handed back at once with ?wait=0."""
        row, refused = await threaded(_caller, request, True)
        if refused:
            return refused
        name = request.path_params["name"]
        try:
            job = insights.start_restore(site, row["who"], name)
        except bak.BackupError as e:
            return _backup_refused(e)
        if not _wait_asked(request):
            return _job_answer(request, job)
        await job.finished
        if job.state == "failed":
            if isinstance(job.exception, bak.BackupError):
                return _backup_refused(job.exception)
            raise job.exception
        return JSONResponse(job.result)

    # The crews' calls (api_crews.py), with this API's token check: imported here, once this module is whole (they
    # answer with its helpers).
    from opendmt3.server.web import api_crews, api_modes

    # The route table's last run before the static files, in its order: the launcher's status and update feed, then
    # the rest of the API (the new twins after the routes they join). Each path is one route, with every method it
    # takes, so a wrong method's 405 names them all (Allow).
    return [
        Route("/api/v1/status", api_status),
        Route("/api/v1/openapi.json", api_openapi),
        Route("/updates/{name}", update_file),
        Route("/api/v1/session", api_session, methods=["POST", "DELETE"]),
        Route("/api/v1/session/code", api_session_code, methods=["POST"]),
        Route("/api/v1/session/code/approve", api_session_code_approve, methods=["POST"]),
        Route("/api/v1/licenses", api_licenses),
        Route("/api/v1/backups", api_backups, methods=["GET", "POST"]),
        # Before a backup's own address: "upload" is no backup's name.
        Route("/api/v1/backups/upload", api_backup_upload, methods=["POST"]),
        Route("/api/v1/backups/{name}", api_backup, methods=["GET", "DELETE"]),
        Route("/api/v1/backups/{name}/restore", api_backup_restore, methods=["POST"]),
        Route("/api/v1/me", api_me_or_delete, methods=["GET", "DELETE"]),
        Route("/api/v1/me/picture", api_me_picture, methods=["POST", "DELETE"]),
        Route("/api/v1/me/sign_ins", api_me_sign_ins, methods=["DELETE"]),
        Route("/api/v1/me/password", api_me_password, methods=["POST"]),
        Route("/api/v1/me/dj_name", api_me_dj_name, methods=["POST"]),
        Route("/api/v1/me/card", api_me_card, methods=["POST"]),
        Route("/api/v1/me/dj_card", api_me_dj_card, methods=["POST"]),
        Route("/api/v1/tokens", api_tokens, methods=["GET", "POST"]),
        Route("/api/v1/tokens/{id}", api_token, methods=["DELETE"]),
        Route("/api/v1/dj_cards", api_dj_cards),
        Route("/api/v1/dj_cards/{kind}/{number:int}.png", api_card_picture),
        Route("/api/v1/crew_emblems", api_crew_emblems),
        Route("/api/v1/crew_emblems/{kind}/{number:int}.png", api_crew_emblem_picture),
        Route("/api/v1/players", api_players, methods=["GET", "POST"]),
        # Beside the list, not under it: an ID is letters and digits, so no player's address is the file's.
        Route("/api/v1/players.csv", api_players_file),
        Route("/api/v1/cabinets", api_cabinets),
        Route("/api/v1/cabinets/{id:int}/name", api_cabinet_name, methods=["POST"]),
        Route("/api/v1/launchers", api_launchers),
        Route("/api/v1/server", api_server),
        Route("/api/v1/server/stop", api_stop, methods=["POST"]),
        Route("/api/v1/server/restart", api_restart, methods=["POST"]),
        Route("/api/v1/server/remove", api_remove, methods=["POST"]),
        Route("/api/v1/status/machine", api_machine),
        Route("/api/v1/jobs", api_jobs),
        Route("/api/v1/jobs/{id}", api_job),
        Route("/api/v1/server/song_list", api_song_list, methods=["GET", "POST"]),
        Route("/api/v1/server/cache", api_cache),
        Route("/api/v1/server/cache/test", api_cache_test, methods=["POST"]),
        Route("/api/v1/server/services", api_services),
        Route("/api/v1/server/settings", api_settings, methods=["GET", "PATCH"]),
        Route("/api/v1/server/settings/test", api_settings_test, methods=["POST"]),
        Route("/api/v1/server/settings/copy", api_settings_copy, methods=["GET", "POST"]),
        Route("/api/v1/server/trust", api_trust, methods=["GET", "POST"]),
        Route("/api/v1/server/trust/{fingerprint}", api_trust_one, methods=["DELETE"]),
        Route("/api/v1/server/invite", api_invite),
        Route("/api/v1/server/folders", api_folders),
        Route("/api/v1/server/first_steps", api_first_steps, methods=["GET", "DELETE"]),
        Route("/api/v1/notice", api_notice, methods=["GET", "POST", "DELETE"]),
        Route("/api/v1/maintenance", api_maintenance, methods=["GET", "POST", "DELETE"]),
        Route("/api/v1/log", api_log),
        Route("/api/v1/log/plays", api_log_plays),
        Route("/api/v1/log/plays.csv", api_log_plays_csv),
        Route("/api/v1/log/requests", api_log_requests),
        Route("/api/v1/log/requests.csv", api_log_requests_csv),
        Route("/api/v1/plays", api_plays, methods=["GET", "DELETE"]),
        Route("/api/v1/rankings", api_rankings),
        Route("/api/v1/rankings/levels", api_rankings_levels),
        Route("/api/v1/rankings/songs", api_rankings_songs),
        Route("/api/v1/songs", api_songs),
        Route("/api/v1/songs/{number:int}", api_song),
        Route("/api/v1/songs/{number:int}/jacket.png", api_jacket),
        Route("/api/v1/djs/{player:int}", api_records),
        Route("/api/v1/djs/{player:int}/picture.png", api_dj_picture),
        Route("/api/v1/download", api_download),
        Route("/api/v1/download/windows", api_installer),
        Route("/api/v1/players/{login_id}/password", api_player_password, methods=["POST"]),
        Route("/api/v1/players/{login_id}/disable", api_player_disabled, methods=["POST"]),
        Route("/api/v1/players/{login_id}/enable", api_player_disabled, methods=["POST"]),
        Route("/api/v1/players/{login_id}/admin", api_player_admin, methods=["POST", "DELETE"]),
        Route("/api/v1/players/{login_id}/dj_name", api_player_dj_name, methods=["POST"]),
        Route("/api/v1/players/{login_id}/plays", api_player_plays, methods=["DELETE"]),
        Route("/api/v1/players/max_points", api_players_points, methods=["POST"]),
        Route("/api/v1/players/{login_id}/max_points", api_player_points, methods=["POST"]),
        Route("/api/v1/players/{login_id}/level", api_player_level, methods=["POST", "DELETE"]),
        Route("/api/v1/players/{login_id}/ban", api_player_ban, methods=["POST", "DELETE"]),
        Route("/api/v1/players/{login_id}/dj_card", api_player_dj_card, methods=["POST"]),
        Route("/api/v1/players/{login_id}/picture", api_player_picture, methods=["DELETE"]),
        Route("/api/v1/players/{login_id}/card", api_player_card, methods=["POST"]),
        Route("/api/v1/players/{login_id}", api_player, methods=["GET", "DELETE"]),
    ] + api_modes.routes(site, _caller) + api_crews.routes(site, _caller) + _signin_routes(site, _caller, _player_named)


def _signin_routes(site, caller, player_named):
    """The sign-in providers' calls (api_signin.py), imported here: that module reads this one's helpers."""
    from opendmt3.server.web import api_signin
    return api_signin.routes(site, caller, player_named)
