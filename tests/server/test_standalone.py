"""The server on a PC of its own (opendmt3/server/standalone.py, the Windows server package's opendmt3-server.exe) and
the Caddyfile its expose and ./dmt3 expose write (opendmt3/server/edge.py): the settings a run starts with, the
firewall's commands, and a real start, status and stop on free ports in a folder of the test's own."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.request
from unittest import mock

from opendmt3.server import edge, standalone
from tests.server.test_web import WEB
from tests.ports import free_port, not_a_web_server


def quiet(*argv):
    """standalone.main with these arguments, its output kept: (exit code, what it printed)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = standalone.main(list(argv))
    return code, out.getvalue()




class HealthTest(unittest.TestCase):
    """The site's /health as start waits for it: no answer is None, whatever holds the port."""

    def test_a_program_that_answers_but_not_as_a_web_server_is_no_answer(self):
        # Another program on the site's port (here one that greets as SSH does): http.client raises BadStatusLine,
        # not an OSError, which went up through start as a traceback instead of the start's own words.
        with not_a_web_server() as port:
            self.assertIsNone(standalone.health(port, timeout=2.0))

    def test_nothing_listening_is_no_answer(self):
        # The usual no answer, kept as it was.
        self.assertIsNone(standalone.health(free_port(), timeout=0.5))


class SettingsTest(unittest.TestCase):
    def setUp(self):
        # The data folder inside a folder of the test's own: a removal keeps its last backup beside it.
        base = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, base)
        self.data = os.path.join(base, "data")
        os.makedirs(self.data)

    def test_a_new_data_folder_runs_on_the_usual_ports_for_every_pc(self):
        # This PC's address on its network stands in for the players' address until one is kept.
        with mock.patch.object(standalone, "lan_addresses", return_value=["192.168.0.7"]):
            argv = standalone.server_args(self.data)
        self.assertEqual(argv, ["--data", self.data, "--host", "0.0.0.0", "--port", "4725", "--web-port", "4730",
                                "--site-address", "http://192.168.0.7:4730/"])
        # A PC with no network: no address for players is made up.
        with mock.patch.object(standalone, "lan_addresses", return_value=[]):
            self.assertNotIn("--site-address", standalone.server_args(self.data))

    def test_copy_database_and_database_state_are_the_servers_own(self):
        # SWITCH-09
        from opendmt3.server import db
        from tests.server.test_copy import seed
        seed(os.path.join(self.data, "openDMT3.sqlite"))
        target = os.path.join(os.path.dirname(self.data), "elsewhere", "openDMT3.sqlite")
        code, out = quiet("--data", self.data, "copy-database", "sqlite:///" + target)
        self.assertEqual(code, 0, out)
        self.assertIn("The copy works: ", out)
        self.assertIn("accounts", out)
        # A dry run: the target took none of it.
        connection = db.connect(target)
        self.assertEqual(connection.execute("SELECT COUNT(*) FROM accounts").fetchone()[0], 0)
        connection.close()
        code, out = quiet("--data", self.data, "database-state")
        self.assertEqual(code, 0, out)
        self.assertIn("serves from: sqlite", out)

    def test_the_trusted_authorities_are_the_servers_own(self):
        # TRUST-10
        from tests.server import tls_fixtures as fx
        if not fx.HAVE:
            self.skipTest("needs the cryptography package")
        made = os.path.join(os.path.dirname(self.data), "made")
        os.makedirs(made)
        ca = fx.authority(made)
        code, out = quiet("--data", self.data, "trust-add", ca.cert_file)
        self.assertEqual(code, 0, out)
        self.assertIn("Trusted: Made-up Arcade Root CA.", out)
        code, out = quiet("--data", self.data, "trust")
        self.assertIn("Made-up Arcade Root CA, Valid until ", out)

    def test_setup_keeps_the_address_and_the_ports(self):
        code, _ = quiet("--data", self.data, "setup", "--address", "192.168.0.5", "--web-port", "14830")
        self.assertEqual(code, 0)
        kept = standalone.settings(self.data)
        # An address alone gets the site's port, and the last slash, as a browser shows it.
        self.assertEqual(kept["site_address"], "http://192.168.0.5:14830/")
        self.assertIn("--site-address", standalone.server_args(self.data))
        self.assertEqual(standalone.players_address(self.data), "http://192.168.0.5:14830/")

    def test_setup_makes_the_first_account_only(self):
        code, said = quiet("--data", self.data, "setup", "--admin", "boss", "--password", "pass1234")
        self.assertEqual(code, 0)
        self.assertIn("made BOSS", said)
        self.assertFalse(standalone.first_account_needed(self.data))
        code, said = quiet("--data", self.data, "setup", "--admin", "OTHER")
        self.assertIn("no first account is made", said)

    def test_the_installer_goes_into_the_downloads_folder(self):
        installer = os.path.join(self.data, "setup.exe")
        with open(installer, "wb") as f:
            f.write(b"MZ")
        self.assertEqual(quiet("--data", self.data, "setup", "--installer", installer)[0], 0)
        self.assertTrue(os.path.isfile(os.path.join(self.data, "downloads", standalone.INSTALLER)))
        self.assertEqual(quiet("--data", self.data, "setup", "--installer", installer + ".none")[0], 2)

    def test_the_bundled_installer_goes_in_under_its_release_name(self):
        package = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, package)
        os.makedirs(os.path.join(package, standalone.BUNDLED_INSTALLER))
        name = "opendmt3-launcher-1.2.3-windows-x64-installer.exe"
        with open(os.path.join(package, standalone.BUNDLED_INSTALLER, name), "wb") as f:
            f.write(b"MZ bundled")
        downloads = os.path.join(self.data, "downloads")
        os.makedirs(downloads)
        # The owner's (an older one, under the stored name) stays; the bundled one goes in beside it.
        with open(os.path.join(downloads, standalone.INSTALLER), "wb") as f:
            f.write(b"MZ the owner's")
        with mock.patch.object(standalone, "package_folder", return_value=package):
            self.assertEqual(standalone.hand_out_bundled(self.data), name)
            # Once there, a second start copies nothing.
            self.assertIsNone(standalone.hand_out_bundled(self.data))
        self.assertEqual(sorted(os.listdir(downloads)), sorted([standalone.INSTALLER, name]))
        with open(os.path.join(downloads, standalone.INSTALLER), "rb") as f:
            self.assertEqual(f.read(), b"MZ the owner's")

    def test_expose_puts_the_site_behind_the_proxy_and_off_takes_it_back(self):
        code, said = quiet("--data", self.data, "expose", "dmt3.example.org", "--email", "owner@example.org")
        self.assertEqual(code, 0, said)
        argv = standalone.server_args(self.data)
        # The site on this PC only, its forwarded headers believed from this PC's own address, the address HTTPS.
        self.assertEqual(argv[argv.index("--web-host") + 1], "127.0.0.1")
        self.assertEqual(argv[argv.index("--proxy") + 1], "127.0.0.1")
        self.assertEqual(argv[argv.index("--site-address") + 1], "https://dmt3.example.org/")
        with open(os.path.join(self.data, "Caddyfile"), encoding="utf-8") as f:
            caddy = f.read()
        self.assertIn("dmt3.example.org {", caddy)
        self.assertIn("reverse_proxy 127.0.0.1:4730", caddy)
        self.assertIn("email owner@example.org", caddy)
        self.assertEqual(quiet("--data", self.data, "expose", "--off")[0], 0)
        self.assertNotIn("--proxy", standalone.server_args(self.data))
        # A name no authority signs is refused in one line.
        self.assertEqual(quiet("--data", self.data, "expose", "192.168.0.5")[0], 2)

    def test_the_firewall_opens_each_port_by_a_rule_of_its_own(self):
        commands = standalone.firewall_commands([4725, 4730])
        # Each rule's name taken out first, then added: a second run leaves one rule a port.
        self.assertEqual([c[3] for c in commands], ["delete", "add", "delete", "add"])
        add = commands[1]
        self.assertEqual(add[:4], ["netsh", "advfirewall", "firewall", "add"])
        self.assertIn("name=openDMT3 server (TCP 4725)", add)
        self.assertIn("localport=4725", add)
        self.assertIn("profile=private,domain", add)
        self.assertIn("profile=private,domain,public", standalone.firewall_commands([4725], public=True)[1])
        self.assertEqual([c[3] for c in standalone.firewall_commands([4725], remove=True)], ["delete"])

    def test_the_firewall_elsewhere_prints_the_commands(self):
        if os.name == "nt":
            self.skipTest("Windows runs netsh")
        code, said = quiet("--data", self.data, "firewall")
        self.assertEqual(code, 0)
        self.assertIn("sudo ufw allow 4725/tcp", said)
        self.assertIn("sudo firewall-cmd --permanent --add-port=4730/tcp", said)

    def test_repair_finds_a_changed_file_of_the_package(self):
        package = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, package)
        import hashlib
        with open(os.path.join(package, "opendmt3-server.exe"), "wb") as f:
            f.write(b"MZ as built")
        with open(os.path.join(package, standalone.MANIFEST), "w") as f:
            f.write("%s  opendmt3-server.exe\n%s  _internal/gone.dll\n" % (hashlib.sha256(b"MZ as built").hexdigest(),
                                                                         "0" * 64))
        self.assertEqual(standalone.damaged(package), ["_internal/gone.dll"])
        # The Windows package (PyInstaller's program) came as a zip; the Linux and macOS ones as a .tar.gz.
        with mock.patch.object(standalone, "package_folder", return_value=package), \
                mock.patch.object(standalone.sys, "frozen", True, create=True):
            code, said = quiet("--data", self.data, "repair")
        self.assertEqual(code, 1)
        self.assertIn("unpack the zip of this version again", said)
        with mock.patch.object(standalone, "package_folder", return_value=package):
            code, said = quiet("--data", self.data, "repair")
        self.assertEqual(code, 1)
        self.assertIn("unpack the .tar.gz of this version again", said)

    def test_a_linux_or_macos_package_is_the_folder_its_program_names(self):
        package = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, package)
        program = os.path.join(package, standalone.PROG)
        with mock.patch.dict(os.environ):
            # No variable a package's program sets, no data folder named: this copy of the repository, ./data, and
            # this Python with the module to start the server again.
            os.environ.pop(standalone.PACKAGE_ENV, None)
            os.environ.pop("OPENDMT3_DATA", None)
            self.assertIsNone(standalone.unix_package())
            self.assertFalse(standalone.frozen())
            self.assertEqual(standalone.default_data(), "data")
            self.assertEqual(standalone.self_command()[1:], ["-m", "opendmt3.server.standalone"])
            # The variable naming a folder with no program in it (left over in a terminal): still no package.
            os.environ[standalone.PACKAGE_ENV] = package
            self.assertIsNone(standalone.unix_package())
            self.assertFalse(standalone.frozen())
            self.assertEqual(standalone.default_data(), "data")
            # The folder holding the package's program: the package, its data folder beside the program, and the
            # program to start the server again (it starts the package's Python as it did this time).
            with open(program, "w") as f:
                f.write("#!/bin/sh\n")
            self.assertEqual(standalone.unix_package(), os.path.abspath(package))
            self.assertTrue(standalone.frozen())
            self.assertEqual(standalone.package_folder(), os.path.abspath(package))
            self.assertEqual(standalone.default_data(), os.path.join(os.path.abspath(package), "data"))
            self.assertEqual(standalone.self_command(), [program])
            # A data folder named still wins over the one beside the program.
            os.environ["OPENDMT3_DATA"] = self.data
            self.assertEqual(standalone.default_data(), self.data)

    def test_remove_keeps_the_data_unless_asked(self):
        quiet("--data", self.data, "setup", "--admin", "BOSS", "--password", "pass1234")
        code, said = quiet("--data", self.data, "remove")
        self.assertEqual(code, 0)
        self.assertTrue(os.path.isfile(os.path.join(self.data, "openDMT3.sqlite")))
        # Asked for, with no terminal to ask at and no --yes: nothing goes.
        with mock.patch("sys.stdin", io.StringIO()):
            self.assertEqual(quiet("--data", self.data, "remove", "--delete-data")[0], 1)
        self.assertTrue(os.path.isdir(self.data))
        code, said = quiet("--data", self.data, "remove", "--delete-data", "--yes")
        self.assertEqual(code, 0, said)
        self.assertFalse(os.path.exists(self.data))
        kept = [n for n in os.listdir(os.path.dirname(self.data)) if n.startswith("opendmt3-backup-")]
        self.assertTrue(kept)

    def test_invite_prints_the_address_and_its_code(self):
        quiet("--data", self.data, "setup", "--address", "192.168.0.5")
        code, said = quiet("--data", self.data, "invite")
        self.assertEqual(code, 0)
        self.assertIn("Players open http://192.168.0.5:4730/", said)
        self.assertIn("█", said)


