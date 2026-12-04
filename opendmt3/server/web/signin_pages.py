"""The admin site's Sign-in tab, a provider's page, and the ways in on a player's page and on the Account page: the
pages of signin_tab.py's model, whose API twins are api_signin.py's. Every action is a form post with the page's form
token; what is done or refused is said by the page's toast.

The pages show facts, not fields: the tab is the ways in as tiles (an icon, a lamp, one
plain sentence, two facts, the key that opens its page) beside the players' sign-in page as it will look, an empty
state drawn when there is no service yet, and the invitations as lines; a provider's page is its head (what it is,
its lamp, its figures) and its settings as rows read as sentences. Every change is made a step at a time in the sheet
docked to the window's edge (signin_flows.py, web/wizard.py): a new sign-in service over the tab, each part of a
provider over its page, its connection tried before it is kept, a failure said in plain words with the one next
step; nothing is changed in place.

- /admin/sign_in: the tab (POST: an invitation made, given a new link, revoked; a provider taken out; a step of the
  new service's sheet).
- /admin/sign_in/new: the older address of a new provider's steps: the tab with its sheet open.
- /admin/sign_in/{key}: a provider (POST: Test, Move up, a step of one of its sheets).
- /admin/sign_in/{key}/groups?q=: a directory's groups for the sheet's group picker (JSON; the API's twin is
  POST /api/v1/server/sign_in/providers/{key}/find_groups).
- /admin/players/{login_id}/ways and /account/ways: the forms of the Ways in lists.
"""

import hmac
import json
import re
import time
import urllib.parse

from markupsafe import Markup
from starlette.responses import JSONResponse
from starlette.routing import Route

from opendmt3.server import trust
from opendmt3.server.db import tls as tlsmod
from opendmt3.server.services import invitations as inv
from opendmt3.server.services import providers as pv
from opendmt3.server.services.reach import Unreachable
from opendmt3.server.web import outside, signin_flows, signin_tab, strings, wizard
from opendmt3.server.web.common import _not_found, _players_address, _redirect
from opendmt3.server.web.work import long

# What is rarely changed, by the part of a provider's page that shows it (each a sheet of its own: signin_flows.MORE);
# TLS (db/tls.py) as the Server tab keeps the database's: the mode, the provider's own authority's file, a client
# certificate and its key.
TLS = ("tls", "tls_ca", "tls_cert", "tls_key")
MORE = {
    "ldap": (("page", ("name",)), ("names", ("directory", "people", "names", "stable")),
             ("made", ("id_from", "dj_from")), ("groups", ("groups", "group_base", "disabled")), ("tls", TLS),
             ("time", ("connect_timeout", "answer_timeout", "connections"))),
    "oidc": (("page", ("name",)), ("claims", ("scopes", "groups_claim", "userinfo")), ("made", ("id_from", "dj_from")),
             ("tls", TLS), ("time", ("skew",))),
}
# A list field (groups) is shown one item a line; the addresses with spaces between them.
LISTS = ("required", "admins")
SPACED = ("urls",)
# The defaults the provider's settings model leaves empty, as its client fills them.
OIDC_DEFAULTS = {"id_from": "preferred_username", "dj_from": "name"}
# The older addresses of a provider's in-place changes (?open=row): the sheet of that part now.
OPENED = {"connection": "connection", "who": "who", "new": "people", "doors": "where", "standing": "standing",
          "person": "person", "page": "page", "claims": "claims", "names": "names", "made": "made", "groups": "groups",
          "tls": "tls", "time": "time"}


# Why a provider cannot be used, as the settings model says it (in English, the API's), and its words on the pages
# (TLS that cannot be made has its code: tls_words()).
PROBLEMS = (
    (re.compile(r"^this server cannot sign in through (?P<kind>\w+) providers"), "signin.problem.library"),
    (re.compile(r"^a \w+ provider's standing is"), "signin.problem.standing"),
    (re.compile(r"^(?P<url>\S+) is an? \w+:// address, which is always TLS"), "signin.problem.always_tls"),
)


