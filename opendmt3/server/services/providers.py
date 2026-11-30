"""The sign-in providers' settings, in the server's settings model (server/settings.py), as every other setting is.

Which providers the server has is one setting, `signin.providers`: their keys (a letter, then letters, digits and
dashes, 32 at most) in the order the sign-in pages show them and the form tries the directories. Each provider's
fields are settings of their own, `signin.<key>.<field>` (FIELDS): its kind (oidc or ldap), the name its key says, the
doors it serves, where it is and who this server is there, how people are found and made, and its rights. They come
from where every setting comes from, the first that has one: the environment (Helm's values, compose's .env:
OPENDMT3_SIGNIN_PROVIDERS, OPENDMT3_SIGNIN_<KEY>_<FIELD>, a secret also as ..._FILE), the data folder's settings.json
and secrets.json (what the admin site, the API and the command line keep), the defaults. A field the environment gives
is the deployment's: shown with its variable, never changed here; the list itself given there fixes which providers
there are. A secret (a client's secret, a service account's password) is kept in secrets.json alone and never read
back out.

TLS is every outgoing connection's (db/tls.py, server/trust.py): each provider has its mode (`tls`: off, prefer, on,
verify), its own authority's file (`tls_ca`; the older name `ca_file` is still read), and a client certificate and key
for a provider that asks for one (`tls_cert`, PEM, shown as its facts; `tls_key`, a secret); in verify mode its
certificate is checked against the system's authorities, the server's trusted ones and its own file. The Server tab
lists each provider's own file beside the trusted authorities (trust.own_authority()).

A change takes effect at once: load() reads the files again whenever they changed (the trusted authorities and each
provider's own authority file too), and a provider whose own fields did not change keeps the clients made for it
(their discovery and keys, their pooled connections, their breakers).
"""

import collections
import json
import os
import re
import threading

from opendmt3.server import settings as st
from opendmt3.server import trust
from opendmt3.server.db import tls as tlsmod
from opendmt3.server.services import reach

# A provider's key: what its settings, its links and its pages' addresses are named by.
KEY = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
KINDS = ("oidc", "ldap")
# How a new person is let in: not at all (links only), by an admin's invitation, at their first sign-in, or at their
# first sign-in and then held until an admin lets them in.
PROVISIONING = ("off", "invitation", "first", "held")
# How the server learns that a person left the provider: an OpenID Connect provider's offline refresh, renewed at
# each check; its back-channel logout (sent only for sign-ins without an offline token); a directory's search at each
# check; or only at the person's next sign-in.
STANDING = ("offline", "logout", "check", "sign-in")

# Every field a provider has: (name, the kinds it belongs to, the setting's kind, its default, its words, more).
# A default of None for a field that `REQUIRED` names means the provider is not ready until it is given.
Field = collections.namedtuple("Field", "name kinds kind default words more")
BOTH = KINDS


def _field(name, kinds, kind, default, words, **more):
    return Field(name, kinds, kind, default, words, more)


def _url(value):
    if value and not re.match(r"^https?://[^\s/]+", value):
        raise st.SettingsError("an issuer is an address that starts with http:// or https://")


def _urls(value):
    for url in (value or "").split():
        if not re.match(r"^ldaps?://[^\s/]+$", url.rstrip("/")):
            raise st.SettingsError("a directory's address is ldap://name:port or ldaps://name:port, not %r" % url)


def _list(value):
    """A list of groups as the settings keep it: JSON, a list of texts (group DNs hold commas)."""
    if value in (None, ""):
        return
    try:
        found = json.loads(value)
    except ValueError:
        raise st.SettingsError("a list of groups is written as JSON: [\"one\", \"another\"]") from None
    if not isinstance(found, list) or not all(isinstance(v, str) and v.strip() for v in found):
        raise st.SettingsError("a list of groups is a JSON list of texts")


