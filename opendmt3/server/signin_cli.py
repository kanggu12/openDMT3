"""The command line's twin of the Sign-in tab and the players' ways in (python -m opendmt3.server sign-in ..., also
through opendmt3-server and ./dmt3): the same model and services the admin site and the API use (web/signin_tab.py),
on the data folder, with or without the server running.

  sign-in providers                         the providers in their order, each with its state and its people
  sign-in show KEY                          one provider's fields, each with where its value comes from
  sign-in add KEY KIND [FIELD=VALUE ...]    a new provider (oidc or ldap) at the end of the list
  sign-in set KEY FIELD=VALUE ...           its fields kept (FIELD= takes one back to its default; tls_cert=@FILE
                                            and tls_key=@FILE read a client certificate and its key from files,
                                            @- from standard input: the certificate's blocks, the key's block)
  sign-in order KEY ...                     the providers in this order
  sign-in remove KEY                        a provider taken out (its people's links stay)
  sign-in test KEY                          what the provider says of itself now
  sign-in test-person KEY NAME              a directory person tried (the password asked, or read from stdin)
  sign-in find KEY NAME                     the directory's people a name finds
  sign-in check KEY                         the provider's standing check, now
  sign-in export                            the providers as environment variables (no secret's value)
  sign-in invite [--provider K] [--for ID] [--note TEXT] [--address URL]
  sign-in invitations | revoke ID           the invitations, and one taken back
  sign-in identities ID                     a player's ways in
  sign-in link ID KEY SUBJECT | unlink ID WAY | let-in ID | home ID KEY|none | admin-from ID KEY|none

Each prints what it did, and refuses in words (exit status 2) what the rules refuse.
"""

import argparse
import getpass
import json
import os
import re
import sys
import time

from opendmt3.server.services import providers as pv
# Every line in the language the system is shown in (Korean, else English), as the server's other commands say theirs.
from opendmt3.server.terminal_words import tr


def parser():
    p = argparse.ArgumentParser(prog="opendmt3-server sign-in", description="The server's sign-in providers and "
                                "the players' ways in.")
    p.add_argument("--data", default=os.environ.get("OPENDMT3_DATA", "data"), help="the data folder (default: data)")
    p.add_argument("--json", action="store_true", help="print the answers as the API gives them")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("providers")
    sub.add_parser("show").add_argument("key")
    add = sub.add_parser("add")
    add.add_argument("key")
    add.add_argument("kind", choices=pv.KINDS)
    add.add_argument("fields", nargs="*", metavar="FIELD=VALUE")
    change = sub.add_parser("set")
    change.add_argument("key")
    change.add_argument("fields", nargs="+", metavar="FIELD=VALUE")
    sub.add_parser("order").add_argument("keys", nargs="+")
    sub.add_parser("remove").add_argument("key")
    sub.add_parser("test").add_argument("key")
    person = sub.add_parser("test-person")
    person.add_argument("key")
    person.add_argument("name")
    find = sub.add_parser("find")
    find.add_argument("key")
    find.add_argument("name")
    sub.add_parser("check").add_argument("key")
    sub.add_parser("export")
    invite = sub.add_parser("invite")
    invite.add_argument("--provider")
    invite.add_argument("--for", dest="login_id")
    invite.add_argument("--note")
    invite.add_argument("--address", default=os.environ.get("OPENDMT3_SITE_ADDRESS"),
                        help="the players' site's address the link starts with")
    sub.add_parser("invitations")
    sub.add_parser("revoke").add_argument("id")
    sub.add_parser("identities").add_argument("login_id")
    link = sub.add_parser("link")
    for name in ("login_id", "key", "subject"):
        link.add_argument(name)
    unlink = sub.add_parser("unlink")
    unlink.add_argument("login_id")
    unlink.add_argument("way", type=int)
    sub.add_parser("let-in").add_argument("login_id")
    for name in ("home", "admin-from"):
        one = sub.add_parser(name)
        one.add_argument("login_id")
        one.add_argument("key")
    return p


# The fields whose value may be a file's (@FILE): a client certificate and its key, many lines of PEM each.
FROM_FILES = ("tls_cert", "tls_key")
# A PEM block of standard input (@-): its kind and the block whole.
PEM_BLOCK = re.compile(r"(-----BEGIN ([A-Z0-9 ]+)-----.*?-----END \2-----)", re.S)


def _pem_of(text, field):
    """A client certificate's or its key's PEM out of standard input's text (FIELD=@-, ./dmt3's way to hand a file of
    this PC into the server's container): the certificate's blocks for tls_cert, the key's block for tls_key."""
    blocks = PEM_BLOCK.findall(text)
    if field == "tls_cert":
        found = [block for block, kind in blocks if kind == "CERTIFICATE"]
    else:
        found = [block for block, kind in blocks if kind.endswith("PRIVATE KEY")][:1]
    if not found:
        raise ValueError(tr("standard input holds no %s") % (tr("certificate") if field == "tls_cert"
                                                             else tr("private key")))
    return "\n".join(found) + "\n"