def problem_words(language, problem):
    """Why a provider cannot be used, in the page's language where its shape is known, else as the server said it."""
    for pattern, key in PROBLEMS:
        found = pattern.match(problem or "")
        if found:
            return strings.words(language)(key, **found.groupdict())
    return problem


def _why(code, said):
    """The part of a TLS failure's English words that is its own (a file and why it cannot be read, OpenSSL's
    reason), after the words tls.explain() puts before it; the whole when they are not there."""
    head = tlsmod.WORDS.get(code, "").split("%s")[0]
    at = (said or "").find(head) if head and "%s" in tlsmod.WORDS.get(code, "") else -1
    return said[at + len(head):] if at >= 0 else (said or "")


def tls_words(language, code, said="", host=""):
    """A TLS failure in the page's language: db/tls.py's code as its words (strings.py's tls.<code>), the name
    connected to and its own part of the English words in them."""
    return strings.words(language)("tls." + code, host=host or "", why=_why(code, said))


def provider_problem(language, provider):
    """Why a provider cannot be used, as its pages say it: its TLS's words by their code, else problem_words()."""
    tls = provider.get("tls") or {}
    if tls.get("problem"):
        return tls_words(language, tls["problem"]["code"], tls["problem"]["error"])
    return problem_words(language, provider.get("problem"))


def _values(provider):
    """{field: value as the settings give it} of a provider's view."""
    return {f["key"].rsplit(".", 1)[1]: f.get("value") for f in provider["fields"]}


def _defaults(provider):
    """{field: the value the server uses when the field is empty} for this provider's kind."""
    standing = {"standing": pv.STANDING_OF.get(provider["kind"], ("sign-in",))[0]}
    if provider["kind"] == "oidc":
        return dict(OIDC_DEFAULTS, **standing)
    values = _values(provider)
    try:
        from opendmt3.server.services import directory
        preset = dict(directory.PRESETS.get(values.get("directory") or "ad", directory.PRESETS["ad"]))
    except ImportError:
        return standing
    preset["names"] = " ".join(preset["names"])
    preset.update(standing)
    if values.get("base"):
        # Groups are looked for under the people's base unless another is given.
        preset["group_base"] = values["base"]
    return preset


def _field_views(provider, names, language):
    """The provider's fields named, as the page shows them: each with its name, its words, its value as typed, the
    default it falls back to (and that default in words where it is one of the server's), and whether it is fixed."""
    by_name = {f["key"].rsplit(".", 1)[1]: f for f in provider["fields"]}
    defaults = _defaults(provider)
    w = strings.words(language)
    out = []
    for name in names:
        f = by_name.get(name)
        if f is None:
            continue
        typed = f.get("value")
        if name in LISTS:
            try:
                typed = "\n".join(json.loads(typed or "[]"))
            except ValueError:
                pass
        elif name in SPACED and typed:
            typed = "\n".join(typed.split())
        default = defaults.get(name)
        if f["kind"] == "bool":
            typed = bool(typed)
        view = dict(f, name=name, words=f["words"]["ko" if language == "ko" else "en"],
                    typed="" if typed is None else typed, default=default,
                    default_words=w("signin.choice.disabled.ad") if name == "disabled" and default == "ad" else None)
        # As a fact: the value, or the default (said so), or nothing set.
        if f["kind"] == "secret":
            view["shown"], view["is_default"] = w("signin.more.set") if f.get("set") else w("signin.more.unset"), False
        elif f["kind"] == "pem":
            # A certificate as its facts (never its text, which the field never takes back either).
            view["typed"], view["is_default"] = "", False
            view["shown"] = _client_words(w, (provider.get("tls") or {}).get("client"))
        elif name == "tls":
            # The TLS modes in the Server tab's words (every outgoing connection's).
            view["shown"], view["is_default"] = w("settings.tls." + (typed or "verify")), not typed
        elif f["kind"] == "choice" and (typed or default):
            view["shown"] = w("signin.choice.%s.%s" % (name, typed or default))
            view["is_default"] = not typed
        elif f["kind"] == "bool":
            view["shown"], view["is_default"] = w("signin.more.yes") if typed else w("signin.more.no"), False
        else:
            view["shown"] = typed or view["default_words"] or default or w("signin.more.none")
            view["is_default"] = not typed and default is not None
        out.append(view)
    return out