FIELDS = (
    _field("kind", BOTH, "choice", None, ("Kind", "종류"), choices=KINDS),
    _field("name", BOTH, "text", None, ("Name on the sign-in page", "로그인 화면의 이름")),
    _field("enabled", BOTH, "bool", True, ("In use", "사용")),
    # The doors it serves: the players' site, the admin site, the launcher (its browser and code ways, and the form).
    _field("site", BOTH, "bool", True, ("Players' site", "플레이어 사이트")),
    _field("admin", BOTH, "bool", False, ("Admin site", "관리 사이트")),
    _field("launcher", BOTH, "bool", True, ("Launcher", "런처")),
    _field("provisioning", BOTH, "choice", "off", ("New people", "새로운 사람"), choices=PROVISIONING),
    _field("id_from", BOTH, "text", None, ("ID made from", "ID를 만들 값")),
    _field("dj_from", BOTH, "text", None, ("DJ name made from", "DJ 이름을 만들 값")),
    _field("required", BOTH, "text", "[]", ("Groups that may sign in", "로그인할 수 있는 그룹"), check=_list),
    _field("admins", BOTH, "text", "[]", ("Groups with admin rights", "관리자 권한 그룹"), check=_list),
    _field("standing", BOTH, "choice", None, ("How a person's leaving is seen", "떠난 사람을 아는 방법"),
           choices=STANDING),
    _field("check_minutes", BOTH, "int", 60, ("Check every (minutes)", "확인 주기(분)"), low=5, high=1440),
    _field("local_passwords", BOTH, "bool", False, ("A password of their own for the launcher and the game",
                                                    "런처와 게임용 자기 비밀번호")),
    # TLS (db/tls.py): the mode, the provider's own authority's file, a client certificate (PEM, shown as its facts)
    # and its key (a secret) for a provider that asks for one.
    _field("tls", BOTH, "choice", "verify", ("TLS mode", "TLS 방식"), choices=tlsmod.MODES),
    _field("tls_ca", BOTH, "text", None, ("Certificate authority (a file)", "인증 기관 파일")),
    _field("tls_cert", BOTH, "pem", None, ("Client certificate", "클라이언트 인증서"), shown=st._pem_shown),
    _field("tls_key", BOTH, "secret", None, ("Client key", "클라이언트 키")),
    # The authority file's older name: still read when tls_ca is not given, never shown or kept under it.
    _field("ca_file", BOTH, "text", None, ("Certificate authority (a file)", "인증 기관 파일")),
    # OpenID Connect.
    _field("issuer", ("oidc",), "text", None, ("Issuer", "발급자"), check=_url),
    _field("client_id", ("oidc",), "text", None, ("Client ID", "클라이언트 ID")),
    _field("client_secret", ("oidc",), "secret", None, ("Client secret", "클라이언트 시크릿")),
    _field("scopes", ("oidc",), "text", "profile email", ("Scopes", "스코프")),
    _field("groups_claim", ("oidc",), "text", "groups", ("Groups claim", "그룹 클레임")),
    _field("userinfo", ("oidc",), "choice", "auto", ("Userinfo", "userinfo"), choices=("auto", "always", "never")),
    _field("skew", ("oidc",), "int", 60, ("Clock allowance (seconds)", "시계 오차 허용(초)"), low=0, high=300),
    _field("signout", ("oidc",), "bool", False, ("Sign out at the provider too", "공급자에서도 로그아웃")),
    # LDAP and Active Directory.
    _field("urls", ("ldap",), "text", None, ("Addresses", "주소"), check=_urls),
    _field("base", ("ldap",), "text", None, ("Where people are", "사람을 찾을 위치")),
    _field("directory", ("ldap",), "choice", "ad", ("Directory", "디렉터리"), choices=("ad", "ldap")),
    _field("bind", ("ldap",), "text", None, ("Service account", "서비스 계정")),
    _field("bind_password", ("ldap",), "secret", None, ("Service account's password", "서비스 계정 비밀번호")),
    _field("people", ("ldap",), "text", None, ("People filter", "사람 필터")),
    _field("names", ("ldap",), "text", None, ("Sign-in names", "로그인 이름 속성")),
    _field("stable", ("ldap",), "text", None, ("Stable ID", "고정 ID 속성")),
    _field("groups", ("ldap",), "choice", None, ("Groups read by", "그룹 읽는 방법"),
           choices=("chain", "memberof", "member", "memberuid", "auto")),
    _field("group_base", ("ldap",), "text", None, ("Where groups are", "그룹을 찾을 위치")),
    _field("disabled", ("ldap",), "text", None, ("Disabled when", "비활성 판단")),
    _field("connect_timeout", ("ldap",), "int", 3, ("Connect within (seconds)", "연결 제한(초)"), low=1, high=60),
    _field("answer_timeout", ("ldap",), "int", 5, ("Answer within (seconds)", "응답 제한(초)"), low=1, high=120),
    _field("connections", ("ldap",), "int", 4, ("Connections", "연결 수"), low=1, high=64),
)
BY_NAME = {f.name: f for f in FIELDS}
# Fields under an older name: {old: new}. The old one is read where the new one is not given, a change to it is kept
# under the new name, and neither the tab nor the API lists it.
OLD_NAMES = {"ca_file": "tls_ca"}
# What a provider cannot sign anyone in without.
REQUIRED = {"oidc": ("issuer", "client_id"), "ldap": ("urls", "base")}


