"""The Server tab's settings, as the page shows them and the API gives them: where the data lives (the database), what
the server serves (its listeners, the operations port and its metrics), each setting with where its value comes from,
and the database tried with the settings a change would keep (Test).

One model for the page and its API twin (GET, PATCH /api/v1/server/settings, POST /api/v1/server/settings/test), made
from the settings model (server/settings.py): a secret is in it only as whether it is set, a database's address only
without its password.
"""

import os
import time
import uuid

from opendmt3.server import settings as settings_mod
from opendmt3.server.db import config as dbconfig, errors
# Whether the server runs in a container: its listeners are then reached where the deployment publishes them.
from opendmt3.server.services import presence, sources


def settings_of(site):
    """The run's settings: the Site's own (the server gave it the command line it started with), else read now from
    the data folder and the environment (a Site made for a test or a command)."""
    found = getattr(site, "settings", None)
    if found is None:
        found = site.settings = settings_mod.Settings(site.data_dir, argv=(), environ=os.environ)
    return found


def database_state(site, settings=None):
    """The database as it runs: its kind, its address shown (no password), and for SQLite its file and its size."""
    settings = settings or settings_of(site)
    # What the run opened (switch.py: the file still, when the start's final copy failed), else what the settings say.
    config = getattr(settings, "opened", None) or settings_mod.database_config(settings)
    out = {"kind": config.kind, "address": config.shown()}
    if config.kind == "sqlite":
        path = config.path
        out["path"] = path
        out["bytes"] = sum(os.path.getsize(p) for p in (path, path + "-wal") if os.path.isfile(p))
    else:
        out.update(host=config.host, port=config.port, name=config.name, user=config.user, tls=config.tls,
                   pool=config.pool, password={"set": config.password is not None})
    return out


def model(site):
    """The Server tab's settings part: every setting by group (settings.view()), the database as it runs, and whether
    something waits for the next start."""
    settings = settings_of(site)
    view = settings.view()
    return {"groups": view["groups"], "restart": view["restart"], "database": database_state(site, settings)}


def change(site, changes):
    """Keep `changes` ({key: value or None}): settings.SettingsError when the model refuses them, or when the next start
    could not open the database they leave (check_database). Returns the keys that wait for the next start."""
    check_database(site, changes)
    return settings_of(site).change(changes)


def _pending(settings, given):
    """The Config a Test tries: the database's fields as the settings will have them at the next start, with
    `given` ({field: value}: kind, host, port, name, user, password, tls, tls_ca) over them. A password not given is
    the one kept."""
    current = {}
    keep = settings.values()
    for value in keep:
        key = value.setting.key
        if key.startswith("database.") and key != "database.url":
            field = key.split(".", 1)[1]
            current[field] = value.pending[1] if value.pending is not None else value.value
    for field, value in given.items():
        if field not in DATABASE_MAIN + DATABASE_MORE:
            raise settings_mod.SettingsError("a database's Test takes %s; %s is none of them"
                                             % (", ".join(DATABASE_MAIN + DATABASE_MORE), field), "database." + field)
        current[field] = value
    kind = current.get("kind") or "sqlite"
    if kind == "sqlite":
        raise settings_mod.SettingsError("SQLite's file needs no test: it is the data folder's", "database.kind")
    return dbconfig.Config(kind, host=current.get("host"), port=current.get("port"), name=current.get("name"),
                           user=current.get("user"), password=current.get("password"),
                           tls=current.get("tls") or "prefer", tls_ca=current.get("tls_ca"), pool_wait=5,
                           connect_timeout=current.get("connect_timeout") or 10)


