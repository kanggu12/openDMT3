"""What the site's areas (pages.py, admin.py, api.py) share: the cookies' names, where a request comes from, a
redirect, the error page, the password check every sign-in goes through (its limits are Site's, in app.py), and
what a page and its API twin both show and do (one reader or change for both, so the twins never differ).

These were closures in create_app (app.py) before the site was split by area. They keep their names, leading
underscore and all, as the web package's own. Each that needs the Site takes it as its first argument, since it is
no longer a closure over it.
"""

import collections
import csv
import datetime
import io
import logging
import os
import re
import secrets
import sqlite3
import tempfile
import time
import urllib.parse

from markupsafe import Markup, escape
from starlette.responses import RedirectResponse, StreamingResponse

from opendmt3 import __version__
from opendmt3.server import db
from opendmt3.server.db import errors as db_errors
# The game's four patterns of a mode (a song's podiums: By song).
from opendmt3.server import grades, messages
from opendmt3.server.messages import PATTERNS
from opendmt3.core import errors, preset
from opendmt3.core.errors import Worded
from opendmt3.server.services import accounts as acc
from opendmt3.server.services import activity as act
from opendmt3.server.services import backups as bak
from opendmt3.server.services import catalog as cat
from opendmt3.server.services import cards, downloads, files, maintenance, notice, profile, qr, songlist, sources
# The owner's word that a new server's first steps should go (the Status tab's Hide).
from opendmt3.server.services import first_steps
# An account's experience with the admin's change on top (the ranking by level counts it as each card does).
from opendmt3.server.services import players
from opendmt3.server.services import presence
from opendmt3.server.services import records as rec
# The upload's own reading of a request's body, into a file in backups/ (the Backups tab and its API twin).
# The worker threads a handler hands its work to, its processor time counted (work.py).
from opendmt3.server.web.work import REQUEST, charged, long, threaded
# The jobs an import runs as (jobs.Jobs), and the steps an upload goes through.
from opendmt3.server.web import jobs, upload
# What a sign-in cookie is tied to: the account's password, by a mark of it (set_sign_in).
from opendmt3.server.web import session as sess

# The site's cookies and how long a sign-in lasts, all here: the names share one name space in the browser, so a
# new one is checked against the others in one place.
COOKIE = "opendmt3"
LANG_COOKIE = "opendmt3_lang"
OWNER_COOKIE = "opendmt3_owner"
# The ID of the owner's account the first-run page just made, for the sign-in page that opens after it to say so once.
MADE_COOKIE = "opendmt3_made"
SIGNIN_COOKIE = "opendmt3_signin"
# The admin site's own (its own port, app.py create_admin_app): a browser sends one host's cookies to every port of it,
# so each of the admin site's has a name of its own, and neither site reads the other's. The language is one choice
# for both (LANG_COOKIE).
ADMIN_COOKIE = "opendmt3_admin"
ADMIN_SIGNIN_COOKIE = "opendmt3_admin_signin"
ADMIN_OWNER_COOKIE = "opendmt3_admin_owner"
ADMIN_MADE_COOKIE = "opendmt3_admin_made"
# A sign-in through an OpenID Connect provider on its way (its state, nonce and PKCE verifier, sealed), and a first
# sign-in waiting for the person's ID and DJ name (outside.py): each site's own.
OIDC_COOKIE, ADMIN_OIDC_COOKIE = "opendmt3_oidc", "opendmt3_admin_oidc"
FIRST_COOKIE, ADMIN_FIRST_COOKIE = "opendmt3_first", "opendmt3_admin_first"
SIGN_IN_DAYS = 30
# The site's languages: English, its own, and Korean.
LANGUAGES = ("en", "ko")


def browser_language(header):
    """The site's language a browser asks for in its Accept-Language header, for a visitor who never chose one (the
    switch's cookie): the one of the site's languages the browser puts first by its weights (q), the first listed of
    equal weights; English, the site's own, when it lists neither (or nothing, or nothing that reads as a language).
    A Korean browser lists ko (ko-KR) first: the first-run page and every first visit open in Korean."""
    chosen, weight = "en", 0.0
    for part in (header or "").split(","):
        # A language tag, then its parameters (;q=0.8): only the tag's first subtag says the language.
        tag, _, params = part.partition(";")
        language = tag.strip().lower().split("-", 1)[0]
        q = 1.0
        for param in params.split(";"):
            name, _, value = param.partition("=")
            if name.strip().lower() == "q":
                try:
                    q = float(value.strip())
                except ValueError:
                    # A weight that is not a number: the browser said nothing of this language.
                    q = 0.0
        # Weight 0 means "not this one"; a larger weight wins, the first listed among equals.
        if language in LANGUAGES and q > weight:
            chosen, weight = language, q
    return chosen


# Where a request's scope says which site it came to (app.py's Side sets it on the admin site's requests).
SIDE_KEY = "opendmt3.side"
# Each site's cookies by what they keep: the sign-in, the sign-in form's token, the first run's form token, and the ID
# the first run just made; with the kind a sign-in cookie of that site says it is (one site's never opens the other).
Cookies = collections.namedtuple("Cookies", "session signin owner made kind oidc first")
PLAYERS_COOKIES = Cookies(COOKIE, SIGNIN_COOKIE, OWNER_COOKIE, MADE_COOKIE, "web", OIDC_COOKIE, FIRST_COOKIE)
ADMIN_COOKIES = Cookies(ADMIN_COOKIE, ADMIN_SIGNIN_COOKIE, ADMIN_OWNER_COOKIE, ADMIN_MADE_COOKIE, "admin",
                        ADMIN_OIDC_COOKIE, ADMIN_FIRST_COOKIE)
# How the admin's Status page names the installer the downloads folder (Site.downloads) should hold when it has none:
# the Download page offers the one there (downloads.installer_path), /download/windows hands it out.
INSTALLER = downloads.PATTERN
# Where the launcher comes from when this server hands out none: the project's newest release, as the guides name it
# (docs/install.md).
RELEASES = "https://github.com/kanggu12/openDMT3/releases/latest"
# The command that imports the song list on the server PC, as the Status page's Song list card shows it.
CATALOG_COMMAND = "./dmt3 catalog"
# The Status page's list of what to look at: a backup older than this is worth a line.
BACKUP_DAYS = 7
# What opening or using the database can raise when the file is missing, broken, from a newer openDMT3 or not
# writable: the pages then say the site is not available right now.
# A database that cannot be read or written: SQLite's errors, the layer's file errors and a server's (db.errors.Error:
# away, refused, busy).
DB_ERRORS = (sqlite3.Error, db.DatabaseError, db_errors.Error, OSError)

log = logging.getLogger("opendmt3.web")
# Quiet until the program says where its log goes (the server's logging.basicConfig): a library's own manners, and no
# stray lines in the tests' output.
log.addHandler(logging.NullHandler())

# Headers a reverse proxy adds to what it passes on. A browser on this PC sends none of them; a request with one
# came through a proxy, which passes on visitors from anywhere.
FORWARDED = ("forwarded", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "x-real-ip")
# The licences of the fonts the site serves, from the folders the fonts are in: the wide face (made from Saira, the
# launcher's file) and the text faces (made from Pretendard, and Pretendard itself).
HERE = os.path.dirname(os.path.abspath(__file__))
# (The wide face's licence is beside it in the client's assets, opendmt3/client/assets/fonts.)
LICENCES = {"saira": os.path.join(os.path.dirname(os.path.dirname(HERE)), "client", "assets", "fonts", "Saira-OFL.txt"),
            "pretendard": os.path.join(HERE, "static", "fonts", "OFL-Pretendard.txt")}
# Each licence with the site's words for the faces it covers, in the order the Licenses page and its API twin give them.
LICENCE_FACES = (("saira", ("licenses.wide",)), ("pretendard", ("licenses.text", "licenses.pretendard")))
# openDMT3's own licence, beside the package: the repository's LICENSE in a copy of it, /app/LICENSE in the server's
# image (packaging/docker/Dockerfile) and the launcher's copy beside its package (packaging/windows/openDMT3.spec).
OWN_LICENCE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(HERE))), "LICENSE")
# The parts the server and what it hands out (the launcher's installer on the Download page) are made with, as
# OpenDMTQ's Licenses page lists its own: (the parts' names, what they are used for, their licences), the last two the
# site's words. The page and its API twin give them in this order; tests/server/test_licences.py keeps the list to the
# packages the server's image and the launcher's build install, and to what their metadata says of their licences.
LICENCE_PARTS = (
    ("Starlette, Uvicorn, Jinja2, python-multipart", "licenses.use.site", "licenses.lic.site"),
    ("AnyIO, idna, typing_extensions, MarkupSafe, Click, h11, packaging", "licenses.use.libs", "licenses.lic.libs"),
    ("Pillow", "licenses.use.pictures", "licenses.lic.pictures"),
    ("cryptography, cffi, pycparser", "licenses.use.tls", "licenses.lic.tls"),
    ("pg8000, scramp, asn1crypto, python-dateutil, six, PyMySQL", "licenses.use.databases", "licenses.lic.databases"),
    ("ldap3, pyasn1, PyJWT", "licenses.use.signin", "licenses.lic.signin"),
    ("redis", "licenses.use.cache", "licenses.lic.cache"),
    ("Python 3.12", "licenses.use.python", "licenses.lic.python"),
    ("7-Zip 25.01", "licenses.use.7zip", "licenses.lic.7zip"),
    ("Tcl/Tk, Velopack, PyInstaller", "licenses.use.launcher", "licenses.lic.launcher"),
    ("AMD FidelityFX Super Resolution 1, NVIDIA Image Scaling, Anime4K, SMAA, FXAA 3.11, Blur Busters CRT beam "
     "simulator", "licenses.use.passes",
     "licenses.lic.passes"),
    ("mingw-w64, GCC", "licenses.use.runtime", "licenses.lic.runtime"),
    ("DSOAL, OpenAL Soft 1.25.2", "licenses.use.mixer", "licenses.lic.mixer"),
    ("Debian 12", "licenses.use.system", "licenses.lic.system"),
    ("DMT3 Wide, DMT3 Text, Pretendard", "licenses.use.fonts", "licenses.lic.fonts"),
)