def _keys(value):
    """The providers' keys as the list setting keeps them: space- or comma-separated, each once, each a key."""
    found = [k for k in re.split(r"[\s,]+", value or "") if k]
    for key in found:
        if not KEY.match(key):
            raise st.SettingsError("a provider's key is a small letter, then small letters, digits and dashes (32 at"
                                   " most), not %r" % key)
    if len(set(found)) != len(found):
        raise st.SettingsError("a provider's key is in the list once")


LIST = st.Setting("signin.providers", "text", None, env="OPENDMT3_SIGNIN_PROVIDERS", group="signin", applies=st.NOW,
                  check=_keys, words=("Sign-in providers", "로그인 공급자"))


def env_name(key, field):
    """A field's variable: OPENDMT3_SIGNIN_<KEY>_<FIELD>, the key in capitals with its dashes as underscores."""
    return "OPENDMT3_SIGNIN_%s_%s" % (key.upper().replace("-", "_"), field.upper())


def setting(key, field):
    """The Setting of one provider's field."""
    f = BY_NAME[field]
    return st.Setting("signin.%s.%s" % (key, field), f.kind, f.default, env=env_name(key, field), group="signin." + key,
                      applies=st.NOW, words=f.words, **f.more)


def registry(keys):
    """The settings of the list and of every field of these providers (of either kind: a provider's kind is a field
    too, read first)."""
    found = {LIST.key: LIST}
    for key in keys:
        for f in FIELDS:
            s = setting(key, f.name)
            found[s.key] = s
    return found


def _model(data, environ, keys=None):
    """The settings model over the providers' settings: (Settings, the keys in the list)."""
    environ = dict(os.environ if environ is None else environ)
    listed = st.Settings(data, environ=environ, registry={LIST.key: LIST})
    keys = keys if keys is not None else split(listed.get(LIST.key))
    return st.Settings(data, environ=environ, registry=registry(keys)), keys


def split(value):
    return [k for k in re.split(r"[\s,]+", value or "") if k]


# One change of the providers' settings at a time in this process: each change reads the files and writes them whole.
_changing = threading.Lock()


def view(data, environ=None):
    """The providers as the Sign-in tab and its API twin show them: the list (and the variable that fixes it, if one
    does), and for each provider its kind, whether it is ready (the fields it still needs), and each field of its kind
    with its value (a secret's "set" alone), where it comes from and whether the page may change it."""
    model, keys = _model(data, environ)
    listed = model.value(LIST.key)
    out = {"fixed_by": listed.fixed_by, "providers": []}
    for key in keys:
        kind = model.get("signin.%s.kind" % key)
        fields = []
        for f in FIELDS:
            if not (kind is None and f.name == "kind" or kind in f.kinds) or f.name in OLD_NAMES:
                continue
            fields.append(_effective(model, key, f.name).view())
        missing = [name for name in REQUIRED.get(kind, ("kind",)) if model.get("signin.%s.%s" % (key, name)) is None]
        out["providers"].append({"key": key, "kind": kind, "missing": missing, "fields": fields})
    return out


