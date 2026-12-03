"""The start that changes the database: the final copy, made by the start itself before anything is served,
so no play is lost to a switch.

The data folder keeps which database the last run served from (`database.json`: its kind and its address without a
password). A start whose settings name another one, while the last run served from the data folder's SQLite file,
first copies that file into the new database (db/copy.py, through a backup of it: nothing writes to it now, as
nothing is served yet), checks each table's rows on both sides, and only then opens the new one. When the final copy
fails, the start opens the SQLite file as before and keeps why (`database-switch.json`), which the Server tab says;
the next start tries again.

A target that holds openDMT3's data already is replaced only when the owner said so, ticking Replace in the Server
tab's Copy (a dry run of this same copy: `database-replace.json` names the target it was ticked for).

A database is the same one by its place alone (its server and its name, or the file): another account, other TLS, more
connections are the same data reached another way, opened with nothing copied. Once the server serves from a database
server, its data is moved with that server's own tools: a start whose settings name another database server opens it
when it holds openDMT3's data, and refuses an empty one (a name mistyped, a move not made yet), which would be a server
with no players.
"""

import contextlib
import json
import logging
import os
import sqlite3
import time

from opendmt3.core.errors import Worded
from opendmt3.server import settings as settings_mod
from opendmt3.server.db import config as dbconfig
from opendmt3.server.db import errors as db_errors
from opendmt3.server.services import files

# The files in the data folder: the database the last run served from, why the last switch failed, and the target
# a Replace was ticked for.
IN_USE, FAILED, REPLACE = "database.json", "database-switch.json", "database-replace.json"

log = logging.getLogger("opendmt3.server")


class SwitchError(Worded):
    """A switch the start cannot make (from a server database to an empty one, or back to SQLite), in words with the
    way on: the server does not start on a database whose data it could not bring along."""


def _path(data, name):
    return os.path.join(data, name)


def _read(data, name):
    try:
        return json.loads(files.read(_path(data, name)).decode("utf-8"))
    except (OSError, ValueError):
        return None


def _write(data, name, value):
    """A small file of the data folder, its owner's alone (files.put: a split's services each write it at their start at
    the same moment)."""
    files.put(_path(data, name), json.dumps(value))


def _remove(data, name):
    try:
        files.take_away(_path(data, name))
    except FileNotFoundError:
        pass


def sqlite_file(data):
    return os.path.join(os.path.abspath(data), "openDMT3.sqlite")


def in_use(data):
    """The database the last run served from, {"kind", "address"}, or None for a data folder that has none (a new
    one). A folder from before this file: its SQLite file, when it has one."""
    found = _read(data, IN_USE)
    if found is not None:
        return found
    if os.path.isfile(sqlite_file(data)):
        return {"kind": "sqlite", "address": sqlite_file(data)}
    return None


def _address(config):
    return config.path if config.kind == "sqlite" else config.shown()


def _url(config):
    """The address as a command takes it: without shown()'s note on the password (the command reads the password from
    the environment, as the server does)."""
    return bare(_address(config))


def bare(address):
    """An address as recorded (shown()'s, with its note on the password) as a command takes it: without the note."""
    for note in (" (password set)", " (no password)"):
        if address.endswith(note):
            return address[:-len(note)]
    return address


def same(last, config):
    """True when the database recorded (in_use()'s) is the one `config` names: the same server and name, or the same
    file, whatever the account, the encryption or the connections."""
    if last["kind"] == "sqlite":
        recorded = dbconfig.Config("sqlite", path=last["address"])
    else:
        try:
            recorded = dbconfig.parse(bare(last["address"]))
        except dbconfig.ConfigError:
            # An address this version cannot read: the same only letter for letter.
            return last["kind"] == config.kind and last["address"] == _address(config)
    return recorded.same_place(config)


def record(data, config):
    """This run serves from `config`: the next start compares its settings with it."""
    _write(data, IN_USE, {"kind": config.kind, "address": _address(config)})


def failed(data):
    """Why the last start did not switch, {"to", "why", "at", "url", "user", "name"}, with a refusal's "code" and
    "values" (the layer's: a target that holds data, a first start's, a dialect's; "gone" for no answer), or None.
    `why` is the log's English; a record of an older version has no code."""
    return _read(data, FAILED)