def _pairs(given):
    """FIELD=VALUE pairs as {field: value} (an empty value: None, the default again; @FILE for a client certificate or
    its key: that file's text; @-: standard input's, its certificate blocks or its key's)."""
    out = {}
    # Standard input, read once for every FIELD=@- of the command (the certificate and its key in one stream).
    stdin = None
    for pair in given:
        name, sep, value = pair.partition("=")
        if not sep or not name:
            raise ValueError(tr("%s is not FIELD=VALUE") % pair)
        name = name.strip()
        if name in FROM_FILES and value == "@-":
            stdin = sys.stdin.read() if stdin is None else stdin
            value = _pem_of(stdin, name)
        elif name in FROM_FILES and value.startswith("@"):
            try:
                with open(value[1:], encoding="utf-8") as f:
                    value = f.read()
            except OSError as e:
                raise ValueError(tr("%s cannot be read (%s)") % (value[1:], e.strerror)) from None
        out[name] = value if value != "" else None
    return out


def _password():
    """A password from stdin when it is not a terminal (a script's), else asked without echo."""
    if not sys.stdin.isatty():
        return sys.stdin.readline().rstrip("\n")
    return getpass.getpass(tr("password: "))


def _site(data, address=None, database=None):
    """The site's model over the data folder (the web layer's Site: its secret, its providers) and the database the
    server serves from (`database`; None: the data folder's SQLite file)."""
    from opendmt3.server.web.app import Site
    return Site(data, address=address, database=database)


def _say(args, answer, lines):
    """The answer as JSON (--json) or as its lines."""
    if args.json:
        print(json.dumps(answer, indent=2, sort_keys=True))
    else:
        for line in lines:
            print(line)


def _provider_lines(p):
    # Its state in words: ready, what it still needs, or its problem.
    state = {"ready": tr("ready"), "missing": tr("needs %s") % ", ".join(p["missing"]),
             "problem": tr("problem: %s") % p["problem"]}
    return tr("%-16s %-5s %-20s %-30s %d linked") % (p["key"], p["kind"] or "?", p["name"], state[p["state"]],
                                                     p["people"])