# The field of an account's form (the first run's, the admin's new account) each refusal of the accounts' rules is about
# (errors.py's keys): said under that field, not at the page's top.
ACCOUNT_FIELDS = {"error.account.id": "id", "error.account.taken": "id", "error.account.password": "password",
                  "error.account.dj": "dj"}

def _address(request):
    """The address a request came from (the visitor's, behind a proxy given with --proxy)."""
    return request.client.host if request.client else "?"


def _local(request):
    """True for a visit from this PC itself, to this PC's own name (the owner's first-run page is for nobody else).

    The address the page was asked for counts too: a page of another site whose name was pointed at 127.0.0.1
    afterwards comes from this PC, but asks for its own name. A request that came through a proxy (any forwarded
    header) is never from this PC, whatever address the proxy names: a proxy here passes on visitors from anywhere,
    and with --proxy a forwarded header can name 127.0.0.1.
    """
    if any(name in request.headers for name in FORWARDED):
        return False
    if request.client is None or request.client.host not in ("127.0.0.1", "::1"):
        return False
    return (request.url.hostname or "").lower() in ("127.0.0.1", "localhost", "::1")


def _asks_as_this_pc(request):
    """True for a visit that may be shown the ways to the admin site that work on the server PC alone: the 308 of the
    admin pages' old addresses on the players' port and the players' footer's Admin pages link. A visit from this PC
    (_local), or, in a container (Docker), one that came straight (no forwarded header) and asked for this PC's own
    name (localhost, 127.0.0.1, [::1]): there the server PC's own browser comes from the Docker gateway, never from
    127.0.0.1, and only a browser on the server PC reaches the published port by its loopback name.

    Any client can send that name, so it decides nothing else: no sign-in, no limit, nothing a page shows but the way.
    All another PC gets from it is an address that leads to that PC itself."""
    if _local(request):
        return True
    if not sources.in_container() or any(name in request.headers for name in FORWARDED):
        return False
    return (request.url.hostname or "").lower() in ("127.0.0.1", "localhost", "::1")


def admin_side(request):
    """True for a request to the admin site (its own port), False for one to the players' site (scope or Request)."""
    scope = request if isinstance(request, dict) else request.scope
    return scope.get(SIDE_KEY) == "admin"


def cookies(request):
    """The cookies' names of the site the request came to (PLAYERS_COOKIES or ADMIN_COOKIES)."""
    return ADMIN_COOKIES if admin_side(request) else PLAYERS_COOKIES


def set_sign_in(site, request, response, row, provider=None, sid=None):
    """Sign the browser in as `row` on the site the request came to: its sign-in cookie, tied to the account's password
    and to its round of sign-ins (a sign-out ends it), of the site's own kind: the admin site's strict (only a request
    that starts on the admin site carries it), the players' lax (a link from elsewhere to a page of theirs arrives
    signed in). A sign-in through an OpenID Connect provider carries the provider's key and its session there (`p`,
    `sid`), so the provider's back-channel logout of that session ends it (Site._account)."""
    names = cookies(request)
    value = {"kind": names.kind, "uid": row["id"], "pw": sess.password_mark(row["password"]),
             "g": row["session_generation"]}
    if provider is not None:
        value["p"] = provider
        if sid:
            value["sid"] = sid
    response.set_cookie(names.session, site.signer.sign(value), max_age=SIGN_IN_DAYS * 86400, httponly=True,
                        samesite="strict" if admin_side(request) else "lax", secure=request.url.scheme == "https")
    return response


def _local_path(target, default="/"):
    """`target` when it is a path of this site, else `default`: never another address someone put in a link (two
    slashes, or a slash and a backslash, start one), and never a control character."""
    if not target or not target.startswith("/") or target[1:2] in ("/", "\\"):
        return default
    if any(ord(c) < 32 or ord(c) == 127 for c in target):
        return default
    return target


def _redirect(url):
    # 303: the browser follows a form's POST with a GET.
    return RedirectResponse(url, status_code=303)


def _not_found(site, request):
    """The page that is not there (404), made where it is asked for: a handler's worker thread."""
    return site.render(request, "error.html", status=404)


async def not_found(site, request, exc=None):
    """_not_found from the loop (the 404 handler, an async handler): made on a worker thread, as every page is."""
    return await threaded(_not_found, site, request)


def _allowed(exc):
    """The headers of a 405 answer: Allow, naming the methods the path takes (Starlette puts them on its exception), in
    a steady order. None when the exception names none."""
    allow = (getattr(exc, "headers", None) or {}).get("Allow")
    if not allow:
        return None
    return {"Allow": ", ".join(sorted(m.strip() for m in allow.split(",")))}


def _health(site):
    """(status, answer) for GET /health, which Docker's HEALTHCHECK asks: 200 {"ok": true, "version"} while the
    database opens and takes a write (an empty one, rolled back), else 503 with a short reason (the details go to
    the log, not to whoever asks)."""
    try:
        connection = site.database.connect("site")
    except DB_ERRORS:
        log.exception("the health check could not open the database")
        return 503, {"ok": False, "version": __version__, "reason": "the database cannot be opened"}
    try:
        # A write lock taken and given back: the file, its folder and the write-ahead log all take writes (SQLite's
        # BEGIN IMMEDIATE), or the server does (its database-wide write lock, db.immediate).
        if site.database.kind == "sqlite":
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("ROLLBACK")
        else:
            with db.immediate(connection):
                pass
    except DB_ERRORS:
        log.exception("the health check could not write to the database")
        return 503, {"ok": False, "version": __version__, "reason": "the database cannot be written"}
    finally:
        connection.close()
    # run: a mark of this run of the server, new at each start, so a page waiting for a restart knows the new one.
    return 200, {"ok": True, "version": __version__, "run": site.run}


async def _check_password(site, request, login_id, password, way=None):
    """(the account, None) for a right ID and password, (None, None) for a wrong one, or (None, why) when the try
    must wait: why is (the page's words, the API's message, the seconds to wait: a 429's Retry-After). The check
    runs on a worker thread (Site.gate), once: a banned account's own password is no wrong one, and its ban's reason
    is kept in the request for control.ban_note to say (the account is still None here, as for any failed sign-in).

    Every try counts against the address's sign-ins a minute. Right before the check, with nothing awaited between,
    the limits on wrong passwords are read and the try is counted as wrong, then taken back if it was right: tries
    sent at once see each other, so none slips past the limit while others are being checked, and right ones in a
    burst never hold each other back (only HASHING_AT_ONCE are being checked at any moment at the players' door, and
    ADMIN_HASHING_AT_ONCE at the admin door, each in turns of its own: Site.gate). Wrong passwords hold
    back the ID at the address they came from (other IDs behind it go on), the address once they pass its own looser
    ceiling for any IDs, and the ID from every address but the server PC (app.TRIES, ADDRESS_TRIES, ID_TRIES).

    Each site's door counts its own (Site.door): an outsider's guesses at the players' door never hold back the admin
    door. The admin door holds back none of this PC's own visits for wrong passwords (_admin_own_pc): only the owner
    makes them, so nobody can keep the owner out of their admin site; a wrong password there is still no sign-in.

    `way` (the door's name, "site", "admin" or "launcher": outside.door_of) is given by the doors that sign people in: there, a password
    that is not the account's own is tried in the directories that serve the door (outside.by_password), outside the
    gate (a directory's answer takes the network's time, not this PC's), counted as wrong until it is right; what a
    directory decided against is raised as outside.Refused, after the counts."""
    address, local = _address(request), _local(request)
    door = site.door(request)
    # The admin door's visits that only this PC can make: nothing but the sign-ins a minute holds them back.
    own = _admin_own_pc(site, request)
    if not door.sign_in_allowed(address):
        return None, ("signin.wait", "too many sign-ins from this address; wait a minute", door.sign_in_wait(address))
    async with site.gate():
        if not own and door.too_many(address):
            return None, ("signin.wait", "too many failed sign-ins from this address; wait a few minutes",
                          door.wrong_wait(address))
        # The ID at this address, and from anywhere: never the latter for a visit from this PC (the owner can always
        # sign in at the server itself).
        here = not own and door.held_here(address, login_id)
        anywhere = not own and not local and door.id_held(login_id)
        if here or anywhere:
            # Until every limit that holds it lets go.
            wait = max(door.here_wait(address, login_id) if here else 0, door.id_wait(login_id) if anywhere else 0)
            return None, ("signin.wait.id", "too many wrong passwords for this ID; wait a few minutes", wait)
        marks = door.failed(address, login_id, local or own)
        # The check and its look into the database on a thread of the long work's own (the request's connection opened
        # there too): the site's own threads go on meanwhile.
        row, banned = await long(_password_matches, site, login_id, password)
    refused = None
    if row is None and banned is None and way is not None:
        from opendmt3.server.web import outside
        if outside.directories(site, way):
            try:
                row, banned = await long(outside.by_password, site, way, login_id, password)
            except outside.Refused as e:
                refused = e
    if row is not None or banned is not None or (refused is not None and refused.proven):
        # The right password: an enabled account's, or a banned account's own (its reason is said to whoever knows it,
        # so it tells nothing a guess could use): never counted as a wrong one.
        door.forgive(marks)
    else:
        # Who tried which ID from where (never the password); %r keeps a typed line break on one log line.
        log.warning("a wrong password for the ID %r from %s (%s)", str(login_id)[:32], address, request.url.path)
    work = REQUEST.get()
    if work is not None:
        # What this check found of a ban, for control.ban_note: the password is never checked a second time.
        work.banned = (login_id, banned) if banned is not None else None
    if refused is not None:
        raise refused
    return row, None