def add(data, key, kind, values=None, environ=None):
    """A new provider at the end of the list, with its kind and the fields given ({field: value}). SettingsError, and
    nothing kept, for a key that is not one or is taken, a kind that is neither, a field of the other kind, or a list
    the deployment fixes."""
    if not KEY.match(key or ""):
        raise st.SettingsError("a provider's key is a small letter, then small letters, digits and dashes (32 at most)",
                               LIST.key)
    if kind not in KINDS:
        raise st.SettingsError("a provider is oidc or ldap", "signin.%s.kind" % key)
    with _changing:
        model, keys = _model(data, environ)
        if key in keys:
            raise st.SettingsError("there is a provider %s already" % key, LIST.key)
        model, _ = _model(data, environ, keys + [key])
        changes = {LIST.key: " ".join(keys + [key]), "signin.%s.kind" % key: kind}
        changes.update(_fields(key, kind, values or {}))
        _check_client(model, key, changes)
        model.change(changes)


def change(data, key, values, environ=None):
    """Keep the fields given ({field: value}; None takes one back to its default) of provider `key`."""
    with _changing:
        model, keys = _model(data, environ)
        if key not in keys:
            raise st.SettingsError("there is no provider %s" % key, LIST.key)
        kind = model.get("signin.%s.kind" % key)
        changes = _old_names_cleared(model, key, _fields(key, kind, values))
        _check_client(model, key, changes)
        model.change(changes)


def order(data, keys, environ=None):
    """The providers in this order (the sign-in pages' keys and the form's directories): the same keys, each once.
    SettingsError for another set of keys, or a list the deployment fixes."""
    with _changing:
        model, listed = _model(data, environ)
        if sorted(keys) != sorted(listed) or len(set(keys)) != len(keys):
            raise st.SettingsError("the order names each provider once: %s" % " ".join(listed), LIST.key)
        model.change({LIST.key: " ".join(keys) or None})


def remove(data, key, environ=None):
    """Take provider `key` out of the list, its fields kept nowhere (its links to accounts are the database's)."""
    with _changing:
        model, keys = _model(data, environ)
        if key not in keys:
            raise st.SettingsError("there is no provider %s" % key, LIST.key)
        changes = {LIST.key: " ".join(k for k in keys if k != key) or None}
        for f in FIELDS:
            value = model.value("signin.%s.%s" % (key, f.name))
            # What the environment gives stays the environment's; what the files keep goes.
            if value.source == "file":
                changes["signin.%s.%s" % (key, f.name)] = None
        model.change(changes)


# A provider as the sign-in pages use it: its key and kind, the name its key says, whether it is in use, the doors it
# serves ({"site", "admin", "launcher": bool}), what decides who gets in and how (`policy`), its client (an
# oidc.Provider or a directory.Directory; None while it is not ready), the fields it still needs (`missing`) and, when
# its client could not be made, why (`problem`, words for the admin's page; `tls_code`, db/tls.py's code when it is
# its TLS: a file that cannot be read, a key that is not its certificate's).
Configured = collections.namedtuple("Configured", "key kind name enabled doors policy client missing problem tls_code",
                                    defaults=(None,))
# The standing each kind takes, the first its default.
STANDING_OF = {"oidc": ("offline", "logout", "sign-in"), "ldap": ("check", "sign-in")}
# The claim or attribute an ID and a DJ name are made from when the settings name none.
ID_FROM = {"oidc": ("preferred_username", "name")}

# The providers made from the files and the environment of the last load(): (what they were made from, by key:
# (that provider's fields, its Configured)), and the authority files they read (each checked for a change).
_made = {"stamp": None, "providers": {}, "files": ()}
_making = threading.Lock()


def _seen(path):
    """A file's time and size, or None when it is not there."""
    try:
        found = os.stat(path)
        return found.st_mtime_ns, found.st_size
    except OSError:
        return None


