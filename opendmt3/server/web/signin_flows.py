"""The Sign-in tab's changes, each a flow of the wizard (web/wizard.py) in the sheet docked to the window's edge: a new
sign-in service added (over the tab), and each part of one provider changed (over its page): its connection and its
TLS (each checked before it is kept), who may sign in, how new people come in, where it is used, how a person's
leaving is seen, what is rarely changed, and a directory's person tried. Each step does what the API's twins do
(signin_tab: add, change, test_draft, test_change, test_person): the flows add no change of their own, only its order,
one question at a time, and a refusal in plain words with the one next step.

TAB_FLOWS and PAGE_FLOWS name them for the pages' addresses (?flow=); open_view and post_step are what
signin_pages.py calls, with the request (the addresses a provider lists are this site's as the browser reaches it).
"""

import json
import re
import time
import urllib.parse

from opendmt3.server import trust
from opendmt3.server.services import providers as pv
from opendmt3.server.settings import SettingsError
from opendmt3.server.web import oidc_pages, signin_tab, wizard
from opendmt3.server.web.common import _log_change

# The tab the new provider's sheet opens over, and the page a provider's sheets open over (BASE/<key>).
BASE = "/admin/sign_in"
# Seconds a check's answer is reused for the same values (a page drawn again after a refused answer, Back then Next).
CHECK_SECONDS = 60.0
# What a new provider is chosen as: an OpenID Connect provider, an LDAP directory, an Active Directory domain (a
# directory with Active Directory's preset).
CHOICES = ("oidc", "ldap", "ad")
# The doors a provider serves, in their order on the pages.
DOORS = ("site", "admin", "launcher")
# How new people come in, in their cards' order (the most open first).
PEOPLE = ("first", "held", "invitation", "off")
# The connection's fields of each kind, a row of the step a tuple; TLS's under Advanced.
CONNECT = {"oidc": (("issuer",), ("client_id", "client_secret")),
           "ldap": (("urls",), ("bind", "bind_password"), ("base",))}
TLS_FIELDS = ("tls", "tls_ca", "tls_cert", "tls_key")
# The TLS modes a provider's step offers: an OpenID Connect issuer on https is TLS whatever the mode (off and prefer
# are refused for it), a directory takes the four (StartTLS by its ldap:// address, LDAPS by ldaps://).
MODES = {"oidc": ("verify", "on"), "ldap": ("verify", "on", "prefer", "off")}
# What each field shows before anything is typed: made-up addresses and names in the shape the provider wants.
PLACEHOLDERS = {
    "issuer": "https://sso.example.test/realms/arcade", "client_id": "opendmt3",
    "urls": "ldaps://dc1.corp.example", "tls_ca": "/etc/opendmt3/corp-ca.pem",
    "bind.ad": "svc-opendmt3@corp.example", "bind.ldap": "cn=svc-opendmt3,ou=services,dc=example,dc=org",
    "base.ad": "OU=Staff,DC=corp,DC=example", "base.ldap": "ou=people,dc=example,dc=org",
    "name.oidc": "Keycloak", "name.ad": "Corp AD", "name.ldap": "Directory",
    "required.oidc": "dmt3-players", "required.ad": "CN=Arcade,OU=Groups,DC=corp,DC=example",
    "required.ldap": "cn=arcade,ou=groups,dc=example,dc=org",
}
# The parts of a provider's page rarely changed (its More), each a flow of its own fields: (name, kinds, fields).
MORE = (("page", ("oidc", "ldap"), ("name",)),
        ("claims", ("oidc",), ("scopes", "groups_claim", "userinfo")),
        ("names", ("ldap",), ("directory", "people", "names", "stable")),
        ("made", ("oidc", "ldap"), ("id_from", "dj_from")),
        ("groups", ("ldap",), ("groups", "group_base", "disabled")),
        ("tls", ("oidc", "ldap"), TLS_FIELDS),
        ("time", ("oidc",), ("skew",)),
        ("time", ("ldap",), ("connect_timeout", "answer_timeout", "connections")))


# ------------------------------------------------------------------------------------------- shared parts

def page_base(key):
    """The page a provider's sheets open over."""
    return "%s/%s" % (BASE, urllib.parse.quote(key))


def _language(ctx):
    return ctx.w.language


def _kind(ctx):
    """The draft's provider kind as the settings keep it (oidc or ldap)."""
    return ctx.values.get("kind") or "oidc"


def _preset(ctx):
    """The directory's preset (ad or ldap) a directory's words and placeholders follow; oidc for a provider."""
    if _kind(ctx) == "oidc":
        return "oidc"
    return ctx.values.get("directory") or "ad"


def _view(ctx):
    """The provider a page's flow changes, as signin_tab.one gives it (read once a request)."""
    if getattr(ctx, "_provider", None) is None:
        ctx._provider = signin_tab.one(ctx.site, getattr(ctx, "request", None), ctx.values["key"])
    return ctx._provider


def _kept(ctx):
    """{field: value} as the provider keeps it now (a secret's absent: never read back into a page)."""
    return {f["key"].rsplit(".", 1)[1]: f.get("value") for f in _view(ctx)["fields"]}


def _secret_set(ctx, name):
    """Whether the provider keeps a value of this secret field."""
    for f in _view(ctx)["fields"]:
        if f["key"].endswith("." + name):
            return bool(f.get("set"))
    return False


def _fixed(ctx):
    """{field: the variable that fixes it} of the provider (the deployment's): its step shows it as set there."""
    if ctx.values.get("key") is None:
        return {}
    return {f["key"].rsplit(".", 1)[1]: f.get("fixed_by") for f in _view(ctx)["fields"] if f.get("fixed_by")}


def _words(ctx, name):
    """A field's name in the reader's language (the settings model's own words)."""
    return pv.BY_NAME[name].words[1 if _language(ctx) == "ko" else 0]


def _field(ctx, name, kind=None, value=None, placeholder=None, hint=None, width=None, choices=None, words=None,
           groups=None, find=None):
    """One field of a step, as _wizard.html draws it: its name (the form's), its words, what is typed so far (a
    secret's and a certificate's never), what was wrong with it, and the variable that fixes it when one does."""
    f = pv.BY_NAME.get(name)
    kind = kind or {"bool": "tick", "choice": "choice", "secret": "secret", "pem": "pem", "int": "int"}.get(
        f.kind if f else "text", "text")
    shown = "" if value is None or kind in ("secret", "pem") else value
    return {"key": name, "name": name, "kind": kind, "width": width, "words": words or _words(ctx, name),
            "value": shown, "placeholder": placeholder, "hint": hint, "choices": choices,
            "error": ctx.errors.get(name), "fixed_by": _fixed(ctx).get(name), "groups": groups or [], "find": find}


def _start(ctx, names):
    """A page's flow's first values: the provider's kept ones of these fields, once (a secret never: left empty, the
    one kept stays)."""
    if ctx.values.get("started"):
        return
    ctx.values["started"] = True
    kept = _kept(ctx)
    ctx.values["kind"] = _view(ctx)["kind"] or "oidc"
    ctx.values["directory"] = kept.get("directory") or "ad"
    for name in names:
        if pv.BY_NAME[name].kind not in ("secret", "pem") and kept.get(name) not in (None, ""):
            ctx.values[name] = kept[name]


