"""The server's site, admin pages and API, as one ASGI app (Starlette) beside the game server.

Every page needs a sign-in first (an account made by the owner); only the sign-in page, the language switch,
the static files, the health check, the owner's first-run page (from the server PC only), the Licenses page,
robots.txt, the site's icon and the API (its own tokens) are open. Forms carry a token tied to the sign-in (the
sign-in page and the owner's page, a token in a cookie of their own), so a page of another site cannot post them.
The API is what the launcher talks to: the server's status, and a sign-in that returns the player's card.

The site shares its event loop with the game server, so the loop never runs the site's work: every query, page and
answer is made on Starlette's worker threads (plain handlers, which Starlette runs there, or work.threaded), a
password's slow check (PBKDF2) too (Site.hashed), and the loop only reads requests and sends answers. Each request
has one connection to the database (Site.connect, opened at its first use and closed once its answer is sent), and
the lists made from everyone's plays are kept until the plays change (cache.py). Every caller (a sign-in, a token,
an address) gets a fair share of that work (Shares): a few requests at once, and so many seconds of processor time a
minute.

The site is split by area, each in a module of its own with a routes(site) that create_app joins: pages.py (the
public site), admin.py (the admin pages) and api.py (the API and the launcher's update feed). common.py holds what
they share. This module keeps Site, which every area uses, the health check, and what goes around every request:
compression of text answers, Cache-Control: no-store on every answer of the API, the site's own answer to a failure,
and the sign-in wall.
"""

import asyncio
import functools
import hashlib
import hmac
import logging
import math
import os
import secrets
import threading
import time
import zlib
from urllib.parse import parse_qs, quote, urlsplit

from jinja2 import Environment, FileSystemLoader, select_autoescape
from starlette.applications import Starlette
from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from opendmt3 import __version__
from opendmt3.server import db
# The process's metrics: the site counts and times its requests in them (Measured).
from opendmt3.server import metrics
from opendmt3.server.services import accounts as acc
from opendmt3.server.services import activity as act
# A DJ card's way through its level, for the gauge the pages draw (the template filter share).
from opendmt3.server.services import cards
from opendmt3.server.services import catalog
from opendmt3.server.services import limits
# The machine's last day (Status tab) and the site's requests log (Logs tab), one each per data folder.
from opendmt3.server.services import machine
from opendmt3.server.services import maintenance
from opendmt3.server.services import notice
from opendmt3.server.services import presence as presence_mod
from opendmt3.server.services import records as rec
from opendmt3.server.services import requestlog
# A directory person's wrong passwords, kept for every door of the site (Site.guesses).
from opendmt3.server.services import signin as signin_mod
from opendmt3.server.services import sources
# The areas: each builds its own routes for a Site, and create_app joins them into one table.
from opendmt3.server.web import admin, api, launcher_pages, oidc_pages, pages, player_pages, signin_pages
# The players' crews (CREW and a crew's page): the players' site's alone, never the admin site's; the admin's crews
# (CREWS and a crew of the admin's): the admin pages'.
from opendmt3.server.web import crew_admin, crew_pages, mode_admin, mode_pages
# The sign-in providers' standing check, run on a thread of its own.
from opendmt3.server.web import outside as outside_mod
from opendmt3.server.web import launchers as launchers_mod
# The lists made from everyone's plays, kept until the plays change.
from opendmt3.server.web import cache
# The admins' changes made a step at a time keep what was typed between the steps (Site.drafts).
from opendmt3.server.web import wizard
# The admin pages' long jobs, and who started the server (how its Stop asks them).
from opendmt3.server.web import jobs as jobs_mod
from opendmt3.server.web import runner as runner_mod
# Each request's own connection and processor time, and the worker threads its work runs on.
from opendmt3.server.web.work import REQUEST, Request as _Request, again, charged, later, limit_threads, long, threaded
from opendmt3.server.web import session as sess
from opendmt3.server.web import strings
# Under /api/ the 404 and 405 handlers, and a failure, answer as the rest of the API does.
from opendmt3.server.web.api import BadField, _error, api_unknown, bad_field
# Site reads the cookies the pages set, so their names come from common.py, where all the cookies' names are; the
# wall's redirect, the 404 handler's error page, a 405's Allow and the health check come from there too.
from opendmt3.server.web.common import (FORWARDED, LANG_COOKIE, LANGUAGES, SIDE_KEY, SIGN_IN_DAYS, _allowed,
                                        _asks_as_this_pc, _health, _rail, _redirect, admin_side, breakable_path,
                                        browser_language, cookies, not_found, players_base)
# The stage behind the players' pages' heads (core/stage.py's one composition, as SVG).
from opendmt3.server.web import stage

HERE = os.path.dirname(os.path.abspath(__file__))
# The wide face the site shares with the launcher, kept once in the client's assets (opendmt3/client/assets/fonts):
# a file read, not an import, so the server still imports nothing of the client.
FONTS = os.path.join(os.path.dirname(os.path.dirname(HERE)), "client", "assets", "fonts")
# Wrong passwords for one ID from one address (an IPv6 /64 counts as one, services/limits.py): at most this many in
# this many seconds, then that ID waits there. Every other ID behind the address goes on: a game centre's players
# share one address, and one player's mistakes (or a banned player trying again) never hold the others back.
TRIES, WINDOW = 5, 600
# Wrong passwords from one address within WINDOW, for any IDs: past this many the whole address waits. A guess spread
# over many IDs from one address (one password tried on every ID, which no ID's own limit sees) stops here. Thirty
# is six players behind one address each reaching their own limit (TRIES) at the same time, far more mistakes than a
# room of players makes, while a guesser gets thirty tries in ten minutes (and 20 sign-ins a minute at most,
# SIGN_INS) where the per-ID limits let it try every ID five times.
ADDRESS_TRIES = 30
# Wrong passwords for one ID within WINDOW, from wherever they come: a guess spread over many addresses stops here
# too. Visits from the server PC itself never wait for it, so nobody can shut the owner out of their own server.
ID_TRIES = 10
# Sign-ins from one address, right or wrong, at most this many a minute: each costs a slow password check, so a
# right password sent over and over cannot keep the server busy either.
SIGN_INS, SIGN_IN_WINDOW = 20, 60
# Addresses (and IDs) with recent tries kept in memory at most; past it the oldest go (a flood forgets itself).
ADDRESSES_KEPT = 10_000
# Password checks and new passwords (PBKDF2, tens of milliseconds each) on worker threads at once, at most: the
# event loop the game server shares never waits for one, and a burst of sign-ins cannot take every core. Each door
# has turns of its own (Site.gate): the players' site's HASHING_AT_ONCE, the admin site's ADMIN_HASHING_AT_ONCE. In
# one queue for both, 60 sign-ins at once at the players' door held the owner's admin sign-in for 1.8 s, and a
# crowd's queue would hold it as long as the crowd lasts (measured against a real server: 120 at once took 5.6 s).
HASHING_AT_ONCE = 2
ADMIN_HASHING_AT_ONCE = 1
# The largest request body read: every form and API call here is a few hundred bytes.
BODY_LIMIT = 64 * 1024
# The routes an admin uploads a file to (a backup on the Backups tab and its API twin, a song list on the Song list tab
# and its API twin): their handlers read the body into a file as it comes and count it against the upload's own limit
# (services/backups.py UPLOAD_MOST, services/songlist.py MOST), so the wall leaves a POST to them alone; BODY_LIMIT
# stays for every other request.
UPLOADS = ("/admin/backups/upload", "/api/v1/backups/upload", "/admin/song_list/upload", "/api/v1/server/song_list",
           # A player's picture on the Account page and its API twin (player_pages.py, at most 2 MB).
           "/account/picture", "/api/v1/me/picture")