class EdgeTest(unittest.TestCase):
    def test_names_and_addresses(self):
        self.assertEqual(edge.check_name("DMT3.Example.org."), "dmt3.example.org")
        # A public authority signs names only; Caddy's local one signs an address or a single-label name too.
        for bad in ("192.168.0.5", "https://dmt3.example.org", "dmt3.example.org:443", "a_b.example", "dmt3"):
            with self.subTest(name=bad), self.assertRaises(edge.EdgeError):
                edge.check_name(bad)
        self.assertEqual(edge.check_name("192.168.0.5", local_ca=True), "192.168.0.5")
        self.assertEqual(edge.check_name("dmt3", local_ca=True), "dmt3")

    def test_the_authority_choices(self):
        staging = edge.caddyfile("dmt3.example.org", "127.0.0.1:4730", ca="staging")
        self.assertIn("acme_ca %s" % edge.STAGING, staging)
        local = edge.caddyfile("dmt3.lan", "127.0.0.1:4730", local_ca=True)
        self.assertIn("tls internal", local)
        self.assertNotIn("acme_ca", local)
        private = edge.caddyfile("dmt3.test", "server:4730", ca="https://pebble:14000/dir", ca_root="/ca/root.pem")
        self.assertIn("acme_ca_root /ca/root.pem", private)
        with self.assertRaises(edge.EdgeError):
            edge.caddyfile("dmt3.lan", "127.0.0.1:4730", local_ca=True, email="owner@example.org")


class OwnCertificateTest(unittest.TestCase):
    """expose --cert FILE --key FILE: the site over HTTPS with the owner's own certificate (an internal CA's), checked
    first, Caddy serving it as it is (an internal CA made here: the cryptography package)."""

    def setUp(self):
        from tests.server import tls_fixtures as fx
        if not fx.HAVE:
            self.skipTest("needs the cryptography package")
        base = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, base)
        self.data = os.path.join(base, "data")
        self.made = os.path.join(base, "made")
        os.makedirs(self.data)
        os.makedirs(self.made)
        self.fx = fx
        self.ca = fx.authority(self.made)
        self.site = fx.signed(self.made, self.ca, common="dmt3.lan", names=("dmt3.lan", "192.168.0.5"), name="site")

    def test_the_caddyfile_serves_it_as_it_is_and_takes_nothing_else_with_it(self):
        # EXPOSE-01
        text = edge.caddyfile("dmt3.lan", "127.0.0.1:4730", cert="/c/site.crt", key="/c/site.key",
                              admin=(4731, "127.0.0.1:4732"))
        self.assertEqual(text.count("    tls /c/site.crt /c/site.key"), 2)
        self.assertNotIn("tls internal", text)
        self.assertIn("tls \"/my certs/site.crt\"", edge.caddyfile("dmt3.lan", "x:1", cert="/my certs/site.crt",
                                                                  key="/k"))
        # An address takes it (the certificate names the address).
        self.assertIn("192.168.0.5 {", edge.caddyfile("192.168.0.5", "x:1", cert="/c", key="/k"))
        for wrong in ({"cert": "/c"}, {"key": "/k"}, {"cert": "/c", "key": "/k", "local_ca": True},
                      {"cert": "/c", "key": "/k", "ca": "staging"}, {"cert": "/c", "key": "/k", "email": "a@b.c"}):
            with self.subTest(wrong=wrong), self.assertRaises(edge.EdgeError):
                edge.caddyfile("dmt3.lan", "x:1", **wrong)

    def test_the_pair_is_checked_before_caddy_is_given_it(self):
        # EXPOSE-02
        facts = edge.check_site_pair(self.site.cert_file, self.site.key_file, "dmt3.lan")
        self.assertEqual(facts["subject"], "dmt3.lan")
        self.assertEqual(edge.check_site_pair(self.site.cert_file, self.site.key_file, "192.168.0.5")["subject"],
                         "dmt3.lan")
        another = self.fx.signed(self.made, self.ca, common="other", names=("other.lan",), name="other")
        old = self.fx.signed(self.made, self.ca, common="dmt3.lan", names=("dmt3.lan",), days=-1, start=-30,
                             name="old")
        wild = self.fx.signed(self.made, self.ca, common="lan", names=("*.lan",), name="wild")
        cases = (((self.site.cert_file, another.key_file, "dmt3.lan"), "does not match"),
                 ((old.cert_file, old.key_file, "dmt3.lan"), "expired"),
                 ((another.cert_file, another.key_file, "dmt3.lan"), "for other.lan, not dmt3.lan"),
                 ((self.site.cert_file, "/no/such.key", "dmt3.lan"), "cannot be read"))
        for given, words in cases:
            with self.subTest(words=words):
                with self.assertRaises(edge.EdgeError) as refused:
                    edge.check_site_pair(*given)
                self.assertIn(words, str(refused.exception))
        self.assertEqual(edge.check_site_pair(wild.cert_file, wild.key_file, "dmt3.lan")["subject"], "lan")

    def test_expose_keeps_the_pair_in_the_data_folder_and_says_its_facts(self):
        # EXPOSE-03
        code, out = quiet("--data", self.data, "expose", "dmt3.lan", "--cert", self.site.cert_file, "--key",
                          self.site.key_file)
        self.assertEqual(code, 0, out)
        kept = os.path.join(self.data, "certs", "site")
        if os.name != "nt":
            self.assertEqual(os.stat(os.path.join(kept, "site.key")).st_mode & 0o777, 0o600)
        with open(os.path.join(self.data, "Caddyfile"), encoding="utf-8") as f:
            caddy = f.read()
        self.assertIn("    tls %s %s" % (os.path.join(kept, "site.crt"), os.path.join(kept, "site.key")), caddy)
        self.assertIn("The site's certificate: dmt3.lan, valid until ", out)
        # Another's key: refused, nothing kept.
        other = os.path.join(os.path.dirname(self.data), "fresh")
        os.makedirs(other)
        another = self.fx.signed(self.made, self.ca, common="dmt3.lan", names=("dmt3.lan",), name="another")
        code, out = quiet("--data", other, "expose", "dmt3.lan", "--cert", self.site.cert_file, "--key",
                          another.key_file)
        self.assertEqual(code, 2)
        self.assertIn("does not match", out)
        self.assertFalse(os.path.exists(os.path.join(other, "Caddyfile")))