def _client_words(w, client):
    """A client certificate's facts in words (its subject and last day), why it cannot be read, or none."""
    if not client:
        return w("signin.more.none")
    if client.get("error"):
        return client["error"]
    return w("signin.tls.client", subject=_whole(client["subject"]), day=_day(client["not_after"]))


def _day(moment):
    """A certificate's day as the pages write it (UTC: certificates end at a moment of it), never broken at its dashes
    (a word joiner after each, as the site's moments are)."""
    return _whole(time.strftime("%Y-%m-%d", time.gmtime(moment)))


def _whole(text):
    """A name or a day kept on one line where it has dashes (opendmt3-arcade, 2027-11-26): a word joiner after each."""
    return (text or "").replace("-", "-\u2060")


def _group_name(value):
    """A group as a chip says it: a DN's first part's value (CN=Arcade,OU=... -> Arcade), any other as it is."""
    first = value.split(",", 1)[0]
    return first.split("=", 1)[1].strip() if "=" in first else value


def _groups(provider):
    """{"required": [{"value", "name"}], "admins": [...]}: the groups that may sign in and those with admin rights."""
    values = _values(provider)
    out = {}
    for name in LISTS:
        try:
            listed = json.loads(values.get(name) or "[]")
        except ValueError:
            listed = []
        out[name] = [{"value": g, "name": _group_name(g)} for g in listed]
    return out


def said(language, key, **values):
    """Words that hold markup of their own (a value in bold), with every value escaped into them."""
    return Markup(strings.TEXT[key][1 if language == "ko" else 0]).format(**values)


def test_words(language, tested):
    """What a provider's test said, in one line of words."""
    w = strings.words(language)
    if not tested["ok"] and tested.get("tls_problem"):
        # A certificate that does not check out, a client certificate asked for: its own words, the host named.
        return w("signin.tested.no", why=tls_words(language, tested["tls_problem"], tested.get("reason"),
                                                   tested.get("host")))
    if not tested["ok"]:
        return w("signin.tested.no", why=tested.get("reason") or tested.get("error"))
    seen = tested.get("said") or {}
    if "issuer" in seen:
        return w("signin.tested.oidc", ms=tested["ms"], keys=len(seen.get("keys") or []),
                 algs=", ".join(seen.get("algorithms") or []) or "-")
    return w("signin.tested.ldap", ms=tested["ms"], address=seen.get("address") or "-",
             people=seen.get("people", "-"))


def person_words(language, person):
    w = strings.words(language)
    if not person["ok"]:
        return w("signin.page.person.no", why=person.get("reason") or person.get("error"))
    p = person["person"]
    parts = [w("signin.page.person.yes", login_id=p["login_id"], dj=p["dj_name"], n=len(p["groups"]))]
    if p["admin"]:
        parts.append(w("signin.page.person.admin"))
    if not p["allowed"]:
        parts.append(w("signin.page.person.outside"))
    if p["linked_to"]:
        parts.append(w("signin.page.person.linked", login_id=p["linked_to"]))
    return " ".join(parts)


def _key_from(name, taken):
    """A provider's key made from its name: small letters, digits and dashes, a letter first, numbered when taken."""
    base = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:28] or "provider"
    if not base[0].isalpha():
        base = "p-" + base
    # "new" is the address of a new provider's steps, never a provider's.
    taken = set(taken) | {"new"}
    key, n = base, 2
    while key in taken:
        key, n = "%s-%d" % (base, n), n + 1
    return key


