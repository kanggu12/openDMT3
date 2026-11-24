"""The admin site's Sign-in tab, a provider's page, a new provider's steps, and the ways in on a player's page and on
the Account page: the pages of signin_tab.py's model, whose API twins are api_signin.py's. Every action is a form post
with the page's form token; what is done or refused is said by the page's toast.

The pages show facts, not fields (the owner, 11-24): the tab is the ways in as tiles beside the players' sign-in page
as it will look, and the invitations as lines; a provider's page is its head (what it is, its lamp, its figures) and
its settings as rows read as sentences, each with a Change that opens just that row's few fields in its place (?open=),
the doors as switches that act at once, what is rarely changed folded under More with its defaults shown, and the
people linked through it; a new provider is added in steps, one question a page (/admin/sign_in/new), its answers kept
sealed in a cookie of that path until the last step keeps them.

- /admin/sign_in: the tab (POST: an invitation made, given a new link, revoked; a provider taken out).
- /admin/sign_in/new: the steps (kind, connection tested live, who and where, done).
- /admin/sign_in/{key}: a provider (POST: a row kept, a door switched, Test, a person tried).
- /admin/sign_in/{key}/groups?q=: a directory's groups for the page's group picker (JSON; the API's twin is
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

from opendmt3.server.services import invitations as inv
from opendmt3.server.services import providers as pv
from opendmt3.server.services.reach import Unreachable
from opendmt3.server.web import oidc_pages, outside, signin_tab, strings
from opendmt3.server.web.common import _not_found, _redirect
from opendmt3.server.web.work import long

# A provider's settings, by the row of its page that holds them (a field of the other kind is left out). The rows
# that open in place hold a few each; what is rarely changed is in More's rows.
ROWS = {
    "connection": ("issuer", "client_id", "client_secret", "urls", "tls", "bind", "bind_password"),
    "standing": ("standing", "check_minutes", "local_passwords", "signout"),
}
MORE = {
    "ldap": (("page", ("name",)), ("names", ("people", "names", "stable")), ("made", ("id_from", "dj_from")),
             ("groups", ("groups", "group_base", "disabled")), ("trust", ("directory", "ca_file")),
             ("time", ("connect_timeout", "answer_timeout", "connections"))),
    "oidc": (("page", ("name",)), ("claims", ("scopes", "groups_claim", "userinfo")), ("made", ("id_from", "dj_from")),
             ("trust", ("ca_file", "skew"))),
}
# A list field (groups) is shown and kept one item a line; the addresses with spaces between them.
LISTS = ("required", "admins")
SPACED = ("urls",)
# The defaults the provider's settings model leaves empty, as its client fills them.
OIDC_DEFAULTS = {"id_from": "preferred_username", "dj_from": "name"}
# The doors' switches, in their row's order (enabled: the provider in use at all).
SWITCHES = ("enabled", "site", "admin", "launcher")
# How long a new provider's answers are kept between its steps (seconds), and where.
DRAFT_SECONDS, DRAFT_PLACE, DRAFT_COOKIE = 1800, "new provider", "opendmt3_admin_new_provider"
STEPS = ("kind", "connect", "who", "done")


# Why a provider cannot be used, as the settings model says it (in English, the API's), and its words on the pages.
PROBLEMS = (
    (re.compile(r"^the certificate authority's file (?P<path>.+?) cannot be read"), "signin.problem.ca"),
    (re.compile(r"^this server cannot sign in through (?P<kind>\w+) providers"), "signin.problem.library"),
    (re.compile(r"^a \w+ provider's standing is"), "signin.problem.standing"),
    (re.compile(r"^(?P<url>\S+) is not an? (?P<wanted>\w+):// address"), "signin.problem.scheme"),
)


def problem_words(language, problem):
    """Why a provider cannot be used, in the page's language where its shape is known, else as the server said it."""
    for pattern, key in PROBLEMS:
        found = pattern.match(problem or "")
        if found:
            return strings.words(language)(key, **found.groupdict())
    return problem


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


