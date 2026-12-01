"""Tests for signing in through an OpenID Connect provider (services/oidc.py), against a provider made here.

The made-up provider answers as Keycloak 26.8 answered the probe (its discovery document's fields, a JWKS with an
RSA-OAEP encryption key beside the signing key, an ID token's claims with `typ` "ID", `sid`, `at_hash` and plain group
names, a refresh refused "User disabled" once the person is disabled, a logout token typed `logout+jwt`): what each
test changes is said in it. Tokens are signed here with PyJWT on cryptography, as a provider signs them; every check of
them is the module's. The real Keycloak runs in tests/e2e/auth (KeycloakTest below, with OPENDMT3_TEST_KEYCLOAK).

They need PyJWT (2.4.0 or newer) and cryptography; without them they are skipped.
"""

import base64
import datetime
import hashlib
import hmac
import html
import http.cookiejar
import http.server
import ipaddress
import json
import os
import queue
import re
import secrets
import shutil
import ssl
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request

from tests.server import tls_fixtures as fx

try:
    import jwt
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec, ed25519, rsa
    from cryptography.x509.oid import NameOID
    from opendmt3.server.services import oidc, reach
    LIBS = True
except ImportError:
    LIBS = False

# A real Keycloak's realm (tests/e2e/auth/run.sh starts one and gives its address and the run's passwords), and its
# https address (the run's own authority, a client certificate asked for).
KEYCLOAK = os.environ.get("OPENDMT3_TEST_KEYCLOAK")
KEYCLOAK_TLS = os.environ.get("OPENDMT3_TEST_KEYCLOAK_TLS")
# The client this server is at the made-up provider, and its secret (made up; a colon and a plus sign in it, which
# client_secret_basic form-encodes before base64).
CLIENT, SECRET = "opendmt3", "made-up:secret+1"
# The made-up people: a subject each (Keycloak's are UUIDs), their groups, whether they are enabled.
PEOPLE = {"alice": {"sub": "8a4c0d63-0f6e-4c55-9d0e-2f1b7f3e9a01", "groups": ["dmt3-admins", "dmt3-players"]},
          "bob": {"sub": "1f9b2c47-5d3a-4e8b-a1c2-3d4e5f607182", "groups": ["dmt3-players"]}}
REDIRECT = "https://dmt3.example.test/signin/oidc/keycloak/back"


def b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def public_jwk(key, kid, alg, use="sig"):
    """A public key as a JWK, as a provider publishes it."""
    made = json.loads(jwt.algorithms.get_default_algorithms()[alg].to_jwk(key.public_key()))
    return dict(made, kid=kid, alg=alg, use=use)


class Made:
    """The made-up provider's keys, made once for the module (an RSA key takes tens of milliseconds)."""
    rsa = rsa2 = enc = ec256 = ed = None

    @classmethod
    def keys(cls):
        if cls.rsa is None:
            cls.rsa = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            # A second signing key the provider rolls in later (key rotation).
            cls.rsa2 = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            # Keycloak's JWKS also holds an encryption key: a token signed with it must never check out.
            cls.enc = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            cls.ec256 = ec.generate_private_key(ec.SECP256R1())
            cls.ed = ed25519.Ed25519PrivateKey.generate()
        return cls


class QuietServer(http.server.ThreadingHTTPServer):
    """A test server that keeps quiet when a client hangs up or refuses its certificate (the tests that do it on
    purpose). With a TLS `context` (FakeProvider's https), each connection's handshake is made on that connection's
    own thread, and one it refuses is closed only once the client has closed it (tls_fixtures.handshake): never a
    reset, which on Windows dropped the alert on its way to the client."""

    # The server's side of TLS, or None for plain HTTP.
    context = None

    def handle_error(self, request, client_address):
        pass

    def finish_request(self, request, client_address):
        if self.context is None:
            super().finish_request(request, client_address)
            return
        tls = fx.handshake(self.context, request)
        if tls is None:
            # Refused (no client certificate, one it does not trust): its alert read, the client gone.
            return
        try:
            super().finish_request(tls, client_address)
        finally:
            # Ended as the server ends any request of its own: what was answered goes out, then it closes. (The
            # socket the server ends after this, `request`, is the one the TLS socket was made from: already empty.)
            self.shutdown_request(tls)