def _read(ctx, name, value):
    """A typed value as its setting takes it, or SettingsError in the reader's words of what it takes."""
    setting = pv.setting("draft", name)
    try:
        return setting.read(value)
    except SettingsError:
        f = pv.BY_NAME[name]
        if name == "issuer":
            words = ctx.w("signin.flow.error.issuer")
        elif name == "urls":
            words = ctx.w("signin.flow.error.urls")
        elif f.kind == "int" and f.more.get("low") is not None:
            words = ctx.w("flow.field.int", low=f.more["low"], high=f.more["high"])
        elif f.kind == "int":
            words = ctx.w("flow.field.number")
        elif f.kind == "choice":
            words = ctx.w("flow.field.choice")
        else:
            words = ctx.w("signin.flow.error.groups") if name in ("required", "admins") else ctx.w(
                "flow.field.choice")
        raise SettingsError(words, name) from None


def _take(ctx, form, names, errors):
    """The step's fields from the form into the draft: a text stripped (the addresses on one line, a space between
    two), empty taken out; a secret or a certificate kept as it was when left empty; a tick from its box; each read as
    its setting takes it, what was wrong said under its field."""
    v = ctx.values
    fixed = _fixed(ctx)
    for name in names:
        if name in fixed:
            # The deployment's: never sent, never changed here.
            continue
        kind = pv.BY_NAME[name].kind
        if kind == "bool":
            v[name] = form.get(name) == "on"
            continue
        if name not in form:
            continue
        raw = form.get(name) or ""
        value = " ".join(raw.split()) if name == "urls" else (raw if kind in ("pem", "secret") else raw.strip())
        if kind in ("secret", "pem") and not value.strip():
            # Left empty: the one typed before (or kept) stays.
            continue
        if value == "":
            v.pop(name, None)
            continue
        try:
            v[name] = _read(ctx, name, value)
        except SettingsError as e:
            errors[name] = str(e)
            if name in TLS_FIELDS:
                ctx.draft.asked.add(name)


def _needed(ctx, names, errors):
    """What the provider cannot work without, said under its empty field."""
    for name in names:
        if ctx.values.get(name) in (None, "") and name not in errors and name not in _fixed(ctx):
            errors[name] = ctx.w("flow.db.needed", what=_words(ctx, name))


def _take_removal(ctx, form):
    """The tick that takes the provider's client certificate and its key away: a pair typed with it goes too."""
    ctx.values["client_remove"] = form.get("client_remove") == "on"
    if ctx.values["client_remove"]:
        ctx.values.pop("tls_cert", None)
        ctx.values.pop("tls_key", None)


def _pair(ctx, errors):
    """A client certificate and its key go together: each typed one checked with the other (the one kept when only one
    is typed) before anything connects with them."""
    v = ctx.values
    if not (v.get("tls_cert") or v.get("tls_key")) or "tls_key" in errors or v.get("client_remove"):
        return
    cert, key = v.get("tls_cert"), v.get("tls_key")
    if ctx.values.get("key") and not (cert and key):
        cert = cert or (_kept_secret(ctx, "tls_cert"))
        key = key or (_kept_secret(ctx, "tls_key"))
    if not (cert and key):
        errors["tls_key" if cert else "tls_cert"] = ctx.w("signin.tls.pair")
        ctx.draft.asked.update(("tls_cert", "tls_key"))
        return
    try:
        trust.check_pair(cert, key)
    except trust.TrustError as e:
        errors["tls_key"] = ctx.w("trust.key_mismatch") if e.code == "key_mismatch" else ctx.w(
            "trust.unreadable_pem", why=str(e))
        ctx.draft.asked.update(("tls_cert", "tls_key"))
        v.pop("tls_key", None)


def _kept_secret(ctx, name):
    """A kept secret's or certificate's text (to check a new half against it, or to try a changed connection with it):
    the settings model's own value, never shown."""
    model, _ = pv._model(ctx.site.data_dir, None)
    return model.get("signin.%s.%s" % (ctx.values["key"], name))


def _changes(ctx, names):
    """{field: value} of the step's fields that differ from what the provider keeps (a secret typed is a change)."""
    kept = _kept(ctx)
    out = {}
    for name in names:
        if name in _fixed(ctx):
            continue
        kind = pv.BY_NAME[name].kind
        now = ctx.values.get(name)
        if kind in ("secret", "pem"):
            if now:
                out[name] = now
            continue
        if kind == "bool":
            if bool(now) != bool(kept.get(name)):
                out[name] = bool(now)
            continue
        if _plain(name, now) != _plain(name, kept.get(name)):
            out[name] = _plain(name, now)
    if "tls_cert" in names and ctx.values.get("client_remove") and (_view(ctx).get("tls") or {}).get("client"):
        # The kept pair taken away, together.
        out["tls_cert"], out["tls_key"] = None, None
    return out


def _plain(name, value):
    """A value as a change compares it: empty is none, and an empty list of groups is none too (the default)."""
    if value in ("", None) or (name in ("required", "admins") and value == "[]"):
        return None
    return value


def _shown(ctx, name, value):
    """A value as a review line says it: a choice in words, a tick as yes or no, a list of groups by their names, a
    secret never."""
    kind = pv.BY_NAME[name].kind
    if name in ("required", "admins"):
        # A list of groups by their names; none is none (everyone the service lets in, or no admin from it).
        return ", ".join(_group_name(g) for g in json.loads(value or "[]")) or ctx.w("signin.flow.none")
    if value in (None, ""):
        return ctx.w("signin.flow.default")
    if kind == "bool":
        return ctx.w("signin.more.yes" if value else "signin.more.no")
    if name == "tls":
        return ctx.w("settings.tls." + value)
    if kind == "choice" and name in ("groups", "userinfo", "directory", "provisioning", "standing"):
        return ctx.w("signin.choice.%s.%s" % (name, value))
    return str(value)


def _keep(ctx, changes):
    """Keep `changes` of the page's provider as the API's twin does (signin_tab.change: refused whole, in words), its
    line in the change log. {} once kept, else {"base": why}."""
    if not changes:
        return {}
    try:
        signin_tab.change(ctx.site, ctx.values["key"], changes)
    except (signin_tab.SettingsError, SettingsError, signin_tab.NotFound) as e:
        return {"base": str(e)}
    # The change log's own shape (log.change.settings): the keys, never a value.
    _log_change(ctx.site, ctx.user["login_id"], "changed the settings %s" % ", ".join(
        sorted("signin.%s.%s" % (ctx.values["key"], name) for name in changes)))
    ctx.draft.results["kept"] = sorted(changes)
    return {}


def _review_lines(ctx, names):
    """A change's review: each changed field as "its name: before → after" (a secret as a new one), or nothing."""
    kept = _kept(ctx)
    lines = []
    for name, value in _changes(ctx, names).items():
        if pv.BY_NAME[name].kind in ("secret", "pem"):
            lines.append(ctx.w("signin.flow.will.secret" if value else "signin.flow.will.removed",
                               what=_words(ctx, name)))
        else:
            lines.append(ctx.w("signin.flow.will.change", what=_words(ctx, name), old=_shown(ctx, name,
                                                                                             kept.get(name)),
                               new=_shown(ctx, name, value)))
    return lines or [ctx.w("flow.nothing")]