def _from_form(provider, names, form):
    """The fields of one row a page sent, as the model keeps them: a secret only when one is typed, a switch from its
    tick, a list one item a line; a field the deployment gives is never sent."""
    changes = {}
    for f in _field_views(provider, names, "en"):
        if not f["editable"]:
            continue
        name = f["name"]
        if f["kind"] == "secret":
            if form.get(name):
                changes[name] = form[name]
            continue
        if f["kind"] == "bool":
            changes[name] = form.get(name) == "on"
            continue
        value = form.get(name, "")
        if name in SPACED:
            value = " ".join(value.split())
        changes[name] = value.strip() if value.strip() != "" else None
    return changes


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

    # ------------------------------------------------------------------------------------------ the tab

    async def tab(request):
        form = await request.form() if request.method == "POST" else None
        return await long(_tab, request, form)

    def _tab(request, form):
        user = admin_user(request)
        if user is None:
            return _not_found(site, request)
        w = strings.words(site.language(request))
        notice, error, made, invite_error = None, None, None, None
        if form is not None:
            if not good_form(request, form):
                error = w("form.expired")
            else:
                action, key = form.get("action", ""), form.get("key", "")
                try:
                    if action == "remove":
                        signin_tab.remove(site, key)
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
        model = signin_tab.model(site, request)
        language = site.language(request)
        for p in model["providers"]:
            p["problem_said"] = problem_words(language, p["problem"])
        listed = signin_tab.invitations(site)
        return site.render(request, "admin_sign_in.html", user=user, model=model, notice=notice, error=error,
                           made=made, invite_error=invite_error, invitations=listed, now=int(time.time()),
                           local_count=signin_tab.local_accounts(site), preview_keys=preview_keys(),
                           preview_directories=preview_directories(),
                           waiting=sum(p["waiting"] for p in model["providers"]))

    # ------------------------------------------------------------------------------------------ a provider

    async def provider(request):
        form = await request.form() if request.method == "POST" else None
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
        notice, error, tested, person = None, None, None, None
        open_row = request.query_params.get("open")
        if request.query_params.get("added") and form is None:
            # Right after its steps kept it.
            notice = w("signin.new.added", name=one["name"])
        if form is not None:
            if not good_form(request, form):
                error = w("form.expired")
            else:
                action = form.get("action")
                try:
                    if action == "save":
                        row = form.get("row", "")
                        open_row = row
                        signin_tab.change(site, key, _row_changes(one, row, form))
                        notice, open_row = w("signin.tab.kept"), None
                    elif action == "toggle":
                        door = form.get("field", "")
                        if door in SWITCHES:
                            now_on = not bool(_values(one).get(door))
                            signin_tab.change(site, key, {door: now_on})
                            notice = w("signin.switched." + ("on" if now_on else "off"),
                                       what=w("signin.switch." + door))
                    elif action == "up":
                        # One step earlier in the order (the sign-in page's keys, the directories the form tries).
                        keys = signin_tab.provider_keys(site)
                        at = keys.index(key)
                        if at > 0:
                            keys[at - 1], keys[at] = keys[at], keys[at - 1]
                            signin_tab.order(site, keys)
                            notice = w("signin.order.moved")
                    elif action == "test":
                        tested = signin_tab.test(site, key)
                    elif action == "person":
                        person = signin_tab.test_person(site, key, form.get("name", ""), form.get("password", ""))
                except signin_tab.SettingsError as e:
                    error = str(e)
                except signin_tab.Refused as e:
                    error = str(e)
            one = signin_tab.one(site, request, key)
        one["problem_said"] = problem_words(language, one["problem"])
        return site.render(request, "admin_sign_in_provider.html", **dict(
            _provider_page(one, language), user=user, provider=one, notice=notice, error=error, open=open_row,
            tested=tested, tested_words=test_words(language, tested) if tested else None, person=person,
            person_words=person_words(language, person) if person else None,
            people=signin_tab.linked_people(site, key)))

    def _row_changes(one, row, form):
        """The fields one row of a provider's page sent, as the model keeps them."""
        if row == "who":
            changes = {}
            for name in LISTS:
                kept = [g for g in form.getlist(name) if g.strip()]
                added = form.get("add_" + name, "").strip()
                if added and added not in kept:
                    kept.append(added)
                changes[name] = json.dumps(kept) if kept else None
            return changes
        if row == "new":
            way = form.get("provisioning", "off")
            if way not in ("off", "invitation", "first"):
                raise signin_tab.Refused("new people come in by off, invitation or first")
            return {"provisioning": "held" if way == "first" and form.get("held") == "on" else way}
        names = ROWS.get(row) or dict(MORE.get(one["kind"], ())).get(row)
        if names is None:
            raise signin_tab.Refused("there is no row %s" % row)
        return _from_form(one, names, form)

    def _provider_page(one, language):
        """What a provider's page shows of its settings: its values, its rows' fields, its groups, how new people come
        in, how leaving is seen, the More rows, and the doors the deployment fixes."""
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
            tls = values.get("tls") or "ldaps"
            facts["connection"] = said(language, "signin.fact.ldap", urls=", ".join(urls) or "-",
                                       tls=strings.words(language)("signin.tls.none" if tls == "none" else
                                                                   "signin.choice.tls." + tls))
            facts["bind"] = said(language, "signin.fact.bind", bind=values["bind"]) if values.get("bind") else None
        facts["standing"] = said(language, "signin.standing." + standing, minutes=values.get("check_minutes") or 60,
                                 provider=one["name"])
        secret = next((f for f in one["fields"] if f["key"].endswith((".client_secret", ".bind_password"))), None)
        fixed = {f["key"].rsplit(".", 1)[1] for f in one["fields"] if not f["editable"]}
        more = [(name, _field_views(one, names, language)) for name, names in MORE.get(kind, ())]
        keys = signin_tab.provider_keys(site)
        return {"v": values, "urls": urls, "facts": facts, "secret_set": bool(secret and secret.get("set")),
                "rows": {row: _field_views(one, names, language) for row, names in ROWS.items()},
                "groups": _groups(one), "new_way": "first" if way == "held" else way, "held": way == "held",
                "standing_way": standing, "fixed": fixed, "more": more, "more_rows": [name for name, _ in more],
                "position": keys.index(one["key"]) + 1 if one["key"] in keys else 0, "total": len(keys)}

    def groups(request):
        """GET /admin/sign_in/{key}/groups?q=: a directory's groups for the page's picker, as JSON."""
        if admin_user(request) is None:
            return JSONResponse({"groups": []}, status_code=403)
        try:
            found = signin_tab.find_groups(site, request.path_params["key"], request.query_params.get("q", ""))
        except (signin_tab.NotFound, signin_tab.Refused, Unreachable):
            found = []
        return JSONResponse({"groups": [dict(g, short=_group_name(g["dn"])) for g in found]})

    # ------------------------------------------------------------------------------------ a new provider

    async def new(request):
        form = await request.form() if request.method == "POST" else None
        return await long(_new, request, form)

    def _draft(request):
        """The new provider's answers so far (sealed in its cookie), or a fresh start."""
        text = request.cookies.get(DRAFT_COOKIE)
        if text:
            opened = site.sealer.open(text, DRAFT_PLACE)
            try:
                draft = json.loads(opened) if opened else None
            except ValueError:
                draft = None
            if isinstance(draft, dict) and 0 <= time.time() - draft.get("made", 0) <= DRAFT_SECONDS:
                return draft
        return {"made": int(time.time()), "step": "kind", "kind": None, "fields": {}, "tested": None}

    def _new(request, form):
        user = admin_user(request)
        if user is None:
            return _not_found(site, request)
        language = site.language(request)
        w = strings.words(language)
        draft = _draft(request)
        error = None
        if form is not None:
            if not good_form(request, form):
                error = w("form.expired")
            else:
                move = form.get("move", "next")
                step = draft["step"]
                if move == "back":
                    draft["step"] = STEPS[max(0, STEPS.index(step) - 1)]
                elif step == "kind":
                    kind = form.get("kind")
                    if kind in pv.KINDS:
                        if kind != draft.get("kind"):
                            draft["fields"], draft["tested"] = {}, None
                        draft["kind"], draft["step"] = kind, "connect"
                    else:
                        error = w("signin.new.pick")
                elif step == "connect":
                    for name in ROWS["connection"] + ("ca_file", "base"):
                        if name in form:
                            value = form.get(name, "")
                            if pv.BY_NAME[name].kind == "secret" and not value:
                                continue
                            draft["fields"][name] = " ".join(value.split()) if name in SPACED else value.strip()
                    tested = signin_tab.test_draft(site, draft["kind"], draft["fields"])
                    draft["tested"] = {"ok": tested["ok"], "words": test_words(language, tested)}
                    if tested["ok"]:
                        draft["step"] = "who"
                    else:
                        error = draft["tested"]["words"]
                elif step == "who":
                    name = form.get("name", "").strip()
                    if not name:
                        error = w("signin.new.name.missing")
                    else:
                        way = form.get("provisioning", "first")
                        draft["fields"].update(
                            name=name, provisioning="held" if way == "first" and form.get("held") == "on" else way,
                            **{door: form.get(door) == "on" for door in ("site", "admin", "launcher")})
                        required = [g.strip() for g in form.get("required", "").splitlines() if g.strip()]
                        draft["fields"]["required"] = json.dumps(required) if required else None
                        draft["step"] = "done"
                elif step == "done":
                    taken = signin_tab.provider_keys(site)
                    key = _key_from(draft["fields"].get("name"), taken)
                    try:
                        signin_tab.add(site, key, draft["kind"], dict(draft["fields"], enabled=True))
                    except signin_tab.SettingsError as e:
                        error = str(e)
                    else:
                        response = _redirect("/admin/sign_in/%s?added=1" % urllib.parse.quote(key))
                        response.delete_cookie(DRAFT_COOKIE, path="/admin/sign_in/new")
                        return response
        # The step's own refusal says itself under the step's fields (not as the page's toast); a form token that
        # expired is the page's.
        expired = error == w("form.expired")
        response = site.render(request, "admin_sign_in_new.html", user=user, draft=draft, steps=STEPS,
                               step=draft["step"], error=error if expired else None,
                               step_error=None if expired else error, heading=w("signin.tab.add"),
                               addresses=_draft_addresses(request, draft), preview_keys=_draft_keys(draft),
                               preview_directories=preview_directories() + (
                                   [draft["fields"].get("name") or w("signin.kind.ldap.ad")]
                                   if draft.get("kind") == "ldap" and draft["fields"].get("site", True) else []),
                               key_made=_key_from(draft["fields"].get("name"), signin_tab.provider_keys(site)),
                               required_list=json.loads(draft["fields"].get("required") or "[]"))
        response.set_cookie(DRAFT_COOKIE, site.sealer.seal(json.dumps(draft), DRAFT_PLACE), max_age=DRAFT_SECONDS,
                            path="/admin/sign_in/new", httponly=True, samesite="strict",
                            secure=request.url.scheme == "https")
        return response

    def _draft_addresses(request, draft):
        """The addresses a new OpenID Connect provider needs from this server, under the key it will get."""
        if draft.get("kind") != "oidc":
            return None
        key = _key_from(draft["fields"].get("name") or "provider", signin_tab.provider_keys(site))
        return {"back": oidc_pages.back_address(site, request, key), "logout": oidc_pages.logout_address(site, request,
                                                                                                         key)}

    def _draft_keys(draft):
        """The sign-in page's keys as they will be with the new provider (one more at the end when it serves the
        players' site and is an OpenID Connect provider)."""
        keys = preview_keys()
        fields = draft.get("fields") or {}
        if draft.get("kind") == "oidc" and fields.get("site", True):
            keys = keys + [fields.get("name") or strings.TEXT["signin.kind.oidc"][0]]
        return keys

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