class FakeProvider:
    """An OpenID Connect provider on 127.0.0.1 (http, or https with a certificate made here), answering discovery,
    keys, the token endpoint and userinfo as Keycloak does. `self.change` holds what a test changes."""

    def __init__(self, tls=None, clients=None):
        self.keys = Made.keys()
        # The JWKS published: the signing key, Keycloak's encryption key beside it, an EC key and an Ed25519 key.
        # (RSA-OAEP is no signature algorithm of PyJWT's: the encryption key is written by the RSA writer, then named.)
        self.jwks = [public_jwk(self.keys.rsa, "rs-1", "RS256"),
                     dict(public_jwk(self.keys.enc, "enc-1", "RS256", "enc"), alg="RSA-OAEP"),
                     public_jwk(self.keys.ec256, "ec-1", "ES256"), public_jwk(self.keys.ed, "ed-1", "EdDSA")]
        self.codes, self.refresh_tokens, self.access_tokens = {}, {}, {}
        self.disabled, self.change, self.calls = set(), {}, []
        provider = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def answer(self, status, body, kind="application/json", headers=()):
                raw = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", kind)
                for name, value in headers:
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                provider.calls.append(("GET", self.path, dict(self.headers)))
                provider.route(self, "GET", self.path, None)

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                form = dict(urllib.parse.parse_qsl(self.rfile.read(length).decode()))
                provider.calls.append(("POST", self.path, dict(self.headers), form))
                provider.route(self, "POST", self.path, form)

        self.server = QuietServer(("127.0.0.1", 0), Handler)
        scheme = "http"
        if tls is not None:
            # tls: (certificate file, key file) for the server's side; clients: an authority's file whose client
            # certificates it asks for (mTLS).
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(*tls)
            if clients is not None:
                context.verify_mode = ssl.CERT_REQUIRED
                context.load_verify_locations(cafile=clients)
            # Each connection's handshake on its own thread (QuietServer.finish_request), not in the listening
            # socket's accept: a refused one is closed only once its client has.
            self.server.context = context
            scheme = "https"
        host = "localhost" if tls is not None else "127.0.0.1"
        self.base = "%s://%s:%d" % (scheme, host, self.server.server_address[1])
        self.issuer = self.base + "/realms/odt3"
        # A short poll, so a test's shutdown waits a moment, not half a second.
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    # ------------------------------------------------------------------ what it answers

    def discovery(self):
        """Keycloak 26.8's fields (the probe's out/oidc.json), on this provider's address."""
        doc = {"issuer": self.issuer,
               "authorization_endpoint": self.issuer + "/protocol/openid-connect/auth",
               "token_endpoint": self.issuer + "/protocol/openid-connect/token",
               "userinfo_endpoint": self.issuer + "/protocol/openid-connect/userinfo",
               "jwks_uri": self.issuer + "/protocol/openid-connect/certs",
               "end_session_endpoint": self.issuer + "/protocol/openid-connect/logout",
               "backchannel_logout_supported": True, "backchannel_logout_session_supported": True,
               "frontchannel_logout_supported": True, "code_challenge_methods_supported": ["plain", "S256"],
               "id_token_signing_alg_values_supported": ["PS384", "RS384", "EdDSA", "ES384", "HS256", "HS512",
                                                         "ES256", "RS256", "HS384", "ES512", "PS256", "PS512",
                                                         "RS512"],
               "token_endpoint_auth_methods_supported": ["private_key_jwt", "client_secret_basic",
                                                         "client_secret_post", "tls_client_auth",
                                                         "client_secret_jwt"],
               "response_types_supported": ["code", "none", "id_token", "token", "id_token token", "code id_token",
                                            "code token", "code id_token token"],
               "scopes_supported": ["openid", "offline_access", "profile", "email"],
               "authorization_response_iss_parameter_supported": True}
        doc.update(self.change.get("discovery", {}))
        return doc

    def route(self, handler, method, path, form):
        path = path.split("?")[0]
        if self.change.get("sleep"):
            time.sleep(self.change["sleep"])
        if self.change.get("status_for", {}).get(path):
            status = self.change["status_for"][path]
            headers = [("Location", "https://elsewhere.example.test/")] if 300 <= status < 400 else []
            return handler.answer(status, {"error": "server_error"}, headers=headers)
        if path == "/realms/odt3/.well-known/openid-configuration":
            if self.change.get("huge"):
                return handler.answer(200, b"{" + b" " * (oidc.ANSWER_MOST + 10) + b"}")
            return handler.answer(200, self.discovery())
        if path == "/realms/odt3/protocol/openid-connect/certs":
            return handler.answer(200, {"keys": self.change.get("jwks", self.jwks)})
        if path == "/realms/odt3/protocol/openid-connect/token" and method == "POST":
            return self.token(handler, form)
        if path == "/realms/odt3/protocol/openid-connect/userinfo":
            bearer = handler.headers.get("Authorization", "")[7:]
            who = self.access_tokens.get(bearer)
            if who is None:
                return handler.answer(401, {"error": "invalid_token"})
            info = {"sub": self.change.get("userinfo_sub", PEOPLE[who]["sub"]), "preferred_username": who,
                    "groups": PEOPLE[who]["groups"], "name": who.title() + " Example"}
            return handler.answer(200, info)
        handler.answer(404, {"error": "not_found"})

    def client_ok(self, handler, form):
        """client_secret_basic as Keycloak reads it: the header's pair, each half form-decoded."""
        header = handler.headers.get("Authorization", "")
        if header.startswith("Basic "):
            pair = base64.b64decode(header[6:]).decode()
            name, _, secret = pair.partition(":")
            return urllib.parse.unquote(name) == CLIENT and urllib.parse.unquote(secret) == SECRET
        return form.get("client_id") == CLIENT and form.get("client_secret") == SECRET

    def token(self, handler, form):
        if self.change.get("token_status"):
            return handler.answer(self.change["token_status"], {"error": self.change.get("token_error", "x")})
        if not self.client_ok(handler, form):
            return handler.answer(401, {"error": "invalid_client", "error_description": "Invalid client credentials"})
        if form.get("grant_type") == "authorization_code":
            # The code once, for the address and the challenge it was made for (Keycloak's checks).
            code = self.codes.pop(form.get("code"), None)
            challenge = b64url(hashlib.sha256(form.get("code_verifier", "").encode()).digest())
            if code is None or code["redirect_uri"] != form.get("redirect_uri") or code["challenge"] != challenge:
                return handler.answer(400, {"error": "invalid_grant", "error_description": "Code not valid"})
            return handler.answer(200, self.tokens(code["who"], code["nonce"]))
        if form.get("grant_type") == "refresh_token":
            who = self.refresh_tokens.get(form.get("refresh_token"))
            if who is None:
                return handler.answer(400, {"error": "invalid_grant", "error_description": "Token is not active"})
            if who in self.disabled:
                return handler.answer(400, {"error": "invalid_grant", "error_description": "User disabled"})
            return handler.answer(200, self.tokens(who, None))
        handler.answer(400, {"error": "unsupported_grant_type"})

    def tokens(self, who, nonce):
        """A token answer with Keycloak's keys, the ID token signed by the provider's key."""
        access, refresh = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
        self.access_tokens[access] = who
        self.refresh_tokens[refresh] = who
        answer = {"access_token": access, "expires_in": 300, "refresh_expires_in": 2592000, "refresh_token": refresh,
                  "token_type": "Bearer", "id_token": self.id_token(who, nonce, access), "not-before-policy": 0,
                  "session_state": "0f8d", "scope": "openid profile offline_access email"}
        answer.update(self.change.get("tokens", {}))
        return answer

    def id_token(self, who, nonce, access, **changes):
        now = int(time.time())
        digest = hashlib.sha256(access.encode()).digest()
        claims = {"exp": now + 300, "iat": now, "jti": secrets.token_hex(8), "iss": self.issuer, "aud": CLIENT,
                  "sub": PEOPLE[who]["sub"], "typ": "ID", "azp": CLIENT, "sid": "sid-" + who,
                  "at_hash": b64url(digest[:16]), "acr": "1", "email_verified": True, "name": who.title() + " Example",
                  "groups": PEOPLE[who]["groups"], "preferred_username": who, "given_name": who.title(),
                  "family_name": "Example", "email": who + "@odt3.test"}
        if nonce is not None:
            claims["nonce"] = nonce
        claims.update(self.change.get("claims", {}))
        claims.update(changes)
        for name in [k for k, v in claims.items() if v is None]:
            del claims[name]
        return self.sign(claims, self.change.get("header", {}))

    def sign(self, claims, header=None, key=None, alg="RS256", kid="rs-1"):
        header = dict({"kid": kid, "typ": "JWT"}, **(header or {}))
        return jwt.encode(claims, key or self.keys.rsa, algorithm=alg, headers=header)

    # ------------------------------------------------------------------ the browser's part

    def authorize(self, address, who="alice"):
        """What the browser brings back from the provider's sign-in page: the query of the redirect (code, state, iss),
        after the provider checked the request as Keycloak does."""
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(address).query))
        assert query["response_type"] == "code" and query["code_challenge_method"] == "S256", query
        code = secrets.token_urlsafe(16)
        self.codes[code] = {"who": who, "nonce": query["nonce"], "redirect_uri": query["redirect_uri"],
                            "challenge": query["code_challenge"]}
        return {"code": code, "state": query["state"], "iss": self.issuer, "session_state": "0f8d"}


