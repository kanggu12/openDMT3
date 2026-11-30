"""Signing in through an OpenID Connect provider (Keycloak, Authentik, Microsoft Entra ID and the like), with the server
as the provider's client.

The flow is the authorization code flow with PKCE (S256), a state and a nonce: begin() makes the address the browser is
sent to and the values to keep until it comes back (the site keeps them in a sealed cookie of its own); finish() takes
the provider's answer with those values, trades the code for tokens at the token endpoint and checks the ID token. Every
signature is checked by PyJWT on cryptography, with the key the provider publishes for it: openDMT3 checks no signature
by itself. Around it, openDMT3 checks what the protocol asks: the issuer exactly, the audience, the authorized party,
the times with a small allowance for clocks, the nonce, `at_hash` when the token has one, userinfo's subject, and the
issuer the provider names in its answer (RFC 9207) where it says it does.

refresh() renews an offline refresh token (the standing check: a person disabled or removed at the provider is refused
there, and a new ID token carries the groups as they are now); check_logout() reads a back-channel logout token.

Nothing here knows about pages, cookies or the database. Calls to the provider go through a Gate and a Breaker
(reach.py): a few at once, never a redirect, at most a megabyte an answer, a time limit each. TLS is every outgoing
connection's (db/tls.py): an https:// issuer in verify mode (the default) has its certificate checked against the
system's authorities, the server's trusted ones and the provider's own file, with its name; on (or prefer) takes it as
it comes; a client certificate goes to a provider that asks for one. A failure says which in words (tls.explain()).
"""

import base64
import collections
import hashlib
import hmac
import http.client
import json
import secrets
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import jwt

from opendmt3 import __version__
from opendmt3.server.db import tls as tlsmod
from opendmt3.server.services.reach import REACH, Breaker, Gate, Unreachable, explain, mark_client

# PyJWT 2.4.0 closed an algorithm confusion (CVE-2022-29217), and 2.10.0 alone compared issuers by a part of them
# (CVE-2024-53861, closed in 2.10.1): an older PyJWT, or that one, never checks a provider's tokens here. The server's
# packages and image carry the version they pin; a server run from the source with another one says so at once.
_PYJWT = tuple(int(part) for part in jwt.__version__.split(".")[:3] if part.isdigit())
if _PYJWT < (2, 4, 0) or (2, 10, 0) <= _PYJWT < (2, 10, 1):
    raise ImportError("PyJWT %s cannot check sign-in tokens here: 2.4.0 or newer is needed, and not 2.10.0"
                      % jwt.__version__)

# The signature algorithms an ID token or a logout token may use: what PyJWT checks with cryptography, without the
# HMAC ones (a shared secret is no provider's key) and never "none".
ALGORITHMS = ("RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512", "EdDSA")
# The key each algorithm needs: its JWK key type, and for EC the curve that goes with it (a P-384 key is no ES256 key).
KEY_TYPES = {"RS": ("RSA", None), "PS": ("RSA", None), "ES256": ("EC", "P-256"), "ES384": ("EC", "P-384"),
             "ES512": ("EC", "P-521"), "EdDSA": ("OKP", None)}
# The hash `at_hash` is made with, by the algorithm (OpenID Connect Core 3.1.3.6; Ed25519's is SHA-512).
AT_HASH = {"256": hashlib.sha256, "384": hashlib.sha384, "512": hashlib.sha512, "EdDSA": hashlib.sha512}
# The scopes asked when the settings name none; "openid" is always asked, whatever they name.
SCOPES = ("openid", "profile", "email")
# How far the provider's clock and the server's may be apart, by default (seconds): a token "issued" a little in the
# future or "expired" a moment ago is taken within it.
SKEW = 60
# How long a sign-in may take between begin() and the provider's answer (seconds): a person typing a password and a
# second factor at the provider; a state older than this is refused.
PENDING_SECONDS = 600
# How long the provider's discovery document and keys are kept before they are read again (seconds).
KEPT = 3600
# An unknown key id reads the keys again, but not more often than this (seconds): a token with a made-up kid cannot make
# the server ask the provider at every request.
KEYS_AGAIN = 60
# The longest answer read from a provider (bytes): discovery, keys and tokens are a few kilobytes.
ANSWER_MOST = 1024 * 1024
# A call's time limit (seconds): a provider answers in milliseconds; one that takes longer is down for this purpose.
TIMEOUT = 10
# The longest subject kept (OpenID Connect Core 2: at most 255 ASCII characters).
SUBJECT_MOST = 255
# Where the back-channel logout event sits in a logout token's events claim.
LOGOUT_EVENT = "http://schemas.openid.net/event/backchannel-logout"
# The `typ` header values an ID token may carry (absent too); any other (a logout token, an access token) is refused,
# so one kind of token is never taken for another.
ID_TOKEN_TYPES = ("jwt", "application/jwt")
LOGOUT_TOKEN_TYPES = ("logout+jwt", "application/logout+jwt", "jwt")