# How long a one-use sign-in link from this PC's launcher works (it is opened at once).
ONCE_SECONDS = 60
# Every HTML page's own headers (Site.render): not stored anywhere, and told apart by the cookies (the sign-in, the
# language chosen) and, for a visitor who chose no language, by the browser's (Site.language).
PAGE_HEADERS = {"Cache-Control": "private, no-store", "Vary": "Cookie, Accept-Language"}
# What Compress compresses: text answers of these types, of this many bytes or more; never under these paths.
COMPRESSED_TYPES = ("text/html", "text/css", "text/javascript", "application/javascript", "application/json")
COMPRESS_MIN = 1024
NEVER_COMPRESSED = ("/updates/",)
# Where the API's answers are, every one of them never stored (NoStore).
API_PREFIX = "/api/"
# Text answers at least this large are compressed on a worker thread (zlib lets go of the interpreter meanwhile), not
# on the loop: a 2.5 MB page took the loop about 30 ms to compress, a time no cabinet's keep-alive should wait.
COMPRESS_ON_THREAD = 64 * 1024
# Fair shares of the site's work (Shares). A caller is a sign-in (its cookie) or a token (the API's), and every request
# also counts for the address it came from (an IPv6 /64 is one). Each may have this many requests being answered at
# once (the others wait their turn, without holding a worker thread), and spend this many seconds of the server's
# processor time a minute on its requests' work (work.charged: what it used, not what it waited for); past that, 429
# with when to try again. A visitor's page takes a few milliseconds of it (the lists are kept); a program asking for
# the heaviest list over and over gets its share, half a core at most, and everyone else keeps theirs. One request at
# a time for a caller: the site has two worker threads (work.SITE_THREADS), so no caller holds both (a page's files
# are not counted). An address has more room: a game centre's players share one.
CALLER_AT_ONCE, ADDRESS_AT_ONCE = 1, 8
CALLER_SECONDS, ADDRESS_SECONDS = 30.0, 90.0
# Requests of one caller or address waiting for their turn at most; one more is refused at once (429).
WAITING_MOST = 32
# The stretch the seconds are counted over.
SHARE_WINDOW = 60.0
# What costs nothing to hand out and comes many at a time with every page (files read as they are): never counted.
FREE_PATHS = ("/static/", "/fonts/", "/jackets/", "/cards/", "/updates/", "/pictures/")
# The single files of the same kind, matched whole (as a prefix "/health" took "/healthX" too).
FREE_FILES = ("/favicon.ico", "/robots.txt", "/health")
# Seconds the health check's answer is kept: Docker asks every 30 seconds, and a stream of asks takes the database's
# write lock once in this long at most, never once each beside the game server's writes.
HEALTH_KEPT = 2.0
# Busy pages kept made ((language, seconds, notice, maintenance) -> the page), at most: a refused request is answered
# from here, never with a page made on the site's threads for each refusal of a flood.
BUSY_PAGES_KEPT = 256


def free(path):
    """True for what costs nothing to hand out and is never counted (FREE_PATHS, FREE_FILES)."""
    return path.startswith(FREE_PATHS) or path in FREE_FILES

log = logging.getLogger("opendmt3.web")


