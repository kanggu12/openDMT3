"""The first time through, on a new server: its owner meets the Sign-in tab with no provider, a provider that cannot be
reached when it is added, the first provider of each kind added and used, a new person's first sign-in under each
new-people choice, and the launcher's first start with an account a provider made. Run by tests/e2e/auth/run.sh in
the tester container, against the server image made from this tree (a new data volume, its owner made by its own
command line), Keycloak, OpenLDAP with and without the memberOf overlay and Samba AD:

    python -m tests.e2e.auth.first_run OUT_DIR

Each case is a line of OUT_DIR/first-run.txt (PASS or FAIL, then what the page or the answer said), and the whole in
OUT_DIR/first-run.json; the pages the cases read are kept in OUT_DIR/first-run/ as the server sent them. Exit 1 when a
case failed. Every person and password is the run's own, made up.
"""

import html
import http.cookiejar
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

SITE = os.environ["OPENDMT3_TEST_SITE"]
ADMIN_SITE = os.environ["OPENDMT3_TEST_ADMIN_SITE"]
KEYCLOAK = os.environ["OPENDMT3_TEST_KEYCLOAK"]
OWNER = ("BOSS", os.environ["OPENDMT3_TEST_OWNER"])
# The made-up directories' groups (tests/e2e/auth/slapd-data.ldif and samba-start.sh).
LDAP_BASE = "dc=odt3,dc=test"
LDAP_PLAYERS, LDAP_ADMINS = "cn=players,ou=groups,dc=odt3,dc=test", "cn=admins,ou=groups,dc=odt3,dc=test"
AD_BASE = "DC=odt3,DC=test"
AD_PLAYERS, AD_ADMINS = ("CN=dmt3-players,CN=Users,DC=odt3,DC=test", "CN=dmt3-admins,CN=Users,DC=odt3,DC=test")
# A name no server on the run's network has: a provider there cannot be reached.
NOWHERE = "nowhere.odt3.test"


def secret(name):
    """A made-up password of the run (run.sh gives each as OPENDMT3_TEST_<NAME>)."""
    return os.environ["OPENDMT3_TEST_" + name]


def text_of(page):
    """A page's words as a person reads them: no scripts or styles, no tags, entities read, spaces as one."""
    page = re.sub(r"(?s)<(script|style)\b.*?</\1>", " ", page or "")
    return " ".join(html.unescape(re.sub(r"(?s)<[^>]+>", " ", page)).split())


def said_of(page):
    """What a page says to the person in its alert (a refusal, a wait), else its words from its heading on."""
    found = re.findall(r'(?s)role="alert"[^>]*>(.*?)</(?:p|div|span)>', page or "")
    words = [text_of(f) for f in found if text_of(f)]
    return " / ".join(words) if words else text_of(page)[:200]


def field(page, name):
    """A form field's value on a page (the first input of that name)."""
    found = re.search(r'<input[^>]*name="%s"[^>]*value="([^"]*)"' % re.escape(name), page or "") or re.search(
        r'<input[^>]*value="([^"]*)"[^>]*name="%s"' % re.escape(name), page or "")
    return html.unescape(found.group(1)) if found else None