def _group_name(value):
    """A group as a chip says it: a DN's first part's value (CN=Arcade,OU=... -> Arcade), any other as it is."""
    first = value.split(",", 1)[0]
    return first.split("=", 1)[1].strip() if "=" in first else value


def _groups_field(ctx, name, find=None):
    """A list of groups as chips (each ticked to be kept), a slot to add one, and a directory's finder."""
    listed = json.loads(ctx.values.get(name) or "[]")
    hint = ctx.w("signin.flow.groups.hint." + ("find" if find else "type"))
    return _field(ctx, name, kind="groups", groups=[{"value": g, "name": _group_name(g)} for g in listed],
                  placeholder=ctx.w("signin.row.find_group") if find else PLACEHOLDERS.get(
                      "required." + _preset(ctx)), hint=hint, find=find,
                  words=ctx.w("signin.row.who." + name))


def _take_groups(ctx, form, name, errors):
    """A list of groups from its chips (those still ticked) and the slot (one or several, a line or a semicolon
    between two: a DN holds commas), kept as the settings keep it (JSON)."""
    if name in _fixed(ctx):
        return
    kept = [g for g in form.getlist(name) if g.strip()] if hasattr(form, "getlist") else (
        [form[name]] if form.get(name) else [])
    for typed in re.split(r"[;\n]", form.get("add_" + name, "") or ""):
        if typed.strip() and typed.strip() not in kept:
            kept.append(typed.strip())
    ctx.values[name] = json.dumps(kept) if kept else None


def _done(ctx, words):
    """The done step: what was kept, in one line."""
    return {"fact": words}


# ------------------------------------------------------------------------------------------- the check

def _where(kind, values):
    """(host, port) the words name: the issuer's, or a directory's first address's."""
    if kind == "oidc":
        found = urllib.parse.urlsplit(values.get("issuer") or "")
        return found.hostname or "", found.port or (443 if found.scheme == "https" else 80)
    first = ((values.get("urls") or "").split() or [""])[0]
    found = urllib.parse.urlsplit(first)
    return found.hostname or "", found.port or (636 if found.scheme == "ldaps" else 389)


# What a failure to reach a provider said (the system's words, in any language it uses: Linux, macOS, Windows), by
# what it means to an admin: the name not found, the port closed, no answer in time, no way there, the connection cut.
NETWORK = (
    ("name", ("name or service not known", "temporary failure in name resolution", "nodename nor servname",
              "getaddrinfo failed", "no address associated", "invalid server address", "errno -2]", "errno -3]",
              "errno -5]", "errno 8]", "errno 11001]", "errno 11004]", "name resolution")),
    ("refused", ("connection refused", "errno 111]", "errno 61]", "winerror 10061", "actively refused")),
    ("timeout", ("timed out", "timeout", "winerror 10060")),
    ("route", ("no route to host", "network is unreachable", "host is unreachable", "errno 113]", "errno 101]",
               "errno 65]", "errno 51]", "winerror 10065", "winerror 10051")),
    ("closed", ("connection reset", "remotedisconnected", "connection aborted", "eof occurred", "broken pipe",
                "errno 104]", "errno 54]", "winerror 10054", "connectionreseterror")),
)
# What a provider answered that is not the protocol's, by the words its client says it in (oidc.py, directory.py).
ANSWERS = (
    ("no_provider", "has no discovery document"), ("issuer", "names itself"), ("pkce", "does not offer pkce"),
    ("code_flow", "authorization code flow"), ("algorithms", "signs id tokens with none"),
    ("keys", "keys could not be read"), ("redirect", "answered a redirect"), ("document", "discovery document"),
    ("account", "service account could not sign in"), ("base", "refused the search under"),
)


def classify(kind, tested):
    """(the check a failed try failed at, the key of its words, or None for words of the server's own): the checks are
    "reach" (no answer, or a busy one), "encryption" (TLS: db/tls.py's code), "provider" (an OpenID Connect
    provider's answer), "account" (a directory's service account), "people" (where its people are)."""
    error, reason, code = tested.get("error"), tested.get("reason") or "", tested.get("tls_problem")
    lower = reason.lower()
    if code:
        return "encryption", "signin.tls." + code
    if error in ("busy", "paused"):
        return "reach", "signin.reach.busy"
    if error == "network":
        for what, marks in NETWORK:
            if any(mark in lower for mark in marks):
                return "reach", "signin.reach." + what
        return "reach", "signin.reach.other"
    if error == "answer":
        for what, mark in ANSWERS:
            if mark in lower:
                return {"account": "account", "base": "people"}.get(what, "provider"), "signin.answer." + what
        if re.search(r"answered 5\d\d", lower):
            return "provider" if kind == "oidc" else "reach", "signin.answer.server_error"
        return "provider" if kind == "oidc" else "reach", "signin.answer.other"
    # Not made: a library the server lacks, a standing that does not fit, an address that is always TLS.
    return "provider" if kind == "oidc" else "reach", None


def failure(w, kind, tested, values):
    """Why a provider's try failed, in plain words with the one next step: (the check it failed at, its words)."""
    host, port = _where(kind, values)
    reason = tested.get("reason") or ""
    stage, key = classify(kind, tested)
    if key is None:
        return stage, _short(reason)
    named = re.search(r"names itself '([^']*)'", reason)
    return stage, w(key, host=tested.get("host") or host if tested.get("tls_problem") else host, port=port,
                    why=_why(tested["tls_problem"], reason) if tested.get("tls_problem") else _short(reason),
                    issuer=named.group(1) if named else "?", bind=values.get("bind") or "",
                    base=values.get("base") or "")


def failing_words(w, kind, tested):
    """A failure in a few words for a provider's tile (its page says it whole, with what to do)."""
    _, key = classify(kind, tested)
    if key is None:
        return w("signin.tile.failing.problem")
    family, what = key.split(".")[1], key.split(".")[2]
    return w("signin.tile.failing." + (what if family == "reach" else family))


def _why(code, said):
    """The part of a TLS failure's English words that is its own (a file and why it cannot be read, OpenSSL's
    reason)."""
    from opendmt3.server.web.signin_pages import _why as why
    return why(code, said)


def _short(text):
    """The system's own words of a failure, after the address they start with, short."""
    text = re.sub(r"^\S+ (cannot be reached|did not answer): ", "", text or "")
    text = re.sub(r"^[\w.-]+: ", "", text)
    return text[:160]