class Site:
    """What the pages share: the database, the signer, the game server (for live cabinets), the words."""

    def __init__(self, data_dir, game_server=None, game_port=4725, downloads=None, game_folder=None, address=None,
                 runner=None, admin_address=None, admin_on_site_port=True, admin_open=False, site_port=None,
                 admin_local_only=False, admin_public=None, settings=None, database=None):
        self.data_dir = data_dir
        # The run's settings (server/settings.py) for the Server tab: the server's start gives the ones it read; a Site
        # made without them (a test's, a command's) reads them when the tab asks (server_tab.settings_of).
        self.settings = settings
        # Where the admin pages are. admin_address: the admin site's address as this PC reaches it
        # (http://127.0.0.1:4731/, the server's --admin-port), None when it has none. admin_on_site_port: the site's own
        # port serves the admin pages too (--admin-on-site-port; True for a Site made without an admin site, as every
        # Site was before it, so a caller that starts no admin listener keeps its admin pages). admin_open: the admin
        # site listens where other PCs reach it (--admin-host 0.0.0.0, not in a container), so the players' footer may
        # send an admin on another PC there. site_port: the players' site's port, for the admin site's links to it.
        self.admin_address = admin_address
        self.admin_on_site_port = admin_on_site_port
        self.admin_open = admin_open
        self.site_port = site_port
        # admin_local_only: only this PC reaches the admin site (in Docker, its port published on the PC's loopback
        # alone: OPENDMT3_ADMIN_LOCAL_ONLY, __main__.py), though every visit comes from the Docker gateway there. The
        # admin door then holds back none of them for wrong passwords (common._check_password): it relaxes limits,
        # never signs anyone in.
        self.admin_local_only = admin_local_only
        # admin_public: the admin site's public address behind the proxy (./dmt3 expose --admin-public, as compose
        # passes it: OPENDMT3_ADMIN_ADDRESS), which every way to the admin pages names as it is (admin_way).
        self.admin_public = admin_public
        # A mark of this run of the server (GET /health gives it): a restart's page waits for a new one.
        self.run = secrets.token_hex(4)
        # Who started this server, which the Status tab's Stop asks (runner.py): given by whoever made the Site (the
        # command line, the launcher), else Docker Compose's in a container or one the server cannot tell.
        self.runner = runner or runner_mod.default(sources.in_container())
        # The admin pages' long jobs (a song list's import, a restore) and how far each has come.
        self.jobs = jobs_mod.Jobs()
        # The launchers that ask this server's API, as it hears them (launchers.py): the admin's Cabinets page.
        self.launchers = launchers_mod.Launchers()
        # The game service's rows of presence in a split (split()); None: this process's game server, in memory.
        self._presence = None
        # The services this process runs (split(): "site" or "admin"; "all" in one process).
        self.role = "all"
        # The site's requests log (services/requestlog.py), shared by every Site of this data folder.
        self.requests = requestlog.for_dir(data_dir)
        # The machine's last day (services/machine.py), its thread started with the first request (Work): a Site made
        # for a test or a command never starts it. The game server counts the cabinets connected for each point.
        self.machine = machine.sampler(data_dir, cabinets=self._cabinets_online if game_server is not None else None)
        # The site's address as the players reach it (--site-address: the one its owner chose in ./dmt3 setup), which
        # the message to send a player carries; None: the address the admin's own browser used stands in.
        self.address = address
        # The game folder the admin's Status page may read the song list from again (--game), or None: no button.
        self.game_folder = game_folder
        # One reading at a time: a second press while one runs is told so instead of starting another.
        self.reading = threading.Lock()
        self.db_path = os.path.join(data_dir, "openDMT3.sqlite")
        # The database the site's requests borrow their connections from: the run's (the server's start gives it: a
        # server's database pools them), else the data folder's SQLite file, a connection of its own each.
        self.database = database if database is not None else db.SQLiteDatabase(self.db_path)
        self.signer = sess.Signer(sess.load_secret(data_dir))
        self.game_server = game_server
        self.game_port = game_port
        self.downloads = downloads or os.path.join(data_dir, "downloads")
        # The launcher's update packages (build.sh's OUT_DIR/releases), handed to the launchers connected here.
        self.updates = os.path.join(data_dir, "updates")
        # Wrong passwords per ID at each address, per address for any IDs, per ID from anywhere, and every sign-in per
        # address (Door, services/limits.py). Each site's door has its own: wrong passwords at the players' door never
        # hold back the admin door, and the other way (an outsider's guesses at the players' port kept the owner out of
        # the admin site).
        self.players_door, self.admin_door = Door(), Door()
        # A directory person's wrong passwords through this server, at every door (services/signin.py Guesses): past a
        # few, their directory is not asked for that name, so guesses sent here never lock them out there.
        self.guesses = signin_mod.Guesses()
        # The launcher's code way (services/codes.py): the codes each address asked for, and its wrong user codes,
        # over the last ten minutes (CODE_ASKS and CODE_GUESSES at most).
        self.code_asks = limits.Recent(CODE_WINDOW, lambda: ADDRESSES_KEPT)
        self.code_guesses = limits.Recent(CODE_WINDOW, lambda: ADDRESSES_KEPT)
        # What seals the providers' refresh tokens and a sign-in on its way (services/seal.py), made at its first use.
        self._sealer = None
        # The providers' standing check every so often (outside.StandingRunner), started with the first request.
        self.standing = outside_mod.StandingRunner(self)
        # Each door's (the event loop, a semaphore on it) for its password work (gate, hashed()), by whether it is the
        # admin site's: made on the loop that first needs it.
        self._gates = {}
        # One-use sign-in links the launcher on this PC hands the browser: token -> (account id, expiry).
        self.onces = {}
        # once() runs on the launcher's thread, redeem() on the server's.
        self.onces_lock = threading.Lock()
        self.templates = Environment(loader=FileSystemLoader(os.path.join(HERE, "templates")),
                                     autoescape=select_autoescape(["html"]))
        # Times are stored as seconds; pages show them as a date and a time on the server's clock (_when).
        self.templates.filters["when"] = _when
        # The date of it alone, where a column has no room for the time (which its tip has).
        self.templates.filters["date"] = lambda t: _when(t).split(TOGETHER)[0]
        # A day without the year, for the activity chart's weeks.
        self.templates.filters["day"] = lambda t: time.strftime("%m/%d", time.localtime(t))
        # An hour and its minutes, for the charts of the last day.
        self.templates.filters["clock"] = lambda t: time.strftime("%H:%M", time.localtime(t))
        # A size in bytes as the admin pages say sizes (KB, MB, GB with one decimal).
        self.templates.filters["size"] = _size_words
        # How far a DJ card's experience has come through its level, in whole per cent (cards.share): the level's
        # gauge on the member card and on My account.
        self.templates.filters["share"] = cards.share
        # A folder's path (or a file's name) a line breaks after its separators, never inside a name (breakable_path).
        self.templates.filters["path"] = breakable_path
        # An option a sentence names (-e OPENDMT3_SITE_ADDRESS=URL) kept on one line on the page: its spaces as no-break
        # spaces and a word joiner after its hyphen (a browser leaves the hyphen alone at a line's end otherwise), the
        # page's text only (the API and the copy boxes keep the plain value).
        self.templates.filters["nobreak"] = (
            lambda text: str(text).replace(" ", "\u00a0").replace("-", "-" + JOINER) if text else text)
        # The stage behind the players' pages' heads (stage.py: core/stage.py's one composition, as SVG).
        self.templates.globals["stage"] = stage.svg
        # Whether the server has a song's picture: a page with one that is not there would show a broken one.
        self.templates.globals["has_jacket"] = lambda number: catalog.jacket_path(self.data_dir, number) is not None
        # What admins typed into the changes they make a step at a time (web/wizard.py), between the steps.
        self.drafts = wizard.Drafts()
        # The lists made from everyone's plays, kept until the plays change (cache.py); on a server database handed
        # out a little behind the plays, made again once an answer is sent.
        if getattr(self.database, "kind", "sqlite") != "sqlite":
            self.lists = cache.Lists(fresh=cache.FRESH_SECONDS, behind=cache.BEHIND_SECONDS, later=later)
        else:
            self.lists = cache.Lists()
        # The seconds of requests each caller and each address spent lately (Shares), shared by every thread.
        self.spent = limits.Spent(SHARE_WINDOW, lambda: ADDRESSES_KEPT)
        # The health check's last answer, (when, status, answer), and the look being made now (the loop's own: one at
        # a time).
        self._health = None
        self._health_checking = None
        # The busy pages kept made (busy_page), the lock their table takes, and those being made now (the loop's own:
        # every refusal at the same moment waits for the one page being made).
        self._busy_pages = {}
        self._busy_lock = threading.Lock()
        self._busy_making = {}
        # (the event loop, its _Turns: who is being answered now, per caller and address) for Shares: made on the loop
        # that first needs it, as gate() is.
        self._turns = None

    @property
    def sealer(self):
        """The sealer under this server's secret (services/seal.Sealer: AES-GCM by cryptography), made once."""
        if self._sealer is None:
            from opendmt3.server.services import seal
            self._sealer = seal.Sealer(self.signer.secret)
        return self._sealer

    @property
    def presence(self):
        """The game server as the pages read it (services/presence.py): the game service's rows of presence in a split
        (split()), else this process's, in memory, made of game_server as it is now (a test may set it after the Site
        is made)."""
        if self._presence is not None:
            return self._presence
        return presence_mod.Local(self.game_server)

    def split(self, role):
        """This Site runs one service of a split (--role site or admin): the game server read from the game
        service's rows of presence, the launchers heard kept in the database (their unsigned count, on the admin
        service, from the site services' rows), and the lists and the logins following the database's shared count of
        changes."""
        self.role = role

        def connect():
            # A connection of its own, closed (given back to its pool) after each read or write.
            return self.database.connect("site")
        self._presence = presence_mod.Rows(connect)
        self.launchers = launchers_mod.Rows(connect, unsigned=self._presence.anonymous if role == "admin" else None,
                                            later=later)
        rec.share()
        # The machine's points count the cabinets of the game service's rows (this process has no game server), in the
        # admin service; the site service reads that service's day (wake()).
        self.machine.cabinets = self._cabinets_online
        self.machine.elsewhere = role != "admin"
        # Its own requests log in the shared data folder (logs/requests.site.log, requests.admin.log): two processes
        # never write and turn over one file.
        self.requests = requestlog.for_dir(self.data_dir, name="requests.%s.log" % role)

    def wake(self):
        """The site's own threads started, once: the machine's points (services/machine.py) and the providers' standing
        check (outside.StandingRunner). One process of a server runs them: in a split the admin service alone (two
        checks at once would both use a provider's one-time refresh token, and it then refuses the player)."""
        if self.role == "site":
            return
        self.machine.start()
        self.standing.start()

    def _cabinets_online(self):
        """How many cabinets are connected now (the machine's points count them)."""
        return self.presence.online()

    def connect(self):
        """The database connection for the request being answered: opened at its first use in the request and lent to
        every later one (db.Lent: their close() leaves it open), closed by Work once the answer is sent. Outside a
        request (the launcher's own calls, a test's), a new connection the caller closes."""
        work = REQUEST.get()
        if work is None:
            return self.database.connect("site")
        if work.connection is None:
            # The first use in this request: one connection for all of it (each part used to open its own), lent: the
            # parts' close() leaves it open, the request's end gives it back.
            work.connection = self.database.connect("site", lent=True)
        return work.connection

    def accounts(self):
        return acc.Accounts(self.connect())

    def activity(self):
        return act.Activity(self.connect())

    def once(self, account_id, admin=False):
        """A one-use sign-in for an account, for the launcher on this PC to open in the browser
        (/signin/once/<token>): it works once, for ONCE_SECONDS, and only for a visit from this PC. admin: one for the
        admin site (its own port, an admin's account), which the players' site never takes, nor the other way round."""
        token = secrets.token_urlsafe(24)
        now = time.monotonic()
        with self.onces_lock:
            # Expired links go first, so unused ones never pile up.
            self.onces = {t: v for t, v in self.onces.items() if v[1] > now}
            self.onces[token] = (account_id, now + ONCE_SECONDS, bool(admin))
        return token

    def redeem(self, token, admin=False):
        """The account a one-use sign-in is for, or None (unknown, used, expired, or made for the other site); it is
        used up either way."""
        with self.onces_lock:
            entry = self.onces.pop(token, None)
        if entry is None or entry[1] < time.monotonic():
            return None
        # Which site the link was made for (a link kept from before admin links were told apart: the players').
        if (entry[2] if len(entry) > 2 else False) != bool(admin):
            return None
        return entry[0]

    def admin_link(self, request):
        """Where the players' site's footer sends a signed-in admin for the admin pages: the site's own /admin when its
        port serves them too, else the way to the admin site that this visitor reaches (admin_way), or None: no link
        that leads nowhere."""
        if self.admin_on_site_port:
            return "/admin"
        return self.admin_way(request)

    def admin_way(self, request):
        """The admin site's address for this visit, the one the players' footer links and the players' port's old
        addresses go on to (308), or None where it is out of the visitor's reach. Its public address behind the proxy,
        when it has one (admin_public: for every visitor, as it is); else the address on this PC for a visit from this
        PC (also by this PC's own name in a container: common._asks_as_this_pc, for this way alone, never a sign-in);
        else, when the admin site is open to the network (admin_open), the address as this visit reached the server:
        its scheme and host, on the admin port as the PC publishes it (admin_address's), for a visit that came straight.
        A visit through the proxy (./dmt3 expose: the internet's) reaches the admin site only at its public address."""
        if self.admin_address is None:
            return None
        if self.admin_public:
            return self.admin_public
        if _asks_as_this_pc(request):
            return self.admin_address
        if self.admin_open and not any(name in request.headers for name in FORWARDED):
            host = request.url.hostname or "127.0.0.1"
            # An IPv6 address in brackets, as an address carries it.
            return "%s://%s:%d/" % (request.url.scheme, "[%s]" % host if ":" in host else host,
                                     urlsplit(self.admin_address).port)
        return None

    # --------------------------------------------------------------------------------- requests

    def language(self, request):
        """The page's language: the one the visitor chose with the switch (its cookie), else the one their browser
        asks for (Accept-Language: a Korean browser gets Korean from its first visit, the owner's first-run page too)."""
        chosen = request.cookies.get(LANG_COOKIE)
        if chosen in LANGUAGES:
            return chosen
        return browser_language(request.headers.get("accept-language"))

    def account(self, request):
        """The signed-in account for this request, or None (no cookie, a bad one, an old password, a sign-out since
        the cookie was made). Looked up once a request (the sign-in wall, the page and its template all ask). Each site
        reads its own cookie (common.cookies): the admin site's, of an account that has admin rights now."""
        names = cookies(request)
        cookie = request.cookies.get(names.session, "")
        work = REQUEST.get()
        if work is not None and cookie in work.accounts:
            # Asked already in this request, with the same cookie: the same answer.
            return work.accounts[cookie]
        row = self._account(cookie, names.kind)
        if work is not None:
            work.accounts[cookie] = row
        return row

    def _account(self, cookie, kind="web"):
        """account()'s lookup of the account a sign-in cookie names, in the database. kind: the cookie's own kind, the
        players' site's ("web") or the admin site's ("admin"): one site's cookie never opens the other."""
        data = self.signer.unsign(cookie, SIGN_IN_DAYS * 86400)
        if not data or data.get("kind") != kind:
            return None
        store = self.accounts()
        try:
            row = store.db.execute("SELECT * FROM accounts WHERE id = ?", (data.get("uid"),)).fetchone()
        finally:
            store.db.close()
        if row is None or row["disabled"] or data.get("pw") != sess.password_mark(row["password"]):
            return None
        # The account's round of sign-ins when the cookie was made (cookies from before rounds counted as 0): a
        # sign-out starts the next round, which ends this cookie wherever a copy of it is.
        if data.get("g", 0) != row["session_generation"]:
            return None
        if data.get("sid") and _session_ended(self, data.get("p"), data["sid"]):
            # Made through a provider's session that its back-channel logout ended since.
            return None
        if kind == "admin" and not row["is_admin"]:
            # Its admin rights taken since: the admin site's sign-in ends with them.
            return None
        return row

    def gate(self):
        """The semaphore that lets the door of the request being answered run its password work, on the running event
        loop: HASHING_AT_ONCE checks at a time at the players' site, ADMIN_HASHING_AT_ONCE at the admin site (its own
        port: work.Request.admin), each in a queue of its own."""
        loop = asyncio.get_running_loop()
        work = REQUEST.get()
        # Outside a request (a test's direct call), the players' door's.
        admin = work is not None and work.admin
        kept = self._gates.get(admin)
        if kept is None or kept[0] is not loop:
            # A semaphore belongs to one loop: the server has one for good, the tests a new one per client.
            kept = self._gates[admin] = (loop, asyncio.Semaphore(ADMIN_HASHING_AT_ONCE if admin else HASHING_AT_ONCE))
        return kept[1]

    def turns(self):
        """The table of turns (Shares) of the running event loop: made on the loop that first needs it, as gate() is."""
        loop = asyncio.get_running_loop()
        if self._turns is None or self._turns[0] is not loop:
            # Its semaphores belong to one loop: the server has one for good, the tests a new one per client.
            self._turns = (loop, _Turns())
        return self._turns[1]

    async def hashed(self, fn, *args, **kwargs):
        """fn(*args, **kwargs) on a thread of the long work's own (work.long), through the gate, for anything that makes
        a password (PBKDF2): the event loop, which the game server's cabinets share, and the site's own threads go on
        meanwhile."""
        async with self.gate():
            return await long(functools.partial(fn, *args, **kwargs))

    async def health(self):
        """(status, answer) for GET /health (common._health), kept HEALTH_KEPT seconds and answered on the loop
        meanwhile. Past that, one look at a time, on the long work's threads (it may wait up to 15 seconds for a
        database another connection holds: never on the site's two): the request that starts it waits for it, and those
        that come while it runs get the last answer."""
        kept = self._health
        if kept is not None and time.monotonic() - kept[0] < HEALTH_KEPT:
            return kept[1], kept[2]
        loop = asyncio.get_running_loop()
        checking = self._health_checking
        if checking is not None and checking.get_loop() is loop and not checking.done():
            if kept is not None:
                return kept[1], kept[2]
        else:
            checking = self._health_checking = asyncio.ensure_future(long(self._health_now))
        # Shielded: a request that goes away does not take the look from the others.
        return await asyncio.shield(checking)

    def _health_now(self):
        """health()'s look, on a long work's thread, kept with its moment."""
        status, answer = _health(self)
        self._health = (time.monotonic(), status, answer)
        return status, answer

    async def busy_page(self, request, seconds):
        """The page that tells a caller past its share to come back in `seconds` (429), in its language, with the
        notice and maintenance as every page shows them: made once on a worker thread for each of those, then handed
        out as made. Nothing of the caller's own is on it (no account, no form: the language switch comes back to
        Home)."""
        language = self.language(request)
        shown = notice.read(self.data_dir)
        # The admin site's in its own frame.
        key = (language, seconds, shown["text"] if shown else None, maintenance.read(self.data_dir) is not None,
               admin_side(request))
        page = self._busy_pages.get(key)
        if page is not None:
            return page
        loop = asyncio.get_running_loop()
        making = self._busy_making.get(key)
        if making is None or making.get_loop() is not loop:
            # The first refusal of its kind makes the page; the others at the same moment wait for that one.
            making = self._busy_making[key] = asyncio.ensure_future(threaded(self._busy_made, key))
            making.add_done_callback(lambda done: self._busy_making.pop(key, None)
                                     if self._busy_making.get(key) is done else None)
        # Shielded: a refused request that goes away does not take the page being made from the others.
        return await asyncio.shield(making)

    def _busy_made(self, key):
        """busy_page()'s page made, on a worker thread, and kept (the table emptied once it holds BUSY_PAGES_KEPT)."""
        language, seconds, text, on, side = key
        page = self.templates.get_template("error.html").render(
            w=strings.words(language), lang=language, user=None, version=__version__, path="/", here="/", csrf="",
            site_notice=text, site_maintenance=on, busy=seconds, console=side, admin_site=side, players="", rail=None,
            admin_link=None)
        with self._busy_lock:
            if len(self._busy_pages) >= BUSY_PAGES_KEPT:
                self._busy_pages.clear()
            self._busy_pages[key] = page
        return page

    def csrf(self, request):
        """The form token for this sign-in: an HMAC of the cookie (the site's own: common.cookies), so it changes with
        every sign-in."""
        cookie = request.cookies.get(cookies(request).session, "")
        return hmac.new(self.signer.secret, ("csrf:" + cookie).encode(), "sha256").hexdigest()[:32]

    def render(self, request, name, status=200, **context):
        w = strings.words(self.language(request))
        user = context.pop("user", None) if "user" in context else self.account(request)
        # The admin's notice, at the top of every page (services/notice.py; read again only when it changes), and
        # beside it whether the server is in maintenance (services/maintenance.py, read the same way).
        shown = notice.read(self.data_dir)
        # The page as asked for, query and all: where the language switch comes back to. A page shown in answer to a
        # form posted elsewhere (an upload's) names its own address instead.
        here = context.pop("here", None) or request.url.path + ("?" + request.url.query if request.url.query else "")
        side = admin_side(request)
        path = request.url.path
        # The admin frame (the console: base.html): every page of the admin site, and the admin pages on the site's own
        # port when it serves them too (--admin-on-site-port, or a Site made without an admin site).
        console = side or (self.admin_on_site_port and (path == "/admin" or path.startswith("/admin/")))
        html = self.templates.get_template(name).render(
            w=w, lang=self.language(request), user=user, version=__version__, path=path, here=here,
            csrf=self.csrf(request), site_notice=shown["text"] if shown else None,
            site_maintenance=maintenance.read(self.data_dir) is not None, console=console, admin_site=side,
            # What goes before a players' page's path in a link (nothing on the players' site), the server's state for
            # the console's rail (a signed-in admin's only), and the players' footer's way to the admin pages (an
            # admin's, where they are within reach: admin_link).
            players=players_base(self, request), rail=_rail(self, request) if console and user else None,
            admin_link=self.admin_link(request) if not console and user and user["is_admin"] else None,
            # On a cluster, the command that gives the players' address (the chart's siteAddress): the pages that say an
            # address is the server's own name it instead of ./dmt3's.
            cluster_address=self.runner.commands.get("address") if self.runner.kind == "kubernetes" else None,
            # In a container started by hand, the docker run option that gives it: neither ./dmt3 nor setup there.
            container_address=self.runner.commands.get("address") if self.runner.kind == "container" else None,
            **context)
        # A page is the signed-in visitor's own: never kept by a cache on the way, nor by the browser for its Back
        # button after a sign-out; and it differs with the cookie that signs in.
        return HTMLResponse(html, status_code=status, headers=PAGE_HEADERS)

    def door(self, request):
        """The sign-in limits of the door the request came to: the admin site's own, or the players' site's (Door)."""
        return self.admin_door if admin_side(request) else self.players_door