def _admin_own_pc(site, request):
    """True for a visit to the admin site that only this PC can make: from this PC itself (_local), or any that came
    straight (no forwarded header) when only this PC reaches the admin site (Site.admin_local_only: in Docker its port
    published on the PC's loopback alone, where every visit comes from the Docker gateway). Through a proxy (./dmt3
    expose --admin-public) a visit is anyone's. For the sign-in limits alone: it signs nobody in."""
    if not admin_side(request):
        return False
    if _local(request):
        return True
    return bool(site.admin_local_only) and not any(name in request.headers for name in FORWARDED)


def _password_matches(site, login_id, password):
    """One check of the password (accounts.check_sign_in), on the request's connection: (the account whose ID and
    password these are, None), (None, the ban's reason) for a banned account's own password, or (None, None) for any
    other (a wrong password, an unknown ID, a disabled account without a reason, answered as any wrong password)."""
    store = site.accounts()
    try:
        code, row = store.check_sign_in(login_id, password)
        if code != "disabled":
            return row, None
        # The right password of a disabled account: its ban's reason, when it has one.
        account = store.by_login((login_id or "").strip())
        return None, account["ban_reason"] if account is not None else None
    finally:
        store.db.close()


def _accounts_call(site, method, *args, **kwargs):
    """Accounts.<method>(*args, **kwargs) on the request's connection, for a worker thread (Site.hashed runs the ones
    that make a password this way)."""
    store = site.accounts()
    try:
        return getattr(store, method)(*args, **kwargs)
    finally:
        store.db.close()


# ------------------------------------------------------------------ what a page and its API twin both show

def _marked(songs, row):
    """A play as the pages show it (profile.play), with the best it was weighed against: `before` (None before the
    player's first play of the chart), `new` (it beat that best: a page's NEW) and `gain` (by how much)."""
    beat = row["prior_best"] is not None and row["score"] > row["prior_best"]
    return dict(profile.play(songs, row), before=row["prior_best"], new=beat,
                gain=row["score"] - row["prior_best"] if beat else None)


def _recent(site, account_id=None, limit=15):
    """Home's recent plays: the newest `limit` of one player's or everyone's, each marked when it beat the player's
    best on the chart before it, and how many there are in all (the list says when it is cut). Everyone's are kept
    until the plays change (cache.py); one player's are a look into their own index (well under a millisecond)."""
    store = _records(site)
    try:
        if account_id is None:
            # Everyone's newest and their count (a read of every enabled player's plays: 31 ms on 1,000,000), kept.
            rows = _kept(site, store, ("recent", limit), lambda: store.recent(None, limit, before=True))
            total = site.lists.get(store.db, ("count",), lambda: store.count(None))
        else:
            rows, total = store.recent(account_id, limit, before=True), store.count(account_id)
    finally:
        store.db.close()
    songs = cat.load(site.data_dir)
    return [_marked(songs, r) for r in rows], total


def _new_records(site, limit=10):
    """The newest plays that beat the player's previous best on the same chart (records.new_records), with the
    gain over that best, enabled players only; kept until the plays change."""
    store = _records(site)
    try:
        rows = _kept(site, store, ("new_records", limit), lambda: store.new_records(limit))
    finally:
        store.db.close()
    songs = cat.load(site.data_dir)
    return [_marked(songs, r) for r in rows]


def _records(site):
    """The records service on the request's connection (Site.connect; its close() leaves it to the request)."""
    return rec.Records(site.connect())


def _kept(site, store, key, make):
    """make()'s list (rows of the database, as dicts) kept by the site until the plays change (cache.py): the same
    list for every request until a play is kept or a player changes."""
    return site.lists.get(store.db, key, lambda: [dict(row) for row in make()])


_mode_name = profile.mode_name


def _placed(rows):
    """A ranking's rows (records.rankings and its kin, best first) with places: equal totals share a place."""
    out, place, last = [], 0, None
    for i, r in enumerate(rows):
        if r["total"] != last:
            place, last = i + 1, r["total"]
        out.append({"place": place, "player": r["player"], "dj_name": r["dj_name"], "total": r["total"],
                    "charts": r["charts"]})
    return out


def _rankings(site, mode, by="total"):
    """A mode's ranking with places (equal totals share a place); by "total" or "best30" (records.rankings), kept
    until the plays change."""
    store = _records(site)
    try:
        rows = _kept(site, store, ("rankings", mode, by), lambda: store.rankings(mode, by))
    finally:
        store.db.close()
    return _placed(rows)


# The Rankings page's past months: this many before the one running.
MONTHS_BACK = 12


def _month_start(now, back=0):
    """The first moment of the month `back` months before the one `now` is in, on the server's clock (-1: the next
    month's)."""
    t = time.localtime(now)
    year, month = t.tm_year, t.tm_mon - back
    # Months counted past the year's ends move the year.
    while month < 1:
        month, year = month + 12, year - 1
    while month > 12:
        month, year = month - 12, year + 1
    return int(time.mktime((year, month, 1, 0, 0, 0, 0, 0, -1)))


def _month_rankings(site, mode, now=None):
    """A mode's ranking of this calendar month (records.rankings_between, the server's clock) with places, and the
    first three of each of the MONTHS_BACK months before it that anybody played in: {"start", "rows", "past":
    [{"start", "rows"}]}, newest month first."""
    now = now if now is not None else time.time()
    # The month's bounds, and each past month's (start, end), newest first.
    starts = [_month_start(now, back) for back in range(-1, MONTHS_BACK + 1)]
    months = tuple((starts[i + 1], starts[i]) for i in range(1, MONTHS_BACK + 1))
    store = _records(site)
    try:
        # Kept until the plays change, for this month's bounds (the next month asks for other ones).
        rows = _kept(site, store, ("month", mode, starts[1], starts[0]),
                     lambda: store.rankings_between(mode, starts[1], starts[0]))
        past = site.lists.get(store.db, ("past", mode, months),
                              lambda: [[n, [dict(r) for r in top]] for n, top in store.past_months(mode, list(months))])
    finally:
        store.db.close()
    return {"start": starts[1], "rows": _placed(rows),
            "past": [{"start": starts[n + 2], "rows": _placed_rows(top)} for n, top in past]}


def _level_rows(connection, data_dir):
    """Every enabled player with experience, highest first (the Platinum Crew service's DJ title ranking: the level,
    then the experience in it, which the experience alone orders, a level holding the experience up to its top): each
    as its DJ card counts it (cards.view: the stages cleared by the game's table, with an admin's change), with its
    icon, level and the level's bounds. Equal experience shares a place; the lower account number first among them.
    Nothing without the game's table of levels (no card has a level then)."""
    tables = cards.load(data_dir)
    if not tables.get("levels"):
        return []
    # Every player's experience of their cleared stages in one query (cards.experience_by_account: the same count as
    # each card's), with the admin's change on top as each card has it.
    earned = cards.experience_by_account(connection, tables)
    rows = []
    for row in connection.execute("SELECT * FROM accounts WHERE disabled = 0").fetchall():
        exp = players.experience(row, earned.get(row["id"], 0))
        if exp <= 0:
            # Nothing cleared and no admin's change: no level of its own to rank.
            continue
        number = cards.level(tables, exp)
        start, next_level = cards.bounds(tables, number)
        rows.append({"player": row["id"], "dj_name": row["dj_name"], "icon": cards.shown(row, tables)[0], "exp": exp,
                     "level": number, "level_start": start, "next_level": next_level})
    rows.sort(key=lambda r: (-r["exp"], r["player"]))
    place, last = 0, None
    for i, r in enumerate(rows):
        # Equal experience shares the place of the first of them.
        if r["exp"] != last:
            place, last = i + 1, r["exp"]
        r["place"] = place
    return rows


def _levels(site):
    """The ranking by level (_level_rows), kept until the plays change, for the card tables and the song list it was
    made with (the levels come from the one, the charts' levels from the other)."""
    store = _records(site)
    try:
        # The files' stamps first, then what is made of them inside (as a song's boards are: _song).
        stamps = (files.stamp(os.path.join(site.data_dir, cards.FILE)),
                  files.stamp(os.path.join(site.data_dir, cat.FILE)))
        return site.lists.get(store.db, ("levels", stamps), lambda: _level_rows(store.db, site.data_dir))
    finally:
        store.db.close()


def _podium_rows(connection, data_dir, mode, pattern):
    """Each song's podium on one pattern of a mode (records.podiums) with each place's DJ: {song: [{"place", "player",
    "dj_name", "icon", "score", "at"}]}, the places in order (equal scores: the earlier play first, as the service had
    them), each DJ's icon as their card shows it."""
    found = rec.Records(connection).podiums(mode, pattern)
    tables = cards.load(data_dir)
    # Every enabled player's name and icon at once (a podium's players are enabled ones: records.podiums).
    who = {row["id"]: (row["dj_name"], cards.shown(row, tables)[0])
           for row in connection.execute("SELECT * FROM accounts WHERE disabled = 0")}
    return {song: [{"place": i + 1, "player": player, "dj_name": who[player][0], "icon": who[player][1],
                    "score": score, "at": at} for i, (player, score, at) in enumerate(places) if player in who]
            for song, places in found.items()}