def make_certificates(folder, names=("localhost",), expired=False):
    """A made-up authority and a server certificate it signs for `names` (and 127.0.0.1), as PEM files in `folder`:
    (the authority's PEM text, the certificate file, the key file). `expired`: the certificate's time is over."""
    now = datetime.datetime.now(datetime.timezone.utc)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "odt3 test authority")])
    ca = (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name).public_key(ca_key.public_key())
          .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
          .not_valid_after(now + datetime.timedelta(days=30))
          .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
          .sign(ca_key, hashes.SHA256()))
    key = ec.generate_private_key(ec.SECP256R1())
    alt = [x509.DNSName(n) for n in names] + [x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
    start, end = ((now - datetime.timedelta(days=10), now - datetime.timedelta(days=1)) if expired
                  else (now - datetime.timedelta(days=1), now + datetime.timedelta(days=30)))
    cert = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, names[0])]))
            .issuer_name(ca_name).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(start).not_valid_after(end)
            .add_extension(x509.SubjectAlternativeName(alt), critical=False).sign(ca_key, hashes.SHA256()))
    cert_file, key_file = os.path.join(folder, "cert.pem"), os.path.join(folder, "key.pem")
    with open(cert_file, "wb") as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))
    with open(key_file, "wb") as f:
        f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption()))
    return ca.public_bytes(serialization.Encoding.PEM).decode(), cert_file, key_file


@unittest.skipUnless(LIBS, "needs PyJWT 2.4.0 or newer and cryptography")
class ProviderBase(unittest.TestCase):

    def setUp(self):
        self.fake = FakeProvider()
        self.addCleanup(self.fake.close)
        self.provider = self.make()

    def make(self, **settings):
        values = dict(issuer=self.fake.issuer, client_id=CLIENT, client_secret=SECRET)
        values.update(settings)
        return oidc.Provider(oidc.Settings(**values))

    def sign_in(self, provider=None, who="alice"):
        """A whole sign-in as the site does it: begin, the browser's trip, finish."""
        provider = provider or self.provider
        address, pending = provider.begin(REDIRECT)
        return provider.finish(self.fake.authorize(address, who), pending)


class SignInTest(ProviderBase):

    def test_a_sign_in_asks_with_pkce_state_and_nonce_and_gives_the_person(self):
        address, pending = self.provider.begin(REDIRECT)
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(address).query))
        # The challenge is the verifier's SHA-256, and only the verifier's keeper can trade the code.
        self.assertEqual(query["code_challenge"], b64url(hashlib.sha256(pending["verifier"].encode()).digest()))
        self.assertEqual((query["state"], query["nonce"], query["redirect_uri"], query["scope"]),
                         (pending["state"], pending["nonce"], REDIRECT, "openid profile email"))
        self.assertTrue(address.startswith(self.fake.issuer + "/protocol/openid-connect/auth?"))
        person = self.provider.finish(self.fake.authorize(address), pending)
        self.assertEqual(person.subject, PEOPLE["alice"]["sub"])
        self.assertEqual(person.groups, ["dmt3-admins", "dmt3-players"])
        self.assertEqual((person.sid, person.claims["preferred_username"]), ("sid-alice", "alice"))
        self.assertTrue(person.refresh_token)
        # The client signed in with client_secret_basic (Keycloak lists it first among the two).
        post = [c for c in self.fake.calls if c[0] == "POST"][-1]
        self.assertTrue(post[2]["Authorization"].startswith("Basic "))
        self.assertNotIn("client_secret", post[3])

    def test_the_offline_scope_is_asked_only_for_the_standing_check(self):
        address, _ = self.make(offline=True).begin(REDIRECT)
        self.assertIn("offline_access", dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(address).query))["scope"])

    def test_no_offline_token_for_the_person_is_its_own_refusal_and_a_sign_in_without_it_goes_through(self):
        # SIGN-59: Keycloak refuses a code asked with offline_access for a person without its role (not_allowed), and
        # a provider that takes no such scope says invalid_scope at once: each a refusal of its own ("offline"), never
        # a provider that is not answering; asked again without it, the sign-in goes through.
        provider = self.make(offline=True)
        address, pending = provider.begin(REDIRECT)
        self.assertTrue(pending["offline"])
        answer = self.fake.authorize(address)
        self.fake.change.update(token_status=400, token_error="not_allowed")
        with self.assertRaises(oidc.SignInError) as caught:
            provider.finish(answer, pending)
        self.assertEqual((caught.exception.reason, caught.exception.code), ("offline", "not_allowed"))
        with self.assertRaises(oidc.SignInError) as caught:
            provider.finish({"state": pending["state"], "error": "invalid_scope"}, pending)
        self.assertEqual((caught.exception.reason, caught.exception.code), ("offline", "invalid_scope"))
        # Without offline_access asked, the same answer is the client's trouble with the provider.
        address, pending = provider.begin(REDIRECT, offline=False)
        self.assertNotIn("offline_access",
                         dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(address).query))["scope"].split())
        self.assertFalse(pending["offline"])
        with self.assertRaises(reach.Unreachable):
            provider.finish(self.fake.authorize(address), pending)
        self.fake.change.clear()
        address, pending = provider.begin(REDIRECT, offline=False)
        self.assertEqual(provider.finish(self.fake.authorize(address), pending).subject, PEOPLE["alice"]["sub"])

    def test_an_answer_for_another_sign_in_or_too_late_is_refused(self):
        address, pending = self.provider.begin(REDIRECT)
        answer = self.fake.authorize(address)
        with self.assertRaises(oidc.SignInError) as caught:
            self.provider.finish(dict(answer, state="another"), pending)
        self.assertEqual(caught.exception.reason, "state")
        late = oidc.Provider(self.provider.settings, clock=lambda: time.time() + oidc.PENDING_SECONDS + 5)
        with self.assertRaises(oidc.SignInError) as caught:
            late.finish(answer, pending)
        self.assertEqual(caught.exception.reason, "expired")
        with self.assertRaises(oidc.SignInError) as caught:
            self.provider.finish(answer, None)
        self.assertEqual(caught.exception.reason, "expired")

    def test_the_providers_no_is_said_with_its_code(self):
        address, pending = self.provider.begin(REDIRECT)
        state = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(address).query))["state"]
        with self.assertRaises(oidc.SignInError) as caught:
            self.provider.finish({"state": state, "error": "access_denied", "error_description": "no\nthanks"},
                                 pending)
        self.assertEqual((caught.exception.reason, caught.exception.code), ("refused", "access_denied"))

    def test_an_answer_naming_another_issuer_or_none_is_refused(self):
        address, pending = self.provider.begin(REDIRECT)
        answer = self.fake.authorize(address)
        with self.assertRaises(oidc.SignInError) as caught:
            self.provider.finish(dict(answer, iss="https://other.example.test/realms/odt3"), pending)
        self.assertEqual(caught.exception.reason, "issuer")
        # The provider says it always names its issuer (RFC 9207): an answer without one is not its own.
        without = dict(answer)
        del without["iss"]
        with self.assertRaises(oidc.SignInError) as caught:
            self.provider.finish(without, pending)
        self.assertEqual(caught.exception.reason, "issuer")

    def test_a_code_trades_once(self):
        address, pending = self.provider.begin(REDIRECT)
        answer = self.fake.authorize(address)
        self.provider.finish(answer, pending)
        with self.assertRaises(oidc.SignInError) as caught:
            self.provider.finish(answer, pending)
        self.assertEqual(caught.exception.reason, "code")

    def test_a_verifier_that_is_not_the_challenges_does_not_trade_the_code(self):
        address, pending = self.provider.begin(REDIRECT)
        with self.assertRaises(oidc.SignInError) as caught:
            self.provider.finish(self.fake.authorize(address), dict(pending, verifier=secrets.token_urlsafe(48)))
        self.assertEqual(caught.exception.reason, "code")

    def test_a_secret_with_a_colon_and_a_plus_reaches_the_provider_as_it_is(self):
        # client_secret_basic form-encodes each half before base64: the made-up provider decodes them back.
        self.assertEqual(self.sign_in().subject, PEOPLE["alice"]["sub"])

    def test_client_secret_post_when_the_provider_lists_only_it(self):
        self.fake.change["discovery"] = {"token_endpoint_auth_methods_supported": ["client_secret_post"]}
        self.sign_in(self.make())
        post = [c for c in self.fake.calls if c[0] == "POST"][-1]
        self.assertEqual(post[3]["client_secret"], SECRET)
        self.assertNotIn("Authorization", post[2])

    def test_userinfo_gives_the_groups_the_id_token_lacks(self):
        self.fake.change["claims"] = {"groups": None}
        person = self.sign_in()
        self.assertEqual(person.groups, ["dmt3-admins", "dmt3-players"])
        self.assertTrue(any(c[1].endswith("/userinfo") for c in self.fake.calls))
        # Userinfo for another person than the ID token's is refused (OpenID Connect Core 5.3.4).
        self.fake.change["userinfo_sub"] = PEOPLE["bob"]["sub"]
        with self.assertRaises(oidc.SignInError) as caught:
            self.sign_in()
        self.assertEqual(caught.exception.reason, "userinfo")

    def test_groups_are_read_where_the_settings_say(self):
        claims = {"groups": "one", "realm_access": {"roles": ["a", 2, "b"]}, "roles": {"x": 1}}
        self.assertEqual(oidc.groups_of(claims, "groups"), ["one"])
        self.assertEqual(oidc.groups_of(claims, "realm_access.roles"), ["a", "b"])
        self.assertEqual(oidc.groups_of(claims, "roles"), [])
        self.assertEqual(oidc.groups_of(claims, "missing.path"), [])

    def test_the_providers_sign_out_address(self):
        url = self.provider.end_session_url("https://dmt3.example.test/signin", id_token="tok")
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        self.assertEqual(query, {"client_id": CLIENT, "post_logout_redirect_uri": "https://dmt3.example.test/signin",
                                 "id_token_hint": "tok"})
        self.fake.change["discovery"] = {"end_session_endpoint": None}
        self.assertIsNone(self.make().end_session_url("https://dmt3.example.test/signin"))