class Door:
    """One site's door's limits on sign-ins (services/limits.py): wrong passwords per ID at each address, per address
    for any IDs, per ID from anywhere, and every sign-in per address. Each site has its own (Site.door)."""

    def __init__(self):
        self.wrong = limits.Recent(WINDOW, lambda: ADDRESSES_KEPT)
        self.wrong_addresses = limits.Recent(WINDOW, lambda: ADDRESSES_KEPT)
        self.wrong_ids = limits.Recent(WINDOW, lambda: ADDRESSES_KEPT)
        self.sign_ins = limits.Recent(SIGN_IN_WINDOW, lambda: ADDRESSES_KEPT)
        # The address table itself: address -> times of its recent wrong passwords, for any IDs.
        self.failures = self.wrong_addresses.table

    def too_many(self, address):
        """True while the address has had ADDRESS_TRIES wrong passwords within WINDOW, for any IDs."""
        return self.wrong_addresses.count(limits.sender(address)) >= ADDRESS_TRIES

    def held_here(self, address, login_id):
        """True while the ID has had TRIES wrong passwords within WINDOW from the address."""
        return self.wrong.count(_here_key(address, login_id)) >= TRIES

    def failed(self, address, login_id=None, local=False):
        """Count a wrong password from the address: for the ID there, for the address, and for the ID from anywhere
        when one is given and the visit is not from the server PC (`local`); returns what forgive() takes back. Each
        table forgets the key heard from longest ago first (services/limits.py), in constant time."""
        marks = [(self.wrong, self.wrong.add(_here_key(address, login_id))),
                 (self.wrong_addresses, self.wrong_addresses.add(limits.sender(address)))]
        if login_id and not local:
            marks.append((self.wrong_ids, self.wrong_ids.add(_id_key(login_id))))
        return marks

    def forgive(self, marks):
        """Take back a wrong password counted before its check (failed()), which turned out right."""
        for table, mark in marks:
            table.take_back(mark)

    def id_held(self, login_id):
        """True while the ID has had ID_TRIES wrong passwords within WINDOW."""
        return bool(login_id) and self.wrong_ids.count(_id_key(login_id)) >= ID_TRIES

    def sign_in_allowed(self, address):
        """Count one sign-in from the address; False (not counted) once it has had SIGN_INS in SIGN_IN_WINDOW."""
        key = limits.sender(address)
        if self.sign_ins.count(key) >= SIGN_INS:
            return False
        self.sign_ins.add(key)
        return True

    # How long a sign-in held back by each limit waits, in whole seconds: what a 429 says in its Retry-After.

    def sign_in_wait(self, address):
        """Until the address may sign in again (sign_in_allowed)."""
        return _whole_seconds(self.sign_ins.wait(limits.sender(address), SIGN_INS))

    def wrong_wait(self, address):
        """Until the address's wrong passwords are fewer than ADDRESS_TRIES (too_many)."""
        return _whole_seconds(self.wrong_addresses.wait(limits.sender(address), ADDRESS_TRIES))

    def here_wait(self, address, login_id):
        """Until the ID's wrong passwords from the address are fewer than TRIES (held_here)."""
        return _whole_seconds(self.wrong.wait(_here_key(address, login_id), TRIES))

    def id_wait(self, login_id):
        """Until the ID's wrong passwords are fewer than ID_TRIES (id_held)."""
        return _whole_seconds(self.wrong_ids.wait(_id_key(login_id), ID_TRIES))