def check_rows(w, kind, tested, values):
    """The rows of a provider's try ({key, name, state: on, wait, bad, quiet, words}): reached, its encryption, then an
    OpenID Connect provider's answer and how a person's leaving is seen, or a directory's service account and its
    people. A check after the one that failed is not tried (quiet). Shared with the provider page's Test."""
    rows = []
    host, port = _where(kind, values)
    order = ("reach", "encryption", "provider", "standing") if kind == "oidc" else ("reach", "encryption", "account",
                                                                                    "people")

    def row(key, state, words):
        rows.append({"key": key, "name": w("signin.check." + key), "state": state, "words": words})

    if not tested.get("ok"):
        failed, words = failure(w, kind, tested, values)
        at = order.index(failed)
        for i, key in enumerate(order):
            if i < at:
                # The checks before it passed, said as far as is known (the try stopped at the failed one).
                row(key, "on", w("signin.check.%s.passed" % key, address="%s:%s" % (host, port)))
            elif i == at:
                row(key, "bad", words)
            else:
                row(key, "quiet", w("flow.check.not_tried"))
        return rows
    said = tested.get("said") or {}
    secure = values.get("tls") or "verify"
    if kind == "oidc":
        row("reach", "on", w("flow.check.reach.yes", address="%s:%s" % (host, port), ms=tested.get("ms", 0)))
        if (values.get("issuer") or "").lower().startswith("https://"):
            row("encryption", "on" if secure == "verify" else "wait",
                w("signin.check.encryption.verify" if secure == "verify" else "signin.check.encryption.unchecked"))
        else:
            row("encryption", "wait", w("signin.check.encryption.plain"))
        row("provider", "on", w("signin.check.provider.yes", issuer=said.get("issuer", ""),
                                algorithms=", ".join(said.get("algorithms") or []) or "-"))
        offline = said.get("offline_access")
        row("standing", "on" if offline else "wait",
            w("signin.check.standing.offline" if offline else "signin.check.standing.no_offline"))
        return rows
    row("reach", "on", w("flow.check.reach.yes", address=said.get("address") or "%s:%s" % (host, port),
                         ms=tested.get("ms", 0)))
    if said.get("tls"):
        row("encryption", "on" if secure == "verify" else "wait",
            w("signin.check.encryption.verify" if secure == "verify" else "signin.check.encryption.unchecked"))
    else:
        row("encryption", "wait", w("signin.check.encryption.plain"))
    row("account", "on", w("signin.check.account.yes", bind=values.get("bind")) if values.get("bind") else
        w("signin.check.account.anonymous"))
    people = said.get("people") or 0
    row("people", "on" if people else "wait",
        w("signin.check.people.yes", n="1000+" if people >= 1000 else people, base=values.get("base") or "")
        if people else w("signin.check.people.none", base=values.get("base") or ""))
    return rows


def _given(ctx):
    """The draft's connection as the provider's try takes it ({field: value}): the step's fields as typed, with the
    directory's preset; a page's provider's kept values under them (signin_tab.test_change reads its secrets)."""
    v = ctx.values
    names = [n for row in CONNECT[_kind(ctx)] for n in row] + list(TLS_FIELDS)
    given = {name: v[name] for name in names if v.get(name) not in (None, "")}
    if v.get("client_remove"):
        # Tried without the kept pair, as it will be.
        given["tls_cert"], given["tls_key"] = None, None
    if _kind(ctx) == "ldap":
        given["directory"] = v.get("directory") or "ad"
    return given


def _signature(ctx):
    return repr(sorted(_given(ctx).items()))


def _run_check(ctx, again=False):
    """The provider tried with the draft's connection (a new one's: signin_tab.test_draft; a kept one's changes:
    signin_tab.test_change), kept in the draft for CHECK_SECONDS for the same values."""
    found = ctx.draft.results.get("check")
    if found and not again and found["signature"] == _signature(ctx) and time.monotonic() - found["at"] < CHECK_SECONDS:
        return found
    if ctx.values.get("key"):
        tested = signin_tab.test_change(ctx.site, ctx.values["key"], _given(ctx))
    else:
        tested = signin_tab.test_draft(ctx.site, _kind(ctx), _given(ctx))
    found = ctx.draft.results["check"] = {"signature": _signature(ctx), "at": time.monotonic(), "tested": tested}
    return found


def _values_for_words(ctx):
    """The values the check's words name (the address, the service account, the base): typed, else kept."""
    out = dict(_kept(ctx)) if ctx.values.get("key") else {}
    out.update({k: v for k, v in ctx.values.items() if isinstance(v, str)})
    return out


def check_content(ctx, connect_step):
    """The check step: its rows; a certificate no known authority signed asks for that authority's file on the spot;
    a client certificate asked for or refused goes back to the connection's step, its Advanced open."""
    tested = _run_check(ctx)["tested"]
    rows = check_rows(ctx.w, _kind(ctx), tested, _values_for_words(ctx))
    code = tested.get("tls_problem")
    ask_client = code in ("client_cert_required", "client_cert_refused", "key_mismatch")
    if ask_client:
        ctx.draft.asked.update(("tls_cert", "tls_key"))
    return {"checks": rows, "passed": bool(tested.get("ok")), "ask_authority": code == "unknown_authority",
            "ask_client": wizard.address(ctx.base, ctx.draft.flow, connect_step, ctx.draft.id) if ask_client else None,
            "replace": None, "again": ctx.w("flow.check.again")}


def check_waiting(ctx):
    found = ctx.draft.results.get("check")
    return not (found and found["tested"].get("ok"))


def check_accept(ctx, form):
    if form.get("go") == "again":
        pem = (form.get("pem") or "").strip() or (form.get("uploaded") or "").strip()
        if pem:
            # The authority dropped beside a certificate no known one signed: kept as the trusted ones are (every
            # outgoing connection's, the Server tab's list), the change log saying so.
            try:
                added = trust.add(ctx.site.data_dir, pem)
            except trust.TrustError as e:
                return {"base": ctx.w("trust." + e.code, subject=e.subject or "")}
            _log_change(ctx.site, ctx.user["login_id"], "trusted the authority %s" % ", ".join(
                a["subject"] for a in added))
        _run_check(ctx, again=True)
        return {}
    if not _run_check(ctx)["tested"].get("ok"):
        return {"base": ctx.w("signin.flow.check.failed")}
    return {}


# ------------------------------------------------------------------------------------------- a new provider

def kind_content(ctx):
    chosen = ctx.values.get("choice")
    cards = []
    for value, icon in (("oidc", "signin-oidc"), ("ad", "signin-ad"), ("ldap", "signin-ldap")):
        cards.append({"value": value, "icon": icon, "title": ctx.w("signin.flow.kind." + value),
                      "fact": ctx.w("signin.flow.kind.%s.fact" % value),
                      "needs": ctx.w("signin.flow.kind.%s.needs" % value), "current": False,
                      "chosen": chosen == value, "off": False})
    return {"field": "choice", "choices": cards}


def kind_accept(ctx, form):
    chosen = form.get("choice")
    if chosen not in CHOICES:
        return {"base": ctx.w("signin.flow.kind.choose")}
    if ctx.values.get("choice") not in (None, chosen):
        # Another kind: the other kind's connection goes with it (an issuer is no directory's address).
        for name in [n for rows in CONNECT.values() for row in rows for n in row] + ["required"]:
            ctx.values.pop(name, None)
    ctx.values["choice"] = chosen
    ctx.values["kind"] = "oidc" if chosen == "oidc" else "ldap"
    ctx.values["directory"] = chosen if chosen != "oidc" else None
    return {}


