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
from opendmt3.server.services import sources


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
        if field not in ("kind", "host", "port", "name", "user", "password", "tls", "tls_ca"):
            raise settings_mod.SettingsError("a database's Test takes kind, host, port, name, user, password, tls and"
                                             " tls_ca; %s is none of them" % field, "database." + field)
        current[field] = value
    kind = current.get("kind") or "sqlite"
    if kind == "sqlite":
        raise settings_mod.SettingsError("SQLite's file needs no test: it is the data folder's", "database.kind")
    return dbconfig.Config(kind, host=current.get("host"), port=current.get("port"), name=current.get("name"),
                           user=current.get("user"), password=current.get("password"),
                           tls=current.get("tls") or "prefer", tls_ca=current.get("tls_ca"), pool_wait=5,
                           connect_timeout=10)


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
            if refusal:
                out.update(ok=False, error="unsupported", reason=refusal, ms=round((clock() - started) * 1000))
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
    finally:
        database.close()
    return out


def _encrypted(connection):
    """Whether the connection's link is TLS: its driver's socket (PyMySQL's _sock, pg8000's _usock) is a TLS one."""
    import ssl
    raw = connection._raw_now()
    return any(isinstance(getattr(raw, name, None), ssl.SSLSocket) for name in ("_sock", "_usock"))


# The database's fields on the Change sheet, in its two groups (Where, Who), as the settings name them.
WHERE_FIELDS = ("kind", "host", "port", "name")
WHO_FIELDS = ("user", "password", "tls", "tls_ca")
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


def copy_view(site, w):
    """The Copy sheet: the database running now and the one the next start opens, each as its row says it, and what
    the target holds of openDMT3's now (read without changing it; its words when it does not answer)."""
    from opendmt3.server.db import copy as dbcopy
    settings = settings_of(site)
    coming = next_database(site, settings)
    if coming is None or "error" in coming:
        return None
    running = database_state(site, settings)
    view = {"from": _sentence(w, running), "to": _sentence(w, coming), "rows": None, "error": None}
    try:
        held = dbcopy.holds(next_config(site))
        view["rows"] = held["rows"]
        view["holds"] = (w("settings.copy.holds", rows="{:,}".format(held["rows"]), version=held["version"])
                         if held["rows"] else w("settings.copy.empty"))
    except (errors.Error, OSError) as e:
        view["error"] = w("settings.copy.unreachable", reason=str(e))
    return view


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


def _sentence(w, state):
    """A database as its row says it: the kind (in bold on the page) and the rest of the sentence."""
    if "error" in state:
        return w("settings.db.unreadable"), state["error"]
    kind = w("settings.kind." + state["kind"])
    if state["kind"] == "sqlite":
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
    error = found.get("error") if found.get("error") in ("refused", "gone", "unsupported") else "other"
    return {"ok": False, "text": w("settings.tested." + error, kind=kind, reason=found.get("reason", ""))}