class _Look(urllib.request.HTTPRedirectHandler):
    """Every redirect is looked at by the session, never followed by urllib on its own."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Session:
    """A browser enough for the server's site and Keycloak's sign-in page: its cookies, its forms, its redirects
    followed one by one (so the last page and its address are known)."""

    def __init__(self, language=None):
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
                                                  _Look)
        if language:
            self.follow(SITE + "/lang/%s?next=/" % language)

    def go(self, url, form=None):
        data = urllib.parse.urlencode(form).encode() if form is not None else None
        try:
            with self.opener.open(urllib.request.Request(url, data=data), timeout=60) as answer:
                return answer.status, answer.read().decode("utf-8", "replace"), None
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace"), e.headers.get("Location")

    def follow(self, url, form=None):
        """(status, page, address): the redirects followed to the page they end at."""
        status, page, where = self.go(url, form)
        for _ in range(20):
            if not where:
                return status, page, url
            url = urllib.parse.urljoin(url, where)
            status, page, where = self.go(url)
        raise AssertionError("more than 20 redirects from %s" % url)

    def keycloak(self, start, user, password):
        """A sign-in that goes through Keycloak's own page: from `start` (the site's way there) to the page it ends
        at, Keycloak's form filled in on the way."""
        status, page, url = self.follow(start)
        form = re.search(r'<form[^>]*id="kc-form-login"[^>]*>', page)
        if not form:
            return status, page, url
        action = html.unescape(re.search(r'action="([^"]+)"', form.group(0)).group(1))
        return self.follow(action, {"username": user, "password": password, "credentialId": ""})

    def site_form(self, path, values, base=None, action=None):
        """A form of the site's posted as a person posts it: its page read first for its form token, the form the
        one whose action is `action` (by default the page's own path: never the header's sign-out)."""
        base = base or SITE
        status, page, url = self.follow(base + path)
        return self.post_form(page, url, values, action)

    def post_form(self, page, url, values, action=None):
        """The form on `page` (read at `url`) whose action's path is `action` (the page's own path when not given),
        posted with its form token and `values`."""
        wanted = action or urllib.parse.urlsplit(url).path
        target = url
        for found in re.findall(r'<form[^>]*method="post"[^>]*action="([^"]+)"', page):
            address = urllib.parse.urljoin(url, html.unescape(found))
            if urllib.parse.urlsplit(address).path == wanted:
                target = address
                break
        return self.follow(target, dict(values, csrf=field(page, "csrf") or ""))


def api(method, path, body=None, token=None):
    """(status, JSON) of an API call on the players' port."""
    request = urllib.request.Request(SITE + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None)
    request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(request, timeout=120) as answer:
            raw = answer.read()
            return answer.status, json.loads(raw) if raw.strip() else None
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, {"raw": raw.decode("utf-8", "replace")[:300]}


def accounts(token):
    """Every account's ID (the admin's list of players)."""
    _, said = api("GET", "/api/v1/players", token=token)
    return {p["login_id"] for p in (said or {}).get("players", [])}


class Run:
    """The cases, each recorded with what it saw."""

    def __init__(self, out):
        self.out = out
        self.cases = []
        os.makedirs(os.path.join(out, "first-run"), exist_ok=True)

    def keep(self, name, page):
        with open(os.path.join(self.out, "first-run", name + ".html"), "w", encoding="utf-8") as f:
            f.write(page or "")

    def case(self, name, ok, said):
        self.cases.append({"case": name, "result": "PASS" if ok else "FAIL", "said": said})
        print("%s  %s: %s" % ("PASS" if ok else "FAIL", name, said), flush=True)
        return ok