class CommandLineTest(unittest.TestCase):
    """Running the server by its own command line, each case once wrong and kept from coming back: the
    players' address on a new port, the last backup's rights, the firewall step that kept the data, and the address
    after expose --off. A data folder of the test's own; Windows' firewall and its administrator question made up."""

    def setUp(self):
        # The data folder inside a folder of the test's own: a removal keeps its last backup beside it.
        self.base = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.base)
        self.data = os.path.join(self.base, "data")
        os.makedirs(self.data)

    def test_a_new_site_port_moves_the_players_address(self):
        quiet("--data", self.data, "setup", "--address", "192.168.0.5")
        self.assertEqual(standalone.settings(self.data)["site_address"], "http://192.168.0.5:4730/")
        quiet("--data", self.data, "setup", "--web-port", "8080")
        self.assertEqual(standalone.settings(self.data)["site_address"], "http://192.168.0.5:8080/")
        # The run, the invite and its QR code all say the new one.
        argv = standalone.server_args(self.data)
        self.assertEqual(argv[argv.index("--site-address") + 1], "http://192.168.0.5:8080/")
        self.assertIn("Players open http://192.168.0.5:8080/", quiet("--data", self.data, "invite")[1])

    def test_the_last_backup_kept_on_removal_is_its_owners_alone(self):
        quiet("--data", self.data, "setup", "--admin", "BOSS", "--password", "pass1234")
        with mock.patch.object(standalone, "on_windows", return_value=False):
            self.assertEqual(quiet("--data", self.data, "remove", "--delete-data", "--yes")[0], 0)
        kept = [n for n in os.listdir(self.base) if n.startswith("opendmt3-backup-")]
        self.assertEqual(len(kept), 1)
        if os.name != "nt":
            self.assertEqual(os.stat(os.path.join(self.base, kept[0])).st_mode & 0o777, 0o600)

    def test_on_windows_the_data_goes_even_when_the_firewall_question_is_answered_no(self):
        quiet("--data", self.data, "setup", "--admin", "BOSS", "--password", "pass1234", "--game-port", "5725")
        asked = []
        with mock.patch.object(standalone, "on_windows", return_value=True), \
                mock.patch.object(standalone, "is_admin", return_value=False), \
                mock.patch.object(standalone, "firewall_rules", return_value=[5725]), \
                mock.patch.object(standalone, "elevated", side_effect=lambda argv: asked.append(argv)):
            code, said = quiet("--data", self.data, "remove", "--delete-data", "--yes")
        # Windows was asked (the rule is there), answered no: the data went all the same, and what stays is said.
        self.assertEqual(code, 0, said)
        self.assertEqual(len(asked), 1)
        # The rules of the ports the data folder kept, named for the program asked as an administrator.
        self.assertIn("5725", " ".join(asked[0]))
        self.assertFalse(os.path.exists(self.data))
        self.assertIn("firewall --remove", said)
        # No rule there: Windows is not asked at all.
        os.makedirs(self.data)
        with mock.patch.object(standalone, "on_windows", return_value=True), \
                mock.patch.object(standalone, "is_admin", return_value=False), \
                mock.patch.object(standalone, "firewall_rules", return_value=[]), \
                mock.patch.object(standalone, "elevated", side_effect=lambda argv: asked.append(argv)):
            self.assertEqual(quiet("--data", self.data, "remove")[0], 0)
        self.assertEqual(len(asked), 1)

    def test_expose_off_gives_back_the_address_setup_kept(self):
        quiet("--data", self.data, "setup", "--address", "192.168.0.5")
        quiet("--data", self.data, "expose", "dmt3.example.org")
        self.assertEqual(standalone.settings(self.data)["site_address"], "https://dmt3.example.org/")
        quiet("--data", self.data, "expose", "--off")
        self.assertEqual(standalone.settings(self.data)["site_address"], "http://192.168.0.5:4730/")

    def test_an_address_as_the_sites_name_is_its_certificates_too(self):
        # A client sends no name for an address, so Caddy is told which certificate to give then (default_sni).
        text = edge.caddyfile("192.168.0.5", "127.0.0.1:4730", local_ca=True)
        self.assertIn("default_sni 192.168.0.5", text)
        self.assertIn("192.168.0.5 {", text)
        self.assertIn("tls internal", text)
        # A name: the client sends it, and nothing more is needed.
        self.assertNotIn("default_sni", edge.caddyfile("dmt3.lan", "127.0.0.1:4730", local_ca=True))

    def test_the_banner_names_only_addresses_that_open_where_it_is_read(self):
        from opendmt3.server import __main__ as server_cli
        args = server_cli.parser().parse_args(["--host", "0.0.0.0", "--web-host", "127.0.0.1", "--proxy", "127.0.0.1",
                                               "--site-address", "https://dmt3.example.org/"])
        # In a container behind Caddy, this PC's 127.0.0.1 is not the container's: no such line, the site's name only.
        with mock.patch.object(server_cli.sources, "in_container", return_value=True):
            rows = dict(server_cli.banner_rows(args, 4725))
        self.assertEqual(rows.get("Players"), "https://dmt3.example.org/")
        self.assertNotIn("This PC", rows)
        # On the PC itself (the server's own program behind Caddy there): the site's own port opens on this PC.
        with mock.patch.object(server_cli.sources, "in_container", return_value=False):
            rows = dict(server_cli.banner_rows(args, 4725))
        self.assertEqual(rows["This PC"], "http://127.0.0.1:4730/")
        self.assertEqual(rows["Game"], "TCP 4725")


class AdminSiteTest(unittest.TestCase):
    """The admin pages as a site of their own (docs/admin.md), in the server's own program: its port and who may open
    it kept for the run, the firewall left closed for it unless the owner opens it to the network (then Windows'
    question, as for the rest), and the owner's account made in the terminal on a PC without a screen."""

    def setUp(self):
        self.base = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.base)
        self.data = os.path.join(self.base, "data")
        os.makedirs(self.data)

    def test_the_admin_sites_port_and_reach_are_kept_for_the_run(self):
        # The server's own defaults (4731, this PC alone) need no argument.
        argv = standalone.server_args(self.data)
        self.assertNotIn("--admin-port", argv)
        self.assertNotIn("--admin-host", argv)
        quiet("--data", self.data, "setup", "--admin-port", "8731", "--admin-host", "0.0.0.0")
        argv = standalone.server_args(self.data)
        self.assertEqual(argv[argv.index("--admin-port") + 1], "8731")
        self.assertEqual(argv[argv.index("--admin-host") + 1], "0.0.0.0")
        # Back to this PC alone: nothing kept.
        quiet("--data", self.data, "setup", "--admin-host", "127.0.0.1")
        self.assertNotIn("--admin-host", standalone.server_args(self.data))

    def test_the_firewall_leaves_the_admin_port_closed_unless_it_is_opened(self):
        self.assertEqual(standalone.firewall_ports(self.data), [4725, 4730])
        quiet("--data", self.data, "setup", "--admin-host", "0.0.0.0")
        self.assertEqual(standalone.firewall_ports(self.data), [4725, 4730, 4731])
        code, said = quiet("--data", self.data, "firewall")
        if os.name != "nt":
            self.assertIn("sudo ufw allow 4731/tcp", said)

    def test_opening_the_admin_pages_on_windows_asks_for_their_rule(self):
        asked = []
        with mock.patch.object(standalone, "on_windows", return_value=True), \
                mock.patch.object(standalone, "is_admin", return_value=False), \
                mock.patch.object(standalone, "firewall_rules", return_value=[]), \
                mock.patch.object(standalone, "elevated", side_effect=lambda argv: asked.append(argv)):
            code, said = quiet("--data", self.data, "setup", "--admin-host", "0.0.0.0")
        # Windows was asked for the admin port's rule alone; answered no, what stays is said, the setting kept.
        self.assertEqual(code, 0, said)
        self.assertEqual(len(asked), 1)
        self.assertEqual(asked[0][asked[0].index("--ports") + 1], "4731")
        self.assertIn("firewall", said)
        self.assertIn("4731", said)
        self.assertEqual(standalone.settings(self.data)["admin_host"], "0.0.0.0")
        # Closed again: its rule, when there is one, taken out the same way.
        with mock.patch.object(standalone, "on_windows", return_value=True), \
                mock.patch.object(standalone, "is_admin", return_value=False), \
                mock.patch.object(standalone, "firewall_rules", return_value=[4731]), \
                mock.patch.object(standalone, "elevated", side_effect=lambda argv: asked.append(argv) or 0):
            quiet("--data", self.data, "setup", "--admin-host", "127.0.0.1")
        self.assertIn("--remove", asked[-1])

    def test_the_owners_account_is_made_in_the_terminal_when_there_is_none(self):
        # At a terminal: asked for the ID and the password (empty: made and printed), then made here.
        with mock.patch.object(standalone, "at_terminal", return_value=True), \
                mock.patch("builtins.input", return_value="nova"), \
                mock.patch.object(standalone.getpass, "getpass", return_value=""):
            code, said = quiet("--data", self.data, "setup")
        self.assertEqual(code, 0, said)
        self.assertIn("made NOVA", said)
        self.assertFalse(standalone.first_account_needed(self.data))
        # No terminal (a script): never asked; the way to make it is said, with the admin pages' address.
        other = os.path.join(self.base, "other")
        with mock.patch.object(standalone, "at_terminal", return_value=False):
            code, said = quiet("--data", other, "setup")
        self.assertIn("setup --admin ID", said)
        self.assertIn("http://127.0.0.1:4731/", said)