def _stamp(data, environ):
    """What load() is made from, taken before it reads them: the files' times and sizes, the providers' and the
    trusted authorities' variables (and the deployment's authority file), the trusted authorities the data folder
    keeps."""
    try:
        kept = tuple(sorted(os.listdir(trust.folder(data))))
    except OSError:
        kept = ()
    given = environ.get(st.secret_env(st.REGISTRY[trust.SETTING]))
    return (os.path.abspath(data), _seen(os.path.join(data, st.FILE)), _seen(os.path.join(data, st.SECRETS)),
            tuple(sorted((k, v) for k, v in environ.items() if k.startswith(("OPENDMT3_SIGNIN_", "OPENDMT3_TRUST_")))),
            kept, _seen(given) if given else None)


def _trusted(data, environ):
    """The trusted authorities' PEM text (the data folder's and the deployment's: server/trust.py), or None."""
    try:
        given = st.Settings(data, environ=environ, registry={trust.SETTING: st.REGISTRY[trust.SETTING]})
        return trust.bundle(data, given)
    except (st.SettingsError, OSError):
        # The deployment's file that cannot be read: the Server tab says so; the providers trust the rest.
        return trust.bundle(data, None)


def load(data, environ=None):
    """Every provider in the list, in its order, as Configured; read again when the files or the variables changed
    since the last call, each provider's client made again only when its own fields changed (the replaced directory's
    connections closed)."""
    environ = dict(os.environ if environ is None else environ)
    with _making:
        # The providers' own authority files as they are now, beside what the rest is made from.
        stamp = (_stamp(data, environ), tuple((path, _seen(path)) for path in _made["files"]))
        if _made["stamp"] == stamp:
            return [configured for _, configured in _made["providers"].values()]
        model, keys = _model(data, environ)
        trusted = _trusted(data, environ)
        providers = {}
        for key in keys:
            kind = model.get("signin.%s.kind" % key)
            values = {f.name: _effective(model, key, f.name).value for f in FIELDS
                      if kind in f.kinds or f.name == "kind"}
            # A provider is made again when its fields change, or the trusted authorities or its own file do.
            made_from = (values, trusted, _seen(_ca_file(values)) if _ca_file(values) else None)
            old = _made["providers"].get(key)
            if old is not None and old[0] == made_from:
                providers[key] = old
                continue
            if old is not None and old[1].client is not None and hasattr(old[1].client, "close"):
                old[1].client.close()
            providers[key] = (made_from, _configure(key, kind, values, data=data, trusted=trusted))
        for key, (_, configured) in _made["providers"].items():
            if key not in providers and configured.client is not None and hasattr(configured.client, "close"):
                configured.client.close()
        # The authority files read, each as it was seen before it was read (a change after shows at the next call).
        seen = {_ca_file(made[0]): made[2] for made, _ in providers.values() if _ca_file(made[0])}
        files = tuple(sorted(seen))
        _made["stamp"] = (stamp[0], tuple((path, seen[path]) for path in files))
        _made["providers"], _made["files"] = providers, files
        return [configured for _, configured in providers.values()]


def _ca_file(values):
    """The provider's own authority file (tls_ca, its older name already read into it by _effective())."""
    return values.get("tls_ca") or None