def main(out):
    run = Run(out)
    status, said = api("POST", "/api/v1/session", {"login_id": OWNER[0], "password": OWNER[1]})
    token = said.get("token") if isinstance(said, dict) else None
    run.case("a new server: the owner made by its command line signs in", status == 200 and bool(token),
             "%s %s" % (status, "a token" if token else said))
    if not token:
        return run

    # ---- no provider yet
    status, model = api("GET", "/api/v1/server/sign_in", token=token)
    run.case("no provider: the Sign-in tab's call lists none", status == 200 and model.get("providers") == [],
             "%s providers=%s" % (status, model.get("providers")))
    status, page, _ = Session().follow(SITE + "/signin")
    run.keep("players-sign-in-no-provider", page)
    run.case("no provider: the players' sign-in page has the password form alone",
             status == 200 and "/signin/oidc/" not in page and 'name="password"' in page, text_of(page)[:160])
    owner = Session()
    owner.site_form("/signin", {"login_id": OWNER[0], "password": OWNER[1]}, base=ADMIN_SITE)
    status, page, _ = owner.follow(ADMIN_SITE + "/admin/sign_in")
    run.keep("sign-in-tab-empty", page)
    words = text_of(page)
    run.case("no provider: the Sign-in tab's empty state and its one key",
             status == 200 and "No sign-in service yet" in words and "/admin/sign_in?flow=new#sheet" in page,
             words[words.find("No sign-in service"):][:300])

    # ---- a provider that cannot be reached when it is added: the check says so, nothing is kept
    for kind, fields, name in (
            ("oidc", {"issuer": "http://%s:8080/realms/odt3" % NOWHERE, "client_id": "opendmt3-site",
                      "client_secret": secret("KEYCLOAK_SITE")}, "an OpenID Connect provider"),
            ("ldap", {"urls": "ldaps://%s" % NOWHERE, "base": LDAP_BASE, "bind": "cn=svc," + LDAP_BASE,
                      "bind_password": secret("LDAP_SVC")}, "a directory")):
        status, tried = api("POST", "/api/v1/server/sign_in/test", {"kind": kind, "fields": fields}, token=token)
        _, model = api("GET", "/api/v1/server/sign_in", token=token)
        run.case("%s that cannot be reached when it is added: the check says so" % name,
                 status == 200 and tried.get("ok") is False and tried.get("error") == "network",
                 "%s %s: %s" % (status, tried.get("error"), tried.get("reason")))
        run.case("%s that cannot be reached: nothing kept by the check" % name, model.get("providers") == [],
                 "providers=%s" % [p["key"] for p in model.get("providers", [])])
    # Kept whole through the API while it cannot be reached (a deployment names providers before they are up): its
    # state and its Test say why, and its removal leaves nothing.
    fields = {"issuer": "http://%s:8080/realms/odt3" % NOWHERE, "client_id": "opendmt3-site",
              "client_secret": secret("KEYCLOAK_SITE"), "name": "Nowhere"}
    status, added = api("POST", "/api/v1/server/sign_in/providers", {"key": "nowhere", "kind": "oidc",
                                                                       "fields": fields}, token=token)
    _, tried = api("POST", "/api/v1/server/sign_in/providers/nowhere/test", token=token)
    run.case("added through the API while it cannot be reached: kept whole, its Test says why",
             status == 201 and not added.get("missing") and tried.get("ok") is False,
             "%s state=%s missing=%s; test: %s" % (status, added.get("state"), added.get("missing"),
                                                    tried.get("reason")))
    status, _ = api("DELETE", "/api/v1/server/sign_in/providers/nowhere", token=token)
    _, model = api("GET", "/api/v1/server/sign_in", token=token)
    run.case("its removal leaves nothing", status in (200, 204) and model.get("providers") == [],
             "%s providers=%s" % (status, [p["key"] for p in model.get("providers", [])]))

    # ---- the first provider, through the admin pages' sheet for a new sign-in service: its kind, its connection,
    # the check (one that cannot be reached is said there in plain words, Next refused and nothing kept), who comes
    # in, its name and places, then it is added
    def sheet_step(page, values):
        """The sheet's step on `page` answered as a browser answers it: its hidden fields and what is checked, then
        `values` over them, posted to the sheet's own form (its next step, or the same with what was wrong)."""
        sheet = page[page.find('<aside class="wizard-sheet"'):]
        action = html.unescape(re.search(r'<form method="post" action="([^"]+)" class="sheet-frame"', sheet).group(1))
        sent = {}
        for tag in re.findall(r"<input [^>]*>", sheet):
            name, value = re.search(r'name="([^"]+)"', tag), re.search(r'value="([^"]*)"', tag)
            kind = re.search(r'type="(\w+)"', tag)
            if not name or (kind and kind.group(1) in ("radio", "checkbox") and " checked" not in tag):
                continue
            if kind and kind.group(1) in ("file", "password"):
                continue
            sent[name.group(1)] = html.unescape(value.group(1)) if value else ""
        sent.update(go="next")
        sent.update(values)
        return owner.follow(urllib.parse.urljoin(ADMIN_SITE, action), sent)

    def checks(page):
        """The sheet's check rows: (lamp, words) each."""
        return [(state, html.unescape(words)) for state, words in re.findall(
            r'<li class="check-row (\w+)">.*?<span class="check-words">([^<]*)</span>', page or "")]

    def at(page):
        found = re.search(r'<input type="hidden" name="step" value="([^"]*)"', page or "")
        return found.group(1) if found else None

    status, page, _ = owner.follow(ADMIN_SITE + "/admin/sign_in?flow=new")
    status, page, _ = sheet_step(page, {"choice": "oidc"})
    connection = {"client_id": "opendmt3-site", "client_secret": secret("KEYCLOAK_SITE")}
    status, page, _ = sheet_step(page, dict(connection, issuer="http://%s:8080/realms/odt3" % NOWHERE))
    run.keep("new-provider-unreachable", page)
    refused = checks(page)
    status, again, _ = sheet_step(page, {})
    _, model = api("GET", "/api/v1/server/sign_in", token=token)
    # The refusal's one way on is the foot's main key, Check again (go=again), where Next stands once it passes.
    foot = page[page.find('<footer class="sheet-foot">'):]
    run.case("the admin pages' sheet: an issuer that cannot be reached is said at its check in plain words, Check "
             "again the foot's one way on, Next refused, nothing kept",
             at(page) == "check" and refused and refused[0][0] == "bad" and NOWHERE in refused[0][1]
             and "Errno" not in refused[0][1] and 'name="go" value="again"' in foot and 'value="next"' not in foot
             and at(again) == "check" and model.get("providers") == [],
             refused[0][1] if refused else text_of(page)[:200])
    # Back to the connection (the sheet's Back), Keycloak's own address there.
    back = html.unescape(re.search(r'<a class="btn quiet" href="([^"]+)"', page).group(1))
    status, page, _ = owner.follow(urllib.parse.urljoin(ADMIN_SITE, back))
    status, page, _ = sheet_step(page, dict(connection, issuer=KEYCLOAK))
    run.keep("new-provider-checked", page)
    passed = checks(page)
    run.case("the admin pages' sheet: Keycloak's connection checked, each check lit",
             at(page) == "check" and passed and all(state in ("on", "wait") for state, _ in passed),
             "; ".join("%s %s" % row for row in passed))
    status, page, _ = sheet_step(page, {})
    status, page, _ = sheet_step(page, {"provisioning": "first"})
    status, page, _ = sheet_step(page, {"name": "Keycloak", "site": "on", "launcher": "on"})
    run.keep("new-provider-review", page)
    status, page, url = sheet_step(page, {})
    run.keep("new-provider-added", page)
    status, added = api("GET", "/api/v1/server/sign_in/providers/keycloak", token=token)
    _, tried = api("POST", "/api/v1/server/sign_in/providers/keycloak/test", token=token)
    run.case("the first provider (Keycloak) added end to end by the admin pages: ready, its Test answers",
             at(page) == "done" and "/signin/oidc/keycloak/back" in page and added.get("state") == "ready"
             and tried.get("ok") is True,
             "%s step=%s state=%s test ok=%s" % (status, at(page), added.get("state"), tried.get("ok")))
    status, page, _ = Session().follow(SITE + "/signin")
    run.case("the players' sign-in page offers it", "/signin/oidc/keycloak" in page, text_of(page)[:160])

    def first_sign_in(user, password, language=None, start=None, expect_first=True):
        """(the session, the first page's text, its ID and DJ name, the page after it)."""
        person = Session(language)
        status, page, url = person.keycloak(start or SITE + "/signin/oidc/keycloak?next=/", user, password)
        if not url.endswith("/signin/first"):
            return person, text_of(page), None, None, (status, page, url)
        first = page
        run.keep("first-page-%s-%s" % (user, language or "en"), first)
        login_id, dj_name = field(first, "login_id"), field(first, "dj_name")
        status, page, url = person.follow(SITE + "/signin/first", {"t": field(first, "t") or "",
                                                                 "login_id": login_id, "dj_name": dj_name})
        return person, text_of(first), login_id, dj_name, (status, page, url)

    # first: the account made at the first sign-in, its ID within the game's 8 from a longer name.
    person, words, login_id, dj_name, after = first_sign_in("alexandria.longname", secret("KEYCLOAK_LONG1"))
    run.case("new people 'at their first sign-in': the first page in plain words (English)",
             "Your account on this server" in words and "Signed in through Keycloak" in words,
             words[:220])
    run.case("their ID made within 8 characters from a longer name", login_id == "ALEXANDR" and len(login_id) <= 8,
             "alexandria.longname -> %s, DJ name %s" % (login_id, dj_name))
    _, me = api("GET", "/api/v1/players/ALEXANDR", token=token)
    run.case("the account made, its home provider the one it came through",
             me.get("login_id") == "ALEXANDR" and me.get("home_provider") == "keycloak",
             "%s home_provider=%s" % (me.get("login_id"), me.get("home_provider")))
    person, words, login_id, dj_name, after = first_sign_in("alexandra.secondname", secret("KEYCLOAK_LONG2"),
                                                            language="ko")
    run.case("the first page in Korean", "이 서버의 내 계정" in words and "계정 만들기" in words, words[:160])
    run.case("an ID already taken is numbered within 8", login_id == "ALEXAND2",
             "alexandra.secondname -> %s" % login_id)

    # held: the account made, waiting for an admin; let in, the person signs in.
    api("PATCH", "/api/v1/server/sign_in/providers/keycloak", {"fields": {"provisioning": "held"}}, token=token)
    person, words, login_id, dj_name, after = first_sign_in("rio.held", secret("KEYCLOAK_HELD"))
    said = text_of(after[1]) if after else words
    run.case("new people 'held for an admin': made, and told they wait for an admin",
             login_id is not None and "an admin of this server lets you in first" in said.lower(),
             "%s; then: %s" % (login_id, said_of(after[1]) if after else said[:200]))
    status, _ = api("POST", "/api/v1/players/%s/let_in" % (login_id or "RIOHELD"), token=token)
    person, words, _, _, after = first_sign_in("rio.held", secret("KEYCLOAK_HELD"))
    status, page, url = person.follow(SITE + "/account")
    run.case("once an admin lets them in, they sign in", (login_id or "RIOHELD") in page and "/signin" not in url,
             "%s at %s" % (status, url))

    # invitation: refused without one, made with an admin's link.
    api("PATCH", "/api/v1/server/sign_in/providers/keycloak", {"fields": {"provisioning": "invitation"}}, token=token)
    person, words, login_id, _, after = first_sign_in("sky.invited", secret("KEYCLOAK_INVITED"))
    run.case("new people 'by invitation': without one, refused in plain words",
             login_id is None and "by invitation" in words, said_of(after[1]))
    status, made = api("POST", "/api/v1/server/invitations", {"provider": "keycloak", "note": "for Sky"}, token=token)
    link = made.get("link", "") if isinstance(made, dict) else ""
    token_part = link.rsplit("/invite/", 1)[-1]
    person, words, login_id, _, after = first_sign_in(
        "sky.invited", secret("KEYCLOAK_INVITED"),
        start=SITE + "/signin/oidc/keycloak?invite=%s&next=/" % urllib.parse.quote(token_part))
    run.case("with an admin's invitation link: the first page, the account made", login_id == "SKYINVIT",
             "%s -> %s" % (status, login_id))

    # off: no account made, said so.
    api("PATCH", "/api/v1/server/sign_in/providers/keycloak", {"fields": {"provisioning": "off"}}, token=token)
    person, words, login_id, _, after = first_sign_in("zed.off", secret("KEYCLOAK_OFF"))
    run.case("new people 'not taken': refused in plain words", login_id is None and "makes no accounts" in words,
             said_of(after[1]))
    api("PATCH", "/api/v1/server/sign_in/providers/keycloak", {"fields": {"provisioning": "first"}}, token=token)

    # ---- the run's internal authorities (the directories' certificates: OpenLDAP's, and the domain's own Samba made),
    # trusted on the Server tab's list as a company's own CA is
    for path in ("/certs/ca.pem", "/certs/samba-ca.pem"):
        with open(path, encoding="ascii") as f:
            status, said = api("POST", "/api/v1/server/trust", {"pem": f.read()}, token=token)
        run.case("an internal CA trusted on the Server tab's list (%s)" % os.path.basename(path), status == 201,
                 "%s %s" % (status, [a.get("subject") for a in (said or {}).get("added", [])]))

    # ---- the directories: each the only one that serves the form while its people come in for the first time
    directories = (
        ("ldap-memberof", "OpenLDAP with memberOf", {"urls": "ldaps://ldap.odt3.test", "base": LDAP_BASE,
                                                     "directory": "ldap", "bind": "cn=svc," + LDAP_BASE,
                                                     "bind_password": secret("LDAP_SVC")},
         json.dumps([LDAP_PLAYERS]), json.dumps([LDAP_ADMINS]), ("alice", "LDAP_ALICE"), ("bob", "LDAP_BOB"),
         ("carol", "LDAP_CAROL")),
        ("ldap-plain", "OpenLDAP without memberOf", {"urls": "ldaps://ldap-plain.odt3.test", "base": LDAP_BASE,
                                                     "directory": "ldap", "bind": "cn=svc," + LDAP_BASE,
                                                     "bind_password": secret("LDAP_SVC")},
         json.dumps([LDAP_PLAYERS]), json.dumps([LDAP_ADMINS]), ("alice", "LDAP_ALICE"), ("bob", "LDAP_BOB"),
         ("carol", "LDAP_CAROL")),
        ("samba", "Samba AD", {"urls": "ldaps://dc1.odt3.test", "base": AD_BASE, "directory": "ad",
                               "bind": "svc-odt3@odt3.test", "bind_password": secret("AD_SVC")},
         json.dumps([AD_PLAYERS]), json.dumps([AD_ADMINS]), ("carol", "AD_CAROL"),
         ("verylongname12345678", "AD_LONG"), ("bob", "AD_BOB")),
    )
    for key, name, values, required, admins, admin_person, player, refused in directories:
        fields = dict(values, name=name, provisioning="first", required=required, admins=admins)
        status, added = api("POST", "/api/v1/server/sign_in/providers", {"key": key, "kind": "ldap",
                                                                           "fields": fields}, token=token)
        _, tried = api("POST", "/api/v1/server/sign_in/providers/%s/test" % key, token=token)
        run.case("%s added with its defaults: ready, its Test answers" % name,
                 status == 201 and added.get("state") == "ready" and tried.get("ok") is True,
                 "%s state=%s test: %s" % (status, added.get("state"), tried.get("said", tried.get("reason"))))
        made = {}
        for who, pw in (admin_person, player):
            # A directory person's first sign-in at the form makes the account at once (no page between): the new
            # account is the admin's list's one more, signed in.
            before = accounts(token)
            person = Session()
            status, page, url = person.site_form("/signin", {"login_id": who, "password": secret(pw)})
            new = sorted(accounts(token) - before)
            status, page, url = person.follow(SITE + "/account")
            made[who] = (new[0] if len(new) == 1 and new[0] in page else None, url)
        first_admin, first_player = made[admin_person[0]][0], made[player[0]][0]
        _, admin_row = api("GET", "/api/v1/players/%s" % first_admin, token=token) if first_admin else (0, {})
        _, player_row = api("GET", "/api/v1/players/%s" % first_player, token=token) if first_player else (0, {})
        run.case("%s: a first sign-in by name and password makes the account at once, signed in, IDs within 8" % name,
                 bool(first_admin and first_player) and len(first_admin) <= 8 and len(first_player) <= 8,
                 "%s -> %s, %s -> %s" % (admin_person[0], first_admin, player[0], first_player))
        run.case("%s: the admin group gives the admin right, the players' group alone does not" % name,
                 admin_row.get("is_admin") is True and player_row.get("is_admin") is False,
                 "%s admin=%s, %s admin=%s" % (first_admin, admin_row.get("is_admin"), first_player,
                                              player_row.get("is_admin")))
        person = Session()
        status, page, url = person.site_form("/signin", {"login_id": refused[0], "password": secret(refused[1])})
        run.case("%s: a person it does not let in is told in plain words" % name,
                 "/signin" in url and said_of(page) != text_of(page)[:200], said_of(page))
        if key == "samba":
            # A new person's first password, which Active Directory asks to be changed before any sign-in.
            person = Session()
            status, page, url = person.site_form("/signin", {"login_id": "erin", "password": secret("AD_ERIN")})
            run.case("Samba AD: a new person whose first password must be changed is told what to do",
                     "asks you for a new password first" in said_of(page), said_of(page))
        # Its door closed before the next directory, whose people have the same names.
        api("PATCH", "/api/v1/server/sign_in/providers/%s" % key, {"fields": {"site": False}}, token=token)

    # ---- the launcher's first start with an account a provider made (ALEXANDR has no password of its own)
    launcher_first_start(run)
    return run