class TokenChecksTest(ProviderBase):
    """Each check of the ID token, with a token the made-up provider signs wrong in one way."""

    def refused(self, detail_part=None, **change):
        self.fake.change.update(change)
        with self.assertRaises(oidc.SignInError) as caught:
            self.sign_in(self.make())
        self.assertEqual(caught.exception.reason, "token", caught.exception)
        if detail_part:
            self.assertIn(detail_part, caught.exception.detail)
        return caught.exception

    def test_another_audience_is_refused(self):
        self.refused(claims={"aud": "another-client"})

    def test_several_audiences_need_this_client_as_the_authorized_party(self):
        self.refused("authorized party", claims={"aud": [CLIENT, "other"], "azp": None})
        self.refused("another client", claims={"aud": [CLIENT, "other"], "azp": "other"})
        self.fake.change["claims"] = {"aud": [CLIENT, "other"], "azp": CLIENT}
        self.assertEqual(self.sign_in(self.make()).subject, PEOPLE["alice"]["sub"])

    def test_another_issuer_in_the_token_is_refused(self):
        self.refused("issuer", claims={"iss": "https://other.example.test/realms/odt3"})

    def test_times_are_taken_within_the_skew_and_refused_past_it(self):
        now = int(time.time())
        self.refused("ExpiredSignature", claims={"exp": now - 120, "iat": now - 400})
        self.refused("ImmatureSignature", claims={"iat": now + 600, "exp": now + 900})
        # A token that expired 20 seconds ago is still taken with the default 60 seconds of skew, and not with none.
        self.fake.change["claims"] = {"exp": now - 20, "iat": now - 320}
        self.assertEqual(self.sign_in(self.make()).subject, PEOPLE["alice"]["sub"])
        with self.assertRaises(oidc.SignInError):
            self.sign_in(self.make(skew=0))

    def test_another_sign_ins_nonce_is_refused(self):
        self.refused("nonce", claims={"nonce": "from-another-sign-in"})

    def test_an_access_token_that_is_not_the_at_hashs_is_refused(self):
        self.refused("at_hash", claims={"at_hash": b64url(b"\0" * 16)})

    def test_the_subject_must_be_a_short_text(self):
        self.refused("subject", claims={"sub": "x" * 256})

    def test_unsigned_and_hmac_tokens_are_refused(self):
        claims = {"iss": self.fake.issuer, "aud": CLIENT, "sub": "x", "exp": int(time.time()) + 60,
                  "iat": int(time.time())}
        unsigned = jwt.encode(claims, key=None, algorithm="none")
        # HMAC with the provider's public key as the secret: the classic algorithm confusion.
        pem = Made.keys().rsa.public_key().public_bytes(serialization.Encoding.PEM,
                                                        serialization.PublicFormat.SubjectPublicKeyInfo)
        header = base64.urlsafe_b64encode(json.dumps({"alg": "HS256", "kid": "rs-1"}).encode()).rstrip(b"=")
        body = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=")
        mac = hmac.new(pem, header + b"." + body, hashlib.sha256).digest()
        confused = (header + b"." + body + b"." + base64.urlsafe_b64encode(mac).rstrip(b"=")).decode()
        self.provider.discovery()
        for token in (unsigned, confused):
            with self.assertRaises(oidc.SignInError) as caught:
                self.provider.check_id_token(token)
            self.assertIn("not taken", caught.exception.detail)

    def test_a_token_signed_with_the_encryption_key_or_another_kind_of_key_is_refused(self):
        self.provider.discovery()
        claims = {"iss": self.fake.issuer, "aud": CLIENT, "sub": "x", "exp": int(time.time()) + 60,
                  "iat": int(time.time())}
        with self.assertRaises(oidc.SignInError):
            self.provider.check_id_token(self.fake.sign(claims, key=Made.keys().enc, kid="enc-1"))
        # ES256 in the header with the RSA key's id: no EC key of that id.
        with self.assertRaises(oidc.SignInError):
            self.provider.check_id_token(self.fake.sign(claims, key=Made.keys().ec256, alg="ES256", kid="rs-1"))
        # The EC and Ed25519 keys check their own tokens.
        self.assertEqual(self.provider.check_id_token(
            self.fake.sign(claims, key=Made.keys().ec256, alg="ES256", kid="ec-1"))["sub"], "x")
        self.assertEqual(self.provider.check_id_token(
            self.fake.sign(claims, key=Made.keys().ed, alg="EdDSA", kid="ed-1"))["sub"], "x")

    def test_a_logout_token_is_not_taken_for_an_id_token(self):
        self.refused("type", header={"typ": "logout+jwt"})

    def test_a_key_rolled_in_is_read_again_but_not_more_than_once_a_minute(self):
        self.sign_in()
        reads = lambda: sum(1 for c in self.fake.calls if c[1].endswith("/certs"))
        before = reads()
        # The provider rolls in a new key and signs with it.
        self.fake.jwks.append(public_jwk(Made.keys().rsa2, "rs-2", "RS256"))
        claims = {"iss": self.fake.issuer, "aud": CLIENT, "sub": "x", "exp": int(time.time()) + 60,
                  "iat": int(time.time())}
        token = self.fake.sign(claims, key=Made.keys().rsa2, kid="rs-2")
        # The keys were read moments ago: within KEYS_AGAIN the new kid is not fetched yet.
        with self.assertRaises(oidc.SignInError):
            self.provider.check_id_token(token)
        self.assertEqual(reads(), before)
        # A minute later it is.
        self.provider._keys_at -= oidc.KEYS_AGAIN + 1
        self.assertEqual(self.provider.check_id_token(token)["sub"], "x")
        self.assertEqual(reads(), before + 1)
        # A made-up kid right after reads nothing more.
        with self.assertRaises(oidc.SignInError):
            self.provider.check_id_token(self.fake.sign(claims, key=Made.keys().rsa2, kid="made-up"))
        self.assertEqual(reads(), before + 1)