def _configure(key, kind, values, data=None, trusted=None):
    """One provider's Configured from its fields' values: its TLS context made with the trusted authorities' PEM
    (`trusted`), its own authority file and its client certificate, written into the data folder (`data`; None: no
    client certificate)."""
    name = values.get("name") or key
    doors = {door: bool(values.get(door)) for door in ("site", "admin", "launcher")}
    missing = [field for field in REQUIRED.get(kind, ("kind",)) if values.get(field) in (None, "")]
    standing = values.get("standing") or STANDING_OF.get(kind, ("sign-in",))[0]
    defaults = ID_FROM.get(kind, (None, None))
    policy = {"provisioning": values.get("provisioning") or "off", "id_from": values.get("id_from") or defaults[0],
              "dj_from": values.get("dj_from") or defaults[1], "required": json.loads(values.get("required") or "[]"),
              "admins": json.loads(values.get("admins") or "[]"), "standing": standing,
              "check_minutes": values.get("check_minutes"), "local_passwords": bool(values.get("local_passwords")),
              "signout": bool(values.get("signout"))}
    made = dict(key=key, kind=kind, name=name, enabled=bool(values.get("enabled")), doors=doors, policy=policy,
                client=None, missing=missing, problem=None, tls_code=None)
    if missing:
        return Configured(**made)
    if standing not in STANDING_OF[kind]:
        return Configured(**dict(made, problem="a %s provider's standing is %s, not %s" % (
            kind, " or ".join(STANDING_OF[kind]), standing)))
    try:
        context = _context(key, values, data, trusted)
        made["client"] = _oidc(values, policy, context) if kind == "oidc" else _directory(values, policy, context)
    except tlsmod.TLSError as e:
        # Its TLS as configured cannot be made: a file that cannot be read, a key that is not its certificate's. The
        # code gives the page its words (tls.<code>).
        made["problem"], made["tls_code"] = str(e), e.code
    except ImportError as e:
        # The server's packages and image carry the libraries; a server run from the source without them says so.
        made["problem"] = "this server cannot sign in through %s providers: %s" % (kind, e)
    except (OSError, ValueError, TypeError) as e:
        made["problem"] = str(e)
    return Configured(**made)


def _context(key, values, data, trusted):
    """The provider's TLS context (db/tls.py), None for off: its mode, the trusted authorities beside the system's,
    its own authority file, its client certificate and key as files of the data folder (certs/client/signin-<key>.*,
    its owner's alone). TLSError in words, naming the file, for one that cannot be read."""
    mode = values.get("tls") or "verify"
    cafile = _ca_file(values)
    if cafile and mode == "verify":
        # Read first, so the words name the file (the context's own error says only why).
        try:
            with open(cafile, "rb"):
                pass
        except OSError as e:
            raise tlsmod.TLSError("unreadable", tlsmod.WORDS["unreadable"] % "%s (%s)" % (
                cafile, getattr(e, "strerror", None) or e)) from None
    cert, private = values.get("tls_cert"), values.get("tls_key")
    if bool(cert) != bool(private):
        raise tlsmod.TLSError("unreadable", tlsmod.WORDS["unreadable"] % "a client certificate needs its key, and a "
                                                                          "key its certificate")
    certfile, keyfile = (trust.client_files(data, "signin-" + key, cert, private) if data and cert else (None, None))
    made = tlsmod.context(mode, cadata=trusted, cafile=cafile, certfile=certfile, keyfile=keyfile)
    # Whether it presents a client certificate: a provider that refuses a connection over one is asking for one when
    # none was sent, and refusing this one when it was (reach.explain()).
    return reach.mark_client(made, bool(certfile))


def _oidc(values, policy, context):
    from opendmt3.server.services import oidc
    settings = oidc.Settings(values["issuer"], values["client_id"], values.get("client_secret"),
                             scopes=split(values.get("scopes")), offline=policy["standing"] == "offline",
                             groups_claim=values.get("groups_claim") or "groups",
                             userinfo=values.get("userinfo") or "auto", skew=values.get("skew") or 0,
                             tls=values.get("tls") or "verify", context=context)
    return oidc.Provider(settings)


def _directory(values, policy, context):
    from opendmt3.server.services import directory
    fields = {}
    for name in ("people", "stable", "groups", "id_from", "dj_from"):
        if values.get(name):
            fields[name] = values[name]
    if values.get("names"):
        fields["names"] = tuple(split(values["names"]))
    if values.get("disabled"):
        # "none" says the directory has no disabled rule (Active Directory's own is the default for it).
        fields["disabled"] = None if values["disabled"] == "none" else values["disabled"]
    settings = directory.Settings(
        split(values["urls"]), values["base"], kind=values.get("directory") or "ad", tls=values.get("tls") or "verify",
        context=context, bind=values.get("bind"), password=values.get("bind_password"),
        required=tuple(policy["required"]),
        admins=tuple(policy["admins"]), group_base=values.get("group_base"),
        connect_timeout=values.get("connect_timeout") or 3, answer_timeout=values.get("answer_timeout") or 5,
        connections=values.get("connections") or 4, **fields)
    policy.update(id_from=policy["id_from"] or settings.id_from, dj_from=policy["dj_from"] or settings.dj_from)
    return directory.Directory(settings)