def _podiums(site, mode, pattern):
    """Each song's podium on one pattern of a mode, as the Rankings page's By song shows it: the most played song
    first (as Songs: _songs), each with its title, composer, jacket and this chart's level, and its places. The
    podiums are kept until the plays change, for the song list and the card tables they were made with."""
    songs = _songs(site, sets=mode == messages.CLUB)
    store = _records(site)
    try:
        stamps = (files.stamp(os.path.join(site.data_dir, cards.FILE)),
                  files.stamp(os.path.join(site.data_dir, cat.FILE)))
        boards = site.lists.get(store.db, ("podiums", mode, pattern, stamps),
                                lambda: _podium_rows(store.db, site.data_dir, mode, pattern))
    finally:
        store.db.close()
    catalog = cat.load(site.data_dir)
    return [dict(s, level=cat.level(catalog, s["number"], mode, pattern), places=boards[s["number"]])
            for s in songs if boards.get(s["number"])]


def _week_start(now, back=0):
    """The first moment of the week `back` weeks before the one `now` is in: its Monday at midnight on the server's
    clock (-1: the next week's), as the month is the calendar month (_month_start)."""
    t = time.localtime(act._day_start(now))
    # Back to the week's Monday (Monday is weekday 0), then whole weeks; mktime takes a day before the month's first
    # or past its last and moves the month (and the year) with it, and finds the clock's change of the day itself.
    return int(time.mktime((t.tm_year, t.tm_mon, t.tm_mday - t.tm_wday - 7 * back, 0, 0, 0, 0, 0, -1)))


def _week_rankings(site, mode, now=None):
    """A mode's ranking of this week (its Monday at midnight to the next one's, the server's clock), by total as
    records.rankings_between makes a stretch's, with places: {"start", "rows"}."""
    now = now if now is not None else time.time()
    start, end = _week_start(now), _week_start(now, -1)
    store = _records(site)
    try:
        # Kept until the plays change, for this week's bounds (the next week asks for other ones).
        rows = _kept(site, store, ("week", mode, start, end), lambda: store.rankings_between(mode, start, end))
    finally:
        store.db.close()
    return {"start": start, "rows": _placed(rows)}


def _week_name(w, start):
    """A week by its first moment, in the page's words: its first day, "From Monday, November 16" ("11월 16일 월요일부터")."""
    t = time.localtime(start)
    return w("rankings.week.from", month=w("month.%d" % t.tm_mon), day=t.tm_mday)


def _placed_rows(rows):
    """Rows that come with their places (records.past_months) as the pages show a ranking's rows."""
    return [{"place": r["place"], "player": r["player"], "dj_name": r["dj_name"], "total": r["total"],
             "charts": r["charts"]} for r in rows]


def _month_name(w, start):
    """A month by its first moment, in the page's words: "November 2026", "2026년 11월"."""
    t = time.localtime(start)
    return w("month.name", month=w("month.%d" % t.tm_mon), year=t.tm_year)


def _modes(site):
    """The modes an enabled player has cleared a stage in (records.modes), kept until the plays change."""
    store = _records(site)
    try:
        return site.lists.get(store.db, ("modes",), store.modes)
    finally:
        store.db.close()


def _songs(site, sets=False):
    """Every song in the server's list, and any song cleared that is not in it, with what was played; or (sets) CLUB's DJ
    sets, each with the number its plays are kept under (messages.SETS_FROM) and how many stages it has."""
    store = _records(site)
    try:
        # What was played of each song (a read of every play: 0.4 s on 1,000,000), kept until the plays change.
        played = {r["song"]: r for r in _kept(site, store, ("songs",), store.songs)}
    finally:
        store.db.close()
    songs = cat.load(site.data_dir)
    out = []
    listed = {messages.SETS_FROM + n for n in songs.sets} if sets else set(songs)
    for number in listed | {n for n in played if (n >= messages.SETS_FROM) == sets}:
        song, stats = songs.get(number, {}), played.get(number)
        out.append({"number": number, "title": cat.title(songs, number), "genre": song.get("genre", ""),
                    "composer": song.get("composer", ""), "plays": stats["plays"] if stats else 0,
                    "players": stats["players"] if stats else 0, "best": stats["best"] if stats else None,
                    "stages": _set_stages(songs, number),
                    "jacket": cat.jacket_path(site.data_dir, number) is not None})
    # Played songs first, the most played on top; the rest by title.
    out.sort(key=lambda s: (-s["plays"], s["title"].lower(), s["number"]))
    return out


def _set_stages(songs, number):
    """How many stages a CLUB set has (None for a song, or a set the list does not have)."""
    found = songs.sets.get(number - messages.SETS_FROM) if number >= messages.SETS_FROM else None
    return found["stages"] if found else None


def _songs_found(rows, query):
    """What the Songs page's Find leaves of the songs (_songs): those whose title or composer has `query` in any case,
    or whose number it is. Nothing to find leaves every song."""
    if not query:
        return rows
    q = query.lower()
    return [s for s in rows if q in s["title"].lower() or q in s["composer"].lower() or q == str(s["number"])]


def _song(site, number):
    """One song's charts: per mode and pattern, each player's best with places. None for an unknown song.

    The boards (each player's best on each chart, read from every play, made into boards with places: 16 ms for the
    most played song's 8,000 rows on 300,000 plays) are kept until the plays change, for the song list they were made
    with (its levels)."""
    store = _records(site)
    try:
        # The song list's stamp first, then what is made of it inside: a song list put in place between the two never
        # goes in under the newer stamp.
        stamp = files.stamp(os.path.join(site.data_dir, cat.FILE))
        charts = site.lists.get(store.db, ("song boards", number, stamp),
                                lambda: _boards(cat.load(site.data_dir), number, store.boards(number)))
    finally:
        store.db.close()
    songs = cat.load(site.data_dir)
    stages = _set_stages(songs, number)
    if number not in songs and stages is None and not charts:
        return None
    song = songs.get(number, {})
    return {"number": number, "title": cat.title(songs, number), "genre": song.get("genre", ""),
            "composer": song.get("composer", ""), "charts": charts, "stages": stages,
            # A CLUB set's page: its number in the game, and the jackets its DJs' stages may show.
            "set": number - messages.SETS_FROM if number >= messages.SETS_FROM else None,
            "jacket": cat.jacket_path(site.data_dir, number) is not None}


def _boards(songs, number, rows):
    """The song's boards from each player's best on each of its charts (records.boards, best first per chart): per mode
    and pattern, with its level and each row's place (equal scores share one)."""
    charts = {}
    for r in rows:
        chart = charts.setdefault((r["mode"], r["pattern"]), {"mode": r["mode"], "mode_name": _mode_name(r["mode"]),
                                                               "pattern": r["pattern"], "rows": [],
                                                               "level": cat.level(songs, number, r["mode"],
                                                                                  r["pattern"])})
        board = chart["rows"]
        place = board[-1]["place"] if board and board[-1]["score"] == r["score"] else len(board) + 1
        board.append(dict({"place": place, "player": r["player"], "dj_name": r["dj_name"], "score": r["score"],
                           "at": r["at"]}, **profile.result(songs, r)))
    return list(charts.values())


def _dj(site, player):
    """A player's page by their account number (services/profile.py, shared with the launcher). None for nobody
    (or a disabled account).

    What it makes of the player's plays (their numbers, best scores, newest plays, plays by week, mode and song: 0.7 s
    for the busiest player of 1,000,000 plays) is kept until the plays change, for the day it was made (the weeks end
    today); their sessions and play time are read each time (an open session's time grows by itself)."""
    connection = site.connect()
    try:
        row = connection.execute("SELECT * FROM accounts WHERE id = ?", (player,)).fetchone()
        if row is None or row["disabled"]:
            return None
        # The day (its weeks end today) and the song list's and the card tables' files (its titles, levels and card
        # come from them) are part of what it is made of.
        day = act._day_start(time.time())
        tables = (files.stamp(os.path.join(site.data_dir, cat.FILE)),
                  files.stamp(os.path.join(site.data_dir, cards.FILE)))
        # Made of the player's own plays alone: kept while others play, made again once they play (their newest
        # play: the last entry of their part of the index on (account, time)).
        def made_now():
            # The account read again after the state the list is kept under (Lists.get reads that first): a rename or
            # a new card committed between the two never goes in under the newer state.
            again = connection.execute("SELECT * FROM accounts WHERE id = ?", (player,)).fetchone()
            return profile.dj_plays(connection, site.data_dir, again if again is not None else row)
        made = site.lists.get(connection, ("dj", player, day, tables), made_now,
                              newest=("SELECT id FROM plays WHERE account_id = ? ORDER BY played_at DESC, id DESC"
                                      " LIMIT 1", (player,)))
        sessions = act.Activity(connection).sessions(player)
    finally:
        connection.close()
    return profile.dj_page(made, sessions)


def _dj_places(site, player):
    """A player's place in each mode's ranking by total, as the Rankings page counts places (equal totals share
    one), and how many are ranked: [{"mode", "mode_name", "place", "of"}], the game's order. From every enabled
    player's totals (records.totals: 0.3 s on 1,000,000 plays), kept until the plays change."""
    store = _records(site)
    try:
        totals = site.lists.get(store.db, ("totals",),
                                lambda: {mode: dict(players) for mode, players in store.totals().items()})
    finally:
        store.db.close()
    places = rec.places_in(totals, player)
    return [{"mode": mode, "mode_name": _mode_name(mode), "place": place, "of": of}
            for mode, (place, of) in sorted(places.items())]