class StandingTest(ProviderBase):

    def test_a_refresh_brings_the_groups_as_they_are_now(self):
        person = self.sign_in(self.make(offline=True))
        PEOPLE["alice"]["groups"] = ["dmt3-players"]
        self.addCleanup(PEOPLE["alice"].__setitem__, "groups", ["dmt3-admins", "dmt3-players"])
        renewed = self.provider.refresh(person.refresh_token, person.subject)
        self.assertEqual(renewed.groups, ["dmt3-players"])
        self.assertNotEqual(renewed.refresh_token, person.refresh_token)

    def test_a_disabled_person_ends_and_comes_back(self):
        person = self.sign_in()
        self.fake.disabled.add("alice")
        with self.assertRaises(oidc.Ended):
            self.provider.refresh(person.refresh_token, person.subject)
        self.fake.disabled.discard("alice")
        self.assertEqual(self.provider.refresh(person.refresh_token, person.subject).groups,
                         ["dmt3-admins", "dmt3-players"])

    def test_a_refresh_for_another_person_is_refused(self):
        person = self.sign_in()
        with self.assertRaises(oidc.SignInError) as caught:
            self.provider.refresh(person.refresh_token, PEOPLE["bob"]["sub"])
        self.assertIn("another person", caught.exception.detail)

    def test_the_clients_own_trouble_is_no_ones_standing(self):
        person = self.sign_in()
        self.fake.change.update(token_status=401, token_error="invalid_client")
        with self.assertRaises(reach.Unreachable) as caught:
            self.provider.refresh(person.refresh_token, person.subject)
        self.assertEqual(caught.exception.reason, "answer")
        self.fake.change.update(token_status=503)
        with self.assertRaises(reach.Unreachable):
            self.provider.refresh(person.refresh_token, person.subject)

    def test_no_new_id_token_keeps_the_standing_without_groups(self):
        person = self.sign_in()
        self.fake.change["tokens"] = {"id_token": None}
        renewed = self.provider.refresh(person.refresh_token, person.subject)
        self.assertEqual((renewed.groups, renewed.claims), (None, None))


class LogoutTest(ProviderBase):

    def logout_token(self, header=None, key=None, kid="rs-1", alg="RS256", **changes):
        now = int(time.time())
        claims = {"iat": now, "exp": now + 120, "jti": secrets.token_hex(8), "iss": self.fake.issuer, "aud": CLIENT,
                  "sub": PEOPLE["alice"]["sub"], "typ": "Logout", "sid": "sid-alice",
                  "events": {oidc.LOGOUT_EVENT: {}}}
        claims.update(changes)
        for name in [k for k, v in claims.items() if v is None]:
            del claims[name]
        return self.fake.sign(claims, dict({"typ": "logout+jwt"}, **(header or {})), key=key, alg=alg, kid=kid)

    def test_a_logout_token_names_the_person_and_the_session(self):
        out = self.provider.check_logout(self.logout_token())
        self.assertEqual((out.subject, out.sid), (PEOPLE["alice"]["sub"], "sid-alice"))
        self.assertEqual(self.provider.check_logout(self.logout_token(sid=None)).sid, None)
        self.assertEqual(self.provider.check_logout(self.logout_token(sub=None)).subject, None)

    def test_logout_tokens_that_fail_a_check_are_refused(self):
        for changes in ({"events": None}, {"events": {"another": {}}}, {"nonce": "n"}, {"sub": None, "sid": None},
                        {"aud": "other"}, {"iss": "https://other.example.test/"}, {"jti": None},
                        {"exp": int(time.time()) - 600}, {"header": {"typ": "at+jwt"}},
                        {"key": Made.keys().rsa2, "kid": "rs-1"}):
            with self.subTest(changes=list(changes)):
                with self.assertRaises(oidc.LogoutError):
                    self.provider.check_logout(self.logout_token(**changes))
        with self.assertRaises(oidc.LogoutError):
            self.provider.check_logout("")