def test_database(site, given, clock=time.monotonic):
    """Try a database server with the settings a change would keep (and `given` over them): it signs in, answers,
    holds openDMT3's database (its version and encoding), and lets this user make a table (made and dropped at once,
    under a name of its own). {"ok", "kind", "address", "ms", "version", "tls", "tables", "reason", "error"}: the words
    of the server or of the refusal, never the password."""
    settings = settings_of(site)
    try:
        config = _pending(settings, given)
    except (settings_mod.SettingsError, dbconfig.ConfigError) as e:
        return {"ok": False, "error": "refused", "reason": str(e)}
    from opendmt3.server import db
    from opendmt3.server.db import servers
    started = clock()
    out = {"kind": config.kind, "address": config.shown()}
    try:
        dialect = db.dialect_for(config.kind)
    except errors.Unsupported as e:
        # A program without the backend's driver (a build that does not carry it).
        out.update(ok=False, error="unsupported", reason=str(e), ms=0)
        return out
    database = servers.Database(config, dialect)
    try:
        with database.connect("game") as connection:
            dialect = database.dialect
            refusal = dialect.refusal(connection)
            words = dialect.server(connection)
            if config.kind == "postgresql":
                # server_version_num: 170006 is 17.6.
                out["version"] = "%d.%d" % (words[0] // 10000, words[0] % 10000)
            else:
                # (flavor, (major, minor, patch), words, charset): a mysql:// address may name a MariaDB server.
                out["flavor"], out["version"] = words[0], ".".join(str(n) for n in words[1])
            out["tls"] = _encrypted(connection)
            if refusal is not None:
                # Too old, a database in another encoding, no InnoDB: its code and values for the reader's words.
                out.update(ok=False, error="unsupported", reason=str(refusal), ms=round((clock() - started) * 1000),
                           refusal={"code": refusal.code, "values": refusal.values})
                return out
            probe = "opendmt3_test_%s" % uuid.uuid4().hex[:8]
            connection.execute("CREATE TABLE %s (n BIGINT)" % probe)
            connection.execute("DROP TABLE %s" % probe)
            out["tables"] = True
        out.update(ok=True, ms=round((clock() - started) * 1000))
    except errors.Error as e:
        kind = type(e).__name__.lower()
        out.update(ok=False, error="refused" if kind in ("refused", "unsupported") else kind, reason=str(e),
                   ms=round((clock() - started) * 1000))
        if e.code in REFUSALS:
            # Refused as it is as it signed in (a MySQL or MariaDB too old for its session's settings): its code and
            # values for the reader's words.
            out["refusal"] = {"code": e.code, "values": e.values}
        elif e.code and str(e.code).startswith("tls_"):
            # A TLS failure's own code (db/tls.py), for its words in the reader's language, and the name connected to.
            out["tls_problem"], out["host"] = str(e.code)[4:], config.host
        elif not out.get("version") and (str(e.code) in SIGN_IN_PROBLEMS or str(e.code) in servers.DENIED):
            # A refusal the server says by its own code as it signs in (a wrong password, no such database, no right
            # on it, no entry for here): its words in the reader's language, the user and the database named, with
            # the one command the server's admin runs where one does it (the server's English stays in reason).
            out["user"], out["name"] = config.user, config.name
            if str(e.code) in servers.MISSING:
                # No database of that name: whether the account may make it (the first start makes it then), else the
                # one command the server's admin runs.
                out["sign_in_problem"] = "no_database"
                try:
                    out["may_make"] = database.may_make()
                except errors.Error:
                    out["may_make"] = False
                out["command"] = database.make_command()
            elif str(e.code) in servers.DENIED:
                # No right on the database it names: PostgreSQL's CONNECT, or MySQL's and MariaDB's any (which they
                # say alike of a database not there).
                out["sign_in_problem"], out["command"] = database.access_command()
            else:
                out["sign_in_problem"] = SIGN_IN_PROBLEMS[str(e.code)]
        elif str(e.code) in servers.DENIED:
            # Signed in, but a table may not be made there: the right it needs and the command that gives it.
            command, right = database.grant_command()
            out["no_tables"] = {"right": right, "command": command}
            out["user"], out["name"] = config.user, config.name
    finally:
        database.close()
    return out


def refusal_words(w, found):
    """A Test's refusal (found: test_database's answer) in the reader's words, or None when it has none of its own:
    the sign-in's (a database the account may make, or not; a right on it; a password; the address), a right to make
    tables, a server too old or a database in another encoding; each with the one command the server's admin runs
    where one does it."""
    names = {"user": found.get("user") or "", "name": found.get("name") or "", "command": found.get("command") or ""}
    problem = found.get("sign_in_problem")
    if problem == "no_database":
        return w("db.no_database.make" if found.get("may_make") else "db.refusal.not_made", **names)
    if problem in ("no_access", "no_access_or_missing"):
        return w("db.refusal." + problem, **names)
    if problem:
        return w("db." + problem, **names)
    if found.get("no_tables"):
        return w("db.refusal.no_tables", user=names["user"], name=names["name"],
                 right=w("db.right." + found["no_tables"]["right"]), command=found["no_tables"]["command"])
    refusal = found.get("refusal")
    if refusal and refusal.get("code") in REFUSALS:
        return w("db.refusal." + refusal["code"], **refusal.get("values") or {})
    return None


# The refusals that carry a command, each with where the checks' row says it is (the box under the rows).
BELOW = {"not_made": "below", "no_access": "below_in", "no_access_or_missing": "below", "no_tables": "below_in",
         "encoding": "below_new"}


def refusal_row(w, found):
    """A Test's refusal that carries the one command the server's admin runs, as the checks' row says it: (its
    sentence with where the command is, the command), or None for a refusal with no command."""
    names = {"user": found.get("user") or "", "name": found.get("name") or ""}
    problem = found.get("sign_in_problem")
    if problem == "no_database" and not found.get("may_make"):
        code, values, command = "not_made", names, found.get("command")
    elif problem in ("no_access", "no_access_or_missing"):
        code, values, command = problem, names, found.get("command")
    elif found.get("no_tables"):
        code, values = "no_tables", dict(names, right=w("db.right." + found["no_tables"]["right"]))
        command = found["no_tables"]["command"]
    elif (found.get("refusal") or {}).get("code") == "encoding":
        code, values = "encoding", found["refusal"].get("values") or {}
        command = values.get("command")
    else:
        return None
    if not command:
        return None
    return w("db.refusal.%s.row" % code, **values) + w("db.refusal." + BELOW[code], **values), command


def command_lines(command):
    """A command's statements a line each (as typed at the server's prompt), each ending in its semicolon."""
    return "\n".join(part if part.endswith(";") else part + ";" for part in command.split("; ") if part.strip())


# The dialects' refusals of a server the page words for itself (db/postgresql.py's, db/mysql.py's refusal()).
REFUSALS = ("too_old", "encoding", "no_innodb")


def split_services(site, w):
    """A split's services as the admin service shows them (None in one process): game, site and admin, each its lamp
    (on: a process of it here and listening; bad: none here, or none listening) and its words (its name, and how many
    processes of it when more than one), from their rows of presence (services/presence.py)."""
    if getattr(site, "role", "all") == "all":
        return None
    seen = presence.of(site)
    rows = seen.rows() if hasattr(seen, "rows") else []
    out = []
    for service in ("game", "site", "admin"):
        mine = [row for row in rows if row["service"] == service]
        if service == site.role:
            # This page's own service: here, and answering it.
            lamp = "on"
        else:
            lamp = "on" if any(row["listening"] for row in mine) else "bad"
        name = w("tile.network." + service)
        out.append({"key": service, "lamp": lamp, "count": len(mine),
                    "words": w("tile.network.processes", name=name, n=len(mine)) if len(mine) > 1 else name})
    return out


def cache_view(site, w, settings=None):
    """The Data tile's Cache row, and GET /api/v1/server/cache: none; the address answering (its server and release);
    away (the words that say the server reads from the database meanwhile); too old; waiting for the next start; and
    the key that opens its sheet (none when the deployment gives the address)."""
    from opendmt3.server.services import cache as cache_mod
    from opendmt3.server.web import wizard
    settings = settings or settings_of(site)
    running = getattr(site, "shared_cache", None)
    out = {"configured": False, "address": None, "up": None, "server": None, "since": None, "error": None,
           "lamp": None, "text": w("settings.cache.none"), "notes": [], "away": False}
    # The command that gives the cache's user the rights it lacks, when that is what it refuses.
    grant = None
    try:
        # What runs: the running server's cache (its own config), else what its settings named at the start.
        config = running.config if running is not None else cache_mod.config_of(settings)
        # The next start's (the files as they are now, the environment as it is): a change kept waits for it.
        coming = cache_mod.config_of(settings_mod.Settings(settings.data, argv=(), environ=settings.environ))
    except cache_mod.CacheError as e:
        config = coming = None
        out.update(lamp="bad", text=w("cache.refusal." + (e.code or "other"), why=str(e)))

    def said(found):
        # The address in the page's words: its note that a password is set in the page's language (the API's address
        # keeps the log's English).
        return found.shown(note=False) + (w("settings.cache.password_set") if found.password else "")
    if config is None and coming is not None:
        out.update(configured=True, address=coming.shown(), lamp="wait",
                   text=w("settings.next_start", what=said(coming)))
    elif config is not None and coming is None:
        out["notes"].append(w("settings.next_start", what=w("settings.cache.none")))
    if config is not None:
        out.update(configured=True, address=config.shown())
        if coming is not None and coming.shown() != config.shown():
            out["notes"].append(w("settings.next_start", what=said(coming)))
        if running is None:
            out.update(lamp="wait", text=w("settings.next_start", what=said(config)))
        elif running.old:
            out.update(lamp="bad", up=False, server=running.server, text=w(
                "settings.cache.old", server=(running.server or "").split(" ")[0], version=(running.server or " ")
                .split(" ")[-1], needed=running.old))
        else:
            # As the server's own ask in the background found it (every 15 s, every 5 s while it is away: cache.keep)
            # or a page's call since. Never asked here: a cache whose host is gone could hold the page for as long as
            # its name's server takes.
            state = running.state()
            out.update(up=state["up"], server=state["server"], since=state["since"], error=state["error"])
            if not state["asked"]:
                # The first ask's answer is on its way (its name's server may take its time).
                out.update(lamp="wait", text=w("settings.cache.asking", address=said(config)))
            elif state["up"] and state["refused"]:
                # It answers, but not to what the server asks of it: why, in the sheet's words.
                refused = state["refused"]
                rights = refused["code"] == "rights"
                out.update(lamp="bad", away=True, text=w(
                    "settings.cache.refused", server=state["server"] or w("settings.cache.unnamed"),
                    why=w("settings.cache.rights" if rights else "cache.refusal." + refused["code"],
                          **dict({"why": ""}, **refused["values"]))))
                if rights:
                    # The command that gives them, in the tile's box to copy, as the sheet's check shows it.
                    grant = cache_mod.acl_command(config.user)
            elif state["up"]:
                # Named by the release that answered; "the cache" until one has (never Redis for a Valkey).
                out.update(lamp="on", text=w("settings.cache.up", server=state["server"] or w("settings.cache.unnamed"),
                                             address=said(config)))
            else:
                out.update(lamp="bad", text=w("settings.cache.away"), away=True)
    fixed = (settings.value("cache.url").fixed_by or settings.value("cache.kind").fixed_by)
    out["go"] = None if fixed else (w("settings.cache.change" if config is not None else "settings.cache.set_up"),
                                    wizard.address("/admin/server", "cache"))
    # Under Docker Compose, ./dmt3 cache's command to copy (server_tab's code box): a Valkey beside the server where
    # there is no cache, and the way back from the one ./dmt3 cache on set (the deployment's, at its address there).
    out["command"], out["command_note"] = grant, (w("settings.cache.rights_note") if grant else None)
    if grant is None and getattr(getattr(site, "runner", None), "kind", None) == "docker":
        if config is None and coming is None:
            out["command"], out["command_note"] = "./dmt3 cache on", w("settings.cache.beside_on")
        elif fixed and config is not None and config.host == "cache":
            out["command"], out["command_note"] = "./dmt3 cache off", w("settings.cache.beside_off")
    if fixed and out["command"] is None:
        # Who fixed it, where no command's words say it already (./dmt3 cache on's do, in plain words).
        out["notes"].append(w("settings.set_by", by=fixed))
    # Last, under what the row says of the cache itself: what a cache is worth here, as measured (docs/testing.md).
    # One process puts none of its lists in it (web/cache.py); with one process a service the site keeps its own and
    # reads the cache's only after it starts again. Said so that a cache is not taken for a faster site: none is the
    # fastest in both.
    out["notes"].append(w("settings.cache.one_process" if getattr(site, "role", "all") == "all"
                          else "settings.cache.apart"))
    return out


def layout_view(site, w, database_kind=None):
    """How the server's services run, as the Network tile and GET /api/v1/server/services say it: "one" (one process)
    or "split" (game, site and admin apart), its words, and the way to the other where who runs the server has one:
    ./dmt3 layout's command under Docker Compose (on SQLite, the data moved to a database server first, which that
    command does too), the chart's value on a cluster, none elsewhere (the PC packages run one process)."""
    apart = getattr(site, "role", "all") != "all"
    runner_kind = getattr(getattr(site, "runner", None), "kind", None)
    out = {"layout": "split" if apart else "one",
           "words": w("tile.network.layout.split" if apart else "tile.network.layout.one"),
           "value": w("settings.layout.split" if apart else "settings.layout.one"), "command": None, "note": None}
    if runner_kind == "docker":
        out["command"] = "./dmt3 layout one" if apart else "./dmt3 layout split"
        out["note"] = w("settings.layout.back" if apart else (
            "settings.layout.apart_sqlite" if (database_kind or "sqlite") == "sqlite" else "settings.layout.apart"))
    elif runner_kind == "kubernetes":
        out["note"] = w("settings.layout.chart_back" if apart else (
            "settings.layout.chart_sqlite" if (database_kind or "sqlite") == "sqlite" else "settings.layout.chart"))
    elif not apart:
        out["note"] = w("settings.layout.elsewhere")
    return out


def copy_command(runner_kind, data, url):
    """The command that tries the copy to `url` and allows the next start's switch to replace what it holds, as who
    runs the server takes it (runner.KINDS): the compose's ./dmt3, the PC package's own, else the server's own command
    line where it runs (a container's or a cluster's shell, a service's PC)."""
    if runner_kind == "docker":
        return "./dmt3 copy-database %s --replace" % url
    if runner_kind == "standalone":
        return "opendmt3-server copy-database %s --replace" % url
    return "python -m opendmt3.server --data %s --copy-database %s --replace" % (os.path.abspath(data), url)


def switch_failed_words(w, missed, locked, data, runner_kind=None):
    """The last start's switch that failed (switch.failed) in the reader's words, by its refusal's code (the log keeps
    the English): (the sentence, a command to run or None). A target that holds openDMT3's data says its one step:
    Replace in the database's flow, or, where the environment names the database (no flow), the command that allows
    it (copy_command, by who runs the server); a refusal of the layer's own its line as a Test says it; anything else
    where the log says why."""
    from opendmt3.server.db import servers
    code, values = missed.get("code"), dict(missed.get("values") or {})
    names = {"user": missed.get("user") or "", "name": missed.get("name") or ""}
    command, why = None, None
    try:
        if code == "holds_data" and locked:
            # The environment names the database: the command allows the replace, the next start makes it.
            why = w("settings.switch_failed.holds_data.command", rows="{:,}".format(values.get("rows", 0)))
            command = copy_command(runner_kind, data, missed.get("url") or "")
        elif code == "holds_data":
            why = w("settings.switch_failed.holds_data", rows="{:,}".format(values.get("rows", 0)),
                    flow=w("tile.data.move"))
        elif code == "gone":
            why = w("settings.switch_failed.gone")
        elif code in servers.FIRST_START or code in REFUSALS:
            # A first start's refusal (its command in its line) or a dialect's, as the Test says it.
            shown = dict(names, **values)
            if "right" in shown:
                shown["right"] = w("db.right." + shown["right"])
            why = w("db.refusal." + code, **shown)
        elif SIGN_IN_PROBLEMS.get(code) in ("password", "not_allowed", "no_database"):
            # A sign-in the server refused by its own code: its line names the account or the database.
            why = w("db." + SIGN_IN_PROBLEMS[code], **names)
    except (KeyError, IndexError, ValueError):
        # A record whose values do not fill its line (written by another version): the log's words instead.
        why, command = None, None
    if why is None:
        # No code (an older record, or a failure of no refusal's): the log has its words.
        why = w("settings.switch_failed.log")
    return w("settings.switch_failed.page", to=_switch_target(missed), why=why), command


def _switch_target(missed):
    """The failed switch's database as the flow's steps name it ("PostgreSQL db:5432/opendmt3": words that break at a
    space on a phone, not inside an address); a record of an older version (no url) its address, without the log's
    English note on the password."""
    try:
        config = dbconfig.parse(missed.get("url") or "")
        return "%s %s:%s/%s" % (dbconfig.NAMES.get(config.kind, config.kind), config.host, config.port, config.name)
    except dbconfig.ConfigError:
        return missed.get("to", "").replace(" (password set)", "").replace(" (no password)", "")


# The refusals a database server says by its own code as it signs in that the page words for itself (strings: db.*):
# PostgreSQL's SQLSTATE (28P01 a password that fails, also for a user it does not have; 28000 no entry of its access
# rules for this address; 3D000 no such database; 42501 no CONNECT right on it), MySQL's and MariaDB's error numbers
# (1045 a password, or a user, refused; 1044 no right on that database, or none there; 1049 no such database; 1130
# this address may not connect). A database not there and a missing right also carry the command that does it.
SIGN_IN_PROBLEMS = {"28P01": "password", "28000": "not_allowed", "3D000": "no_database", "42501": "no_access",
                    "1045": "password", "1044": "no_access_or_missing", "1049": "no_database", "1130": "not_allowed"}


def _encrypted(connection):
    """Whether the connection's link is TLS: its driver's socket (PyMySQL's _sock, pg8000's _usock) is a TLS one."""
    import ssl
    raw = connection._raw_now()
    return any(isinstance(getattr(raw, name, None), ssl.SSLSocket) for name in ("_sock", "_usock"))


# Each sheet's fields, as the settings name them: what it opens with, and what waits folded under its More (values
# rarely changed, their current ones said in the fold's line).
DATABASE_MAIN = ("kind", "host", "port", "name", "user", "password")
DATABASE_MORE = ("tls", "tls_ca", "tls_cert", "tls_key", "pool", "pool_wait", "connect_timeout")
# The listeners in the order the page lists them: the setting of each one's address and of its port.
LISTENERS = (("game", "game.host", "game.port"), ("site", "site.host", "site.port"),
             ("admin", "admin.host", "admin.port"), ("ops", "ops.host", "ops.port"))
# The setting groups a restart takes, as the page's line names them (the site group's are the setup's and expose's).
PARTS = (("database", "settings.part.database"), ("listeners", "settings.part.listeners"),
         ("metrics", "settings.part.metrics"), ("site", "settings.part.site"))


def next_database(site, settings=None):
    """The database the next start opens, as database_state says one (or {"error": words} when the kept settings do
    not make one), or None when it is the one running now: the data folder's files read again, with this run's
    command line and environment over them."""
    settings = settings or settings_of(site)
    try:
        coming = database_state(site, _fresh(settings))
    except dbconfig.ConfigError as e:
        return {"error": str(e)}
    now = database_state(site, settings)
    same = {k: v for k, v in coming.items() if k != "bytes"} == {k: v for k, v in now.items() if k != "bytes"}
    return None if same else coming


def _fresh(settings):
    """The settings the next start reads: the data folder's files again, with this run's command line and environment
    over them."""
    return settings_mod.Settings(settings.data, argv=settings.argv, environ=settings.environ, copied=settings.copied)


def next_config(site):
    """The db.config.Config of the database the next start opens (its password with it), or None when it is the one
    running now or the kept settings make none: what Copy the data copies to."""
    settings = settings_of(site)
    if next_database(site, settings) is None:
        return None
    try:
        return settings_mod.database_config(_fresh(settings))
    except dbconfig.ConfigError:
        return None


def check_database(site, changes):
    """Refuse (settings.SettingsError) a change of the database's settings after which the next start could not open
    one (a server without its address, name or user), in the configuration's own words, before anything is kept."""
    if not any(key.startswith("database.") for key in changes):
        return
    settings = settings_of(site)
    fields = {}
    for value in settings.values():
        key = value.setting.key
        if key.startswith("database.") and key != "database.url":
            fields[key] = value.pending[1] if value.pending is not None else value.value
    fields.update(changes)
    if settings.get("database.url") or (fields.get("database.kind") or "sqlite") == "sqlite":
        return
    try:
        dbconfig.Config(fields["database.kind"], host=fields.get("database.host"), port=fields.get("database.port"),
                        name=fields.get("database.name"), user=fields.get("database.user"),
                        tls=fields.get("database.tls") or "prefer")
    except (dbconfig.ConfigError, ValueError) as e:
        raise settings_mod.SettingsError(str(e), "database.kind") from None


def _sentence(w, state, page=False):
    """A database as its row says it: the kind (in bold on the page) and the rest of the sentence. For the page
    itself (page) a file's path is HTML that breaks only after its separators, as the data folder's (a long one on a
    phone made the page wider than the phone); every other use keeps the plain words."""
    if "error" in state:
        return w("settings.db.unreadable"), state["error"]
    kind = w("settings.kind." + state["kind"])
    if state["kind"] == "sqlite":
        if page:
            # Imported here as _size's helper is: common imports the web app's modules.
            from markupsafe import Markup, escape
            from opendmt3.server.web.common import breakable_path
            # The words escaped as any text is, the path put in as the HTML it is (common._look_html's way).
            return kind, Markup(escape(w("settings.db.sqlite"))).format(path=breakable_path(state["path"]),
                                                                        size=_size(state["bytes"]))
        return kind, w("settings.db.sqlite", path=state["path"], size=_size(state["bytes"]))
    return kind, w("settings.db.server", host=state["host"], port=state["port"], name=state["name"],
                   user=state["user"], tls=w("settings.tls." + state["tls"]))


def _size(n):
    from opendmt3.server.web.app import _size_words
    return _size_words(n)


def _together(w, parts):
    """A list of the page's words joined as a sentence of the reader's language joins them."""
    if len(parts) < 2:
        return "".join(parts)
    if getattr(w, "language", "en") == "ko":
        return ", ".join(parts)
    return ", ".join(parts[:-1]) + " and " + parts[-1]


def _reach(w, host):
    """Who reaches a listener, from the address it listens on (a container's are the deployment's to publish)."""
    if sources.in_container():
        return w("settings.reach.container")
    if host.startswith("127.") or host in ("::1", "localhost"):
        return w("settings.reach.this_pc")
    if host in ("0.0.0.0", "::", ""):
        return w("settings.reach.every")
    return w("settings.reach.network", host=host)


def _tested(w, found):
    """A Test's answer as its one line on the page: {"ok", "text"}."""
    if found.get("ok"):
        kind = w("settings.kind." + (found.get("flavor") or found["kind"]))
        return {"ok": True, "text": w("settings.tested.ok", kind=kind, version=found.get("version", ""), ms=found["ms"],
                                      tls=w("settings.tested.tls") if found.get("tls") else "")}
    kind = w("settings.kind." + found["kind"]) if found.get("kind") else w("settings.database")
    if found.get("tls_problem"):
        # A certificate that does not check out, a client certificate asked for: its own words, the host named.
        return {"ok": False, "text": w("settings.tested.refused", kind=kind, reason=w(
            "tls." + found["tls_problem"], host=found.get("host", ""), why=found.get("reason", "")))}
    words = refusal_words(w, found)
    if words is not None:
        # A refusal the page has words of (signing in, a missing right, too old, another encoding), with the command
        # that does it where one does: in the reader's words. A database the account may make is no failure.
        return {"ok": found.get("sign_in_problem") == "no_database" and bool(found.get("may_make")),
                "text": w("settings.tested.refused", kind=kind, reason=words)}
    error = found.get("error") if found.get("error") in ("refused", "gone", "unsupported") else "other"
    return {"ok": False, "text": w("settings.tested." + error, kind=kind, reason=found.get("reason", ""))}


def _answers(site, running):
    """The database's lamp: True when the database this run opened answers now (SQLite's file read), None where the
    page cannot tell without a server's round trip."""
    if running["kind"] != "sqlite":
        return None
    import sqlite3
    try:
        connection = sqlite3.connect("file:%s?mode=ro" % running["path"], uri=True, timeout=1)
        try:
            connection.execute("SELECT 1").fetchone()
        finally:
            connection.close()
        return True
    except sqlite3.Error:
        return False


def _last_backup(site):
    """When the newest backup was made (seconds), or None for a folder with none."""
    from opendmt3.server.services import backups
    found = backups.all_backups(site.data_dir)
    return found[0]["at"] if found else None


def page(site, w, tested=None):
    """What the Server tab shows (admin_server.html), in the reader's words `w`: the four tiles of the first screen
    (overview), and behind each tile's Details its rows of facts: the database (its kind, where, its lamp, its last
    backup, what the next start opens), each listener (where it listens, who reaches it), the metrics (on or off,
    where, last read), the trusted authorities; a Test's line (tested), and the head's lines of what waits for the
    next start and of a switch that did not happen. Each change is a flow of its own in the sheet (server_flows)."""
    from opendmt3.server import switch
    settings = settings_of(site)
    m = model(site)
    values = {v["key"]: v for group in m["groups"].values() for v in group}
    running = m["database"]
    coming = next_database(site, settings)
    # The deployment's variables or flags that set the database: the whole of it when its address or its kind is
    # theirs (no Change then), else the fields they set show their name on the sheet.
    fixed = []
    for key in ("database.url",) + tuple("database." + n for n in DATABASE_MAIN + DATABASE_MORE):
        by = values[key].get("fixed_by")
        if by and by not in fixed:
            fixed.append(by)
    locked = bool(values["database.url"].get("fixed_by") or values["database.kind"].get("fixed_by"))
    # The running database's sentence for the page: its file's path breakable (_sentence).
    kind, rest = _sentence(w, running, page=True)
    notes, look = [], []
    if fixed:
        notes.append(w("settings.set_by", by=_together(w, fixed)))
    if coming is not None:
        coming_kind, coming_rest = _sentence(w, coming)
        notes.append(w("settings.next_start", what="%s %s" % (coming_kind, coming_rest)))
        # The last start's final copy that failed (switch.py): why, while the switch still waits.
        missed = switch.failed(site.data_dir)
        if missed:
            runner = getattr(site, "runner", None)
            text, command = switch_failed_words(w, missed, locked, site.data_dir, getattr(runner, "kind", None))
            look.append({"tone": "bad", "text": text, "code": command})
    server_next = (coming or running).get("kind", "sqlite") != "sqlite"
    database = {"kind": kind, "rest": rest, "notes": notes, "locked": locked, "answers": _answers(site, running),
                "last_backup": _last_backup(site),
                # Test: a server's (the one the next start opens).
                "can_test": server_next and (coming is None or "error" not in coming)}
    # The listeners: where each listens, who reaches it, its lamp (known for the game's port, the site's and the
    # admin's, which answer this page, and the operations port when the run has its listener).
    ops = getattr(site, "ops", False)
    # Whether the game server listens (presence: this process's in memory), None when that is not known.
    game_listening = presence.of(site).listening()
    # A split's services, each with its lamp from its rows of presence (this page is the admin service's own).
    services = split_services(site, w)
    # The layout (one process or apart) and the way to the other: the Network tile's sentence and its Details' row.
    layout = layout_view(site, w, running.get("kind"))
    # The cache (none by default): the Data tile's Cache row, and its words while it is away.
    cached = cache_view(site, w)
    listeners = []
    for key, host_key, port_key in LISTENERS:
        host = values[host_key].get("value") or values["game.host"].get("value")
        port = values[port_key].get("value")
        if not port:
            lamp = "off"
        elif key == "game":
            lamp = None if game_listening is None else ("on" if game_listening else "off")
        elif key == "ops":
            lamp = None if ops is False else ("on" if ops is not None and ops.listening() else "off")
        elif services and key == "site":
            # The site service of a split: as its rows of presence say.
            lamp = services[1]["lamp"]
        else:
            lamp = "on"
        waiting = []
        for k in (host_key, port_key):
            if "next_start" in values[k]:
                waiting.append("%s %s" % (w("settings.field.listen_" + k.split(".")[1]),
                                          values[k]["next_start"] if values[k]["next_start"] not in (None, "")
                                          else "-"))
        by = [values[k]["fixed_by"] for k in (host_key, port_key) if values[k].get("fixed_by")]
        listeners.append({"key": key, "words": w("settings.listen." + key), "lamp": lamp,
                          "where": "%s:%s" % (host, port) if port else w("settings.listen.off"),
                          "reach": _reach(w, host) if port else "",
                          "notes": ([w("settings.set_by", by=_together(w, by))] if by else [])
                          + ([w("settings.next_start", what=", ".join(waiting))] if waiting else [])})
    # The metrics, on the operations row: on or off, where, read with a token or not, last read.
    on = bool(values["metrics.enabled"].get("value"))
    port = values["ops.port"].get("value")
    host = str(values["ops.host"].get("value") or "")
    # One address the metrics are read at; a listener on every address (0.0.0.0, ::) has none to name: its port and
    # the path then (the row above says where it listens and who reaches it).
    address = "http://%s:%s/metrics" % ("[%s]" % host if ":" in host else host, port)
    everywhere = host in ("", "0.0.0.0", "::")
    metric_notes = []
    if values["metrics.enabled"].get("fixed_by"):
        metric_notes.append(w("settings.set_by", by=values["metrics.enabled"]["fixed_by"]))
    if "next_start" in values["metrics.enabled"]:
        metric_notes.append(w("settings.next_start", what=w("settings.metrics.on_short") if
                              values["metrics.enabled"]["next_start"] else w("settings.metrics.off")))
    read = getattr(ops, "last_scrape_at", None) if ops else None
    metrics = {"on": on, "lamp": "on" if on and ops else ("off" if not on else None),
               # The key turns the metrics to the other of what the next start takes.
               "next_on": not (values["metrics.enabled"]["next_start"] if "next_start" in values["metrics.enabled"]
                               else on),
               "text": ((w("settings.metrics.on_port", port=port) if everywhere else
                         w("settings.metrics.on", address=address)) if port else w("settings.metrics.no_port"))
               if on else w("settings.metrics.off"),
               "token": w("settings.metrics.token_set") if values["metrics.token"].get("set") else
               w("settings.metrics.token_none"),
               # Where they are read once on (the tile says it while they are off): by its port and path, words that
               # break on a phone's narrow fact where a whole address would not (the Network tile says who reaches it).
               "at": w("tile.monitoring.at.port", port=port) if port else w("tile.monitoring.at.none"),
               "last_read": read, "notes": metric_notes,
               "can_change": not (values["metrics.enabled"].get("fixed_by") and values["metrics.token"].get("fixed_by"))}
    parts = [w(words) for group, words in PARTS if any("next_start" in v for v in m["groups"].get(group, []))]
    restart = None
    if parts:
        restart = w("settings.restart_line", what=_together(w, parts))
        restart = restart[:1].upper() + restart[1:]
    out = {"database": database, "test": _tested(w, tested) if tested is not None else None,
           "listeners": listeners, "metrics": metrics, "restart": restart, "look": look, "trust": trust_view(site, w),
           # A split's services with their lamps (None in one process), and the layout they run in.
           "services": services, "layout": layout, "cache": cached}
    out["tiles"] = overview(w, out, running, coming, values)
    return out


def overview(w, p, running, coming, values):
    """The tab's first screen: an area a tile (the data, the network, the monitoring, the trusted authorities), each
    its icon, its lamp, one sentence of what is in use in plain words, two facts and the one key that changes it
    (opening its flow in the sheet: server_flows), the rows of facts behind its Details."""
    from opendmt3.server.web import wizard
    tiles = []
    # The data: what holds it, how big or where, its last backup and its folder; a change waiting, amber.
    d = p["database"]
    if running["kind"] == "sqlite":
        sentence = w("tile.data.sqlite", size=_size(running.get("bytes") or 0))
    else:
        sentence = w("tile.data.server", kind=w("settings.kind." + running["kind"]), host=running.get("host", ""),
                     port=running.get("port") or "", name=running.get("name") or "")
    # A fact: its name and its value (a moment the page says in its own way: when; the data folder: path).
    facts = [{"name": w("tile.data.backup"), "when": d["last_backup"], "value": None if d["last_backup"] else
              w("tile.none")}]
    lamp = "on" if d["answers"] is not False else "bad"
    if coming is not None and "error" not in coming:
        coming_kind, _ = _sentence(w, coming)
        facts.append({"name": w("tile.data.next"), "value": "%s %s" % (coming_kind, coming.get("host") or
                                                                         coming.get("path") or "")})
        lamp = "bad" if p["look"] else "wait"
    else:
        facts.append({"name": w("tile.data.folder"), "path": True})
    key = None
    if not d["locked"]:
        key = (w("tile.data.move") if running["kind"] == "sqlite" else w("tile.data.connect"),
               wizard.address("/admin/server", "database"))
    # A cache away: the tile amber, its words under the facts (the server reads from the database meanwhile).
    away = p["cache"]["away"]
    tiles.append({"key": "data", "icon": "data", "title": w("tile.data"), "lamp": "wait" if away and lamp == "on"
                  else lamp, "sentence": sentence, "facts": facts, "go": key,
                  "fixed": p["cache"]["text"] if away else (d["notes"][0] if d["locked"] and d["notes"] else None)})
    # The network: each listener's port, who reaches the site and the admin pages.
    listeners = {l["key"]: l for l in p["listeners"]}
    shown = [l for l in p["listeners"] if l["lamp"] != "off" or l["key"] != "ops"]
    # Each listener's name and port kept together (a no-break space): the sentence breaks between them alone, never
    # leaving a port at the start of a line without its name.
    ports = " · ".join("%s\u00a0%s" % (w("tile.network." + l["key"]), l["where"].rsplit(":", 1)[-1]) for l in shown)
    lamps = [l["lamp"] for l in p["listeners"] if l["lamp"] is not None and l["where"] != w("settings.listen.off")]
    fixed = all(values[port_key].get("fixed_by") for _, _, port_key in LISTENERS)
    facts = [{"name": w("tile.network.reach_site"), "value": listeners["site"]["reach"] or "-"},
             {"name": w("tile.network.reach_admin"), "value": listeners["admin"]["reach"] or "-"}]
    # A change waiting for the next start: the lamp amber, the second fact what comes (each port that changes).
    coming = []
    for key, host_key, port_key in LISTENERS:
        for k in (port_key, host_key):
            if "next_start" in values[k]:
                coming.append("%s %s" % (w("tile.network." + key), values[k]["next_start"] if values[k]["next_start"]
                                         not in (None, "") else "-"))
    if coming:
        facts[1] = {"name": w("tile.data.next"), "value": " · ".join(coming)}
    # A split's services, each with its lamp (the admin service's view of the others: services/presence.py).
    services = p.get("services")
    if services and any(s["lamp"] != "on" for s in services):
        lamps.append("off")
    tiles.append({"key": "network", "icon": "network", "title": w("tile.network"),
                  "lamp": "bad" if "off" in lamps else ("wait" if coming else "on"),
                  # The layout first: one process, or the services apart (each its lamp below).
                  "sentence": w("tile.network.sentence", layout=p["layout"]["words"], ports=ports),
                  "facts": facts, "services": services,
                  "go": None if fixed else (w("settings.change_ports"), wizard.address("/admin/server", "ports")),
                  "fixed": None})
    # The monitoring: on or off, where it is read, its token, when it was last read.
    m = p["metrics"]
    facts = [{"name": w("tile.monitoring.token"), "value": m["token"]},
             {"name": w("tile.monitoring.read"), "when": m["last_read"],
              "value": None if m["last_read"] else w("settings.metrics.not_read")}]
    # On or off waiting for the next start: the lamp amber, the second fact what comes.
    waiting = "next_start" in values["metrics.enabled"] or "next_start" in values["metrics.token"]
    if not m["on"] and not waiting:
        # Off, nothing to read yet: where they would be read and by what, instead of a token and a last read.
        facts = [{"name": w("tile.monitoring.at"), "value": m["at"]},
                 {"name": w("tile.monitoring.by"), "value": w("tile.monitoring.tools")}]
    if waiting:
        facts[1] = {"name": w("tile.data.next"), "value": w("tile.monitoring.on") if (
            values["metrics.enabled"]["next_start"] if "next_start" in values["metrics.enabled"] else m["on"]) else
            w("tile.monitoring.off")}
    tiles.append({"key": "monitoring", "icon": "gauge" if m["on"] else "gauge-off", "title": w("tile.monitoring"),
                  "lamp": "wait" if waiting else ("on" if m["on"] and m["lamp"] == "on" else
                                                  ("wait" if m["on"] else "quiet")),
                  "sentence": m["text"] if m["on"] else w("tile.monitoring.off"),
                  "facts": facts,
                  "go": (w("tile.monitoring.change") if m["on"] else w("tile.monitoring.turn_on"),
                         wizard.address("/admin/server", "metrics")) if m["can_change"] else None,
                  "fixed": None})
    # The trusted authorities: how many beside the system's, the one that ends first, the connections' own.
    t = p["trust"]
    states = [r["lamp"] for r in t["rows"] + t["own"]]
    lamp = "bad" if "bad" in states else ("wait" if "wait" in states else ("on" if states else "quiet"))
    ending = sorted((r for r in t.get("entries", [])), key=lambda e: e["not_after"])
    first = ending[0] if ending else None
    facts = [{"name": w("tile.trust.first_end"), "value": w(
        "tile.trust.day", day=clock_day(first["not_after"]), n=max(first.get("days_left", 0), 0))
        if first else w("tile.none")},
        {"name": w("tile.trust.own"), "value": w("tile.trust.own.n", n=len(t["own"])) if t["own"] else w("tile.none")}]
    if not t["rows"] and not t["own"]:
        # None added and no connection's own: what the tile is for, instead of two "none".
        facts = [{"name": w("tile.trust.added"), "value": w("tile.trust.none_yet")},
                 {"name": w("tile.trust.for"), "value": w("tile.trust.for.what")}]
    tiles.append({"key": "trust", "icon": "trust", "title": w("tile.trust"), "lamp": lamp,
                  "sentence": w("tile.trust.some", n=len(t["rows"])) if t["rows"] else w("tile.trust.none"),
                  "facts": facts,
                  "go": (w("tile.trust.add"), wizard.address("/admin/server", "trust")) if t["readable"] else None,
                  "fixed": None})
    return tiles


def trust_view(site, w):
    """The trusted authorities as the Server tab's group says them: each a lamp (green while valid, amber in its last
    30 days, pink once expired or not valid yet) and its facts (subject, issuer, valid until, the fingerprint), where it
    comes from (added here: removed in its row; the deployment's: its variable), then the connections' own authority
    files beside them. {"rows", "own", "readable": False without the cryptography package}."""
    import time as clock
    from opendmt3.server import trust
    settings = settings_of(site)
    rows, entries = [], []
    for entry in trust.authorities(site.data_dir, settings):
        rows.append(_authority_row(w, entry, clock.time()))
        if not entry.get("error"):
            entries.append(entry)
    own = []
    for entry in trust.own_authorities(settings):
        row = _authority_row(w, entry, clock.time())
        row["what"] = _own_words(w, entry)
        own.append(row)
        if not entry.get("error"):
            entries.append(entry)
    try:
        trust._x509()
        readable = True
    except trust.TrustError:
        readable = False
    # The most a file of authorities may hold (the Add sheet's upload box says a bigger one before sending it).
    return {"rows": rows, "own": own, "readable": readable, "most": trust.MOST_BYTES, "entries": entries}


def _own_words(w, entry):
    """Whose a connection's own authority file is, as its row's note says it, then the file: "PostgreSQL 데이터베이스의
    인증 기관 · /etc/opendmt3/db-ca.pem", "Corp AD 공급자의 인증 기관 · ..."; without the connection's name (a reader
    that gives none) the part alone, and a part with no word of its own by its code name."""
    from opendmt3.server.web import strings
    key = "trust.own.part." + entry["what"]
    part = w(key) if key in strings.TEXT else entry["what"]
    if entry.get("label"):
        return w("trust.own.named", label=entry["label"], part=part, path=entry["path"])
    return w("trust.own.unnamed", part=part, path=entry["path"])


def _authority_row(w, entry, now):
    """One authority's row: its lamp, its sentence and its notes."""
    if entry.get("error"):
        return {"subject": entry.get("shown_fingerprint") or "-", "lamp": "bad",
                "fact": w("trust.unreadable", why=entry["error"]), "notes": [], "fingerprint": entry.get("fingerprint"),
                "source": entry.get("source"), "by": entry.get("by")}
    day = clock_day(entry["not_after"])
    if entry["state"] == "expired":
        fact, lamp = w("trust.expired_on", day=day), "bad"
    elif entry["state"] == "not_yet":
        fact, lamp = w("trust.not_yet", day=clock_day(entry["not_before"])), "bad"
    elif entry["state"] == "soon":
        fact, lamp = w("trust.until_soon", day=day, n=max(entry["days_left"], 0)), "wait"
    else:
        fact, lamp = w("trust.until", day=day), "on"
    issuer = w("trust.self_signed") if entry.get("self_signed") else w("trust.issued_by", issuer=entry["issuer"])
    # The fingerprint may break after its colons only (a zero-width space after each): on a phone its second line
    # starts at a byte, its "…" kept with the last one (the API gives it plain).
    notes = ["%s · SHA-256 %s" % (issuer, entry["shown_fingerprint"].replace(":", ":\u200b"))]
    if entry.get("source") == "deployment":
        notes.append(w("settings.set_by", by=entry.get("by") or ""))
    if not entry.get("serial_ok", True):
        # A serial number outside RFC 5280 (a Samba domain's own authority): amber while it works, with the next step.
        notes.append(w("trust.serial", serial=entry.get("serial")))
        lamp = "wait" if lamp == "on" else lamp
    return {"subject": entry["subject"], "lamp": lamp, "fact": fact, "notes": notes,
            "fingerprint": entry["fingerprint"], "source": entry.get("source"), "by": entry.get("by")}


def clock_day(moment):
    import time as clock
    return clock.strftime("%Y-%m-%d", clock.gmtime(moment))