@contextlib.contextmanager
def on_windows(rules, asked, answer=None):
    """Windows made up for a test: not an administrator, its firewall holding the rules of `rules`, and its
    administrator question answered by `answer` (None: no), each question kept in `asked`."""
    with mock.patch.object(standalone, "on_windows", return_value=True), \
            mock.patch.object(standalone, "is_admin", return_value=False), \
            mock.patch.object(standalone, "firewall_rules", side_effect=lambda ports: [p for p in ports if p in rules]), \
            mock.patch.object(standalone, "elevated", side_effect=lambda argv: asked.append(argv) or answer):
        yield


class AdminPublicTest(unittest.TestCase):
    """opendmt3-server expose NAME --admin-public, for the Caddy beside the server (the Windows package, the one-line
    install, Python): the admin pages at https://NAME:4731/ through it, in ./dmt3's words, the admin listener behind
    it on this PC alone at the next port, Windows' firewall following; without it nothing of the admin site is behind
    Caddy. Then the admin listener where the other commands look for it (the run's ports, the first start, the
    banner, status, repair). A data folder of the test's own; Windows' firewall and its question made up."""

    def setUp(self):
        self.base = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.base)
        self.data = os.path.join(self.base, "data")
        os.makedirs(self.data)
        # Not Windows unless a test makes Windows up (on_windows()): on a Windows PC these commands would otherwise
        # ask its firewall (netsh) and change its rules.
        windows = mock.patch.object(standalone, "on_windows", return_value=False)
        windows.start()
        self.addCleanup(windows.stop)

    def caddyfile(self):
        with open(os.path.join(self.data, "Caddyfile"), encoding="utf-8") as f:
            return f.read()

    def test_expose_admin_public_puts_the_admin_pages_behind_the_caddy_beside_it(self):
        code, said = quiet("--data", self.data, "expose", "dmt3.example.org", "--admin-public")
        self.assertEqual(code, 0, said)
        caddy = self.caddyfile()
        # The same name on the admin port, Caddy's HTTPS there, in front of the admin listener at the next port.
        self.assertIn("dmt3.example.org:4731 {", caddy)
        self.assertIn("reverse_proxy 127.0.0.1:4732", caddy)
        # ./dmt3's words: where they are, and the router's forward for them.
        self.assertIn("The admin pages: https://dmt3.example.org:4731/ (through Caddy).", said)
        self.assertIn("TCP 4731 (the admin pages, HTTPS)", said)
        # The run: the admin listener on this PC alone behind Caddy, which it believes, as the site does.
        argv = standalone.server_args(self.data)
        self.assertEqual(argv[argv.index("--admin-port") + 1], "4732")
        self.assertEqual(argv[argv.index("--admin-host") + 1], "127.0.0.1")
        self.assertEqual(argv[argv.index("--proxy") + 1], "127.0.0.1")
        # The firewall opens Caddy's admin port, never the listener's behind it.
        self.assertEqual(standalone.firewall_ports(self.data), [4725, 80, 443, 4731])
        # Exposed again without it: nothing of the admin site behind Caddy, the admin pages on this PC again.
        code, said = quiet("--data", self.data, "expose", "dmt3.example.org")
        self.assertEqual(code, 0, said)
        self.assertNotIn(":4731 {", self.caddyfile())
        self.assertIn("The admin pages: http://127.0.0.1:4731/ (this PC only).", said)
        self.assertNotIn("TCP 4731", said)
        # Caddy first then, so it lets go of the admin port the admin listener takes back at the restart.
        self.assertLess(said.index("so it lets go of port 4731"), said.index("Restart the server"))
        self.assertNotIn("--admin-port", standalone.server_args(self.data))
        self.assertEqual(standalone.firewall_ports(self.data), [4725, 80, 443])
        # --off after it: neither, Caddy stopped first for the same reason.
        quiet("--data", self.data, "expose", "dmt3.example.org", "--admin-public")
        code, said = quiet("--data", self.data, "expose", "--off")
        self.assertEqual(code, 0, said)
        self.assertIn("stop Caddy (it has port 4731), then restart the server", said)
        self.assertNotIn("--admin-port", standalone.server_args(self.data))
        self.assertEqual(standalone.firewall_ports(self.data), [4725, 4730])

    def test_an_address_with_caddys_own_authority_gives_the_admin_pages_its_certificate(self):
        code, said = quiet("--data", self.data, "expose", "192.168.0.5", "--local-ca", "--admin-public")
        self.assertEqual(code, 0, said)
        caddy = self.caddyfile()
        # No name in the handshake to an address: the address's certificate for both sites.
        self.assertIn("default_sni 192.168.0.5", caddy)
        self.assertIn("192.168.0.5:4731 {", caddy)
        self.assertEqual(caddy.count("tls internal"), 2)
        self.assertIn("The admin pages: https://192.168.0.5:4731/ (through Caddy).", said)

    def test_ports_moved_behind_caddy_move_caddys_settings_and_never_two_parts_share_one(self):
        quiet("--data", self.data, "expose", "dmt3.example.org", "--email", "owner@example.org", "--admin-public")
        # A new admin port: Caddy's admin site and the listener behind it go with it, the rest as expose wrote it.
        code, said = quiet("--data", self.data, "setup", "--admin-port", "8731")
        self.assertEqual(code, 0, said)
        caddy = self.caddyfile()
        self.assertIn("dmt3.example.org:8731 {", caddy)
        self.assertIn("reverse_proxy 127.0.0.1:8732", caddy)
        self.assertIn("email owner@example.org", caddy)
        argv = standalone.server_args(self.data)
        self.assertEqual(argv[argv.index("--admin-port") + 1], "8732")
        # A new site port: Caddy reaches the site there.
        quiet("--data", self.data, "setup", "--web-port", "8080")
        self.assertIn("reverse_proxy 127.0.0.1:8080", self.caddyfile())
        # The site's port on the admin listener's behind Caddy: refused, nothing changed.
        code, said = quiet("--data", self.data, "setup", "--web-port", "8732")
        self.assertEqual(code, 2, said)
        self.assertIn("each part needs a port of its own", said)
        self.assertEqual(standalone.settings(self.data)["web_port"], 8080)
        # Nor the game's on the site's, exposed or not.
        quiet("--data", self.data, "expose", "--off")
        self.assertEqual(quiet("--data", self.data, "setup", "--game-port", "8080")[0], 2)
        self.assertEqual(standalone.settings(self.data)["game_port"], 4725)
        # Nor --admin-public where the port after the admin port is another part's.
        quiet("--data", self.data, "setup", "--web-port", "8732")
        code, said = quiet("--data", self.data, "expose", "dmt3.example.org", "--admin-public")
        self.assertEqual(code, 2, said)
        self.assertIn("each part needs a port of its own", said)
        self.assertFalse(standalone.settings(self.data)["proxy"])

    def test_on_windows_the_admin_ports_rule_follows_expose_admin_public(self):
        asked = []
        with on_windows([], asked):
            code, said = quiet("--data", self.data, "expose", "dmt3.example.org", "--admin-public")
        # Windows was asked for Caddy's admin port alone; answered no, what stays is said, the exposure kept.
        self.assertEqual(code, 0, said)
        self.assertEqual(len(asked), 1)
        self.assertEqual(asked[0][asked[0].index("--ports") + 1], "4731")
        self.assertIn("Windows' firewall does not open TCP 4731", said)
        self.assertTrue(standalone.settings(self.data)["admin_public"])
        # Without it again: the rule, which is there, taken out.
        with on_windows([4731], asked, answer=0):
            quiet("--data", self.data, "expose", "dmt3.example.org")
        self.assertEqual(len(asked), 2)
        self.assertIn("--remove", asked[-1])
        # Opened to the network first, then behind Caddy: the same port reached either way, nothing asked again;
        # and closed to the network while behind Caddy, Caddy keeps its rule.
        with on_windows([], asked, answer=0):
            quiet("--data", self.data, "setup", "--admin-host", "0.0.0.0")
        with on_windows([4731], asked, answer=0):
            quiet("--data", self.data, "expose", "dmt3.example.org", "--admin-public")
            quiet("--data", self.data, "setup", "--admin-host", "127.0.0.1")
        self.assertEqual(len(asked), 3)
        # --off: neither opened nor behind Caddy, its rule taken out.
        with on_windows([4731], asked, answer=0):
            quiet("--data", self.data, "expose", "--off")
        self.assertEqual(len(asked), 4)
        self.assertIn("--remove", asked[-1])

    def test_the_admin_listener_is_where_the_other_commands_look(self):
        # The first-run page's address on this PC: the admin port, or the one behind Caddy, or the environment's when
        # this folder keeps none (the server's own default comes from there too).
        self.assertEqual(standalone.admin_here(self.data), "http://127.0.0.1:4731/")
        with mock.patch.dict(os.environ, {"OPENDMT3_ADMIN_PORT": "5731"}):
            self.assertEqual(standalone.admin_here(self.data), "http://127.0.0.1:5731/")
        quiet("--data", self.data, "expose", "dmt3.example.org", "--admin-public")
        self.assertEqual(standalone.admin_here(self.data), "http://127.0.0.1:4732/")
        # The run will not start onto a port another program holds: the admin listener's among them.
        taken = mock.patch.object(standalone, "port_free", side_effect=lambda port, host="0.0.0.0": port != 4732)
        with taken:
            code, said = quiet("--data", self.data, "run", "--no-browser")
        self.assertEqual(code, 2, said)
        self.assertIn("port 4732 is taken by another program", said)
        self.assertIn("--admin-port", said)
        # repair looks at it too.
        with taken:
            code, said = quiet("--data", self.data, "repair")
        self.assertIn("port 4732 is taken by another program", said)
        # The banner start prints, as the server's own: the admin pages' row, and the first start's page there.
        out = io.StringIO()
        with contextlib.redirect_stdout(out), \
                mock.patch.object(standalone.server_cli.sources, "in_container", return_value=False):
            standalone.show_banner(self.data)
        self.assertIn("Admin     http://127.0.0.1:4732/", out.getvalue())
        self.assertIn("First start: open http://127.0.0.1:4732/ on this PC", out.getvalue())
        # status says where the admin pages are, in ./dmt3's words.
        standalone.write_json(os.path.join(self.data, standalone.RUNNING), {"pid": os.getpid(), "game_port": 4725,
                                                                            "web_port": 4730})
        with mock.patch.object(standalone, "health", return_value={"ok": True, "version": "0"}):
            code, said = quiet("--data", self.data, "status")
        self.assertIn("The admin pages: https://dmt3.example.org:4731/ (through Caddy).", said)