class DiscoveryAndCallsTest(ProviderBase):

    def unusable(self, part, **discovery):
        self.fake.change["discovery"] = discovery
        with self.assertRaises(reach.Unreachable) as caught:
            self.make().discovery()
        self.assertEqual(caught.exception.reason, "answer")
        self.assertIn(part, str(caught.exception))

    def test_a_provider_that_names_itself_otherwise_is_not_used(self):
        self.unusable("names itself", issuer=self.fake.issuer + "/")

    def test_a_provider_without_s256_or_the_code_flow_or_our_algorithms_is_not_used(self):
        self.unusable("PKCE", code_challenge_methods_supported=["plain"])
        self.unusable("code flow", response_types_supported=["id_token"])
        self.unusable("signs ID tokens", id_token_signing_alg_values_supported=["HS256"])

    def test_a_secure_provider_never_sends_a_call_over_plain_http(self):
        # The made-up provider is http, so its endpoints may be; an https issuer's may not.
        settings = oidc.Settings("https://sso.example.test/realms/odt3", CLIENT, SECRET)
        provider = oidc.Provider(settings)
        doc = dict(self.fake.discovery(), issuer=settings.issuer, token_endpoint="http://sso.example.test/token",
                   authorization_endpoint="https://sso.example.test/auth", jwks_uri="https://sso.example.test/certs")
        with self.assertRaises(reach.Unreachable):
            provider._checked(doc)

    def test_the_description_for_the_admins_test(self):
        seen = self.provider.describe()
        self.assertEqual(seen["issuer"], self.fake.issuer)
        self.assertIn("RS256", seen["algorithms"])
        self.assertNotIn("HS256", seen["algorithms"])
        self.assertTrue(seen["backchannel_logout"] and seen["offline_access"] and seen["issuer_in_answer"])
        # The encryption key is not among the signing keys.
        self.assertEqual(sorted(k["alg"] for k in seen["keys"]), ["ES256", "EdDSA", "RS256"])

    def test_a_redirect_a_failure_and_a_huge_answer_are_not_followed_or_read(self):
        path = "/realms/odt3/.well-known/openid-configuration"
        for change, part in (({"status_for": {path: 302}}, "redirect"), ({"status_for": {path: 500}}, "500"),
                             ({"huge": True}, "more than")):
            with self.subTest(change=change):
                self.fake.change = dict(change)
                with self.assertRaises(reach.Unreachable) as caught:
                    self.make().discovery()
                self.assertIn(part, str(caught.exception))
        # The redirect was not followed elsewhere.
        self.assertFalse(any("elsewhere" in c[1] for c in self.fake.calls))

    def test_a_provider_that_keeps_failing_is_paused(self):
        self.fake.change = {"status_for": {"/realms/odt3/.well-known/openid-configuration": 500}}
        provider = self.make()
        for _ in range(reach.FAILURES):
            with self.assertRaises(reach.Unreachable):
                provider.discovery(fresh=True)
        asked = len(self.fake.calls)
        with self.assertRaises(reach.Unreachable) as caught:
            provider.discovery(fresh=True)
        self.assertEqual(caught.exception.reason, "paused")
        self.assertEqual(len(self.fake.calls), asked)

    def test_a_slow_provider_is_given_up_on_in_time(self):
        self.fake.change = {"sleep": 1.0}
        old = oidc.TIMEOUT
        oidc.TIMEOUT = 0.3
        self.addCleanup(setattr, oidc, "TIMEOUT", old)
        started = time.monotonic()
        with self.assertRaises(reach.Unreachable) as caught:
            self.make().discovery()
        self.assertEqual(caught.exception.reason, "network")
        self.assertLess(time.monotonic() - started, 1.0)


@unittest.skipUnless(LIBS, "needs PyJWT 2.4.0 or newer and cryptography")
class TlsTest(unittest.TestCase):
    """The provider over https: its certificate checked against the system's authorities and the settings' one."""

    def serve(self, **certificate):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        ca, cert, key = make_certificates(folder, **certificate)
        fake = FakeProvider(tls=(cert, key))
        self.addCleanup(fake.close)
        return fake, ca

    def test_the_settings_authority_makes_an_internal_provider_trusted(self):
        fake, ca = self.serve()
        self.assertEqual(oidc.Provider(oidc.Settings(fake.issuer, CLIENT, SECRET, ca=ca)).discovery()["issuer"],
                         fake.issuer)
        # Without it, the system's authorities do not know the made-up one: said as db/tls.py's code.
        with self.assertRaises(reach.Unreachable) as caught:
            oidc.Provider(oidc.Settings(fake.issuer, CLIENT, SECRET)).discovery()
        self.assertEqual((caught.exception.reason, caught.exception.code), ("tls", "unknown_authority"))
        # Mode on takes the certificate as it comes.
        provider = oidc.Provider(oidc.Settings(fake.issuer, CLIENT, SECRET, tls="on"))
        self.assertEqual(provider.discovery()["issuer"], fake.issuer)

    def test_an_expired_certificate_or_another_name_is_refused(self):
        for certificate, code in (({"expired": True}, "expired"), ({"names": ("other.example.test",)},
                                                                    "name_mismatch")):
            with self.subTest(certificate=certificate):
                fake, ca = self.serve(**certificate)
                with self.assertRaises(reach.Unreachable) as caught:
                    oidc.Provider(oidc.Settings(fake.issuer, CLIENT, SECRET, ca=ca)).discovery()
                self.assertEqual((caught.exception.reason, caught.exception.code), ("tls", code))
                self.assertEqual(caught.exception.host, "localhost")

    def test_tls_off_is_never_an_https_issuer(self):
        with self.assertRaises(ValueError):
            oidc.Settings("https://sso.example.test/realms/odt3", CLIENT, SECRET, tls="off")
        with self.assertRaises(ValueError):
            oidc.Settings("https://sso.example.test/realms/odt3", CLIENT, SECRET, tls="sometimes")
        # An http:// issuer has no TLS, whatever the mode.
        oidc.Settings("http://127.0.0.1:8080/realms/odt3", CLIENT, SECRET, tls="off")


@unittest.skipUnless(LIBS, "needs PyJWT 2.4.0 or newer and cryptography")
class GateAndBreakerTest(unittest.TestCase):

    def test_the_breaker_pauses_then_lets_one_through(self):
        now = [0.0]
        breaker = reach.Breaker(failures=3, pause=30, clock=lambda: now[0])
        for _ in range(3):
            breaker.check()
            breaker.failed()
        with self.assertRaises(reach.Unreachable):
            breaker.check()
        self.assertTrue(breaker.open)
        now[0] = 31
        # One call through after the pause; its failure starts another pause at once.
        breaker.check()
        breaker.failed()
        with self.assertRaises(reach.Unreachable):
            breaker.check()
        now[0] = 62
        breaker.check()
        breaker.succeeded()
        breaker.check()
        self.assertFalse(breaker.open)

    def test_a_full_gate_says_busy_after_its_wait(self):
        gate = reach.Gate(1, wait=0.2)
        held, release = threading.Event(), threading.Event()

        def hold():
            with gate:
                held.set()
                release.wait(5)

        holder = threading.Thread(target=hold)
        holder.start()
        held.wait(5)
        started = time.monotonic()
        with self.assertRaises(reach.Unreachable) as caught:
            with gate:
                pass
        self.assertEqual(caught.exception.reason, "busy")
        self.assertLess(time.monotonic() - started, 1.0)
        release.set()
        holder.join()
        # The turn came back: the gate lets the next call in.
        with gate:
            pass