def _mode_asked(text, modes):
    """The mode a request asks for: a number from 0 to 255, else None. Without one, the first mode played."""
    if text is None or text == "":
        return modes[0] if modes else 0
    try:
        mode = int(text)
    except ValueError:
        return None
    return mode if 0 <= mode <= 255 else None


def _pattern_asked(text, mode=None):
    """The pattern a request asks for (By song): one of the game's four, 1 when none is asked, else None. A CLUB set has
    no patterns: always the one its plays are kept on."""
    if mode == messages.CLUB:
        return messages.SET_PATTERN
    if text is None or text == "":
        return 1
    # ASCII digits alone (_digits: "\u0663" is no 3 here), one of the four.
    return int(text) if _digits(text) and len(text) < 3 and int(text) in PATTERNS else None


def _song_number(request):
    """A song number from the path, or None when it cannot be one (the game's numbers are 32-bit)."""
    number = request.path_params["number"]
    return number if 0 <= number < 2 ** 32 else None


def _cabinets(site):
    """The cabinets connected now, with who is logged in on each."""
    game = presence.of(site)
    if not game.present:
        return []
    out = []
    store = site.accounts()
    try:
        # A copy of the links (presence: GameServer.live in one process): the loop goes on opening and closing them
        # meanwhile. Their players' DJ names in one statement.
        live = [conn for conn in game.links() if conn["online"]]
        names = store.dj_names(conn["player"] for conn in live if conn["player"])
        for conn in live:
            out.append({"address": conn["address"], "version": conn["version"],
                        "player": names.get(acc.fold(conn["player"])) if conn["player"] else None,
                        "login_id": conn["player"]})
    finally:
        store.db.close()
    return out


def _rail(site, request):
    """The admin site's state rail, under its band on every admin page (the control room's first look): whether the game
    server is on and its port, the cabinets connected and the launchers heard now (launchers.NOW), maintenance, how long
    the server has run, and the players' site's address. All from memory and the files every page reads anyway: no
    query, so every admin page can carry it."""
    game = presence.of(site)
    # A copy of the links (presence), as the Status page counts them: only those that said who they are.
    cabinets = game.online()
    launchers = sum(1 for row in site.launchers.view() if row["now"])
    started = game.started()
    up = int(time.time() - started) if started is not None else None
    address, _ = _players_address(site, request)
    return {"game": game.present, "game_port": site.game_port, "cabinets": cabinets, "launchers": launchers,
            "maintenance": maintenance.read(site.data_dir) is not None, "up": up, "address": address}


def _cabinets_for(site, row):
    """The cabinets connected now, as the account `row` may see them: an admin all of it, a player only who
    plays on each (the DJ name). A cabinet's address and a player's login ID (half of what signs them in) are
    for the admins."""
    cabinets = _cabinets(site)
    if row["is_admin"]:
        return cabinets
    return [{"player": c["player"]} for c in cabinets]


def _known_cabinets(site):
    """Every cabinet seen, with whether it is connected now and who plays on it."""
    live = {}
    for c in _cabinets(site):
        live[c["address"].rsplit(":", 1)[0]] = c
    activity = site.activity()
    try:
        # Each cabinet's sessions and plays, kept until a session starts or a play is kept (cache.py, with the state
        # activity.COUNTS_STATE says); the cabinets themselves (their names, when last seen) read each time.
        counts = site.lists.get(activity.db, ("cabinet counts",), activity.cabinet_counts,
                                newest=act.Activity.COUNTS_STATE)
        rows = activity.cabinets(counts)
    finally:
        activity.db.close()
    for r in rows:
        now = live.get(r["host"])
        r["connected"] = now is not None
        r["player"] = now["player"] if now else None
    return rows


def _status(site):
    """The server's state and numbers for the admin's Status tab and GET /api/v1/server."""
    activity = site.activity()
    try:
        numbers = activity.status()
    finally:
        activity.db.close()
    made = bak.all_backups(site.data_dir)
    if site.database.kind == "sqlite":
        size = sum(os.path.getsize(p) for p in (site.db_path, site.db_path + "-wal") if os.path.isfile(p))
    else:
        # A server's database: the bytes it takes there, as the server counts them (its dialect's SIZE).
        connection = site.connect()
        try:
            size = int(connection.execute(site.database.dialect.SIZE).fetchone()[0] or 0)
        finally:
            connection.close()
    return dict(numbers, version=__version__, game_port=site.game_port, connected=len(_cabinets(site)),
                started=int(presence.of(site).started()) if presence.of(site).present else None,
                database_bytes=size, last_backup=made[0]["at"] if made else None,
                maintenance=maintenance.read(site.data_dir) is not None)


def _to_look_at(site, user, now=None):
    """What the admin may want to look at, each only when it is so, as (key, values, page to fix it on or None) for
    the Status page's words: no backup in the last BACKUP_DAYS days, no song list, no installer to hand out, and
    every account but the admin's own disabled (theirs cannot be: they are signed in with it)."""
    now = now if now is not None else time.time()
    out = []
    made = bak.all_backups(site.data_dir)
    if not made or now - made[0]["at"] > BACKUP_DAYS * 86400:
        # The newest backup is the first; none at all counts the same.
        out.append({"key": "backup", "values": {"days": BACKUP_DAYS}, "href": "/admin/backups"})
    if not cat.load(site.data_dir):
        # Without it songs show by number and the DJ cards have nothing to choose from; the Song list tab imports it.
        out.append({"key": "songs", "values": {}, "href": "/admin/song_list"})
    elif cat.older(site.data_dir):
        # An older version read it: the sets by their numbers, the DJ cards' levels by one rank.
        out.append({"key": "songs.older", "values": {}, "href": "/admin/song_list"})
    if downloads.installer_path(site.downloads) is None:
        # The folder named, so the admin knows where the file goes; in Docker that folder is inside the server's
        # volume, out of the admin's reach, so the command that puts the file there is named instead (_look_text).
        # In a container, the command that puts it there with it (on a cluster, kubectl's: _installer_where).
        out.append({"key": "installer", "values": dict({"file": INSTALLER, "folder": site.downloads},
                                                       **{k: v for k, v in _installer_where(site).items()
                                                          if k != "folder"}), "href": None})
    store = site.accounts()
    try:
        # A CASE, not SUM(disabled = 0): PostgreSQL sums no comparison (a boolean there), where SQLite and MySQL
        # sum its 0 or 1.
        others, enabled = store.db.execute("SELECT COUNT(*), COALESCE(SUM(CASE WHEN disabled = 0 THEN 1 ELSE 0 END), 0)"
                                           " FROM accounts WHERE id != ?", (user["id"],)).fetchone()
    finally:
        store.db.close()
    if others and not enabled:
        # Other accounts there are, and none of them can sign in or play.
        out.append({"key": "accounts", "values": {}, "href": "/admin/players"})
    return out


def _first_steps(site, request, server):
    """A new server's first steps (the Status tab's head and GET /api/v1/server's first_steps): the song list read, an
    account besides the owner's, the installer the Download page hands out, and a launcher on this server. Each is done
    once the server shows it is so; a launcher's is a launcher that signed in or only asked (known while the server
    runs) or a cabinet that ever connected (kept for good). `server` is _status(site)'s numbers. The group shows until
    every step is done or the owner hid it (services/first_steps.py): {"shown", "hidden", "steps"}, each step
    {"key", "done", "values", "href"}, `href` the page that does it, or None where a value is copied instead (the
    installer's folder, or in a container the command that puts it there; the launcher's address for this server)."""
    songs = cat.load(site.data_dir)
    accounts = server["accounts"]["all"]
    # The installer: where it goes, as the list to look at says it (_look_text): in a container the command instead.
    where = _installer_where(site)
    # The players' site's address as the launcher asks for it (the Download page's), and whether other PCs reach it.
    host, port = _host_port(site, request)
    heard = len(site.launchers.view()) + site.launchers.anonymous()["count"]
    steps = [
        {"key": "songs", "done": bool(songs), "values": {"n": len(songs)}, "href": "/admin/song_list"},
        {"key": "players", "done": accounts > 1, "values": {"n": accounts}, "href": "/admin/players#make"},
        {"key": "installer", "done": downloads.installer_path(site.downloads) is not None,
         "values": dict(where, file=INSTALLER), "href": None},
        {"key": "launcher", "done": bool(heard or server["cabinets"]),
         "values": {"address": "%s:%d" % (host, port), "reached": _players_address(site, request)[1]}, "href": None},
    ]
    hidden = first_steps.hidden(site.data_dir)
    return {"shown": hidden is None and not all(step["done"] for step in steps), "hidden": hidden, "steps": steps}


def _installer_where(site):
    """Where the Download page's installer goes, for a new server's steps and the list to look at: outside a container
    the downloads folder; in one, the command that puts it there, its runner's own (a cluster's kubectl from a PC that
    reaches it, a container started by hand's docker cp), else ./dmt3's (Docker Compose's). On a cluster said so
    ("cluster"), as its words differ: no server PC there."""
    if not sources.in_container():
        return {"folder": site.downloads}
    where = {"command": site.runner.commands.get("installer") or "./dmt3 setup --installer FILE"}
    if site.runner.kind == "kubernetes":
        where["cluster"] = True
    return where


def _first_step_text(w, step):
    """A first step's state in the page's words (the page and its API twin say the same): done, or what is left, the
    installer's with its file's name and where it goes."""
    if step["done"]:
        # One song is said as one (the only count of one a done step can have).
        one = step["key"] == "songs" and step["values"]["n"] == 1
        return w("first.songs.done.one" if one else "first.%s.done" % step["key"], **step["values"])
    if step["key"] == "installer":
        # Where it goes: a folder of this PC, or in a container the command that puts it there (on a cluster, from a
        # PC kubectl reaches it from).
        values = step["values"]
        return w("first.installer.cluster" if values.get("cluster") else "first.installer.command" if "command" in
                 values else "first.installer.todo")
    return w("first.%s.todo" % step["key"])