class CommandLineEdgesTest(unittest.TestCase):
    """More of the server's own program, each case once wrong and kept from coming back:
    --admin-port 0, the owner's account typed at the terminal, a restart onto a port another program
    holds, and the banner under Wine. A data folder of the test's own; Windows and its firewall made up."""

    def setUp(self):
        self.base = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.base)
        self.data = os.path.join(self.base, "data")
        os.makedirs(self.data)

    def test_admin_port_0_turns_the_admin_pages_off(self):
        code, said = quiet("--data", self.data, "setup", "--admin-port", "0")
        self.assertEqual(code, 0, said)
        self.assertIn("the admin pages: off", said)
        # Kept, and given to the run: the server has none of them then.
        self.assertEqual(standalone.settings(self.data)["admin_port"], 0)
        argv = standalone.server_args(self.data)
        self.assertEqual(argv[argv.index("--admin-port") + 1], "0")
        self.assertIsNone(standalone.admin_here(self.data))
        self.assertIn("off", standalone.admin_line(self.data))
        # Opened to the network while off: no rule for a port that is not there.
        quiet("--data", self.data, "setup", "--admin-host", "0.0.0.0")
        self.assertEqual(standalone.firewall_ports(self.data), [4725, 4730])
        # Behind Caddy they would need to be on.
        code, said = quiet("--data", self.data, "expose", "dmt3.example.org", "--admin-public")
        self.assertEqual(code, 2, said)
        self.assertIn("setup --admin-port", said)
        # On again at the usual port: nothing kept for it.
        quiet("--data", self.data, "setup", "--admin-port", "4731")
        self.assertNotIn("--admin-port", standalone.server_args(self.data))
        self.assertEqual(standalone.admin_here(self.data), "http://127.0.0.1:4731/")

    def test_the_owners_account_at_the_terminal_is_asked_again_until_the_server_takes_it(self):
        # An ID the game cannot type, then one it can; a password too short, two that differ, then one typed twice.
        secrets = iter(["abc", "abcdef12", "abcdef13", "abcdef12", "abcdef12"])
        with mock.patch.object(standalone, "at_terminal", return_value=True), \
                mock.patch("builtins.input", side_effect=["no va", "nova"]), \
                mock.patch.object(standalone.getpass, "getpass", side_effect=lambda prompt="": next(secrets)):
            code, said = quiet("--data", self.data, "setup")
        self.assertEqual(code, 0, said)
        self.assertIn("made NOVA", said)
        # Each refusal said in the server's own words, then asked again.
        self.assertIn("an ID is 1 to 8 letters or digits", said)
        self.assertIn("a password is 6 to 16 letters or digits", said)
        self.assertIn("the two passwords differ", said)
        self.assertFalse(standalone.first_account_needed(self.data))
        # The questions left with the input's end (Ctrl+D, as the one-line install's terminal may): no account, no
        # error, and the way to make one said as from a script.
        other = os.path.join(self.base, "left")
        with mock.patch.object(standalone, "at_terminal", return_value=True), \
                mock.patch("builtins.input", side_effect=EOFError):
            code, said = quiet("--data", other, "setup")
        self.assertEqual(code, 0, said)
        self.assertTrue(standalone.first_account_needed(other))
        self.assertIn("setup --admin ID", said)

    def test_restart_says_a_port_another_program_holds_and_leaves_the_server_running(self):
        # The running server (this test's own process stands in for it) has the game's port, the site's and the admin
        # listener behind Caddy at 4732; expose --off moved the admin listener back to 4731, which Caddy still has.
        record = {"pid": os.getpid(), "game_port": 4725, "web_port": 4730, "admin_port": 4732, "started": 1}
        standalone.write_json(os.path.join(self.data, standalone.RUNNING), record)
        with mock.patch.object(standalone, "port_free", side_effect=lambda port, host="0.0.0.0": port != 4731):
            code, said = quiet("--data", self.data, "restart")
        self.assertEqual(code, 2, said)
        self.assertIn("port 4731 is taken by another program", said)
        # The running server was never asked: it runs on as it was.
        self.assertFalse(os.path.exists(os.path.join(self.data, standalone.RESTART)))
        # The ports the running server has itself are never another program's: the restart is asked.
        record["admin_port"] = 4731
        standalone.write_json(os.path.join(self.data, standalone.RUNNING), record)
        with mock.patch.object(standalone, "port_free", return_value=False), \
                mock.patch.object(standalone, "STOP_SECONDS", -31):
            quiet("--data", self.data, "restart")
        self.assertTrue(os.path.exists(os.path.join(self.data, standalone.RESTART)))

    def test_a_run_keeps_the_admin_listeners_port_in_its_record(self):
        # What restart reads back: the admin listener's port as the run has it (behind Caddy, the next one).
        quiet("--data", self.data, "expose", "dmt3.example.org", "--admin-public")
        self.assertEqual(standalone.run_record(self.data, background=True)["admin_port"], 4732)

    def test_on_windows_no_file_is_a_containers_mark(self):
        from opendmt3.server.services import sources
        # Wine hands a path from the root to the Linux files it runs on, so the container Wine runs in showed its
        # /.dockerenv to the Windows package and its banner left out the admin pages' row. A Windows server is never
        # in a Linux container.
        with mock.patch.object(sources.os.path, "exists", return_value=True):
            # On Linux the mark is a container's (the test may itself run on Windows: Linux made up).
            with mock.patch.object(sources.os, "name", "posix"):
                self.assertTrue(sources.in_container())
            with mock.patch.object(sources.os, "name", "nt"):
                self.assertFalse(sources.in_container())
        # Said by the environment, it counts anywhere.
        with mock.patch.object(sources.os, "name", "nt"), mock.patch.dict(os.environ, {"OPENDMT3_IN_CONTAINER": "1"}):
            self.assertTrue(sources.in_container())