class _Stop(urllib.request.HTTPRedirectHandler):
    """The test's browser follows no redirect by itself: it looks at each one (the last goes to this server)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Browser:
    """A browser enough for Keycloak's own sign-in page: its cookies, its form, and the redirects on Keycloak's host,
    up to the one that leaves for the client's redirect address (whose query it gives back, never visiting it)."""

    def __init__(self):
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()), _Stop)

    def go(self, url, form=None):
        data = urllib.parse.urlencode(form).encode() if form is not None else None
        try:
            with self.opener.open(urllib.request.Request(url, data=data), timeout=30) as answer:
                return answer.status, answer.read().decode("utf-8", "replace"), None
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace"), e.headers.get("Location")

    def sign_in(self, address, user, password):
        host = urllib.parse.urlsplit(address).netloc
        status, page, where = self.go(address)
        form = re.search(r'<form[^>]*id="kc-form-login"[^>]*>', page)
        assert status == 200 and form, (status, page[:300])
        action = html.unescape(re.search(r'action="([^"]+)"', form.group(0)).group(1))
        status, page, where = self.go(action, {"username": user, "password": password, "credentialId": ""})
        while where and urllib.parse.urlsplit(where).netloc == host:
            status, page, where = self.go(where)
        assert where, (status, page[:300])
        return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(where).query))