# A word joiner (U+2060): no line breaks next to it, and nothing drawn. After each hyphen of a date it keeps the date
# whole on its line (a browser breaks after a hyphen otherwise, "2026-11-" over "17 09:30"); the font needs no glyph
# for it (an invisible character), so the date looks as it did.
JOINER = "\u2060"


# A space no line breaks at (U+00A0): between a moment's date and its time, and between a figure and its unit, so the
# two go to the next line together and never part at the window's edge ("2026-11-05" over "19:23", "7.8" over "GB").
TOGETHER = "\u00a0"


def _when(t):
    """A time as the pages show it: the date and the time on the server's clock, "2026-11-17 09:30", which never breaks
    inside the date (JOINER after each hyphen) nor inside the time (a colon between digits never breaks), nor between the
    two (TOGETHER); "" for none."""
    if not t:
        return ""
    return time.strftime("%Y-%m-%d" + TOGETHER + "%H:%M", time.localtime(t)).replace("-", "-" + JOINER)


def _size_words(n):
    """Bytes as a page says them: whole KB under a megabyte, then MB and GB with one decimal; the figure and its unit
    kept together (TOGETHER). Every size on the pages is said this way, so one file reads the same wherever it shows."""
    if n is None:
        return "-"
    if n < 1024 * 1024:
        return "%d%sKB" % (max(0, round(n / 1024)), TOGETHER)
    if n < 1024 ** 3:
        return "%.1f%sMB" % (n / 1024 ** 2, TOGETHER)
    return "%.1f%sGB" % (n / 1024 ** 3, TOGETHER)


# The launcher's code way: how long an address's codes asked and wrong user codes count (api.py's CODE_ASKS and
# CODE_GUESSES the most of each).
CODE_WINDOW = 600


def _session_ended(site, provider_key, sid):
    """Whether a provider's back-channel logout ended its session `sid` (table sign_in_ended)."""
    connection = site.connect()
    try:
        return connection.execute("SELECT 1 FROM sign_in_ended WHERE provider_key = ? AND sid = ?",
                                  (provider_key, sid)).fetchone() is not None
    finally:
        connection.close()


def _id_key(login_id):
    """An ID as the limits count it: as the database compares it (in any case), cut to a sane length."""
    return str(login_id).strip().upper()[:32]


def _here_key(address, login_id):
    """An ID at an address, as the limits count it: the sender (an IPv6 /64 is one) and the ID (none: "")."""
    return limits.sender(address), _id_key(login_id or "")


def share_said(seconds):
    """The API's sentence for a caller past its share (429 too_many_requests): when to try again, one second or more."""
    return ("this caller asked for more than its share of the server's work; try again in %d second%s"
            % (seconds, "" if seconds == 1 else "s"))


def _whole_seconds(wait):
    """A wait as Retry-After gives it: whole seconds, rounded up (never sooner than the limit lets go), at least one."""
    return max(1, math.ceil(wait))


def create_app(site):
    """The players' site's ASGI app for one Site (the site's port, --web-port): the admin pages too while the site's
    port serves them (Site.admin_on_site_port); otherwise their addresses there answer as elsewhere() says."""
    return _make_app(site, admin_site=False)


def create_admin_app(site):
    """The admin site's ASGI app for one Site (its own port, --admin-port): the admin pages, its own
    door (the sign-in, the first run, the language), the pictures and the Licenses page they show, and the API as on
    the site's port. Its requests are marked as the admin site's (Side), so every part reads its own cookies
    (common.cookies) and draws its own frame (base.html's console)."""
    return _make_app(site, admin_site=True)


# The players' site's pages the admin site serves too (pages.py, player_pages.py), by their routes' paths: its door (the
# sign-in, a one-use sign-in from the launcher on this PC, the sign-out, the first run, the language), the pictures its
# pages show (a song's, the DJ card's choices, a player's own), the Licenses page its footer names, robots.txt and the
# icon; and the page of one player.
ADMIN_SITE_PAGES = ("/signin", "/signin/once/{token}", "/signout", "/owner", "/lang/{code}", "/jackets/{number:int}.png",
                    "/cards/{kind}/{number:int}.png", "/licenses", "/robots.txt", "/favicon.ico",
                    "/admin/players/{login_id}", "/pictures/{player:int}.png")
# The players' site's addresses that are the admin site's when it has one of its own (elsewhere()), and every method
# a form or a program may send to them.
ELSEWHERE = ("/admin", "/admin/{rest:path}")
EVERY_METHOD = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
# Every answer of either site: no page of another site frames it (a page framed under another's could be clicked
# through without its reader seeing it): X-Frame-Options for every browser, CSP's frame-ancestors for those that read
# it first. No page of either site frames another of its own.
FRAME_HEADERS = ((b"x-frame-options", b"DENY"), (b"content-security-policy", b"frame-ancestors 'none'"))
# The admin pages' own headers besides, on every answer of the admin site and on the admin pages whichever listener
# serves them (--admin-on-site-port's players' port too): a file is never read as another kind, and their addresses go
# to no other site in a Referer.
ADMIN_HEADERS = FRAME_HEADERS + ((b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"same-origin"))
# The admin pages' addresses on the players' port (with --admin-on-site-port they are served there), and the first
# run's: what the players' site stamps with ADMIN_HEADERS.
ADMIN_PATHS = ("/admin/", "/owner")


def admin_path(path):
    """True for an address of the admin pages (or the first run's) on the players' site: /admin, /admin/..., /owner."""
    return path == "/admin" or path.startswith(ADMIN_PATHS)


class Side:
    """Either site's outermost layer: the admin site's requests marked as its own in their scope (SIDE_KEY, which
    common.admin_side reads), and each answer with its headers: the admin site's own (ADMIN_HEADERS) on every answer of
    the admin site and on the admin pages wherever they are served, the frame protection (FRAME_HEADERS) on every
    other answer of the players' site."""

    def __init__(self, app, admin_site=True):
        self.app = app
        self.admin_site = admin_site

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if self.admin_site:
            scope[SIDE_KEY] = "admin"
        stamp = ADMIN_HEADERS if self.admin_site or admin_path(scope["path"]) else FRAME_HEADERS

        async def stamped(message):
            if message["type"] == "http.response.start":
                # In place of any the answer had of the same names.
                headers = MutableHeaders(scope=message)
                for name, value in stamp:
                    headers[name.decode()] = value.decode()
            await send(message)

        await self.app(scope, receive, stamped)