def connect_content(ctx):
    """The connection's few fields (a page's provider's kept ones filled in), its TLS under Advanced: open when a check
    asked for one of its fields or one was wrong."""
    if ctx.values.get("key"):
        _start(ctx, [n for row in CONNECT[_view(ctx)["kind"] or "oidc"] for n in row] + list(TLS_FIELDS))
    kind, preset, v = _kind(ctx), _preset(ctx), ctx.values
    groups = []
    for row in CONNECT[kind]:
        fields = []
        for name in row:
            placeholder = PLACEHOLDERS.get("%s.%s" % (name, preset), PLACEHOLDERS.get(name))
            hint = None
            if pv.BY_NAME[name].kind == "secret":
                kept = v.get(name) or (v.get("key") and _secret_set(ctx, name))
                hint = ctx.w("settings.password.set") if kept else (
                    ctx.w("signin.new.secret.hint") if name == "client_secret" else None)
            elif name == "issuer":
                hint = ctx.w("signin.flow.issuer.hint")
            elif name == "urls":
                hint = ctx.w("signin.flow.urls.hint")
            elif name == "base":
                hint = ctx.w("signin.flow.base.hint." + preset)
            fields.append(_field(ctx, name, value=v.get(name), placeholder=placeholder, hint=hint))
        groups.append(fields)
    modes = [{"value": m, "words": ctx.w("settings.tls_short." + m)} for m in MODES[kind]]
    kept_client = (_view(ctx).get("tls") or {}).get("client") if v.get("key") else None
    cert_kept = bool(v.get("tls_cert")) or bool(kept_client)
    if v.get("tls_cert"):
        # Typed in this sheet: its facts as the settings will show them.
        facts = _client_facts(ctx, pv.pem_facts(v["tls_cert"]))
    else:
        facts = _client_facts(ctx, kept_client)
    advanced = [
        _field(ctx, "tls", value=v.get("tls") or "verify", choices=modes),
        _field(ctx, "tls_ca", value=v.get("tls_ca"), placeholder=PLACEHOLDERS["tls_ca"],
               hint=ctx.w("flow.db.tls_ca.hint")),
        _field(ctx, "tls_cert", hint=ctx.w("settings.pem.kept", facts=facts) if cert_kept else
               ctx.w("settings.pem.none")),
        _field(ctx, "tls_key", kind="pem", hint=ctx.w("settings.key.set") if cert_kept else ctx.w("settings.key.none"))]
    if v.get("key") and (_view(ctx).get("tls") or {}).get("client") and "tls_cert" not in _fixed(ctx):
        # The pair the provider keeps, taken away together (a certificate alone is never kept).
        advanced.append(_field(ctx, "client_remove", kind="tick", value=v.get("client_remove"),
                               words=ctx.w("signin.tls.client_remove")))
    asked = any(f["error"] for f in advanced) or bool(ctx.draft.asked & set(TLS_FIELDS))
    return {"groups": groups, "advanced": advanced, "advanced_open": asked,
            "advanced_said": ctx.w("flow.db.advanced", tls=ctx.w("settings.tls." + (v.get("tls") or "verify")))}


def _client_facts(ctx, client):
    """A client certificate's facts in words (its subject and last day), as the provider's page says them."""
    from opendmt3.server.web.signin_pages import _client_words
    return _client_words(ctx.w, client)


def connect_accept(ctx, form):
    kind = _kind(ctx)
    names = [n for row in CONNECT[kind] for n in row]
    errors = {}
    _take(ctx, form, names + list(TLS_FIELDS), errors)
    _take_removal(ctx, form)
    if kind == "oidc" and (ctx.values.get("issuer") or "").lower().startswith("https://") and ctx.values.get(
            "tls") in ("off", "prefer"):
        # An https issuer is TLS whatever the mode: off and prefer would be refused when it is made.
        errors["tls"] = ctx.w("signin.flow.error.tls_https")
        ctx.draft.asked.add("tls")
    _needed(ctx, pv.REQUIRED[kind], errors)
    if kind == "ldap" and ctx.values.get("bind") and not (ctx.values.get("bind_password") or (
            ctx.values.get("key") and _secret_set(ctx, "bind_password"))) and "bind_password" not in errors:
        # A service account signs in with its password; with neither, the directory is searched anonymously.
        errors["bind_password"] = ctx.w("flow.db.needed", what=_words(ctx, "bind_password"))
    _pair(ctx, errors)
    return errors


def people_content(ctx):
    """How new people come in, a card each, the groups that may sign in under them (optional)."""
    if ctx.values.get("key"):
        _start(ctx, ["provisioning", "required"])
    chosen = ctx.values.get("provisioning") or ("first" if not ctx.values.get("key") else "off")
    cards = [{"value": way, "icon": "people-" + way, "title": ctx.w("signin.flow.people." + way),
              "fact": ctx.w("signin.flow.people.%s.fact" % way), "needs": None, "current": False,
              "chosen": chosen == way, "off": False} for way in PEOPLE]
    under = [] if ctx.values.get("key") else [_groups_field(ctx, "required")]
    return {"field": "provisioning", "choices": cards, "under": under}


def people_accept(ctx, form):
    way = form.get("provisioning")
    if way not in PEOPLE:
        return {"base": ctx.w("signin.flow.people.choose")}
    ctx.values["provisioning"] = way
    errors = {}
    if not ctx.values.get("key"):
        _take_groups(ctx, form, "required", errors)
    return errors


def where_content(ctx):
    """A new provider's name on the sign-in page and the doors it serves."""
    v = ctx.values
    fields = [[_field(ctx, "name", value=v.get("name"), placeholder=PLACEHOLDERS["name." + (v.get("choice") or
                                                                                              "oidc")],
                      hint=ctx.w("signin.flow.name.hint"))]]
    # Its places a tick a line, each with what it is.
    fields += [[_field(ctx, door, value=v.get(door, door != "admin"), words=ctx.w("signin.switch." + door),
                       hint=ctx.w("signin.flow.door.%s.hint" % door))] for door in DOORS]
    return {"groups": fields}


def where_accept(ctx, form):
    errors = {}
    name = (form.get("name") or "").strip()
    if not name:
        errors["name"] = ctx.w("signin.new.name.missing")
    elif len(name) > 40:
        errors["name"] = ctx.w("signin.flow.error.name")
    else:
        ctx.values["name"] = name
    for door in DOORS:
        ctx.values[door] = form.get(door) == "on"
    if not any(ctx.values[door] for door in DOORS) and "name" not in errors:
        errors["base"] = ctx.w("signin.flow.where.none")
    return errors


def _new_key(ctx):
    """The new provider's key, made from its name (numbered when taken)."""
    from opendmt3.server.web.signin_pages import _key_from
    return ctx.draft.results.get("key") or _key_from(ctx.values.get("name"), signin_tab.provider_keys(ctx.site))


def _addresses(ctx, key):
    """The addresses an OpenID Connect provider's client lists of this server, under the provider's key."""
    request = getattr(ctx, "request", None)
    if request is None:
        return None
    return {"back": oidc_pages.back_address(ctx.site, request, key),
            "logout": oidc_pages.logout_address(ctx.site, request, key)}