def run(args, database=None):
    from opendmt3.server.web import signin_tab
    data = os.path.abspath(args.data)
    site = _site(data, getattr(args, "address", None), database)
    c = args.command
    if c == "providers":
        model = signin_tab.model(site)
        _say(args, model, [_provider_lines(p) for p in model["providers"]] or [tr("no sign-in providers")])
    elif c == "show":
        one = signin_tab.one(site, None, args.key)
        lines = [_provider_lines(one)]
        for f in one["fields"]:
            value = (tr("set") if f.get("set") else tr("not set")) if "set" in f else f.get("value")
            lines.append("  %-34s %-40s %s" % (f["key"], value, f.get("fixed_by") or f.get("source")))
        _say(args, one, lines)
    elif c == "add":
        signin_tab.add(site, args.key, args.kind, _pairs(args.fields))
        _say(args, signin_tab.one(site, None, args.key), [tr("added %s") % args.key])
    elif c == "set":
        # The pairs read once: a file's, or standard input's (@-), is read as it is given.
        fields = _pairs(args.fields)
        signin_tab.change(site, args.key, fields)
        _say(args, signin_tab.one(site, None, args.key), [tr("kept %s") % ", ".join(sorted(fields))])
    elif c == "order":
        signin_tab.order(site, args.keys)
        _say(args, signin_tab.model(site), [tr("the order: %s") % " ".join(args.keys)])
    elif c == "remove":
        signin_tab.remove(site, args.key)
        _say(args, {"removed": args.key}, [tr("removed %s") % args.key])
    elif c == "test":
        said = signin_tab.test(site, args.key)
        _say(args, said, [tr("%s answered in %d ms: %s") % (args.key, said["ms"], json.dumps(said["said"]))]
             if said["ok"] else ["%s: %s (%s)" % (args.key, said["error"], said["reason"])])
        return 0 if said["ok"] else 1
    elif c == "test-person":
        said = signin_tab.test_person(site, args.key, args.name, _password())
        if said["ok"]:
            person = said["person"]
            _say(args, said, [tr("%s: %s, groups %s, %s%s, would be %s (%s)%s") % (
                args.name, person["dn"], len(person["groups"]), tr("allowed") if person["allowed"] else tr("outside"),
                tr(", admin") if person["admin"] else "", person["login_id"], person["dj_name"],
                tr(", linked to %s") % person["linked_to"] if person["linked_to"] else "")])
        else:
            _say(args, said, ["%s: %s (%s)" % (args.name, said["error"], said["reason"])])
        return 0 if said["ok"] else 1
    elif c == "find":
        people = signin_tab.find(site, args.key, args.name)
        _say(args, {"people": people}, ["%s  %s  %s" % (p["subject"], p["name"], p["dn"]) for p in people]
             or [tr("nobody")])
    elif c == "check":
        ran = signin_tab.check(site, args.key)
        _say(args, ran, [", ".join("%s %d" % kv for kv in ran.items())])
    elif c == "export":
        lines = []
        for p in signin_tab.model(site)["providers"]:
            for f in p["fields"]:
                if "set" in f:
                    # A secret's value never leaves its file: its variable named, for the deployment to give.
                    if f["set"]:
                        lines.append(tr("# %s (or %s_FILE): set in this data folder's secrets.json") % (
                            pv.env_name(p["key"], f["key"].rsplit(".", 1)[1]),
                            pv.env_name(p["key"], f["key"].rsplit(".", 1)[1])))
                    continue
                if f.get("value") is None or f.get("source") == "default":
                    continue
                name = pv.env_name(p["key"], f["key"].rsplit(".", 1)[1])
                if f.get("kind") == "pem":
                    # A certificate is many lines: its variable named with its file twin, and its facts.
                    lines.append(tr("# %s_FILE (or %s): the client certificate in this data folder's settings.json "
                                    "(%s)") % (name, name, f["value"]))
                    continue
                lines.append("%s=%s" % (name, f["value"] if not isinstance(f["value"], bool) else
                                        ("true" if f["value"] else "false")))
        keys = " ".join(p["key"] for p in signin_tab.model(site)["providers"])
        _say(args, {"lines": lines}, ["%s=%s" % (pv.LIST.env, keys)] + lines if keys else [])
    elif c == "invite":
        made = signin_tab.invite(site, None, "command line", provider=args.provider, login_id=args.login_id,
                                 note=args.note)
        made.pop("svg")
        _say(args, made, [made["link"], tr("works once, until %s") % time.strftime("%Y-%m-%d %H:%M",
                                                                                  time.localtime(made["expires_at"]))])
    elif c == "invitations":
        found = signin_tab.invitations(site)
        _say(args, {"invitations": found}, ["%s  %-10s %-8s %s" % (i["id"], i["provider"] or tr("any"),
                                                                   i["login_id"] or tr("new"),
                                                                   tr("used") if i["used_at"] else tr("open"))
                                            for i in found] or [tr("none")])
    elif c == "revoke":
        signin_tab.revoke(site, args.id)
        _say(args, {"revoked": args.id}, [tr("revoked %s") % args.id])
    else:
        login_id = args.login_id.upper()
        # The command's own connection (outside a request nothing lends one), closed however the command ends: one
        # left to the collector holds the database's file open until the collector runs (from Python 3.11 its
        # statement cache holds it), and Windows refuses to remove or replace an open file meanwhile.
        store = site.accounts()
        try:
            row = store.by_login(login_id)
            if row is None:
                raise signin_tab.NotFound(tr("no player %s on this server") % login_id)
            if c == "link":
                signin_tab.link_subject(site, login_id, args.key, args.subject, "command line")
            elif c == "unlink":
                signin_tab.unlink(site, row["id"], args.way, "command line")
            elif c == "let-in":
                if not store.let_in(login_id, who="command line"):
                    raise ValueError(tr("%s is not waiting to be let in") % login_id)
            elif c in ("home", "admin-from"):
                key = None if args.key.lower() == "none" else args.key
                if key is not None and key not in signin_tab.provider_keys(site):
                    raise signin_tab.NotFound(tr("there is no provider %s") % key)
                (store.set_home_provider if c == "home" else store.set_admin_from)(login_id, key, who="command line")
            ways = signin_tab.ways_in(site, store.by_login(login_id), admin=True)
            lines = [tr("%s: password %s, home provider %s") % (login_id, tr("set") if ways["password"] else tr("none"),
                                                                ways["home_provider"] or tr("none"))]
            lines += ["  %d  %-12s %-24s %s" % (i["id"], i["provider"], i["name"] or i["subject"], i["standing"])
                      for i in ways["identities"]]
            _say(args, ways, lines)
        finally:
            store.db.close()
    return 0


def main(argv, database_now=None):
    """The command; `database_now(data, settings)` opens the database the server serves from (the server's
    __main__.database_now: a server's once a start served from it), else the data folder's SQLite file is used."""
    from opendmt3.core.errors import Worded
    from opendmt3.server import settings as settings_mod
    from opendmt3.server.web import signin_tab
    args = parser().parse_args(argv)
    database = None
    try:
        if database_now is not None:
            # The settings as a start reads them from the environment and the data folder (not this command's own
            # words): the database they name, when the server serves from it.
            data = os.path.abspath(args.data)
            database = database_now(data, settings_mod.Settings(data, argv=(), environ=os.environ))
        return run(args, database)
    except (settings_mod.SettingsError, signin_tab.NotFound, signin_tab.Refused, signin_tab.Linked, ValueError,
            Worded) as e:
        # The refusal in the terminal's language: a worded error's own Korean, else its sentence as it is.
        from opendmt3.core import errors, language
        print(tr("refused: %s") % (errors.say(e, "ko") if language.terminal() == "ko" else str(e)), file=sys.stderr)
        return 2
    finally:
        if database is not None:
            database.close()