def _make_app(site, admin_site):
    """create_app's and create_admin_app's app: the routes of the site it is for, inside the layers every request goes
    through."""

    # ---------------------------------------------------------------------------------- sign-in wall

    # The Licenses page, robots.txt, the site's icon and an admin's invitation are for anyone, as the fonts and the
    # sign-in page are. On the players' site of a server whose admin pages are elsewhere, their addresses too:
    # elsewhere() answers them before any sign-in.
    split = not admin_site and not site.admin_on_site_port
    open_paths = ("/signin", "/signout", "/owner", "/lang/", "/static/", "/fonts/", "/health", "/api/", "/updates/",
                  "/licenses", "/robots.txt", "/favicon.ico", "/invite/") + (("/admin",) if split else ())

    class SignInWall:
        """Every page but the open ones sends a visitor without a sign-in to /signin, then back.

        It also refuses any request whose body is larger than BODY_LIMIT, before the app reads it, but an upload's
        (UPLOADS), which its handler reads and counts itself, after this wall's sign-in check.
        """

        def __init__(self, app):
            self.app = app

        async def _refuse(self, scope, receive, send, status, text):
            # Under /api/ the API's own JSON error, as every other answer there is (413 too_large); a page's plain text.
            if scope["path"].startswith(API_PREFIX):
                response = _error(status, "too_large", "a request's body is at most %d KB" % (BODY_LIMIT // 1024))
            else:
                response = Response(text, status_code=status, media_type="text/plain")
            await response(scope, receive, send)

        async def __call__(self, scope, receive, send):
            # An upload's body is its handler's to read and count (UPLOADS); every other body is checked here.
            if scope["type"] == "http" and not (scope["method"] == "POST" and scope["path"] in UPLOADS):
                headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope.get("headers", [])}
                try:
                    declared = int(headers.get("content-length", "0"))
                except ValueError:
                    declared = BODY_LIMIT + 1
                if declared > BODY_LIMIT:
                    await self._refuse(scope, receive, send, 413, "request too large")
                    return
                if "content-length" not in headers and scope["method"] not in ("GET", "HEAD", "OPTIONS"):
                    # A body sent in chunks has no length to check first: read it here, up to the limit.
                    body = await _read_capped(receive)
                    if body is None:
                        await self._refuse(scope, receive, send, 413, "request too large")
                        return
                    receive = _replay(body, receive)
            # The admin site's top only sends on to its Status page (which asks for a sign-in): open, so the sign-in
            # that follows comes back to the Status page itself.
            if scope["type"] == "http" and not scope["path"].startswith(open_paths) and not (
                    admin_site and scope["path"] == "/"):
                request = Request(scope)
                # The account looked up on a worker thread (a query: never on the loop); the request keeps it (Work).
                if await threaded(site.account, request) is None:
                    target = scope["path"] + ("?" + scope["query_string"].decode() if scope["query_string"] else "")
                    response = _redirect("/signin?next=" + quote(target))
                    await response(scope, receive, send)
                    return
            await self.app(scope, receive, send)

    async def _read_capped(receive):
        """The whole body of a request sent in chunks, or None once it passes BODY_LIMIT."""
        chunks, size = [], 0
        while True:
            message = await receive()
            if message["type"] != "http.request":
                break
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > BODY_LIMIT:
                return None
            chunks.append(chunk)
            if not message.get("more_body"):
                break
        return b"".join(chunks)

    def _replay(body, receive):
        """receive() for the app: the body already read, in one piece, then whatever the client does next."""
        sent = {"body": False}

        async def replay():
            if not sent["body"]:
                sent["body"] = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()
        return replay

    # ------------------------------------------------------------------------------- failures

    def _failure(request):
        """The answer to a request that failed: JSON under /api/ (500, as the API's other errors), the site's own
        page for anything else (503, "not available right now"), a line of text if even that page fails."""
        if request.url.path.startswith("/api/"):
            return _error(500, "server_error", "the server could not answer this; the reason is in its log")
        try:
            # Made without the database (no signed-in account looked up): it may be what failed.
            return site.render(request, "error.html", status=503, user=None, unavailable=True)
        except Exception:  # noqa: BLE001  (the plainest answer is still an answer)
            log.exception("the page for a failure could not be made either")
            return PlainTextResponse("Not available right now. Try again in a while.", status_code=503,
                                     headers=PAGE_HEADERS)

    class Errors:
        """An exception below (a page, the API, the sign-in wall) answers in the site's own way and is logged with
        its traceback; the server goes on with the next request. When part of the answer went out already, the
        connection ends instead (the server logs it)."""

        def __init__(self, app):
            self.app = app

        async def __call__(self, scope, receive, send):
            if scope["type"] != "http":
                await self.app(scope, receive, send)
                return
            started = False

            async def watched(message):
                nonlocal started
                if message["type"] == "http.response.start":
                    started = True
                await send(message)

            try:
                await self.app(scope, receive, watched)
            except Exception:
                if started:
                    raise
                log.exception("%s %s failed", scope["method"], scope["path"])
                # The site's own page, made on a worker thread as every page is.
                answer = await threaded(_failure, Request(scope, receive))
                await answer(scope, receive, send)

    # The route table in the order it has always had (Starlette tries the routes in order and the first match
    # answers): each area's routes are one run of it, so joining them in this order keeps it. The health check
    # comes first (its own, here: it answers 503 when the database fails), static files last.
    async def health(request):
        status, answer = await site.health()
        # Never kept on the way (as the API's answers): a cache between a monitor and the server would give an old "ok".
        return JSONResponse(answer, status_code=status, headers={"Cache-Control": "no-store"})

    # Each area's plain handlers count their processor time to their request (work.charged), as threaded() does for
    # the work an async handler hands over: the route made again around the counted handler, as it was otherwise.
    async def elsewhere(request):
        """/admin, /admin/... (and /owner) on the players' site when the admin pages have a site of their own: a visit
        that reaches the admin site (from the server PC; from anywhere when it is open to the network or public) goes
        on to the same address there (308, so a form's POST goes on as a POST: old bookmarks and the guides' old
        addresses keep working), any other gets the players' site's page that is not there."""
        # The way this visitor reaches the admin site (Site.admin_way: this PC, also by its own name in a container; the
        # network's or the public address when it is open there): only a way, the admin site asks for its own sign-in.
        way = site.admin_way(request)
        if way:
            target = way.rstrip("/") + request.url.path + ("?" + request.url.query if request.url.query else "")
            return RedirectResponse(target, status_code=308)
        return await not_found(site, request)

    if admin_site:
        # The admin site: its door and pictures (ADMIN_SITE_PAGES), the admin pages, the page of one player, the API;
        # its top is the Status page.
        chosen = ([Route("/", lambda request: _redirect("/admin/status"))]
                  + [r for r in pages.routes(site) if r.path in ADMIN_SITE_PAGES] + oidc_pages.routes(site)
                  + [r for r in signin_pages.routes(site) if r.path.startswith("/admin/")] + admin.routes(site)
                  + [r for r in player_pages.routes(site) if r.path in ADMIN_SITE_PAGES] + crew_admin.routes(site)
                  + mode_admin.routes(site)
                  + api.routes(site))
    elif split:
        # The players' site beside an admin site of its own: no admin page here; the first run is the admin site's when
        # it has one (the owner's account), and their addresses answer as elsewhere() says.
        moved = site.admin_address is not None
        chosen = ([r for r in pages.routes(site) if not (moved and r.path == "/owner")] + oidc_pages.routes(site)
                  + launcher_pages.routes(site) + [r for r in signin_pages.routes(site)
                                                   if not r.path.startswith("/admin/")]
                  + [r for r in player_pages.routes(site) if not r.path.startswith("/admin/")]
                  + crew_pages.routes(site) + mode_pages.routes(site) + api.routes(site)
                  + [Route(path, elsewhere, methods=EVERY_METHOD) for path in ELSEWHERE + (("/owner",) if moved else ())])
    else:
        # One port for everything, as before the admin site had its own.
        chosen = (pages.routes(site) + oidc_pages.routes(site) + launcher_pages.routes(site)
                  + signin_pages.routes(site) + admin.routes(site) + player_pages.routes(site)
                  + crew_pages.routes(site) + mode_pages.routes(site) + crew_admin.routes(site)
                  + mode_admin.routes(site) + api.routes(site))
    areas = [route if not isinstance(route, Route) or asyncio.iscoroutinefunction(route.endpoint)
             else Route(route.path, charged(route.endpoint), methods=route.methods, name=route.name)
             for route in chosen]
    routes = [Route("/health", health)] + areas + [
        Mount("/static", VersionedFiles(directory=os.path.join(HERE, "static")), name="static"),
        Mount("/fonts", VersionedFiles(directory=FONTS), name="fonts"),
    ]

    async def missing(request, exc=None):
        if request.url.path.startswith("/api/"):
            return await api_unknown(request, exc)
        if free(request.url.path):
            # A file or picture that is not there: a plain answer, never a page made for it (they are not counted).
            return PlainTextResponse("Not Found", status_code=404)
        return await not_found(site, request, exc)

    async def wrong_method(request, exc=None):
        if request.url.path.startswith("/api/"):
            return await api_unknown(request, exc)
        # Allow names the methods the page takes, as every 405 says them.
        return Response("Method Not Allowed", status_code=405, headers=_allowed(exc))

    # Around the routes, outermost first: text answers compressed, the API's answers never stored, failures answered
    # and logged, each request in the requests log (Logged: inside Errors, so a failure is logged as one; outside the
    # rest, so a refusal of Shares or the wall is logged too), the request's own connection and processor time (Work), each caller's fair share of it (Shares), the
    # sign-in wall. NoStore is outside the rest, so their own answers under /api/ carry it too; Errors outside Work and
    # Shares, so a failure anywhere below is answered; Work outside Shares, so Shares counts what Work kept (a refused
    # request opens nothing: the connection is opened at its first use).
    # The admin site's requests are marked as its own outside every other layer (Side), so each of them reads the admin
    # site's cookies; and every answer of either site, a refusal or a failure too, carries its headers (Side).
    # A call's field of another kind (api.BadField) is its bad request, wherever its handler raises it.
    return Starlette(routes=routes, exception_handlers={404: missing, 405: wrong_method, BadField: bad_field},
                     middleware=[
                         Middleware(Side, admin_site=admin_site), Middleware(Compress), Middleware(NoStore),
                         Middleware(Errors), Middleware(Measured, service="admin" if admin_site else "site", routes=routes),
                         Middleware(Logged, site=site), Middleware(Work), Middleware(Shares, site=site),
                         Middleware(SignInWall)])


# The requests log's writer: one thread for the process, made at its first write (_writer).
_writers = []
_writers_lock = threading.Lock()


def _writer():
    """The thread the requests log is written on: one, kept for the process."""
    with _writers_lock:
        if not _writers:
            import concurrent.futures
            _writers.append(concurrent.futures.ThreadPoolExecutor(1, thread_name_prefix="opendmt3-requests"))
        return _writers[0]


# What the requests log leaves out besides the files (free()): the progress card's own asks, one a second while a job
# runs (they would fill the log and say nothing of who used the site).
UNLOGGED = ("/admin/jobs/",)
# The key under which Work leaves the signed-in account's ID in the request's scope for Logged.
WHO_KEY = "opendmt3.who"


# The site's requests for the metrics: counted and timed by service, route's template, method and status
# class; the route a template, never a path (a player's number is no label's value).
HTTP_REQUESTS = metrics.REGISTRY.counter("opendmt3_http_requests_total", "The site's requests answered.",
                                         ("service", "route", "method", "status"))
HTTP_SECONDS = metrics.REGISTRY.histogram("opendmt3_http_request_duration_seconds", "How long the site's answers took.",
                                          ("service", "route"))
# The methods a label names; any other is "other".
METHODS = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS")


class Measured:
    """Each request in the metrics: its route's template (the route that took it, the mount for the files, "other"
    when none did), its method, its status class and how long its answer took. Inside Errors, so a failure counts as
    the 500 it is answered with."""

    def __init__(self, app, service, routes):
        self.app = app
        self.service = service
        # The template of each route's endpoint (the first path when one endpoint serves two), and the mounts' paths.
        self.paths = {}
        self.mounts = []
        for route in routes:
            endpoint = getattr(route, "endpoint", None)
            if endpoint is not None:
                self.paths.setdefault(endpoint, route.path)
            elif getattr(route, "path", None):
                self.mounts.append(route.path)

    def route(self, scope):
        found = self.paths.get(scope.get("endpoint"))
        if found:
            return found
        path = scope.get("path", "")
        for mount in self.mounts:
            if path == mount or path.startswith(mount.rstrip("/") + "/"):
                return mount
        return "other"

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = time.monotonic()
        status = [500]

        async def watched(message):
            if message["type"] == "http.response.start":
                status[0] = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, watched)
        finally:
            route = self.route(scope)
            method = scope.get("method", "GET")
            HTTP_REQUESTS.inc(service=self.service, route=route, method=method if method in METHODS else "other",
                              status="%dxx" % (status[0] // 100))
            HTTP_SECONDS.observe(time.monotonic() - started, service=self.service, route=route)


class Logged:
    """Each request the site answers, in the requests log (services/requestlog.py): its method, path, status, how long
    the answer took, its address and the account signed in (Work leaves its ID in the scope). On the loop it only adds
    the line to a list; the log's own thread writes it. The files every page loads, the health check and the progress
    card's asks are left out. The first request also starts the machine's sampler (services/machine.py), so a Site made
    for a test or a command never does."""

    def __init__(self, app, site):
        self.app = app
        self.site = site

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        # The sampler's thread, once per data folder (a look at a flag after that), and the providers' standing check.
        self.site.wake()
        path = scope["path"]
        if free(path) or path.startswith(UNLOGGED):
            await self.app(scope, receive, send)
            return
        started = time.monotonic()
        status = [None]

        async def watched(message):
            if message["type"] == "http.response.start":
                status[0] = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, watched)
        finally:
            # An exception before any answer is answered by Errors as a failure: logged as one.
            query = scope.get("query_string", b"").decode("latin-1")
            client = scope.get("client")
            self.site.requests.add(scope["method"], path + ("?" + query if query else ""), status[0] or 500,
                                   1000 * (time.monotonic() - started), client[0] if client else "?",
                                   scope.get(WHO_KEY))
        if self.site.requests.due():
            # The lines waiting written once a second at most, after the answer, on the log's own thread (one that
            # stays: a worker thread made and let go each second churned the process's memory): never on the loop,
            # never on the site's two threads.
            await asyncio.get_running_loop().run_in_executor(_writer(), self.site.requests.write)


class Work:
    """Each HTTP request with a work.Request of its own (REQUEST, which Starlette's worker threads see as well, since it
    copies the context to them): one connection to the database for the whole request, its parts (the sign-in wall,
    the page, its template) sharing it, closed once the answer is sent; and the processor time its work takes, which
    Shares counts."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        # The worker threads the work may take at once (work.SITE_THREADS), set once for this loop.
        limit_threads()
        work = _Request()
        # Which site the request came to (Side marked it): its door's turns for password work (Site.gate).
        work.admin = admin_side(scope)
        token = REQUEST.set(work)
        try:
            await self.app(scope, receive, send)
        finally:
            REQUEST.reset(token)
            # The account the request's sign-in named (looked up already, never looked up for this), for the log.
            signed = next((row for row in work.accounts.values() if row is not None), None)
            if signed is not None:
                scope[WHO_KEY] = signed["login_id"]
            if work.after:
                # What the request left for after its answer (the lists it handed out behind the plays, made again:
                # cache.py): on a task of its own, so the next request on this link is not held for it; the request's
                # connection is given back once it is done.
                asyncio.ensure_future(_after(work))
            elif work.connection is not None:
                connection, work.connection = work.connection, None
                try:
                    # Closed on a worker thread: closing can write the database's log back into it.
                    await threaded(connection.release)
                except BaseException:
                    # The request was stopped (its client went away) before the thread ran: closed here instead.
                    connection.release()
                    raise


async def _after(work):
    """A request's work for after its answer (Request.after), each on the lists' own thread (work.again) with the
    request's own context (its connection), then its connection given back."""
    token = REQUEST.set(work)
    try:
        for job in work.after:
            try:
                await again(job)
            except Exception:  # noqa: BLE001  (a list not made again now: a later request makes it)
                logging.getLogger("opendmt3.server").debug("a list behind the plays was not made again", exc_info=True)
    finally:
        REQUEST.reset(token)
        if work.connection is not None:
            connection, work.connection = work.connection, None
            await threaded(connection.release)


class _Turns:
    """Who is being answered now, per key of Shares, on one event loop: at most `at_once` requests of a key at a time,
    the others waiting their turn (on the loop, holding no worker thread), WAITING_MOST of them at most. Only the loop
    touches it; a key with nobody answered or waiting is forgotten."""

    def __init__(self):
        # key -> [the semaphore its requests take turns on, how many are answered or waiting now]
        self.keys = {}

    async def enter(self, key, at_once):
        """Wait for the key's turn; False at once (no turn taken) when WAITING_MOST of its requests wait already."""
        slot = self.keys.get(key)
        if slot is None:
            slot = self.keys[key] = [asyncio.Semaphore(at_once), 0]
        if slot[1] >= at_once + WAITING_MOST:
            return False
        slot[1] += 1
        try:
            await slot[0].acquire()
        except BaseException:
            # Stopped while waiting (its client went away): it holds no turn.
            self._gone(key, slot)
            raise
        return True

    def leave(self, key):
        """The key's request is answered: the next one waiting goes."""
        slot = self.keys[key]
        slot[0].release()
        self._gone(key, slot)

    def _gone(self, key, slot):
        slot[1] -= 1
        if slot[1] == 0 and self.keys.get(key) is slot:
            # Nobody answered or waiting: forgotten, so the table holds only the keys in use.
            del self.keys[key]


def _share_keys(scope):
    """The keys a request counts for in Shares, each with its requests at once and seconds a minute: the caller (a
    sign-in by its cookie, the site's own: common.cookies, or a token; a hash of it, never the secret itself) when it
    brings one, then its address."""
    request = Request(scope)
    keys = []
    header = request.headers.get("authorization", "")
    credential = header[7:].strip() if header.lower().startswith("bearer ") else request.cookies.get(
        cookies(scope).session, "")
    if credential:
        keys.append(("caller:" + hashlib.sha256(credential.encode("utf-8", "replace")).hexdigest()[:24],
                     CALLER_AT_ONCE, CALLER_SECONDS))
    address = request.client.host if request.client else "?"
    keys.append(("address:" + limits.sender(address), ADDRESS_AT_ONCE, ADDRESS_SECONDS))
    return keys


class Shares:
    """Each caller's and each address's fair share of the site's work (CALLER_AT_ONCE and CALLER_SECONDS, ADDRESS_AT_ONCE
    and ADDRESS_SECONDS): a few requests answered at once, the next ones waiting their turn, and so many seconds of
    processor time a minute for their work (Work's count of it: what the request's work used on the worker threads,
    SQLite's included, never the time it waited for a thread, the interpreter or another connection's write). Past
    its seconds, or with too many waiting, a request is answered 429 with Retry-After at once, before anything is read
    for it. The files every page loads (FREE_PATHS) and the uploads (their own limits, admins only) are not counted.

    A program asking for the heaviest list over and over takes no more than its share: everyone else's pages go on."""

    def __init__(self, app, site):
        self.app = app
        self.site = site

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or free(scope["path"]):
            await self.app(scope, receive, send)
            return
        keys = _share_keys(scope)
        # An upload (an admin's, with limits of its own: its size, one import or check at a time) takes its turns like
        # any request, so a stream of them waits or is refused, but its seconds are neither checked nor counted: a
        # backup's check may take more than a minute's share.
        uploading = scope["method"] == "POST" and scope["path"] in UPLOADS
        for key, _, most in ([] if uploading else keys):
            # A caller (or address) past its seconds waits until enough of them leave the minute.
            wait = self.site.spent.wait(key, most)
            if wait > 0:
                await self._refuse(scope, receive, send, wait)
                return
        turns = self.site.turns()
        entered = []
        work = REQUEST.get()
        try:
            for key, at_once, _ in keys:
                # The caller's turn first, then the address's: a request waiting for its caller's turn holds none of its
                # address's places, so one caller's queue never keeps others at the same address waiting.
                if not await turns.enter(key, at_once):
                    await self._refuse(scope, receive, send, 1)
                    return
                entered.append(key)
            for key, _, most in ([] if uploading else keys):
                # The seconds again once its turn came: those that waited behind its caller's other requests may find
                # them spent meanwhile, and wait like any other request past them.
                wait = self.site.spent.wait(key, most)
                if wait > 0:
                    await self._refuse(scope, receive, send, wait)
                    return
            await self.app(scope, receive, send)
        finally:
            for key in entered:
                turns.leave(key)
            if entered and work is not None and not uploading:
                # What the request's work cost (Work counted it), for every key it counts for.
                for key, _, _ in keys:
                    self.site.spent.add(key, work.cpu)

    async def _refuse(self, scope, receive, send, wait):
        """429 with Retry-After (whole seconds, at least one): the API's JSON error under /api/, else the site's page."""
        seconds = _whole_seconds(wait)
        request = Request(scope, receive)
        if scope["path"].startswith(API_PREFIX):
            answer = _error(429, "too_many_requests", share_said(seconds), headers={"Retry-After": str(seconds)})
        else:
            # The page kept made for its language and seconds (Site.busy_page): a flood of refused requests costs no
            # page made for each on the site's threads.
            body = await self.site.busy_page(request, seconds)
            answer = HTMLResponse(body, status_code=429, headers=dict(PAGE_HEADERS, **{"Retry-After": str(seconds)}))
        await answer(scope, receive, send)


class NoStore:
    """Every answer under /api/ carries Cache-Control: no-store, the API's errors, files and pictures too: an answer
    is for the token that asked (an account's card, an admin's lists), so no cache on the way and no program's own
    keeps a copy of it."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith(API_PREFIX):
            await self.app(scope, receive, send)
            return

        async def stamped(message):
            if message["type"] == "http.response.start":
                # An answer always starts with its headers; a start without any gets an empty list to add to.
                message.setdefault("headers", [])
                # MutableHeaders on the message itself: the header goes out with it, in place of any the answer had.
                MutableHeaders(scope=message)["Cache-Control"] = "no-store"
            await send(message)

        await self.app(scope, receive, stamped)


class VersionedFiles(StaticFiles):
    """Static files; asked for with this openDMT3's version (?v=, as every page asks for them), kept by browsers and
    caches for a year without asking again: the next version asks for new addresses."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if response.status_code in (200, 304) and parse_qs(scope.get("query_string", b"").decode("latin-1")).get(
                "v") == [__version__]:
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