def _hide_first_steps(site, who):
    """The Status tab's first steps hidden for good (services/first_steps.py), with a line in the change log when they
    were not hidden yet; returns their state as hidden() gives it."""
    state, changed = first_steps.hide(site.data_dir, who=who)
    if changed:
        _log_change(site, who, "hid the first steps")
    return state


def _look_text(w, item):
    """A line of _to_look_at in the page's words (the Status page and its API twin say the same): its key's words
    with its values, the installer's in Docker with the command to run on the server PC instead of a folder (on a
    cluster, kubectl's, from a PC that reaches it)."""
    if item["key"] == "installer" and item["values"].get("cluster"):
        return w("status.look.installer.cluster", command=item["values"]["command"])
    if item["key"] == "installer" and sources.in_container():
        return w("status.look.installer.command")
    return w("status.look." + item["key"], **item["values"])


def breakable_path(path):
    """A path (or a file's name) as HTML a line may break after each of its separators and never inside a name: on a
    phone a long folder takes the lines it needs, each ending at a / or a \\ (the launcher's rule for its paths), where
    one unbroken run of letters made the page wider than the phone. Its words escaped; only <wbr> added."""
    return Markup("<wbr>").join(escape(part) for part in re.split(r"(?<=[/\\])", str(path)) if part)


def _look_html(w, item):
    """_look_text's line for the page itself, as HTML: the same words, each of its values (a folder, a file) breakable
    after its separators (breakable_path). The API's twin keeps the plain line."""
    if item["key"] == "installer" and sources.in_container():
        return escape(_look_text(w, item))
    values = {name: breakable_path(value) if isinstance(value, str) else value for name, value in item["values"].items()}
    # The words escaped as any text is, the values put in as the HTML they are.
    return Markup(escape(w("status.look." + item["key"]))).format(**values) if values else \
        escape(w("status.look." + item["key"]))


def _log(site, limit=100):
    """What the admins changed, and the messages the game server received, newest first."""
    connection = site.connect()
    try:
        changes = [dict(r) for r in connection.execute(
            "SELECT at, who, what FROM changes ORDER BY id DESC LIMIT ?", (limit,))]
    finally:
        connection.close()
    # A copy of what the game server kept (presence: GameServer.received in one process), newest first.
    received = presence.of(site).received()[::-1][:limit * 2]
    return {"changes": changes, "messages": [dict(m, at=int(m["at"])) for m in received]}


# The plays log: the days a filter can go back (otherwise every play), and plays a page.
LOG_DAYS = (1, 7, 30)
LOG_PAGE = 50
# The CSV's columns, the file's first line.
LOG_COLUMNS = ("when", "dj", "mode", "song", "title", "pattern", "score", "rank", "max_combo", "trophy")


def _digits(text):
    """Whether a query's value is a whole number in ASCII digits: str.isdigit() alone takes "²", which int() refuses
    (a failure with a traceback), and "１", which no program means as a number."""
    return text.isascii() and text.isdigit()


def _plays_wanted(params):
    """The plays log's filter from a request's query: player (an account number), days (one of LOG_DAYS; otherwise
    every play), q (a word in the song title) and page (1 and up). What cannot be read is no filter (page 1); `unread`
    names those values, which the page goes on without and the API refuses."""
    player = params.get("player", "")
    days = params.get("days", "")
    page = params.get("page", "")
    # A page number of a sane length, 1 or more.
    page_read = _digits(page) and len(page) < 7 and int(page) > 0
    wanted = {"player": int(player) if _digits(player) and len(player) < 19 else None,
              "days": int(days) if days in [str(d) for d in LOG_DAYS] else None,
              # A word of a sane length: a title is a few dozen characters.
              "q": params.get("q", "").strip()[:64],
              "page": int(page) if page_read else 1}
    # Each value given that could not be read: its filter is left out.
    wanted["unread"] = [name for name, given, read in (("player", player, wanted["player"] is not None),
                                                       ("days", days, wanted["days"] is not None),
                                                       ("page", page, page_read)) if given and not read]
    return wanted


def _songs_with(songs, word):
    """The numbers of the songs whose title has the word (in any case), and the song of that number when the word is
    one ("77" or "#77", as a song missing from the list is shown)."""
    word = word.casefold()
    found = [number for number, song in songs.items() if word in (song.get("title") or "").casefold()]
    # CLUB's sets by their titles too, under the numbers their plays are kept with.
    found += [messages.SETS_FROM + number for number, entry in songs.sets.items() if word in entry["title"].casefold()]
    digits = word[1:] if word.startswith("#") else word
    if _digits(digits) and len(digits) < 11 and int(digits) not in found:
        found.append(int(digits))
    return found


def _log_filter(site, wanted, now=None):
    """The records' filter for a plays log request: (account, since, songs)."""
    now = now if now is not None else time.time()
    since = now - wanted["days"] * 86400 if wanted["days"] else None
    songs = _songs_with(cat.load(site.data_dir), wanted["q"]) if wanted["q"] else None
    return wanted["player"], since, songs


def _log_play(songs, row):
    """A row of the plays log as the page and the file show it."""
    return {"id": row["id"], "at": row["played_at"], "player": row["account_id"], "dj": row["dj_name"],
            "login_id": row["login_id"], "mode": row["mode"], "mode_name": _mode_name(row["mode"]),
            "song": row["song"], "title": cat.title(songs, row["song"]), "pattern": row["pattern"],
            "level": cat.level(songs, row["song"], row["mode"], row["pattern"]), "score": row["score"],
            "rank": grades.name(row["grade"]), "combo": row["combo"], "trophy": grades.TROPHIES[row["trophy"]]}


def _plays_log(site, wanted, now=None):
    """One page of the admin's plays log for a filter (_plays_wanted): the plays, what the filter leaves counted
    (plays, players, charts), whether there are older and newer pages, and the accounts to filter by."""
    account, since, songs = _log_filter(site, wanted, now)
    store = _records(site)
    try:
        # One more than a page: whether an older page exists, without counting.
        rows = store.log(account, since, songs, LOG_PAGE + 1, (wanted["page"] - 1) * LOG_PAGE)
        if since is None:
            # Every play the filter leaves (everyone's, one player's, some songs'), counted once until a play is kept
            # or a player changes (cache.py): counting all of them took 58 ms at every visit and page of the log on
            # 300,000 plays. A stretch of days moves with the clock, so it is counted each time (3 to 33 ms: a range of
            # the index on time).
            totals = site.lists.get(store.db, ("log totals", account, tuple(songs) if songs is not None else None),
                                    lambda: store.log_totals(account, None, songs))
        else:
            totals = store.log_totals(account, since, songs)
        # In the IDs' order without their case (the key: SQLite's NOCASE order on every backend).
        people = store.db.execute("SELECT id, login_id, dj_name FROM accounts ORDER BY login_key").fetchall()
    finally:
        store.db.close()
    catalog = cat.load(site.data_dir)
    return {"plays": [_log_play(catalog, r) for r in rows[:LOG_PAGE]], "totals": totals,
            "older": len(rows) > LOG_PAGE, "newer": wanted["page"] > 1,
            "people": [dict(p) for p in people]}


def _csv_cell(value):
    """Someone's own text in a CSV cell, never read as a formula by a spreadsheet (a DJ name is the player's own)."""
    text = str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def _plays_csv(site, wanted, now=None):
    """Every play a filter of the plays log leaves (not one page), newest first, as CSV text in pieces: the mark that
    tells a spreadsheet the file is UTF-8, the columns' names, then a row per play with its moment in ISO 8601 (the
    server's clock, with its offset from UTC)."""
    account, since, songs = _log_filter(site, wanted, now)
    catalog = cat.load(site.data_dir)
    # A connection of its own for the whole file (its rows are read piece by piece, past the request's turns on a
    # thread, after which a request's server connection goes back to its pool: web/work.py), closed with the file.
    store = rec.Records(site.database.connect("site"))
    try:
        out = io.StringIO()
        writer = csv.writer(out, lineterminator="\r\n")
        out.write("﻿")
        writer.writerow(LOG_COLUMNS)
        yield out.getvalue()
        for rows in store.log_all(account, since, songs):
            out.seek(0)
            out.truncate()
            for row in rows:
                play = _log_play(catalog, row)
                # From UTC to the server's own zone: a naive moment turned local asks Windows for a local time before
                # 1970 near the epoch, which it refuses (OSError); an aware one never does.
                moment = datetime.datetime.fromtimestamp(play["at"], datetime.timezone.utc).astimezone().isoformat(
                    timespec="seconds")
                writer.writerow((moment, _csv_cell(play["dj"]), play["mode_name"], play["song"],
                                 _csv_cell(play["title"]), play["pattern"], play["score"], play["rank"] or "",
                                 play["combo"] if play["rank"] else "", play["trophy"] or ""))
            yield out.getvalue()
    finally:
        # Closed when the file is done, or when the download stops half way (the generator is closed then).
        store.db.close()