class FirstWordsTest(unittest.TestCase):
    """The server's words at a first install: a password the owner typed
    was printed back, and the commands were named by a name that no PATH found (the one-line install's ~/.local/bin,
    a package run by hand). A data folder of the test's own; PATH's answer made up."""

    def setUp(self):
        self.base = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.base)
        self.data = os.path.join(self.base, "data")
        os.makedirs(self.data)
        # Neither the install's command nor a package's, whatever the test's own environment has.
        cleared = mock.patch.dict(os.environ)
        cleared.start()
        self.addCleanup(cleared.stop)
        for name in (standalone.COMMAND_ENV, standalone.PACKAGE_ENV):
            os.environ.pop(name, None)

    def command(self, folder):
        """A command file named as the server's, in `folder` (made): its whole path."""
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, standalone.PROG)
        with open(path, "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\n")
        return path

    def test_setup_names_the_song_lists_step_only_until_a_list_is_read(self):
        # A new data folder: the step named. Then a list read into the data folder, as catalog PATH leaves one from an
        # archive or a saved list (no folder kept): a later setup (the players' address) names it no more.
        code, said = quiet("--data", self.data, "setup", "--address", "http://dmt.example:4730/")
        self.assertEqual(code, 0, said)
        self.assertIn("The song list: opendmt3-server catalog PATH reads it", said)
        with open(os.path.join(self.data, "catalog.json"), "w", encoding="utf-8") as f:
            json.dump({"songs": [{"number": 1, "title": "Made-up Song"}]}, f)
        code, said = quiet("--data", self.data, "setup", "--address", "http://dmt.example:4730/")
        self.assertEqual(code, 0, said)
        self.assertNotIn("The song list:", said)
        self.assertIn("the players' address: http://dmt.example:4730/", said)

    def test_a_password_typed_or_given_is_never_printed_back_only_one_made(self):
        # Typed twice at the terminal: the account said, the password not.
        with mock.patch.object(standalone, "at_terminal", return_value=True), \
                mock.patch("builtins.input", return_value="nova"), \
                mock.patch.object(standalone.getpass, "getpass", return_value="pass1234"):
            code, said = quiet("--data", self.data, "setup")
        self.assertEqual(code, 0, said)
        self.assertIn("made NOVA, DJ name NOVA, admin pages\n", said)
        self.assertNotIn("pass1234", said)
        # Given on the command line: the same.
        other = os.path.join(self.base, "other")
        code, said = quiet("--data", other, "setup", "--admin", "BOSS", "--password", "boss5678")
        self.assertEqual(code, 0, said)
        self.assertIn("made BOSS, DJ name BOSS, admin pages\n", said)
        self.assertNotIn("boss5678", said)
        # Made here: printed, as the only time anyone sees it.
        code, said = quiet("--data", other, "add-player", "HANA")
        self.assertEqual(code, 0, said)
        self.assertRegex(said, r"made HANA, DJ name HANA, password [0-9a-f]{8}\n")

    def test_the_commands_in_the_servers_words_are_named_as_the_person_can_type_them(self):
        # No install's command and no package (Windows' packages, Python): by the name.
        self.assertEqual(standalone.typed(), "opendmt3-server")
        # The one-line install's command, its folder on no PATH: its whole path, in every line that names it.
        own = self.command(os.path.join(self.base, "home", "bin"))
        os.environ[standalone.COMMAND_ENV] = own
        with mock.patch.object(standalone.shutil, "which", return_value=None):
            self.assertEqual(standalone.typed(), own)
            code, said = quiet("--data", self.data, "status")
        self.assertIn("The server is not running (data in %s). %s start starts it." % (self.data, own), said)
        # Its folder on PATH: by the name. Another command of that name first on PATH: the whole path again.
        with mock.patch.object(standalone.shutil, "which", return_value=own):
            self.assertEqual(standalone.typed(), "opendmt3-server")
        another = self.command(os.path.join(self.base, "elsewhere"))
        with mock.patch.object(standalone.shutil, "which", return_value=another):
            self.assertEqual(standalone.typed(), own)
        # A variable left naming no file counts for nothing.
        os.environ[standalone.COMMAND_ENV] = os.path.join(self.base, "gone", standalone.PROG)
        self.assertEqual(standalone.typed(), "opendmt3-server")
        del os.environ[standalone.COMMAND_ENV]
        # A Linux or macOS package run by hand: its own program, ./ in its folder, the whole path elsewhere.
        package = os.path.join(self.base, "opendmt3-server-0.0.0-linux-x64")
        program = self.command(package)
        os.environ[standalone.PACKAGE_ENV] = package
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        with mock.patch.object(standalone.shutil, "which", return_value=None):
            os.chdir(package)
            self.assertEqual(standalone.typed(), "./opendmt3-server")
            os.chdir(self.base)
            self.assertEqual(standalone.typed(), program)
        os.chdir(here)

    @unittest.skipIf(os.name == "nt", "a POSIX shell's quoting")
    def test_a_whole_path_with_a_space_is_quoted_for_the_shell(self):
        own = self.command(os.path.join(self.base, "my home", "bin"))
        os.environ[standalone.COMMAND_ENV] = own
        with mock.patch.object(standalone.shutil, "which", return_value=None):
            self.assertEqual(standalone.typed(), "'%s'" % own)