def allow_replace(data, config):
    """The owner ticked Replace for this target (the Server tab's Copy): the switch may replace what it holds."""
    _write(data, REPLACE, {"to": _address(config)})


def _replace_allowed(data, config):
    """Whether a Replace was ticked for this target, by its place: the start's own settings may reach it another way
    (more connections, the password apart) than the Copy that asked."""
    found = _read(data, REPLACE)
    if not found or not found.get("to"):
        return False
    to = found["to"]
    return same({"kind": "sqlite" if "://" not in to else config.kind, "address": to}, config)


def moves(data, settings):
    """The database server the next start looks at before it opens it (a db.config.Config): the one it moves the data
    folder's SQLite file into, or another one than the last run's. None: nothing to look at (the same database, a new
    data folder, or SQLite)."""
    wanted, last = settings_mod.database_config(settings), in_use(data)
    return wanted if wanted.kind != "sqlite" and last is not None and not same(last, wanted) else None


def file_in_use(path):
    """Whether another connection has SQLite's file open (a server that serves from it, whichever container or user it
    runs in): the file asked for alone, which SQLite gives no one while another has it. False for a file not there."""
    if not os.path.isfile(path):
        return False
    probe = sqlite3.connect(path, timeout=0.5, isolation_level=None)
    try:
        probe.execute("PRAGMA locking_mode = EXCLUSIVE")
        probe.execute("BEGIN IMMEDIATE")
        probe.execute("ROLLBACK")
        return False
    except sqlite3.OperationalError as e:
        # Anything else (a file that cannot be written) is the switch's own to say.
        return db_errors.retryable(e)
    finally:
        probe.close()


def _was_empty(last, wanted):
    """Whether the database the last run served from holds nothing: a first start on a database named by mistake, say.
    Asked of it as it was recorded, with the password the settings have now (none is recorded); False when it does not
    answer, or not to that."""
    from opendmt3.server.db import copy as dbcopy
    try:
        config = dbconfig.parse(bare(last["address"]), password=wanted.password)
        # Its certificate is checked by the authorities the settings have now, as the new one's.
        config.tls_cadata = wanted.tls_cadata
        found = dbcopy.holds(config)
    except (dbconfig.ConfigError, db_errors.Error, OSError, ValueError) as e:
        log.info("the last run's database (%s) was not looked at: %s", bare(last["address"]), e)
        return False
    return not found["rows"]


def moved_elsewhere(last, wanted):
    """The start's words about a database server given in the place of the one the last run served from (`last`), when
    it holds openDMT3's data: the owner moved it there. Nothing to say when neither holds any: the server starts anew on
    the one named now. SwitchError when that one alone holds none, or when the settings name SQLite's file, whose data
    is of before the move."""
    was = bare(last["address"])
    if wanted.kind == "sqlite":
        raise SwitchError("the players and plays are in %s (the last run), and the settings now name the data folder's "
                          "SQLite file, which has none made since: set the database back. To leave that database, "
                          "download a backup, start a server on a new data folder and restore it there" % was,
                          "error.switch.to_file", was=was)
    from opendmt3.server.db import copy as dbcopy
    rows = dbcopy.holds(wanted)["rows"]
    if not rows:
        if _was_empty(last, wanted):
            return None
        raise SwitchError("the players and plays are in %s (the last run), and %s, which the settings now name, has "
                          "none: set the database back, or move the data there first with that database's own tools. "
                          "To start anew there without them, remove %s from the data folder"
                          % (was, _url(wanted), IN_USE), "error.switch.empty", was=was, to=_url(wanted), file=IN_USE)
    said = "Serves from %s now, which holds %d rows (the last run: %s)." % (_url(wanted), rows, was)
    log.info("%s", said)
    return said