# A sign-in that went through: who the person is at the provider (`subject`, with `claims` merged from the ID token
# and userinfo), their groups by the settings' claim, the provider's session id (`sid`, for back-channel logout), the
# refresh token when one came (kept sealed by the caller for the standing check), and the ID token itself (a hint for
# the provider's sign-out).
SignedIn = collections.namedtuple("SignedIn", "subject claims groups sid refresh_token id_token")
# A refresh that went through: the refresh token to keep now (the same when the provider does not rotate it), the
# groups as the new ID token says them (None when no ID token came back), and that token's claims (or None).
Refreshed = collections.namedtuple("Refreshed", "refresh_token groups claims")
# A back-channel logout token that checked out: the person (`subject`), the provider's session (`sid`), either may be
# None but never both, and the token's id (`jti`, for a replay check).
LoggedOut = collections.namedtuple("LoggedOut", "subject sid jti")


class Settings:
    """One provider's settings (the settings model fills them; tests make them by hand).

    issuer         the provider's issuer, exactly as it names itself (no slash added or taken away)
    client_id      this server's client at the provider
    client_secret  its secret, or None for a public client (PKCE alone)
    scopes         extra scopes beside "openid" (default: profile, email)
    offline        ask for an offline refresh token ("offline_access"), for the standing check
    groups_claim   where the groups are in the claims: a dotted path ("groups", "realm_access.roles")
    userinfo       "auto" (read it when the ID token lacks the groups), "always" or "never"
    ca             an authority's certificate (PEM text) to trust beside the system's, for a context made here
    skew           the clocks' allowance in seconds
    auth           how the client signs in at the token endpoint: "basic", "post" or "auto" (the provider's first)
    tls            the TLS mode of an https:// issuer (db/tls.py): verify, on or prefer (taken as on); off only for
                   an http:// one, which has no TLS whatever the mode
    context        the TLS context the settings model made (tls.context(): the trusted authorities, the provider's own
                   file, its client certificate); None: one made here from `tls` and `ca`
    """

    def __init__(self, issuer, client_id, client_secret=None, scopes=SCOPES[1:], offline=False, groups_claim="groups",
                 userinfo="auto", ca=None, skew=SKEW, auth="auto", tls="verify", context=None):
        self.issuer, self.client_id, self.client_secret = issuer, client_id, client_secret
        # "openid" first and once, whatever the settings list; offline_access only while the standing check asks it.
        names = ["openid"] + [s for s in scopes if s and s != "openid"]
        self.scopes = names + (["offline_access"] if offline and "offline_access" not in names else [])
        self.offline, self.groups_claim, self.userinfo = offline, groups_claim, userinfo
        self.ca, self.skew, self.auth = ca, skew, auth
        if tls not in tlsmod.MODES:
            raise ValueError("the TLS mode is one of %s, not %r" % (", ".join(tlsmod.MODES), tls))
        if tls == "off" and (issuer or "").lower().startswith("https://"):
            # An https:// address is TLS from its first byte: TLS off cannot reach it.
            raise ValueError("%s is an https:// address, which is always TLS: its TLS is prefer, on or verify, not off"
                             % issuer)
        self.tls, self.context = tls, context


class SignInError(Exception):
    """A sign-in the provider's answer does not complete. `reason` says why, for the page's words and the log:
    "expired" (no state kept, or too old), "state" (the answer is not for this sign-in), "refused" (the provider said
    no: `code` is its error code), "issuer" (the answer names another issuer), "code" (the provider would not trade the
    code: used or expired), "token" (the ID token failed a check: `detail` says which), "userinfo" (userinfo is for
    another person, or not JSON), "offline" (no offline token for this person or client: the sign-in goes again
    without asking one). Nothing in it is a secret: the log may keep it whole."""

    def __init__(self, reason, detail="", code=None):
        super().__init__("%s: %s" % (reason, detail) if detail else reason)
        self.reason, self.detail, self.code = reason, detail, code


