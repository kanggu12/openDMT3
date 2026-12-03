"""Run the openDMT3 server: the game server and the site in one process.

  python -m opendmt3.server [--data DIR] [--host 0.0.0.0] [--port 4725] [--web-host ADDRESS] [--web-port 4730]
                            [--admin-host ADDRESS] [--admin-port 4731] [--admin-on-site-port] [--proxy ADDRESS]
                            [--verbose]
  python -m opendmt3.server --data DIR [--catalog PATH] [--add-player ID ...] [--setup-only]
  python -m opendmt3.server --catalog PATH --save FILE   (save the song list from PATH into FILE, and exit)
  python -m opendmt3.server ... --game FOLDER   (the client data the admin's Song list tab finds and imports again)
  python -m opendmt3.server ... --site-address URL   (the site's address for players, in the message to send one)
  python -m opendmt3.server sign-in ...          (the sign-in providers and the players' ways in: sign-in --help)

PATH is the client data's folder (or a folder above it), an archive holding the client data (only the files the
server needs are taken out), or a song list the launcher saved. An archive's password comes from
OPENDMT3_ARCHIVE_PASSWORD.
  python -m opendmt3.server --data DIR --backup | --backups | --restore NAME

The game connects on --port; people open the site on --web-port (0 turns the site off), at --web-host (the same
address as --host unless given: 127.0.0.1 keeps the site for a reverse proxy on this PC). The admin pages are a site of
their own on --admin-port (0: none), at --admin-host (127.0.0.1 unless given: this PC alone); --admin-on-site-port
serves them on the site's port too, at /admin/ (one port for everything). DIR holds the
database, the site's signing secret, backups/ (one a day while it runs, a week kept) and downloads/ (put a release's
opendmt3-launcher-<version>-windows-x64-installer.exe there, as it is, to hand it out).
On a first start with no account, open the admin pages (or the site) from this PC to make the owner's account.
"""

import argparse
import asyncio
import logging
import os
import sys

from opendmt3 import __version__
from opendmt3.server import banner, db
# The lines a person meets first in the language the system is shown in (Korean, else English).
from opendmt3.server.terminal_words import tr
# The operations listener and the metrics it serves; the start that changes the database; the
# trusted authorities of every outgoing TLS connection.
from opendmt3.server import metrics, ops, switch, trust
# Settings that make no database (a server's kind without its host): the start's refusal in one line, as a switch's.
from opendmt3.server.db.config import ConfigError as DatabaseConfigError
# A database server's own refusals (an account's rights, a version too old, no answer) at the start: said in one line.
from opendmt3.server.db import errors as db_errors
# Where each setting's value comes from (the command line, the environment, the data folder's file, the default).
from opendmt3.server import settings as settings_mod
from opendmt3.server.server import DEFAULT_PORT, GameServer
from opendmt3.core import errors, language
from opendmt3.server.services import accounts, activity, backups, catalog, notify, presence, records, songlist
from opendmt3.server.services import sources, spool
# The cache the services share, when the settings name one.
from opendmt3.server.services import cache as shared_cache

WEB_PORT = 4730
# The admin pages' own port: the players' site's next.
ADMIN_PORT = 4731
# The words an environment variable says "on" with (OPENDMT3_ADMIN_ON_SITE_PORT), in any case.
ON_WORDS = ("1", "true", "yes", "on")


def web_host(args):
    """The address the site listens on: --web-host, else the game's --host."""
    return getattr(args, "web_host", None) or args.host


def web_config(uvicorn, app, args):
    """The site's server settings. Behind a reverse proxy (--proxy) its forwarded headers are believed, from that
    address only: without it every visitor would seem to come from the proxy (one wrong password would hold back
    everyone's sign-ins) and an HTTPS visit would look like plain HTTP."""
    return uvicorn.Config(app, host=web_host(args), port=args.web_port, log_level="warning",
                          proxy_headers=bool(args.proxy), forwarded_allow_ips=args.proxy or "")


def admin_config(uvicorn, app, args):
    """The admin site's server settings: its own address and port (--admin-host, --admin-port), and the same proxy as
    the site's (./dmt3 expose --admin-public puts the admin site behind the same proxy, on a port of its own)."""
    return uvicorn.Config(app, host=args.admin_host, port=args.admin_port, log_level="warning",
                          proxy_headers=bool(args.proxy), forwarded_allow_ips=args.proxy or "")


def shown_host(host):
    """An address to listen on as an address to open on this PC: every address (0.0.0.0, ::) is on the loopback one
    too, the name the owner's first-run page asks for (web.common._local); an IPv6 address goes in brackets."""
    host = {"0.0.0.0": "127.0.0.1", "::": "::1"}.get(host, host)
    return "[%s]" % host if ":" in host else host


def admin_address(args):
    """The admin site's address on this PC (http://127.0.0.1:4731/), or None when the server has none (--admin-port
    0, or no site at all). In a container given the PC's side of the admin port (--admin-host-bind, --admin-host-port:
    compose's ADMIN_BIND and ADMIN_PORT), that side's: the listener's own port there is the container's, which no
    browser on the PC opens."""
    if not args.web_port or not args.admin_port:
        return None
    bind, port = getattr(args, "admin_host_bind", None), getattr(args, "admin_host_port", None)
    if sources.in_container() and (bind or port):
        return "http://%s:%d/" % (shown_host(bind or "127.0.0.1"), port or args.admin_port)
    return "http://%s:%d/" % (shown_host(args.admin_host), args.admin_port)


def admin_public(args):
    """The admin pages' public address behind the proxy (--admin-address: ./dmt3 expose --admin-public gives
    https://NAME:PORT/), ending in a slash, or None: the links and the redirects to the admin pages name it as it is
    (behind Caddy the request's own scheme is not the visitor's)."""
    address = (getattr(args, "admin_address", None) or "").strip()
    return (address.rstrip("/") + "/") if address and admin_address(args) else None


def loopback(host):
    """True for an address of this PC's loopback alone (127.x, ::1, localhost)."""
    return host.startswith("127.") or host in ("::1", "localhost")


def admin_open(args):
    """True when other PCs reach the admin site: outside a container, an --admin-host that is not this PC's loopback; in
    a container, where the server listens on its own addresses and only the PC's port mapping says who reaches it, the
    PC's side of it (--admin-host-bind, compose's ADMIN_BIND) when that is given and not a loopback address (none
    given: never taken as open, as before compose said it)."""
    if not admin_address(args):
        return False
    if sources.in_container():
        bind = getattr(args, "admin_host_bind", None)
        return bool(bind) and not loopback(bind)
    return not loopback(args.admin_host)


def admin_local_only(args):
    """True when only this PC reaches the admin site though the server cannot tell it from a visit's address: in a
    container (every visit comes from the gateway) whose PC side of the admin port is a loopback address (compose's
    ADMIN_BIND 127.0.0.1). Outside a container the address itself says so (web.common._local); none given in a
    container: not assumed."""
    bind = getattr(args, "admin_host_bind", None)
    return sources.in_container() and bool(admin_address(args)) and bool(bind) and loopback(bind)


# An archive's password, from the environment (never on a command line others can read): ./dmt3 asks for it.
PASSWORD_ENV = "OPENDMT3_ARCHIVE_PASSWORD"
# The refusals that are one plain line of their own (what was found and the one thing to do): no traceback is kept.
WORDED = (sources.SourceError, songlist.SongListError, errors.Worded)


def refusal(error):
    """A refused account or backup in the terminal's language: in Korean as the site says it (core/errors.py), else in
    the English the error writes."""
    return errors.say(error, "ko") if language.terminal() == "ko" else str(error)


def read_catalog(path, data):
    """--catalog: the song list, its jackets and the DJ cards read from a game folder, an archive holding one or a song
    list the launcher saved, into data, each part one plain line on the screen (a missing optional part says what
    still works). 0 once the song list is read, 2 when it cannot be: the reason as one line too, a traceback (for an
    error that is not one of the worded refusals) in the data folder's catalog.log, never on the screen. Run as root
    on a data folder someone else owns (./dmt3 catalog, for a game folder only root may read), root only reads: the
    data folder is written by its owner alone (catalog.read_as)."""
    password = os.environ.get(PASSWORD_ENV) or None
    writer = catalog.writer_for(data)
    # Its lines in the terminal's language (core/language.py): Korean on a system shown in Korean.
    said = language.terminal()
    try:
        if writer is None:
            report = sources.read(path, data, password=password)
        else:
            report = catalog.read_as(writer, data, lambda into: sources.read(path, into, password=password))
    except Exception as e:  # noqa: BLE001  (every reason a list cannot be read is said the same way)
        if isinstance(e, WORDED):
            print(tr("song list: not read. %s") % errors.say(e, said))
            return 2
        catalog.keep_trace(data, "the song list", e)
        print(tr("song list: not read (%s); details in %s") % (catalog.why(e, said),
                                                               os.path.join(data, catalog.LOG_FILE)))
        return 2
    for _, text in catalog.lines(report, said):
        print(text)
    if report["missing"]:
        print(tr("details in %s") % os.path.join(data, catalog.LOG_FILE))
    return 0


