"""The Server tab's changes, each a flow of the wizard (web/wizard.py) in the sheet docked to the window's edge: moving
the data to a database server (or changing the connection to the one in use), the ports, the monitoring, and a
trusted authority added. Each step does what the tab's facts and the API's twins do (server_tab, settings, trust,
insights.start_copy): the flows add no change of their own, only its order, one question at a time.

FLOWS names them for the page's address (?flow=); open_view and post_step are what admin.py calls.
"""

import secrets
import time

from opendmt3.server import settings as settings_mod
from opendmt3.server import switch, trust
from opendmt3.server.db import config as dbconfig
from opendmt3.server.services import presence
from opendmt3.server.web import server_tab, wizard

# The page the sheet opens over.
BASE = "/admin/server"
# The database's connection fields a flow asks: the server's step shows the first ones, its encryption's under
# Advanced; the connections and the waits are folded on the last step before the change is kept (no step shows more
# than ten fields at once).
WHERE = ("host", "port", "name", "user", "password")
ENCRYPTION = ("tls", "tls_ca", "tls_cert", "tls_key")
TUNING = ("pool", "pool_wait", "connect_timeout")
ADVANCED = ENCRYPTION + TUNING
# A new server database's name and user, before anything is typed.
DEFAULT_NAME = DEFAULT_USER = "opendmt3"
# Seconds a check's answer is reused for the same values (a page drawn again after a failed answer, Back then Next).
CHECK_SECONDS = 60.0
# The code's letters a row of the box to copy holds on a phone's sheet (390 px wide): a wrapped command's rows by it,
# for a browser that does not size the box to its words.
CODE_ROW = 40


# ------------------------------------------------------------------------------------------- shared parts

def _settings(ctx):
    return server_tab.settings_of(ctx.site)


def _values(ctx):
    """Every setting as the page reads it ({key: its view}: value, next_start, fixed_by, set)."""
    model = server_tab.model(ctx.site)
    return {v["key"]: v for group in model["groups"].values() for v in group}


def _kept(values, key):
    """A setting's value as the next start takes it (a change waiting, else the value now)."""
    v = values[key]
    return v["next_start"] if "next_start" in v else v.get("value")


def _field(ctx, key, kind="text", width=None, value=None, placeholder=None, hint=None, choices=None, words=None):
    """One field of a step, as _wizard.html draws it: its setting's words (or `words`), what is typed so far (a
    secret's never), and what was wrong with it."""
    name = key.split(".", 1)[1] if "." in key else key
    return {"key": key, "name": name, "kind": kind, "width": width, "words": words or ctx.w("settings.field." +
                                                                                          key.replace(".", "_")),
            "value": "" if value is None or kind in ("secret", "pem") else value, "placeholder": placeholder,
            "hint": hint, "choices": choices, "error": ctx.errors.get(key)}


def _read(ctx, key, value):
    """A field's value as its setting takes it (settings.Setting.read), or SettingsError with the reader's words of
    what it takes (the setting's own are the log's English)."""
    setting = settings_mod.REGISTRY[key]
    try:
        return setting.read(value)
    except settings_mod.SettingsError as e:
        if setting.kind == "int" and setting.low is not None and setting.high is not None:
            words = ctx.w("flow.field.int", low=setting.low, high=setting.high)
        elif setting.kind == "int":
            words = ctx.w("flow.field.number")
        elif setting.kind == "pem":
            words = ctx.w("flow.field.pem")
        elif setting.kind == "choice":
            words = ctx.w("flow.field.choice")
        else:
            words = str(e)
        raise settings_mod.SettingsError(words, key) from None


def _keep(ctx, changes, what):
    """Keep `changes` as the tab's own keys do (server_tab.change: refused whole in words), the change log's line
    after it. {} once kept, else {"base": why}."""
    from opendmt3.server.web.common import _log_change
    try:
        server_tab.change(ctx.site, changes)
    except settings_mod.SettingsError as e:
        return {"base": str(e)}
    # The change log's own shape (log.change.settings): the keys, never a value.
    _log_change(ctx.site, ctx.user["login_id"], "changed the settings %s" % ", ".join(sorted(changes)))
    return {}


def _trust(ctx, pem):
    """Keep the authorities in `pem` (trust.add), the change log's line after it: their facts, or TrustError."""
    from opendmt3.server.web.common import _log_change
    added = trust.add(ctx.site.data_dir, pem)
    _log_change(ctx.site, ctx.user["login_id"], "trusted the authority %s" % ", ".join(a["subject"] for a in added))
    return added


def _connected(ctx):
    """How many cabinets are connected now (the game server's live links that said who they are)."""
    return presence.of(ctx.site).online()


def _at_start(ctx, lines):
    """A review's model of a change the next start makes: its lines under "at the next start", and what the restart
    does to the cabinets connected now (none said when none is)."""
    n = _connected(ctx)
    return {"at": ctx.w("flow.will.at_start"), "lines": lines,
            "note": ctx.w("flow.will.cabinets", n=n) if n else None}


def _restart(ctx):
    """Whether the one that started the server can restart it from these pages (the done step's key)."""
    runner = getattr(ctx.site, "runner", None)
    return bool(runner is not None and hasattr(runner, "can") and runner.can("restart") and not runner.asked)


# ------------------------------------------------------------------------------------------- the database

def _running(ctx):
    return server_tab.database_state(ctx.site, _settings(ctx))


def _on_server(ctx):
    """Running on a database server: the flow changes the connection to it (the switching start copies only the data
    folder's SQLite file: switch.py), its kind kept and nothing copied."""
    return _running(ctx)["kind"] != "sqlite"


def _kind(ctx):
    """The kind the draft moves to (the one running when on a server)."""
    if _on_server(ctx):
        return _running(ctx)["kind"]
    return ctx.values.get("kind")


def _db_start(ctx):
    """The draft's first values: the connection the next start opens when it is a server's, else a new one's."""
    values = _values(ctx)
    if ctx.values.get("started"):
        return
    ctx.values["started"] = True
    kept_kind = _kept(values, "database.kind") or "sqlite"
    if kept_kind != "sqlite" or _on_server(ctx):
        ctx.values["kind"] = kept_kind if kept_kind != "sqlite" else _running(ctx)["kind"]
        for name in WHERE + ADVANCED:
            key = "database." + name
            if values[key]["kind"] not in ("secret", "pem"):
                found = _kept(values, key)
                if found not in (None, ""):
                    ctx.values[name] = found