def launcher(home, *args, wait=True):
    """The launcher's command line as a new PC runs it (its own settings folder)."""
    # Unbuffered: the address or the code it prints is read while it waits.
    env = dict(os.environ, OPENDMT3_CONFIG_DIR=home, PYTHONUNBUFFERED="1")
    command = [sys.executable, "-m", "opendmt3.client"] + list(args)
    if wait:
        done = subprocess.run(command, env=env, capture_output=True, text=True, timeout=180)
        return done.returncode, done.stdout + done.stderr
    return subprocess.Popen(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def launcher_first_start(run):
    owner_of_device = Session()
    owner_of_device.keycloak(SITE + "/signin/oidc/keycloak?next=/", "alexandria.longname", secret("KEYCLOAK_LONG1"))
    # The code way: a new launcher, the code typed on another device (here: the site, signed in through Keycloak).
    home = "/tmp/launcher-code"
    code, said = launcher(home, "--server", SITE)
    run.case("the launcher's first start: connected to the server", code == 0, said.strip()[-160:])
    waiting = launcher(home, "--sign-in-code", wait=False)
    lines, user_code = [], None
    started = time.monotonic()
    while time.monotonic() - started < 60:
        line = waiting.stdout.readline()
        if not line:
            break
        lines.append(line.rstrip())
        found = re.search(r"type the code (\S+)", line)
        if found:
            user_code = found.group(1).rstrip(".")
            break
    if user_code:
        # The code typed, then the launcher it names approved (the page says which launcher asks before that).
        status, page, url = owner_of_device.site_form("/code?user_code=%s" % urllib.parse.quote(user_code),
                                                      {"user_code": user_code}, action="/code")
        run.keep("code-approve", page)
        owner_of_device.post_form(page, url, {"user_code": field(page, "user_code") or user_code, "answer": "allow"},
                                  action="/code")
    try:
        rest, _ = waiting.communicate(timeout=60)
    except subprocess.TimeoutExpired:
        waiting.kill()
        rest, _ = waiting.communicate()
    run.case("the launcher's code way with a provider-only account: approved on another device, signed in",
             bool(user_code) and waiting.returncode == 0, "code %s; %s" % (user_code, (rest or "").strip()[-200:]))
    code, said = launcher(home, "--status")
    run.case("the launcher says who is signed in", code in (0, 1) and "ALEXANDR" in said, said.strip()[-200:])
    code, said = launcher(home, "--test-server")
    run.case("the launcher's connection test passes every step (the address, the site, the game's port, the sign-in)",
             code == 0, said.strip()[-240:])
    # The browser way: a second new launcher, its address opened in the browser where the person is signed in.
    home = "/tmp/launcher-browser"
    launcher(home, "--server", SITE)
    waiting = launcher(home, "--sign-in-browser", "--no-browser", wait=False)
    address = None
    started = time.monotonic()
    while time.monotonic() - started < 60:
        line = waiting.stdout.readline()
        if not line:
            break
        found = re.search(r"Sign in in the browser: (\S+)", line)
        if found:
            address = found.group(1)
            break
    back = None
    if address:
        status, page, url = owner_of_device.follow(address)
        run.keep("browser-way-approve", page)
        values = {name: field(page, name) or "" for name in ("redirect_uri", "code_challenge",
                                                            "code_challenge_method", "state")}
        # Posted by hand: its answer goes on to this PC's loopback, which this session reaches below.
        status, page, where = owner_of_device.go(urllib.parse.urljoin(url, "/signin/launcher"),
                                                 dict(values, csrf=field(page, "csrf") or ""))
        back = where
        if where and where.startswith("http://127.0.0.1"):
            owner_of_device.go(where)
    try:
        rest, _ = waiting.communicate(timeout=60)
    except subprocess.TimeoutExpired:
        waiting.kill()
        rest, _ = waiting.communicate()
    run.case("the launcher's browser way with a provider-only account: back on this PC's loopback, signed in",
             bool(back) and waiting.returncode == 0, "%s; %s" % ((back or "")[:60], (rest or "").strip()[-160:]))


if __name__ == "__main__":
    out = sys.argv[1]
    run = main(out)
    with open(os.path.join(out, "first-run.json"), "w", encoding="utf-8") as f:
        json.dump(run.cases, f, indent=2, ensure_ascii=False)
    with open(os.path.join(out, "first-run.txt"), "w", encoding="utf-8") as f:
        for c in run.cases:
            f.write("%s  %s: %s\n" % (c["result"], c["case"], c["said"]))
    sys.exit(1 if any(c["result"] == "FAIL" for c in run.cases) else 0)