def page(site, w, typed=None, tested=None, edit=None):
    """What the Server tab's settings part shows (admin_server.html), in the reader's words `w`: the database's row
    (its sentence, where the deployment sets it, what the next start opens, its actions), the Change sheet's fields
    (typed: what the form held, never a password), a Test's line (tested: test_database's answer), the listeners
    and the metrics, and the line saying what waits for the next start."""
    settings = settings_of(site)
    m = model(site)
    values = {v["key"]: v for group in m["groups"].values() for v in group}
    running = m["database"]
    coming = next_database(site, settings)
    # The deployment's variables or flags that set the database: the whole of it when its address or its kind is
    # theirs (no Change then), else the fields they set show their name on the sheet.
    fixed = []
    for key in ("database.url", "database.kind", "database.host", "database.port", "database.name", "database.user",
                "database.password", "database.tls", "database.tls_ca", "database.pool"):
        by = values[key].get("fixed_by")
        if by and by not in fixed:
            fixed.append(by)
    locked = bool(values["database.url"].get("fixed_by") or values["database.kind"].get("fixed_by"))
    kind, rest = _sentence(w, running)
    notes = []
    if fixed:
        notes.append(w("settings.set_by", by=_together(w, fixed)))
    if coming is not None:
        coming_kind, coming_rest = _sentence(w, coming)
        notes.append(w("settings.next_start", what="%s %s" % (coming_kind, coming_rest)))
        # The last start's final copy that failed (switch.py): why, while the switch still waits.
        from opendmt3.server import switch
        missed = switch.failed(site.data_dir)
        if missed:
            notes.append(w("settings.switch_failed", to=missed.get("to", ""), why=missed.get("why", "")))
    server_next = (coming or running).get("kind", "sqlite") != "sqlite"
    database = {"kind": kind, "rest": rest, "notes": notes, "locked": locked,
                # Test: a server's (the one the next start opens); Change: the page's unless the deployment's;
                # Copy: while the next start opens another database than this one (the time to move the data).
                "can_test": server_next and (coming is None or "error" not in coming),
                "can_change": not locked,
                "can_copy": coming is not None and "error" not in coming}
    fields = []
    for group, names in (("where", WHERE_FIELDS), ("who", WHO_FIELDS)):
        for name in names:
            v = values["database." + name]
            secret = v["kind"] == "secret"
            if secret:
                current = None
                is_set = (v["next_start"] if "next_start" in v else {"set": v.get("set")})["set"]
            else:
                current = v["next_start"] if "next_start" in v else v.get("value")
                is_set = None
                if typed is not None and name in typed:
                    current = typed[name]
            fields.append({"group": group, "name": name, "words": w("settings.field." + name),
                           "value": "" if current is None else current, "choices": v.get("choices"),
                           "secret": secret, "set": is_set, "fixed_by": v.get("fixed_by")})
    # An empty port is the kind's own: the placeholder says which (PostgreSQL's while the kind is still SQLite).
    kind_now = next((f["value"] for f in fields if f["name"] == "kind"), "") or "sqlite"
    for f in fields:
        if f["name"] == "port":
            f["placeholder"] = str(dbconfig.PORTS.get(kind_now, dbconfig.PORTS["postgresql"]))
    listeners = []
    for key, host_key, port_key in LISTENERS:
        host = values[host_key].get("value") or values["game.host"].get("value")
        port = values[port_key].get("value")
        waiting = []
        for k in (host_key, port_key):
            if "next_start" in values[k]:
                waiting.append("%s %s" % (w("settings.field.listen_" + k.split(".")[1]),
                                          values[k]["next_start"] if values[k]["next_start"] not in (None, "")
                                          else "-"))
        by = [values[k]["fixed_by"] for k in (host_key, port_key) if values[k].get("fixed_by")]
        listeners.append({"key": key, "words": w("settings.listen." + key),
                          "where": "%s:%s" % (host, port) if port else w("settings.listen.off"),
                          "reach": _reach(w, host) if port else "",
                          "notes": ([w("settings.set_by", by=_together(w, by))] if by else [])
                          + ([w("settings.next_start", what=", ".join(waiting))] if waiting else [])})
    on = bool(values["metrics.enabled"].get("value"))
    ops = values["ops.port"].get("value")
    address = "http://%s:%s/metrics" % (values["ops.host"].get("value"), ops)
    notes = []
    if values["metrics.enabled"].get("fixed_by"):
        notes.append(w("settings.set_by", by=values["metrics.enabled"]["fixed_by"]))
    if "next_start" in values["metrics.enabled"]:
        notes.append(w("settings.next_start", what=w("settings.metrics.on_short") if
                       values["metrics.enabled"]["next_start"] else w("settings.metrics.off")))
    metrics = {"on": on, "text": (w("settings.metrics.on", address=address) if ops else w("settings.metrics.no_port"))
               if on else w("settings.metrics.off"),
               "token": w("settings.metrics.token_set") if values["metrics.token"].get("set") else
               w("settings.metrics.token_none"),
               "notes": notes, "can_switch": not values["metrics.enabled"].get("fixed_by"),
               "next_on": not (values["metrics.enabled"]["next_start"] if "next_start" in values["metrics.enabled"]
                               else on)}
    parts = [w(words) for group, words in PARTS if any("next_start" in v for v in m["groups"].get(group, []))]
    restart = None
    if parts:
        what = _together(w, parts)
        restart = w("settings.restart_line", what=what)
        restart = restart[:1].upper() + restart[1:]
    return {"database": database, "fields": fields, "test": _tested(w, tested) if tested is not None else None,
            "edit": edit if (edit != "database" or not locked) else None, "listeners": listeners,
            "metrics": metrics, "restart": restart, "copying": copy_view(site, w) if edit == "copy" else None}