def kind_content(ctx):
    _db_start(ctx)
    running = _running(ctx)["kind"]
    chosen = ctx.values.get("kind")
    choices = []
    # This PC's file first, as the one in use; then the two kinds of server the data can move to.
    choices.append({"value": "sqlite", "icon": "file", "title": ctx.w("flow.db.card.sqlite"),
                    "fact": ctx.w("flow.db.card.sqlite.fact"), "needs": ctx.w("flow.db.card.sqlite.needs"),
                    "current": running == "sqlite", "chosen": False, "off": True})
    # The oldest release of each taken, as its refusal at the checks says it (db/postgresql.py, db/mysql.py).
    from opendmt3.server.db import mysql, postgresql
    oldest = {"version": str(postgresql.OLDEST // 10000), "mysql": mysql.shown_version(mysql.OLDEST["mysql"]),
              "mariadb": mysql.shown_version(mysql.OLDEST["mariadb"])}
    for value, icon in (("postgresql", "server"), ("mysql", "server")):
        choices.append({"value": value, "icon": icon, "title": ctx.w("flow.db.card." + value),
                        "fact": ctx.w("flow.db.card.%s.fact" % value, **oldest),
                        "needs": ctx.w("flow.db.card.server.needs"),
                        "current": False, "chosen": chosen in ((value, "mariadb") if value == "mysql" else (value,)),
                        "off": False})
    return {"field": "kind", "choices": choices}


def kind_accept(ctx, form):
    chosen = form.get("kind")
    if chosen not in ("postgresql", "mysql"):
        return {"base": ctx.w("flow.db.choose")}
    before = ctx.values.get("kind")
    # A mariadb:// kind kept stays MariaDB's when its card is chosen again.
    ctx.values["kind"] = "mariadb" if chosen == "mysql" and before == "mariadb" else chosen
    if before and before != ctx.values["kind"] and ctx.values.get("port") == dbconfig.PORTS.get(before):
        # The other kind's port typed by default goes with it.
        ctx.values.pop("port", None)
    return {}


def where_content(ctx):
    _db_start(ctx)
    kind = _kind(ctx)
    values = _values(ctx)
    v = ctx.values
    password_kept = values["database.password"].get("set") or (values["database.password"].get("next_start") or {}).get("set")
    fields = [
        [_field(ctx, "database.host", value=v.get("host"), placeholder="db.example.lan"),
         _field(ctx, "database.port", "int", "port", value=v.get("port") or dbconfig.PORTS.get(kind))],
        [_field(ctx, "database.name", value=v.get("name") or DEFAULT_NAME)],
        [_field(ctx, "database.user", value=v.get("user") or DEFAULT_USER),
         _field(ctx, "database.password", "secret", hint=ctx.w("settings.password.set") if (
             v.get("password") or password_kept) else None)]]
    tls_choices = [{"value": c, "words": ctx.w("settings.tls_short." + c)} for c in dbconfig.TLS_MODES]
    advanced = [
        _field(ctx, "database.tls", "choice", value=v.get("tls") or "prefer", choices=tls_choices),
        _field(ctx, "database.tls_ca", value=v.get("tls_ca"), placeholder="/etc/ssl/db-ca.pem",
               hint=ctx.w("flow.db.tls_ca.hint")),
        _field(ctx, "database.tls_cert", "pem", hint=ctx.w("settings.pem.none")),
        _field(ctx, "database.tls_key", "secret")]
    asked = any(f["error"] for f in advanced) or bool(ctx.draft.asked & set(ENCRYPTION))
    return {"groups": fields, "advanced": advanced, "advanced_open": asked,
            "advanced_said": ctx.w("flow.db.advanced", tls=ctx.w("settings.tls." + (v.get("tls") or "prefer"))),
            "address": _field(ctx, "database.address", words=ctx.w("flow.db.address"),
                              placeholder="%s://%s@db.example.lan:%s/%s" % (
                                  "postgresql" if kind == "postgresql" else "mysql", DEFAULT_USER,
                                  dbconfig.PORTS.get(kind), DEFAULT_NAME)),
            "kind_name": dbconfig.NAMES.get(kind, kind)}


def where_accept(ctx, form):
    errors = {}
    v = ctx.values
    pasted = (form.get("database.address") or "").strip()
    if pasted:
        # A whole address: its fields, the password with them when it holds one.
        try:
            found = dbconfig.parse(pasted)
        except (dbconfig.ConfigError, ValueError) as e:
            return {"database.address": str(e)}
        if not _on_server(ctx) and found.kind in ("postgresql", "mysql", "mariadb"):
            v["kind"] = found.kind
        for name in ("host", "port", "name", "user", "password"):
            value = getattr(found, name, None)
            if value not in (None, ""):
                v[name] = value
        if found.tls:
            v["tls"] = found.tls
    for name in WHERE + ADVANCED:
        key = "database." + name
        if key not in form or pasted and name in ("host", "port", "name", "user", "password"):
            continue
        value = (form.get(key) or "").strip() if name not in ("tls_cert", "tls_key") else form.get(key) or ""
        setting = settings_mod.REGISTRY[key]
        if value == "" and (setting.secret or setting.kind == "pem"):
            # A secret or a PEM left empty keeps the one typed before (or kept).
            continue
        if value == "":
            v.pop(name, None)
            continue
        try:
            v[name] = _read(ctx, key, value)
        except settings_mod.SettingsError as e:
            errors[key] = str(e)
            if name in ADVANCED:
                ctx.draft.asked.add(name)
    for name in ("host", "name", "user"):
        if not v.get(name) and "database." + name not in errors:
            errors["database." + name] = ctx.w("flow.db.needed", what=ctx.w("settings.field.database_" + name))
    if (v.get("tls_cert") or v.get("tls_key")) and "database.tls_key" not in errors:
        # A client certificate and its key go together: each typed one checked with the other (the one kept when only
        # one is typed), before anything connects with them.
        kept = server_tab._fresh(_settings(ctx))
        cert = v.get("tls_cert") or kept.get("database.tls_cert")
        key = v.get("tls_key") or kept.get("database.tls_key")
        if cert and key:
            try:
                trust.check_pair(cert, key)
            except trust.TrustError as e:
                errors["database.tls_key"] = (ctx.w("trust." + e.code) if e.code == "key_mismatch" else
                                              ctx.w("trust.unreadable_pem", why=str(e)))
                ctx.draft.asked.update(("tls_cert", "tls_key"))
                v.pop("tls_key", None)
    return errors


def _given(ctx):
    """The draft's connection as server_tab.test_database takes it ({field: value}, a secret only when typed)."""
    v = ctx.values
    given = {"kind": _kind(ctx)}
    for name in WHERE + ADVANCED:
        if v.get(name) not in (None, ""):
            given[name] = v[name]
    given.setdefault("name", DEFAULT_NAME)
    given.setdefault("user", DEFAULT_USER)
    return given


def _config(ctx):
    """The draft's connection as a db.config.Config (the copy's try goes there), the kept password when none typed."""
    return server_tab._pending(_settings(ctx), _given(ctx))


def _signature(ctx):
    return repr(sorted(_given(ctx).items()))


def _run_checks(ctx, again=False):
    """The connection tried (server_tab.test_database) and what it holds (copy.holds): kept in the draft for
    CHECK_SECONDS for the same values."""
    found = ctx.draft.results.get("check")
    if found and not again and found["signature"] == _signature(ctx) and time.monotonic() - found["at"] < CHECK_SECONDS:
        return found
    tested = server_tab.test_database(ctx.site, _given(ctx))
    holds = None
    if tested.get("ok"):
        from opendmt3.server.db import copy as dbcopy
        try:
            holds = dbcopy.holds(_config(ctx))
        except Exception as e:  # noqa: BLE001  (any refusal: said as the row's words)
            holds = {"error": str(e)}
    found = ctx.draft.results["check"] = {"signature": _signature(ctx), "at": time.monotonic(), "tested": tested,
                                          "holds": holds, "elsewhere": _elsewhere(ctx)}
    return found


def _elsewhere(ctx):
    """Running on a database server, the draft naming another place than it: that one must hold the data already, as
    the start that opens it copies none (switch.moved_elsewhere)."""
    last = switch.in_use(ctx.site.data_dir)
    return bool(_on_server(ctx) and last is not None and last["kind"] != "sqlite"
                and not switch.same(last, _config(ctx)))


def check_rows(w, tested, holds, kind, on_server=False, where=None, elsewhere=False):
    """The checks' rows ({key, name, state: on, bad, quiet, words}) of a Test's answer and what the target holds: the
    server reached, its encryption, the sign-in, a table made, what it holds, its version. A check after the first
    that failed is not tried (quiet). where: the server as the words name it (its host and port; the whole address
    when not given). on_server: the connection changed of a server that runs on one; elsewhere: to another place, which
    must hold the data. Shared with the API's answer (its "checks")."""
    from opendmt3.server.web import server_tab as tab
    rows = []
    failed = False

    def row(key, state, words, command=None):
        # command: the one the server's admin runs (a refusal's), shown in the box to copy under the rows.
        found = {"key": key, "name": w("flow.check." + key), "state": state, "words": words}
        if command:
            found["command"] = command
        rows.append(found)

    def refused_row(key):
        # A refusal's row: its sentence, and its command apart when it has one; else its words as the Test says them.
        said = tab.refusal_row(w, tested)
        if said is None:
            row(key, "bad", tab.refusal_words(w, tested))
        else:
            row(key, "bad", said[0], said[1])
    error = tested.get("error")
    reached = (error not in ("gone", "unsupported") or tested.get("tls_problem") or tested.get("sign_in_problem")
               or tested.get("refusal"))
    if error == "refused" and not (tested.get("tls_problem") or tested.get("sign_in_problem")) and not tested.get("ms"):
        reached = False
    if not reached:
        row("reach", "bad", w("flow.check.reach.no", address=where or tested.get("address", ""),
                              why=tested.get("reason", "")))
        failed = True
    else:
        row("reach", "on", w("flow.check.reach.yes", address=where or tested.get("address", ""), ms=tested.get("ms", 0)))
    if failed:
        row("encryption", "quiet", w("flow.check.not_tried"))
    elif tested.get("tls_problem"):
        row("encryption", "bad", w("tls." + tested["tls_problem"], host=tested.get("host", ""),
                                   why=tested.get("reason", "")))
        failed = True
    elif tested.get("ok") or tested.get("sign_in_problem") or "tls" in tested:
        # Known once the link was made (a refusal after it too).
        row("encryption", "on" if tested.get("tls") else "quiet",
            w("flow.check.encryption.yes") if tested.get("tls") else w("flow.check.encryption.no"))
    else:
        row("encryption", "quiet", w("flow.check.not_tried"))
    missing = tested.get("sign_in_problem") == "no_database"
    if failed:
        row("sign_in", "quiet", w("flow.check.not_tried"))
    elif missing and tested.get("may_make"):
        # Not there yet, and the account may make it: Next makes it (as a first start would).
        row("sign_in", "wait", tab.refusal_words(w, tested))
    elif tested.get("sign_in_problem"):
        # A password, the address, a database not there or no right on it: in the reader's words, with the one
        # command the server's admin runs where one does it.
        refused_row("sign_in")
        failed = True
    elif tested.get("ok") or tested.get("tables") or tested.get("version") or tested.get("refusal"):
        # Signed in (a server refused as it is took the sign-in first).
        row("sign_in", "on", w("flow.check.sign_in.yes"))
    else:
        row("sign_in", "bad", tab._tested(w, tested)["text"])
        failed = True
    if failed or missing:
        row("write", "quiet", w("flow.check.not_tried"))
    elif tested.get("no_tables") or (tested.get("refusal") or {}).get("code") == "encoding":
        # No right to make tables, or a database whose encoding cannot keep the names: what to do, in the reader's
        # words.
        refused_row("write")
        failed = True
    elif tested.get("refusal"):
        # Refused as it is (too old, no InnoDB): its version's row says why; no table tried.
        row("write", "quiet", w("flow.check.not_tried"))
    elif tested.get("tables"):
        row("write", "on", w("flow.check.write.yes"))
    else:
        row("write", "bad", tab._tested(w, tested)["text"])
        failed = True
    if not on_server:
        if missing and not failed:
            row("holds", "on", w("flow.check.holds.new"))
        elif failed or holds is None:
            row("holds", "quiet", w("flow.check.not_tried"))
        elif holds.get("error"):
            row("holds", "bad", holds["error"])
            failed = True
        elif holds.get("rows"):
            row("holds", "wait", w("flow.check.holds.rows", rows="{:,}".format(holds["rows"])))
        else:
            row("holds", "on", w("flow.check.holds.empty"))
    elif elsewhere:
        # Another database than the one in use: its data is the owner's to bring, before the address changes.
        if failed and not missing:
            row("holds", "quiet", w("flow.check.not_tried"))
        elif holds and holds.get("error"):
            row("holds", "bad", holds["error"])
            failed = True
        elif holds and holds.get("rows"):
            row("holds", "on", w("flow.check.holds.moved", rows="{:,}".format(holds["rows"])))
        else:
            row("holds", "bad", w("flow.check.holds.none"))
            failed = True
    refusal = tested.get("refusal") or {}
    if refusal.get("code") in ("too_old", "no_innodb"):
        # The server itself refused as it is: in the reader's words, with the way on.
        row("version", "bad", tab.refusal_words(w, tested))
    elif tested.get("version"):
        name = dbconfig.NAMES.get(tested.get("flavor") or kind, kind)
        row("version", "on", w("flow.check.version.yes", kind=name, version=tested["version"]))
    elif not failed and error == "unsupported":
        row("version", "bad", tested.get("reason", ""))
    return rows


def _checks_passed(found):
    """The checks passed: the server took everything, or it has no database of that name yet and the account may
    make it (Next makes it). Another database than the one in use must hold the data besides (_elsewhere)."""
    tested = found["tested"]
    if found["elsewhere"] and not (found["holds"] or {}).get("rows"):
        return False
    if tested.get("sign_in_problem") == "no_database" and tested.get("may_make"):
        return True
    return bool(tested.get("ok")) and not (found["holds"] or {}).get("error")


def check_content(ctx):
    found = _run_checks(ctx)
    tested, holds = found["tested"], found["holds"]
    given = _given(ctx)
    where = "%s:%s" % (given.get("host", ""), given.get("port") or dbconfig.PORTS.get(_kind(ctx), ""))
    rows = check_rows(ctx.w, tested, holds, _kind(ctx), _on_server(ctx), where, found["elsewhere"])
    # A server whose certificate no authority known here signed: its authority can be added on the spot (a file).
    # One that asks for a client certificate: the connection's step, its Advanced open at those fields.
    ask_authority = tested.get("tls_problem") == "unknown_authority"
    ask_client = tested.get("tls_problem") in ("client_cert_required", "client_cert_refused", "key_mismatch")
    if ask_client:
        ctx.draft.asked.update(("tls_cert", "tls_key"))
    holds_rows = (holds or {}).get("rows") or 0
    # A refusal's command in the box under the rows (its statements a line each), to copy and run as the server's
    # admin; then Check again.
    command = next((r["command"] for r in rows if r.get("command")), None)
    return {"checks": rows, "passed": _checks_passed(found), "ask_authority": ask_authority,
            "code": server_tab.command_lines(command) if command else None,
            "code_words": ctx.w("flow.check.command") if command else None,
            # A statement wraps in its box (a CREATE DATABASE runs past a sheet's width, and the admin reads it whole
            # before running it): its rows as it breaks on a phone, about 40 of the code's letters a row.
            "code_wrap": bool(command),
            "code_rows": sum(-(-len(line) // CODE_ROW) or 1 for line in server_tab.command_lines(command).split("\n"))
            if command else None,
            "ask_client": wizard.address(BASE, "database", "where", ctx.draft.id) if ask_client else None,
            "replace": {"rows": "{:,}".format(holds_rows), "checked": bool(ctx.values.get("replace")),
                        "error": ctx.errors.get("replace")} if holds_rows and not _on_server(ctx) else None,
            "again": ctx.w("flow.check.again")}


def check_waiting(ctx):
    found = ctx.draft.results.get("check")
    return not (found and _checks_passed(found))


def check_accept(ctx, form):
    if form.get("go") == "again":
        pem = (form.get("pem") or "").strip() or (form.get("uploaded") or "").strip()
        if pem:
            # The authority dropped beside a certificate no known one signed: kept as the trusted ones are.
            try:
                _trust(ctx, pem)
            except trust.TrustError as e:
                return {"base": ctx.w("trust." + e.code, subject=e.subject or "")}
        _run_checks(ctx, again=True)
        return {}
    found = _run_checks(ctx)
    if not _checks_passed(found):
        return {"base": ctx.w("flow.check.failed")}
    if found["tested"].get("sign_in_problem") == "no_database":
        # Not there yet and the account may make it: made now (its owner the account, in the encoding the tables
        # need), then checked again as any database.
        from opendmt3.server import db
        from opendmt3.server.db import errors, servers
        target = servers.Database(_config(ctx), db.dialect_for(_kind(ctx)))
        try:
            target.make()
        except errors.Error as e:
            return {"base": str(e)}
        finally:
            target.close()
        found = _run_checks(ctx, again=True)
        if not _checks_passed(found):
            return {"base": ctx.w("flow.check.failed")}
    holds = (found["holds"] or {}).get("rows") or 0
    ctx.values["replace"] = form.get("replace") == "on"
    if holds and not _on_server(ctx) and not ctx.values["replace"]:
        return {"replace": ctx.w("flow.check.replace.needed")}
    if _on_server(ctx):
        return {}
    _ask_try(ctx)
    return {}


def _ask_try(ctx):
    """The copy's try asked for: the page's handler starts its job on the event loop once the answer is taken
    (start_try), the next step following it."""
    ctx.draft.results.pop("job", None)
    ctx.draft.results.pop("try_error", None)
    ctx.draft.results["start_try"] = {"replace": bool(ctx.values.get("replace")), "target": _config(ctx)}


def start_try(site, draft, who):
    """On the event loop: the copy's try a step asked for (insights.start_copy, its job's id kept in the draft, or why
    it did not start)."""
    asked = draft.results.pop("start_try", None)
    if asked is None:
        return
    from opendmt3.server.web import insights
    try:
        draft.results["job"] = insights.start_copy(site, who, replace=asked["replace"], target=asked["target"]).id
    except ValueError as e:
        draft.results["try_error"] = str(e)


def _job(ctx):
    found = ctx.draft.results.get("job")
    return ctx.site.jobs.get(found) if found else None


def try_content(ctx):
    from opendmt3.server.web import insights
    job = _job(ctx)
    if job is None:
        failed = ctx.draft.results.get("try_error")
        return {"job": None, "state": "failed" if failed else "none", "text": failed}
    view = insights.job_words(ctx.w, job)
    view["path"] = BASE
    out = {"job": view if job.state == "running" else None, "state": job.state, "text": view.get("text")}
    if job.state == "done":
        out["tables"] = [{"name": t["name"], "source": "{:,}".format(t["source"]), "target": "{:,}".format(t["target"])}
                         for t in (job.result or {}).get("tables", [])]
        out["said"] = ctx.w("settings.copy.done", rows=(job.result or {}).get("rows", 0))
    return out


def try_waiting(ctx):
    job = _job(ctx)
    return job is None or job.state != "done"


def try_accept(ctx, form):
    job = _job(ctx)
    if form.get("go") == "again" and (job is None or job.state == "failed"):
        # The try again (the failed one said why).
        _ask_try(ctx)
        return {}
    if job is None or job.state != "done":
        return {"base": ctx.w("flow.try.running") if job is not None and job.state == "running"
                else ctx.w("flow.try.not_done")}
    return {}


def _target_words(ctx):
    kind = dbconfig.NAMES.get(_kind(ctx), _kind(ctx))
    given = _given(ctx)
    return "%s %s:%s/%s" % (kind, given.get("host", ""), given.get("port") or dbconfig.PORTS.get(_kind(ctx), ""),
                            given.get("name", ""))


def review_content(ctx):
    lines = []
    if _on_server(ctx):
        lines.append(ctx.w("flow.db.will.connect", target=_target_words(ctx)))
    else:
        rows = ((_job(ctx) and _job(ctx).result) or {}).get("rows", 0)
        lines.append(ctx.w("flow.db.will.backup"))
        lines.append(ctx.w("flow.db.will.copy", rows="{:,}".format(rows), target=_target_words(ctx)))
        if ctx.values.get("replace"):
            found = (ctx.draft.results.get("check") or {}).get("holds") or {}
            lines.append(ctx.w("flow.db.will.replace", rows="{:,}".format(found.get("rows") or 0)))
        lines.append(ctx.w("flow.db.will.start", target=_target_words(ctx)))
    v = ctx.values
    tuning = [_field(ctx, "database.pool", "int", "port", value=v.get("pool") or dbconfig.POOL),
              _field(ctx, "database.pool_wait", "int", "port", value=v.get("pool_wait") or int(dbconfig.POOL_WAIT)),
              _field(ctx, "database.connect_timeout", "int", "port", value=v.get("connect_timeout") or
                     int(dbconfig.CONNECT_TIMEOUT))]
    return dict(_at_start(ctx, lines), tuning=tuning, tuning_open=any(f["error"] for f in tuning),
                tuning_said=ctx.w("flow.db.tuning.said", pool=tuning[0]["value"], wait=tuning[1]["value"],
                                  answer=tuning[2]["value"]))


def review_main(ctx):
    return ctx.w("flow.db.keep.connect" if _on_server(ctx) else "flow.db.keep.move")


def review_accept(ctx, form):
    errors = {}
    for name in TUNING:
        key = "database." + name
        if key in form:
            value = (form.get(key) or "").strip()
            try:
                ctx.values[name] = _read(ctx, key, value) if value != "" else None
            except settings_mod.SettingsError as e:
                errors[key] = str(e)
    if errors:
        return errors
    given = _given(ctx)
    changes = {"database.kind": given["kind"]}
    for name in WHERE + ADVANCED:
        key = "database." + name
        if name in given:
            changes[key] = given[name]
        elif name not in ("password", "tls_cert", "tls_key"):
            # A field emptied goes back to its default; a secret not typed keeps the one kept.
            changes[key] = None
    errors = _keep(ctx, changes, _target_words(ctx))
    if not errors:
        ctx.draft.results["kept"] = _target_words(ctx)
    return errors


def done_content(ctx):
    return {"fact": ctx.w("flow.db.done.connect" if _on_server(ctx) else "flow.db.done.move",
                          target=ctx.draft.results.get("kept") or _target_words(ctx)),
            "restart": _restart(ctx)}


DATABASE = wizard.Flow("database", lambda ctx: ctx.w("tile.data.connect" if _on_server(ctx) else "tile.data.move"), [
    wizard.Step("kind", "flow.db.step.kind", "flow.db.q.kind", "choose", content=kind_content, accept=kind_accept,
                skip=_on_server),
    wizard.Step("where", "flow.db.step.where", "flow.db.q.where", "fields", content=where_content,
                accept=where_accept),
    wizard.Step("check", "flow.db.step.check", "flow.db.q.check", "checks", content=check_content,
                accept=check_accept, waiting=check_waiting),
    wizard.Step("try", "flow.db.step.try", "flow.db.q.try", "job", content=try_content, accept=try_accept,
                waiting=try_waiting, skip=_on_server),
    wizard.Step("review", "flow.step.review", "flow.q.review", "review", content=review_content,
                accept=review_accept, main=review_main),
    wizard.Step("done", "flow.step.done", "flow.q.done", "done", content=done_content),
])


# ------------------------------------------------------------------------------------------- the ports

def _ports_start(ctx):
    if ctx.values.get("started"):
        return
    ctx.values["started"] = True
    values = _values(ctx)
    for _, host, port in server_tab.LISTENERS:
        for key in (host, port):
            found = _kept(values, key)
            if found not in (None, ""):
                ctx.values[key] = found


def ports_content(ctx):
    _ports_start(ctx)
    values = _values(ctx)
    ports, addresses = [], []
    for name, host, port in server_tab.LISTENERS:
        fixed = values[port].get("fixed_by")
        ports.append(dict(_field(ctx, port, "int", "port", value=ctx.values.get(port), words=ctx.w(
            "settings.listen." + name)), fixed_by=fixed))
        addresses.append(dict(_field(ctx, host, value=ctx.values.get(host), words=ctx.w(
            "settings.listen." + name)), fixed_by=values[host].get("fixed_by")))
    return {"groups": [ports[:2], ports[2:]], "advanced": addresses,
            "advanced_open": any(f["error"] for f in addresses), "advanced_said": ctx.w("flow.ports.advanced")}


def ports_accept(ctx, form):
    errors = {}
    for _, host, port in server_tab.LISTENERS:
        for key in (port, host):
            if key not in form:
                continue
            value = (form.get(key) or "").strip()
            try:
                ctx.values[key] = _read(ctx, key, value) if value != "" else None
            except settings_mod.SettingsError as e:
                errors[key] = str(e)
    return errors


def _port_changes(ctx):
    values = _values(ctx)
    out = {}
    for _, host, port in server_tab.LISTENERS:
        for key in (port, host):
            if key in ctx.values and not values[key].get("fixed_by") and ctx.values[key] != _kept(values, key):
                out[key] = ctx.values[key]
    return out


def ports_review_content(ctx):
    values = _values(ctx)
    lines = []
    for key, value in _port_changes(ctx).items():
        name = key.split(".")[0]
        lines.append(ctx.w("flow.ports.will", what=ctx.w("settings.listen." + ("ops" if name == "ops" else name)),
                           part=ctx.w("flow.ports.part." + key.split(".")[1]),
                           old=_kept(values, key) if _kept(values, key) not in (None, "") else "-",
                           new=value if value not in (None, "") else "-"))
    if not lines:
        return {"lines": [ctx.w("flow.nothing")]}
    return _at_start(ctx, lines)


def ports_review_accept(ctx, form):
    changes = _port_changes(ctx)
    if not changes:
        return {}
    errors = _keep(ctx, changes, "ports")
    if not errors:
        ctx.draft.results["kept"] = True
    return errors


def ports_done_content(ctx):
    return {"fact": ctx.w("flow.ports.done" if ctx.draft.results.get("kept") else "flow.nothing"),
            "restart": _restart(ctx) and bool(ctx.draft.results.get("kept"))}


PORTS = wizard.Flow("ports", "settings.change_ports", [
    wizard.Step("ports", "flow.ports.step", "flow.ports.q", "fields", content=ports_content, accept=ports_accept),
    wizard.Step("review", "flow.step.review", "flow.q.review", "review", content=ports_review_content,
                accept=ports_review_accept, main=lambda ctx: ctx.w("flow.ports.keep")),
    wizard.Step("done", "flow.step.done", "flow.q.done", "done", content=ports_done_content),
])


# ------------------------------------------------------------------------------------------- the monitoring

def _metrics_now(ctx):
    values = _values(ctx)
    return bool(_kept(values, "metrics.enabled")), values


def turn_content(ctx):
    on, values = _metrics_now(ctx)
    chosen = ctx.values.get("on", None)
    if chosen is None:
        chosen = not on
    port = _kept(values, "ops.port")
    return {"field": "on", "choices": [
        {"value": "on", "icon": "gauge", "title": ctx.w("flow.metrics.on"), "fact": ctx.w("flow.metrics.on.fact",
                                                                                          port=port or "-"),
         "needs": ctx.w("flow.metrics.on.needs"), "current": on, "chosen": chosen, "off": False},
        {"value": "off", "icon": "gauge-off", "title": ctx.w("flow.metrics.off"),
         "fact": ctx.w("flow.metrics.off.fact"), "needs": "", "current": not on, "chosen": not chosen, "off": False}]}


def turn_accept(ctx, form):
    if form.get("on") not in ("on", "off"):
        return {"base": ctx.w("flow.metrics.choose")}
    ctx.values["on"] = form.get("on") == "on"
    return {}


def token_skip(ctx):
    return not ctx.values.get("on")


def token_content(ctx):
    values = _values(ctx)
    # Set as the next start takes it (a token kept a moment ago waits for it).
    kept = values["metrics.token"]
    is_set = bool((kept["next_start"] if "next_start" in kept else kept).get("set"))
    chosen = ctx.values.get("token_way") or ("keep" if is_set else "make")
    choices = []
    if is_set:
        choices.append({"value": "keep", "icon": "key", "title": ctx.w("flow.token.keep"),
                        "fact": ctx.w("flow.token.keep.fact"), "needs": "", "current": True, "chosen": chosen == "keep",
                        "off": False})
    choices += [{"value": "make", "icon": "key-new", "title": ctx.w("flow.token.make"),
                 "fact": ctx.w("flow.token.make.fact"), "needs": "", "current": False, "chosen": chosen == "make",
                 "off": False},
                {"value": "own", "icon": "key-own", "title": ctx.w("flow.token.own"),
                 "fact": ctx.w("flow.token.own.fact"), "needs": "", "current": False, "chosen": chosen == "own",
                 "off": False},
                {"value": "none", "icon": "key-none", "title": ctx.w("flow.token.none"),
                 "fact": ctx.w("flow.token.none.fact"), "needs": "", "current": not is_set, "chosen": chosen == "none",
                 "off": False}]
    return {"field": "token_way", "choices": choices,
            "with": _field(ctx, "metrics.token", "secret", words=ctx.w("flow.token.own.field"))}


def token_accept(ctx, form):
    way = form.get("token_way")
    if way not in ("keep", "make", "own", "none"):
        return {"base": ctx.w("flow.token.choose")}
    ctx.values["token_way"] = way
    if way == "make":
        if not ctx.values.get("made"):
            ctx.values["made"] = secrets.token_urlsafe(24)
    elif way == "own":
        typed = (form.get("metrics.token") or "").strip()
        if not typed and not ctx.values.get("own"):
            return {"metrics.token": ctx.w("flow.token.own.needed")}
        if typed:
            try:
                ctx.values["own"] = _read(ctx, "metrics.token", typed)
            except settings_mod.SettingsError as e:
                return {"metrics.token": str(e)}
    return {}


def _token(ctx):
    """(the token kept after the change: "keep" for the one there, None for none, else the new one) for an on."""
    way = ctx.values.get("token_way")
    if way == "make":
        return ctx.values.get("made")
    if way == "own":
        return ctx.values.get("own")
    if way == "none":
        return None
    return "keep"


def metrics_review_content(ctx):
    _, values = _metrics_now(ctx)
    host = str(_kept(values, "ops.host") or "127.0.0.1")
    port = _kept(values, "ops.port")
    if not ctx.values.get("on"):
        return {"at": ctx.w("flow.will.at_start"), "lines": [ctx.w("flow.metrics.will.off")]}
    token = _token(ctx)
    shown = "<%s>" % ctx.w("flow.token.kept_one") if token == "keep" else token
    target = "%s:%s" % ("127.0.0.1" if host in ("", "0.0.0.0", "::") else host, port)
    example = ("scrape_configs:\n  - job_name: opendmt3\n    static_configs:\n      - targets: [\"%s\"]\n" % target)
    if shown:
        example += "    authorization:\n      credentials: \"%s\"\n" % shown
    return {"at": ctx.w("flow.will.at_start"),
            "lines": [ctx.w("flow.metrics.will.on", address="http://%s/metrics" % target),
                      ctx.w("flow.metrics.will.token" if shown else "flow.metrics.will.open")],
            "code": example, "code_words": ctx.w("flow.metrics.example")}


def metrics_review_accept(ctx, form):
    changes = {"metrics.enabled": bool(ctx.values.get("on"))}
    if ctx.values.get("on"):
        token = _token(ctx)
        if token != "keep":
            changes["metrics.token"] = token
    errors = _keep(ctx, changes, "metrics")
    if not errors:
        ctx.draft.results["kept"] = True
    return errors


def metrics_done_content(ctx):
    out = metrics_review_content(ctx)
    return {"fact": ctx.w("flow.metrics.done.on" if ctx.values.get("on") else "flow.metrics.done.off"),
            "code": out.get("code"), "code_words": out.get("code_words"), "restart": _restart(ctx)}


METRICS = wizard.Flow("metrics", "tile.monitoring", [
    wizard.Step("turn", "flow.metrics.step.turn", "flow.metrics.q.turn", "choose", content=turn_content,
                accept=turn_accept),
    wizard.Step("token", "flow.metrics.step.token", "flow.metrics.q.token", "choose", content=token_content,
                accept=token_accept, skip=token_skip),
    wizard.Step("review", "flow.step.review", "flow.q.review", "review", content=metrics_review_content,
                accept=metrics_review_accept,
                main=lambda ctx: ctx.w("flow.metrics.keep.on" if ctx.values.get("on") else "flow.metrics.keep.off")),
    wizard.Step("done", "flow.step.done", "flow.q.done", "done", content=metrics_done_content),
])


# ------------------------------------------------------------------------------------------- a trusted authority

def file_content(ctx):
    return {"drop": {"id": "trust-file", "title": ctx.w("trust.file"),
                     "accept": ".pem,.crt,.cer,application/x-pem-file", "most": trust.MOST_BYTES},
            "paste": _field(ctx, "pem", "pem", words=ctx.w("trust.paste"), placeholder="-----BEGIN CERTIFICATE-----"),
            "paste_open": bool(ctx.errors.get("pem")), "paste_said": ctx.w("flow.trust.paste")}


def file_accept(ctx, form):
    pem = (form.get("pem") or "").strip() or (form.get("uploaded") or "").strip()
    if not pem:
        return {"base": ctx.w("flow.trust.none")}
    try:
        facts = [trust.check(block) for block in trust.blocks(pem)]
    except trust.TrustError as e:
        return {"base": ctx.w("trust." + e.code, subject=e.subject or "")}
    ctx.values["pem"] = pem
    ctx.values["facts"] = facts
    return {}


def trust_review_content(ctx):
    from opendmt3.server.web.server_tab import clock_day
    now = time.time()
    certificates = []
    for facts in ctx.values.get("facts") or []:
        whole = max(1, facts["not_after"] - facts["not_before"])
        left = max(0.0, min(1.0, (facts["not_after"] - now) / whole))
        certificates.append({"subject": facts["subject"],
                             "issuer": ctx.w("trust.self_signed") if facts.get("self_signed") else
                             ctx.w("trust.issued_by", issuer=facts["issuer"]),
                             "until": ctx.w("trust.until", day=clock_day(facts["not_after"])),
                             "days": ctx.w("flow.trust.days", n=max(facts["days_left"], 0)), "left": round(left, 3),
                             "soon": facts["state"] == "soon",
                             # A serial number outside RFC 5280 (a Samba domain's own authority): taken, said with
                             # the next step (it works now; a later version of the library will not read it).
                             "serial": None if facts.get("serial_ok", True) else ctx.w("trust.serial",
                                                                                       serial=facts.get("serial")),
                             "fingerprint": facts["shown_fingerprint"].replace(":", ":\u200b")})
    return {"certificates": certificates, "lines": [ctx.w("flow.trust.will")]}


def trust_review_accept(ctx, form):
    try:
        added = _trust(ctx, ctx.values.get("pem") or "")
    except trust.TrustError as e:
        return {"base": ctx.w("trust." + e.code, subject=e.subject or "")}
    ctx.draft.results["kept"] = ", ".join(a["subject"] for a in added)
    return {}


def trust_done_content(ctx):
    return {"fact": ctx.w("trust.added", subjects=ctx.draft.results.get("kept") or ""), "restart": False}


TRUST = wizard.Flow("trust", "tile.trust.add", [
    wizard.Step("file", "flow.trust.step.file", "flow.trust.q.file", "fields", content=file_content,
                accept=file_accept),
    wizard.Step("review", "flow.trust.step.review", "flow.trust.q.review", "review", content=trust_review_content,
                accept=trust_review_accept, main=lambda ctx: ctx.w("trust.keep")),
    wizard.Step("done", "flow.step.done", "flow.q.done", "done", content=trust_done_content),
])


# ------------------------------------------------------------------------------------------- the cache

CACHE_KEYS = ("host", "port", "db", "user", "tls")


def _cache_start(ctx):
    """The sheet's values from the settings kept (once): the kind and the fields, never the password."""
    if ctx.values.get("started"):
        return
    ctx.values["started"] = True
    values = _values(ctx)
    ctx.values["kind"] = "redis" if _kept(values, "cache.kind") == "redis" else None
    for key in CACHE_KEYS:
        found = _kept(values, "cache." + key)
        if found not in (None, ""):
            ctx.values[key] = found


def _cache_none(ctx):
    """The steps after the kind are skipped when no cache is chosen."""
    return ctx.values.get("kind") == "none"


def cache_kind_content(ctx):
    _cache_start(ctx)
    on = _kept(_values(ctx), "cache.kind") == "redis"
    chosen = ctx.values.get("kind") or "redis"
    return {"field": "kind", "choices": [
        {"value": "redis", "icon": "server", "title": ctx.w("flow.cache.redis"), "fact": ctx.w("flow.cache.redis.fact"),
         "needs": ctx.w("flow.cache.redis.needs"), "current": on, "chosen": chosen == "redis", "off": False},
        {"value": "none", "icon": "data", "title": ctx.w("flow.cache.none"), "fact": ctx.w("flow.cache.none.fact"),
         "needs": "", "current": not on, "chosen": chosen == "none", "off": False}]}


def cache_kind_accept(ctx, form):
    if form.get("kind") not in ("redis", "none"):
        return {"base": ctx.w("flow.cache.choose")}
    ctx.values["kind"] = form.get("kind")
    return {}


def cache_where_content(ctx):
    _cache_start(ctx)
    v, values = ctx.values, _values(ctx)
    kept = values["cache.password"].get("set") or (values["cache.password"].get("next_start") or {}).get("set")
    tls = [{"value": c, "words": ctx.w("settings.tls_short." + c)} for c in ("off", "on", "verify")]
    fields = [
        [_field(ctx, "cache.host", value=v.get("host"), placeholder="cache.example.lan",
                words=ctx.w("settings.field.database_host")),
         _field(ctx, "cache.port", "int", "port", value=v.get("port") or 6379,
                words=ctx.w("settings.field.database_port"))],
        [_field(ctx, "cache.user", value=v.get("user"), words=ctx.w("settings.field.database_user")),
         _field(ctx, "cache.password", "secret", words=ctx.w("settings.field.database_password"),
                hint=ctx.w("settings.password.set") if (v.get("password") or kept) else None)]]
    advanced = [_field(ctx, "cache.tls", "choice", value=v.get("tls") or "off", choices=tls,
                       words=ctx.w("settings.field.database_tls")),
                _field(ctx, "cache.db", "int", "port", value=v.get("db") or 0, words=ctx.w("flow.cache.db"))]
    return {"groups": fields, "advanced": advanced, "advanced_open": any(f["error"] for f in advanced),
            "advanced_said": ctx.w("flow.db.advanced", tls=ctx.w("settings.tls." + (v.get("tls") or "off")))}


def cache_where_accept(ctx, form):
    errors = {}
    for key in CACHE_KEYS + ("password",):
        name = "cache." + key
        if name not in form:
            continue
        value = form.get(name) or ""
        if key == "password":
            # A password typed is kept for the check and the change; an empty field keeps the one kept before.
            if value:
                ctx.values["password"] = value
            continue
        try:
            ctx.values[key] = _read(ctx, name, value.strip()) if value.strip() != "" else None
        except settings_mod.SettingsError as e:
            errors[name] = str(e)
    if not errors and not ctx.values.get("host"):
        errors["cache.host"] = ctx.w("flow.field.needed")
    ctx.draft.results.pop("cache_check", None)
    return errors


def _cache_config(ctx):
    """The cache the sheet names: its fields, the password typed or the one kept, TLS's authorities the trusted ones."""
    from opendmt3.server import trust
    from opendmt3.server.services import cache
    settings = _settings(ctx)
    v = ctx.values
    password = v.get("password") or settings.get("cache.password")
    return cache.Config(v.get("host"), v.get("port") or 6379, v.get("db") or 0, v.get("user"), password,
                        v.get("tls") or "off", trust.bundle(ctx.site.data_dir, settings))


def cache_check_rows(w, found):
    """The checks' rows ({key, name, state, words}) of cache.check's answer: each passed, the first refused with its
    words, the rest not tried (quiet). Shared with the API's answer."""
    from opendmt3.server.services import cache
    done = {row["key"]: row for row in found["rows"]}
    rows, failed = [], False
    for key in cache.CHECKS:
        row = done.get(key)
        if row is None or failed:
            rows.append({"key": key, "name": w("cache.check." + key), "state": "quiet",
                         "words": w("cache.check.not_tried")})
            continue
        if row["ok"]:
            words = w("cache.check.ok.version", server="Valkey" if found.get("name") == "valkey" else "Redis",
                      version=found.get("version") or "") if key == "version" else w("cache.check.ok")
            rows.append({"key": key, "name": w("cache.check." + key), "state": "on", "words": words})
            continue
        failed = True
        rows.append({"key": key, "name": w("cache.check." + key), "state": "bad",
                     "words": w("cache.refusal." + (row["code"] or "other"), **dict({"why": ""}, **row["values"])),
                     "command": row.get("command")})
    return rows


def _cache_checked(ctx, again=False):
    """cache.check's answer for the sheet's values (kept for the page drawn again; made again on Check again)."""
    from opendmt3.server.services import cache, state
    found = ctx.draft.results.get("cache_check")
    if found is None or again:
        connection = ctx.site.connect()
        try:
            prefix = "opendmt3:%d:" % state.identity(connection)
        finally:
            connection.close()
        try:
            found = cache.check(_cache_config(ctx), prefix)
        except cache.CacheError as e:
            found = {"rows": [{"key": "reach", "ok": False, "code": e.code or "other", "values": {"why": str(e)},
                               "command": None}], "name": None, "version": None}
        ctx.draft.results["cache_check"] = found
    return found


def cache_check_content(ctx):
    found = _cache_checked(ctx)
    rows = cache_check_rows(ctx.w, found)
    command = next((r["command"] for r in rows if r.get("command")), None)
    return {"checks": rows, "passed": all(r["state"] == "on" for r in rows), "ask_authority": any(
        r["state"] == "bad" and r["key"] == "reach" and "Trust" in r["words"] for r in rows), "code": command,
            "code_words": ctx.w("cache.command") if command else None, "code_wrap": bool(command),
            "code_rows": -(-len(command) // CODE_ROW) if command else None, "ask_client": None, "replace": None,
            "again": ctx.w("flow.check.again")}


def cache_check_waiting(ctx):
    found = ctx.draft.results.get("cache_check")
    return not (found and all(row["ok"] for row in found["rows"]) and len(found["rows"]) == len(CACHE_CHECKS()))


def CACHE_CHECKS():
    from opendmt3.server.services import cache
    return cache.CHECKS


def cache_check_accept(ctx, form):
    if form.get("go") == "again":
        _cache_checked(ctx, again=True)
        return {"base": ""} if cache_check_waiting(ctx) else {}
    if cache_check_waiting(ctx):
        return {"base": ""}
    return {}


def _cache_changes(ctx):
    """The settings the sheet keeps: the kind, and with a cache its fields and a password typed."""
    if _cache_none(ctx):
        return {"cache.kind": "none"}
    changes = {"cache.kind": "redis"}
    for key in CACHE_KEYS:
        changes["cache." + key] = ctx.values.get(key)
    if ctx.values.get("password"):
        changes["cache.password"] = ctx.values["password"]
    return changes


def cache_review_content(ctx):
    if _cache_none(ctx):
        return _at_start(ctx, [ctx.w("flow.cache.will_none")])
    return _at_start(ctx, [ctx.w("flow.cache.will", address=_cache_config(ctx).shown())])


def cache_review_accept(ctx, form):
    errors = _keep(ctx, _cache_changes(ctx), "cache")
    if not errors:
        ctx.draft.results["kept"] = True
    return errors


def cache_done_content(ctx):
    return {"fact": ctx.w("flow.cache.done" if ctx.draft.results.get("kept") else "flow.nothing"),
            "restart": _restart(ctx) and bool(ctx.draft.results.get("kept"))}


CACHE = wizard.Flow("cache", "flow.cache.title", [
    # The first step named for what it asks (the sheet's title already says Cache).
    wizard.Step("kind", "flow.cache.step.kind", "flow.cache.q.kind", "choose", content=cache_kind_content,
                accept=cache_kind_accept),
    wizard.Step("where", "flow.cache.step.where", "flow.cache.q.where", "fields", content=cache_where_content,
                accept=cache_where_accept, skip=_cache_none),
    wizard.Step("check", "flow.cache.step.check", "flow.cache.q.check", "checks", content=cache_check_content,
                accept=cache_check_accept, waiting=cache_check_waiting, skip=_cache_none),
    wizard.Step("review", "flow.step.review", "flow.q.review", "review", content=cache_review_content,
                accept=cache_review_accept, main=lambda ctx: ctx.w("flow.cache.keep")),
    wizard.Step("done", "flow.step.done", "flow.q.done", "done", content=cache_done_content),
])


FLOWS = {f.name: f for f in (DATABASE, PORTS, METRICS, TRUST, CACHE)}


def slow(flow, step):
    """Whether drawing or answering this step signs in to a server (seconds at worst): the handler runs it on a thread
    of the long work's."""
    return flow == "database" and step in ("check", "where", "try")


def available(site, name):
    """Whether the flow `name` may change anything here: not the database's when the deployment gives it (its address
    or its kind), nor the ports' when it gives every port, nor the monitoring's when it gives both of its settings,
    nor an authority's without the library that reads certificates (the tiles then have no key)."""
    model = server_tab.model(site)
    values = {v["key"]: v for group in model["groups"].values() for v in group}
    if name == "database":
        return not (values["database.url"].get("fixed_by") or values["database.kind"].get("fixed_by"))
    if name == "ports":
        return not all(values[port].get("fixed_by") for _, _, port in server_tab.LISTENERS)
    if name == "metrics":
        return not (values["metrics.enabled"].get("fixed_by") and values["metrics.token"].get("fixed_by"))
    if name == "trust":
        try:
            trust._x509()
        except trust.TrustError:
            return False
    return name in FLOWS


def open_view(site, w, user, name, key, draft_id, errors=None):
    """The sheet's model for the page's address (?flow=&step=&draft=), a new draft when the address names none of the
    admin's; None for a flow there is none of, or one the deployment's settings leave nothing to change in."""
    flow = FLOWS.get(name)
    if flow is None or not available(site, name):
        return None
    draft = site.drafts.get(draft_id, user["id"], flow.name) if draft_id else None
    if draft is None:
        # A new draft starts at the first step, whatever step the address names (another admin's draft, or one left
        # too long, is never taken up at its later steps with nothing typed).
        draft, key = site.drafts.start(flow.name, user["id"]), None
    ctx = wizard.Context(site, w, draft, user, errors)
    return wizard.view(flow, ctx, key, BASE)


def post_step(site, w, user, form):
    """A step's answer posted: (the address to go to, what was wrong or None, the draft). A draft that is gone
    (another admin's, or left too long) starts the flow again from its first step. On a worker thread; a job the
    answer asked for is started after it on the loop (start_try)."""
    flow = FLOWS.get(form.get("flow"))
    if flow is None or not available(site, flow.name):
        return BASE, None, None
    draft = site.drafts.get(form.get("draft"), user["id"], flow.name)
    if draft is None:
        draft = site.drafts.start(flow.name, user["id"])
        return wizard.address(BASE, flow.name, None, draft.id), None, draft
    ctx = wizard.Context(site, w, draft, user)
    where, said = wizard.answer(flow, ctx, form.get("step"), form)
    if where == "same":
        return None, said, draft
    if where == "done":
        site.drafts.end(draft.id)
        return BASE, None, draft
    return wizard.address(BASE, flow.name, said, draft.id), None, draft