@unittest.skipUnless(LIBS and KEYCLOAK, "needs a Keycloak (tests/e2e/auth/run.sh)")
class KeycloakTest(unittest.TestCase):
    """Against a real Keycloak 24, 25 or 26 (tests/e2e/auth/run.sh, OPENDMT3_E2E_KEYCLOAK): its own sign-in page, its
    tokens, its refresh refusals, its back-channel logout and a key rolled in, each read by the module as the made-up
    provider's are."""

    def setUp(self):
        self.provider = oidc.Provider(oidc.Settings(KEYCLOAK, CLIENT, os.environ["OPENDMT3_TEST_KEYCLOAK_SECRET"],
                                                    offline=True))
        self.base = KEYCLOAK.split("/realms/")[0]

    def sign_in(self, who="alice", provider=None):
        provider = provider or self.provider
        address, pending = provider.begin(REDIRECT)
        answer = Browser().sign_in(address, who, os.environ["OPENDMT3_TEST_KEYCLOAK_" + who.upper()])
        return provider.finish(answer, pending), answer, pending

    def admin(self, method, path, body=None, under="/admin/realms/odt3"):
        """A call of Keycloak's admin API as the run's bootstrap admin: (status, JSON or None, Location). `under`: the
        API's part the path is in (the realm's by default)."""
        form = urllib.parse.urlencode({"grant_type": "password", "client_id": "admin-cli", "username": "e2eadmin",
                                       "password": os.environ["OPENDMT3_TEST_KEYCLOAK_ADMIN"]}).encode()
        with urllib.request.urlopen(self.base + "/realms/master/protocol/openid-connect/token", form,
                                    timeout=30) as answer:
            token = json.loads(answer.read())["access_token"]
        data = json.dumps(body).encode() if body is not None else (b"" if method in ("POST", "PUT") else None)
        request = urllib.request.Request(self.base + under + path, data=data, method=method)
        request.add_header("Authorization", "Bearer " + token)
        request.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(request, timeout=30) as answer:
            raw = answer.read()
            return answer.status, json.loads(raw) if raw.strip() else None, answer.headers.get("Location")

    def person(self, who):
        return self.admin("GET", "/users?exact=true&username=" + who)[1][0]["id"]

    def major(self):
        """Keycloak's major version, from its own server information (the run tests 24, 25 and 26)."""
        return int(self.admin("GET", "/admin/serverinfo", under="")[1]["systemInfo"]["version"].split(".")[0])

    def test_it_describes_itself_as_a_provider_this_server_takes(self):
        seen = self.provider.describe()
        self.assertEqual(seen["issuer"], KEYCLOAK)
        self.assertIn("RS256", seen["algorithms"])
        self.assertTrue(seen["backchannel_logout"] and seen["offline_access"] and seen["issuer_in_answer"])
        self.assertTrue(seen["keys"] and all(k["alg"] != "RSA-OAEP" for k in seen["keys"]))

    def test_a_whole_sign_in_through_its_own_page(self):
        person, answer, _ = self.sign_in()
        self.assertEqual(answer.get("iss"), KEYCLOAK)
        self.assertEqual(len(person.subject), 36)
        self.assertEqual(sorted(person.groups), ["dmt3-admins", "dmt3-players"])
        self.assertTrue(person.sid and person.refresh_token)
        self.assertEqual(person.claims["preferred_username"], "alice")

    def test_its_answer_trades_once(self):
        _, answer, pending = self.sign_in("bob")
        with self.assertRaises(oidc.SignInError) as caught:
            self.provider.finish(answer, pending)
        self.assertEqual(caught.exception.reason, "code")

    def test_the_offline_refresh_follows_the_person_there(self):
        person, _, _ = self.sign_in()
        uid = self.person("alice")
        admins = next(g["id"] for g in self.admin("GET", "/groups")[1] if g["name"] == "dmt3-admins")
        self.addCleanup(self.admin, "PUT", "/users/%s" % uid, {"enabled": True})
        self.addCleanup(self.admin, "PUT", "/users/%s/groups/%s" % (uid, admins))
        kept = self.provider.refresh(person.refresh_token, person.subject)
        self.assertEqual(sorted(kept.groups), ["dmt3-admins", "dmt3-players"])
        # A group taken away there shows at the next refresh.
        self.admin("DELETE", "/users/%s/groups/%s" % (uid, admins))
        kept = self.provider.refresh(kept.refresh_token, person.subject)
        self.assertEqual(kept.groups, ["dmt3-players"])
        # Disabled there: the refresh is refused; enabled again, the same token works.
        self.admin("PUT", "/users/%s" % uid, {"enabled": False})
        with self.assertRaises(oidc.Ended):
            self.provider.refresh(kept.refresh_token, person.subject)
        self.admin("PUT", "/users/%s" % uid, {"enabled": True})
        self.assertEqual(self.provider.refresh(kept.refresh_token, person.subject).groups, ["dmt3-players"])

    def test_its_back_channel_logout_names_the_session(self):
        # Each logout token as it comes: one per session of the person's the logout ends (earlier tests' sign-ins of
        # bob's too, in any order), taken here as they arrive.
        tokens = queue.Queue()

        class Logout(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
                tokens.put(dict(urllib.parse.parse_qsl(body)).get("logout_token"))
                self.send_response(200)
                self.send_header("Cache-Control", "no-store")
                self.end_headers()

            def log_message(self, *args):
                pass

        server = QuietServer(("0.0.0.0", 8000), Logout)
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        # A sign-in without offline_access: Keycloak keeps an offline sign-in as an offline session alone, which a
        # logout there never reaches (the next test), so back-channel logout is for providers without the standing
        # check.
        online = oidc.Provider(oidc.Settings(KEYCLOAK, CLIENT, os.environ["OPENDMT3_TEST_KEYCLOAK_SECRET"]))
        person, _, _ = self.sign_in("bob", online)
        self.admin("POST", "/users/%s/logout" % self.person("bob"))
        # Until the token naming this sign-in's session comes (each checked as the site checks it), ten seconds at
        # most: Keycloak sends them as it ends the sessions, before its answer or just after.
        out, ends = [], time.monotonic() + 10
        while person.sid not in [o.sid for o in out]:
            try:
                out.append(online.check_logout(tokens.get(timeout=max(0.0, ends - time.monotonic()))))
            except queue.Empty:
                break
        self.assertIn(person.sid, [o.sid for o in out])
        self.assertTrue(all(o.subject == person.subject for o in out))
        # The online sign-in ended there: its refresh is refused.
        with self.assertRaises(oidc.Ended):
            online.refresh(person.refresh_token, person.subject)

    def test_an_admins_sign_out_ends_an_offline_sign_in(self):
        # What the standing check rests on: an admin's sign-out of the person sets a not-before time (in whole seconds)
        # that every older token fails, the offline refresh too, so the standing check follows it within one run.
        person, _, _ = self.sign_in("bob")
        uid = self.person("bob")
        if self.major() >= 26:
            # Keycloak 26 keeps an offline sign-in as an offline session alone: no online session of this client's,
            # so no back-channel logout ever names it (another client's sign-in of bob's may be there, from another
            # test). Before 26 an online session stands beside it until it ends (a logout there names it then, which
            # ends nothing more than the not-before time does).
            online = self.admin("GET", "/users/%s/sessions" % uid)[1]
            self.assertFalse([s for s in online if CLIENT in s["clients"].values()], online)
        self.assertEqual(self.provider.refresh(person.refresh_token, person.subject).groups, ["dmt3-players"])
        # A second later than the sign-in, so the not-before time is past the token's.
        time.sleep(1.1)
        self.admin("POST", "/users/%s/logout" % uid)
        with self.assertRaises(oidc.Ended):
            self.provider.refresh(person.refresh_token, person.subject)

    def test_a_token_made_for_another_client_is_refused(self):
        form = urllib.parse.urlencode({
            "grant_type": "password", "client_id": "other", "client_secret": os.environ["OPENDMT3_TEST_KEYCLOAK_OTHER"],
            "username": "bob", "password": os.environ["OPENDMT3_TEST_KEYCLOAK_BOB"], "scope": "openid"}).encode()
        with urllib.request.urlopen(KEYCLOAK + "/protocol/openid-connect/token", form, timeout=30) as answer:
            token = json.loads(answer.read())["id_token"]
        self.provider.discovery()
        with self.assertRaises(oidc.SignInError) as caught:
            self.provider.check_id_token(token)
        self.assertIn("audience", caught.exception.detail.lower())

    def test_a_key_rolled_in_is_read_again(self):
        before, _, _ = self.sign_in("bob")
        old_kid = jwt.get_unverified_header(before.id_token)["kid"]
        realm = self.admin("GET", "")[1]["id"]
        _, _, where = self.admin("POST", "/components", {
            "name": "rsa-e2e", "providerId": "rsa-generated", "providerType": "org.keycloak.keys.KeyProvider",
            "parentId": realm, "config": {"priority": ["500"], "keySize": ["2048"], "algorithm": ["RS256"]}})
        self.addCleanup(self.admin, "DELETE", "/components/" + where.rsplit("/", 1)[1])
        # Within KEYS_AGAIN the keys are not read again; past it, the new key's first token reads them.
        self.provider._keys_at -= oidc.KEYS_AGAIN + 1
        person, _, _ = self.sign_in("bob")
        kid = jwt.get_unverified_header(person.id_token)["kid"]
        # Signed with the key rolled in (its priority is above the realm's own), which the keys read again hold.
        self.assertNotEqual(kid, old_kid)
        self.assertIn(kid, [k["kid"] for k in self.provider._keys])


@unittest.skipUnless(LIBS and KEYCLOAK_TLS, "needs a Keycloak on https (tests/e2e/auth/run.sh)")
class KeycloakTlsTest(unittest.TestCase):
    """Keycloak on https with the run's own authority, asking every client for a certificate the run's other authority
    signed (tests/e2e/auth/run.sh): reached as the server makes its providers, through the settings model (SIGN-51)."""

    def setUp(self):
        from opendmt3.server.services import providers as pv
        self.pv = pv
        self.data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.data)
        with open(os.environ["OPENDMT3_TEST_LDAP_CA"], encoding="ascii") as f:
            # The run's authority (it signed Keycloak's certificate and OpenLDAP's).
            self.ca = f.read()
        client = os.environ["OPENDMT3_TEST_CLIENT_CERT"]
        with open(client + ".pem", encoding="ascii") as f, open(client + ".key", encoding="ascii") as g:
            self.client = (f.read(), g.read())

    def provider(self, **fields):
        """The provider as load() makes it now, its fields kept first."""
        if "kc" in [p.key for p in self.pv.load(self.data, environ={})]:
            self.pv.change(self.data, "kc", fields, environ={})
        else:
            self.pv.add(self.data, "kc", "oidc", dict({"issuer": KEYCLOAK_TLS, "client_id": CLIENT,
                                                       "client_secret": os.environ["OPENDMT3_TEST_KEYCLOAK_SECRET"]},
                                                      **fields), environ={})
        return {p.key: p for p in self.pv.load(self.data, environ={})}["kc"].client

    def refused(self, client):
        with self.assertRaises(reach.Unreachable) as caught:
            client.discovery()
        return caught.exception.reason, caught.exception.code

    def test_the_trusted_authorities_its_own_file_and_a_client_certificate(self):
        from opendmt3.server import trust
        # The system's authorities alone do not know the run's.
        self.assertEqual(self.refused(self.provider()), ("tls", "unknown_authority"))
        # Trusted (the Server tab's), the certificate checks out; Keycloak then asks for a client certificate.
        trust.add(self.data, self.ca)
        self.assertEqual(self.refused(self.provider()), ("tls", "client_cert_required"))
        # With the client certificate and its key, it answers as itself.
        client = self.provider(tls_cert=self.client[0], tls_key=self.client[1])
        self.assertEqual(client.discovery()["issuer"], KEYCLOAK_TLS)
        # Its own file instead of the trusted ones: the same.
        for name in os.listdir(trust.folder(self.data)):
            if name.endswith(".pem"):
                os.remove(os.path.join(trust.folder(self.data), name))
        own = os.path.join(self.data, "run-ca.pem")
        with open(own, "w", encoding="ascii") as f:
            f.write(self.ca)
        self.assertEqual(self.provider(tls_ca=own).discovery()["issuer"], KEYCLOAK_TLS)
        # Another name for the same Keycloak, which its certificate does not carry: said with the name.
        self.pv.change(self.data, "kc", {"issuer": KEYCLOAK_TLS.replace("kc.odt3.test", "kc-other.odt3.test")},
                       environ={})
        made = {p.key: p for p in self.pv.load(self.data, environ={})}["kc"].client
        with self.assertRaises(reach.Unreachable) as caught:
            made.discovery()
        self.assertEqual((caught.exception.code, caught.exception.host), ("name_mismatch", "kc-other.odt3.test"))


if __name__ == "__main__":
    unittest.main()