def _packed(packer, body):
    """A whole answer's body through the compressor, to its end (Compress, on a worker thread)."""
    return packer.compress(body) + packer.flush()


class Compress:
    """gzip for text answers (HTML, CSS, JavaScript, JSON) of COMPRESS_MIN bytes or more, to browsers that take it.

    Nothing else is touched: the installer, backups and pictures are not of those types, and the launcher's update
    feed is left out by its path (its JSON is read as kept), so their lengths stay as they are (the installer's
    Content-Length is what the browser counts the download against). An answer in pieces (a stream) is compressed
    piece by piece and loses its length; one in a piece gets the compressed length."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if (scope["type"] != "http" or scope["path"].startswith(NEVER_COMPRESSED)
                or "gzip" not in Headers(scope=scope).get("accept-encoding", "")):
            await self.app(scope, receive, send)
            return
        # The start of an answer held back until its first piece says whether to compress it, and the compressor.
        held, packer = None, None

        async def compressing(message):
            nonlocal held, packer
            if message["type"] == "http.response.start":
                headers = Headers(raw=message["headers"])
                kind = headers.get("content-type", "").split(";")[0].strip().lower()
                if message["status"] == 200 and kind in COMPRESSED_TYPES and "content-encoding" not in headers:
                    held = message
                    return
                await send(message)
                return
            if message["type"] != "http.response.body":
                # Anything else (a file sent by the server itself) goes as it is, after the start held back.
                if held is not None:
                    await send(held)
                    held = None
                await send(message)
                return
            body, more = message.get("body", b""), message.get("more_body", False)
            if held is not None:
                start, held = held, None
                if not more and len(body) < COMPRESS_MIN:
                    # Too small to be worth it: as it is.
                    await send(start)
                    await send(message)
                    return
                headers = MutableHeaders(raw=start["headers"])
                headers["Content-Encoding"] = "gzip"
                headers.add_vary_header("Accept-Encoding")
                # gzip's own header and trailer (wbits 31), at the level that costs little time.
                packer = zlib.compressobj(6, zlib.DEFLATED, 31)
                if not more and len(body) >= COMPRESS_ON_THREAD:
                    # A large answer in one piece: compressed on a worker thread, while the loop goes on.
                    data = await threaded(_packed, packer, body)
                else:
                    data = packer.compress(body) + (b"" if more else packer.flush())
                if more:
                    del headers["Content-Length"]
                else:
                    headers["Content-Length"] = str(len(data))
                await send(start)
                await send({"type": "http.response.body", "body": data, "more_body": more})
                return
            if packer is None:
                # An answer not compressed: its pieces as they are.
                await send(message)
                return
            await send({"type": "http.response.body", "body": packer.compress(body) + (b"" if more else packer.flush()),
                        "more_body": more})

        await self.app(scope, receive, compressing)