def new_review_content(ctx):
    v = ctx.values
    kind = _kind(ctx)
    where = v.get("issuer") if kind == "oidc" else ", ".join((v.get("urls") or "").split())
    lines = [ctx.w("signin.flow.will.add", name=v.get("name", ""), kind=ctx.w("signin.flow.kind." + v.get("choice",
                                                                                                          "oidc")),
                   where=where),
             # Its key said where it is made (its page's sentence on taking it out names it again).
             ctx.w("signin.flow.will.key", provider=_new_key(ctx)),
             ctx.w("signin.flow.will.doors", doors=_join(ctx, [ctx.w("signin.tile.door." + d) for d in DOORS
                                                               if v.get(d)])),
             ctx.w("signin.flow.will.people." + (v.get("provisioning") or "first"))]
    groups = json.loads(v.get("required") or "[]")
    if groups:
        lines.append(ctx.w("signin.flow.will.groups", groups=", ".join(_group_name(g) for g in groups)))
    note = ctx.w("signin.flow.will.addresses") if kind == "oidc" else None
    return {"lines": lines, "note": note}


def _join(ctx, items):
    """A list in a sentence: "a, b and c" (Korean: "a·b·c")."""
    if not items:
        return ""
    if ctx.w.language == "ko":
        return "·".join(items)
    if len(items) == 1:
        return items[0]
    return "%s %s %s" % (", ".join(items[:-1]), ctx.w("signin.flow.and"), items[-1])


def new_review_accept(ctx, form):
    """Kept as the API's twin keeps one (signin_tab.add, in use at once), its line in the change log."""
    v = ctx.values
    kind = _kind(ctx)
    fields = {name: v[name] for name in [n for row in CONNECT[kind] for n in row] + list(TLS_FIELDS) + ["required"]
              if v.get(name) not in (None, "")}
    if kind == "ldap":
        fields["directory"] = v.get("directory") or "ad"
    fields.update(name=v.get("name"), enabled=True, provisioning=v.get("provisioning") or "first",
                  **{door: bool(v.get(door)) for door in DOORS})
    key = _new_key(ctx)
    try:
        signin_tab.add(ctx.site, key, kind, fields)
    except (SettingsError, signin_tab.SettingsError) as e:
        return {"base": str(e)}
    _log_change(ctx.site, ctx.user["login_id"], "added the sign-in provider %s" % key)
    ctx.draft.results["key"] = key
    return {}


def new_done_content(ctx):
    key = ctx.draft.results.get("key")
    out = {"fact": ctx.w("signin.flow.done.added", name=ctx.values.get("name", ""))}
    addresses = _addresses(ctx, key) if key and _kind(ctx) == "oidc" else None
    if addresses:
        # What the provider's client lists of this server, an address a line (each pasted on its own there), what each
        # is said over them.
        out["code"] = "%s\n%s\n" % (addresses["back"], addresses["logout"])
        out["code_words"], out["code_wrap"] = ctx.w("signin.flow.code.words"), True
    if key:
        # Its own page next (its people, its Test, each part's change), beside Close.
        out["also"] = (page_base(key), ctx.w("signin.flow.open"))
    return out


NEW = wizard.Flow("new", "signin.flow.new", [
    wizard.Step("kind", "signin.flow.step.kind", "signin.flow.q.kind", "choose", content=kind_content,
                accept=kind_accept),
    wizard.Step("connect", "signin.flow.step.connect", "signin.flow.q.connect", "fields", content=connect_content,
                accept=connect_accept),
    wizard.Step("check", "signin.flow.step.check", "signin.flow.q.check", "checks",
                content=lambda ctx: check_content(ctx, "connect"), accept=check_accept, waiting=check_waiting),
    wizard.Step("people", "signin.flow.step.people", "signin.flow.q.people", "choose", content=people_content,
                accept=people_accept),
    wizard.Step("where", "signin.flow.step.where", "signin.flow.q.where", "fields", content=where_content,
                accept=where_accept),
    wizard.Step("review", "signin.flow.step.review", "signin.flow.q.review", "review", content=new_review_content,
                accept=new_review_accept, main=lambda ctx: ctx.w("signin.flow.add", name=ctx.values.get("name", ""))),
    wizard.Step("done", "flow.step.done", "signin.flow.q.done", "done", content=new_done_content),
])


# ------------------------------------------------------------------------------------------- a provider's parts

def _name(ctx):
    return _view(ctx)["name"]


def _title(key):
    """A page's flow's title: the change's words with the provider's name."""
    return lambda ctx: ctx.w("signin.flow.title." + key, name=_name(ctx))


def _kept_done():
    return wizard.Step("done", "flow.step.done", "flow.q.done", "done",
                       content=lambda ctx: _done(ctx, ctx.w("signin.flow.done.kept" if ctx.draft.results.get("kept")
                                                            else "flow.nothing")))


def _connection_names(ctx):
    return [n for row in CONNECT[_view(ctx)["kind"] or "oidc"] for n in row] + list(TLS_FIELDS)


def _review_of(names_of):
    """A review step whose fields come from the provider (its kind)."""
    def content(ctx):
        return {"lines": _review_lines(ctx, names_of(ctx))}

    def accept(ctx, form):
        return _keep(ctx, _changes(ctx, names_of(ctx)))
    return wizard.Step("review", "flow.step.review", "flow.q.review", "review", content=content, accept=accept,
                       main=lambda ctx: ctx.w("signin.flow.keep"))


CONNECTION = wizard.Flow("connection", _title("connection"), [
    wizard.Step("connect", "signin.flow.step.connect", "signin.flow.q.connect", "fields", content=connect_content,
                accept=connect_accept),
    wizard.Step("check", "signin.flow.step.check", "signin.flow.q.check", "checks",
                content=lambda ctx: check_content(ctx, "connect"), accept=check_accept, waiting=check_waiting),
    _review_of(_connection_names),
    _kept_done(),
])


def who_content(ctx):
    _start(ctx, ["required", "admins"])
    find = "%s/groups" % page_base(ctx.values["key"]) if _kind(ctx) == "ldap" else None
    return {"groups": [[_groups_field(ctx, "required", find)], [_groups_field(ctx, "admins", find)]]}


def who_accept(ctx, form):
    errors = {}
    for name in ("required", "admins"):
        _take_groups(ctx, form, name, errors)
    return errors


WHO = wizard.Flow("who", _title("who"), [
    wizard.Step("groups", "signin.flow.step.groups", "signin.flow.q.groups", "fields", content=who_content,
                accept=who_accept, lead="signin.flow.groups.lead"),
    _review_of(lambda ctx: ["required", "admins"]),
    _kept_done(),
])

PEOPLE_FLOW = wizard.Flow("people", _title("people"), [
    wizard.Step("people", "signin.flow.step.people", "signin.flow.q.people", "choose", content=people_content,
                accept=people_accept),
    _review_of(lambda ctx: ["provisioning"]),
    _kept_done(),
])