def _plays_file(site, wanted):
    """Every play a filter of the plays log leaves as a CSV file (_plays_csv), named after today, as the Logs page and
    its API twin hand it out: written as it is read, so a long history never sits in memory whole."""
    # In lowercase: the tool, what it holds and the day (as the release's files are named).
    name = "opendmt3-plays-%s.csv" % time.strftime("%Y%m%d")
    return StreamingResponse(_counted(_plays_csv(site, wanted)), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": 'attachment; filename="%s"' % name})


def _counted(pieces):
    """A body made piece by piece (Starlette asks for each on a worker thread), each piece's processor time counted to
    the request as the rest of its work is (work.charged): a file of every play is the heaviest answer there is, and
    its caller's fair share counts it (app.Shares)."""
    step = charged(next)
    try:
        while True:
            try:
                piece = step(pieces)
            except StopIteration:
                return
            yield piece
    finally:
        # Closed with the body, when it ends or when the download stops half way: its connection is given back.
        pieces.close()


def _log_counts(site):
    """How many changes the log holds and how many game messages the server keeps, for the Logs page to say when
    its lists (_log) stop short."""
    connection = site.connect()
    try:
        changes = connection.execute("SELECT COUNT(*) FROM changes").fetchone()[0]
    finally:
        connection.close()
    return {"changes": changes, "messages": presence.of(site).message_count()}


def _log_change(site, who, what, account_id=None):
    """A line in the change log (the accounts' own changes write theirs in services/accounts.py), under the account it
    names when it names one (the admin's page of that player lists it)."""
    connection = site.connect()
    try:
        connection.execute("INSERT INTO changes (at, who, what, account_id) VALUES (?, ?, ?, ?)",
                           (int(time.time()), who, what, account_id))
    finally:
        connection.close()


# ------------------------------------------------------------------ what a page and its API twin both do

def _new_password():
    """A password the server makes (an account made without one, or a new password the admin asks for): 8 hex
    digits, letters and digits within the rules' 6 to 16 (services/accounts.py), shown once."""
    return secrets.token_hex(4)


def _players_address(site, request):
    """(the site's address a player is told, whether another PC reaches it): the one the server was given
    (--site-address, which ./dmt3 setup keeps as its owner chose it), else the one this request came to. An address of
    this PC alone (127.0.0.1, localhost) is one no other PC reaches, whichever of the two it is."""
    address = site.address or _players_here(site, request)
    if not address.endswith("/"):
        # As a browser shows a site's top: with its slash.
        address += "/"
    host = (urllib.parse.urlsplit(address).hostname or "").lower()
    return address, host not in ("127.0.0.1", "localhost", "::1")


def _players_here(site, request):
    """The players' site at the address this request came by: the request's own on the players' site; on the admin site
    (its own port), the same host on the site's port (Site.site_port), where the players' site is from there."""
    if not admin_side(request) or not site.site_port:
        return str(request.base_url)
    host = request.url.hostname or "127.0.0.1"
    # An IPv6 address goes in brackets in an address, as a browser shows it.
    if ":" in host:
        host = "[%s]" % host
    return "%s://%s:%d/" % (request.url.scheme, host, site.site_port)


def players_base(site, request):
    """What a page puts before a players' page's path (/dj/3, /songs/12): nothing on the players' site (the same
    address), the players' site's address on the admin site (_players_address: the one the owner chose, else this host on
    the site's port)."""
    if not admin_side(request):
        return ""
    return _players_address(site, request)[0].rstrip("/")


def _message(site, request, w, login_id, password):
    """The message the admin sends a player after making their account or giving it a new password, in the words `w`
    give (the admin's language): the site's address for players (_players_address: never the admin's own browser's
    when the owner chose one), the ID, the password, and the steps from the Download page on."""
    address = _players_address(site, request)[0]
    return w("admin.message.text", address=address, login_id=login_id, password=password,
             download=address + "download")


def _invite(site, request):
    """The invite players scan: the site's address for players (_players_address, as the message to send carries it),
    whether another PC reaches it, and its QR code as an SVG picture (services/qr.py), for the Players tab and its
    API twin (GET /api/v1/server/invite)."""
    address, reached = _players_address(site, request)
    return {"address": address, "reached": reached, "svg": qr.svg(address)}


def _message_local(site, request):
    """The address in the message when no other PC reaches it (the admin opened the site on the server PC and the
    server was given no address for players), for the page's line that says which address to send; else None."""
    address, reached = _players_address(site, request)
    return None if reached else address


def _set_notice(site, who, text):
    """Show `text` as the notice at the top of every page, or clear it when nothing is left of it (services/notice.py),
    with a line in the change log; returns what shows now ("" once cleared). NoticeError when the rules refuse it."""
    shown = notice.write(site.data_dir, text, who=who)
    _log_change(site, who, "set the notice: %s" % shown if shown else "cleared the notice")
    return shown


def _set_maintenance(site, who, on):
    """Turn maintenance on or off (services/maintenance.py: the game server refuses card logins while it is on), with a
    line in the change log when it changed; returns its state ({"at", "by"} while on, None while off)."""
    state, changed = maintenance.write(site.data_dir, on, who=who)
    if changed:
        _log_change(site, who, "started maintenance" if on else "ended maintenance")
    return state


def _song_list_state(site, w=None):
    """The Status page's Song list card and its API twin (GET /api/v1/server's song_list): each part's count and when
    it was last read, what is missing and why (with `w`, in the page's language too), where the last reading came
    from, whether the server can read its game folder again itself (read_again: a game folder given with --game, in
    Docker the one compose.yaml mounts from GAME_DIR), and the command that imports it on the server PC."""
    out = cat.state(site.data_dir)
    out["read_again"] = bool(site.game_folder)
    # Where it reads from (the path inside the container in Docker), for the admin only, as the button says it.
    out["folder"] = site.game_folder
    # With the folder mounted the front door knows it; otherwise the owner names their game folder or file.
    out["command"] = CATALOG_COMMAND if site.game_folder else CATALOG_COMMAND + " PATH"
    if w is not None:
        for item in out["missing"]:
            # The last reading's reason in the page's language when it has words of its own (errors.py), else as said.
            item["text"] = w.error(Worded(item["why"], item.get("key"))) if item["why"] else None
    return out


def _song_list_places(site):
    """The folders of the server PC the Song list tab looks in (sources.places): the game folder given, and outside
    Docker the server user's usual places."""
    return sources.places(site.game_folder)


def _song_list_found(site):
    """The Song list tab and its API twin (GET /api/v1/server/song_list), looked for on a worker thread: the game's
    files found on the server PC, each with its one line, the places looked in, and whether this server can show its
    PC's other folders (not in Docker, where it sees only the folders kept for it)."""
    places = _song_list_places(site)
    return {"found": sources.as_json(sources.found(places)), "places": places, "browse": not sources.in_container()}


def _start_import(site, who, path=None, upload=None, shown_as=None):
    """Start the song list's import as a job (jobs.py), one reading at a time: from a path on the server PC in any form
    (a game folder, an archive holding one, a song list), from the game folder the server was given when no path is
    given (Read again), or from an uploaded song list (`upload`, its file, removed once the job ends; shown_as, the
    name it came with). Returns (the job, None), or (None, ("busy", why)) while another import runs (an upload's file
    is removed then too). Once done the change log has its line; a failure that is not one of the worded refusals
    leaves its traceback in the server's log and in catalog.log. On the event loop."""
    source = upload or path or site.game_folder
    if not site.reading.acquire(blocking=False):
        if upload:
            cat.remove(upload)
        return None, ("busy", "a song list is being imported already")
    where = ("an uploaded song list (%s)" % shown_as) if upload else source

    def work():
        if upload:
            return songlist.take(upload, site.data_dir, None, shown_as)
        # traces: a part that cannot be read leaves its traceback in the server's own log as well as catalog.log.
        return sources.read(source, site.data_dir, None, True)

    def finish(job):
        try:
            if job.state == "done":
                report = job.result
                _log_change(site, who, "imported the song list from %s: %d songs, %s" % (
                    where, report["songs"],
                    ", ".join("%s missing" % part for part in report["missing"]) or "nothing missing"))
            elif not isinstance(job.exception, (sources.SourceError, songlist.SongListError, errors.Worded)):
                # Not one of the worded refusals: its traceback kept, and the job's words say why in a line.
                cat.keep_trace(site.data_dir, "the song list", job.exception)
                log.warning("the song list could not be imported from %s", shown_as or source,
                            exc_info=job.exception)
        finally:
            site.reading.release()
            if upload:
                cat.remove(upload)
    try:
        # An upload is a song list, checked and then swapped in (songlist.take): its steps known from the start, so
        # the job never shows another reading's steps before its first; a path's say which once it is looked at.
        job = site.jobs.start("song_list", who, work, details={"from": "upload" if upload else "path",
                                                                "path": shown_as or source}, finish=finish,
                              steps=jobs.ROUTES["song_list"]["check"] if upload else None)
    except BaseException:
        # Never started: the next import may go.
        site.reading.release()
        if upload:
            cat.remove(upload)
        raise
    return job, None


def _import_outcome(job):
    """What an import job ended with, as _import_song_list returns it: (report, None), or (None, (code, why, error)):
    "refused" for a path or a file that is not what the server takes (its one plain line), "not_read" for anything
    else."""
    if job.state == "done":
        return job.result, None
    e = job.exception
    if isinstance(e, (sources.SourceError, songlist.SongListError, errors.Worded)):
        return None, ("refused", errors.say(e), e)
    return None, ("not_read", cat.why(e), e)


async def _import_song_list(site, who, path=None, upload=None, shown_as=None):
    """Import the song list and wait for it (_start_import's job, followed to its end): (report, None) once it is in,
    or (None, (code, why[, error])): "busy" while another runs, "refused" or "not_read" (_import_outcome)."""
    job, refused = _start_import(site, who, path, upload, shown_as)
    if refused:
        return None, refused
    await job.finished
    return _import_outcome(job)


async def _upload_song_list(site, request, who, form=False, wait=True):
    """A song list the admin uploads (the Song list tab's form with its token, or the API's body), written to a file of
    its own in the data folder as it comes, at most songlist.MOST bytes, then imported, the file removed whatever
    happened (by the import's job once it has it). With wait, the import is followed to its end and this returns what
    _import_song_list returns; without, it returns what _start_import does (the job, to follow). SongListError (too
    large, no file) or FormExpired for an upload refused before it was read."""
    if upload.declared_too_large(request, songlist.MOST + (upload.FORM_ROOM if form else 0)):
        raise songlist.too_large()
    fd, part = tempfile.mkstemp(prefix=cat.STAGING + "upload-", suffix=".zip", dir=site.data_dir)
    try:
        with os.fdopen(fd, "wb") as out:
            if form:
                size, name = await upload.form_to(request, out, songlist.MOST, site.csrf(request),
                                                  too_large=songlist.too_large, named=True)
            else:
                size, name = await upload.body_to(request, out, songlist.MOST, too_large=songlist.too_large), None
        if not size:
            raise songlist.no_file()
    except upload.Malformed:
        # A body no page of this site sends: no file to take.
        cat.remove(part)
        raise songlist.no_file() from None
    except BaseException:
        # Refused or cut short before the import: the file goes with it.
        cat.remove(part)
        raise
    # From here the import's job has the file, and removes it once it ends (_start_import).
    if wait:
        return await _import_song_list(site, who, upload=part, shown_as=_upload_name(name))
    return _start_import(site, who, upload=part, shown_as=_upload_name(name))


def _upload_name(name):
    """The name an uploaded file came with, as the change log and the report keep it: its last part, shortened, or the
    usual name when it came without one (the API's body)."""
    name = (name or songlist.NAME).replace("\\", "/").rsplit("/", 1)[-1].strip() or songlist.NAME
    return name if len(name) <= 80 else name[:77] + "..."


def _delete_backup(site, who, name):
    """Delete one backup, by a backup's own name only (backups.path_of refuses any other: BackupError), with a line in
    the change log."""
    bak.delete(site.data_dir, name)
    _log_change(site, who, "deleted the backup %s" % name)


async def _upload_backup(site, request, who, form=False):
    """A database file the admin uploads, kept as a backup of the kind "upload" (to restore as any other), as the
    Backups tab (`form`: a multipart form with its token) and its API twin (the file is the body) take it: written to
    a file of its own in backups/ as it comes, at most backups.UPLOAD_MOST bytes, then checked on a worker thread
    (backups.keep_upload), named and logged. Returns its name.

    Refused with a BackupError in words (too large, no file, not a database of this project...), or FormExpired (the
    page's token), and its file removed either way: nothing of a refused upload stays."""
    # A body that says beforehand it is too long is refused before a byte of it is read; the form's own fields and
    # boundaries have their room beside the file.
    if upload.declared_too_large(request, bak.UPLOAD_MOST + (upload.FORM_ROOM if form else 0)):
        raise bak.too_large()
    out, part = bak.upload_part(site.data_dir)
    try:
        with out:
            if form:
                size = await upload.form_to(request, out, bak.UPLOAD_MOST, site.csrf(request))
            else:
                size = await upload.body_to(request, out, bak.UPLOAD_MOST)
        if not size:
            # An empty body, or a form sent without its file.
            raise bak.no_file()
    except upload.Malformed:
        # A body no page of this site sends: no file to keep.
        bak.discard(part)
        raise bak.no_file()
    except BaseException:
        # Refused, cut short (the client went away) or failed: the file goes with it.
        bak.discard(part)
        raise
    # The checks read the whole file (seconds for a large one): off the event loop the game server shares.
    name = await long(bak.keep_upload, site.data_dir, part)
    await threaded(_log_change, site, who, "uploaded a backup as %s (%d bytes)" % (name, size))
    return name


def _restore(site, name):
    """Put the database back to a backup (backups.restore: the database as it is backed up first), as the Backups tab
    and its API twin do; returns that first backup's name. The game server's writes wait meanwhile (GameServer.paused,
    and on a server database every service's, by its write lock): a play kept between the first backup and the copy
    over it would be in neither, so none is; each goes in right after, into the database as restored, and no cabinet
    waits for more than its own login or results meanwhile."""
    # The backups' folder first (a backup being made finishes), then the game server held for the copy alone.
    with bak.changing(), _game_held(site):
        return bak.restore(site.database, site.data_dir, name)


def _game_held(site):
    """The game server's writes and reads held for a `with` block (GameServer.paused), or nothing held without a game
    server (the site alone)."""
    return presence.of(site).held()


def _reset_plays(site, who, account=None):
    """Delete every play, or one player's (`account`, their row), as the Players tab and its API twin do: the database
    is backed up first (a backup of the kind "reset", as a restore backs up first), so a restore brings the plays back;
    then the plays go and the change log says how many, and where they are kept. Accounts, DJ cards and settings stay.
    Returns (how many plays went, the backup's name). A backup that cannot be made raises, and nothing is deleted.
    The game server's writes wait from the backup to the deletion, as a restore's do: a play kept between the two would
    be in neither."""
    with bak.changing(), _game_held(site), bak.writes_held(site.database):
        kept = bak.make(site.database, site.data_dir, "reset")
        store = _records(site)
        try:
            gone = store.reset(account["id"] if account is not None else None)
        finally:
            store.db.close()
    # Whose plays, how many, and the backup that holds them.
    whose = "the plays of %s" % account["login_id"] if account is not None else "every play"
    _log_change(site, who, "reset %s: %d gone, backed up as %s" % (whose, gone, kept),
                account["id"] if account is not None else None)
    return gone, kept


def _host_port(site, request):
    """The address the page was opened at, with its port (the scheme's own when the address has none): what the player
    types in the launcher, and what the installer's name carries. Asked on the admin site (the API's twin on its port),
    the players' site's (_players_address): the launcher connects to that one, never to the admin pages."""
    if admin_side(request):
        parts = urllib.parse.urlsplit(_players_address(site, request)[0])
        return parts.hostname or "127.0.0.1", parts.port or (443 if parts.scheme == "https" else 80)
    host = request.url.hostname or "127.0.0.1"
    return host, request.url.port or (443 if request.url.scheme == "https" else 80)


def _download(site, request):
    """What the Download page says: the installer's facts (downloads.facts: its size, when it was put there and its
    version; None when there is no installer to hand out), the address the launcher asks for, and the name the
    installer is handed out under (both from the address this request came to); this server's game port and the
    players' site's address, which its QR code opens on a phone (_players_address: the owner's chosen one first); and
    the project's releases, where the launcher comes from when this server hands out none."""
    host, port = _host_port(site, request)
    # The file handed out, and its facts: its version goes into the name it is handed out under as well.
    path = downloads.installer_path(site.downloads)
    facts = downloads.facts(path) if path else None
    return {"installer": facts, "address": "%s:%d" % (host, port),
            "file": downloads.download_name(host, port, facts and facts["version"]),
            "game_port": site.game_port, "site": _players_address(site, request)[0], "releases": RELEASES}


def _installer(site, request):
    """The installer with this server on its end (preset.py), as /download/windows and its API twin hand it out: the
    launcher it installs starts on this server, at the address this request came by, so the player types none. Its
    name carries the address too. None when the server has no installer to hand out."""
    path = downloads.installer_path(site.downloads)
    if path is None:
        return None
    # The players' site's address (on the admin site's port too: the launcher it installs connects there).
    base = _players_address(site, request)[0] if admin_side(request) else str(request.base_url)
    end = preset.tail(base.rstrip("/"), urllib.parse.urlsplit(base).netloc)

    def body():
        # Read in pieces on Starlette's thread pool (a plain generator), then the end.
        with open(path, "rb") as f:
            while True:
                piece = f.read(1 << 20)
                if not piece:
                    break
                yield piece
        yield end

    return StreamingResponse(body(), media_type="application/octet-stream", headers={
        "Content-Disposition": 'attachment; filename="%s"' % downloads.download_name(*_host_port(site, request),
                                                                                      downloads.version(path)),
        "Content-Length": str(os.path.getsize(path) + len(end))})


def _licence_texts():
    """The licences of the fonts the site serves, read from the files that come with them: {key: text}."""
    texts = {}
    for key, path in LICENCES.items():
        with open(path, encoding="utf-8") as f:
            texts[key] = f.read()
    return texts


def _own_licence():
    """openDMT3's own licence in full, or None when the package runs without its LICENSE beside it (the page then
    names the licence without its text)."""
    try:
        with open(OWN_LICENCE, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def _dj_cards(site, rows):
    """Every account's DJ card at once ({account id: card}, profile.dj_cards), for the API's list of players (`rows`,
    every account): how many stages each player cleared is one count of every play, so the cards made of it are kept
    until the plays, an account or a card change, for the card tables they were made with."""
    store = _records(site)
    try:
        tables = files.stamp(os.path.join(site.data_dir, cards.FILE))
        # The accounts read again inside, after the state the cards are kept under (Lists.get reads that first): a
        # card changed between the caller's look and that state never goes in under the newer state.
        made = site.lists.get(store.db, ("dj_cards", tables), lambda: profile.dj_cards(
            store.db, site.data_dir, store.db.execute("SELECT * FROM accounts ORDER BY login_key").fetchall()))
    finally:
        store.db.close()
    if any(r["id"] not in made for r in rows):
        # An account the kept cards do not have yet (made in another process): made now, for this answer.
        store = _records(site)
        try:
            return profile.dj_cards(store.db, site.data_dir, rows)
        finally:
            store.db.close()
    return made


def _card(site, row):
    """An account's DJ card (services/cards.py): the choices shown, the comment, the level."""
    connection = site.connect()
    try:
        return profile.card(connection, site.data_dir, row)
    finally:
        connection.close()