class Given(dict):
    """A form posted, as the sheets' steps read it: its value by name, and getlist() for a name sent several times
    (the groups kept as chips)."""

    def __init__(self, form):
        super().__init__((k, v) for k, v in form.items() if isinstance(v, str))
        self._lists = {k: [v for v in form.getlist(k) if isinstance(v, str)] for k in form.keys()}

    def getlist(self, name):
        return list(self._lists.get(name, []))


def failure_words(one, language):
    """Why a provider's connection fails, for its row and its tile: its TLS that cannot be made, or its last failure to
    reach it in plain words with the next step (a TLS failure by its code), with when; None while it answers."""
    tls = one["tls"]
    if tls["problem"]:
        return tls_words(language, tls["problem"]["code"], tls["problem"]["error"])
    failure = tls["failure"]
    if not failure:
        return None
    w = strings.words(language)
    why = tls_words(language, failure["code"], failure["error"], failure["host"]) if failure["code"] else \
        signin_flows.failure(w, one["kind"] or "oidc", {"error": failure["reason"], "reason": failure["error"]},
                             _values(one))[1]
    return w("signin.failure", at=time.strftime("%H:%M", time.localtime(failure["at"])), why=why)


def _places(w, values):
    """The places a provider is used, as a sentence names them ("the site and the launcher"; Korean "사이트·런처")."""
    places = [w("signin.tile.door." + door) for door in ("site", "admin", "launcher") if values.get(door)]
    if w.language == "ko" or len(places) < 2:
        return "·".join(places) if w.language == "ko" else "".join(places)
    return "%s %s %s" % (", ".join(places[:-1]), w("signin.flow.and"), places[-1])


def tiles(model, language, local, page):
    """The tab's tiles, as the Server tab's are: this server's own accounts first, then each provider's, each its
    drawn icon, its lamp (lit in use, pink when it cannot be used or stopped answering, dark when turned off), its name,
    one plain sentence of what it is doing (what went wrong in a few words: its page says it whole, with what to do),
    two facts and the key that opens its page; last, the players' sign-in page as these make it. `page`: that page's
    address, its keys' names and the directories its form takes."""
    w = strings.words(language)
    out = [{"key": "local", "icon": "signin-local", "lamp": "on", "title": w("signin.tab.local"),
            "sentence": w("signin.tile.local.sentence"),
            "facts": [{"name": w("signin.tile.local.accounts"), "value": local},
                      {"name": w("signin.tile.local.way"), "value": w("signin.tab.local.kind")}],
            "go": ("/admin/players", w("signin.tile.local.key"))}]
    for p in model["providers"]:
        values = _values(p)
        kind = p["kind"] or "oidc"
        icon = "signin-oidc" if kind == "oidc" else "signin-" + (values.get("directory") or "ad")
        failure = (p.get("tls") or {}).get("failure") if p["state"] == "ready" else None
        problem = (p.get("tls") or {}).get("problem") or {}
        if p["state"] == "missing":
            lamp, sentence = "bad", w("signin.tile.sentence.missing", what=", ".join(p["missing"]))
        elif p["state"] == "problem":
            lamp = "bad"
            sentence = w("signin.tile.problem.unreadable" if problem.get("code") == "unreadable" else
                         "signin.tile.problem")
        elif not p["enabled"]:
            lamp, sentence = "quiet", w("signin.tile.sentence.off")
        elif failure:
            lamp = "bad"
            sentence = w("signin.tile.failing", at=time.strftime("%H:%M", time.localtime(failure["at"])),
                         what=signin_flows.failing_words(w, kind, {"error": failure["reason"],
                                                                   "reason": failure["error"],
                                                                   "tls_problem": failure["code"]}))
        elif not any(values.get(door) for door in ("site", "admin", "launcher")):
            lamp, sentence = "quiet", w("signin.tile.sentence.nowhere")
        else:
            lamp, sentence = "on", w("signin.tile.sentence.on", doors=_places(w, values))
        second = {"name": w("signin.tile.waiting"), "value": p["waiting"], "look": True} if p["waiting"] else (
            {"name": w("signin.tile.last"), "when": p["last_sign_in"]} if p["last_sign_in"] else
            {"name": w("signin.tile.last"), "value": w("signin.tile.none_yet")})
        out.append({"key": p["key"], "icon": icon, "lamp": lamp, "title": p["name"], "sentence": sentence,
                    "bad": lamp == "bad", "facts": [{"name": w("signin.tile.people"), "value": p["people"]}, second],
                    "go": (signin_flows.page_base(p["key"]), w("signin.tile.key"))})
    # The players' sign-in page with these ways in: its keys and what its form takes; the page itself one press away.
    address, keys, directories = page
    out.append({"key": "page", "icon": "door-site", "lamp": "on", "title": w("signin.tile.page"),
                # The form first, the providers' keys under it, as the page draws them.
                "sentence": w("signin.tile.page.keys" + (".many" if len(keys) > 1 else ""), names=", ".join(keys))
                if keys else w("signin.tile.page.form"),
                "facts": [{"name": w("signin.tile.page.n_keys"), "value": len(keys)},
                          {"name": w("signin.tile.page.takes"),
                           "value": w("signin.tile.page.takes.more", names=", ".join(directories)) if directories
                           else w("signin.tile.page.takes.local")}],
                "go": (address.rstrip("/") + "/signin", w("signin.tile.page.key"))})
    return out