def _fields(key, kind, values):
    """{setting key: value} for a provider's fields given by name, refusing a field it does not have."""
    out = {}
    for name, value in values.items():
        f = BY_NAME.get(name)
        if f is None or name == "kind":
            raise st.SettingsError("a provider has no field %s" % name, "signin.%s.%s" % (key, name))
        if kind not in f.kinds:
            raise st.SettingsError("%s is a field of %s providers" % (name, " and ".join(f.kinds)),
                                   "signin.%s.%s" % (key, name))
        if name in OLD_NAMES:
            # Kept under its new name.
            name = OLD_NAMES[name]
        out["signin.%s.%s" % (key, name)] = value
    return out


def client_facts(data, key, environ=None):
    """A provider's client certificate as its facts ({"subject", "not_after"}; {"error"} for one that cannot be read:
    the cryptography package missing, say), or None without one."""
    model, keys = _model(data, environ)
    return pem_facts(model.get("signin.%s.tls_cert" % key) if key in keys else None)


def pem_facts(pem):
    """A certificate's facts from its PEM text ({"subject", "not_after"}; {"error"} when it cannot be read), or None
    for none."""
    if not pem:
        return None
    try:
        facts = trust.describe(trust.blocks(pem)[0])
    except trust.TrustError as e:
        return {"error": str(e)}
    return {"subject": facts["subject"], "not_after": facts["not_after"]}


def _effective(model, key, name):
    """A field's Value, its older name's where that one counts: where the new name gives none, or where the older one
    alone is the deployment's (the environment over the files, as for every setting). Shown under the new name."""
    value = model.value("signin.%s.%s" % (key, name))
    old = next((o for o, new in OLD_NAMES.items() if new == name), None)
    if old is None:
        return value
    given = model.value("signin.%s.%s" % (key, old))
    if given.value is not None and (value.value is None or (given.fixed_by and not value.fixed_by)):
        return st.Value(value.setting, given.value, given.source, fixed_by=given.fixed_by)
    return value


def _check_client(model, key, changes):
    """A client certificate and its key as they will be once the changes are kept: both or neither, the key the
    certificate's (trust.check_pair()); SettingsError in words otherwise, nothing kept."""
    names = ("signin.%s.tls_cert" % key, "signin.%s.tls_key" % key)
    if not any(name in changes for name in names):
        return
    # Each as it will be: the change's (read as the setting reads it), else what is set now.
    cert, private = (model.registry[name].read(changes[name]) if name in changes else model.get(name)
                     for name in names)
    if bool(cert) != bool(private):
        raise st.SettingsError("a client certificate needs its key, and a key its certificate",
                               names[0] if not cert else names[1])
    if cert:
        try:
            trust.check_pair(cert, private)
        except trust.TrustError as e:
            raise st.SettingsError(str(e), names[0]) from None


def _old_names_cleared(model, key, changes):
    """The changes, with an older name's value the files keep taken away where the new name is given (the new one is
    read first anyway; the environment's stays the environment's)."""
    for old, new in OLD_NAMES.items():
        if "signin.%s.%s" % (key, new) in changes and model.value("signin.%s.%s" % (key, old)).source == "file":
            changes = dict(changes, **{"signin.%s.%s" % (key, old): None})
    return changes


def _own_authorities(settings):
    """The providers' own authority files, for the Server tab's trusted authorities (server/trust.py): [("provider",
    its name on the sign-in page, path)], each provider with a file of its own in the list's order (two sharing one
    file: a row each, as each connection reads it)."""
    try:
        model, keys = _model(settings.data, settings.environ)
        # Each provider's name as its sign-in key shows it (its key when it has none), then its file.
        found = [(model.get("signin.%s.name" % key) or key, _effective(model, key, "tls_ca").value) for key in keys]
    except st.SettingsError:
        # Settings that cannot be read: the Sign-in tab says why; the Server tab lists the rest.
        return []
    return [("provider", name, path) for name, path in found if path]


trust.own_authority(_own_authorities)