def use_content(ctx):
    _start(ctx, ["enabled"] + list(DOORS))
    on = ctx.values.get("enabled", True)
    cards = [{"value": value, "icon": icon, "title": ctx.w("signin.flow.use." + value),
              "fact": ctx.w("signin.flow.use.%s.fact" % value, name=_name(ctx)), "needs": None, "current": False,
              "chosen": (value == "on") == bool(on), "off": False}
             for value, icon in (("on", "signin-" + _preset(ctx)), ("off", "power"))]
    return {"field": "use", "choices": cards}


def use_accept(ctx, form):
    if form.get("use") not in ("on", "off"):
        return {"base": ctx.w("signin.flow.use.choose")}
    ctx.values["enabled"] = form["use"] == "on"
    return {}


def doors_content(ctx):
    cards = [{"value": "on", "field": door, "icon": "door-" + door, "title": ctx.w("signin.switch." + door),
              "fact": ctx.w("signin.flow.door.%s.hint" % door), "needs": None, "current": False,
              "chosen": bool(ctx.values.get(door)), "off": door in _fixed(ctx)} for door in DOORS]
    return {"field": "doors", "choices": cards, "multiple": True}


def doors_accept(ctx, form):
    for door in DOORS:
        if door not in _fixed(ctx):
            ctx.values[door] = form.get(door) == "on"
    if not any(ctx.values.get(door) for door in DOORS):
        return {"base": ctx.w("signin.flow.where.none")}
    return {}


WHERE = wizard.Flow("where", _title("where"), [
    wizard.Step("use", "signin.flow.step.use", "signin.flow.q.use", "choose", content=use_content, accept=use_accept),
    wizard.Step("doors", "signin.flow.step.doors", "signin.flow.q.doors", "choose", content=doors_content,
                accept=doors_accept, skip=lambda ctx: not ctx.values.get("enabled", True)),
    _review_of(lambda ctx: ["enabled"] + list(DOORS)),
    _kept_done(),
])


def standing_content(ctx):
    _start(ctx, ["standing", "check_minutes", "local_passwords", "signout"])
    kind = _kind(ctx)
    ways = pv.STANDING_OF.get(kind, ("sign-in",))
    chosen = ctx.values.get("standing") or ways[0]
    cards = [{"value": way, "icon": "standing-" + way, "title": ctx.w("signin.flow.standing." + way),
              "fact": ctx.w("signin.flow.standing.%s.fact" % way, name=_name(ctx)), "needs": None,
              "current": False, "chosen": chosen == way, "off": False} for way in ways]
    under = [_field(ctx, "check_minutes", value=ctx.values.get("check_minutes") or 60,
                    words=ctx.w("signin.flow.minutes"), hint=ctx.w("signin.flow.minutes.hint")),
             _field(ctx, "local_passwords", value=ctx.values.get("local_passwords"),
                    hint=ctx.w("signin.flow.local_passwords.hint"))]
    if kind == "oidc":
        under.append(_field(ctx, "signout", value=ctx.values.get("signout"), hint=ctx.w("signin.flow.signout.hint")))
    return {"field": "standing", "choices": cards, "under": under}


def standing_accept(ctx, form):
    ways = pv.STANDING_OF.get(_kind(ctx), ("sign-in",))
    if form.get("standing") not in ways:
        return {"base": ctx.w("signin.flow.standing.choose")}
    ctx.values["standing"] = form["standing"]
    errors = {}
    _take(ctx, form, ["check_minutes", "local_passwords"] + (["signout"] if _kind(ctx) == "oidc" else []), errors)
    return errors


STANDING = wizard.Flow("standing", _title("standing"), [
    wizard.Step("standing", "signin.flow.step.standing", "signin.flow.q.standing", "choose",
                content=standing_content, accept=standing_accept),
    _review_of(lambda ctx: ["standing", "check_minutes", "local_passwords"] + (
        ["signout"] if _kind(ctx) == "oidc" else [])),
    _kept_done(),
])


def _part_fields(part):
    """A More part's field names for the draft's provider."""
    def names(ctx):
        kind = _view(ctx)["kind"] or "oidc"
        for name, kinds, fields in MORE:
            if name == part and kind in kinds:
                return list(fields)
        return []
    return names


def part_content(part):
    names_of = _part_fields(part)

    def content(ctx):
        names = names_of(ctx)
        _start(ctx, names)
        defaults = _defaults(ctx)
        fields = []
        for name in names:
            f = pv.BY_NAME[name]
            if f.kind == "choice":
                choices = [{"value": c, "words": ctx.w("signin.choice.%s.%s" % (name, c))}
                           for c in (f.more.get("choices") or ())]
                fields.append([_field(ctx, name, value=ctx.values.get(name) or defaults.get(name), choices=choices)])
            else:
                default = defaults.get(name)
                fields.append([_field(ctx, name, value=ctx.values.get(name),
                                      placeholder=str(default) if default not in (None, "") else None,
                                      hint=ctx.w("signin.page.default", value=default) if default not in (None, "")
                                      else None)])
        return {"groups": fields}
    return content


def part_accept(part):
    names_of = _part_fields(part)

    def accept(ctx, form):
        errors = {}
        _take(ctx, form, names_of(ctx), errors)
        if "name" in names_of(ctx) and not ctx.values.get("name"):
            errors["name"] = ctx.w("signin.new.name.missing")
        return errors
    return accept


def _defaults(ctx):
    """{field: the value the server uses when the field is empty} for the provider's kind (signin_pages')."""
    from opendmt3.server.web.signin_pages import _defaults as defaults
    return defaults(_view(ctx))


def _part_flow(part):
    names_of = _part_fields(part)
    steps = [wizard.Step("fields", "signin.flow.step.part." + part, "signin.flow.q.part." + part, "fields",
                         content=part_content(part), accept=part_accept(part))]
    if part == "tls":
        # TLS changed is tried before it is kept, as the connection is.
        steps = [wizard.Step("connect", "signin.flow.step.part.tls", "signin.flow.q.part.tls", "fields",
                             content=tls_content, accept=tls_accept),
                 wizard.Step("check", "signin.flow.step.check", "signin.flow.q.check", "checks",
                             content=lambda ctx: check_content(ctx, "connect"), accept=check_accept,
                             waiting=check_waiting)]
    return wizard.Flow(part, _title("part." + part), steps + [_review_of(names_of), _kept_done()])


def tls_content(ctx):
    """The TLS part alone: the connection's Advanced fields, open."""
    content = connect_content(ctx)
    return {"groups": [[f] for f in content["advanced"]]}


def tls_accept(ctx, form):
    errors = {}
    _take(ctx, form, list(TLS_FIELDS), errors)
    _take_removal(ctx, form)
    if _kind(ctx) == "oidc" and (_kept(ctx).get("issuer") or "").lower().startswith("https://") and ctx.values.get(
            "tls") in ("off", "prefer"):
        errors["tls"] = ctx.w("signin.flow.error.tls_https")
    _pair(ctx, errors)
    return errors


def person_content(ctx):
    found = ctx.draft.results.get("person")
    return {"groups": [[_field(ctx, "person_name", kind="text", value=ctx.values.get("person_name"),
                               words=ctx.w("signin.page.person.name"), placeholder="alice")],
                       [_field(ctx, "person_password", kind="secret", words=ctx.w("signin.password"))]],
            "tried": found}