def routes(site):

    def admin_user(request):
        user = site.account(request)
        return user if user is not None and user["is_admin"] else None

    def good_form(request, form):
        return form is not None and hmac.compare_digest(form.get("csrf", ""), site.csrf(request))

    def preview_keys():
        """The names on the players' sign-in page's keys: the OpenID Connect providers in use there, in order."""
        return [p.name for p in outside.serving(site, "site") if p.kind == "oidc"]

    def preview_directories():
        """The directories whose people's names the players' sign-in form takes."""
        return [p.name for p in outside.serving(site, "site") if p.kind == "ldap"]

    # ------------------------------------------------------------------------------------------ the sheets

    async def _given(request):
        """The form posted, as the sheets' steps read it (a value by name, every value of a list by getlist), with an
        authority's file it carries read here (its text, a few kilobytes: trust's limit)."""
        form = await request.form()
        given = Given(form)
        upload = form.get("file")
        if upload is not None and hasattr(upload, "read"):
            given["uploaded"] = (await upload.read(trust.MOST_BYTES + 1)).decode("utf-8", "replace")
        return given

    def _sheet_answer(request, user, form, key):
        """A step's answer (signin_flows.post_step): the next step's address to go to, else the step again with what
        was wrong (None: the page draws it), and the sheet's model then."""
        w = strings.words(site.language(request))
        where, errors, draft = signin_flows.post_step(site, w, user, request, form, key)
        if errors:
            return None, signin_flows.open_view(site, w, user, request, form.get("flow"), form.get("step"), draft.id,
                                                key, errors)
        return where, None

    def _sheet(request, user, key=None):
        """The sheet the page's address opens (?flow=&step=&draft=), or None."""
        name = request.query_params.get("flow")
        if not name:
            return None
        return signin_flows.open_view(site, strings.words(site.language(request)), user, request, name,
                                      request.query_params.get("step"), request.query_params.get("draft"), key)

    # ------------------------------------------------------------------------------------------ the tab

    async def tab(request):
        form = await _given(request) if request.method == "POST" else None
        return await long(_tab, request, form)

    def _tab(request, form):
        user = admin_user(request)
        if user is None:
            return _not_found(site, request)
        w = strings.words(site.language(request))
        notice, error, made, invite_error, sheet = None, None, None, None, None
        if form is not None:
            if not good_form(request, form):
                error = w("form.expired")
            elif form.get("action") == "wizard":
                # A step of the new service's sheet: on to the next one, or the same with what was wrong.
                where, sheet = _sheet_answer(request, user, form, None)
                if where is not None:
                    return _redirect(where)
            else:
                action, key = form.get("action", ""), form.get("key", "")
                try:
                    if action == "remove":
                        signin_tab.remove(site, key)
                        _log(user, "removed the sign-in provider %s" % key)
                        notice = w("signin.tab.removed", provider=key)
                    elif action == "invite":
                        made = signin_tab.invite(site, request, user["login_id"],
                                                 provider=form.get("provider") or None,
                                                 login_id=form.get("login_id") or None, note=form.get("note") or None)
                        notice = w("signin.tab.made.toast")
                    elif action == "relink":
                        made = signin_tab.renew(site, request, form.get("id", ""))
                        notice = w("signin.tab.relinked")
                    elif action == "revoke":
                        signin_tab.revoke(site, form.get("id", ""))
                        notice = w("signin.tab.revoked")
                except inv.InvitationError as e:
                    # The invitations' own words (errors.py), in the page's language, under the form's last field.
                    invite_error = w.error(e)
                except signin_tab.NotFound as e:
                    invite_error = str(e) if action == "invite" else None
                    error = None if invite_error else str(e)
                except (signin_tab.SettingsError, signin_tab.Refused, ValueError) as e:
                    error = str(e)
        if sheet is None and form is None:
            sheet = _sheet(request, user)
        model = signin_tab.model(site, request)
        language = site.language(request)
        for p in model["providers"]:
            p["problem_said"] = provider_problem(language, p)
        listed = signin_tab.invitations(site)
        local = signin_tab.local_accounts(site)
        return site.render(request, "admin_sign_in.html", user=user, model=model, notice=notice, error=error,
                           made=made, invite_error=invite_error, invitations=listed, now=int(time.time()),
                           local_count=local, preview_keys=preview_keys(), preview_directories=preview_directories(),
                           waiting=sum(p["waiting"] for p in model["providers"]),
                           tiles=tiles(model, language, local, (_players_address(site, request)[0], preview_keys(),
                                                                 preview_directories())),
                           wizard=sheet, can_add=signin_flows.available(site, "new"))

    def _log(user, what):
        from opendmt3.server.web.common import _log_change
        _log_change(site, user["login_id"], what)

    async def new(request):
        """The older address of a new provider's steps (a page of its own until the sheet): the tab, its sheet open."""
        return _redirect(wizard.address(signin_flows.BASE, "new"))

    # ------------------------------------------------------------------------------------------ a provider

    async def provider(request):
        form = await _given(request) if request.method == "POST" else None
        return await long(_provider, request, form)

    def _provider(request, form):
        user = admin_user(request)
        if user is None:
            return _not_found(site, request)
        language = site.language(request)
        w = strings.words(language)
        key = request.path_params["key"]
        try:
            one = signin_tab.one(site, request, key)
        except signin_tab.NotFound:
            return _not_found(site, request)
        opened = request.query_params.get("open")
        if form is None and opened in OPENED:
            # The older address of a row's change (it opened its fields in place): its sheet now.
            return _redirect(wizard.address(signin_flows.page_base(key), OPENED[opened]))
        notice, error, tested, sheet = None, None, None, None
        if request.query_params.get("added") and form is None:
            # Right after its steps kept it.
            notice = w("signin.new.added", name=one["name"])
        if form is not None:
            if not good_form(request, form):
                error = w("form.expired")
            elif form.get("action") == "wizard":
                where, sheet = _sheet_answer(request, user, form, key)
                if where is not None:
                    return _redirect(where)
            else:
                action = form.get("action")
                try:
                    if action == "up":
                        # One step earlier in the order (the sign-in page's keys, the directories the form tries).
                        keys = signin_tab.provider_keys(site)
                        at = keys.index(key)
                        if at > 0:
                            keys[at - 1], keys[at] = keys[at], keys[at - 1]
                            signin_tab.order(site, keys)
                            _log(user, "changed the settings signin.providers")
                            notice = w("signin.order.moved")
                    elif action == "test":
                        tested = signin_tab.test(site, key)
                except (signin_tab.SettingsError, signin_tab.Refused) as e:
                    error = str(e)
            one = signin_tab.one(site, request, key)
        if sheet is None and form is None:
            sheet = _sheet(request, user, key)
        one["problem_said"] = provider_problem(language, one)
        values = _values(one)
        rows = signin_flows.check_rows(w, one["kind"] or "oidc", tested, values) if tested else None
        return site.render(request, "admin_sign_in_provider.html", **dict(
            _provider_page(one, language), user=user, provider=one, notice=notice, error=error, tested=tested,
            tested_rows=rows, people=signin_tab.linked_people(site, key), wizard=sheet,
            flows={name: signin_flows.available(site, name, key) for name in signin_flows.PAGE_FLOWS}))

    def _provider_page(one, language):
        """What a provider's page shows of its settings: its values, its groups, how new people come in, how leaving
        is seen, the parts rarely changed (each with its facts), the fields the deployment fixes and its place in the
        order."""
        values = _values(one)
        kind = one["kind"] or "oidc"
        way = values.get("provisioning") or "off"
        standing = values.get("standing") or pv.STANDING_OF.get(kind, ("sign-in",))[0]
        urls = (values.get("urls") or "").split()
        facts = {}
        if kind == "oidc":
            facts["connection"] = said(language, "signin.fact.oidc", issuer=values.get("issuer") or "-",
                                       client=values.get("client_id") or "-")
        else:
            facts["connection"] = said(language, "signin.fact.ldap", urls=", ".join(urls) or "-",
                                       how=strings.words(language)("signin.how." + one["tls"]["how"]))
            facts["bind"] = said(language, "signin.fact.bind", bind=values["bind"]) if values.get("bind") else None
        facts["tls"], facts["failure"] = _tls_facts(one, language), failure_words(one, language)
        facts["standing"] = said(language, "signin.standing." + standing, minutes=values.get("check_minutes") or 60,
                                 provider=one["name"])
        secret = next((f for f in one["fields"] if f["key"].endswith((".client_secret", ".bind_password"))), None)
        fixed = {f["key"].rsplit(".", 1)[1] for f in one["fields"] if not f["editable"]}
        more = [(name, _field_views(one, names, language)) for name, names in MORE.get(kind, ())]
        keys = signin_tab.provider_keys(site)
        return {"v": values, "urls": urls, "facts": facts, "secret_set": bool(secret and secret.get("set")),
                "groups": _groups(one), "new_way": "first" if way == "held" else way, "held": way == "held",
                "standing_way": standing, "fixed": fixed, "more": more,
                "position": keys.index(one["key"]) + 1 if one["key"] in keys else 0, "total": len(keys)}

    def _tls_facts(one, language):
        """What the provider's TLS makes of its connection, in sentences: what it checks the certificate against (the
        system's authorities, the server's trusted ones, its own file) or that it takes it as it comes, and whether it
        sends a client certificate; none for a connection without TLS but the sentence saying so."""
        w = strings.words(language)
        tls = one["tls"]
        if tls["how"] == "plain":
            # A directory's sentence says it already (its address "without TLS"); an OpenID Connect provider's here.
            return [said(language, "signin.fact.tls.plain")] if one["kind"] == "oidc" else []
        out = []
        if tls["mode"] == "verify":
            listed = Markup.escape(w("signin.fact.tls.system"))
            if tls["trusted"]:
                listed += ", " + w("signin.fact.tls.trusted", n=tls["trusted"])
            if tls["ca_file"]:
                # The path's plate stands off the words before it by a wider space (site.css, .apart).
                listed += Markup(',<span class="apart"> </span><code>%s</code>') % tls["ca_file"]
            out.append(said(language, "signin.fact.tls.verify", trusted=listed))
        else:
            out.append(said(language, "signin.fact.tls.unchecked"))
        client = tls["client"]
        if client and client.get("error"):
            out.append(said(language, "signin.fact.client_unreadable", why=client["error"]))
        elif client:
            out.append(said(language, "signin.fact.client", subject=_whole(client["subject"]),
                            day=_day(client["not_after"])))
        else:
            out.append(said(language, "signin.fact.no_client"))
        return out

    def groups(request):
        """GET /admin/sign_in/{key}/groups?q=: a directory's groups for the sheet's picker, as JSON."""
        if admin_user(request) is None:
            return JSONResponse({"groups": []}, status_code=403)
        try:
            found = signin_tab.find_groups(site, request.path_params["key"], request.query_params.get("q", ""))
        except (signin_tab.NotFound, signin_tab.Refused, Unreachable):
            found = []
        return JSONResponse({"groups": [dict(g, short=_group_name(g["dn"])) for g in found]})

    # --------------------------------------------------------------------------------- a player's ways in

    async def player_ways(request):
        form = await request.form()
        return await long(_player_ways, request, form)

    def _player_ways(request, form):
        user = admin_user(request)
        if user is None:
            return _not_found(site, request)
        login_id = request.path_params["login_id"].upper()
        back = "/admin/players/%s#ways" % urllib.parse.quote(login_id)
        if not good_form(request, form):
            return _redirect(back)
        store = site.accounts()
        row = store.by_login(login_id)
        if row is None:
            return _not_found(site, request)
        action = form.get("action", "")
        try:
            if action == "unlink":
                signin_tab.unlink(site, row["id"], int(form.get("id", "0")), user["login_id"])
            elif action == "let_in":
                store.let_in(login_id, who=user["login_id"])
            elif action == "providers":
                home, rights = form.get("home_provider") or None, form.get("admin_from") or None
                if home != row["home_provider"]:
                    store.set_home_provider(login_id, home, who=user["login_id"])
                if rights != row["admin_from"]:
                    store.set_admin_from(login_id, rights, who=user["login_id"])
            elif action == "link":
                signin_tab.link_subject(site, login_id, form.get("provider", ""), form.get("subject", ""),
                                        user["login_id"])
        except (signin_tab.Linked, signin_tab.Refused, signin_tab.NotFound, ValueError):
            pass
        return _redirect(back)

    # ------------------------------------------------------------------------------- the Account page's

    async def my_ways(request):
        form = await request.form()
        return await long(_my_ways, request, form)

    def _my_ways(request, form):
        row = site.account(request)
        if row is None or not good_form(request, form):
            return _redirect("/account#ways")
        action = form.get("action", "")
        try:
            if action == "unlink":
                signin_tab.unlink(site, row["id"], int(form.get("id", "0")), row["login_id"])
            elif action == "link":
                signin_tab.link_directory(site, row, form.get("provider", ""), form.get("name", ""),
                                          form.get("password", ""))
        except (signin_tab.Linked, signin_tab.Refused, signin_tab.NotFound, ValueError) as e:
            return _redirect("/account?ways=%s#ways" % urllib.parse.quote(getattr(e, "code", "refused")))
        return _redirect("/account#ways")

    return [
        Route("/admin/sign_in", tab, methods=["GET", "POST"]),
        Route("/admin/sign_in/new", new, methods=["GET", "POST"]),
        Route("/admin/sign_in/{key}", provider, methods=["GET", "POST"]),
        Route("/admin/sign_in/{key}/groups", groups),
        Route("/admin/players/{login_id}/ways", player_ways, methods=["POST"]),
        Route("/account/ways", my_ways, methods=["POST"]),
    ]


def ways_view(site, row, admin=False):
    """The Ways in list of a page: signin_tab.ways_in, with the providers a directory link or a key may use."""
    ways = signin_tab.ways_in(site, row, admin=admin)
    serving = outside.serving(site, "site")
    ways["oidc"] = [p for p in serving if p.kind == "oidc"]
    ways["directories"] = [p for p in serving if p.kind == "ldap"]
    ways["all"] = outside.configured(site)
    return ways