class KoreanFirstWordsTest(unittest.TestCase):
    """The server's first-run lines on a system shown in Korean (core/language.py made to say so, as on any system the
    tests run on): setup's questions and refusals, the account made, status, the banner's names in a straight box; and
    every English the server asks for (tr) has its Korean, with its values in the same order."""

    def setUp(self):
        from opendmt3.core import language
        self.base = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.base)
        self.data = os.path.join(self.base, "data")
        os.makedirs(self.data)
        korean = mock.patch.object(language, "terminal", lambda environ=None, platform=None: "ko")
        korean.start()
        self.addCleanup(korean.stop)
        # Neither the install's command nor a package's: the command by its name.
        cleared = mock.patch.dict(os.environ)
        cleared.start()
        self.addCleanup(cleared.stop)
        for name in (standalone.COMMAND_ENV, standalone.PACKAGE_ENV):
            os.environ.pop(name, None)

    def test_setup_asks_for_the_owners_account_and_says_what_it_did_in_korean(self):
        # A password too short, then one typed twice.
        secrets = iter(["abc", "pass1234", "pass1234"])
        with mock.patch.object(standalone, "at_terminal", return_value=True), \
                mock.patch("builtins.input", return_value="nova") as asked, \
                mock.patch.object(standalone.getpass, "getpass", side_effect=lambda prompt="": next(secrets)) as typed:
            code, said = quiet("--data", self.data, "setup")
        self.assertEqual(code, 0, said)
        self.assertIn("운영자 계정을 만듭니다. 관리 페이지를 쓸 수 있습니다(Enter를 누르면 대괄호 안의 값을 씁니다):", said)
        self.assertEqual(asked.call_args[0][0], "  ID [BOSS]: ")
        self.assertEqual(typed.call_args_list[0][0][0], "  비밀번호(영문자와 숫자 6~16자, 비워 두면 만들어 줍니다): ")
        self.assertEqual(typed.call_args_list[2][0][0], "  비밀번호 한 번 더: ")
        # The rule's refusal as the site says it.
        self.assertIn("  비밀번호는 영문자와 숫자로 6~16자입니다.\n", said)
        self.assertIn("NOVA 계정을 만들었습니다: DJ 이름 NOVA, 관리 페이지\n", said)
        self.assertIn("곡 목록: opendmt3-server catalog PATH로 클라이언트 데이터(폴더나 압축 파일)에서 읽습니다.", said)
        self.assertNotIn("password", said)

    def test_status_of_a_stopped_server_and_a_made_password_in_korean(self):
        code, said = quiet("--data", self.data, "status")
        self.assertEqual(code, 3)
        self.assertIn("서버가 실행 중이 아닙니다(데이터: %s). 시작: opendmt3-server start" % self.data, said)
        code, said = quiet("--data", self.data, "add-player", "HANA")
        self.assertRegex(said, r"HANA 계정을 만들었습니다: DJ 이름 HANA, 비밀번호 [0-9a-f]{8}\n")

    def test_the_banners_korean_names_keep_its_box_straight(self):
        from opendmt3.server import banner
        rows = banner.rows("http://192.168.0.5:4730/", "http://127.0.0.1:4730/", 4725, admin="http://127.0.0.1:4731/")
        self.assertEqual([label for label, _ in rows], ["플레이어", "이 PC", "관리", "게임"])
        box = [line for line in banner.text("0.0.0", rows).splitlines() if line.startswith(("  +", "  |"))]
        # Each line of the box as wide on the screen (a Hangul letter takes two columns): its edge in one column.
        self.assertEqual(len({banner.columns(line) for line in box}), 1)

    def test_every_english_the_server_asks_for_has_its_korean(self):
        import ast
        import re
        from opendmt3.server import terminal_words
        asked = []
        # The sign-in command's file too (opendmt3-server sign-in): its lines are the server's command's.
        for name in ("standalone.py", "__main__.py", "banner.py", "signin_cli.py"):
            with open(os.path.join(os.path.dirname(standalone.__file__), name), encoding="utf-8") as f:
                tree = ast.parse(f.read())
            # Each tr("...") of the file: its English as the code writes it (pieces side by side joined).
            asked += [node.args[0].value for node in ast.walk(tree) if isinstance(node, ast.Call)
                      and getattr(node.func, "id", None) == "tr" and node.args
                      and isinstance(node.args[0], ast.Constant)]
        self.assertGreater(len(asked), 40)
        for english in asked:
            self.assertIn(english, terminal_words.KO)
            # The same values in the same order: a format filled by the code's own values.
            self.assertEqual(re.findall(r"%[sd]", english), re.findall(r"%[sd]", terminal_words.KO[english]), english)
        # No Korean for an English nothing asks for any more (a line changed in the code and not in the table).
        self.assertEqual(sorted(set(terminal_words.KO) - set(asked)), [])

    def test_no_line_of_the_servers_commands_is_said_without_asking_for_its_korean(self):
        import ast
        # What is the same in every language: a value alone, a command to type, a listing's columns.
        alike = {"  %s", "%s: %s", "  %d. %s", "  sudo ufw %s %d/tcp",
                 "  sudo firewall-cmd --permanent --%s-port=%d/tcp", "  sudo firewall-cmd --reload",
                 "%s  %-7s  %8d bytes",
                 # The database's try of the copy, table by table, and the trusted authorities' list: their words
                 # are the site's in the terminal's language, the columns the same in both.
                 "  %-24s %10s %10s", "%s  %s", "  %s  %s", "%s  %s, %s, %s (%s)",
                 # The sign-in command's: a provider's refusal by its own words, its fields, the people a name finds,
                 # its variables, the invitations and a player's ways in.
                 "%s: %s (%s)", "  %-34s %-40s %s", "%s  %s  %s", "%s=%s", "%s  %-10s %-8s %s",
                 "  %d  %-12s %-24s %s",
                 # The cache's checks: their marks and columns, the sheet's own words in them.
                 "  --    %s: %s", "  ok    %s%s", "  FAIL  %s", "        %s: %s"}

        def written(node):
            """The texts written in place in what a line says: a literal, a format's, either side of a choice;
            never one inside tr(...), which asks for its Korean."""
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                return [node.value]
            if isinstance(node, ast.BinOp):
                return written(node.left)
            if isinstance(node, ast.IfExp):
                return written(node.body) + written(node.orelse)
            return []

        def items(node):
            """What a list of lines holds: a list's elements, a comprehension's element, either side of an `or`, a
            `+` or a choice."""
            if isinstance(node, ast.List):
                return list(node.elts)
            if isinstance(node, ast.ListComp):
                return [node.elt]
            if isinstance(node, ast.BoolOp):
                return [item for value in node.values for item in items(value)]
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
                return items(node.left) + items(node.right)
            if isinstance(node, ast.IfExp):
                return items(node.body) + items(node.orelse)
            return []

        def lines_built(node):
            """The sign-in command's own way to say lines: the list its _say(args, answer, lines) is handed, those
            it appends to or makes as `lines`, and the words of a refusal it raises (said after "refused: ")."""
            if isinstance(node, (ast.Assign, ast.AugAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                return items(node.value) if any(getattr(t, "id", None) == "lines" for t in targets) else []
            if not isinstance(node, ast.Call) or not node.args:
                return []
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if name == "_say" and len(node.args) == 3:
                return items(node.args[2])
            if name == "append" and getattr(node.func.value, "id", None) == "lines":
                return [node.args[0]]
            return [node.args[0]] if name in ("ValueError", "NotFound") else []

        bare = []
        for name in ("standalone.py", "__main__.py", "signin_cli.py"):
            with open(os.path.join(os.path.dirname(standalone.__file__), name), encoding="utf-8") as f:
                tree = ast.parse(f.read())
            # Each line said (say, print), asked (input) or refused (Refused) with its words written there.
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and getattr(node.func, "id", None) in ("say", "print", "input",
                                                                                    "Refused") and node.args:
                    bare += ["%s:%d %s" % (name, node.lineno, text) for text in written(node.args[0])
                             if text.strip() and text not in alike]
                if name == "signin_cli.py":
                    bare += ["%s:%d %s" % (name, node.lineno, text) for said in lines_built(node)
                             for text in written(said) if text.strip() and text not in alike]
        self.assertEqual(bare, [])


class FreePortTest(unittest.TestCase):
    """The tests' ports (tests/ports.py): a process never hands one port out twice."""

    def test_one_port_is_never_handed_out_twice_in_a_process(self):
        # The system giving the port it just gave back (it is free again once let go), then another: ports 1 and 2,
        # which it never picks for a program, so no earlier test of this process took them.
        picks = iter([1, 1, 2])

        class System:
            def __init__(self, *args, **kwargs):
                self.port = None

            def bind(self, address):
                self.port = next(picks)

            def getsockname(self):
                return ("127.0.0.1", self.port)

            def close(self):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        with mock.patch("socket.socket", System):
            first, second = free_port(), free_port()
        self.assertNotEqual(first, second)


@unittest.skipUnless(sys.platform.startswith("linux"), "the system's table of processes read in /proc")
class EndedProcessTest(unittest.TestCase):
    """A server that ended and is never reaped (its parent never does: a container's first process that only sleeps
    adopts a server started in the background) counts as ended: a stop says it stopped at once, never after its whole
    wait with the process "ended" from outside."""

    def test_a_process_ended_and_never_reaped_counts_as_ended(self):
        import subprocess
        import time
        # A parent that makes a child, lets it end and never reaps it, as such a container's first process does.
        parent = subprocess.Popen([sys.executable, "-c", "import os, sys\n"
                                   "pid = os.fork()\n"
                                   "if pid == 0:\n"
                                   "    os._exit(0)\n"
                                   "print(pid, flush=True)\n"
                                   "sys.stdin.read()\n"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        # Run last to first: its input closed (it ends), then it is reaped, then its output closed.
        self.addCleanup(parent.stdout.close)
        self.addCleanup(parent.wait)
        self.addCleanup(parent.stdin.close)
        child = int(parent.stdout.readline())
        # Until the system lists it as ended: it ends at once, and the time only bounds a stuck system.
        deadline = time.monotonic() + 30
        while not standalone.ended(child) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(standalone.ended(child))
        # Signal 0 still finds it, and it is not this process's to reap: ended all the same.
        os.kill(child, 0)
        self.assertFalse(standalone.alive(child))
        # Its parent runs: alive, as before.
        self.assertFalse(standalone.ended(parent.pid))
        self.assertTrue(standalone.alive(parent.pid))


# What the server's own process needs to run its site (no test client: httpx is the tests' alone, and Windows' build
# Python under Wine has the site's libraries without it, where a start's way of ending its server is Windows' own).
SITE = all(__import__("importlib").util.find_spec(m) for m in ("uvicorn", "starlette", "jinja2", "multipart"))


@unittest.skipUnless(SITE, "needs the site's libraries (the server's own process runs its site)")
class StartGivesUpTest(unittest.TestCase):
    """A start that gives up ends the server it began, with every process under it, before it says why: nothing is
    left holding a port or the data folder (whoever starts a service stops it)."""

    def setUp(self):
        self.data = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.data, True)
        # A server a start left behind (before this rule) stopped all the same, so a failing run leaves none either.
        self.addCleanup(quiet, "--data", self.data, "stop")
        # The child is this same Python with this tree's package.
        self.environ = mock.patch.dict(os.environ, {"PYTHONPATH": os.pathsep.join([os.getcwd()] + sys.path)})
        self.environ.start()
        self.addCleanup(self.environ.stop)
        self.choose_ports()

    def choose_ports(self):
        """Free ports for the game, the site and the admin pages (from the environment, as a run reads it), kept for
        the next start."""
        self.game, self.web, self.admin = free_port(), free_port(), free_port()
        quiet("--data", self.data, "setup", "--game-port", str(self.game), "--web-port", str(self.web))
        # In the environment patched for the test: put back as it was when the test ends.
        os.environ["OPENDMT3_ADMIN_PORT"] = str(self.admin)

    def left(self):
        """What is left of the server once a start gave up: its record (a running process) and the ports a listener
        holds. A port is held when something accepts a connection on it: a server left behind listens, while another
        process's outgoing connection that happens to have the port as its own end (the tests run on several
        processes at once, and the system hands such ends out from the same range) accepts nothing, though it keeps the
        port from being bound (standalone.port_free) and so read as held once on a busy runner."""
        import socket
        import time
        # Room for a server left behind to come up and take its ports, as one left by a start did.
        time.sleep(3)

        def listening(port):
            # A connection made: a listener is there. Refused (or nothing in a second): no listener.
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=1.0):
                    return True
            except OSError:
                return False

        held = [port for port in (self.game, self.web, self.admin) if listening(port)]
        return standalone.running(self.data), held

    def test_another_processs_connection_on_a_port_is_no_server_left(self):
        # The check's own case: an outgoing connection whose own end is the site's port (as another test process's can
        # be on a busy runner) keeps that port from being bound, yet no server listens there; nothing was started.
        import socket
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        self.addCleanup(listener.close)
        outgoing = socket.socket()
        self.addCleanup(outgoing.close)
        outgoing.bind(("127.0.0.1", self.web))
        outgoing.connect(listener.getsockname())
        # The port cannot be bound while the connection holds it (what the old check read as a server left)...
        self.assertFalse(standalone.port_free(self.web, host="127.0.0.1"))
        # ...and nothing is left: no record, no listener.
        self.assertEqual(self.left(), (None, []))

    def test_a_start_that_gives_up_ends_the_server_it_began(self):
        # The start never sees it answer (its health asked of nothing), and waits a second: it gives up while the
        # server it began is starting, as on a PC too slow for its wait.
        for _ in range(5):
            with mock.patch.object(standalone, "health", lambda port, timeout=2.0: False), \
                    mock.patch.object(standalone, "START_SECONDS", 1, create=True):
                code, said = quiet("--data", self.data, "start")
            # Another process on this PC may take a port between the look and the start (tests run on several
            # processes at once): the server then refuses at once, which is not this test's case. Other ports are
            # tried, as StartStopTest tries them.
            if "is taken by another program" not in said:
                break
            self.choose_ports()
        self.assertEqual(code, 1)
        self.assertIn("The server did not start: it did not answer within 1 seconds", said)
        self.assertEqual(self.left(), (None, []))

    def test_an_admin_port_from_the_environment_on_the_sites_is_refused_before_anything_listens(self):
        # The admin pages on the site's own port, from the environment: refused before any listener (the site's
        # first, which once answered while the admin pages could not listen), in the run's own words, said once.
        os.environ["OPENDMT3_ADMIN_PORT"] = str(self.web)
        code, said = quiet("--data", self.data, "start")
        self.assertEqual(code, 1)
        self.assertIn("The server did not start: each part needs a port of its own: %d, %d, %d (" % (
            self.game, self.web, self.web), said)
        self.assertIn("setup --game-port/--web-port/--admin-port moves one)", said)
        self.assertEqual(said.count("each part needs a port of its own"), 1)
        self.assertEqual(self.left(), (None, []))

    def test_a_start_says_it_runs_only_once_every_listener_listens(self):
        # The run as the start sees it, made up so its order is the same at any load: the site answers and the run's
        # record is there, but a listener after the site has not listened (the record not ready); then the run ends,
        # as when that listener cannot listen. The start must not say it runs.
        state = {"started": False}
        record = {"pid": 4242, "game_port": self.game, "web_port": self.web, "ready": False}

        class Run:
            """The run's process: running for the start's first looks, then ended."""
            pid = 4242

            def __init__(self, *args, **kwargs):
                state["started"], self.looks = True, 0

            def poll(self):
                self.looks += 1
                return None if self.looks < 4 else 1

        # Before the start's own run, no record: none runs already.
        with mock.patch.object(standalone.subprocess, "Popen", Run), \
                mock.patch.object(standalone, "health", lambda port, timeout=2.0: {"ok": True}), \
                mock.patch.object(standalone, "running", lambda data: record if state["started"] else None), \
                mock.patch.object(standalone, "end_tree", lambda process, wait=5.0: None), \
                mock.patch.object(standalone, "show_banner", lambda data: None):
            code, said = quiet("--data", self.data, "start")
            self.assertEqual(code, 1, said)
            self.assertNotIn("It runs", said)
            self.assertIn("The server did not start: its process ended", said)
            # Every listener listening (the record marked ready): it runs.
            state["started"], record["ready"] = False, True
            code, said = quiet("--data", self.data, "start")
        self.assertEqual(code, 0, said)
        self.assertIn("It runs in the background (process 4242)", said)


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class ReadyTest(unittest.TestCase):
    """The server's word that it runs (serve's ready, which marks the run's record): given once, only when every
    listener of the run listens."""

    def serve(self, *argv):
        """The server run in this process on the test's ports until it is ready: what each listener said then."""
        import asyncio
        import socket
        from opendmt3.server import __main__ as server_cli
        data = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, data, True)
        args = server_cli.parser().parse_args(["--data", data] + list(argv))
        said = []

        def connects(port):
            # A listening socket takes the connection itself (its queue), whatever the server's loop is doing.
            try:
                socket.create_connection(("127.0.0.1", port), timeout=2).close()
                return True
            except OSError:
                return False

        # The run's listeners: the game's, and with a site the site's and the admin pages' (none without a site).
        ports = [args.port] + ([args.web_port] + ([args.admin_port] if args.admin_port else [])
                               if args.web_port else [])

        def ready():
            said.append([connects(port) for port in ports])

        async def until():
            # The run ends once it said it is ready.
            while not said:
                await asyncio.sleep(0.05)

        with contextlib.redirect_stdout(io.StringIO()):
            asyncio.run(server_cli.serve(args, data, until=until, ready=ready))
        return said

    def test_ready_comes_once_the_game_the_site_and_the_admin_pages_all_listen(self):
        game, web, admin = free_port(), free_port(), free_port()
        self.assertEqual(self.serve("--port", str(game), "--web-port", str(web), "--admin-port", str(admin)),
                         [[True, True, True]])

    def test_with_no_site_ready_comes_once_the_game_server_listens(self):
        self.assertEqual(self.serve("--port", str(free_port()), "--web-port", "0"), [[True]])


@unittest.skipUnless(WEB, "needs starlette, jinja2, httpx and python-multipart")
class StartStopTest(unittest.TestCase):
    """A real server in the background on free ports: start, status, a stop request it answers by itself."""

    def test_start_status_stop(self):
        data = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, data, True)
        self.addCleanup(quiet, "--data", data, "stop")
        for _ in range(5):
            # Two free ports; another process on this PC may take one between the look and the start (tests run
            # on several processes at once), and then two others are tried.
            game, web = free_port(), free_port()
            quiet("--data", data, "setup", "--game-port", str(game), "--web-port", str(web))
            # The child is this same Python with this tree's package.
            # The admin site's port a free one too (the server's own default, 4731, may be another test's now).
            admin = free_port()
            # --browser, as the Windows one-line install's first start asks: no browser opens in a test, the page
            # asked for is kept instead.
            with mock.patch.dict(os.environ, {"PYTHONPATH": os.pathsep.join([os.getcwd()] + sys.path),
                                              "OPENDMT3_ADMIN_PORT": str(admin)}), \
                    mock.patch("webbrowser.open") as browser:
                code, said = quiet("--data", data, "start", "--browser")
            if "is taken by another program" not in said:
                break
        self.assertEqual(code, 0, said)
        # No account yet: the owner's first-run page, on the admin pages' own port on this PC, once.
        browser.assert_called_once_with("http://127.0.0.1:%d/" % admin)
        record = standalone.running(data)
        self.assertIsNotNone(record)
        self.assertEqual(record["web_port"], web)
        with urllib.request.urlopen("http://127.0.0.1:%d/health" % web, timeout=5) as answer:
            self.assertTrue(json.loads(answer.read())["ok"])
        self.assertEqual(quiet("--data", data, "status")[0], 0)
        # A second start finds it running, opening nothing, and a run on the same folder is refused.
        with mock.patch("webbrowser.open") as browser:
            self.assertIn("already runs", quiet("--data", data, "start", "--browser")[1])
        browser.assert_not_called()
        self.assertEqual(quiet("--data", data, "run", "--no-browser")[0], 2)
        code, said = quiet("--data", data, "stop")
        # Stopped by its own request, not ended from outside.
        self.assertIn("The server stopped.", said)
        self.assertIsNone(standalone.running(data))
        self.assertEqual(quiet("--data", data, "status")[0], 3)
        with open(os.path.join(data, "logs", "server.log"), encoding="utf-8") as f:
            self.assertTrue(f.read().rstrip().endswith("stopped"))

    def test_restart_and_the_server_tab_ask_the_running_server_itself(self):
        # Whoever starts the server stops it: the running opendmt3-server is the Server tab's runner ("standalone"),
        # restart runs it again in its own process, and a remove with the data asked on the tab deletes the folder
        # once it has stopped, a last copy kept beside it.
        import time
        import httpx
        parent = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, parent, True)
        data = os.path.join(parent, "data")
        self.addCleanup(quiet, "--data", data, "stop")
        quiet("--data", data, "setup", "--admin", "BOSS", "--password", "pass1234")
        for _ in range(5):
            game, web = free_port(), free_port()
            quiet("--data", data, "setup", "--game-port", str(game), "--web-port", str(web))
            # The admin site's port a free one too (the server's own default, 4731, may be another test's now).
            with mock.patch.dict(os.environ, {"PYTHONPATH": os.pathsep.join([os.getcwd()] + sys.path),
                                              "OPENDMT3_ADMIN_PORT": str(free_port())}), \
                    mock.patch("webbrowser.open") as browser:
                code, said = quiet("--data", data, "start", "--browser")
            if "is taken by another program" not in said:
                break
        self.assertEqual(code, 0, said)
        # The owner's account is there: --browser opens no first-run page.
        browser.assert_not_called()
        before = standalone.running(data)
        code, said = quiet("--data", data, "restart")
        self.assertEqual(code, 0, said)
        after = standalone.running(data)
        # The same process, a new run in it.
        self.assertEqual(after["pid"], before["pid"])
        self.assertNotEqual(after["started"], before["started"])
        base = "http://127.0.0.1:%d" % web
        token = httpx.post(base + "/api/v1/session", json={"login_id": "BOSS", "password": "pass1234"}).json()
        boss = {"Authorization": "Bearer " + token["token"]}
        runner = httpx.get(base + "/api/v1/server", headers=boss).json()["runner"]
        self.assertEqual((runner["kind"], runner["can"]), ("standalone", ["stop", "restart", "remove"]))
        self.assertEqual(runner["commands"]["restart"], "opendmt3-server restart")
        r = httpx.post(base + "/api/v1/server/remove", headers=boss, json={"delete_data": True})
        self.assertEqual(r.status_code, 202, r.text)
        for _ in range(300):
            if not standalone.alive(int(before["pid"])):
                break
            time.sleep(0.1)
        self.assertFalse(standalone.alive(int(before["pid"])))
        self.assertFalse(os.path.exists(data))
        self.assertEqual(len([n for n in os.listdir(parent) if n.startswith("data-last-")]), 1, os.listdir(parent))


if __name__ == "__main__":
    unittest.main()