def at_start(data, settings, copy=None):
    """The database this start opens (a db.config.Config), after the final copy when its settings change the
    database; the start's words about it (a line for the log and the banner, or None). SwitchError for a switch
    that cannot be made here."""
    wanted = settings_mod.database_config(settings)
    last = in_use(data)
    if last is None or same(last, wanted):
        return wanted, None
    if last["kind"] != "sqlite":
        return wanted, moved_elsewhere(last, wanted)
    old = dbconfig.Config("sqlite", path=last["address"])
    if copy is None:
        from opendmt3.server.db import copy as dbcopy
        copy = dbcopy.copy
    from opendmt3.server.services import backups
    started = time.monotonic()
    name = None
    try:
        # Through the backup format, as the Server tab's dry run: a backup of the file (kept in the Backups list), then
        # its rows into the new database, counted on both sides. The old backups stay until the switch is made.
        name = backups.make(old.path, data, tidy=False)
        # A file an older openDMT3 wrote (updated and given a database server at one time) is brought up to this
        # version in a copy first: the rows of another version's tables are never copied.
        with backups.at_this_version(data, name) as current:
            result = copy(current, wanted, replace=_replace_allowed(data, wanted))
    except Exception as e:  # noqa: BLE001 - any failure leaves the start on the file it served from
        why = str(e) or type(e).__name__
        if name is not None:
            # The file is served from as it was, so this backup of it says nothing new: kept, a server started again
            # and again while its database refuses it would push the owner's own backups out of the list.
            with contextlib.suppress(OSError, backups.BackupError):
                backups.delete(data, name)
        # The log's English, and a refusal's own code and values (the layer's: a target that holds data, a first
        # start's, a dialect's) for the Server tab to say it in the reader's words.
        failure = {"to": _address(wanted), "why": why, "at": int(time.time()),
                   # The address as a command takes it, its account and its database, for the page's words.
                   "url": _url(wanted), "user": wanted.user or "", "name": wanted.name or ""}
        if isinstance(e, db_errors.Gone):
            # The server did not answer (lost, refused, starting): said as such, whatever the driver's code.
            failure.update(code="gone", values={})
        elif isinstance(e, db_errors.Error) and e.code:
            failure.update(code=e.code, values=e.values)
        _write(data, FAILED, failure)
        log.warning("the database was not switched to %s: %s; the server runs on %s", _address(wanted), why,
                    old.path)
        return old, "Not switched to %s: %s. Running on %s." % (_address(wanted), why, old.path)
    _remove(data, FAILED)
    _remove(data, REPLACE)
    record(data, wanted)
    backups.prune(data)
    said = "Switched to %s: %d rows copied in %.1f s (backup %s)." % (_address(wanted), result["rows"],
                                                                     time.monotonic() - started, name)
    log.info("%s", said)
    return wanted, said


def try_copy(data, target, replace=False):
    """The dry run of the switch's copy, as the Server tab's Copy and --copy-database make it: a backup of the data
    folder's SQLite file (kept in the Backups list), its rows put into `target` and counted on both sides, then none of
    them kept (db/copy.py). replace: the switch may replace what `target` holds (kept for the start). The copy's
    answer with the backup's name."""
    from opendmt3.server.db import copy as dbcopy
    from opendmt3.server.services import backups
    from opendmt3.server.services import progress
    progress.step("backup")
    name = backups.make(sqlite_file(data), data)
    # As the start's own copy: an older openDMT3's file brought up to this version first (a command run before the
    # server's first start of this version).
    with backups.at_this_version(data, name) as current:
        result = dbcopy.copy(current, target, replace=replace, dry_run=True)
    if replace:
        allow_replace(data, target)
    return dict(result, backup=name)


def state(data, settings):
    """The switch's state, as --database-state says it: the database the last run served from, the one the settings
    name for the next start (no password), whether that start switches, why the last one did not, and the target a
    Replace was ticked for. {"in_use", "next", "switches", "failed", "replace_for"}."""
    last = in_use(data)
    try:
        wanted = _address(settings_mod.database_config(settings))
        kind = settings_mod.database_config(settings).kind
    except dbconfig.ConfigError as e:
        wanted, kind = "(none: %s)" % e, None
    # A copy is made from the SQLite file alone (at_start).
    switches = (last is not None and kind is not None and last["kind"] == "sqlite"
                and not same(last, settings_mod.database_config(settings)))
    replace = _read(data, REPLACE)
    return {"in_use": last, "next": {"kind": kind, "address": wanted}, "switches": switches,
            "failed": failed(data), "replace_for": replace.get("to") if replace else None}
