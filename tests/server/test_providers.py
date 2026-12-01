"""Tests for the sign-in providers' settings (services/providers.py) in the server's settings model: the list and each
provider's fields from the environment over the data folder's files over the defaults, a field the deployment gives
fixed, a secret never read back out, a change taken at once, and the clients made again only for a provider whose own
fields changed."""

import json
import os
import shutil
import stat
import tempfile
import unittest

from opendmt3.server import settings as st
from opendmt3.server.services import providers as pv

try:
    # The clients bring their libraries (PyJWT and cryptography, ldap3) with them.
    from opendmt3.server.services import directory, oidc
    CLIENTS = True
except ImportError:
    CLIENTS = False


class ProvidersTest(unittest.TestCase):
    def setUp(self):
        self.data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.data)

    def test_a_provider_added_changed_and_removed_through_the_files(self):
        # SIGN-01
        pv.add(self.data, "keycloak", "oidc", {"issuer": "https://sso.example.test/realms/odt3",
                                               "client_id": "opendmt3", "client_secret": "Made-Up-Secret-1"},
               environ={})
        pv.add(self.data, "corp-ad", "ldap", {"urls": "ldaps://dc1.example.test:636", "base": "DC=example,DC=test",
                                              "bind": "svc@example.test", "bind_password": "Made-Up-Secret-2"},
               environ={})
        seen = pv.view(self.data, environ={})
        self.assertEqual([p["key"] for p in seen["providers"]], ["keycloak", "corp-ad"])
        self.assertEqual([p["missing"] for p in seen["providers"]], [[], []])
        keycloak = {f["key"]: f for f in seen["providers"][0]["fields"]}
        self.assertEqual(keycloak["signin.keycloak.issuer"]["source"], "file")
        self.assertEqual(keycloak["signin.keycloak.client_secret"], dict(keycloak["signin.keycloak.client_secret"],
                                                                         set=True))
        # Only the fields of its kind: a directory's fields are not an OpenID Connect provider's.
        self.assertNotIn("signin.keycloak.urls", keycloak)
        pv.change(self.data, "keycloak", {"scopes": "profile email offline_access", "skew": 30}, environ={})
        self.assertEqual(st.Settings(self.data, environ={}, registry=pv.registry(["keycloak"])).get(
            "signin.keycloak.skew"), 30)
        pv.remove(self.data, "keycloak", environ={})
        self.assertEqual([p["key"] for p in pv.view(self.data, environ={})["providers"]], ["corp-ad"])
        with open(os.path.join(self.data, st.FILE)) as f:
            self.assertNotIn("keycloak", f.read())

    def test_a_secret_is_kept_apart_and_never_shown(self):
        # SIGN-02
        pv.add(self.data, "keycloak", "oidc", {"issuer": "https://sso.example.test/realms/odt3", "client_id": "c",
                                               "client_secret": "Made-Up-Secret-3"}, environ={})
        with open(os.path.join(self.data, st.FILE)) as f:
            self.assertNotIn("Made-Up-Secret-3", f.read())
        if os.name != "nt":
            # Its owner's alone: file modes are POSIX's (Windows keeps none to check).
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.data, st.SECRETS)).st_mode), 0o600)
        self.assertNotIn("Made-Up-Secret-3", json.dumps(pv.view(self.data, environ={})))

    def test_what_the_environment_gives_is_the_deployments(self):
        # SIGN-03: Helm's values or compose's .env: the list and a provider's fields, a secret from its file.
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        secret = os.path.join(folder, "secret")
        with open(secret, "w") as f:
            f.write("Made-Up-Secret-4\n")
        environ = {"OPENDMT3_SIGNIN_PROVIDERS": "corp-sso",
                   "OPENDMT3_SIGNIN_CORP_SSO_KIND": "oidc",
                   "OPENDMT3_SIGNIN_CORP_SSO_ISSUER": "https://sso.example.test/realms/odt3",
                   "OPENDMT3_SIGNIN_CORP_SSO_CLIENT_ID": "opendmt3",
                   "OPENDMT3_SIGNIN_CORP_SSO_CLIENT_SECRET_FILE": secret}
        seen = pv.view(self.data, environ=environ)
        self.assertEqual(seen["fixed_by"], "OPENDMT3_SIGNIN_PROVIDERS")
        fields = {f["key"]: f for f in seen["providers"][0]["fields"]}
        self.assertEqual((fields["signin.corp-sso.issuer"]["editable"], fields["signin.corp-sso.issuer"]["fixed_by"]),
                         (False, "OPENDMT3_SIGNIN_CORP_SSO_ISSUER"))
        self.assertTrue(fields["signin.corp-sso.client_secret"]["set"])
        # A field the environment leaves alone is the page's.
        self.assertTrue(fields["signin.corp-sso.scopes"]["editable"])
        pv.change(self.data, "corp-sso", {"scopes": "profile"}, environ=environ)
        for refused in (lambda: pv.change(self.data, "corp-sso", {"issuer": "https://other.test/"}, environ=environ),
                        lambda: pv.add(self.data, "more", "oidc", environ=environ),
                        lambda: pv.remove(self.data, "corp-sso", environ=environ)):
            with self.assertRaises(st.SettingsError):
                refused()

    def test_what_a_provider_refuses(self):
        # SIGN-04
        for key, kind, values in (("Bad Key", "oidc", {}), ("k", "saml", {}),
                                  ("k", "oidc", {"urls": "ldaps://dc1.example.test"}),
                                  ("k", "oidc", {"issuer": "sso.example.test"}),
                                  ("k", "ldap", {"urls": "dc1.example.test"}),
                                  ("k", "ldap", {"required": "CN=a,DC=b"}),
                                  ("k", "oidc", {"no_such_field": "x"}), ("k", "oidc", {"kind": "ldap"})):
            with self.subTest(key=key, kind=kind, values=values):
                with self.assertRaises(st.SettingsError):
                    pv.add(self.data, key, kind, values, environ={})
        # Nothing of a refused one was kept.
        self.assertEqual(pv.view(self.data, environ={})["providers"], [])
        pv.add(self.data, "k", "oidc", environ={})
        with self.assertRaises(st.SettingsError):
            pv.add(self.data, "k", "ldap", environ={})
        # Added without its issuer and client: there, and not ready.
        self.assertEqual(pv.view(self.data, environ={})["providers"][0]["missing"], ["issuer", "client_id"])

    @unittest.skipUnless(CLIENTS, "needs PyJWT, cryptography and ldap3")
    def test_the_clients_are_made_again_only_for_a_provider_whose_fields_changed(self):
        # SIGN-05: load() reads the files again when they change; an unchanged provider keeps its client (its
        # discovery, keys, pools and breaker).
        pv.add(self.data, "keycloak", "oidc", {"issuer": "https://sso.example.test/realms/odt3", "client_id": "c",
                                               "standing": "offline"}, environ={})
        pv.add(self.data, "corp-ad", "ldap", {"urls": "ldaps://dc1.example.test:636", "base": "DC=example,DC=test",
                                              "required": json.dumps(["CN=dmt3-players,CN=Users,DC=example,DC=test"])},
               environ={})
        first = {p.key: p for p in pv.load(self.data, environ={})}
        self.assertIsInstance(first["keycloak"].client, oidc.Provider)
        self.assertTrue(first["keycloak"].client.settings.offline)
        self.assertIsInstance(first["corp-ad"].client, directory.Directory)
        self.assertEqual(first["corp-ad"].client.settings.required, ("CN=dmt3-players,CN=Users,DC=example,DC=test",))
        pv.change(self.data, "keycloak", {"skew": 10}, environ={})
        second = {p.key: p for p in pv.load(self.data, environ={})}
        self.assertIsNot(second["keycloak"].client, first["keycloak"].client)
        self.assertIs(second["corp-ad"].client, first["corp-ad"].client)
        self.assertEqual(second["keycloak"].client.settings.skew, 10)

    @unittest.skipUnless(CLIENTS, "needs PyJWT, cryptography and ldap3")
    def test_a_provider_that_cannot_be_made_says_why(self):
        pv.add(self.data, "corp-ad", "ldap", {"urls": "ldaps://dc1.example.test:636", "base": "DC=example,DC=test",
                                              "ca_file": os.path.join(self.data, "no-such-ca.pem")}, environ={})
        pv.add(self.data, "half", "oidc", {"client_id": "c"}, environ={})
        made = {p.key: p for p in pv.load(self.data, environ={})}
        self.assertIsNone(made["corp-ad"].client)
        self.assertIn("no-such-ca.pem", made["corp-ad"].problem)
        self.assertEqual((made["half"].client, made["half"].missing), (None, ["issuer"]))


if __name__ == "__main__":
    unittest.main()