class Ended(Exception):
    """The provider refused a refresh (invalid_grant): the person is disabled or removed there, or their session there
    ended. The standing check blocks the account it was made for (DESIGN 8)."""


class LogoutError(Exception):
    """A back-channel logout token that fails a check: the provider is answered 400 and nothing ends."""


def _b64url(data):
    """base64url without padding, as PKCE and at_hash write it."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """A provider's endpoints answer where they are: a redirect is refused (urllib then raises HTTPError with the
    redirect's status), so no call goes on to an address the settings did not name."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _host(url):
    """An address's host, as a certificate names it (tls.explain()'s words for another name)."""
    return urllib.parse.urlsplit(url).hostname or url


def _dig(claims, path):
    """The value at a dotted path in the claims ("realm_access.roles"), or None."""
    value = claims
    for part in (path or "").split("."):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


def groups_of(claims, path):
    """The groups the claims give at `path`: a list of strings, or a single string, as providers write them; anything
    else gives none (an Entra ID "groups overage" marker, a number)."""
    value = _dig(claims, path)
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [v for v in value if isinstance(v, str)]
    return []


class Provider:
    """One OpenID Connect provider: its discovery document and keys (kept for an hour), the sign-in, the refresh and
    the logout token, all checked as the module's docstring says."""

    def __init__(self, settings, clock=time.time, gate=None, breaker=None):
        self.settings = settings
        # Times of the pending sign-ins (time.time; tests move it).
        self.clock = clock
        # A few calls at once, and a pause after failures in a row (reach.py).
        self.gate, self.breaker = gate or Gate(), breaker or Breaker()
        # The opener of every call: TLS as the settings' mode says (the settings model's context, or one made here from
        # the mode and the settings' own authority beside the system's), no redirects.
        context = settings.context
        if context is None and settings.tls != "off":
            # Made here: no client certificate in it (a refusal of one is then the provider asking for one).
            context = mark_client(tlsmod.context(settings.tls, cadata=settings.ca), False)
        # Kept for the words of a TLS failure (whether this side sent a client certificate).
        self._context = context
        self._opener = urllib.request.build_opener(_NoRedirects, urllib.request.HTTPSHandler(context=context))
        # The last failure to reach the provider (time.time(), Unreachable), for its Connection row; None once a call
        # goes through again.
        self.failure = None
        # The discovery document and the keys with when each was read (monotonic seconds), each under a lock of its
        # own: one worker reads them while the others wait for what it found.
        self._doc, self._doc_at = None, 0.0
        self._keys, self._keys_at = None, 0.0
        self._lock, self._keys_lock = threading.Lock(), threading.Lock()

    # ------------------------------------------------------------------------------------------------ calls

    def _call(self, url, form=None, bearer=None):
        """One call: GET, or POST of a form; (status, the JSON object it answered or None, its content type). An answer
        of 4xx with a JSON body is returned (the OAuth errors are such answers); a redirect, a 5xx, an answer that is
        too long, and every failure to connect or to check TLS raise Unreachable, and count toward the breaker."""
        try:
            found = self._call_once(url, form, bearer)
        except Unreachable as e:
            if e.reason in REACH:
                # The provider as configured cannot be reached: its Connection row says so, until a call goes through.
                self.failure = (time.time(), e)
            raise
        self.failure = None
        return found

    def _call_once(self, url, form, bearer):
        """_call()'s call itself."""
        self.breaker.check()
        data = urllib.parse.urlencode(form).encode("ascii") if form is not None else None
        request = urllib.request.Request(url, data=data, method="POST" if form is not None else "GET")
        request.add_header("User-Agent", "openDMT3-server/%s" % __version__)
        request.add_header("Accept", "application/json")
        if bearer:
            request.add_header("Authorization", "Bearer " + bearer)
        if form is not None and self.settings.client_secret is not None and self._auth() == "basic":
            # client_secret_basic: the ID and secret form-encoded, then base64 (RFC 6749 2.3.1).
            pair = "%s:%s" % (urllib.parse.quote(self.settings.client_id, safe=""),
                              urllib.parse.quote(self.settings.client_secret, safe=""))
            request.add_header("Authorization", "Basic " + base64.b64encode(pair.encode("utf-8")).decode("ascii"))
        try:
            with self.gate, self._opener.open(request, timeout=TIMEOUT) as answer:
                status, kind, raw = answer.status, answer.headers.get("Content-Type", ""), answer.read(ANSWER_MOST + 1)
        except urllib.error.HTTPError as e:
            status, kind = e.code, e.headers.get("Content-Type", "") if e.headers else ""
            try:
                raw = e.read(ANSWER_MOST + 1)
            except (OSError, http.client.HTTPException):
                raw = b""
            if 300 <= status < 400:
                # A refused redirect: the address in the settings is not the provider's endpoint.
                self.breaker.failed()
                raise Unreachable("%s answered a redirect (%d) to %s" % (url, status,
                                  (e.headers.get("Location") or "?")[:200] if e.headers else "?"), reason="answer")
            if status >= 500:
                # The provider's own failure: not an answer about the person.
                self.breaker.failed()
                raise Unreachable("%s answered %d" % (url, status), reason="answer")
        except urllib.error.URLError as e:
            # Connecting failed (urllib wraps the error it met: an ssl one for TLS).
            self.breaker.failed()
            explained = explain(e.reason if isinstance(e.reason, BaseException) else e, _host(url), self._context)
            if explained is not None:
                raise Unreachable("%s: %s" % (url, explained[1]), reason="tls", code=explained[0],
                                  host=_host(url)) from None
            raise Unreachable("%s cannot be reached: %s" % (url, e.reason), reason="network") from None
        except (OSError, http.client.HTTPException) as e:
            # A TLS failure after the handshake (a client certificate the provider asked for, TLS 1.3 says so on the
            # first read), a reset connection, a time limit (TimeoutError is an OSError), an answer that is no HTTP.
            self.breaker.failed()
            explained = explain(e, _host(url), self._context) if isinstance(e, ssl.SSLError) else None
            if explained is not None:
                raise Unreachable("%s: %s" % (url, explained[1]), reason="tls", code=explained[0],
                                  host=_host(url)) from None
            raise Unreachable("%s did not answer: %s" % (url, e.__class__.__name__), reason="network") from None
        if len(raw) > ANSWER_MOST:
            self.breaker.failed()
            raise Unreachable("%s answered more than %d bytes" % (url, ANSWER_MOST), reason="answer")
        # The provider answered: whatever it said about the person, it is there.
        self.breaker.succeeded()
        try:
            body = json.loads(raw.decode("utf-8")) if "json" in kind.lower() or raw.strip()[:1] == b"{" else None
        except (ValueError, UnicodeDecodeError):
            body = None
        return status, body if isinstance(body, dict) else None, kind

    def _auth(self):
        """How the client signs in at the token endpoint: the settings' choice, else the provider's first of basic and
        post (basic when it lists neither, the OAuth default)."""
        if self.settings.auth in ("basic", "post"):
            return self.settings.auth
        methods = (self._doc or {}).get("token_endpoint_auth_methods_supported") or ["client_secret_basic"]
        return "post" if "client_secret_basic" not in methods and "client_secret_post" in methods else "basic"

    # ------------------------------------------------------------------------------------------------ discovery

    def discovery(self, fresh=False):
        """The provider's discovery document, checked (its issuer is exactly the settings', the endpoints are there,
        PKCE S256 and the code flow are offered, one signature algorithm is ours), read again after an hour."""
        with self._lock:
            if not fresh and self._doc is not None and time.monotonic() - self._doc_at < KEPT:
                return self._doc
            issuer = self.settings.issuer
            # OpenID Connect Discovery 4: a slash at the end of the issuer is dropped before the well-known path.
            status, doc, _ = self._call(issuer.rstrip("/") + "/.well-known/openid-configuration")
            if status != 200 or doc is None:
                raise Unreachable("%s has no discovery document (%d)" % (issuer, status), reason="answer")
            self._doc, self._doc_at = self._checked(doc), time.monotonic()
            return self._doc

    def _checked(self, doc):
        """The discovery document when it is one this client can sign in with; Unreachable("answer") in words
        otherwise (the admin's Test shows them)."""
        issuer = self.settings.issuer
        if doc.get("issuer") != issuer:
            # Compared exactly: the provider's own name for itself is what every token carries.
            raise Unreachable("the provider names itself %r, not %r" % (str(doc.get("issuer"))[:200], issuer),
                              reason="answer")
        # Endpoints on the issuer's own scheme or https: an https provider never sends a call over plain HTTP.
        schemes = ("https",) if issuer.startswith("https://") else ("https", "http")
        for name in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
            value = doc.get(name)
            if not isinstance(value, str) or urllib.parse.urlsplit(value).scheme not in schemes:
                raise Unreachable("the discovery document has no %s this server can use" % name, reason="answer")
        for name in ("userinfo_endpoint", "end_session_endpoint"):
            value = doc.get(name)
            if value is not None and (not isinstance(value, str) or
                                      urllib.parse.urlsplit(value).scheme not in schemes):
                raise Unreachable("the discovery document's %s is not an address this server uses" % name,
                                  reason="answer")
        methods = doc.get("code_challenge_methods_supported")
        if methods is not None and "S256" not in methods:
            # A provider that lists its PKCE methods without S256 cannot take this client's challenge.
            raise Unreachable("the provider does not offer PKCE with S256", reason="answer")
        types = doc.get("response_types_supported")
        if types is not None and "code" not in types:
            raise Unreachable("the provider does not offer the authorization code flow", reason="answer")
        if not self._algorithms(doc):
            raise Unreachable("the provider signs ID tokens with none of %s" % ", ".join(ALGORITHMS), reason="answer")
        return doc

    @staticmethod
    def _algorithms(doc):
        """The algorithms both sides take: the provider's list (RS256 when it lists none, as OpenID Connect's default)
        and ALGORITHMS."""
        theirs = doc.get("id_token_signing_alg_values_supported") or ["RS256"]
        return [a for a in ALGORITHMS if a in theirs]

    # ------------------------------------------------------------------------------------------------ keys

    def _jwks(self, again=False):
        """The provider's signing keys (JWKs for signatures: no `use`, or `use` "sig"), read again after an hour, or
        when `again` and the last read is more than KEYS_AGAIN old (a key the provider rolled in since)."""
        doc = self.discovery()
        # One read at a time: a crowd's first sign-ins wait for the one read and take what it found.
        with self._keys_lock:
            age = time.monotonic() - self._keys_at
            if self._keys is not None and (age < KEYS_AGAIN or (not again and age < KEPT)):
                return self._keys
            status, answer, _ = self._call(doc["jwks_uri"])
            keys = answer.get("keys") if answer is not None else None
            if status != 200 or not isinstance(keys, list):
                raise Unreachable("the provider's keys could not be read (%d)" % status, reason="answer")
            # Encryption keys (Keycloak publishes an RSA-OAEP one beside its signing key) never check a signature.
            signing = [k for k in keys if isinstance(k, dict) and k.get("use", "sig") == "sig"
                       and ("key_ops" not in k or "verify" in (k.get("key_ops") or ()))]
            self._keys, self._keys_at = signing, time.monotonic()
            return signing

    def _key(self, header):
        """The key a token's header asks for, as a cryptography key, with the algorithm to check it by. The algorithm
        must be one both sides take, and the key one of the provider's signing keys of that type (and curve), with
        that id when the header gives one (with none, there must be one such key)."""
        alg, kid = header.get("alg"), header.get("kid")
        if alg not in self._algorithms(self.discovery()):
            raise SignInError("token", "signed with %r, which is not taken" % str(alg)[:20])
        kty, crv = KEY_TYPES.get(alg) or KEY_TYPES[alg[:2]]
        for again in (False, True):
            found = [k for k in self._jwks(again=again)
                     if k.get("kty") == kty and (crv is None or k.get("crv") == crv)
                     and k.get("alg") in (None, alg) and (kid is None or k.get("kid") == kid)]
            if len(found) == 1:
                try:
                    return jwt.PyJWK(found[0], algorithm=alg).key, alg
                except jwt.PyJWTError as e:
                    raise SignInError("token", "the provider's key %r cannot be read: %s" % (kid, e)) from None
            if len(found) > 1:
                # Several keys and no id to choose by (OpenID Connect Core 10.1 asks for a kid then).
                raise SignInError("token", "the token names no key and the provider has several")
        raise SignInError("token", "the provider has no key %r for %s" % (str(kid)[:80], alg))

    # ------------------------------------------------------------------------------------------------ tokens

    def _decode(self, raw, types, require, audience=True):
        """A token's claims after PyJWT checked its signature (with the key its header names), issuer, audience and
        times (with the settings' skew), and the claims `require` names; SignInError("token") otherwise."""
        try:
            header = jwt.get_unverified_header(raw)
        except jwt.PyJWTError as e:
            raise SignInError("token", "not a signed token: %s" % e) from None
        typ = header.get("typ")
        if typ is not None and str(typ).lower() not in types:
            raise SignInError("token", "a token of type %r where another kind was due" % str(typ)[:40])
        key, alg = self._key(header)
        try:
            return jwt.decode(raw, key=key, algorithms=[alg], issuer=self.settings.issuer,
                              audience=self.settings.client_id if audience else None, leeway=self.settings.skew,
                              options={"require": list(require), "verify_aud": audience}), alg
        except jwt.PyJWTError as e:
            raise SignInError("token", "%s: %s" % (e.__class__.__name__, e)) from None

    def check_id_token(self, raw, nonce=None, access_token=None, subject=None):
        """An ID token's claims when it checks out (the signature, iss, aud, exp, iat by PyJWT; azp, the nonce, the
        subject's form, at_hash with the access token beside it, and `subject` when the caller knows whose it must be,
        here); SignInError("token") otherwise."""
        claims, alg = self._decode(raw, ID_TOKEN_TYPES, ("iss", "sub", "aud", "exp", "iat"))
        client = self.settings.client_id
        audiences = claims["aud"] if isinstance(claims["aud"], list) else [claims["aud"]]
        if len(audiences) > 1 and claims.get("azp") is None:
            # Several audiences: the authorized party must say the token was made for this client (Core 3.1.3.7).
            raise SignInError("token", "several audiences and no authorized party")
        if claims.get("azp") is not None and claims["azp"] != client:
            raise SignInError("token", "made for another client")
        sub = claims["sub"]
        if not isinstance(sub, str) or not 1 <= len(sub) <= SUBJECT_MOST:
            raise SignInError("token", "its subject is not a text of 1 to %d characters" % SUBJECT_MOST)
        if subject is not None and not hmac.compare_digest(sub.encode(), subject.encode()):
            # A refreshed ID token is for the person the refresh token was made for (Core 12.2).
            raise SignInError("token", "for another person than the one it renews")
        if nonce is not None:
            # The nonce this sign-in sent: a token from another sign-in (a replay) does not carry it.
            got = claims.get("nonce")
            if not isinstance(got, str) or not hmac.compare_digest(got.encode(), nonce.encode()):
                raise SignInError("token", "not for this sign-in (nonce)")
        if access_token is not None and "at_hash" in claims:
            # The left half of the access token's hash, by the token's own algorithm's hash (Core 3.1.3.8).
            digest = AT_HASH.get(alg) or AT_HASH[alg[-3:]]
            made = digest(access_token.encode("ascii", "replace")).digest()
            if not hmac.compare_digest(_b64url(made[:len(made) // 2]).encode(), str(claims["at_hash"]).encode()):
                raise SignInError("token", "its at_hash is not the access token's")
        return claims

    # ------------------------------------------------------------------------------------------------ sign-in

    def begin(self, redirect_uri, offline=True):
        """The address to send the browser to, and the values the caller keeps (sealed) until it comes back:
        {"state", "nonce", "verifier", "redirect_uri", "at", "offline"}. offline=False leaves the offline token out
        of the scopes even when the standing check asks it (the sign-in again after a provider gave the person
        none: finish()'s SignInError "offline")."""
        doc = self.discovery()
        scopes = [s for s in self.settings.scopes if offline or s != "offline_access"]
        # 32 random bytes for the state and the nonce; 48 for the PKCE verifier (64 characters, RFC 7636 asks 43-128).
        state, nonce, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(48)
        query = urllib.parse.urlencode({
            "response_type": "code", "client_id": self.settings.client_id, "redirect_uri": redirect_uri,
            "scope": " ".join(scopes), "state": state, "nonce": nonce,
            # The challenge is the verifier's SHA-256: only the one who keeps the verifier can trade the code.
            "code_challenge": _b64url(hashlib.sha256(verifier.encode("ascii")).digest()),
            "code_challenge_method": "S256"})
        endpoint = doc["authorization_endpoint"]
        address = endpoint + ("&" if urllib.parse.urlsplit(endpoint).query else "?") + query
        return address, {"state": state, "nonce": nonce, "verifier": verifier, "redirect_uri": redirect_uri,
                         "at": int(self.clock()), "offline": "offline_access" in scopes}

    def finish(self, answer, pending):
        """The provider's answer to begin()'s address (its query, as a dict) with what begin() gave to keep: the
        person, as SignedIn. SignInError when the answer does not complete the sign-in; Unreachable when the provider
        cannot be asked."""
        if not isinstance(pending, dict) or not all(isinstance(pending.get(k), str)
                                                    for k in ("state", "nonce", "verifier", "redirect_uri")):
            raise SignInError("expired", "no sign-in is waiting for this answer")
        if not 0 <= self.clock() - int(pending.get("at") or 0) <= PENDING_SECONDS:
            raise SignInError("expired", "the sign-in began more than %d minutes ago" % (PENDING_SECONDS // 60))
        state = answer.get("state")
        if not isinstance(state, str) or not hmac.compare_digest(state.encode(), pending["state"].encode()):
            # Another sign-in's answer, or one made up and sent to this browser (login CSRF).
            raise SignInError("state", "the answer is not for this sign-in")
        if answer.get("error"):
            # The provider said no (the person cancelled, or may not use this client): its code, short and printable.
            code = "".join(ch for ch in str(answer["error"])[:64] if ch.isprintable())
            if code == "invalid_scope" and pending.get("offline"):
                # A provider that takes no offline_access scope from this client: the sign-in goes again without it.
                raise SignInError("offline", "the provider takes no offline_access scope here", code=code)
            raise SignInError("refused", code=code)
        doc = self.discovery()
        if "iss" in answer:
            # RFC 9207: the issuer the answer comes from, so another provider's answer is never taken for this one's.
            if answer["iss"] != self.settings.issuer:
                raise SignInError("issuer", "the answer comes from %r" % str(answer["iss"])[:200])
        elif doc.get("authorization_response_iss_parameter_supported") is True:
            raise SignInError("issuer", "the answer names no issuer, and this provider always does")
        code = answer.get("code")
        if not isinstance(code, str) or not 1 <= len(code) <= 4096:
            raise SignInError("token", "the answer has no code")
        form = {"grant_type": "authorization_code", "code": code, "redirect_uri": pending["redirect_uri"],
                "code_verifier": pending["verifier"]}
        tokens = self._token(form, SignInError("code", "the provider would not trade the code"),
                             offline=bool(pending.get("offline")))
        raw = tokens.get("id_token")
        if not isinstance(raw, str):
            raise SignInError("token", "the provider sent no ID token")
        access = tokens.get("access_token") if isinstance(tokens.get("access_token"), str) else None
        claims = self.check_id_token(raw, nonce=pending["nonce"], access_token=access)
        claims = self._with_userinfo(claims, access)
        refresh = tokens.get("refresh_token") if isinstance(tokens.get("refresh_token"), str) else None
        sid = claims.get("sid") if isinstance(claims.get("sid"), str) else None
        return SignedIn(claims["sub"], claims, groups_of(claims, self.settings.groups_claim), sid, refresh, raw)

    def _token(self, form, refused, offline=False):
        """A call of the token endpoint with the client's own sign-in: the answer's JSON object, `refused` raised for
        invalid_grant (the code, or the refresh token, is not good: an answer about the person), SignInError "offline"
        when a code asked with offline_access is refused for it (Keycloak's not_allowed: the person or the client has
        no offline_access role), Unreachable for anything else (the client's settings, the provider's own trouble)."""
        doc = self.discovery()
        form = dict(form, client_id=self.settings.client_id)
        if self.settings.client_secret is not None and self._auth() == "post":
            form["client_secret"] = self.settings.client_secret
        status, answer, _ = self._call(doc["token_endpoint"], form=form)
        if status == 200 and answer is not None:
            return answer
        error = (answer or {}).get("error")
        if error == "invalid_grant":
            raise refused
        if offline and error == "not_allowed":
            raise SignInError("offline", "the provider gives no offline token to this person or client", code=error)
        # invalid_client, unauthorized_client, invalid_request...: the provider and this server do not agree, which no
        # person's standing says anything about.
        raise Unreachable("the token endpoint answered %d %s" % (status, str(error or "")[:64]), reason="answer")

    def _with_userinfo(self, claims, access):
        """The claims with userinfo's over them, when the settings read it (always, or when the ID token lacks the
        groups) and the provider has it; userinfo's subject must be the ID token's (Core 5.3.4)."""
        mode = self.settings.userinfo
        wanted = mode == "always" or (mode == "auto" and _dig(claims, self.settings.groups_claim) is None)
        endpoint = self.discovery().get("userinfo_endpoint")
        if not wanted or not endpoint or not access:
            return claims
        status, info, kind = self._call(endpoint, bearer=access)
        if status != 200 or info is None:
            if "jwt" in kind.lower():
                # A signed userinfo answer: not read here (the provider can answer it as JSON).
                raise SignInError("userinfo", "userinfo answered as a signed token")
            raise SignInError("userinfo", "userinfo answered %d" % status)
        sub = info.get("sub")
        if not isinstance(sub, str) or not hmac.compare_digest(sub.encode(), claims["sub"].encode()):
            raise SignInError("userinfo", "userinfo is for another person")
        return dict(claims, **info)

    # ------------------------------------------------------------------------------------------------ standing

    def refresh(self, refresh_token, subject):
        """Renew a refresh token for the person it was made for (`subject`): Refreshed. Ended when the provider
        refuses it (invalid_grant: disabled or removed there, or the session gone), Unreachable when it cannot be asked
        or does not agree with the client's settings, SignInError("token") when a new ID token fails a check."""
        tokens = self._token({"grant_type": "refresh_token", "refresh_token": refresh_token},
                             Ended("the provider refused the refresh"))
        kept = tokens.get("refresh_token") if isinstance(tokens.get("refresh_token"), str) else refresh_token
        raw = tokens.get("id_token")
        if not isinstance(raw, str):
            # No new ID token (some providers send none on a refresh): the person is in good standing, their groups
            # are not read again.
            return Refreshed(kept, None, None)
        access = tokens.get("access_token") if isinstance(tokens.get("access_token"), str) else None
        # No nonce on a refresh (Core 12.2: it should carry none), but it must be the same person's.
        claims = self.check_id_token(raw, access_token=access, subject=subject)
        claims = self._with_userinfo(claims, access)
        return Refreshed(kept, groups_of(claims, self.settings.groups_claim), claims)

    def check_logout(self, raw):
        """A back-channel logout token (OpenID Connect Back-Channel Logout 1.0, 2.6): its signature, iss, aud, iat (and
        exp when it has one) by PyJWT, the logout event, a subject or a session, no nonce, a token id. LoggedOut, or
        LogoutError (the provider is answered 400)."""
        if not isinstance(raw, str) or not raw:
            raise LogoutError("no logout token")
        try:
            claims, _ = self._decode(raw, LOGOUT_TOKEN_TYPES, ("iss", "aud", "iat", "jti", "events"))
        except SignInError as e:
            raise LogoutError(e.detail or e.reason) from None
        events = claims.get("events")
        if not isinstance(events, dict) or not isinstance(events.get(LOGOUT_EVENT), dict):
            raise LogoutError("the token carries no back-channel logout event")
        if "nonce" in claims:
            # An ID token has a nonce; a logout token never does (so an ID token is never taken for one).
            raise LogoutError("a logout token has no nonce")
        sub = claims.get("sub") if isinstance(claims.get("sub"), str) else None
        sid = claims.get("sid") if isinstance(claims.get("sid"), str) else None
        if sub is None and sid is None:
            raise LogoutError("the token names neither a person nor a session")
        jti = claims["jti"]
        if not isinstance(jti, str):
            raise LogoutError("the token's id is not a text")
        return LoggedOut(sub, sid, jti)

    def end_session_url(self, after, id_token=None):
        """Where to send the browser to sign out at the provider too (RP-Initiated Logout): its end-session endpoint
        with this client, the page to come back to and, when the caller kept it, the ID token as a hint; None when the
        provider has no such endpoint."""
        endpoint = self.discovery().get("end_session_endpoint")
        if not endpoint:
            return None
        params = {"client_id": self.settings.client_id, "post_logout_redirect_uri": after}
        if id_token:
            params["id_token_hint"] = id_token
        return endpoint + ("&" if urllib.parse.urlsplit(endpoint).query else "?") + urllib.parse.urlencode(params)

    # ------------------------------------------------------------------------------------------------ the admin's test

    def describe(self):
        """What the admin's Test says of the provider, read now: the issuer, which endpoints it has, the algorithms
        both sides take, PKCE, back-channel logout, offline tokens, its signing keys, and how long it took.
        Unreachable (with the reason in words) when it cannot be used."""
        started = time.monotonic()
        doc = self.discovery(fresh=True)
        keys = self._jwks(again=True)
        took = int((time.monotonic() - started) * 1000)
        return {"issuer": doc["issuer"], "took_ms": took, "algorithms": self._algorithms(doc),
                "pkce": doc.get("code_challenge_methods_supported"),
                "userinfo": bool(doc.get("userinfo_endpoint")), "end_session": bool(doc.get("end_session_endpoint")),
                "backchannel_logout": doc.get("backchannel_logout_supported") is True,
                "offline_access": "offline_access" in (doc.get("scopes_supported") or ()),
                "issuer_in_answer": doc.get("authorization_response_iss_parameter_supported") is True,
                "keys": [{"kty": k.get("kty"), "alg": k.get("alg"), "crv": k.get("crv")} for k in keys]}