def person_accept(ctx, form):
    name = (form.get("person_name") or "").strip()
    password = form.get("person_password") or ""
    errors = {}
    if not name:
        errors["person_name"] = ctx.w("flow.db.needed", what=ctx.w("signin.page.person.name"))
    if not password:
        errors["person_password"] = ctx.w("flow.db.needed", what=ctx.w("signin.password"))
    if errors:
        return errors
    ctx.values["person_name"] = name
    # The password is used once, here, and never kept in the draft.
    ctx.draft.results["person"] = signin_tab.test_person(ctx.site, ctx.values["key"], name, password)
    return {}


def result_content(ctx):
    """What signing in would make of the person tried: a row each, nothing made."""
    found = ctx.draft.results.get("person") or {"ok": False, "error": "none", "reason": ""}
    w = ctx.w
    rows = []

    def row(key, state, words):
        rows.append({"key": key, "name": w("signin.person." + key), "state": state, "words": words})
    if not found.get("ok"):
        reason = found.get("error")
        if reason in ("network", "tls", "answer", "busy", "paused"):
            _, words = failure(w, "ldap", {"error": reason, "reason": found.get("reason")}, _kept(ctx))
            row("password", "bad", words)
        else:
            row("password", "bad", w("signin.person.refused." + (reason if reason in ("wrong", "disabled",
                                                                                      "outside") else "wrong")))
        return {"checks": rows, "passed": True, "again": None}
    p = found["person"]
    row("password", "on", w("signin.person.password.yes", name=ctx.values.get("person_name", "")))
    row("groups", "on" if p["groups"] else "wait", w("signin.person.groups.yes", groups=", ".join(
        _group_name(g) for g in p["groups"][:6])) if p["groups"] else w("signin.person.groups.none"))
    row("allowed", "on" if p["allowed"] else "bad", w("signin.person.allowed." + ("yes" if p["allowed"] else "no")))
    row("admin", "on" if p["admin"] else "quiet", w("signin.person.admin." + ("yes" if p["admin"] else "no")))
    row("account", "on", w("signin.person.account.linked", login_id=p["linked_to"]) if p["linked_to"] else
        w("signin.person.account.made", login_id=p["login_id"], dj=p["dj_name"]))
    return {"checks": rows, "passed": True, "again": None}


PERSON = wizard.Flow("person", _title("person"), [
    wizard.Step("person", "signin.flow.step.person", "signin.flow.q.person", "fields", content=person_content,
                accept=person_accept, main=lambda ctx: ctx.w("signin.page.person.try"),
                lead="signin.flow.person.lead"),
    wizard.Step("result", "signin.flow.step.result", "signin.flow.q.result", "checks", content=result_content,
                main=lambda ctx: ctx.w("wizard.close")),
])

TAB_FLOWS = {NEW.name: NEW}
PAGE_FLOWS = {f.name: f for f in (CONNECTION, WHO, PEOPLE_FLOW, WHERE, STANDING, PERSON)}
for _part in ("page", "claims", "names", "made", "groups", "tls", "time"):
    PAGE_FLOWS[_part] = _part_flow(_part)


# ------------------------------------------------------------------------------------------- the pages' calls

def slow(name, step):
    """Whether drawing or answering this step asks a provider (seconds at worst): the pages run every step on a long
    work's thread anyway; this says which may wait on someone else's server."""
    return step in ("check", "result") or (name == "person" and step == "person")


def available(site, name, key=None):
    """Whether the flow may change anything here: a new provider not when the deployment gives the list; a provider's
    part when the provider is there and not every field of it is the deployment's; a person tried on a directory."""
    if key is None:
        return name in TAB_FLOWS and not signin_tab.model(site)["fixed_by"]
    if name not in PAGE_FLOWS:
        return False
    try:
        one = signin_tab.one(site, None, key)
    except signin_tab.NotFound:
        return False
    kind = one["kind"] or "oidc"
    if name == "person":
        return kind == "ldap" and one["state"] == "ready"
    parts = [fields for part, kinds, fields in MORE if part == name and kind in kinds]
    if name in [part for part, _, _ in MORE] and not parts:
        # A part the other kind has (claims are an OpenID Connect provider's, names a directory's).
        return False
    fixed = {f["key"].rsplit(".", 1)[1] for f in one["fields"] if f.get("fixed_by")}
    names = {"connection": [n for row in CONNECT[kind] for n in row] + list(TLS_FIELDS),
             "who": ["required", "admins"], "people": ["provisioning"], "where": ["enabled"] + list(DOORS),
             "standing": ["standing", "check_minutes", "local_passwords"]}.get(name) or (parts[0] if parts else [])
    return not names or not all(n in fixed for n in names)


def _context(site, w, draft, user, request, base, errors=None):
    ctx = wizard.Context(site, w, draft, user, errors)
    # The request (the addresses a provider lists are this site's as the browser reached it) and the sheet's page.
    ctx.request, ctx.base = request, base
    return ctx


def open_view(site, w, user, request, name, step, draft_id, key=None, errors=None):
    """The sheet's model for a page's address (?flow=&step=&draft=), a new draft when the address names none of the
    admin's (for that provider); None for a flow there is none of here."""
    flows, base = (TAB_FLOWS, BASE) if key is None else (PAGE_FLOWS, page_base(key))
    flow = flows.get(name)
    if flow is None or not available(site, name, key):
        return None
    draft = site.drafts.get(draft_id, user["id"], _draft_flow(name, key)) if draft_id else None
    if draft is None:
        # A new draft starts at the first step, whatever step the address names (another admin's draft, or one left
        # too long, is never taken up at its later steps with nothing typed).
        draft = site.drafts.start(_draft_flow(name, key), user["id"])
        draft.values["key"], step = key, None
    return wizard.view(flow, _context(site, w, draft, user, request, base, errors), step, base)


def _draft_flow(name, key):
    """A draft's flow as the drafts keep it: a provider's part names its provider (a draft of one provider's never
    opens over another's page)."""
    return name if key is None else "%s:%s" % (key, name)


def post_step(site, w, user, request, form, key=None):
    """A step's answer posted: (the address to go to, what was wrong or None, the draft). A draft that is gone (another
    admin's, or left too long) starts the flow again from its first step."""
    flows, base = (TAB_FLOWS, BASE) if key is None else (PAGE_FLOWS, page_base(key))
    flow = flows.get(form.get("flow"))
    if flow is None or not available(site, flow.name, key):
        return base, None, None
    draft = site.drafts.get(form.get("draft"), user["id"], _draft_flow(flow.name, key))
    if draft is None:
        draft = site.drafts.start(_draft_flow(flow.name, key), user["id"])
        draft.values["key"] = key
        return wizard.address(base, flow.name, None, draft.id), None, draft
    # The draft's flow as its pages' addresses name it (a provider's part by its own name).
    ctx = _context(site, w, draft, user, request, base)
    draft.flow_name = flow.name
    where, said = wizard.answer(flow, ctx, form.get("step"), form)
    if where == "same":
        return None, said, draft
    if where == "done":
        site.drafts.end(draft.id)
        return base, None, draft
    return wizard.address(base, flow.name, said, draft.id), None, draft
