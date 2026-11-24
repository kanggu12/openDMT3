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
    config = settings_mod.database_config(settings)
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
    """Keep `changes` ({key: value or None}): settings.SettingsError when the model refuses them. Returns the keys that
    wait for the next start."""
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
            out["version"] = words[1] if config.kind == "postgresql" else words[2]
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