def save_song_list(path, out):
    """--catalog PATH --save FILE: the song list read from PATH (any form) into a song list at FILE, checked as a
    server takes it; the server's data folder is not touched. 0 when saved, 2 with the reason when not."""
    out = os.path.abspath(out)
    if os.path.isdir(out):
        # A folder named: the file goes in it under its usual name.
        out = os.path.join(out, songlist.NAME)
    password = os.environ.get(PASSWORD_ENV) or None
    # Saved as root into a folder someone else owns: root only reads, the file is written by that owner alone.
    writer = catalog.writer_for(os.path.dirname(out))
    # Its lines in the terminal's language (core/language.py).
    said = language.terminal()
    try:
        if writer is None:
            manifest, report = sources.save(path, out, password=password)
        else:
            manifest, report = catalog.save_as(writer, out, lambda made, work: sources.save(path, made,
                                                                                           password=password,
                                                                                           work=work))
    except Exception as e:  # noqa: BLE001  (said in one line, never a traceback on the screen)
        print(tr("song list: not saved. %s") % (errors.say(e, said) if isinstance(e, WORDED)
                                                else catalog.why(e, said)))
        return 2
    for _, text in catalog.lines(report, said):
        print(text)
    print(tr("saved %s (%d KB)") % (out, os.path.getsize(out) // 1024))
    return 0


def banner_rows(args, game_port):
    """The start banner's addresses: the players' (when the server was given one), this PC's own (the site's port on
    127.0.0.1, which a server on every address answers too), and the game's port. In a container whose site listens on
    its own 127.0.0.1 alone (behind Caddy, ./dmt3 expose) no address of the PC reaches it: that line is left out, and
    the players' address (Caddy's) is the one to open."""
    shown = {"0.0.0.0": "127.0.0.1", "::": "[::1]"}.get(web_host(args), web_host(args))
    # The site kept on the loopback address apart from the game's (--web-host 127.0.0.1): behind a proxy beside it.
    behind = bool(args.web_host) and (shown.startswith("127.") or shown in ("[::1]", "localhost"))
    # In a container that loopback is the container's own: the PC's 127.0.0.1 does not reach it.
    here = None if sources.in_container() and behind else "http://%s:%d/" % (shown, args.web_port)
    # The admin pages' own address on this PC, when the server has them on a port of their own. Not in a container:
    # there the server sees its own address and port only, never what the PC maps to them (ADMIN_PORT, ADMIN_BIND, or
    # Caddy's HTTPS port with ./dmt3 expose --admin-public); ./dmt3 up and status name the PC's.
    admin = None if sources.in_container() else admin_address(args)
    return banner.rows(args.site_address, here, game_port, admin=admin)


def on_terminate(callback):
    """`callback` run on the running loop when the system asks the process to end (SIGTERM); True when it will be,
    False where the loop takes no signal handler (Windows' loops; a loop outside the main thread)."""
    import signal
    try:
        asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, callback)
        return True
    except (NotImplementedError, RuntimeError, ValueError):
        return False


def off_terminate():
    """on_terminate's handler taken away: SIGTERM ends the process again as the system's default does."""
    import signal
    try:
        asyncio.get_running_loop().remove_signal_handler(signal.SIGTERM)
    except (NotImplementedError, RuntimeError, ValueError):
        pass


# How long a start waits for a database server that does not answer yet (one started beside it, a container still
# making its files or a name its network does not know yet), asked again every DATABASE_RETRY seconds and said once.
DATABASE_START_WAIT = 90.0
DATABASE_RETRY = 2.0


async def open_waiting(config, wait=DATABASE_START_WAIT, clock=None, sleep=None, stop=None, ask=None):
    """db.open_database of `config`, a database server that does not answer yet (errors.Gone: refused, unreachable,
    a name not known yet) asked again until `wait` seconds have passed, the wait said once in the log; then its own
    refusal, said in one line by main(). Anything else at once (a wrong password, a right missing). stop: the event
    the system's stop sets (serve's, at SIGTERM): it ends the wait at once, said in one line, and None comes back.
    ask: what is asked of it instead, given `config` (open_database: a look that changes nothing)."""
    import time
    clock = clock or time.monotonic
    sleep = sleep or asyncio.sleep
    deadline, said = clock() + wait, False
    while True:
        try:
            return ask(config) if ask else db.open_database(config, made_by=__version__)
        except db_errors.Gone as e:
            if config.kind == "sqlite" or clock() >= deadline:
                raise
            if not said:
                logging.getLogger("opendmt3.server").info("the database server at %s does not answer yet (%s): "
                                                          "waiting for it, %d s at most", config.shown(), e, wait)
                said = True
        if stop is None:
            # Nothing ends the wait but its own end (a loop that takes no signal: Windows').
            await sleep(DATABASE_RETRY)
            continue
        # Asleep until the next ask, or until the system asks the process to end (a first start beside its database's
        # container, stopped before the database came up: docker compose down, Ctrl+C at docker compose up).
        napping, stopping = asyncio.ensure_future(sleep(DATABASE_RETRY)), asyncio.ensure_future(stop.wait())
        try:
            await asyncio.wait([napping, stopping], return_when=asyncio.FIRST_COMPLETED)
        except asyncio.CancelledError:
            # Ctrl+C where the server runs in a terminal: it ends as before, saying what it waited for.
            logging.getLogger("opendmt3.server").info("stopping: interrupted while waiting for the database server "
                                                      "at %s", config.shown())
            raise
        finally:
            # The one still waiting goes too: nothing of the wait is left on the loop.
            napping.cancel()
            stopping.cancel()
        if stop.is_set():
            logging.getLogger("opendmt3.server").info("stopping: asked by the system (SIGTERM) while waiting for the "
                                                      "database server at %s", config.shown())
            return None


async def answers_for_the_move(data, settings, stop=None, wait=DATABASE_START_WAIT, sleep=None, clock=None):
    """Wait for the database server this start moves the SQLite file into (switch.moves; nothing to wait for without
    such a move), asked only whether it answers: the switch itself says any refusal, and why the data stayed when it
    never answered. False when the system asked the process to end meanwhile."""
    wanted = switch.moves(data, settings) if settings is not None else None
    if wanted is None:
        return True
    from opendmt3.server.db import copy as dbcopy
    try:
        # Only a look at what it holds: no table is made there before the switch's own checks.
        return await open_waiting(wanted, wait=wait, clock=clock, sleep=sleep, stop=stop, ask=dbcopy.holds) is not None
    except Exception:  # noqa: BLE001 - any refusal is the switch's to say, in its own words, and to keep for the page
        return True


async def serve(args, data, until=None, notes=(), runner=None, ready=None, settings=None):
    """The game server and the site on args' addresses, until they are cancelled (Ctrl+C), or until `until` (a
    coroutine function, when given) returns: the server's own command line for a PC of its own (standalone.py) stops
    it that way when asked to from another window. Either way the site finishes the requests it has, and the game
    server and the database are closed. Once the site answers, the banner (banner.py) says where it is, with `notes`
    under it (the caller's own lines). runner: who started the server, which the admin's Server tab asks to stop,
    restart or remove it (web/runner.py); without one, Docker Compose's in a container, else one it cannot tell.
    ready: called once, when every listener of this run listens (the game's, the site's and the admin pages'): a site
    that answers alone is no server that runs, since a listener after it may still fail to listen and end it."""
    # The folder the Download page hands the installer out from, there to put the file in.
    os.makedirs(os.path.join(data, "downloads"), exist_ok=True)
    # The system's stop (SIGTERM: docker stop, Kubernetes ending a pod, a service manager), taken from the start on:
    # while the start waits for a database server it ends the wait (open_waiting), once the run is up it is the admin
    # page's clean stop (below). Without a handler a container's first process ignored it and was killed 10 s
    # (Docker) or 30 s (Kubernetes) later, nothing closed. In before the sites start listening, whose library keeps
    # the handler it finds.
    terminated = asyncio.Event()
    handled = on_terminate(terminated.set)
    # The services this process runs: every one (all, the default), or one of a split.
    role = getattr(args, "role", None) or "all"
    runs_game, runs_site, runs_admin = (role in ("all", "game"), role in ("all", "site"), role in ("all", "admin"))
    # A start that moves the data into a database server started beside it waits for that server as the first start on
    # one does, so one `docker compose up` with the database's service added moves the data (a split's service too, when
    # its settings name another server than the last run's).
    if not await answers_for_the_move(data, settings, stop=terminated if handled else None):
        off_terminate()
        return
    if role == "all":
        # The database this start opens: a start whose settings change it first makes the final copy of the SQLite
        # file into the new one, before anything is served (switch.py), or stays on the file and says why.
        opened, switched = open_database_for(data, settings)
    else:
        # A split's service opens the database server its settings name, and moves no data into it (split_refusal
        # refused a folder whose data is still in its SQLite file): three services would each copy it.
        opened, switched = split_database(data, settings)
    if switched:
        notes = list(notes) + [switched]
    # The database this run serves from (db.open_database): SQLite's file as before, or a server's, made or brought
    # up to this version now, whose pools lend the game server, the site and the operations port their connections.
    database = await open_waiting(opened, stop=terminated if handled else None)
    if database is None:
        # Asked to end while the start waited for its database server (said in the log): nothing opened, nothing to
        # close; the handler goes with the run.
        off_terminate()
        return
    # The cache the services share (services/cache.py), none by default: first asked by its keeper, below.
    shared = shared_cache.start(settings, lambda: database.connect("site")) if settings is not None else None
    connection = database.connect("game")
    switch.record(data, opened)
    game, held, tasks = None, None, []
    if shared is not None:
        # The cache asked now and every few seconds, whatever this service's pages ask of it and off the start's path (a
        # cache away never holds a start up), so its lamp and its gauge say how the cache is now (a game service's pages
        # never ask it).
        tasks.append(asyncio.ensure_future(shared_cache.keep(shared)))
    # A split service's presence keeper (None in one process): let finish at a stop, its row taken away.
    keeper = None
    if runs_game:
        # The results a cabinet sends while the database cannot take them, kept on this PC until it can
        # (services/spool).
        held = spool.Spool(spool.path_for(data))
        game = await GameServer(args.host, args.port, accounts=accounts.Accounts(connection),
                                records=records.Records(connection), activity=activity.Activity(connection),
                                webhook=notify.Webhook(args.webhook, data) if args.webhook else None,
                                data=data, spool=held).start()
    if runs_admin:
        # One backup a day, the week's kept (backups.py); checked hourly while the server runs: the admin service's
        # alone in a split (it owns the backups).
        tasks.append(asyncio.ensure_future(backups.keep_daily(database, data)))
    operations, measure = await start_ops(args, data, game, settings, database, role=role)
    # A split's service keeps its row of presence while it runs (services/presence.py): what the others show of it.
    leaving = asyncio.Event()
    site = None
    web = None
    # The admin site's own server beside the site's (None without one), each a task of its own.
    servers = []
    # The banner's task: it ends once it has printed, so it is never one of the tasks whose end ends the server.
    announcing = None
    if args.web_port and (runs_site or runs_admin):
        # The site needs its own libraries; the game server alone does not.
        import uvicorn
        from opendmt3.server.web.app import Site, create_admin_app, create_app
        # The game folder only when it is there: an empty mount point offers no button.
        game_folder = args.game if args.game and os.path.isdir(args.game) else None
        # Where the admin pages are: a site of their own on --admin-port (the site's port answers
        # their old addresses), and on the site's port too with --admin-on-site-port.
        admin = admin_address(args)
        site = Site(data, game_server=game, game_port=game.port if game is not None else args.port,
                    game_folder=game_folder,
                    address=args.site_address, runner=runner, admin_address=admin,
                    admin_on_site_port=args.admin_on_site_port, admin_open=admin_open(args),
                    site_port=args.web_port, admin_local_only=admin_local_only(args), admin_public=admin_public(args),
                    settings=settings, database=database)
        # The operations listener, for the Server tab's lamps and its metrics' last read (None: none this run).
        site.ops = operations
        # The cache, for the Server tab's Data tile (None without one).
        site.shared_cache = shared
        # The site's lists shared through it, in a split (web/cache.py: one process keeps its own): a list made in a
        # state read in that state by another process of the site, or by the site started again.
        site.lists.shared = shared
        if role != "all":
            # One service of a split: the game read from its rows, the launchers and the change count shared.
            site.split(role)
            # Its threads now (the admin service's: the machine's points, the providers' standing check), where one
            # process starts them at its first request: the admin pages may have none for days.
            site.wake()
        # An address to open on this PC: a server on every address (0.0.0.0, ::) is on the loopback one too,
        # the name the owner's first-run page asks for (web.common._local).
        shown = {"0.0.0.0": "127.0.0.1", "::": "[::1]"}.get(web_host(args), web_host(args))
        if runs_site:
            config = web_config(uvicorn, create_app(site), args)
            web = uvicorn.Server(config)
            web_task = asyncio.ensure_future(web.serve())
            tasks.append(web_task)
            servers.append((web, web_task))
            logging.getLogger("opendmt3.server").info("site on http://%s:%d/", shown, args.web_port)
        admin_web = None
        if admin and runs_admin:
            # The admin site: the same Site (one database, one signer, one game server), its own app and listener.
            admin_web = uvicorn.Server(admin_config(uvicorn, create_admin_app(site), args))
            admin_task = asyncio.ensure_future(admin_web.serve())
            tasks.append(admin_task)
            servers.append((admin_web, admin_task))
            logging.getLogger("opendmt3.server").info("admin pages on %s", admin)

        async def announce():
            # Once uvicorn listens (and the admin site's too): the addresses then work.
            while any(not server.started for server, _ in servers):
                await asyncio.sleep(0.05)
            if ready is not None:
                # Every listener listens: the one who started the server may now say that it runs.
                ready()
            said = list(notes)
            if role != "all":
                said.insert(0, "This process runs the %s service of a split (--role %s)." % (role, role))

            def count():
                return connection.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
            # On the game server's database thread, where its connection is used (a server database's connection is
            # one thread's at a time; this loop's own wait would hold the cabinets' answers behind the database too);
            # a service without the game server on a worker thread of its own.
            first = (await game.database(count) if game is not None
                     else await asyncio.get_running_loop().run_in_executor(None, count)) == 0
            if first and not sources.in_container():
                # The first-run page answers a visit from this PC itself (in a container no visit is one): the admin
                # site's when the server has one, else the site's.
                said.insert(0, tr("First start: open %s on this PC to make the owner's account.")
                            % (admin or "http://%s:%d/" % (shown, args.web_port)))
            banner.show(__version__, banner_rows(args, game.port if game is not None else args.port), said)
        announcing = asyncio.ensure_future(announce())
    elif ready is not None:
        # No site: the game server's listener, started above, is the run's only one.
        ready()
    if role != "all":
        # Its row of presence: the game's links and messages, the site's unsigned launchers, whether it listens.
        if runs_game:
            facts, listens = (lambda: presence.facts_of(role, game=game)), game.listening
        elif runs_site:
            facts, listens = (lambda: presence.facts_of(role, launchers=site.launchers)), (lambda: bool(web.started))
        else:
            facts = lambda: presence.facts_of(role)  # noqa: E731 (the admin service shows nothing of its own)
            listens = (lambda: any(server.started for server, _ in servers))
        keeper = asyncio.ensure_future(presence.keep(database, role, facts, listens, leaving))
        tasks.append(keeper)
    try:
        # The system's stop (taken at the start, above) is the admin page's clean stop: the sites' answers finished,
        # the game's links and the database closed, a split service's row of presence taken away. Without it the
        # site's library stopped the site alone.
        # What stops the run: the admin page's stop (until), and the system's where the loop takes its signal.
        asked = ([asyncio.ensure_future(until())] if until is not None else []) + (
            [asyncio.ensure_future(terminated.wait())] if handled else [])
        if not asked:
            # Nothing but Ctrl+C stops it (a container's run on a loop without signals): its tasks' end is the run's.
            await asyncio.gather(*tasks)
        else:
            pending = set(tasks)
            while True:
                done, pending = await asyncio.wait(pending | set(asked), return_when=asyncio.FIRST_COMPLETED)
                pending -= set(asked)
                if until is not None or any(a in done for a in asked) or not pending:
                    break
                # In a container only the system stops the run: a task ended by its error (a listener that could not
                # start) ends the run with it, as before; one that just ended leaves the others running.
                for task in done:
                    if not task.cancelled() and task.exception() is not None:
                        raise task.exception()
            if terminated.is_set():
                logging.getLogger("opendmt3.server").info("stopping: asked by the system (SIGTERM)")
            if servers:
                # The sites' own way to stop (the players' and the admin's): each answers what it has started, then
                # its task ends.
                for server, _ in servers:
                    server.should_exit = True
                await asyncio.wait([task for _, task in servers], timeout=10)
            if keeper is not None:
                # The row of presence taken away while the database is open (the keeper's own last step), so the
                # other services' lamps go out at once rather than when the row ages; cancelled past a short wait.
                leaving.set()
                await asyncio.wait([keeper], timeout=presence.READ_SECONDS * 2)
            for task in tasks + asked:
                task.cancel()
            # Each cancelled task is let finish its cancellation before the database closes under it.
            await asyncio.gather(*tasks, *asked, return_exceptions=True)
    finally:
        # The loop's handler goes with the run (none to take where the loop took none): SIGTERM ends the process as
        # the system's default does again, before a restart in this process puts its own.
        off_terminate()
        # Its row of presence taken away when the keeper still runs (a stop the until path asked for), and the
        # process's own count of changes again for a start after this one in the same process (a restart, a test).
        leaving.set()
        if role != "all":
            records.share(False)
        if announcing is not None and not announcing.done():
            # Stopped before the site came up: nothing to say.
            announcing.cancel()
        if operations is not None:
            await operations.close()
        metrics.REGISTRY.forget(measure)
        if game is not None:
            await game.close()
        connection.close()
        if held is not None:
            held.close()
        if shared is not None:
            shared.close()
        # The pools' connections (none for SQLite's file).
        database.close()


def count_command(data, settings):
    """--count-accounts: the accounts of the database the server serves from, printed (0 for a data folder whose
    SQLite file is not made yet: none is made by asking, and the file is read as it is, never brought up to this
    version by a count; a database server is opened as a start opens it); 2 with the refusal in one line."""
    import sqlite3
    try:
        wanted = settings_mod.database_config(settings)
        last = switch.in_use(data)
        if wanted.kind != "sqlite" and (last is None or last["kind"] != "sqlite"):
            # A database server the server serves from (or will at its first start): asked as a start opens it.
            database = database_now(data, settings)
            try:
                connection = database.connect("site")
                try:
                    print(connection.execute("SELECT COUNT(*) FROM accounts").fetchone()[0])
                finally:
                    connection.close()
            finally:
                database.close()
            return 0
        # SQLite: the settings' file, or the data folder's while a switch waits for the next start. Another database
        # than the one served from is refused as every command refuses it (database_now).
        if last is not None and last["kind"] != "sqlite":
            database_now(data, settings)
        path = wanted.path if wanted.kind == "sqlite" else switch.sqlite_file(data)
    except (DatabaseConfigError, db_errors.Error) as e:
        print(tr("refused: %s") % e, file=sys.stderr)
        return 2
    count = 0
    if os.path.isfile(path):
        probe = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
        try:
            count = probe.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
        except sqlite3.OperationalError:
            # A file made before its tables (a start cut short): no account in it.
            count = 0
        finally:
            probe.close()
    print(count)
    return 0


# The prefix a check's key is written under: openDMT3's own (an ACL user's rights cover it), no database's.
CHECK_PREFIX = "opendmt3:check:"


def cache_check_command(settings, url, check=None):
    """--cache-check [URL]: the cache at URL (its password the settings' secret, OPENDMT3_CACHE_PASSWORD), or the one
    the settings name, checked as the Server tab's sheet checks one (services/cache.check), a line a check in the
    sheet's words in the terminal's language (English in a container, as ./dmt3 cache reads them): each passed, the
    first refused with its words and its one next step (an ACL user's command to give it the rights under it), the rest
    not tried. 0 when every check passed, 1 at a refusal (said again in one line on stderr, after "refused:"), 2 when no
    cache is named or its address names none. check: the tests'."""
    from opendmt3.server import trust
    from opendmt3.server.services import cache
    from opendmt3.server.web import strings
    w = strings.words(language.terminal())
    check = check or cache.check
    try:
        if url:
            # An address given: its password the deployment's secret, its TLS checked against the trusted authorities.
            config = cache.parse(url, password=settings.get("cache.password"),
                                 cadata=trust.bundle(settings.data, settings))
        else:
            config = cache.config_of(settings)
    except cache.CacheError as e:
        # An address that names no cache: in the sheet's words.
        print(tr("refused: %s") % w("cache.refusal." + (e.code or "other"), why=str(e)), file=sys.stderr)
        return 2
    except trust.TrustError as e:
        print(tr("refused: %s") % e, file=sys.stderr)
        return 2
    if config is None:
        print(tr("refused: no cache is set (OPENDMT3_CACHE, or the admin's Server tab names one)"), file=sys.stderr)
        return 2
    print(tr("Checking the cache at %s") % (config.shown(note=False) +
                                            (w("settings.cache.password_set") if config.password else "")))
    found = check(config, CHECK_PREFIX)
    done = {row["key"]: row for row in found["rows"]}
    refused = None
    for key in cache.CHECKS:
        name, row = w("cache.check." + key), done.get(key)
        if refused is not None or row is None:
            # After a refusal the rest wait for it, as the sheet shows them.
            print("  --    %s: %s" % (name, w("cache.check.not_tried").lower()))
        elif row["ok"]:
            # Passed: its name, the release that answered with it.
            print("  ok    %s%s" % (name, ": " + w("cache.check.ok.version", server="Valkey" if found.get("name") ==
                                                   "valkey" else "Redis", version=found.get("version") or "")
                                    if key == "version" else ""))
        else:
            refused = "%s: %s" % (name, w("cache.refusal." + (row["code"] or "other"),
                                          **dict({"why": ""}, **row["values"])))
            print("  FAIL  %s" % refused)
            if row.get("command"):
                # The ACL command whole on its own line, to be copied as it is.
                print("        %s: %s" % (w("cache.command"), row["command"]))
    if refused is not None:
        print(tr("refused: %s") % refused, file=sys.stderr)
        return 1
    print(tr("The cache passed every check."))
    return 0


def switch_command(data, settings, wait=None, clock=None, sleep=None):
    """--switch-only: the switch the next start makes (switch.at_start: a backup of the SQLite file, its rows copied
    into the database server the settings name and counted on both sides), made now and said; nothing served. A
    database server that does not answer yet is waited for first, `wait` seconds at most, as a start waits for it
    (open_waiting), so the switch is tried once: one backup, whatever the wait. A server that still serves from the
    SQLite file is refused: what it kept after the copy would be in neither place. 0 when the data is in that database
    server now (moved, or there already, or no data to move), 2 with the reason in one line when it is not: the data
    folder then serves from its SQLite file as before. The database is signed in to where nothing is to move too: an
    account or a password it refuses is said here, before services start on it in vain."""
    from opendmt3.server.db import copy as dbcopy, servers
    wait = DATABASE_START_WAIT if wait is None else wait
    try:
        wanted = settings_mod.database_config(settings)
    except DatabaseConfigError as e:
        print(tr("refused: %s") % e, file=sys.stderr)
        return 2
    if wanted.kind == "sqlite":
        print(tr("refused: the settings name no database server to move the data into (--database URL or "
                 "OPENDMT3_DATABASE)"), file=sys.stderr)
        return 2
    last = switch.in_use(data)
    there = last is not None and switch.same(last, wanted)
    try:
        # Only a look at what it holds: nothing is made there before the switch's own checks.
        asyncio.run(open_waiting(wanted, wait=wait, clock=clock, sleep=sleep, ask=dbcopy.holds))
    except db_errors.Gone:
        # Never answered within the wait: the one next step in plain words, not the driver's.
        print(tr("refused: the database server at %s did not answer within %d s: check that it runs and that this "
                 "server reaches its address") % (switch._url(wanted), wait), file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001 - any other refusal is the switch's to say, in its own words
        # Not there yet, for a new server: its first start makes it (db.open_database).
        first = last is None and str(getattr(e, "code", None)) in servers.MISSING
        if (last is None or there) and isinstance(e, db_errors.Error) and not first:
            if str(e.code) in servers.DENIED:
                # The account refused the database it names: with the one command that lets it in, as a start says it.
                e = servers.Database(wanted, db.dialect_for(wanted.kind)).no_access()
            print(tr("refused: %s") % refusal(e), file=sys.stderr)
            return 2
    if there:
        print(tr("the data is in %s already: nothing to move") % switch._url(wanted))
        return 0
    if last is None:
        # A data folder no start has served from: its first start makes the tables there.
        print(tr("no data here yet: nothing to move into %s") % switch._url(wanted))
        return 0
    if last["kind"] == "sqlite" and switch.file_in_use(last["address"]):
        print(tr("refused: a server still serves from %s: stop it, then move the data") % last["address"],
              file=sys.stderr)
        return 2
    try:
        opened, words = switch.at_start(data, settings)
    except (switch.SwitchError, db_errors.Error) as e:
        print(tr("refused: %s") % refusal(e), file=sys.stderr)
        return 2
    if opened.kind != wanted.kind:
        missed = switch.failed(data) or {}
        print(tr("refused: not moved to %s: %s") % (switch._url(wanted), missed.get("why") or words), file=sys.stderr)
        return 2
    # Where it serves from now, also where the owner moved the data there themselves (switch.moved_elsewhere).
    switch.record(data, wanted)
    if words is None:
        # Neither holds any: a first start on a database named by mistake, the right one named now.
        print(tr("no data here yet: nothing to move into %s") % switch._url(wanted))
        return 0
    # The address as a command takes it (shown()'s note on the password is the page's).
    print(words.replace(switch._address(wanted), switch._url(wanted)))
    return 0


def database_command(args, data, settings):
    """--copy-database URL [--replace] and --database-state: the Server tab's Copy (its dry run, the same counts and
    words) and the switch's state, printed; 0, or 2 with the refusal in one line."""
    from opendmt3.server.db import config as dbconfig
    from opendmt3.server.web import strings
    # The site's words it borrows in the terminal's language, as its own lines are (tr).
    w = strings.words(language.terminal())
    if args.database_state:
        found = switch.state(data, settings)
        last = found["in_use"]
        print(tr("serves from: %s") % ("%s %s" % (last["kind"], last["address"]) if last else tr("nothing yet")))
        print(tr("next start:  %s %s") % (found["next"]["kind"] or "", found["next"]["address"]))
        print(tr("switches:    %s") % (tr("yes, copying the data first") if found["switches"] else tr("no")))
        if found["failed"]:
            print(w("settings.switch_failed", to=found["failed"]["to"], why=found["failed"]["why"]))
        if found["replace_for"]:
            print(tr("replace allowed for: %s") % found["replace_for"])
        return 0
    try:
        target = dbconfig.parse(args.copy_database, password=os.environ.get("OPENDMT3_DB_PASSWORD"))
        if not os.path.isfile(switch.sqlite_file(data)):
            raise dbconfig.ConfigError(tr("there is no database in %s to copy") % data)
        result = switch.try_copy(data, target, replace=args.replace)
    except Exception as e:  # noqa: BLE001 - every refusal is said in one line, as the page's job says it
        held = getattr(e, "held", None)
        print(tr("refused: %s") % refusal(e), file=sys.stderr)
        if held:
            for name, rows in held.items():
                if rows:
                    print(tr("  %-24s %10s rows there") % (name, "{:,}".format(rows)), file=sys.stderr)
        return 2
    print(w("job.done.copy_database", rows=result["rows"], target=target.shown()))
    print("  %-24s %10s %10s" % (w("settings.copy.table"), w("settings.copy.rows_from"), w("settings.copy.rows_to")))
    for table in result["tables"]:
        print("  %-24s %10s %10s" % (table["name"], "{:,}".format(table["source"]), "{:,}".format(table["target"])))
    print(tr("backed up as %s") % result["backup"])
    if args.replace:
        print(tr("the switch may replace what %s holds") % target.shown())
    return 0


def trust_command(args, data, settings):
    """--trust, --trust-add FILE and --trust-remove FINGERPRINT: the Server tab's trusted authorities, printed, added
    and removed in the same words; 0, or 2 with the refusal in one line."""
    from opendmt3.server.web import strings
    # The site's words it borrows in the terminal's language, as its own lines are (tr).
    w = strings.words(language.terminal())
    try:
        if args.trust_add:
            if args.trust_add == "-":
                text = sys.stdin.read(trust.MOST_BYTES + 1)
            else:
                with open(args.trust_add, encoding="utf-8", errors="replace") as f:
                    text = f.read(trust.MOST_BYTES + 1)
            added = trust.add(data, text)
            print(w("trust.added", subjects=", ".join(a["subject"] for a in added)))
            for each in added:
                print("  %s  %s" % (each["fingerprint"], w("trust.until", day=trust._day(each["not_after"]))))
                if not each.get("serial_ok", True):
                    # A serial number outside RFC 5280: taken, with the next step (as the page says it).
                    print("  " + w("trust.serial", serial=each.get("serial")))
            return 0
        if args.trust_remove:
            gone = trust.remove(data, args.trust_remove, settings)
            print(w("trust.removed", subject=gone.get("subject", gone.get("fingerprint", ""))))
            return 0
    except OSError as e:
        print(tr("refused: %s cannot be read (%s)") % (args.trust_add, e.strerror), file=sys.stderr)
        return 2
    except trust.TrustError as e:
        print(tr("refused: %s") % refusal(e), file=sys.stderr)
        return 2
    found = trust.authorities(data, settings)
    if not found:
        print(w("settings.trust.none"))
    for each in found:
        if each.get("error"):
            print("%s  %s" % (each.get("fingerprint", ""), w("trust.unreadable", why=each["error"])))
            continue
        where = w("settings.set_by", by=each["by"]) if each["source"] == "deployment" else tr("added here")
        # Its state in the terminal's words (the English is the state's own name, as the API gives it).
        state = {"ok": tr("ok"), "expired": tr("expired"), "not_yet": tr("not_yet")}.get(each["state"], each["state"])
        print("%s  %s, %s, %s (%s)" % (each["fingerprint"], each["subject"], w(
            {"expired": "trust.expired_on", "not_yet": "trust.not_yet"}.get(each["state"], "trust.until"),
            day=trust._day(each["not_after"] if each["state"] != "not_yet" else each["not_before"])),
            tr("%d days left") % each["days_left"] if each["state"] == "soon" else state, where))
        if not each.get("serial_ok", True):
            print("  " + w("trust.serial", serial=each.get("serial")))
    for each in trust.own_authorities(settings):
        # Whose: the connection's name before its part when its reader gives one ("own (PostgreSQL database)").
        whose = " ".join(part for part in (each.get("label"), each["what"]) if part)
        print(tr("own (%s): %s  %s") % (whose, each["path"], each.get("subject") or each.get("error", "")))
    return 0


# What a start writes in the data folder beside new files of its own: the database's file and SQLite's journals beside
# it, and the folders it fills. Each one there is checked with the folder (one left owned by another user, after a run
# as root or from another image, refuses the first write in it).
WRITTEN = ("openDMT3.sqlite", "openDMT3.sqlite-wal", "openDMT3.sqlite-shm", "openDMT3.sqlite-journal", "downloads",
           "backups", "logs", "certs", "updates")


def unwritable(data):
    """Why this run may not write its data folder (made first when it is not there), in one line with the one next
    step, or None: the folder itself, then each file and folder of WRITTEN that is there."""
    import tempfile

    def refused(where, error):
        return unwritable_words(data, where, error.strerror or str(error))
    try:
        os.makedirs(data, exist_ok=True)
    except OSError as e:
        return refused(data, e)
    for path in [data] + [os.path.join(data, name) for name in WRITTEN]:
        try:
            if os.path.isdir(path):
                # A file made in it and gone at once: what any write there needs (os.access says yes to root alone).
                with tempfile.TemporaryFile(dir=path):
                    pass
            elif os.path.isfile(path):
                # Opened to add to it, nothing written: a database file another user owns opens read only, and its
                # first write would fail half way through the start.
                os.close(os.open(path, os.O_WRONLY | os.O_APPEND))
        except OSError as e:
            return refused(path, e)
    return None


def unwritable_words(data, where, why):
    """A part of the data folder this run may not write (`where`, the folder or something in it), in words with the
    one next step: in a container, the host's folder given to the user the server runs as (its numbers, for chown);
    elsewhere, the folder given to this user, or another folder named with --data."""
    what = (tr("the data folder %s") % data if os.path.abspath(where) == os.path.abspath(data)
            else tr("%s in the data folder %s") % (os.path.relpath(where, data), data))
    if hasattr(os, "getuid") and sources.in_container():
        ids = "%d:%d" % (os.getuid(), os.getgid())
        return (tr("%s cannot be written (%s): the server runs as the user %s in its container; on the host, give it "
                   "the folder mounted at %s: chown -R %s FOLDER") % (what, why, ids, data, ids))
    import getpass
    try:
        user = getpass.getuser()
    except Exception:  # noqa: BLE001  (a user with no name on this system: its number says it)
        user = "uid %d" % os.getuid() if hasattr(os, "getuid") else tr("this user")
    return (tr("%s cannot be written (%s): give it to %s, the user this server runs as, or start the server with "
               "--data naming a folder that user may write") % (what, why, user))


def database_now(data, settings, wait=0.0):
    """The database the server serves from now, opened (db.open_database), for a command that acts on it: the server's
    the settings name when the last start served from it, or on a data folder no start has served from yet (it opens
    what they name); else the data folder's SQLite file (a switch to the settings' database waits for the next start,
    which copies the file over). wait: seconds a server that does not answer yet is asked again, as a start asks
    (open_waiting); none by default (a command run by hand says at once that the server does not answer)."""
    wanted = settings_mod.database_config(settings)
    last = switch.in_use(data)
    if last is not None and last["kind"] != "sqlite" and not switch.same(last, wanted):
        # The server serves from a database server and this command names another. One that holds openDMT3's data is
        # the one the next start serves from (switch.moved_elsewhere: its address changed, the data moved there). None
        # there, or SQLite (a command given no database: a compose file run without the one that names it): what it
        # made or read would be nowhere the server looks, so it is refused, saying how to name the server's.
        from opendmt3.server.db import copy as dbcopy
        if wanted.kind != "sqlite" and asyncio.run(open_waiting(wanted, wait=wait, ask=dbcopy.holds))["rows"]:
            return asyncio.run(open_waiting(wanted, wait=wait))
        raise DatabaseConfigError(
            "this data folder's server serves from %s (its last start), and this command names %s: give the command "
            "the server's database (the same environment; with Docker Compose, the same -f files as the services)"
            % (switch.bare(last["address"]), "SQLite" if wanted.kind == "sqlite" else switch._url(wanted)))
    if wanted.kind == "sqlite":
        return db.SQLiteDatabase(wanted.path)
    if last is None or last["kind"] != "sqlite":
        # The start's own wait, run here on a loop of its own: a command runs before any loop of the server's.
        return asyncio.run(open_waiting(wanted, wait=wait))
    return db.SQLiteDatabase(switch.sqlite_file(data))


def split_database(data, settings):
    """(the database a split's service opens, the start's words about it or None): the database server its settings
    name, kept for the Server tab as a switch's start keeps what it opened. No move is made (split_refusal), but another
    server than the last run's is told as one process tells it (switch.moved_elsewhere): one that holds the data is
    served from, and one with none refused, not started on as a new server."""
    opened, said = settings_mod.database_config(settings), None
    last = switch.in_use(data)
    if last is not None and last["kind"] != "sqlite" and not switch.same(last, opened):
        said = switch.moved_elsewhere(last, opened)
    settings.opened = opened
    return opened, said


def split_refusal(role, data, settings):
    """Why this process cannot run as the `role` service of a split, in one line with its next step, or None (--role
    all, or a split on a database server with no data left in the data folder's SQLite file). A split runs on a
    database server alone (SQLite's file is one process's), and moves no data into it: three services starting at once
    would each copy the file."""
    if role == "all":
        return None
    try:
        wanted = settings_mod.database_config(settings)
    except DatabaseConfigError as e:
        return str(e)
    if wanted.kind == "sqlite":
        return ("--role %s runs one of the server's services apart from the others, which needs a database server "
                "they all reach (PostgreSQL, MySQL or MariaDB): SQLite's file is one process's. Run without --role, "
                "or name the database server (--database URL or OPENDMT3_DATABASE)" % role)
    last = switch.in_use(data)
    if last is not None and last["kind"] == "sqlite" and os.path.isfile(switch.sqlite_file(data)):
        from opendmt3.server.db import config as dbconfig, copy as dbcopy
        rows = dbcopy.holds(dbconfig.Config("sqlite", path=switch.sqlite_file(data)))["rows"]
        if rows:
            return ("this data folder's data (%d rows) is still in its SQLite file: start the server once without "
                    "--role with the database server named, which moves the data into it at the start, then start the "
                    "services apart" % rows)
    return None


def open_database_for(data, settings):
    """(the db.config.Config this start opens, the start's words about a switch or None). Without the run's settings
    (a test's serve()), the data folder's SQLite file."""
    from opendmt3.server.db import config as dbconfig
    if settings is None:
        return dbconfig.Config("sqlite", path=switch.sqlite_file(data)), None
    opened, said = switch.at_start(data, settings)
    # What the run opened, for the Server tab (it differs from the settings when the switch did not happen).
    settings.opened = opened
    return opened, said



def ready_check(database, game):
    """The readiness of this run (ops.Ops's ready): None when the database answers at the schema's version and the
    game's port listens, else why not, in words. Run on a worker thread: SQLite's file by a short read-only connection
    of its own, a server's by a connection of the site's pool."""
    import sqlite3
    if database.kind == "sqlite":
        try:
            probe = sqlite3.connect("file:%s?mode=ro" % database.path, uri=True, timeout=1)
            try:
                version = probe.execute("PRAGMA user_version").fetchone()[0]
            finally:
                probe.close()
        except sqlite3.Error as e:
            return "the database does not answer: %s" % e
    else:
        from opendmt3.server.db import upgrade
        try:
            probe = database.connect("site")
            try:
                version = upgrade.version_of(probe, database.dialect.name)
            finally:
                probe.close()
        except Exception as e:  # noqa: BLE001 - any failure is the database not answering, said in words
            return "the database does not answer: %s" % e
    if version != db.VERSION:
        return "the database is at version %d, this server's is %d" % (version, db.VERSION)
    if game is not None and not game.listening():
        return "the game's port does not listen"
    return None


def game_gauges(game):
    """A collector of the game server's state now: its links, the addresses they come from (a cabinet each), and
    the writes waiting for its database thread."""
    links = metrics.REGISTRY.gauge("opendmt3_game_links", "The game's links open now.")
    cabinets = metrics.REGISTRY.gauge("opendmt3_cabinets_linked", "The addresses with a game link open now.")
    queue = metrics.REGISTRY.gauge("opendmt3_db_thread_queue", "The game's database work waiting for its thread.")

    def collect():
        live = game.live_counts()
        links.set(live["links"])
        cabinets.set(live["addresses"])
        queue.set(live["waiting"])
    return collect


async def start_ops(args, data, game, settings, database=None, role="all"):
    """The operations listener of this run (ops.Ops, or None with --ops-port 0 or a port another program holds: said
    once, and the server runs without it) and the game's collector (none without the game server), added to the
    registry."""
    # The kind of database this run serves from and the service it is, for the dashboards' panels.
    metrics.build_info(__version__, role, database.kind if database is not None else "sqlite")
    measure = metrics.REGISTRY.collect(game_gauges(game)) if game is not None else None
    if not getattr(args, "ops_port", 0):
        return None, measure
    # A port this run's other listeners have (an owner's site or game moved onto it): they keep it, and the
    # operations listener stays off, said once.
    taken = {args.port, args.web_port, args.admin_port, getattr(args, "admin_host_port", None)} - {None, 0}
    if args.ops_port in taken:
        logging.getLogger("opendmt3.server").warning("the operations port %d is one of this server's own: no health "
                                                     "checks or metrics there (--ops-port)", args.ops_port)
        return None, measure
    token = settings.get("metrics.token") if settings is not None else os.environ.get("OPENDMT3_METRICS_TOKEN")
    listener = ops.Ops(args.ops_host, args.ops_port,
                       ready=lambda: ready_check(database if database is not None
                                                 else db.SQLiteDatabase(os.path.join(data, "openDMT3.sqlite")), game),
                       metrics_on=bool(args.metrics), token=token or None)
    try:
        await listener.start()
    except OSError as e:
        logging.getLogger("opendmt3.server").warning("the operations port %s:%d is not open (%s): no health checks or "
                                                     "metrics there", args.ops_host, args.ops_port, e.strerror or e)
        return None, measure
    logging.getLogger("opendmt3.server").info("operations on http://%s:%d/ (metrics %s)", shown_host(args.ops_host),
                                              listener.port, "on" if args.metrics else "off")
    return listener, measure


def parser():
    """The server's command line (standalone.py reads a run's settings with it too)."""
    p = argparse.ArgumentParser(prog="opendmt3.server", description="The openDMT3 server: game and site.")
    p.add_argument("--data", default=os.environ.get("OPENDMT3_DATA", "data"), help="folder for the database and files")
    p.add_argument("--host", default="127.0.0.1", help="address to listen on (0.0.0.0 for other PCs)")
    # Both ports from the environment too (compose.yaml gives them, ./dmt3 ports chose them), else the usual ones.
    p.add_argument("--port", type=int, default=int(os.environ.get("OPENDMT3_GAME_PORT") or DEFAULT_PORT),
                   help="the game's port (or OPENDMT3_GAME_PORT)")
    p.add_argument("--web-host", metavar="ADDRESS",
                   help="the site's address to listen on, when not --host's (127.0.0.1 behind a reverse proxy on "
                        "this PC)")
    p.add_argument("--web-port", type=int, default=int(os.environ.get("OPENDMT3_WEB_PORT") or WEB_PORT),
                   help="the site's port, for the players' site and the API (0: no site, and no admin pages; or "
                        "OPENDMT3_WEB_PORT)")
    # The admin pages, a site of their own: on this PC alone unless the owner opens them.
    p.add_argument("--admin-port", type=int, default=int(os.environ.get("OPENDMT3_ADMIN_PORT") or ADMIN_PORT),
                   help="the admin pages' own port (0: none; or OPENDMT3_ADMIN_PORT)")
    p.add_argument("--admin-host", metavar="ADDRESS", default=os.environ.get("OPENDMT3_ADMIN_HOST") or "127.0.0.1",
                   help="the address the admin pages listen on: 127.0.0.1, this PC alone (the usual), or 0.0.0.0 for "
                        "the other PCs too (or OPENDMT3_ADMIN_HOST)")
    p.add_argument("--admin-on-site-port", action="store_true",
                   default=(os.environ.get("OPENDMT3_ADMIN_ON_SITE_PORT") or "").strip().lower() in ON_WORDS,
                   help="the site's port serves the admin pages too, at /admin/ (one port for everything; or "
                        "OPENDMT3_ADMIN_ON_SITE_PORT=1)")
    # In a container the server sees only its own addresses and port, and every visit comes from Docker's gateway:
    # compose tells it the PC's side of the admin port, which says who reaches the admin pages and where (none of
    # these outside compose: the listener's own address and port say it there).
    p.add_argument("--admin-host-bind", metavar="ADDRESS", default=os.environ.get("OPENDMT3_ADMIN_HOST_BIND") or None,
                   help="in a container, the address the PC publishes the admin port on (compose's ADMIN_BIND; or "
                        "OPENDMT3_ADMIN_HOST_BIND): a loopback one keeps the admin pages to this PC, any other opens "
                        "them to the network")
    p.add_argument("--admin-host-port", type=int, default=int(os.environ.get("OPENDMT3_ADMIN_HOST_PORT") or 0) or None,
                   help="in a container, the PC's port for the admin pages (compose's ADMIN_PORT; or "
                        "OPENDMT3_ADMIN_HOST_PORT): the links and redirects to them name it")
    p.add_argument("--admin-address", metavar="URL", default=os.environ.get("OPENDMT3_ADMIN_ADDRESS") or None,
                   help="the admin pages' public address behind the proxy (./dmt3 expose --admin-public: "
                        "https://NAME:PORT/; or OPENDMT3_ADMIN_ADDRESS): the links and redirects to them name it")
    # Which services this process runs: all (the default), or one of a split on a database server.
    p.add_argument("--role", choices=settings_mod.ROLES, default=os.environ.get("OPENDMT3_ROLE") or "all",
                   help="the services this process runs: all (the default), or game, site or admin, each in a process "
                        "of its own on one database server (or OPENDMT3_ROLE)")
    # The operations listener (ops.py): health for orchestrators, the metrics for monitoring.
    p.add_argument("--ops-port", type=int, default=int(os.environ.get("OPENDMT3_OPS_PORT") or ops.PORT),
                   help="the operations port: /health/live, /health/ready and /metrics (0: none; or OPENDMT3_OPS_PORT)")
    p.add_argument("--ops-host", metavar="ADDRESS", default=os.environ.get("OPENDMT3_OPS_HOST") or "127.0.0.1",
                   help="the address the operations port listens on: 127.0.0.1, this PC alone, or 0.0.0.0 for a "
                        "monitoring system elsewhere (or OPENDMT3_OPS_HOST)")
    p.add_argument("--metrics", action="store_true",
                   default=(os.environ.get("OPENDMT3_METRICS") or "").strip().lower() in ON_WORDS,
                   help="serve /metrics on the operations port, Prometheus's text format (or OPENDMT3_METRICS=1; a "
                        "token asked for with OPENDMT3_METRICS_TOKEN)")
    # The settings read it (database.url, server/settings.py): a server database's address, over the environment's
    # and the data folder's settings.
    p.add_argument("--database", metavar="URL", default=None,
                   help="the database to serve from: a server's address, postgresql://, mysql:// or mariadb://USER@HOST"
                        "[:PORT]/NAME (its password apart, in OPENDMT3_DB_PASSWORD; or OPENDMT3_DATABASE); without one "
                        "the data folder's SQLite file, or what the Server tab kept")
    p.add_argument("--webhook", metavar="URL", default=os.environ.get("OPENDMT3_WEBHOOK"),
                   help="a Discord or Slack webhook told when someone takes a chart's first place from another player "
                        "(or OPENDMT3_WEBHOOK)")
    p.add_argument("--proxy", metavar="ADDRESS",
                   help="the reverse proxy in front of the site, by the address its connections come from (several "
                        "with commas): its X-Forwarded-For and X-Forwarded-Proto are believed, so visitors are told "
                        "apart and HTTPS sign-ins get secure cookies")
    p.add_argument("--catalog", metavar="PATH",
                   help="read the song list (with its jackets and the DJ cards) from client data, in a folder or an "
                        "archive, or from a song list the launcher saved, then start")
    p.add_argument("--save", metavar="FILE",
                   help="with --catalog: save the song list read from PATH into FILE (" + songlist.NAME + "), and exit; "
                        "the server's data is not touched")
    # The folder the admin's Song list tab lists and imports again: in Docker, the one compose.yaml mounts read-only
    # from GAME_DIR (./dmt3 setup sets it); without it the tab offers none.
    p.add_argument("--game", metavar="FOLDER", default=os.environ.get("OPENDMT3_GAME") or None,
                   help="the folder holding the client data, which the admin's Song list tab finds and imports again "
                        "(or OPENDMT3_GAME)")
    # The address the players reach the site at, which the admin's browser on the server PC does not use
    # (127.0.0.1): the message to send a player carries this one. In Docker, compose.yaml gives it from SITE_ADDRESS
    # (./dmt3 setup keeps the address chosen there).
    p.add_argument("--site-address", metavar="URL", default=os.environ.get("OPENDMT3_SITE_ADDRESS") or None,
                   help="the site's address as players reach it (http://192.168.0.5:4730/), for the message to send a "
                        "player; without it the address the admin's browser used stands in (or OPENDMT3_SITE_ADDRESS)")
    p.add_argument("--verbose", action="store_true",
                   help="log every message with its first bytes (otherwise each unhandled kind is named once)")
    # The admin page's "Make an account", from the command line (scripts, a first start without a browser).
    p.add_argument("--add-player", metavar="ID", help="make an account, print it, and exit")
    # The Helm chart's first account (its init container) and any script that makes the owner's account once: the
    # count is the database's the server serves from, a server's as much as SQLite's.
    p.add_argument("--if-no-accounts", action="store_true",
                   help="with --add-player: make it only while the database has no account yet (otherwise say how "
                        "many it has and make none)")
    p.add_argument("--password", help="its password (made and printed when not given)")
    p.add_argument("--dj", metavar="NAME", help="its DJ name (the ID when not given)")
    p.add_argument("--admin", action="store_true", help="with the admin pages")
    p.add_argument("--backup", action="store_true", help="back the database up now, print its name, and exit")
    p.add_argument("--backups", action="store_true", help="list the backups and exit")
    p.add_argument("--restore", metavar="NAME", help="put the database back to a backup (the current one is backed up "
                                                    "first) and exit")
    # The Server tab's Copy the data and the switch's state, on the command line (switch.py).
    p.add_argument("--copy-database", metavar="URL",
                   help="try the copy the start that switches makes: the data folder's database backed up, its rows "
                        "put into the database at URL (postgresql://, mysql://, mariadb://; its password from "
                        "OPENDMT3_DB_PASSWORD) and counted on both sides, then none of them kept; print the counts "
                        "and exit")
    p.add_argument("--replace", action="store_true",
                   help="with --copy-database: let the switch replace what that database holds")
    p.add_argument("--database-state", action="store_true",
                   help="print the database the last run served from, the one the next start opens, whether that "
                        "start switches and why the last one did not, then exit")
    # The trusted authorities every outgoing TLS connection trusts beside the system's (trust.py, the Server tab's).
    p.add_argument("--trust", action="store_true",
                   help="list the trusted authorities with their facts (and the connections' own files), then exit")
    p.add_argument("--trust-add", metavar="FILE",
                   help="trust the certificate authorities in a PEM file (- reads them from standard input), each "
                        "checked first, then exit")
    p.add_argument("--trust-remove", metavar="FINGERPRINT",
                   help="stop trusting an authority added here, by its SHA-256 fingerprint, then exit")
    p.add_argument("--setup-only", action="store_true", help="do --catalog and --add-player, then exit without serving")
    # ./dmt3's own steps (./dmt3 setup's count, ./dmt3 layout split's move): the server's answers, nothing served.
    p.add_argument("--count-accounts", action="store_true",
                   help="print how many accounts the database the server serves from has (0 before its first start), "
                        "then exit")
    p.add_argument("--switch-only", action="store_true",
                   help="make the switch the next start would make (the data folder's SQLite file copied into the "
                        "database server the settings name, waited for while it starts), say it, then exit")
    p.add_argument("--cache-check", nargs="?", const="", metavar="URL",
                   help="check the cache at URL (redis:// or rediss://, its password in OPENDMT3_CACHE_PASSWORD), or "
                        "the one the settings name, as the admin's Server tab checks one, a line a check, then exit "
                        "(0: every check passed)")
    return p


def sign_in_args(given):
    """The sign-in command's own words when the command line asks for it (`sign-in ...`), after none or only the
    options the image's entry point and ./dmt3 put first (--data DIR, --host ADDRESS), the data folder they name given
    to the command unless it names its own; None for any other command line."""
    rest, data = list(given), None
    while len(rest) >= 2 and rest[0] in ("--data", "--host"):
        if rest[0] == "--data":
            data = rest[1]
        rest = rest[2:]
    if rest[:1] != ["sign-in"]:
        return None
    # Its own --data before its command's words, where its parser takes it.
    return (["--data", data] if data is not None and "--data" not in rest[1:] else []) + rest[1:]


def main(argv=None):
    p = parser()
    given = list(sys.argv[1:] if argv is None else argv)
    command = sign_in_args(given)
    if command is not None:
        # The Sign-in tab's twin on the command line (signin_cli.py): the providers and the players' ways in, on the
        # database the server serves from (database_now), as --add-player's.
        from opendmt3.server import signin_cli
        return signin_cli.main(command, database_now)
    args = p.parse_args(given)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    data = os.path.abspath(args.data)
    # Every setting the start reads, as the settings say it (server/settings.py): the command line, the environment,
    # then the data folder's settings.json, then the default; the Server tab shows the same and changes the file.
    try:
        run_settings = settings_mod.Settings(data, argv=given, environ=os.environ)
        # Every value read once now: a value of the wrong kind is said in one line at the start, where it is given.
        run_settings.check()
        settings_mod.apply(args, run_settings)
    except settings_mod.SettingsError as e:
        print(tr("refused: %s") % refusal(e), file=sys.stderr)
        return 2
    for key in run_settings.unknown():
        # Another version's setting, or a typo: kept as it is, and said once.
        logging.getLogger("opendmt3.server").info("%s holds %s, which is no setting of this server: left as it is",
                                                  settings_mod.FILE, key)
    # A data folder this run may not write (a container's folder from the host owned by another user, a disk mounted
    # read only): said in one line with the one next step before anything is made in it, unless the run only reads
    # (a song list saved elsewhere, the backups or the authorities listed, the database's state).
    reads_only = args.save or args.backups or args.database_state or args.count_accounts or (
        args.cache_check is not None) or (args.trust and not (args.trust_add or args.trust_remove))
    problem = None if reads_only else unwritable(data)
    if problem:
        print(tr("refused: %s") % problem, file=sys.stderr)
        return 2
    if args.save and not args.catalog:
        p.error("--save goes with --catalog PATH")
    if args.save:
        # A song list made from PATH, then the run ends: nothing else is asked of the server.
        return save_song_list(args.catalog, args.save)
    if args.catalog:
        code = read_catalog(args.catalog, data)
        if code:
            return code
    if args.if_no_accounts and not args.add_player:
        p.error("--if-no-accounts goes with --add-player ID")
    if args.count_accounts:
        return count_command(data, run_settings)
    if args.cache_check is not None:
        return cache_check_command(run_settings, args.cache_check)
    if args.switch_only:
        return switch_command(data, run_settings)
    if args.add_player:
        import secrets
        password = args.password or secrets.token_hex(4)
        try:
            # In the database the server serves from (database_now): a server's when it does, waited for as a start
            # waits for one still starting beside it (a chart's database and its first account made at one moment).
            database = database_now(data, run_settings, wait=DATABASE_START_WAIT)
        except (DatabaseConfigError, db_errors.Error) as e:
            # A server that never answered, refused the account or is too old: one line, as the start says it.
            print(tr("refused: %s") % e, file=sys.stderr)
            return 2
        connection = database.connect("site")
        try:
            # The accounts already there, counted only when asked (--if-no-accounts): one there, none made.
            have = connection.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] if args.if_no_accounts else 0
            row = None if have else accounts.Accounts(connection).create(
                args.add_player.upper(), password, args.dj, is_admin=args.admin, who="command line")
        except accounts.AccountError as e:
            print(tr("refused: %s") % refusal(e), file=sys.stderr)
            return 2
        finally:
            connection.close()
            database.close()
        if row is None:
            # The words the chart's kind test looks for in the init container's log.
            print(tr("%d accounts already; none made") % have)
        else:
            # The password said only when it was made here, the only place it is ever said: one typed or given is the
            # person's own (a chart's Secret, a wizard's answer), never written back to a terminal or a log.
            print(tr("made %s, DJ name %s%s%s") % (row["login_id"], row["dj_name"],
                                                   tr(", admin pages") if args.admin else "",
                                                   "" if args.password else tr(", password %s") % password))
    if args.backup or args.backups or args.restore:
        # The same as the admin page's Backups (and the API's /api/v1/backups), on the database the server serves
        # from (database_now: a server's rows exported, or put back); each ends the run.
        try:
            database = database_now(data, run_settings) if args.backup or args.restore else None
        except (DatabaseConfigError, db_errors.Error) as e:
            # Another database than the server's, or a server that refuses or does not answer: one line.
            print(tr("refused: %s") % e, file=sys.stderr)
            return 2
        try:
            if args.backup:
                if database.kind == "sqlite":
                    # Made, or brought up to this version, first, as the server's start does.
                    db.connect(database.path).close()
                print(tr("backed up as %s") % backups.make(database, data, "manual"))
            elif args.restore:
                print(tr("restored %s; the database as it was is backed up as %s")
                      % (args.restore, backups.restore(database, data, args.restore)))
            else:
                for b in backups.all_backups(data):
                    print("%s  %-7s  %8d bytes" % (b["name"], b["kind"], b["size"]))
        except backups.BackupError as e:
            print(tr("refused: %s") % refusal(e), file=sys.stderr)
            return 2
        finally:
            if database is not None:
                database.close()
        return 0
    if args.copy_database or args.database_state:
        return database_command(args, data, run_settings)
    if args.trust or args.trust_add or args.trust_remove:
        return trust_command(args, data, run_settings)
    if args.replace:
        p.error("--replace goes with --copy-database URL")
    if args.add_player or args.setup_only:
        # An account made from the command line ends the run, like --setup-only: the server is started on its own.
        return 0

    # What the admin's Server tab asked this command (web/runner.py): it started the server, so it stops it, runs it
    # again, or removes its data, as asked. In a container Docker Compose runs this command and starts it again when
    # it ends: the tab names the commands that do those there instead.
    asked = {"action": None, "delete_data": False}
    holder = {}

    def ask(action, delete_data=False):
        # From the site's timer thread: the loop ends the server as after Ctrl+C.
        asked.update(action=action, delete_data=delete_data)
        holder["loop"].call_soon_threadsafe(holder["event"].set)

    async def until():
        holder["loop"], holder["event"] = asyncio.get_running_loop(), asyncio.Event()
        await holder["event"].wait()
        logging.getLogger("opendmt3.server").info("stopping: asked on the admin page (%s)", asked["action"])

    from opendmt3.server.web import runner as runners
    import shlex
    # The command as it was given (given, above), which the tab shows as the way to start the server again.

    def runner():
        # Who runs this server, as the Server tab asks it: Docker Compose in a container, else this command. Made
        # anew for each run: a runner takes one request.
        return runners.default(True) if sources.in_container() else runners.Runner(
            "python", stop=lambda: ask("stop"), restart=lambda: ask("restart"),
            remove=lambda delete_data: ask("remove", delete_data),
            commands={"start": " ".join(["python", "-m", "opendmt3.server"] + [shlex.quote(a) for a in given])})
    # One of a split's services (--role): a database server, and no data left behind in the SQLite file.
    problem = split_refusal(getattr(args, "role", None) or "all", data, run_settings)
    if problem:
        print(tr("refused: %s") % problem, file=sys.stderr)
        return 2
    run_by = runner()
    while True:
        try:
            asyncio.run(serve(args, data, until=None if sources.in_container() else until, runner=run_by,
                              settings=run_settings))
        except KeyboardInterrupt:
            pass
        except (switch.SwitchError, DatabaseConfigError, db_errors.Error) as e:
            # A database this start cannot open as its settings say (a switch it cannot make, a server named without
            # its host, its database or its user, a server that refuses it, too old, or an account without the
            # rights the first start needs: the command that gives them): said in one line, nothing served.
            print(tr("refused: %s") % refusal(e), file=sys.stderr)
            return 2
        except PermissionError as e:
            # A file or folder of the data folder the check before could not foresee (one made as another user while
            # this run started): said as the check says it, never a traceback.
            print(tr("refused: %s") % unwritable_words(data, e.filename or data, e.strerror or str(e)),
                  file=sys.stderr)
            return 2
        if asked["action"] != "restart":
            break
        logging.getLogger("opendmt3.server").info("starting again: asked on the admin page")
        if os.name != "nt":
            # The same command again, in this same process (a fresh interpreter, which reads code updated meanwhile):
            # the window (or service) that started it keeps it.
            os.execv(sys.executable, [sys.executable, "-m", "opendmt3.server"] + given)
        # Windows has no exec that keeps the process: its execv starts another program and ends this one, so the
        # window that started the server would lose it to a process of its own. The server runs again in this same
        # process instead, as the Windows server package's does (standalone.py), asked anew.
        asked.update(action=None, delete_data=False)
        run_by = runner()
    if asked["action"] == "remove" and asked["delete_data"]:
        kept = remove_data(data)
        print(tr("removed the server's data in %s; its last backup is %s") % (data, kept))
    return 0


def remove_data(data):
    """The data folder deleted, as the admin's Server tab asks once the server has stopped: its database copied first
    beside the folder (the folder's name, then the time: a last backup outside what goes). Returns that copy's path."""
    import shutil
    import time
    database = os.path.join(data, "openDMT3.sqlite")
    kept = os.path.join(os.path.dirname(data), "%s-last-%s.sqlite" % (os.path.basename(data) or "data",
                                                                     time.strftime("%Y%m%d-%H%M%S")))
    if os.path.isfile(database):
        import sqlite3
        # SQLite's own copy (as every backup is made), the server closed: whole, with its log folded in.
        source, copy = sqlite3.connect(database), sqlite3.connect(kept)
        try:
            source.backup(copy)
        finally:
            copy.close()
            source.close()
        # The card numbers in it: its owner's alone, like the database.
        os.chmod(kept, 0o600)
    shutil.rmtree(data)
    return kept


if __name__ == "__main__":
    sys.exit(main())
